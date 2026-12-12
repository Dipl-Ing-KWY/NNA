# Offline only. Run in an empty build/<run> directory, never in the source tree.
# vivado -mode batch -source <root>/scripts/build/implement_m8_prefill_decode.tcl -tclargs shared route
if {$argc != 2} {error "expected {generic|shared|gemv|w0} {synth|route}"}
lassign $argv variant stage
if {$stage ni {synth route}} {error "expected synth or route"}
set root [file normalize [file join [file dirname [info script]] ../..]]
set out [file normalize [pwd]]
if {![string equal -nocase [string range "$out/" 0 [string length "$root/build"]] "$root/build/"] ||
    [file exists pd_clock.xdc]} {error "use a fresh directory under build/"}
set part xc7z020clg400-2
set_param general.maxThreads 4
create_project -in_memory -part $part
set rtl [file join $root pl rtl]
set sources [list compute/systolic_array.sv compute/compute_engine_top.sv dataflow/m7_a_panel_cache.sv]
set args_extra {}
if {$variant eq "w0"} {
    # Diagnostic reference: includes MMIO, CMD/STS and C writer. A different boundary.
    set top navigator_matrix_w0_engine
    lappend sources control/axil_frontend.sv control/matrix_w0_panel_read.sv \
        dataflow/matrix_private_c_writer.sv dataflow/matrix_raw_loader.sv \
        integration/matrix_w0_projection_input.sv integration/matrix_w0_projection.sv \
        integration/matrix_w0_mmio.sv integration/navigator_matrix_w0_engine.sv
} else {
    set top m8_prefill_decode_top
    switch -- $variant {
        generic {set generics {ENABLE_PD=0 DECODE_IMPL=0}}
        shared  {set generics {ENABLE_PD=1 DECODE_IMPL=0}}
        gemv    {set generics {ENABLE_PD=1 DECODE_IMPL=1}}
        default {error "unknown build variant"}
    }
    set args_extra [list -generic $generics]
    foreach path [lsort [glob -nocomplain -directory $rtl/compute -tails m8_pd_*.sv]] {
        lappend sources compute/$path
    }
    lappend sources compute/m8_prefill_decode_top.sv
}
set fd [open sources.txt w]
puts $fd "[version -short] $part $top $variant $args_extra"
foreach name $sources {
    puts $fd "pl/rtl/$name"
    read_verilog -sv [file join $rtl $name]
}
close $fd
# Standalone port budgets assume registered, same-domain neighbors. No false paths.
set fd [open pd_clock.xdc w]
puts $fd {create_clock -name compute -period 10.000 [get_ports clk]
set_input_delay -clock compute -max 1.0 [get_ports -filter {DIRECTION == IN && NAME != clk}]
set_input_delay -clock compute -min 0.0 [get_ports -filter {DIRECTION == IN && NAME != clk}]
set_output_delay -clock compute -max 1.0 [all_outputs]
set_output_delay -clock compute -min 0.0 [all_outputs]}
close $fd
read_xdc pd_clock.xdc
proc screen {step} {
    report_utilization -file $step-util.rpt
    report_utilization -hierarchical -hierarchical_depth 3 -file $step-hierarchy.rpt
    check_timing -verbose -file $step-check.rpt
    report_timing_summary -delay_type min_max -report_unconstrained -max_paths 5 -file $step-timing.rpt
    set fd [open $step-slack.txt w]
    foreach kind {max min} {
        set path [get_timing_paths -delay_type $kind -max_paths 1 -nworst 1]
        if {![llength $path]} {error "missing $kind timing path"}
        puts $fd "$kind [get_property SLACK $path] [get_property STARTPOINT_PIN $path] -> [get_property ENDPOINT_PIN $path]"
    }
    close $fd
}
synth_design -top $top -part $part -mode out_of_context -flatten_hierarchy rebuilt {*}$args_extra
screen synth
if {$stage eq "route"} {
    opt_design
    place_design
    phys_opt_design
    route_design
    screen route
    report_route_status -file route-status.rpt
    report_drc -file route-drc.rpt
    report_clock_utilization -file route-clocks.rpt
    report_cdc -details -file route-cdc.rpt
    write_checkpoint routed.dcp
}
puts "PD01_FINISHED variant=$variant stage=$stage"
