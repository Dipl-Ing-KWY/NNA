# W3-only extension of the validated Navigator W0 platform, before validate_bd_design.
# HP2 has a dedicated read-only master. No crossbar connection to HP0 or audio.
set ps [get_bd_cells ps7]
set_property CONFIG.PCW_USE_S_AXI_HP2 1 $ps
set hp2 [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_datamover:5.1 hp2_mover]
set_property CONFIG.c_enable_s2mm 0 $hp2
foreach key {c_include_mm2s c_include_mm2s_dre c_m_axi_mm2s_data_width c_mm2s_btt_used c_mm2s_burst_size c_m_axis_mm2s_tdata_width} {
    set_property CONFIG.$key [dict get $expected CONFIG.$key] $hp2
}
# The sole master uses a constant ARID of zero. Match the 6-bit PS7 RID.
set_property CONFIG.c_m_axi_mm2s_id_width 6 $hp2
set bridge [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_interconnect:2.1 hp2_axi]
set_property -dict {CONFIG.NUM_MI 1 CONFIG.NUM_SI 1} $bridge
connect_bd_intf_net [get_bd_intf_pins hp2_mover/M_AXI_MM2S] [get_bd_intf_pins hp2_axi/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins hp2_axi/M00_AXI] [get_bd_intf_pins ps7/S_AXI_HP2]
foreach pin {ps7/S_AXI_HP2_ACLK hp2_axi/ACLK hp2_axi/S00_ACLK hp2_axi/M00_ACLK} {
    connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins $pin]
}
connect_bd_net [get_bd_pins accel_reset/interconnect_aresetn] [get_bd_pins hp2_axi/ARESETN]
foreach pin {hp2_axi/S00_ARESETN hp2_axi/M00_ARESETN} {
    connect_bd_net [get_bd_pins accel_reset/peripheral_aresetn] [get_bd_pins $pin]
}
foreach pin [get_bd_pins -of_objects $hp2 -filter {DIR == I && TYPE == clk}] {
    connect_bd_net [get_bd_pins ps7/FCLK_CLK0] $pin
}
foreach pin [get_bd_pins -of_objects $hp2 -filter {DIR == I && TYPE == rst}] {
    if {![string match *aresetn $pin]} {error "unknown HP2 reset polarity $pin"}
    connect_bd_net [get_bd_pins accel_reset/peripheral_aresetn] $pin
}
foreach {pin port mode bytes flags} {
    S_AXIS_MM2S_CMD HP2_CMD Slave 9 0
    M_AXIS_MM2S HP2_DATA Master 8 1
    M_AXIS_MM2S_STS HP2_STS Master 1 1
} {
    set p [create_bd_intf_port -mode $mode -vlnv xilinx.com:interface:axis_rtl:1.0 $port]
    if {$mode eq "Slave"} {
        set_property -dict [list CONFIG.TDATA_NUM_BYTES $bytes CONFIG.HAS_TREADY 1 CONFIG.HAS_TKEEP $flags CONFIG.HAS_TLAST $flags] $p
    }
    connect_bd_intf_net [get_bd_intf_pins hp2_mover/$pin] $p
}
set_property CONFIG.ASSOCIATED_BUSIF M6_AXI:M6_IN_AXIS:M6_OUT_AXIS:RD_CMD:WR_CMD:RD_STS:WR_STS:HP2_CMD:HP2_DATA:HP2_STS [get_bd_ports joint_clk]
connect_bd_net [get_bd_pins hp2_mover/mm2s_err] [create_bd_port -dir O hp2_err]
foreach p [get_bd_pins -quiet hp2_mover/*mm2s*allow_addr_req] {connect_bd_net [get_bd_pins locked/dout] $p}
set hspace [unique [get_bd_addr_spaces -of_objects $hp2] "HP2 MM2S address space"]
assign_bd_address -offset 0 -range 0x40000000 -target_address_space $hspace [get_bd_addr_segs ps7/S_AXI_HP2/HP2_DDR_LOWOCM] -force
proc audit_hp2 {} {
    global hp2 expected out hspace
    same_bus [get_bd_intf_pins hp2_mover/M_AXI_MM2S] [get_bd_intf_pins hp2_axi/S00_AXI]
    same_bus [get_bd_intf_pins ps7/S_AXI_HP2] [get_bd_intf_pins hp2_axi/M00_AXI]
    same_net [get_bd_pins hp2_mover/mm2s_err] [get_bd_ports hp2_err]
    if {[llength [get_bd_intf_pins -quiet hp2_mover/*S2MM*]] || [get_property CONFIG.c_enable_s2mm $hp2] != 0} {
        error "HP2 must not have a write master"
    }
    if {[get_property CONFIG.c_m_axi_mm2s_id_width $hp2] != 6 || [get_property CONFIG.c_m_axi_mm2s_arid $hp2] != 0} {error "HP2 ID policy"}
    foreach pin [get_bd_pins -of_objects $hp2 -filter {DIR == I}] {
        if {[llength [get_bd_nets -quiet -of_objects $pin]] || [llength [get_bd_intf_pins -quiet -of_objects $pin]]} continue
        error "unconnected HP2 input $pin"
    }
    foreach key {c_include_mm2s c_include_mm2s_dre c_m_axi_mm2s_data_width c_mm2s_btt_used c_mm2s_burst_size c_m_axis_mm2s_tdata_width c_m_axi_mm2s_addr_width} {
        if {![string equal -nocase [get_property CONFIG.$key $hp2] [dict get $expected CONFIG.$key]]} {error "HP2 configuration mismatch $key"}
    }
    foreach {port pin bytes flags} {HP2_DATA M_AXIS_MM2S 8 1 HP2_STS M_AXIS_MM2S_STS 1 1 HP2_CMD S_AXIS_MM2S_CMD 9 0} {
        set iface [get_bd_intf_ports $port]
        same_bus $iface [get_bd_intf_pins hp2_mover/$pin]
        foreach {key val} [list TDATA_NUM_BYTES $bytes HAS_TREADY 1 HAS_TKEEP $flags HAS_TLAST $flags] {
            if {[get_property CONFIG.$key $iface] != $val} {error "unexpected $port $key"}
        }
    }
    foreach pin {ps7/S_AXI_HP0_ACLK ps7/S_AXI_HP2_ACLK hp2_axi/ACLK hp2_axi/S00_ACLK hp2_axi/M00_ACLK} {
        same_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins $pin]
    }
    foreach pin [get_bd_pins -of_objects $hp2 -filter {DIR == I && TYPE == clk}] {same_net [get_bd_pins ps7/FCLK_CLK0] $pin}
    foreach pin [get_bd_pins -of_objects $hp2 -filter {DIR == I && TYPE == rst}] {same_net [get_bd_pins accel_reset/peripheral_aresetn] $pin}
    set seg [unique [get_bd_addr_segs -of_objects $hspace] "HP2 DDR window"]
    if {[get_property OFFSET $seg] != 0 || [get_property RANGE $seg] != 0x40000000} {error "HP2 address decode $seg"}
    report_property -file [file join $out hp2_properties.txt] $hp2
    report_property -file [file join $out ps7_properties.txt] [get_bd_cells ps7]
    puts "W3_HP2_OK: $seg dedicated MM2S on FCLK0, zero S2MM"
}
