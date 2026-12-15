# N3 PS/PL block design only. Call after create_project, with fresh $out directory.
# This script intentionally does not create top-level RTL, synthesize, implement, or export XSA.
proc mai_n3_bd {repo out} {
    set repo [file normalize $repo]
    set out [file normalize $out]
    if {![file isdirectory $repo]} { error "repository directory does not exist: $repo" }
    if {![file isdirectory $out]} { error "output directory must already exist: $out" }
    if {[llength [get_bd_designs -quiet j3_ps]]} { error "BD j3_ps already exists in current project" }

    create_bd_design j3_ps
    set ps_props [file join $repo tests dma board w3_standalone diag ps_props.tcl]
    if {![file isfile $ps_props]} { error "missing PS preset: $ps_props" }
    source $ps_props
    set ps7 [get_bd_cells ps7]

    # Keep the Navigator DDR/UART0/SD0/GPIO-EMIO preset; enable GEM0 on the
    # board MIO assignment used by the paired Bienenstock J3 port.
    set_property -dict [list \
        CONFIG.PCW_EN_CLK0_PORT {1} \
        CONFIG.PCW_EN_RST0_PORT {1} \
        CONFIG.PCW_USE_M_AXI_GP0 {1} \
        CONFIG.PCW_USE_S_AXI_HP0 {1} \
        CONFIG.PCW_USE_S_AXI_HP1 {0} \
        CONFIG.PCW_USE_S_AXI_HP2 {1} \
        CONFIG.PCW_USE_S_AXI_HP3 {0} \
        CONFIG.PCW_ENET0_PERIPHERAL_ENABLE {1} \
        CONFIG.PCW_ENET0_ENET0_IO {MIO 16 .. 27} \
        CONFIG.PCW_ENET0_GRP_MDIO_ENABLE {1} \
        CONFIG.PCW_ENET0_GRP_MDIO_IO {MIO 52 .. 53} \
        CONFIG.PCW_FPGA0_PERIPHERAL_FREQMHZ {100} \
        CONFIG.PCW_CLK0_FREQ {100000000}] $ps7

    # Board-facing fixed PS interfaces.
    foreach name {DDR FIXED_IO} {
        set pin [get_bd_intf_pins ps7/$name]
        set port [create_bd_intf_port -mode [get_property MODE $pin] -vlnv [get_property VLNV $pin] $name]
        connect_bd_intf_net $pin $port
    }

    # Two independent AXI3 HP masters, 64-bit data and 6-bit IDs.
    foreach name {S_AXI_HP0 S_AXI_HP2} {
        set port [create_bd_intf_port -mode Slave -vlnv xilinx.com:interface:aximm_rtl:1.0 $name]
        set_property -dict [list CONFIG.PROTOCOL {AXI3} CONFIG.DATA_WIDTH {64} CONFIG.ADDR_WIDTH {32} \
            CONFIG.ID_WIDTH {6} CONFIG.MAX_BURST_LENGTH {16} CONFIG.NUM_READ_OUTSTANDING {1} \
            CONFIG.NUM_WRITE_OUTSTANDING {1} CONFIG.FREQ_HZ {100000000}] $port
        connect_bd_intf_net $port [get_bd_intf_pins ps7/$name]
        connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins ps7/${name}_ACLK]
    }

    # PS7 AFI native status is sampled in the matching S_AXI_HPx_ACLK domain.
    # Do not expose or drive the issue-cap controls. Counters do not witness PoC.
    foreach hp {0 2} {
        foreach {signal msb} {RACOUNT 2 RCOUNT 7 WACOUNT 5 WCOUNT 7} {
            set src [get_bd_pins ps7/S_AXI_HP${hp}_${signal}]
            if {[llength $src] != 1 || [get_property DIR $src] ne "O"} {
                error "missing AFI output HP$hp $signal"
            }
            set dst [create_bd_port -dir O -from $msb -to 0 hp${hp}_[string tolower $signal]]
            connect_bd_net $src $dst
        }
    }

    # GP0 is a 32-bit AXI3 master. Convert to an AXI4-Lite target-facing port.
    set pc [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_protocol_converter:2.1 gp0_to_mai]
    set_property -dict [list CONFIG.SI_PROTOCOL {AXI3} CONFIG.MI_PROTOCOL {AXI4LITE} \
        CONFIG.DATA_WIDTH {32} CONFIG.ID_WIDTH {12}] $pc
    set mai [create_bd_intf_port -mode Master -vlnv xilinx.com:interface:aximm_rtl:1.0 M_MAI]
    set_property -dict [list CONFIG.PROTOCOL {AXI4LITE} CONFIG.DATA_WIDTH {32} CONFIG.ADDR_WIDTH {32} \
        CONFIG.FREQ_HZ {100000000}] $mai
    connect_bd_intf_net [get_bd_intf_pins ps7/M_AXI_GP0] [get_bd_intf_pins gp0_to_mai/S_AXI]
    connect_bd_intf_net [get_bd_intf_pins gp0_to_mai/M_AXI] $mai

    # Single clock/reset domain: PS FCLK0 at 100 MHz; active-low released reset
    # comes from proc_sys_reset, which is also exported for PL consumers.
    connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [create_bd_port -dir O -type clk FCLK_CLK0]
    set_property CONFIG.FREQ_HZ 100000000 [get_bd_ports FCLK_CLK0]
    set_property CONFIG.ASSOCIATED_BUSIF {S_AXI_HP0:S_AXI_HP2:M_MAI} [get_bd_ports FCLK_CLK0]
    connect_bd_net [get_bd_pins ps7/FCLK_RESET0_N] [create_bd_port -dir O -type rst FCLK_RESET0_N]
    set_property CONFIG.POLARITY ACTIVE_LOW [get_bd_ports FCLK_RESET0_N]
    set rst [create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 ps_reset]
    set_property -dict [list CONFIG.RESET_BOARD_INTERFACE {Custom} CONFIG.C_AUX_RESET_HIGH {1}] $rst
    set zero [create_bd_cell -type ip -vlnv xilinx.com:ip:xlconstant:1.1 dcm_locked_high]
    set resetzero [create_bd_cell -type ip -vlnv xilinx.com:ip:xlconstant:1.1 reset_inactive]
    set_property CONFIG.CONST_VAL 1 $zero
    set_property CONFIG.CONST_VAL 0 $resetzero
    connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins ps_reset/slowest_sync_clk] \
        [get_bd_pins ps7/M_AXI_GP0_ACLK] [get_bd_pins gp0_to_mai/aclk]
    connect_bd_net [get_bd_pins ps7/FCLK_RESET0_N] [get_bd_pins ps_reset/ext_reset_in]
    connect_bd_net [get_bd_pins dcm_locked_high/dout] [get_bd_pins ps_reset/dcm_locked]
    connect_bd_net [get_bd_pins reset_inactive/dout] [get_bd_pins ps_reset/aux_reset_in] [get_bd_pins ps_reset/mb_debug_sys_rst]
    set resetn [create_bd_port -dir O -type rst j3_resetn]
    set_property CONFIG.POLARITY ACTIVE_LOW $resetn
    connect_bd_net [get_bd_pins ps_reset/peripheral_aresetn] $resetn [get_bd_pins gp0_to_mai/aresetn]

    # F2P is 20 bits. Joint accelerator interrupt is active-high on bit 2;
    # bits [1:0] are tied low. Zynq SPI number is 31 (GIC INTID 63).
    set vec [create_bd_cell -type ip -vlnv xilinx.com:ip:xlconcat:2.1 irqvec]
    set low [create_bd_cell -type ip -vlnv xilinx.com:ip:xlconstant:1.1 irqzero]
    set_property CONFIG.NUM_PORTS 3 $vec
    set_property CONFIG.CONST_VAL 0 $low
    connect_bd_net [get_bd_pins irqzero/dout] [get_bd_pins irqvec/In0] [get_bd_pins irqvec/In1]
    connect_bd_net [create_bd_port -dir I -type intr joint_irq] [get_bd_pins irqvec/In2]
    connect_bd_net [get_bd_pins irqvec/dout] [get_bd_pins ps7/IRQ_F2P]

    # Preserve the 64-bit EMIO GPIO interface.
    foreach {name dir} {GPIO_I I GPIO_O O GPIO_T O} {
        connect_bd_net [get_bd_pins ps7/$name] [create_bd_port -dir $dir -from 63 -to 0 $name]
    }

    # The converter-facing external AXI-Lite slave window is explicitly mapped
    # in the PS data address space for device-tree/hardware handoff consumers.
    # PS can decode the full 1 GiB DDR/low-OCM segment through each exported HP port.
    # This is address-map construction only; it does not authorize or verify DMA traffic.
    assign_bd_address -offset 0x00000000 -range 1G \
        -target_address_space [get_bd_addr_spaces S_AXI_HP0] [get_bd_addr_segs ps7/S_AXI_HP0/HP0_DDR_LOWOCM]
    assign_bd_address -offset 0x00000000 -range 1G \
        -target_address_space [get_bd_addr_spaces S_AXI_HP2] [get_bd_addr_segs ps7/S_AXI_HP2/HP2_DDR_LOWOCM]
    assign_bd_address -offset 0x43C00000 -range 4K \
        -target_address_space [get_bd_addr_spaces ps7/Data] [get_bd_addr_segs M_MAI/Reg]

    validate_bd_design
    set extResetActive [get_property CONFIG.C_EXT_RESET_HIGH $rst]
    if {$extResetActive != 0} { error "FCLK_RESET0_N is active-low but proc_sys_reset C_EXT_RESET_HIGH=$extResetActive" }
    puts "J3_RESET_POLARITY C_EXT_RESET_HIGH=$extResetActive AUX_RESET_HIGH=[get_property CONFIG.C_AUX_RESET_HIGH $rst]"
    save_bd_design
    set bd [get_files j3_ps.bd]
    if {![llength $bd]} { error "j3_ps.bd was not created" }
    set_property SYNTH_CHECKPOINT_MODE None $bd
    generate_target all $bd
    write_bd_tcl -force [file join $out j3_ps_bd.tcl]
    if {[llength [info commands report_bd_address]]} {
        report_bd_address -file [file join $out j3_ps_addresses.rpt]
    }

    set f [open [file join $out j3_ps_summary.txt] w]
    puts $f "part=[get_property PART [current_project]]"
    puts $f "bd=[get_property NAME $bd]"
    foreach key {PCW_CLK0_FREQ PCW_FPGA0_PERIPHERAL_FREQMHZ PCW_USE_M_AXI_GP0 PCW_USE_S_AXI_HP0 PCW_USE_S_AXI_HP1 PCW_USE_S_AXI_HP2 PCW_USE_S_AXI_HP3 PCW_ENET0_PERIPHERAL_ENABLE PCW_ENET0_ENET0_IO PCW_ENET0_GRP_MDIO_ENABLE PCW_ENET0_GRP_MDIO_IO PCW_EN_DDR PCW_DDR_RAM_HIGHADDR PCW_UART0_PERIPHERAL_ENABLE PCW_SD0_PERIPHERAL_ENABLE PCW_GPIO_EMIO_GPIO_ENABLE PCW_GPIO_EMIO_GPIO_IO} {
        puts $f "$key=[get_property CONFIG.$key $ps7]"
    }
    puts $f "M_MAI=AXI4LITE DATA_WIDTH=32 ADDRESS=0x43C00000 RANGE=4K"
    puts $f "HP=S_AXI_HP0,S_AXI_HP2 AXI3 DATA_WIDTH=64 ID_WIDTH=6"
    puts $f {IRQ=joint_irq -> IRQ_F2P[2], active_high, GIC_SPI31_INTID63}
    puts $f "RESET=j3_resetn active_low from proc_sys_reset/peripheral_aresetn"
    close $f
    return $bd
}
