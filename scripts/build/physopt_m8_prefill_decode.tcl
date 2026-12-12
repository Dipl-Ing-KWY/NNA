# Additional physical optimization of a frozen, routed PD-01 block.
# Keep the original route and all constraints. Use a new directory below build/.
if {$argc != 1} {error "expected one routed PD-01 DCP"}
set root [file normalize [file join [file dirname [info script]] ../..]]
set out [file normalize [pwd]]
set dcp [file normalize [lindex $argv 0]]
if {![string equal -nocase [string range "$out/" 0 [string length "$root/build"]] "$root/build/"] ||
    ![file isfile $dcp] || [file exists routed.dcp]} {
    error "supply a checkpoint and work in a fresh directory beneath build/"
}
set_param general.maxThreads 4
open_checkpoint $dcp
if {[get_property PART [current_design]] ne "xc7z020clg400-2" ||
    [llength [get_clocks]] != 1 || [get_property PERIOD [get_clocks compute]] != 10.0 ||
    [llength [get_ports -quiet {cmd_mode[0] s_last}]] != 2} {
    error "expected single-clock 10 ns PD-01 target"
}
# Same action for all three builds, including an already positive setup result.
phys_opt_design -directive AggressiveExplore
report_timing_summary -delay_type min_max -report_unconstrained -max_paths 5 -file timing.rpt
report_utilization -file utilization.rpt
report_utilization -hierarchical -hierarchical_depth 3 -file hierarchy.rpt
report_route_status -file status.rpt
check_timing -verbose -file check.rpt
report_drc -file drc.rpt
report_cdc -details -file cdc.rpt
write_checkpoint routed.dcp
close_design
set argv [list [file join $out routed.dcp]]
set argc 1
source [file join $root scripts build report_m8_pd_internal.tcl]
puts "PD01_PHYSOPT_FINISHED"
