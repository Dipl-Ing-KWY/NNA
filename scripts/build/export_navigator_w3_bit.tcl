# Inspect a routed W3 checkpoint without hardware access. BIT also emits a .bit.
# The separate XSA is a pre-synthesis PS handoff and carries no bitstream.
if {!(($argc == 4 && [lindex $argv 0] eq "CHECK") ||
      ($argc == 5 && [lindex $argv 0] eq "BIT"))} {
    error {usage: CHECK routed.dcp sha256 new_dir | BIT routed.dcp sha256 new_dir check_dir/checked.txt}
}
lassign $argv action checkpoint expected out receipt
set root [file normalize [file join [file dirname [info script]] ../..]]
set checkpoint [file normalize $checkpoint]
set out [file normalize $out]
if {![string match "2025.2*" [version -short]] || ![file isfile $checkpoint] || [file exists $out]} {
    error "requires Vivado 2025.2, a routed DCP and a fresh output directory"
}
set actual [string trim [exec python -B -c {import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())} $checkpoint]]
if {![string equal -nocase $expected $actual]} {error "checkpoint SHA-256 mismatch"}
proc one {items name} {
    if {[llength $items] != 1} {error "expected exactly one $name; found $items"}
    return [lindex $items 0]
}
proc contents {path} {
    set f [open $path r]
    set result [read $f]
    close $f
    return $result
}
set version_tag [string trim [exec python -B -c {import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())} [info script]]]
set key "CHECKED $actual $version_tag"
if {$action eq "BIT" && [string trim [contents $receipt]] ne $key} {
    error "missing CHECK receipt for this DCP and export script"
}
file mkdir $out
open_checkpoint $checkpoint
proc ps_pin {name} {
    global ps
    set matches {}
    foreach pin [get_pins -of_objects $ps] {
        if {[get_property REF_PIN_NAME $pin] eq $name} {lappend matches $pin}
    }
    return [one $matches $name]
}
proc trace_driver {pin} {
    set net [get_nets -segments -of_objects $pin]
    return [get_pins -leaf -of_objects $net -filter {DIRECTION == OUT}]
}
if {[get_property PART [current_design]] ne "xc7z020clg400-2"} {error "wrong part"}
set ps [one [get_cells -hier -filter {REF_NAME == PS7}] PS7]
set clk [one [get_clocks clk_fpga_0] FCLK0]
if {abs([get_property PERIOD $clk]-10)>0.0001} {error "not 100 MHz"}
set log [open [file join $out endpoints.txt] w]
puts $log "DCP $actual"
puts $log "FCLK0 $clk [get_property PERIOD $clk] ns"
foreach name {{FCLKCLK[0]} SAXIHP0ACLK SAXIHP1ACLK SAXIHP2ACLK} {
    set pin [ps_pin $name]
    set clocks [get_clocks -of_objects $pin]
    puts $log "$name $clocks"
    if {$clk ni $clocks} {error "unexpected PS7 clock $name"}
}
set irq [one [trace_driver [ps_pin {IRQF2P[2]}]] IRQ2]
set ff [get_cells -of_objects $irq]
puts $log "IRQF2P_2 $irq"
if {$irq ne "engine/control/irq_reg/Q" || [get_property REF_NAME $ff] ne "FDRE" ||
    $clk ni [get_clocks -of_objects [get_pins -of_objects $ff -filter {REF_PIN_NAME == C}]]} {
    error "missing W3 IRQ register or non-FCLK0 IRQ"
}
foreach name {SAXIHP0ARVALID SAXIHP0AWVALID SAXIHP1ARVALID SAXIHP1AWVALID SAXIHP2ARVALID} {
    set pin [ps_pin $name]
    set sources [all_fanin -flat -startpoints_only -to $pin]
    puts $log "$name starts=$sources"
    if {![llength $sources]} {error "no startpoints for $name"}
    set prefix [lindex {ps_bd/data_axi/ ps_bd/audio_data_axi/ ps_bd/hp2_axi/} [string index $name 6]]
    if {![llength [lsearch -all -glob $sources "${prefix}*"]]} {
        error "unexpected AXI interconnect for $name, expected $prefix"
    }
}
foreach name {SAXIHP2AWVALID SAXIHP2WVALID} {
    set pin [ps_pin $name]
    set drivers [trace_driver $pin]
    set refs [get_property REF_NAME [get_cells -of_objects $drivers]]
    puts $log "$name drivers=$drivers primitive=$refs"
    if {[one $refs $name] ne "GND"} {error "HP2 write not grounded: $name"}
}
foreach bank {bank0_front bank0_back bank1_front bank1_back} {
    set blocks [get_cells -hier -filter "REF_NAME =~ RAMB* && NAME =~ *$bank*"]
    puts $log "$bank RAMB=[llength $blocks] $blocks"
    set types [get_property REF_NAME $blocks]
    if {[llength [lsearch -all -exact $types RAMB36E1]] != 7 ||
        [llength [lsearch -all -exact $types RAMB18E1]] != 1} {
        error "unexpected W3 B storage $bank"
    }
}
set dsps [llength [get_cells -hier -filter {REF_NAME == DSP48E1}]]
puts $log "DSP48E1 $dsps"
if {$dsps != 192} {error "unexpected DSP count"}
close $log
report_route_status -file [file join $out route.rpt]
report_timing_summary -report_unconstrained -file [file join $out timing.rpt]
check_timing -verbose -file [file join $out check_timing.rpt]
report_clocks -file [file join $out clocks.rpt]
report_bus_skew -file [file join $out bus_skew.rpt]
report_cdc -details -file [file join $out cdc.rpt]
report_utilization -file [file join $out utilization.rpt]
report_utilization -hierarchical -file [file join $out hierarchy.rpt]
report_drc -file [file join $out drc.rpt]
set bad [get_drc_violations -quiet -filter {SEVERITY == "Critical Warning" || SEVERITY == "Error"}]
if {[llength $bad]} {error "critical DRC: $bad"}
set route [contents [file join $out route.rpt]]
if {![regexp {# of routable nets\.+\s*:\s+(\d+)} $route -> needed] ||
    ![regexp {# of fully routed nets\.+\s*:\s+(\d+)} $route -> routed] ||
    ![regexp {# of nets with routing errors\.+\s*:\s+(\d+)} $route -> errors] ||
    $needed < 1 || $needed != $routed || $errors != 0} {error "not fully routed"}
set timing [contents [file join $out timing.rpt]]
if {![string match "*All user specified timing constraints are met.*" $timing] ||
    ![regexp {checking no_clock \(0\)} $timing] ||
    ![regexp {checking unconstrained_internal_endpoints \(0\)} $timing]} {
    error "missing clocks, internal endpoints or timing closure"
}
set skew [contents [file join $out bus_skew.rpt]]
if {[string match "*VIOLATED*" $skew] || [regexp -all -line {^Slack \(MET\)} $skew] != 5 ||
    [regexp -all -line {^Requirement: 10\.000ns} $skew] != 5} {error "review five skew groups"}
foreach group {mic_source/capture/fifo_link tx/frames} {
    foreach ptr {rd_pntr wr_pntr} {
        if {![string match "*Endpoint Source:*$group/*gen_cdc_pntr.${ptr}_cdc_inst/*" $skew]} {
            error "missing Gray bus $group $ptr"
        }
    }
}
if {![regexp {Endpoint Source:\s+tx/gray_bclk_reg} $skew]} {error "missing TX Gray bus"}
# Compare all rule/severity/destination triples. The reported representative
# startpoint of a multi-source crossing can vary with placement.
proc cdc_inventory {report} {
    set endpoints {}
    foreach line [split $report "\n"] {
        if {[regexp {^\s*\d+\s+(CDC-\d+)\s+(\w+)\s+.*\s+(\S+)\s*$} $line -> rule severity pin]} {
            lappend endpoints [list $rule $severity $pin]
        }
    }
    return [lsort $endpoints]
}
set reference [file join $root reports P9-T04 20261128-navigator-playback hardware playback_cdc.rpt]
set endpoints [cdc_inventory [contents [file join $out cdc.rpt]]]
if {[llength $endpoints] != 253 || $endpoints ne [cdc_inventory [contents $reference]]} {
    error "CDC endpoints differ from playback inventory; investigate"
}
set checks [contents [file join $out check_timing.rpt]]
foreach category {no_clock constant_clock pulse_width_clock unconstrained_internal_endpoints
                  multiple_clock generated_clocks loops partial_input_delay partial_output_delay latch_loops} {
    if {[string first "checking $category (0)" $checks] < 0} {error "check_timing: $category"}
}
foreach category {no_input_delay no_output_delay} {
    if {[string first "checking $category (2)" $checks] < 0} {error "external I/O timing changed"}
}
foreach pin {aud_scl aud_sda} {
    if {[regexp -all -line "^\[ \\t\]*$pin\[ \\t\]*$" $checks] != 2} {
        error "review external delay inventory for $pin"
    }
}
puts "Inherited audio CDC inventory: 253 endpoints, including two CDC-10. External delays missing: aud_scl/aud_sda."
if {$action eq "CHECK"} {
    set f [open [file join $out checked.txt] w]
    puts $f $key
    close $f
}
puts "W3_ROUTED_CHECK_OK: $actual $needed nets, FCLK0=100MHz. Review CDC and external timing separately."
if {$action eq "BIT"} {
    write_bitstream [file join $out navigator_w3_p1.bit]
}
close_design
