# One bounded trial on a copy of the routed r03 design. No timing exceptions.
if {[version -short] ne "2025.2" || $argc != 0} {error "Vivado 2025.2 required"}
if {[file tail [pwd]] ne "post" || [file exists routed.dcp]} {error "expected a fresh post directory"}
set_param general.maxThreads 2
open_checkpoint ../routed.dcp
if {[get_property PART [current_design]] ne "xc7z020clg400-2"} {error "unexpected part"}
set clk [get_clocks -quiet clk_fpga_0]
if {[llength $clk] != 1 || abs([get_property PERIOD $clk] - 10.0) > 0.0001} {
    error "checkpoint FCLK0 differs"
}
proc slacks {label} {
    set s {}
    foreach d {max min} {
        set path [get_timing_paths -quiet -delay_type $d -max_paths 1]
        if {[llength $path] != 1} {error "missing $d path"}
        lappend s [get_property SLACK $path]
    }
    puts "J3_POST $label $s"
    set f [open metrics.tsv a]
    puts $f "$label\t[join $s \t]"
    close $f
    return $s
}
lassign [slacks input] setup hold
if {$setup >= 0 && $hold >= 0} {error "no setup or hold miss"}
if {$hold < 0} {
    phys_opt_design -directive ExploreWithHoldFix
} else {
    phys_opt_design -directive AggressiveExplore
}
write_checkpoint routed.dcp
report_timing_summary -report_unconstrained -file routed_timing.rpt
report_utilization -file routed_utilization.rpt
report_timing -max_paths 40 -nworst 1 -file routed_paths.rpt
slacks routed
report_route_status -file route.rpt
report_utilization -hierarchical -file hierarchy.rpt
report_drc -file drc.rpt
report_cdc -details -file cdc.rpt
report_clocks -file clocks.rpt
report_clock_interaction -file clock_interaction.rpt
check_timing -verbose -file check_timing.rpt
report_methodology -file methodology.rpt
write_bitstream navigator_mai_j3.bit
puts "J3_POST_COMPLETE_OFFLINE_ONLY"
close_project
exit
