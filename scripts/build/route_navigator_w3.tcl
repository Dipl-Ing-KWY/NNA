# Full in-context implementation, preserving the W0 clock and audio exceptions.
# Sourced only by the explicit W3_ROUTE_ONLY mode.
set_param general.maxThreads 6
synth_design -top navigator_audio_mic_top -part xc7z020clg400-2
read_xdc -unmanaged [file join $root pl constraints navigator_audio_tx_cdc.xdc]
set c [unique [get_clocks clk_fpga_0] FCLK0]
if {abs([get_property PERIOD $c]-10)>0.0001} {error "expected FCLK0=100MHz"}
write_checkpoint [file join $out w3_synth.dcp]
report_utilization -hierarchical -file [file join $out synth_utilization.rpt]
report_timing_summary -report_unconstrained -file [file join $out synth_timing.rpt]
opt_design
write_checkpoint [file join $out w3_opt.dcp]
place_design -directive Explore
phys_opt_design -directive Explore
write_checkpoint [file join $out w3_placed.dcp]
report_timing_summary -file [file join $out placed_timing.rpt]
route_design -directive Explore
write_checkpoint [file join $out w3_routed.dcp]
report_timing_summary -report_unconstrained -file [file join $out timing.rpt]
report_utilization -file [file join $out utilization.rpt]
report_utilization -hierarchical -file [file join $out hierarchy.rpt]
report_route_status -file [file join $out route.rpt]
check_timing -verbose -file [file join $out check_timing.rpt]
report_bus_skew -file [file join $out bus_skew.rpt]
report_cdc -details -file [file join $out cdc.rpt]
report_drc -file [file join $out drc.rpt]
report_clocks -file [file join $out clocks.rpt]
report_timing -max_paths 40 -nworst 1 -file [file join $out critical_paths.rpt]
puts "W3_ROUTE_COMPLETE: review routed checkpoint before separate bitstream export"
