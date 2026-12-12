# Offline experimental route or PS handoff; neither mode packages boot media.
if {$argc!=3 || [lindex $argv 0] ni {W0_ROUTE_ONLY W0_PS_HANDOFF W3_ROUTE_ONLY W3_PS_HANDOFF}} {
    error "usage: W0_ROUTE_ONLY|W0_PS_HANDOFF|W3_ROUTE_ONLY|W3_PS_HANDOFF <new-output-directory> <verified-matrix_mover.xci>"
}
if {![string match "2025.2*" [version -short]]} {error "Vivado 2025.2 required"}
set w3 [string match "W3_*" [lindex $argv 0]]
set root [file normalize [file join [file dirname [info script]] ../..]]
set out [file normalize [lindex $argv 1]]
set xci [file normalize [lindex $argv 2]]
if {[file exists $out]} {error "output already exists"}
set archive [file join $root reports/P9-T04/20261128-navigator-playback/hardware/validated_audio_mic_bd.tcl]
exec python [file join $root scripts/verification/check_navigator_w0.py] --xci $xci
file mkdir [file join $out reference]
file copy $xci [file join $out reference matrix_mover.xci]
create_project -in_memory -part xc7z020clg400-2
read_ip [file join $out reference matrix_mover.xci]
set ref [get_ips matrix_mover]
if {[get_property IS_LOCKED $ref]} {error "reference XCI locked"}
set expected {}
foreach p [list_property $ref] {
    if {[string match -nocase CONFIG.c_* $p]} {dict set expected $p [get_property $p $ref]}
}
if {[dict size $expected]<20} {error "incomplete reference configuration"}
close_project
create_project w0 [file join $out project] -part xc7z020clg400-2
set_property target_language Verilog [current_project]
set_property XPM_LIBRARIES {XPM_CDC XPM_FIFO XPM_MEMORY} [current_project]
source $archive
proc unique {objs label} {
    if {[llength $objs]!=1} {error "expected one $label, found $objs"}
    return [lindex $objs 0]
}
proc same_net {a b} {
    set x [unique [get_bd_nets -of_objects $a] $a]
    if {$x ne [unique [get_bd_nets -of_objects $b] $b]} {error "wiring mismatch: $a $b"}
}
proc same_bus {a b} {
    set x [unique [get_bd_intf_nets -of_objects $a] $a]
    if {$x ne [unique [get_bd_intf_nets -of_objects $b] $b]} {error "interface mismatch: $a $b"}
}
proc audit_owners {} {
    same_net [get_bd_ports joint_irq] [get_bd_pins accel_irq/In2]
    same_net [get_bd_pins accel_irq/dout] [get_bd_pins ps7/IRQ_F2P]
    same_net [get_bd_pins audio_dma/s2mm_introut] [get_bd_pins accel_irq/In3]
    same_net [get_bd_pins tx_dma/mm2s_introut] [get_bd_pins accel_irq/In4]
    same_net [get_bd_ports joint_clk] [get_bd_pins ps7/FCLK_CLK0]
    same_net [get_bd_ports joint_rst] [get_bd_pins accel_reset/peripheral_reset]
    same_bus [get_bd_intf_pins control_axi/S00_AXI] [get_bd_intf_pins ps7/M_AXI_GP0]
    same_bus [get_bd_intf_pins control_axi/M01_AXI] [get_bd_intf_ports M6_AXI]
    same_bus [get_bd_intf_pins data_axi/M00_AXI] [get_bd_intf_pins ps7/S_AXI_HP0]
    same_bus [get_bd_intf_pins audio_data_axi/M00_AXI] [get_bd_intf_pins ps7/S_AXI_HP1]
    if {abs([get_property CONFIG.PCW_ACT_FPGA0_PERIPHERAL_FREQMHZ [get_bd_cells ps7]]-100)>0.001} {error "FCLK0"}
}
audit_owners
same_bus [get_bd_intf_pins accel_dma/M_AXI_MM2S] [get_bd_intf_pins data_axi/S00_AXI]
same_bus [get_bd_intf_pins accel_dma/M_AXI_S2MM] [get_bd_intf_pins data_axi/S01_AXI]
# Release the old master, move the last GP peripheral to its vacated MI, keep audio addresses.
foreach pin {M_AXI_MM2S M_AXI_S2MM M_AXIS_MM2S S_AXIS_S2MM S_AXI_LITE} {
    delete_bd_objs [unique [get_bd_intf_nets -of_objects [get_bd_intf_pins accel_dma/$pin]] $pin]
}
delete_bd_objs [get_bd_cells accel_dma]
delete_bd_objs [unique [get_bd_intf_nets -of_objects [get_bd_intf_pins tx_gpio/S_AXI]] tx_gpio]
set_property CONFIG.NUM_MI 6 [get_bd_cells control_axi]
connect_bd_intf_net [get_bd_intf_pins control_axi/M00_AXI] [get_bd_intf_pins tx_gpio/S_AXI]
assign_bd_address -offset 0x43c30000 -range 0x10000 -target_address_space [get_bd_addr_spaces ps7/Data] [get_bd_addr_segs tx_gpio/S_AXI/Reg] -force
foreach pin {In0 In1} {
    set dest [get_bd_pins accel_irq/$pin]
    set old [get_bd_nets -quiet -of_objects $dest]
    if {[llength $old]} {disconnect_bd_net $old $dest}
    connect_bd_net [get_bd_pins inactive/dout] $dest
}
set dm [create_bd_cell -type ip -vlnv xilinx.com:ip:axi_datamover:5.1 w0_mover]
set def [unique [get_ipdefs -all xilinx.com:ip:axi_datamover:5.1] datamover]
set revision {}
foreach prop {CORE_REVISION REVISION} {
    if {$prop in [list_property $def]} {set revision [get_property $prop $def]; break}
}
if {$revision ne "37"} {error "expected catalog DataMover Rev.37, observed '$revision'"}
foreach direction {mm2s s2mm} {
    foreach leaf [list c_include_$direction c_include_${direction}_dre c_m_axi_${direction}_data_width c_${direction}_btt_used c_${direction}_burst_size] {
        set_property CONFIG.$leaf [dict get $expected CONFIG.$leaf] $dm
    }
}
foreach leaf {c_m_axis_mm2s_tdata_width c_s_axis_s2mm_tdata_width} {
    set_property CONFIG.$leaf [dict get $expected CONFIG.$leaf] $dm
}
foreach {pin endpoint} {M_AXI_MM2S data_axi/S00_AXI M_AXI_S2MM data_axi/S01_AXI} {
    connect_bd_intf_net [get_bd_intf_pins w0_mover/$pin] [get_bd_intf_pins $endpoint]
}
foreach {pin port} {M_AXIS_MM2S M6_IN_AXIS S_AXIS_S2MM M6_OUT_AXIS} {
    connect_bd_intf_net [get_bd_intf_pins w0_mover/$pin] [get_bd_intf_ports $port]
}
foreach {pin port mode bytes flags} {
    S_AXIS_MM2S_CMD RD_CMD Slave 9 0  S_AXIS_S2MM_CMD WR_CMD Slave 9 0
    M_AXIS_MM2S_STS RD_STS Master 1 1 M_AXIS_S2MM_STS WR_STS Master 1 1
} {
    set p [create_bd_intf_port -mode $mode -vlnv xilinx.com:interface:axis_rtl:1.0 $port]
    if {$mode eq "Slave"} {
        set_property -dict [list CONFIG.TDATA_NUM_BYTES $bytes CONFIG.HAS_TREADY 1 CONFIG.HAS_TKEEP $flags CONFIG.HAS_TLAST $flags] $p
    }
    connect_bd_intf_net [get_bd_intf_pins w0_mover/$pin] $p
}
set_property CONFIG.ASSOCIATED_BUSIF M6_AXI:M6_IN_AXIS:M6_OUT_AXIS:RD_CMD:WR_CMD:RD_STS:WR_STS [get_bd_ports joint_clk]
foreach pin [get_bd_pins -of_objects $dm -filter {DIR == I && TYPE == clk}] {
    connect_bd_net [get_bd_pins ps7/FCLK_CLK0] $pin
}
foreach pin [get_bd_pins -of_objects $dm -filter {DIR == I && TYPE == rst}] {
    if {![string match *aresetn $pin]} {error "unknown reset polarity $pin"}
    connect_bd_net [get_bd_pins accel_reset/peripheral_aresetn] $pin
}
foreach dir {mm2s s2mm} {
    set err [create_bd_port -dir O ${dir}_err]
    connect_bd_net [get_bd_pins w0_mover/${dir}_err] $err
    foreach p [get_bd_pins -quiet w0_mover/*${dir}*allow_addr_req] {connect_bd_net [get_bd_pins locked/dout] $p}
}
foreach p [get_bd_pins -of_objects $dm -filter {DIR == I}] {
    if {[llength [get_bd_nets -quiet -of_objects $p]] || [llength [get_bd_intf_pins -quiet -of_objects $p]]} continue
    error "review unbound DataMover input $p"
}
assign_bd_address -offset 0x43c40000 -range 0x10000 -target_address_space [get_bd_addr_spaces ps7/Data] [get_bd_addr_segs M6_AXI/Reg] -force
set spaces [get_bd_addr_spaces -of_objects $dm]
if {[llength $spaces]!=2} {error "expected two dedicated DDR address spaces: $spaces"}
foreach space $spaces {
    assign_bd_address -offset 0 -range 0x40000000 -target_address_space $space [get_bd_addr_segs ps7/S_AXI_HP0/HP0_DDR_LOWOCM] -force
}
if {$w3} {source [file join $root scripts build navigator_w3_hp2.tcl]}
validate_bd_design
if {$w3} {audit_hp2}
foreach {port bytes flags} {RD_CMD 9 0 WR_CMD 9 0 RD_STS 1 1 WR_STS 1 1} {
    set iface [get_bd_intf_ports $port]
    foreach {key wanted} [list TDATA_NUM_BYTES $bytes HAS_TREADY 1 HAS_TKEEP $flags HAS_TLAST $flags] {
        if {[get_property CONFIG.$key $iface] != $wanted} {error "unexpected $port $key"}
    }
}
audit_owners
foreach {port pin} {M6_IN_AXIS M_AXIS_MM2S M6_OUT_AXIS S_AXIS_S2MM RD_CMD S_AXIS_MM2S_CMD WR_CMD S_AXIS_S2MM_CMD RD_STS M_AXIS_MM2S_STS WR_STS M_AXIS_S2MM_STS} {
    same_bus [get_bd_intf_ports $port] [get_bd_intf_pins w0_mover/$pin]
}
foreach {pin target} {M_AXI_MM2S S00_AXI M_AXI_S2MM S01_AXI} {
    same_bus [get_bd_intf_pins w0_mover/$pin] [get_bd_intf_pins data_axi/$target]
}
set gp [get_bd_addr_spaces ps7/Data]
set offsets {}
foreach seg [get_bd_addr_segs -of_objects $gp] {
    lappend offsets [expr {wide([get_property OFFSET $seg])}]
}
foreach address {0x43c40000 0x43c10000 0x43c20000 0x43c30000 0x40410000 0x40420000} {
    if {[llength [lsearch -all -exact $offsets [expr {wide($address)}]]]!=1} {error "missing/duplicate GP window $address"}
}
foreach address {0x43c00000 0x40400000} {
    if {[expr {wide($address)}] in $offsets} {error "old matrix mapping still present: $address"}
}
foreach pin {In0 In1} {same_net [get_bd_pins inactive/dout] [get_bd_pins accel_irq/$pin]}
dict for {p val} $expected {
    if {$p eq "CONFIG.c_dummy" && $val eq "0" && [get_property $p $dm] eq "1" &&
        [dict get $expected CONFIG.c_s2mm_include_sf] && [get_property CONFIG.c_s2mm_include_sf $dm]} continue
    if {![string equal -nocase [get_property $p $dm] $val]} {error "reference XCI mismatch $p expected $val"}
}
save_bd_design
write_bd_tcl -force [file join $out [expr {$w3 ? "w3_bd.tcl" : "w0_bd.tcl"}]]
report_property -file [file join $out datamover_properties.txt] $dm
set rtl [file join $root pl rtl]
foreach src {
    integration/navigator_matrix_w0_engine.sv integration/matrix_w0_mmio.sv integration/matrix_w0_projection.sv
    integration/matrix_w0_projection_input.sv control/axil_frontend.sv control/matrix_w0_panel_read.sv
    dataflow/matrix_private_c_writer.sv dataflow/matrix_raw_loader.sv dataflow/m7_a_panel_cache.sv
    compute/compute_engine_top.sv compute/systolic_array.sv compute/m8_w4_broadcast_array.sv
    integration/navigator_audio_mic_source.sv integration/navigator_audio_mic_top.v
    audio/audio_cdc_fifo.sv audio/audio_finite_capture.sv audio/es8388_capture_init.sv audio/i2s_rx.sv
    audio/pcm_packetizer.sv audio/i2s_tx_serializer.sv audio/navigator_audio_tx.sv
} {add_files -norecurse [file join $rtl $src]}
if {$w3} {add_files -norecurse [file join $rtl integration matrix_w3_projection_input.sv]}
foreach xdc {navigator_audio_mic.xdc navigator_audio_tx.xdc} {
    add_files -fileset constrs_1 [file join $root pl constraints $xdc]
}
create_ip -name clk_wiz -vendor xilinx.com -library ip -module_name es8388_smoke_clock
set_property -dict {CONFIG.PRIM_IN_FREQ 50.000 CONFIG.PRIM_SOURCE {Global buffer} CONFIG.CLKOUT1_REQUESTED_OUT_FREQ 12.288 CONFIG.USE_RESET true CONFIG.USE_LOCKED true} [get_ips es8388_smoke_clock]
set bd [get_files navigator_ps.bd]
set_property SYNTH_CHECKPOINT_MODE None $bd
generate_target all $bd
set_property GENERATE_SYNTH_CHECKPOINT false [get_files es8388_smoke_clock.xci]
generate_target all [get_ips es8388_smoke_clock]
set_property top navigator_audio_mic_top [current_fileset]
set defs {NAVIGATOR_PLAYBACK NAVIGATOR_W0_EXPERIMENT}
if {$w3} {lappend defs NAVIGATOR_W3_P1}
set_property verilog_define $defs [current_fileset]
update_compile_order -fileset sources_1
if {$w3} {
    audit_owners
    write_hw_platform -fixed -file [file join $out w3_100mhz.xsa]
    if {[lindex $argv 0] eq "W3_ROUTE_ONLY"} {source [file join $root scripts build route_navigator_w3.tcl]}
    return
}
if {[lindex $argv 0] eq "W0_PS_HANDOFF"} {
    audit_owners
    write_hw_platform -fixed -file [file join $out w0_100mhz.xsa]
    return
}
synth_design -top navigator_audio_mic_top -part xc7z020clg400-2
read_xdc -unmanaged [file join $root pl constraints navigator_audio_tx_cdc.xdc]
opt_design
place_design
route_design
write_checkpoint [file join $out w0_routed.dcp]
report_timing_summary -report_unconstrained -file [file join $out timing.rpt]
report_utilization -hierarchical -file [file join $out utilization.rpt]
report_route_status -file [file join $out route.rpt]
check_timing -verbose -file [file join $out check_timing.rpt]
report_cdc -details -file [file join $out cdc.rpt]
report_drc -file [file join $out drc.rpt]
