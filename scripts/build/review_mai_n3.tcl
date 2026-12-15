# Open the selected routed N3 checkpoint without changing constraints or hardware.
if {[version -short] ne "2025.2" || $argc != 1} {error "Vivado 2025.2 and one routed DCP required"}
set base [file normalize [file join [file dirname [info script]] ../..]]
set work [file normalize [pwd]]
if {![string equal -nocase [file dirname $work] [file join $base build n3-review]] ||
    [file exists native_paths.tsv]} {error "fresh build/n3-review/<id> required"}
set dcp [file normalize [lindex $argv 0]]
if {![string equal -nocase [string range $dcp 0 [string length $base]] "$base/"] ||
    [file tail $dcp] ne "routed.dcp"} {error "unexpected DCP"}
set argv --pins
source [file join $base scripts build audit_mai_g0_paths.tcl]
set queries {}
foreach row $g0_rows {
    if {[lindex $row 0] ne "return"} {lappend queries $row}
}
if {[llength $queries] != 292} {error "incorrect query inventory"}
set_param general.maxThreads 2
open_checkpoint $dcp
set clk [get_clocks]
if {[get_property PART [current_design]] ne "xc7z020clg400-2" || [llength $clk] != 1 ||
    [get_property NAME $clk] ne "clk_fpga_0" || abs([get_property PERIOD $clk]-10.0)>0.0001} {
    error "unexpected part/clock"
}
set log [open gaps.txt {WRONLY CREAT EXCL}]
proc note_gap {message} {global log; puts $log $message; flush $log}
report_timing_summary -report_unconstrained -max_paths 100 -file deep_timing.rpt
report_cdc -details -file cdc.rpt
report_drc -file drc.rpt
report_clocks -file clocks.rpt
report_route_status -file route.rpt
report_clock_interaction -file interaction.rpt
if {[catch {report_exceptions -file exceptions.rpt} err]} {note_gap "exceptions: $err"}
# Find the actual return mux fan-in and AFI endpoints in this checkpoint.
# A PS pin can have a routed path but no defined setup/hold requirement.
# Do not convert an empty path or infinite slack into a passing constraint.
set side [open sideband.tsv {WRONLY CREAT EXCL}]
puts $side "group\tpin\tcorner\tdata_ns\tslack\tfrom\tto\tcone_size"
proc side_port {kind name direction} {
    global side
    set obj [get_pins -quiet [list $name]]
    if {[llength $obj] != 1 || [get_property NAME $obj] ne $name} {
        note_gap "side pin $name"; return
    }
    if {$direction eq "to"} {
        set cone [all_fanin -quiet -flat -startpoints_only -to $obj]
    } else {
        set cone [all_fanout -quiet -flat -endpoints_only -from $obj]
    }
    if {![llength $cone]} {note_gap "side cone $name"}
    foreach corner {max min} {
        set timing {}
        if {[catch {
            set timing [get_timing_paths -quiet -$direction $obj -delay_type $corner -max_paths 1]
        } err]} {note_gap "side $name $err"}
        set data [list $kind $name $corner]
        if {[llength $timing] == 1} {
            foreach prop {DATAPATH_DELAY SLACK STARTPOINT_PIN ENDPOINT_PIN} {
                set v [get_property -quiet $prop $timing]
                if {$v eq ""} {set v NA}
                lappend data $v
            }
        } else {
            lappend data MISSING NA NA NA
        }
        lappend data [llength $cone]
        puts $side [join $data "\t"]
    }
}
for {set bit 32} {$bit < 64} {incr bit} {
    side_port return [format {%s/EMIOGPIOI[%d]} $ps $bit] to
}
foreach h {0 2} {
    foreach {sig width} {RACOUNT 3 RCOUNT 8 WACOUNT 6 WCOUNT 8} {
        for {set bit 0} {$bit < $width} {incr bit} {
            side_port hp$h [format {%s/SAXIHP%d%s[%d]} $ps $h $sig $bit] from
        }
    }
}
side_port irq [format {%s/IRQF2P[2]} $ps] to
close $side
set tree [open clock_tree.tsv {WRONLY CREAT EXCL}]
set branch_rams {}
foreach cell [get_cells -hier -filter {REF_NAME == BUFG || REF_NAME == BUFGCTRL}] {
    set loc [get_property LOC $cell]
    set out [get_pins -of_objects $cell -filter {DIRECTION == OUT}]
    set nets [get_nets -segments -of_objects $out]
    set loads [get_pins -leaf -of_objects $nets -filter {DIRECTION == IN}]
    set names [lsort -unique [get_property NAME $loads]]
    puts $tree "BUFG\t$loc\t$cell\t[llength $names]"
    foreach name $names {
        puts $tree "LOAD\t$loc\t$name"
        if {[llength $names] < 100 && [regexp {^(.+)/CLK(ARDCLK|BWRCLK)$} $name all ram]} {
            lappend branch_rams $ram
        }
    }
}
close $tree
set n 0
foreach name [lsort -unique $branch_rams] {
    incr n
    set r [get_cells -quiet [list $name]]
    if {[llength $r] != 1} {note_gap "branch RAM $name"; continue}
    foreach corner {max min} {
        foreach dir {from to} {
            if {[catch {
                report_timing -$dir $r -delay_type $corner -max_paths 10 -path_type full_clock_expanded \
                    -file [format {ram%d_%s_%s.rpt} $n $dir $corner]
            } err]} {note_gap "RAM $name $dir $corner: $err"}
        }
    }
}
set cones [open guard_fanin.tsv {WRONLY CREAT EXCL}]
foreach leaf {board_plane/accelerator/isolated_reg board_plane/accelerator/online_reg board_plane/platform/failed_reg} {
    set obj [get_cells -quiet $leaf]
    if {[llength $obj] != 1} {note_gap "missing guard latch $leaf"; continue}
    foreach ending {D CE R S} {
        set pin [get_pins -quiet $leaf/$ending]
        if {[llength $pin] != 1} {continue}
        set fan [all_fanin -quiet -flat -startpoints_only -to $pin]
        if {[llength $fan]} {
            foreach name [lsort -unique [get_property NAME $fan]] {
                puts $cones "$pin\t$name"
            }
        }
    }
}
close $cones
puts "N3_REVIEW_CONES"
set f [open native_paths.tsv {WRONLY CREAT EXCL}]
puts $f "kind\tfrom\tto\tcorner\tdata_ns\tslack\tstart_reported\tend_reported"
set missing 0
set count 0
set rising {}
foreach row $queries {
    lassign $row kind source sink
    set from [get_pins -quiet [list $source]]
    set to [get_pins -quiet [list $sink]]
    set unique [expr {[llength $from] == 1 && [llength $to] == 1 &&
                      [get_property NAME $from] eq $source && [get_property NAME $to] eq $sink}]
    if {!$unique} {note_gap "pin mismatch $row"}
    if {$unique && $kind eq "sampling" && ([string first "dir_sync_reg" $source]>=0 ||
         [regexp {sync_reg\[(2[4-9]|3[01])\]} $source])} {lappend rising [lindex $from 0]}
    foreach corner {max min} {
        incr count
        set data [list $kind $source $sink $corner]
        set path {}
        if {$unique && [catch {
            set path [get_timing_paths -quiet -from $from -to $to -delay_type $corner -max_paths 1]
        } err]} {note_gap "timing $row $corner: $err"}
        if {[llength $path] != 1} {
            incr missing
            lappend data MISSING NA NA NA
        } else {
            foreach prop {DATAPATH_DELAY SLACK STARTPOINT_PIN ENDPOINT_PIN} {
                set v [get_property -quiet $prop $path]
                if {$v eq ""} {set v NA}
                lappend data $v
            }
        }
        puts $f [join $data "\t"]
    }
    if {$count % 64 == 0} {flush $f; puts "N3_REVIEW_PATHS $count missing=$missing"}
}
close $f
puts "N3_REVIEW_REVOKE_SOURCES [llength $rising]"
if {[llength $rising] == 72} {
    foreach corner {max min} {
        if {[catch {report_timing -from $rising -delay_type $corner -max_paths 20 \
             -path_type full_clock_expanded -file guard_$corner.rpt} err]} {note_gap "guard $corner: $err"}
    }
} else {note_gap "sync authorization sources missing"}
close $log
puts "N3_REVIEW_COMPLETE count=$count missing=$missing deployable=false"
close_project
exit
