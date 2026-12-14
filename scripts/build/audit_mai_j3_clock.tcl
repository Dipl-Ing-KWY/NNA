# Offline only. Read a copy of the exact post-route checkpoint, no write_design.
if {[version -short] ne "2025.2" || $argc != 0} {error "Vivado 2025.2 required"}
if {[file tail [pwd]] ne "clock_review" || [file exists clock_tree.tsv]} {error "fresh output required"}
set_param general.maxThreads 2
open_checkpoint ../post/routed.dcp
if {[get_property PART [current_design]] ne "xc7z020clg400-2"} {error "part mismatch"}
set clocks [get_clocks]
if {[llength $clocks] != 1 || [get_property NAME $clocks] ne "clk_fpga_0" ||
    abs([get_property PERIOD $clocks] - 10.0) > 0.0001} {error "unexpected clocks"}
set cells [get_cells -hier -filter {REF_NAME == BUFG || REF_NAME == BUFGCTRL}]
if {[llength $cells] != 2} {error "expected two global buffers"}
set file [open clock_tree.tsv {WRONLY CREAT EXCL}]
foreach cell $cells {
    set pins [get_pins -of_objects $cell -filter {DIRECTION == OUT}]
    if {[llength $pins] != 1} {error "buffer output"}
    set nets [get_nets -segments -of_objects $pins]
    set loads [get_pins -leaf -of_objects $nets -filter {DIRECTION == IN}]
    set names [lsort -unique [get_property NAME $loads]]
    puts $file "BUFG\t[get_property LOC $cell]\t$cell\t[llength $names]"
    foreach name $names {puts $file "LOAD\t[get_property LOC $cell]\t$name"}
    puts "J3_BUFFER [get_property LOC $cell] $cell loads=[llength $names]"
}
close $file
report_timing_summary -report_unconstrained -file reopened_timing.rpt
report_clock_interaction -file reopened_interaction.rpt
report_cdc -details -file reopened_cdc.rpt
report_drc -file reopened_drc.rpt
report_timing -delay_type min -max_paths 5 -file reopened_min.rpt
report_timing -delay_type max -max_paths 5 -file reopened_max.rpt
puts "J3_CLOCK_DCP_REVIEW_ONLY"
close_project
exit
