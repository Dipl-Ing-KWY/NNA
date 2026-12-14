# Native non-project export offline from the exact routed checkpoint.
if {[version -short] ne "2025.2" || $argc != 0} {error "expected Vivado 2025.2 batch mode"}
set_param general.maxThreads 2
if {[file tail [pwd]] ne "export"} {error "expected fresh export directory"}
set dcp [file normalize ../routed.dcp]
open_checkpoint $dcp
if {[get_property PART [current_design]] ne "xc7z020clg400-2"} {error "unexpected part"}
set clk [get_clocks -quiet clk_fpga_0]
if {[llength $clk] != 1 || abs([get_property PERIOD $clk] - 10.0) > 0.0001} {
    error "checkpoint FCLK0 differs"
}
set f [open verify_slack.tsv {WRONLY CREAT EXCL}]
foreach d {max min} {
    set path [get_timing_paths -quiet -delay_type $d -max_paths 1]
    if {[llength $path] != 1} {error "missing $d path"}
    puts $f "$d\t[get_property SLACK $path]"
}
close $f
report_route_status -file checkpoint_route.rpt
write_hw_platform -fixed -include_bit -file navigator_mai_j3.xsa
puts "J3_EXPORTED_DCP_OFFLINE_ONLY"
close_project
exit
