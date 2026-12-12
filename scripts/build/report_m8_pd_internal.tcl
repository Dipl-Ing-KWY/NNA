# External OOC ports have no physical partition pins. Keep both overall and
# register-to-register paths under the original constraints, no exceptions.
# Run from a fresh build directory with one or more routed DCPs as arguments.
if {!$argc} {error "supply routed checkpoints"}
set root [file normalize [file join [file dirname [info script]] ../..]]
set out [file normalize [pwd]]
if {![string equal -nocase [string range "$out/" 0 [string length "$root/build"]] "$root/build/"]} {
    error "work below build/"
}
foreach item $argv {
    set dcp [file normalize $item]
    set label [file tail [file dirname $dcp]]
    set file [file join $out $label-internal.txt]
    if {[file exists $file]} {error "report exists: $file"}
    open_checkpoint $dcp
    if {[llength [get_clocks]] != 1 || [get_property PERIOD [get_clocks compute]] != 10.0} {
        error "unexpected clock set"
    }
    set regs [all_registers -clock [get_clocks compute]]
    if {![llength $regs]} {error "empty register set"}
    set fd [open $file w]
    puts $fd "[version -short] [current_design] [get_property PART [current_design]]"
    puts $fd "[get_clocks] period_ns=[get_property PERIOD [get_clocks compute]] clocked_cells=[llength $regs]"
    foreach scope {overall internal} {
        foreach kind {max min} {
            set args_extra {}
            if {$scope eq "internal"} {set args_extra [list -from $regs -to $regs]}
            set path [get_timing_paths -delay_type $kind -max_paths 1 -nworst 1 {*}$args_extra]
            if {![llength $path]} {error "missing $scope $kind path"}
            puts $fd "$scope $kind [get_property SLACK $path] [get_property STARTPOINT_PIN $path] -> [get_property ENDPOINT_PIN $path]"
        }
    }
    close $fd
    close_design
}
