set home [file normalize [file dirname [info script]]]
set out [file normalize [lindex $argv 0]]
if {[file exists $out]} {error "fresh output required"}
create_project w3p $out -part xc7z020clg400-2
set_property target_language Verilog [current_project]
create_bd_design w3_ps
source [file join $home ps_props.tcl]
foreach key {PCW_GPIO_EMIO_GPIO_ENABLE PCW_GPIO_EMIO_GPIO_IO PCW_GPIO_PERIPHERAL_ENABLE PCW_USE_M_AXI_GP0 PCW_USE_S_AXI_HP0 PCW_USE_S_AXI_HP1 PCW_USE_S_AXI_HP2} {
  puts "$key [get_property CONFIG.$key $ps7]"
}
puts "PS_PINS [get_bd_pins ps7/*]"
foreach {name type} {DDR xilinx.com:interface:ddrx_rtl:1.0 FIXED_IO xilinx.com:display_processing_system7:fixedio_rtl:1.0} {
   connect_bd_intf_net [create_bd_intf_port -mode Master -vlnv $type $name] [get_bd_intf_pins ps7/$name]
}
foreach name {S_AXI_HP0 S_AXI_HP2} {
  set x [create_bd_intf_port -mode Slave -vlnv xilinx.com:interface:aximm_rtl:1.0 $name]
  set_property -dict {CONFIG.PROTOCOL AXI3 CONFIG.DATA_WIDTH 64 CONFIG.ADDR_WIDTH 32 CONFIG.ID_WIDTH 6 CONFIG.MAX_BURST_LENGTH 16 CONFIG.NUM_READ_OUTSTANDING 1 CONFIG.NUM_WRITE_OUTSTANDING 1 CONFIG.FREQ_HZ 100000000} $x
  connect_bd_intf_net $x [get_bd_intf_pins ps7/$name]
}
connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [create_bd_port -dir O -type clk FCLK_CLK0]
connect_bd_net [get_bd_pins ps7/FCLK_RESET0_N] [create_bd_port -dir O -type rst FCLK_RESET0_N]
set vec [create_bd_cell -type ip -vlnv xilinx.com:ip:xlconcat:2.1 irqvec]
set low [create_bd_cell -type ip -vlnv xilinx.com:ip:xlconstant:1.1 irqzero]
set_property CONFIG.NUM_PORTS 3 $vec
set_property CONFIG.CONST_VAL 0 $low
connect_bd_net [get_bd_pins irqzero/dout] [get_bd_pins irqvec/In0] [get_bd_pins irqvec/In1]
connect_bd_net [get_bd_pins irqvec/In2] [create_bd_port -dir I -type intr joint_irq]
connect_bd_net [get_bd_pins ps7/IRQ_F2P] [get_bd_pins irqvec/dout]
foreach {name dir} {GPIO_I I GPIO_O O GPIO_T O} {
   connect_bd_net [get_bd_pins ps7/$name] [create_bd_port -dir $dir -from 63 -to 0 $name]
}
set_property CONFIG.ASSOCIATED_BUSIF S_AXI_HP0:S_AXI_HP2 [get_bd_ports FCLK_CLK0]
foreach n {0 2} {
  connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins ps7/S_AXI_HP${n}_ACLK]
}
assign_bd_address
validate_bd_design
save_bd_design
write_bd_tcl -force [file join $out source.tcl]
set bd [get_files w3_ps.bd]
set_property SYNTH_CHECKPOINT_MODE None $bd
generate_target all $bd
set_property top w3_ps [current_fileset]
update_compile_order -fileset sources_1
write_hw_platform -fixed -file [file join $out ps_only.xsa]
puts {W3D_PS_CREATED}
