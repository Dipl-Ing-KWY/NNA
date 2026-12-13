#!/usr/bin/env python3
"""Exercise both identity scripts with a strict interpreter and no debugger."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tkinter

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "build/w3-matrix"
PROBE = ("--identify-ps", "--owner-approved-identity-only-cold-jtag-no-sd", "d" * 32)
BATCH = ("--batch-ps", "--owner-approved-single-session-ps-only-cold-jtag-no-sd", "d" * 32)
LEGACY = ("--cold", "--owner-approved-exclusive-cold-jtag-no-sd", "d" * 32)
COMMANDS = [
    ("connect", "-url", "tcp:localhost:3121"),
    ("jtag", "targets", "-target-properties"),
    ("targets", "-target-properties", "-filter", 'name =~ "*Cortex-A9*#0"'),
    ("targets", "-target-properties", "-filter", 'name == "APU"'),
    ("targets", "-target-properties", "-filter", 'name =~ "*xc7z020*"'),
    ("configparams", "force-mem-accesses"),
    ("targets", "-set", "-filter", 'name =~ "*xc7z020*"'),
    ("fpga", "-state"),
    ("targets", "-set", "-filter", 'name == "APU"'),
    ("mrd", "-address-space", "AP0", "-size", "w", "0xf800025c", "1"),
    ("disconnect",),
]
TARGET = "{jtag_cable_serial 210512180081}"
RESULTS = ["tcf-test", "{idcode 23727093 jtag_cable_serial 210512180081}",
           TARGET, TARGET, TARGET, "0", "", "FPGA is not configured", "",
           "F800025C: 00000000", ""]
TEST = r"""
rename socket {}
proc exit {rc} {set ::status $rc}
rename puts original_puts
proc puts {args} {
    if {[llength $args] == 1} {lappend ::log [lindex $args 0]; return}
    if {[lindex $args 0] eq "stderr"} {lappend ::errors [lindex $args 1]; return}
    original_puts {*}$args
}
set log {}
set errors {}
foreach cmd {connect jtag targets configparams fpga mrd disconnect} {
    interp alias {} $cmd {} simulated $cmd
}
"""


def check(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay(folder, case, args=PROBE):
    workspace = folder / ("trace-" + case)
    entry = workspace / "PS-only/observe.tcl"
    entry.parent.mkdir(parents=True)
    shutil.copyfile(folder / "PS-only/observe.tcl", entry)
    shutil.copyfile(folder / "entry.sha256", workspace / "entry.sha256")
    if case == "changed":
        with entry.open("ab") as f:
            f.write(b"\n# modified\n")
    t = tkinter.Tcl()
    t.eval(TEST)
    calls = []

    def respond(*cmd):
        i = len(calls)
        calls.append(cmd)
        if i >= len(COMMANDS) or cmd != COMMANDS[i]:
            raise RuntimeError(cmd)
        return RESULTS[i]

    # Tcl's ordinary local Python hash command is intentionally exercised.
    t.createcommand("simulated", respond)
    t.setvar("argv", args)
    t.setvar("script", entry.as_posix())
    t.eval("source $script")
    rc = int(t.getvar("status"))
    history = workspace / "w3-ps-custody"
    log = list(t.getvar("log"))
    errors = list(t.getvar("errors"))
    record = dict(commands=calls, status=rc, console=log, errors=errors,
                  observed_script=sha(entry), case=case)
    if case != "valid":
        check(rc != 0 and not calls and not history.exists(), record)
        return record
    check(rc == 0 and not errors and calls == COMMANDS, record)
    check({f.name for f in history.iterdir()} == {"0.started", "batch.jsonl", "identify.complete"},
          "receipt scope")
    rows = [json.loads(row) for row in (history / "batch.jsonl").read_bytes().splitlines()]
    check([r["event"] for r in rows] == ["start", "pass", "start", "pass", "disconnect_start",
                                         "disconnect_ok", "complete"], "sequence")
    check(all(r["scope"] == PROBE[0] and r["images"] == {"observe.tcl": sha(entry)} and
              r["session"] == PROBE[2] and not r["first_error"] for r in rows), "history")
    check(rows[-1]["disconnect"] == "ok" and rows[-1]["final_status"] == "COMPLETE", "disconnect")
    before = {f.name: sha(f) for f in history.iterdir()}
    t.eval("source $script")
    check(int(t.getvar("status")) != 0 and calls == COMMANDS and
          before == {f.name: sha(f) for f in history.iterdir()}, "replay")
    record.update(events=rows, replay_denied=True)
    return record


def main():
    directory = Path(sys.argv[1]).resolve()
    check(directory.parent == WORK.resolve() and directory.name.startswith("batch-"), "isolated run")
    identity = directory / "identity"
    data = dict(scope="HOST_ONLY_SIMULATED_TARGETS_REAL_TCL_FILE_HASH", deployable=False,
                board_tested=False, authorization="NONE", real_dma=False, measured_hz=None,
                spec=sha(ROOT / "docs/spec/implementation/NAVIGATOR_W3_PS_SCOPE.md"),
                test=sha(Path(__file__)), batch=replay(directory, "valid"),
                field=[replay(identity, name, args) for name, args in (
                    ("valid", PROBE), ("batch", BATCH), ("legacy", LEGACY), ("changed", PROBE))])
    with (directory / "identity-check.json").open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    print("HOST_IDENTITY_OK 2 transcripts, 2 replay denials, field-only negatives=3")


if __name__ == "__main__":
    main()
