#!/usr/bin/env python3
"""Exercise the actual staged PS script with isolated Tcl command doubles."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time
import tkinter

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "build/w3-matrix"
CONSENT = "--owner-approved-exclusive-cold-jtag-no-sd"
ORDER = ("--cold", "--fsbl-exit", "--hold-cpu1", "--tail", "--stage", "--observe")
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tests/dma/board"))
from test_w0_ps_entry_transition import DEBUGGER

MODEL = "rename puts real_puts\n" + DEBUGGER +  r"""
array set words {
    0xe358 0xe3a0333e 0xe35c 0xe307167b 0xe360 0xe5932258 0xe364 0xe347167b
    0xe368 0xe3c2220f 0xe36c 0xe5832258 0xe370 0xe5831004 0xe374 0xeb000013
    0xf8000258 0
    0x00017e00 0xf8000c06 0x00017e3c 0xf8f00c06
    0xf8000240 15 0xf8000900 0 0xf8007000 0x40000000 0xf800700c 0
    0xf8f00000 3 0xf8f00004 0x511 0xf8f00040 0x100000 0xf8f00044 0xffe00000
    0xf8f00628 0 0xf8007014 0x40000000 0xf8003000 0 0xf8003d00 0 0xf8003e00 0x70
    0xe34c 0xe593300c 0xe350 0xe3130004 0xe354 0x1a000015 0xe3b0 0xebffd208
}
for {set i 0} {$i<8} {incr i} {set words([format 0x%08x [expr {0xf8003100+8*$i}]]) 0}
set eos {FPGA is not configured}
set pc 0
set r3 0xf8007000
set corrupt 0
set badReport 0
set running 0
set resumes 0
set writes 0
set handoffs 0
set lateDone 0
set expire 0
set cpuCable 210512180081
proc jtag {args} {
    if {$::chain ne {210512180081 23727093}} {return {}}
    return [list [dict create idcode 23727093 jtag_cable_serial 210512180081]]
}
proc targets {args} {
    if {[lindex $args 0] eq "-target-properties"} {
        return [list [dict create jtag_cable_serial $::cpuCable]]
    }
}
set lostReset 0
proc connect {args} {
    if {$args ne {-url tcp:localhost:3121}} {error {use existing local service only}}
    incr ::connection_count
}
proc bplist {} {return {No breakpoints currently set from this session}}
proc fpga {arg} {if {$arg ne "-state"} {error {PL programming forbidden}}; return $::eos}
proc dow {file} {if {[file tail $file] ne "clock-only-fsbl.elf"} {error {non-FSBL}}}
proc bpadd {opt addr args} {set ::bp $addr}
proc con {args} {
    incr ::resumes
    set ::pc $::bp
    if {$::pc == 0xe34c} {set ::words(0xf800000c) 0}
    if {$::pc == 0xe3c8} {set ::words(0xf800000c) 1}
    if {$::pc == $::stopPC} {
        set ::running 1
        if {$::lostReset} {set ::words(0xf8000240) 0}
    }
}
proc mrd {args} {
    set addr [lindex $args end-1]
    if {[lsearch -exact $args -bin] >= 0} {
        if {$addr < 0x08000000 || $addr > 0x08200000} {error {read outside image}}
        set n [expr {4*[lindex $args end]}]
        if {$addr == 0x08200000 && $::running} {
            set fields [lrepeat [expr {$n/4}] 0]
            foreach {idx v} {0 0x57335231 1 2 5 -1 6 63 11 0x08000000 12 99999999 42 15 48 1 49 10 50 1 51 3} {
                lset fields $idx $v
            }
            lset fields 15 $::badReport
            return [binary format i* $fields]
        }
        if {$::corrupt} {return x}
        if {[string length $::ram($addr)] != $n} {error {read size}}
        return $::ram($addr)
    }
    if {$::expire && $addr == 0xf8003138} {set ::w0cold::deadline 0}
    if {![info exists ::words($addr)]} {error "non-whitelisted access $addr"}
    return [format {%08x: %08x} $addr $::words($addr)]
}
rename mwr old_mwr
proc mwr {args} {
    set addr [lindex $args end-1]
    set val [lindex $args end]
    if {[lsearch -exact $args -bin] >= 0} {
        if {$::pc != 0xe3e4 || $::words(0xf8000244) != 0x22 ||
            $addr < 0x08000000 || $addr+4*$val > 0x08201000 || $val > 8192} {error {DDR contract}}
        set f [open [lindex $args end-2] rb]
        set ::ram($addr) [read $f]
        close $f
        if {[string length $::ram($addr)] != $val*4} {error {write size}}
        incr ::writes
        return
    }
    old_mwr {*}$args
}
rename rrd old_rrd
proc rrd {opt reg args} {
    if {$reg eq "r3"} {return [format {r3: %08x} $::r3]}
    return "[old_rrd $opt $reg {*}$args] scr: 0"
}
rename rwr old_rwr
proc rwr {reg value} {
    if {$reg eq "pc"} {incr ::handoffs; set ::pc $value; return}
    old_rwr $reg $value
}
rename stpi old_stpi
proc stpi {args} {
    if {$::pc == 0xe34c} {set ::r3 [expr {$::lateDone ? 4 : 0}]}
    old_stpi {*}$args
}
proc puts {args} {
    if {[lindex $args 0] eq "-nonewline"} {return [real_puts {*}$args]}
    lappend ::messages [lindex $args end]
}
rename exec {}
proc exec {args} {
    if {[lrange $args 0 3] ne {D:/Python/python.exe -I -B -c}} {error {unexpected host call}}
    return [local_sha [lindex $args end]]
}
"""


def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def run(folder):
    arm = Path(folder).resolve()
    if arm.parent != WORK.resolve():
        raise ValueError("use local copy")
    source = arm / "PS-only"
    scratch = WORK / ("tcl-test-" + str(time.time_ns()))
    result = {}
    negative = {
        "early-lock": (1, "set words(0xf800000c) 1"), "foreign-cpu": (0, "set cpuCable 999999999999"), "session": (1, ""), "branch": (1, "set words(0xe374) 0"),
        "deadline": (2, "set expire 1"), "isolation-lost": (5, "set lostReset 1"),
        "no-owner": (0, ""), "wrong-target": (0, "set chain bad"),
        "configured": (0, "set eos configured"), "wrong-boot": (0, "set words(0xf800025c) 5"),
        "bad-clock": (0, "set words(0xf8000170) 0"), "sticky": (1, "set words(0xf800700c) 4"),
        "late-sticky": (1, "set lateDone 1"), "wrong-reset": (1, "set words(0xf8000240) 0"),
        "busy": (2, "set words(0xf8003110) 1"), "cpu1-fail": (2, "set drop_reset 1"),
        "bad-ttbr": (3, "set words(0x00014000) 0"), "step": (3, "set corrupt_step 0xe3cc"),
        "L2": (4, "set words(0xf8f02100) 1"), "short-stage": (4, "set corrupt 1"),
        "changed-memory": (5, "set corrupt 1"), "bad-report": (5, "set badReport 1"),
        "hash": (0, ""), "out-of-order": (0, ""), "program": (0, ""),
        "replay": (1, ""), "ps-only": (6, "")
    }
    for case, (at, injection) in negative.items():
        dest = scratch / case / "PS-only"
        shutil.copytree(source, dest)
        t = tkinter.Tcl()
        t.createcommand("local_sha", digest)
        t.eval(MODEL)
        t.setvar("script", (dest / "observe.tcl").as_posix())
        for i, stage in enumerate(ORDER):
            if i == at:
                t.eval(injection)
                if case == "hash":
                    (dest / "FFN3-0.bin").write_bytes(b"bad")
                stage = {"program": "--program", "out-of-order": "--observe",
                         "replay": "--cold"}.get(case, stage)
            session = "b" * 32 if case == "session" and i == 1 else "a" * 32
            t.setvar("argv", (stage,) if case == "no-owner" else (stage, CONSENT, session))
            t.eval("source $script")
            rejected = int(t.getvar("status"))
            msg = t.eval("lindex $messages end")
            if rejected != int(i == at):
                raise ValueError((case, stage, msg))
            if rejected:
                break
        val = {v: int(t.getvar(v)) for v in ("resumes", "connection_count", "writes", "handoffs")}
        if ((case in ("hash", "no-owner", "program", "out-of-order") and val["connection_count"])
                or (at < 4 and val["writes"]) or (at < 6 and case not in ("bad-report", "isolation-lost") and val["handoffs"])
                or (case == "deadline" and int(t.eval("llength [lsearch -all -index 0 $mutations mwr]")))
                or (case == "cpu1-fail" and t.eval("set words(0xf800000c)") != "1")
                or (case == "ps-only" and (val["handoffs"] != 1 or val["resumes"] != 3 or
                    int(t.eval("llength [lsearch -all -index 0 $mutations mwr]")) != 4))):
            raise ValueError((case, val, t.eval("set mutations")))
        result[case] = dict(**val, refused=bool(rejected), last_step=stage)
    evidence = dict(scope="TCL_DOUBLES_ONLY", board_tested=False, deployable=False,
                    script=digest(source / "observe.tcl"), test=digest(__file__), cases=result)
    (arm / "tcl-check.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print("Tcl doubles", len(result), "cases", evidence["script"])


if __name__ == "__main__":
    run(sys.argv[1])
