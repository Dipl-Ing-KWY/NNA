#!/usr/bin/env python3
"""Independent host-only Tcl-model checks for the W3 PS batch entry."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tkinter

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "build/w3-matrix"
SPEC = ROOT / "docs/spec/implementation/NAVIGATOR_W3_PS_BATCH.md"
SCOPE_SPEC = ROOT / "docs/spec/implementation/NAVIGATOR_W3_PS_SCOPE.md"
STAGER = ROOT / "scripts/verification/stage_w3_ps_batch.py"
TEST_PATH = Path(__file__).resolve()
ENTRY_ARGS = ("--batch-ps", "--owner-approved-single-session-ps-only-cold-jtag-no-sd", "a" * 32)
IDENTITY_ARGS = ("--identify-ps", "--owner-approved-identity-only-cold-jtag-no-sd", "b" * 32)
GATES = ("--cold", "--fsbl-exit", "--hold-cpu1", "--tail", "--stage", "--observe")
sys.dont_write_bytecode = True

_old_path = ROOT / "scripts/verification/test_w3_matrix_ps.py"
_old_spec = importlib.util.spec_from_file_location("legacy_ps_tcl_model", _old_path)
_old = importlib.util.module_from_spec(_old_spec)
_old_spec.loader.exec_module(_old)
_golden_words = (1462981169,2,0,0,0,-1,63,0,12910712,1073742303,-2147483648,
    134217728,99999999,0,114,0,0,3147264,221192,63,0,34,1,24,1,0,448,0,
    1073741824,0,0,112,0,0,0,0,0,0,0,0,3,1297,15,0,0,0,0,0,1,10,1,3,
    0,2,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0)
_golden_words = _golden_words[:116]
_old_report_setup = """foreach {idx v} {0 0x57335231 1 2 5 -1 6 63 11 0x08000000 12 99999999 42 15 48 1 49 10 50 1 51 3} {
                lset fields $idx $v
            }
            lset fields 15 $::badReport"""
_new_report_setup = "foreach {idx v} {" + " ".join(
    f"{i} {v}" for i, v in enumerate(_golden_words)) + "} {lset fields $idx $v}\n            if {$::reportIndex >= 0} {lset fields $::reportIndex $::reportValue}"
MODEL = _old.MODEL.replace(_old_report_setup, _new_report_setup)
if MODEL == _old.MODEL:
    raise RuntimeError("could not bind complete PS report golden into Tcl model")
import struct
PS_REPORT = struct.pack("<116i", *_golden_words)
PS_REPORT_SHA256 = hashlib.sha256(PS_REPORT).hexdigest()
if PS_REPORT_SHA256 != "c0c5c544ee9ece9b72962caf604e8e6f8b3a40b7b2d22e5e5f0c14494299d18f":
    raise RuntimeError("independent complete PS report golden does not match pinned witness")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fresh_tcl(folder, mutations=None, entry_relative="PS-only/observe.tcl"):
    """Use the existing command-double MODEL; only the generated Tcl is DUT."""
    t = tkinter.Tcl()
    t.createcommand("local_sha", sha)
    t.eval(MODEL)
    t.setvar("script", (Path(folder) / entry_relative).as_posix())
    t.setvar("stopPC", "0x080000cc")
    # Identity mode is allowed only to query the pinned AP0 access setting and
    # select the unique APU target. These Tcl doubles return deterministic,
    # read-only model values; no real service is opened.
    t.eval("set force_mem_accesses 0; proc configparams {args} {if {$args eq {force-mem-accesses}} {return $::force_mem_accesses}; error {unexpected configparams request}}")
    # The legacy model captures console output. Preserve real channel writes
    # so the batch DUT's custody and JSONL files are testable.
    t.eval(r'''
        rename puts model_puts
        set late_pass_stage {}
        proc puts {args} {
            if {[llength $args] >= 2 && [lindex $args 0] ne "-nonewline"} {
                set line [lindex $args end]
                real_puts {*}$args
                if {$::late_pass_stage ne {} && [string first {"event":"pass"} $line] >= 0 &&
                    [string first "\"stage\":\"$::late_pass_stage\"" $line] >= 0} {
                    set ::late_pass_stage {}
                    set ::deadline 0
                    set ::batchOverall 0
                    set ::w0cold::deadline 0
                }
            } else {model_puts {*}$args}
        }
    ''')
    # Keep command fault injection outside the generated entry. Renamed Tcl
    # primitives remain the model; the wrapper records and injects faults.
    t.eval("rename disconnect model_disconnect; set disconnects 0; set disconnect_fail 0; proc disconnect {} {incr ::disconnects; if {$::disconnect_fail} {error {injected disconnect failure}}; model_disconnect}")
    t.eval("set commands {}; set fault_at {}; set fault_mode {}; set fault_stage {}; set reportIndex -1; set reportValue 0; set batchStage {}; set deadline 0; set batchOverall 0")
    t.eval(r'''
        foreach command {connect jtag targets mrd mwr rrd rwr stpi con dow bplist bpadd fpga configparams} {
            if {[llength [info procs $command]]} {
                rename $command model_$command
                proc $command {args} [string map [list @NAME@ $command] {
                    lappend ::commands [list @NAME@ {*}$args]
                    if {"@NAME@" eq "targets" && [lindex $args 0] eq "-set"} {return {APU}}
                    if {$::fault_stage ne {} && (($::fault_stage eq $::batchStage) || ($::fault_stage eq "--connect" && "@NAME@" eq "connect"))} {
                        if {$::fault_mode eq "gate_error"} {set ::fault_stage {}; error "injected gate refusal at @NAME@"}
                        if {$::fault_mode eq "late"} {set ::fault_stage {}; set ::deadline 0; set ::batchOverall 0; set ::w0cold::deadline 0}
                    }
                    if {$::fault_mode eq "second_readback" && "@NAME@" eq "mrd" && $::writes >= 27 && [lsearch -exact $args -bin] >= 0} {error {injected second full-readback corruption}}
                    if {$::fault_mode eq "malformed_ap0" && "@NAME@" eq "mrd" && [lindex $args end-1] eq "0xf800025c"} {return {malformed AP0 response}}
                    if {$::fault_at ne {} && [llength $::commands] == $::fault_at} {
                        if {$::fault_mode eq "error"} {error "injected @NAME@ fault"}
                        if {$::fault_mode eq "late"} {set ::deadline 0; set ::batchOverall 0; set ::w0cold::deadline 0}
                    }
                    model_@NAME@ {*}$args
                }]
            }
        }
    ''')
    if mutations:
        for name, value in mutations.items():
            t.setvar(name, value)
    return t


def run_entry(t, args=ENTRY_ARGS):
    # Tcl's `argv` must be a Tcl list, not Python's tuple stringification.
    t.eval("set argv [list " + " ".join(args) + "]")
    t.eval("source $script")
    return int(t.getvar("status"))


def event_rows(history):
    path = history / "batch.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def command_rows(t):
    return [tuple(map(str, t.splitlist(row))) for row in t.splitlist(t.getvar("commands"))]


def new_case_package(arm, name):
    case = arm / "fault-cases" / name
    case.mkdir(parents=True, exist_ok=False)
    shutil.copytree(arm / "PS-only", case / "PS-only", copy_function=os.link)
    return case


def new_identity_package(arm, name, *, tamper_sidecar=None, omit_sidecar=False, copy_entry=True):
    case = arm / "identity-fault-cases" / name
    inner = case / "identity"
    target = inner / "PS-only"
    target.mkdir(parents=True, exist_ok=False)
    source = arm / "identity/PS-only"
    for path in source.iterdir():
        dest = target / path.name
        if path.name == "observe.tcl" and not copy_entry:
            os.link(path, dest)
        else:
            shutil.copyfile(path, dest)
    sidecar = arm / "identity/entry.sha256"
    if not omit_sidecar:
        raw = sidecar.read_bytes()
        if tamper_sidecar is not None:
            raw = (tamper_sidecar + "\n").encode("ascii")
        (inner / "entry.sha256").write_bytes(raw)
    return case


def run_identity_fault(arm, name, *, mutations=None, args=IDENTITY_ARGS,
                       fault_stage=None, mode="gate_error", fault_at=None,
                       expect_stage=None, expect_connect=True, disconnect_failure=False,
                       tamper_sidecar=None, omit_sidecar=False):
    case = new_identity_package(arm, name, tamper_sidecar=tamper_sidecar,
                                omit_sidecar=omit_sidecar)
    q = fresh_tcl(case, entry_relative="identity/PS-only/observe.tcl")
    if mutations:
        for key, value in mutations.items():
            q.setvar(key, value)
    if disconnect_failure:
        q.setvar("disconnect_fail", 1)
    q.setvar("fault_mode", mode)
    if fault_stage is not None:
        q.setvar("fault_stage", fault_stage)
    if fault_at is not None:
        q.setvar("fault_at", fault_at)
    rc = run_entry(q, args)
    history = case / "identity/w3-ps-custody"
    rows = event_rows(history)
    assert rc != 0, (name, "unexpected success")
    connected = int(q.getvar("connection_count")) > 0
    assert connected == expect_connect, (name, connected)
    assert int(q.getvar("disconnects")) == (1 if connected else 0)
    assert not (history / "identify.complete").exists()
    assert not (history / "batch.complete").exists() and not (history / "N.done").exists()
    assert not (history / "ps-report.bin").exists()
    commands = command_rows(q)
    assert not any(row[0] in {"mwr", "rwr", "con", "dow", "stpi", "rrd", "bpadd", "bplist"}
                   for row in commands), (name, commands)
    if expect_stage is not None:
        stops = [r for r in rows if r["event"] == "stop"]
        assert len(stops) == 1 and stops[0]["stage"] == expect_stage, (name, stops)
    return {"status": "PASS", "refused": True, "stop_stage": expect_stage,
            "connected": connected, "disconnects": int(q.getvar("disconnects")),
            "commands": len(commands), "events": len(rows)}


def run_fault(arm, name, *, stage=None, mode="gate_error", mutations=None, args=ENTRY_ARGS,
              expect_stage=None, handoff=0, fault_at=None, writes=None):
    case = new_case_package(arm, name)
    t = fresh_tcl(case, mutations)
    t.setvar("fault_mode", mode)
    if stage is not None:
        t.setvar("fault_stage", stage)
    if fault_at is not None:
        t.setvar("fault_at", fault_at)
    if mutations and "eval" in mutations:
        t.eval(mutations["eval"])
    rc = run_entry(t, args)
    history = case / "w3-ps-custody"
    rows = event_rows(history)
    assert rc != 0, (name, "unexpected success")
    assert int(t.getvar("disconnects")) == (1 if (history / "0.started").exists() else 0)
    assert not (history / "batch.complete").exists()
    assert not (history / "N.done").exists()
    if expect_stage is not None:
        stops = [r for r in rows if r["event"] == "stop"]
        assert len(stops) == 1 and stops[0]["stage"] == expect_stage, (name, stops)
        starts = [r["stage"] for r in rows if r["event"] == "start" and r["stage"] in GATES]
        if expect_stage in ("disconnect", "disconnect_log"):
            expected_starts = list(GATES)
        elif expect_stage == "--connect":
            expected_starts = []
        else:
            expected_starts = list(GATES[:GATES.index(expect_stage) + 1])
        assert starts == expected_starts, (name, starts)
        assert rows[-1]["event"] != "complete"
    assert int(t.getvar("handoffs")) == handoff, (name, t.getvar("handoffs"))
    if writes is not None:
        assert int(t.getvar("writes")) == writes, (name, t.getvar("writes"))
    return {"status": "PASS", "refused": True, "stop_stage": expect_stage,
            "disconnects": int(t.getvar("disconnects")), "commands_before_stop": len(command_rows(t)),
            "handoffs": int(t.getvar("handoffs")), "events": len(rows)}


def run(folder):
    arm = Path(folder).resolve()
    if arm.parent != WORK.resolve():
        raise ValueError("test must use the newly staged build/w3-matrix/batch-* directory")
    entry = arm / "PS-only/observe.tcl"
    if not entry.is_file():
        raise ValueError("staged actual Tcl entry is missing")
    history = arm / "w3-ps-custody"
    if history.exists():
        raise ValueError("refusing to overwrite an existing batch session")

    result = {"binding": {"baseline": "0bf72cb5120864da3ce4008f3faec5ecc65b79f9",
                          "spec_sha256": sha(SPEC), "stage_sha256": sha(STAGER),
                          "entry_sha256": sha(entry), "test_sha256": sha(TEST_PATH),
                          "scope_sha256": sha(SCOPE_SPEC),
                          "identity_entry_sha256": sha(arm / "identity/PS-only/observe.tcl"),
                          "identity_sidecar_sha256": sha(arm / "identity/entry.sha256"),
                          "ps_report_golden_sha256": PS_REPORT_SHA256},
              "scope": "TCL_MODEL_ONLY", "board_tested": False, "deployable": False,
              "cases": {}}
    batch_text = entry.read_text(encoding="utf-8")
    assert "+120000" in batch_text
    assert "+ ($identity ? 120000 : 720000)" in batch_text
    assert "-timeout 8" in batch_text and "-timeout 3000" in batch_text

    t = fresh_tcl(arm)
    rc = run_entry(t)
    rows = event_rows(history)
    assert rc == 0, ("positive-path returned failure", t.eval("set messages"))
    assert int(t.getvar("connection_count")) == 1
    assert int(t.getvar("disconnects")) == 1
    assert not (history / "N.done").exists()
    assert (history / "0.started").is_file() and (history / "batch.complete").is_file()
    starts = [r["stage"] for r in rows if r["event"] == "start" and r["stage"] in GATES]
    passes = [r["stage"] for r in rows if r["event"] == "pass" and r["stage"] in GATES]
    assert tuple(starts) == GATES and tuple(passes) == GATES, (starts, passes)
    assert rows[-1]["event"] == "complete"
    assert int(t.getvar("writes")) == 27, "expected 27 bounded write chunks"
    assert int(t.eval("llength $messages")) > 0
    assert any("measured_hz=TBD" in m for m in t.eval("set messages").splitlines())
    cmds = command_rows(t)
    writes = [(i, row) for i, row in enumerate(cmds) if row[0] == "mwr" and "-bin" in row]
    assert len(writes) == 27
    parse_int = lambda value: int(value, 0)
    write_regions = [(parse_int(row[-2]), int(row[-1]) * 4) for _, row in writes]
    expected_regions = [(base + off, min(32768, n - off))
                        for base, n in ((0x08000000, 747296), (0x080b7000, 70672), (0x08200000, 464))
                        for off in range(0, n, 32768)]
    assert write_regions == expected_regions, (write_regions[-3:], expected_regions[-3:])
    reads = [(i, row) for i, row in enumerate(cmds) if row[0] == "mrd" and "-bin" in row]
    assert len(reads) == 55, f"expected 27 immediate + 27 second-pass + report read, got {len(reads)}"
    immediate = [reads[k][1] for k in range(27)]
    second_pass = [reads[k][1] for k in range(27, 54)]
    to_region = lambda row: (parse_int(row[-2]), int(row[-1]) * 4)
    assert [to_region(r) for r in immediate] == expected_regions
    assert [to_region(r) for r in second_pass] == expected_regions
    # Each first-pass read occurs directly after the matching write command.
    for wi, wr in writes:
        following_reads = [row for idx, row in reads if idx > wi]
        assert following_reads and to_region(following_reads[0]) == (parse_int(wr[-2]), int(wr[-1]) * 4)
    assert sha(history / "ps-report.bin") == PS_REPORT_SHA256
    successful_target_commands = len(cmds)
    assert (history / "batch.complete").read_text(encoding="utf-8").strip().endswith("gates=6 disconnect=ok")
    result["cases"]["positive"] = {"status": "PASS", "connection_count": 1,
                                   "disconnects": 1, "gate_order": list(GATES),
                                   "batch_complete_after_disconnect": True,
                                   "write_chunks": int(t.getvar("writes")),
                                   "write_regions": len(writes), "full_readbacks": 2,
                                   "read_commands": len(reads), "ps_report_bytes": 464,
                                   "ps_report_sha256": sha(history / "ps-report.bin"),
                                   "event_count": len(rows)}

    # A completed custody directory cannot be replayed and the old stepwise
    # entry cannot join or reinterpret the combined session.
    replay_rc = run_entry(t)
    assert replay_rc != 0 and int(t.getvar("connection_count")) == 1
    old_rc = run_entry(t, ("--cold", "--owner-approved-exclusive-cold-jtag-no-sd", "a" * 32))
    assert old_rc != 0 and int(t.getvar("connection_count")) == 1
    assert not list(history.glob("*.done"))
    result["cases"]["replay_refused"] = {"status": "PASS", "connected": False}
    result["cases"]["legacy_stepwise_mutual_exclusion"] = {"status": "PASS", "connected": False}

    # Exercise refusal before any connection using the actual entry parser.
    invalid = {
        "missing_consent": ("--batch-ps", "a" * 32),
        "wrong_consent": ("--batch-ps", "--owner-approved-exclusive-cold-jtag-no-sd", "a" * 32),
        "all_zero_session": ("--batch-ps", ENTRY_ARGS[1], "0" * 32),
        "uppercase_session": ("--batch-ps", ENTRY_ARGS[1], "A" * 32),
        "extra_argument": ENTRY_ARGS + ("--observe",),
        "legacy_step_in_batch": ("--batch-ps", "--owner-approved-exclusive-cold-jtag-no-sd", "a" * 32),
    }
    for name, argv in invalid.items():
        dest = new_case_package(arm, "invalid-" + name)
        q = fresh_tcl(dest)
        status = run_entry(q, argv)
        assert status != 0 and int(q.getvar("connection_count")) == 0, (name, status)
        assert not (dest / "w3-ps-custody/0.started").exists()
        result["cases"][name] = {"status": "PASS", "connected": False}

    # Every gate has a first-command refusal and cannot advance or retry.
    for stage in ("--connect",) + GATES:
        result["cases"]["gate_failure_" + stage[2:]] = run_fault(
            arm, "gate-failure-" + stage[2:], stage=stage, expect_stage=stage)
    result["cases"]["late_response_cold"] = run_fault(
        arm, "late-response-cold", stage="--cold", mode="late", expect_stage="--cold")
    result["cases"]["late_response_connect"] = run_fault(
        arm, "late-response-connect", stage="--connect", mode="late", expect_stage="--connect")
    result["cases"]["late_response_final_command"] = run_fault(
        arm, "late-response-final-command", mode="late", fault_at=successful_target_commands,
        expect_stage="--observe", handoff=1)
    result["cases"]["disconnect_failure"] = run_fault(
        arm, "disconnect-failure", mode="none", mutations={"disconnect_fail": 1},
        expect_stage="disconnect", handoff=1)
    result["cases"]["first_error_preserved_on_disconnect_failure"] = run_fault(
        arm, "first-error-preserved", stage="--cold", mode="gate_error",
        mutations={"disconnect_fail": 1}, expect_stage="--cold")
    result["cases"]["late_response_after_writes"] = run_fault(
        arm, "late-response-stage", mode="late", fault_at=writes[0][0] + 1,
        expect_stage="--stage", writes=1)
    result["cases"]["late_pass_log"] = run_fault(
        arm, "late-pass-log", mode="none", mutations={"late_pass_stage": "--cold"},
        expect_stage="--cold")
    result["cases"]["second_full_readback_corrupt"] = run_fault(
        arm, "second-readback-corrupt", stage=None, mode="second_readback", expect_stage="--stage")
    # First-sample PCFG_DONE, reset, lock, boot, clock and CPU1 containment
    # faults use the legacy model's independent PS state variables.
    model_faults = {
        "pcfg_done_first_sample": ({"lateDone": 1}, "--fsbl-exit"),
        "pcfg_done_high": ({"words(0xf800700c)": 4}, "--cold"),
        "wrong_boot_identity": ({"words(0xf800025c)": 5}, "--cold"),
        "bad_clock_register": ({"words(0xf8000170)": 0}, "--cold"),
        "cpu1_reset_failure": ({"drop_reset": 1}, "--hold-cpu1"),
        "translation_state": ({"words(0x00014000)": 0}, "--cold"),
    }
    for name, (mut, stage) in model_faults.items():
        result["cases"][name] = run_fault(arm, name, mutations=mut, expect_stage=stage)

    # Report acceptance is checked against every required, signed word field.
    report_indices = tuple(range(116))
    for index in report_indices:
        flip = {28: 0x1000, 31: 16, 44: 4}.get(index, 1)
        changed = _golden_words[index] ^ flip
        key = f"report_word_{index}"
        result["cases"][key] = run_fault(
            arm, key, mutations={"reportIndex": index, "reportValue": changed},
            expect_stage="--observe", handoff=1)

    # A transient LOCKSTA!=0 sample must be refused even if the model restores
    # the subsequent read to zero; test-side Tcl instrumentation is explicit.
    lock_case = new_case_package(arm, "lock-transient-recovery")
    q = fresh_tcl(lock_case)
    q.eval(r'''
        rename mrd raw_mrd
        proc mrd {args} {
            set addr [lindex $args end-1]
            if {$::transient_lock && $addr eq "0xf800000c"} {
                set ::transient_lock 0
                set ::words(0xf800000c) 1
                set value [raw_mrd {*}$args]
                set ::words(0xf800000c) 0
                return $value
            }
            raw_mrd {*}$args
        }
        set transient_lock 1
    ''')
    lock_rc = run_entry(q)
    lock_history = lock_case / "w3-ps-custody"
    lock_rows = event_rows(lock_history)
    assert lock_rc != 0 and not (lock_history / "batch.complete").exists()
    assert [r["stage"] for r in lock_rows if r["event"] == "stop"] == ["--cold"]
    result["cases"]["lock_transient_then_restored"] = {"status": "PASS", "refused": True,
        "stop_stage": "--cold", "disconnects": int(q.getvar("disconnects"))}

    # Independently exercise the shipped static identity-only Tcl entry.
    identify_entry = arm / "identity/PS-only/observe.tcl"
    identify_sidecar = arm / "identity/entry.sha256"
    assert identify_entry.is_file() and identify_sidecar.read_text(encoding="ascii") == sha(identify_entry) + "\n"
    identify_text = identify_entry.read_text(encoding="utf-8")
    for forbidden in ("mwr ", "rwr ", "con ", "dow ", "stpi ", "bpadd ", "bplist ",
                      "rrd ", "--batch-ps", "batch.complete", "0xf8007"):
        assert forbidden not in identify_text.lower(), ("identity static scope", forbidden)
    it = fresh_tcl(arm, entry_relative="identity/PS-only/observe.tcl")
    irc = run_entry(it, IDENTITY_ARGS)
    ihistory = arm / "identity/w3-ps-custody"
    irows = event_rows(ihistory)
    assert irc == 0
    assert int(it.getvar("connection_count")) == 1 and int(it.getvar("disconnects")) == 1
    assert (ihistory / "0.started").is_file() and (ihistory / "identify.complete").is_file()
    assert not (ihistory / "batch.complete").exists() and not (ihistory / "N.done").exists()
    assert not (ihistory / "ps-report.bin").exists()
    assert irows[-1]["event"] == "complete" and irows[-2]["event"] == "disconnect_ok"
    assert all(row.get("scope") == "--identify-ps" for row in irows)
    assert all(row["images"] == {"observe.tcl": sha(identify_entry)} for row in irows)
    icmds = command_rows(it)
    assert sum(row[0] == "mrd" for row in icmds) == 1
    assert sum(row[0] == "configparams" for row in icmds) == 1
    assert sum(row[0] == "fpga" and row[1:] == ("-state",) for row in icmds) == 1
    assert sum(row[0] == "targets" and row[1] == "-set" for row in icmds) == 2
    assert not any(row[0] in {"mwr", "rwr", "con", "dow", "stpi", "rrd", "bpadd", "bplist"}
                   for row in icmds)
    read_index, read_command = next((idx, row) for idx, row in enumerate(icmds)
                                    if row[0] == "mrd" and "-address-space" in row)
    assert "AP0" in read_command and parse_int(read_command[-2]) == 0xf800025c
    assert int(read_command[-1]) == 1
    result["cases"]["identity_positive"] = {"status": "PASS", "connection_count": 1,
        "disconnects": 1, "ap0_reads": 1, "ap0_address": "0xf800025c", "ap0_words": 1,
        "identify_complete_after_disconnect": True, "sidecar_sha256": sha(identify_sidecar),
        "entry_sha256": sha(identify_entry), "event_count": len(irows),
        "command_count": len(icmds), "no_write_or_execution": True}

    # Mode separation and sidecar validation are both checked before connection.
    identity_invalid = {
        "identity_missing_consent": ("--identify-ps", "b" * 32),
        "identity_wrong_consent": ("--identify-ps", "--owner-approved-single-session-ps-only-cold-jtag-no-sd", "b" * 32),
        "identity_all_zero": ("--identify-ps", IDENTITY_ARGS[1], "0" * 32),
        "identity_uppercase": ("--identify-ps", IDENTITY_ARGS[1], "B" * 32),
        "identity_extra_arg": IDENTITY_ARGS + ("--observe",),
        "identity_rejects_batch_mode": ENTRY_ARGS,
        "identity_rejects_old_step": ("--cold", "--owner-approved-exclusive-cold-jtag-no-sd", "b" * 32),
    }
    for name, argv in identity_invalid.items():
        result["cases"][name] = run_identity_fault(arm, name, args=argv, expect_connect=False)
    result["cases"]["identity_sidecar_wrong"] = run_identity_fault(
        arm, "identity-sidecar-wrong", expect_connect=False, tamper_sidecar="0" * 64)
    result["cases"]["identity_sidecar_missing"] = run_identity_fault(
        arm, "identity-sidecar-missing", expect_connect=False, omit_sidecar=True)

    identity_faults = {
        "identity_bad_force_access": ({"force_mem_accesses": 1}, "--identify"),
        "identity_configured_eos": ({"eos": "configured"}, "--identify"),
        "identity_wrong_boot_latch": ({"words(0xf800025c)": 5}, "--identify"),
        "identity_wrong_jtag_chain": ({"chain": "bad"}, "--connect"),
        "identity_foreign_cpu_cable": ({"cpuCable": "999999999999"}, "--connect"),
    }
    for name, (mut, stage) in identity_faults.items():
        result["cases"][name] = run_identity_fault(arm, name, mutations=mut,
                                                   expect_stage=stage)
    result["cases"]["identity_gate_error"] = run_identity_fault(
        arm, "identity-gate-error", fault_stage="--identify", mode="gate_error",
        expect_stage="--identify")
    result["cases"]["identity_connect_timeout"] = run_identity_fault(
        arm, "identity-connect-timeout", fault_stage="--connect", mode="late",
        expect_stage="--connect")
    result["cases"]["identity_malformed_ap0_response"] = run_identity_fault(
        arm, "identity-malformed-ap0", mode="malformed_ap0", expect_stage="--identify")
    id_read_at = read_index + 1
    result["cases"]["identity_late_ap0_read"] = run_identity_fault(
        arm, "identity-late-ap0", mode="late", fault_at=id_read_at,
        expect_stage="--identify")
    result["cases"]["identity_disconnect_failure"] = run_identity_fault(
        arm, "identity-disconnect-failure", mode="none", disconnect_failure=True,
        expect_stage="disconnect")

    result["coverage"] = {
        "covered": ["batch positive six-gate entry", "single connect/disconnect and custody",
                    "batch three-segment 27-chunk write plus immediate and second full readbacks",
                    "all requested PS report words independently corrupted", "first-error/refusal and late return paths",
                    "fixed identity-only entry, sidecar binding, one AP0 read, and prohibited-operation checks",
                    "identity mode, EOS, access setting, target, AP0 and disconnect faults",
                    "entry replay, invalid flags, old-step/batch/identity exclusion"],
        "static_only": ["configured 120s/720s budgets", "8s breakpoint and 3s step arguments"],
        "not_run": ["physical board/JTAG/XSDB/hw_server", "wall-clock timeout duration or cancellability",
                    "hardware cable/board/DDR/CPU1 ownership", "measured PL frequency or DMA/IRQ behavior",
                    "physical response/disconnect timing"]}

    receipt = arm / "batch-check.json"
    receipt.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"receipt": str(receipt), "cases": len(result["cases"]),
                      "entry_sha256": result["binding"]["entry_sha256"],
                      "board_tested": False}, indent=2))


if __name__ == "__main__":
    run(sys.argv[1])
