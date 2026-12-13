#!/usr/bin/env python3
"""System-level cut points on the same Tcl executables. No debugger or board."""
import json
from pathlib import Path
import shutil
import sys

sys.dont_write_bytecode = True
from test_w3_ps_batch import fresh_tcl, ENTRY_ARGS, IDENTITY_ARGS, WORK, sha
from replay_w3_ps_identity import COMMANDS

# Apply one fault at the model boundary. Record any target command after that
# point independently of the driver's own event log and deadline checks.
INTERCEPT = r"""
set action {}
set sequence 0
set seen {}
set after_failure {}
set matchIndex 0
set selected {}
set inject {}
set failClose 0
set closed 0
set logFault {}
set observedStage {}
proc trigger {note} {
    set ::seen $note
    set ::observedStage $::batchStage
}
if {![llength [info procs stop]]} {proc stop {} {error {unexpected model stop}}}
foreach cmd {connect jtag targets mrd mwr rrd rwr state stop stpi con dow bplist bpadd fpga configparams disconnect} {
    rename $cmd underlying_$cmd
    interp alias {} $cmd {} cut $cmd
}
proc cut {cmd args} {
    if {$cmd eq "disconnect"} {
        incr ::closed
    } elseif {$::seen ne {}} {lappend ::after_failure [list $cmd {*}$args]}
    incr ::sequence
    set request [list $cmd {*}$args]
    if {$::seen eq {} && (($::matchIndex && $::sequence == $::matchIndex) ||
        ($::selected ne {} && [expr $::selected]))} {
        trigger $request
        switch -- $::action {
            timeout {error "injected timeout: $cmd"}
            error {error "first \u0001 failure\nat \"$cmd\""}
            sticky {return {F800700C: 00000004}}
            malformed {return $::inject}
        }
        set value [underlying_$cmd {*}$args]
        switch -- $::action {
            late {set ::deadline 0}
            total {set ::batchOverall 0}
            backwards {incr ::batchLastTime 100000}
            corrupt {
                binary scan $value c c
                return [string replace $value 0 0 [binary format c [expr {$c ^ 1}]]]
            }
            short {return [string range $value 0 end-1]}
            default {error {unknown test action}}
        }
        return $value
    }
    if {$cmd eq "disconnect" && $::failClose} {error {second failure}}
    underlying_$cmd {*}$args
}
rename puts model_output
proc puts {args} {
    set line [lindex $args end]
    if {$::logFault ne {} && $::seen eq {} && [string first $::logFault $line] >= 0} {
        trigger {log unavailable}
        error {log unavailable}
    }
    if {[lindex $args 0] eq "stderr"} {lappend ::recordedErrors $line; return}
    model_output {*}$args
}
"""
# Variables in each condition are resolved in the intercept procedure itself.


def demand(ok, details):
    if not ok:
        raise ValueError(details)


def injection(folder, name, action, field=False, when="", ordinal=0, value="", log="", close=False):
    base = folder / "identity" if field else folder
    dest = folder / "limits" / name
    shutil.copytree(base / "PS-only", dest / "PS-only")
    shutil.copyfile(base / "entry.sha256", dest / "entry.sha256")
    t = fresh_tcl(dest)
    t.eval(INTERCEPT)
    for var, v in dict(action=action, matchIndex=ordinal, selected=when, inject=value,
                       logFault=log, failClose=int(close)).items():
        t.setvar(var, v)
    t.setvar("argv", IDENTITY_ARGS if field else ENTRY_ARGS)
    t.eval("source $script")
    path = dest / "w3-ps-custody"
    rc = int(t.getvar("status"))
    seen = t.eval("set seen").replace(dest.as_posix(), "<test>")
    demand(seen and rc != 0 and not t.eval("set after_failure"), (name, rc, seen, t.eval("set after_failure")))
    demand(int(t.getvar("closed")) == 1 and not list(path.glob("*.complete")) and
           not list(path.glob("*.done")), (name, "cleanup"))
    rows = [json.loads(row) for row in (path / "batch.jsonl").read_bytes().splitlines()]
    failures = [r for r in rows if r["event"] == "stop"]
    if log not in ('"event":"disconnect_ok"', '"event":"complete"'):
        demand(len(failures) == 1 and failures[0]["first_error"] and
               rows[-1]["first_error"] == failures[0]["first_error"], (name, "missing first error"))
    if close:
        demand("first \x01 failure" in rows[-1]["first_error"] and
               rows[-1]["disconnect"] == "failed", (name, "close hid first error"))
    if field and ordinal:
        demand(t.splitlist(seen) == COMMANDS[ordinal-1], (name, seen))
    return dict(rc=rc, target_after_fault=0, stage=t.eval("set observedStage"), fault=seen,
                disconnect_attempts=1, completion=False, final_event=rows[-1]["event"],
                first_error=rows[-1]["first_error"])


def main():
    arm = Path(sys.argv[1]).resolve()
    demand(arm.parent == WORK.resolve() and arm.name.startswith("batch-"), "isolated run")
    cases = {}

    def add(name, action, **kw):
        cases[name] = injection(arm, name, action, **kw)

    for i, command in enumerate(COMMANDS, 1):
        for fault in ("late", "error"):
            add(f"identity-{i:02}-{command[0]}-{fault}", fault, field=True, ordinal=i)
    for i, raw in enumerate(("F8000258: 00000000", "F800025C: 0", "F800025C: ????????",
                             "F800025C: 00000000\nF8000260: 00000000")):
        add("bad-ap0-"+str(i), "malformed", field=True, ordinal=10, value=raw)
    for event in ("pass", "disconnect_start", "disconnect_ok", "complete"):
        add("lost-log-"+event, "log", field=True, log='"event":"' + event + '"')
    for gate in ("--cold", "--fsbl-exit", "--hold-cpu1", "--tail", "--stage", "--observe"):
        add("late"+gate, "late", when=f'$::batchStage eq "{gate}"')
    for label, args in [("breakpoint", "con -block -timeout 8"), ("step", "stpi -timeout 3000")]:
        add(label, "timeout", when=f'$request eq "{args}"')
    for kind in ("total", "backwards"):
        add(kind, kind, when='$::batchStage eq "--tail"')
    for gate in ("--stage", "--observe"):
        add("changed"+gate, "corrupt", when=f'$::batchStage eq "{gate}" && $cmd eq "mrd" && "-bin" in $args')
    add("short-report", "short", when='$::running && $cmd eq "mrd" && "-bin" in $args')
    for label, kind in [("sticky-then-low", "sticky"), ("unknown-done", "malformed")]:
        add(label, kind, when='$cmd eq "mrd" && [lindex $args end-1] == 0xf800700c', value="unknown")
    add("reset-response", "late", when='$cmd eq "mwr" && [lindex $args end-1] == 0xf8000244')
    add("unlock-error", "error", when='$cmd eq "mwr" && [lindex $args end-1] == 0xf8000008', close=True)
    # Frozen single-step behavior differs intentionally from the six-gate policy.
    from stage_w3_ps_batch import FROZEN
    legacy = {}
    for name, source in [("prior", FROZEN), ("current", arm / "PS-only")]:
        local = arm / "limits" / ("standalone-" + name)
        shutil.copytree(source, local / "PS-only")
        t = fresh_tcl(local)
        t.setvar("words(0xf800700c)", 4)
        t.eval("rename puts legacy_output; proc puts {args} {if {[lindex $args 0] ne {stderr}} {legacy_output {*}$args}}")
        rc = []
        for step in ("--cold", "--fsbl-exit"):
            t.setvar("argv", (step, "--owner-approved-exclusive-cold-jtag-no-sd", "f"*32))
            t.eval("source $script")
            rc.append(int(t.getvar("status")))
        demand(rc == [0, 1] and int(t.getvar("writes")) == 0, (name, rc))
        legacy[name] = dict(script=sha(source / "observe.tcl"), rc=rc, writes=0)
    data = dict(legacy_sticky=legacy, scope="HOST_ONLY_FAULT_INJECTION", board_tested=False, deployable=False, cases=cases,
                entry=sha(arm/"PS-only/observe.tcl"), identity=sha(arm/"identity/PS-only/observe.tcl"),
                test=sha(Path(__file__)))
    with (arm / "limits-check.json").open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    print("HOST_LIMITS_OK", len(cases))


if __name__ == "__main__":
    main()
