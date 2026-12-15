# Offline only. Run in a fresh build/j3/<tag> under this checkout.
set repo [file normalize [file join [file dirname [info script]] ../..]]
set out [file normalize [pwd]]
if {[file dirname $out] ne [file join $repo build j3] || [file exists [file join $out p]]} {
    error "expect fresh build/j3/<tag>"
}
if {[version -short] ne "2025.2"} {error "Vivado 2025.2 required"}
set_param general.maxThreads 2
set part xc7z020clg400-2
set top navigator_mai_n3
create_project j3 [file join $out p] -part $part
set_property target_language Verilog [current_project]
source [file join $repo scripts build mai_n3_bd.tcl]
set bd [mai_n3_bd $repo $out]
foreach rtl {
    contracts/mai_v2_j13/generated/mai_v2_pkg.sv
    pl/rtl/control/mai_j2_mmio.sv
    pl/rtl/dataflow/m7_a_panel_cache.sv
    pl/rtl/compute/systolic_array.sv
    pl/rtl/compute/compute_engine_top.sv
    pl/rtl/compute/m8_pd_gemv.sv
    pl/rtl/compute/m8_prefill_decode_top.sv
    pl/rtl/control/matrix_w0_panel_read.sv
    pl/rtl/integration/m8_pd_hp_top.sv
    pl/rtl/dataflow/mai_j2_mm2s.sv
    pl/rtl/dataflow/mai_j2_writer.sv
    pl/rtl/integration/mai_j2_top.sv
    pl/rtl/dataflow/mai_j2_bus_watch.sv
    pl/rtl/integration/mai_j2_fenced_top.sv
    pl/rtl/integration/mai_n3_observer.sv
    pl/rtl/integration/mai_n3_platform.sv
    pl/rtl/integration/mai_n3_plane.sv
    pl/rtl/integration/navigator_mai_n3.sv
} {
    add_files -norecurse [file join $repo $rtl]
}
set_property top $top [current_fileset]
update_compile_order -fileset sources_1
report_compile_order -file compile.rpt
write_hw_platform -fixed -file [file join $out ps_only.xsa]
puts "J3_PS_HANDOFF_ONLY"
if {$argc == 1 && [lindex $argv 0] eq "ps_only"} {close_project; exit}
if {$argc != 0} {error "unexpected option"}
proc snapshot {stage} {
    report_timing_summary -report_unconstrained -file ${stage}_timing.rpt
    report_utilization -file ${stage}_utilization.rpt
    report_timing -max_paths 40 -nworst 1 -file ${stage}_paths.rpt
    set f [open metrics.tsv a]
    set slacks {}
    foreach d {max min} {
        set path [get_timing_paths -quiet -delay_type $d -max_paths 1]
        if {![llength $path]} {error "missing $d path"}
        lappend slacks [get_property SLACK $path]
    }
    puts $f "$stage\t[join $slacks \t]"
    close $f
    puts "J3_SLACK $stage $slacks"
}
synth_design -top $top -part $part
report_clocks -file synth_clocks.rpt
set c [get_clocks -quiet clk_fpga_0]
if {[llength $c] != 1 || abs([get_property PERIOD $c] - 10.0) > 0.0001} {
    error "FCLK0 constraint missing or outside 10ns"
}
write_checkpoint synth.dcp
snapshot synth
opt_design
place_design -directive Explore
phys_opt_design -directive Default
write_checkpoint placed.dcp
snapshot placed
route_design -directive Explore
write_checkpoint routed.dcp
snapshot routed
report_route_status -file route.rpt
report_utilization -hierarchical -file hierarchy.rpt
report_drc -file drc.rpt
report_cdc -details -file cdc.rpt
report_clocks -file clocks.rpt
report_clock_interaction -file clock_interaction.rpt
check_timing -verbose -file check_timing.rpt
report_methodology -file methodology.rpt
# A bitstream is a candidate for offline inspection, not authorization.
# Do not demote DRCs. Keep the hardware handoff and bitstream together.
write_bitstream [file join $out $top.bit]
write_hw_platform -fixed -include_bit -file [file join $out $top.xsa]
puts "J3_OFFLINE_CANDIDATE_ONLY"
close_project
