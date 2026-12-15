# J4 G0, paired r03 only. Default inventory is plain Tcl and needs no Vivado.
# --report is for a clean, offline Vivado 2025.2 environment only. The caller
# must verify that no initialization script starts services. No edits to design.
set g0_rows {}
set ps ps/ps7/inst/PS7_i
set pl board_plane/platform
set ext ps/ps_reset/U0/EXT_LPF/ACTIVE_LOW_EXT.ACT_LO_EXT
foreach {kind prefix maxbit} {EMIOGPIOO {} 31 EMIOGPIOTN dir_ 63} {
    for {set i 0} {$i <= $maxbit} {incr i} {
        set src [format {%s/%s[%d]} $ps $kind $i]
        foreach role {meta sync sample} {
            set ff($role) [format {%s/%s%s_reg[%d]} $pl $prefix $role $i]
        }
        lappend g0_rows [list inbound $src $ff(meta)/D]
        lappend g0_rows [list resolution $ff(meta)/C $ff(sync)/D]
        lappend g0_rows [list sampling $ff(sync)/C $ff(sample)/D]
    }
}
for {set i 32} {$i < 64} {incr i} {
    lappend g0_rows [list return [format {%s/gpio_i_reg[%d]/C} $pl $i] [format {%s/EMIOGPIOI[%d]} $ps $i]]
}
set source [format {%s/FCLKRESETN[0]} $ps]
for {set i 0} {$i < 4} {incr i} {
    set reg [format {%s/syncstages_ff_reg[%d]} $ext $i]
    lappend g0_rows [list reset $source $reg/D]
    set source $reg/C
}
if {[llength $g0_rows] != 324 || [llength [lsort -unique $g0_rows]] != 324} {error "pin inventory"}
if {$argv eq "--pins"} {return $g0_rows}
if {$argv eq "--inventory"} {
    foreach row $g0_rows {puts [join $row "\t"]}
    exit 0
}
if {$argv ne "--report" || [llength [info commands open_checkpoint]] == 0} {error "inventory or clean STA only"}
if {[version -short] ne "2025.2"} {error "Vivado version mismatch"}
set root [file normalize [file join [file dirname [info script]] ../..]]
set location [file normalize [pwd]]
if {![string equal -nocase [file dirname $location] [file join $root build g0-sta]] ||
    [file exists boundary.tsv]} {error "new build/g0-sta/<run> required"}
set dcp [file normalize [file join $root ../NNA-J3/build/j3/r03/post/routed.dcp]]
set digest [exec D:/Python/python.exe -I -B -c {import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())} $dcp]
if {$digest ne "9eb6eee0abbfd54db18c8d4d66f9f65c6c72922d025a8165ec569bb0610dadc9"} {error "wrong DCP"}
open_checkpoint $dcp
set clk [get_clocks]
if {[get_property PART [current_design]] ne "xc7z020clg400-2" || [llength $clk] != 1 ||
    [get_property NAME $clk] ne "clk_fpga_0" || abs([get_property PERIOD $clk] - 10.0) > 0.0001} {
    error "part or clock mismatch"
}
proc g0_pin {name} {
    set item [get_pins -quiet [list $name]]
    if {[llength $item] != 1 || [get_property NAME $item] ne $name} {error "pin mismatch $name"}
    return $item
}
set f [open boundary.tsv {WRONLY CREAT EXCL}]
puts $f "kind\tfrom\tto\tcorner\tdata_ns\tslack\tstart_reported\tend_reported"
set missing 0
foreach row $g0_rows {
    lassign $row kind source sink
    set from [g0_pin $source]
    set to [g0_pin $sink]
    foreach corner {max min} {
        set data [list $kind $source $sink $corner]
        set path [get_timing_paths -quiet -from $from -to $to -delay_type $corner -max_paths 1]
        if {[llength $path] != 1} {
            incr missing
            lappend data MISSING NA NA NA
        } else {
            foreach prop {DATAPATH_DELAY SLACK STARTPOINT_PIN ENDPOINT_PIN} {
                lappend data [get_property $prop $path]
            }
        }
        puts $f [join $data "\t"]
    }
}
close $f
set ram {board_plane/accelerator/engine/pd/core/a_high/row_bank[0].mem_reg}
set leaf [get_cells -quiet [list $ram]]
if {[llength $leaf] != 1 || [get_property NAME $leaf] ne $ram} {error "skew branch BRAM"}
foreach corner {max min} {
    report_timing -from $leaf -delay_type $corner -max_paths 20 -path_type full_clock_expanded -file from_bram_$corner.rpt
    report_timing -to $leaf -delay_type $corner -max_paths 20 -path_type full_clock_expanded -file to_bram_$corner.rpt
}
report_timing_summary -report_unconstrained -file summary.rpt
report_exceptions -file exceptions.rpt
report_cdc -details -file cdc.rpt
report_drc -file drc.rpt
puts "G0 STA queries only. Missing=$missing. Review unmatched pins, unbounded slack, skew and PS capture separately. HOLD."
close_project
if {$missing != 0} {error "incomplete boundary timing, $missing missing rows"}
exit
