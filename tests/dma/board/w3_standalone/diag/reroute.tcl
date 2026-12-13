# Working directory is the isolated W3D1 build directory.
set_param general.maxThreads 6
set base [file normalize [pwd]]
set out [file normalize [lindex $argv 0]]
set proj [file normalize [lindex $argv 1]]
set rtl [file normalize ../../pl/rtl]
set argv [list [file dirname $proj]]
source [file join $base make_bd3.tcl]
set out [file normalize [file join $base r02]]
foreach x [get_files -quiet -filter {FILE_TYPE == "SystemVerilog"}] {
    if {[string match */rtl/w3d_* $x]} {remove_files $x}
}
set_property target_language Verilog [current_project]
foreach f {
    integration/navigator_matrix_w0_engine.sv
    integration/matrix_w0_mmio.sv
    integration/matrix_w0_projection.sv
    integration/matrix_w0_projection_input.sv
    control/axil_frontend.sv
    control/matrix_w0_panel_read.sv
    dataflow/matrix_private_c_writer.sv
    dataflow/matrix_raw_loader.sv
    dataflow/m7_a_panel_cache.sv
    compute/compute_engine_top.sv
    compute/systolic_array.sv
    compute/m8_w4_broadcast_array.sv
    integration/matrix_w3_projection_input.sv
} {if {[llength [get_files -quiet [file join $rtl $f]]]==0} {add_files -norecurse [file join $rtl $f]}}
add_files -norecurse [glob [file join $out rtl *.sv]]
set_property top w3d_board [current_fileset]
update_compile_order -fileset sources_1
synth_design -top w3d_board -part xc7z020clg400-2
read_xdc -unmanaged [file join $out rtl board.xdc]
# Only first-stage inputs from independent U18/EMIO and FCLK reset.
foreach {pattern n} {{*mark_sync_reg[0]} 1 {*req_meta_reg*} 32 {*reset_pipe_reg[0]} 1} {
    set hit [get_cells -quiet -hier -filter "NAME =~ $pattern && IS_SEQUENTIAL"]
    puts "SYNC $pattern [llength $hit] $hit"
    if {[llength $hit] != $n} {puts "W3D_CDC_REVIEW $pattern"} else {
        set_false_path -to [get_pins -of_objects $hit -filter {REF_PIN_NAME == D}]
    }
}
write_checkpoint [file join $out synth.dcp]
report_clocks -file [file join $out synth_clocks.rpt]
report_utilization -file [file join $out synth_util.rpt]
report_timing_summary -report_unconstrained -file [file join $out synth_timing.rpt]
opt_design
place_design -directive Explore
phys_opt_design -directive Explore
write_checkpoint [file join $out placed.dcp]
report_timing_summary -file [file join $out placed_timing.rpt]
route_design -directive Explore
proc worst {kind} {return [get_property SLACK [get_timing_paths -delay_type $kind -max_paths 1]]}
if {[worst max] < 0 || [worst min] < 0} {
   write_checkpoint [file join $out before_final_opt.dcp]
   phys_opt_design -directive AggressiveExplore
}
set_property BITSTREAM.CONFIG.USERID 32'h57443331 [current_design]
write_checkpoint [file join $out routed.dcp]
report_timing_summary -report_unconstrained -file [file join $out timing.rpt]
report_utilization -file [file join $out utilization.rpt]
report_utilization -hierarchical -file [file join $out hierarchy.rpt]
report_route_status -file [file join $out route.rpt]
report_cdc -details -file [file join $out cdc.rpt]
report_drc -file [file join $out drc.rpt]
report_clocks -file [file join $out clocks.rpt]
report_timing -max_paths 20 -nworst 1 -file [file join $out critical_paths.rpt]
puts "W3D_TIMING [worst max] [worst min]"
if {[worst max] < 0 || [worst min] < 0} {error {Timing not met}}
write_bitstream [file join $out w3d.bit]
write_hw_platform -fixed -file [file join $out w3d.xsa]
puts {W3D_BUILD_COMPLETE}
