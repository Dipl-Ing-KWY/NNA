#!/usr/bin/env python3
"""One offline-only W3 loss-guard run. No field/backend selector or debugger."""
from pathlib import Path
import collections
import json
import os
import struct
import subprocess
import sys
import time

sys.dont_write_bytecode = True
from audit_w3_guard_fsbl import ROOT, WORK, FSBL, XSA, check, digest, dump
from replay_w3_guard_boundaries import PIN

BASE = "910dc8b73169cf7ed9666134ab6060050208c14c"
SPEC = ROOT / "docs/spec/implementation/NAVIGATOR_W3_PS_GUARD.md"
SPEC_SHA = "1af8a470e3784203069330500ced1cc9c374abdbb1f2bde73b8b134091dbc76d"
MODEL_SHA = "851a90d86dd46514d9d10eb147d62f736128c55d840ff93b2ed0008b6cacace9"
SOURCE = ROOT / "tests/dma/board/w3_standalone"
HERE = Path(__file__).resolve().parent
BUILDER = ROOT/"scripts/build/build_w3_ps_guard.py"
VERIFY = HERE/"test_w3_ps_guard.py"
TRACE = HERE/"test_w3_guard_traces.py"
COMPONENTS = (SPEC, BUILDER, VERIFY, TRACE, Path(__file__).resolve(),
              HERE/"audit_w3_guard_fsbl.py", HERE/"replay_w3_guard_fsbl.py",
              HERE/"replay_w3_guard_handoff.py", HERE/"replay_w3_guard_boundaries.py",
              HERE/"replay_w3_ps7_sandbox.py", HERE/"check_w3_matrix_arm.py",
              SOURCE/"guard/guard.S", SOURCE/"guard/guard.ld", SOURCE/"verify/guard_criteria.md",
              *(SOURCE/("verify/ps7_sandbox."+s) for s in ("S", "c", "ld")))


def read(path):
    return json.loads(path.read_bytes())


def manifest():
    return {f.relative_to(ROOT).as_posix(): digest(f) for f in COMPONENTS}


def check_full_trace(doc, tables):
    """Match the entire simulated bus stream, including unlock/lock, first polls and pending reads."""
    order = ("mio", "pll", "clock", "ddr", "peripherals")
    limits = {"loss-early": 0, "loss-middle": 2, "loss-late": 4, "loss-during-mio": 2,
              "loss-during-clock": 4, "bad-token": 2, "bad-opcode": 0, "bad-revision": 0,
              "bad-address": 0, "bad-length": 0}
    cut = {"loss-during-mio": 0, "loss-during-clock": 97, "loss-during-final": 275}
    required = set(limits) | set(cut) | {"normal-1", "normal-2", "normal-3", "no-return-mio",
               "no-return-ddr", "unknown-status", "status-data-abort", "pll-stall", "ddr-stall",
               "sticky-high", "high-then-low"}
    check(set(doc["cases"]) == required, "missing or extra bus scenario")
    statuses = {}
    for name, row in doc["cases"].items():
        rev = int(name[-1]) if name.startswith("normal-") else {"bad-revision": 15, "bad-length": 1}.get(name, 3)
        limit = limits.get(name, 5)
        regs = {0xf800010c: 63, 0xf8000b74: 8192, 0xf8006054: 1}
        events, calls, pending, trap, status = [], [], None, None, None
        stopped, lock, completed = False, "locked", 0
        for group in order[:limit]:
            table = tables[f"ps7_{group}_init_data_{rev}_0"]
            calls.append(table["address"])
            for cmd in table["commands"]:
                if cmd[0] == "EXIT":
                    completed += 1
                    break
                kind, addr, x = cmd[:3]
                if name == "no-return-mio" and len(events) == 1:
                    pending, stopped = [0x2b88, addr, "R"], True
                    break
                if kind == "MASKPOLL":
                    if name == "no-return-ddr" and addr == 0xf8006054:
                        pending, stopped = [0x2b4c, addr, "R"], True
                        break
                    if (name, addr) in (("pll-stall", 0xf800010c), ("ddr-stall", 0xf8006054)):
                        events += [[0x2b4c, "R", addr, 0]] + [[0x2b6c, "R", addr, 0]]*64
                        stopped = True
                        break
                    check(regs[addr] & x, (name, "sample unready"))
                    events.append([0x2b4c, "R", addr, regs[addr]])
                elif kind == "WRITE":
                    check((addr, x) in ((0xf8000008, 0xdf0d), (0xf8000004, 0x767b)), "lock")
                    lock = "unlocked" if addr == 0xf8000008 else "locked"
                    events.append([0x2bb0, "W", addr, x])
                    regs[addr] = x
                else:
                    check(kind == "MASKWRITE", kind)
                    old = regs.get(addr, 0)
                    regs[addr] = (old & ~x) | (cmd[3] & x)
                    events.extend([[0x2b88, "R", addr, old], [0x2b98, "W", addr, regs[addr]]])
            if stopped:
                break
        if completed == 5:
            if name == "unknown-status":
                pending = [0x202b4, 0xf800700c, "R"]
            elif name == "status-data-abort":
                trap = [0x202b4, 0xf800700c]
            else:
                status = 4 if name in ("sticky-high", "high-then-low") else 0
                events.append([0x202b4, "R", 0xf800700c, status])
        check((rev, calls, events, pending, trap, lock, completed, status, cut.get(name)) ==
              tuple(row[k] for k in ("revision", "issued", "events", "pending", "injected_vector",
                    "lock_state", "completed_tables", "pcfg_sample", "disconnected_after_events")),
              ("full bus mismatch", name))
        check(not row["post_commit_accesses"] and not row["machine_isolation_proven"] and
              row["cleared_before_test"] == (name == "high-then-low"), (name, "post-commit"))
        check(row["parked"] == (pending is None) and
              row["commit"] == (0 if pending else 0x5041524b) and
              row["stop_pc"] == (pending[0] if pending else 0x200c4), (name, "terminal"))
        fields = [0x53494d31, row["stage"], row["reason"], row["commit"], completed,
                  row["last_address_or_table"], row["reads"], row["token"], 4 if trap else 0,
                  rev, int(bool(pending or trap)), status or 0]
        check(struct.pack("<12I", *fields).hex() == row["report_hex"], name)
        statuses[name] = len(events)
    return statuses


def run():
    check(digest(SPEC) == SPEC_SHA, "use the reviewed v0.3 guard contract")
    sources = manifest()
    uid = str(time.time_ns())
    fresh = lambda prefix: WORK / f"{prefix}-{uid}"
    log = fresh("run")
    log.mkdir(parents=True)
    print("OFFLINE_RUN", log, flush=True)
    env = dict(os.environ, TEMP=str(log), TMP=str(log), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    calls = []

    def step(entry, folder, expect_failure=False):
        cmd = [sys.executable, "-B", str(entry.relative_to(ROOT)), str(folder.relative_to(ROOT))]
        result = subprocess.run(cmd, cwd=ROOT, timeout=180, env=env, capture_output=True)
        record = dict(argv=cmd, rc=result.returncode, expected_refusal=expect_failure,
                      stdout=result.stdout.decode(errors="replace"), stderr=result.stderr.decode(errors="replace"))
        calls.append(record)
        dump(log / f"{len(calls):02}-{entry.stem}.json", record)
        print(f"{len(calls):02}", entry.name, folder.name, "exit", result.returncode, flush=True)
        check(result.returncode == (1 if expect_failure else 0), record)

    first, repeat = fresh("guard-run"), fresh("repeat")
    audit, ddr = fresh("audit"), fresh("handoff")
    trace1, trace2 = fresh("trace"), fresh("tracecopy")
    step(BUILDER, first)
    step(BUILDER, repeat)
    twin = {}
    for item in ("guard.elf", "guard-page.bin", "checksum.bin", "guard.o"):
        check((first/item).read_bytes() == (repeat/item).read_bytes(), "nonrepeatable "+item)
        twin[item] = digest(first/item)
    check(twin["guard.elf"] == PIN, "guard release mismatch")
    step(HERE/"audit_w3_guard_fsbl.py", audit)
    step(HERE/"replay_w3_guard_fsbl.py", audit)
    step(HERE/"replay_w3_guard_handoff.py", ddr)
    step(HERE/"replay_w3_guard_boundaries.py", first)
    step(HERE/"replay_w3_ps7_sandbox.py", trace1)
    step(HERE/"replay_w3_ps7_sandbox.py", trace2)
    model = trace1 / "model"
    for item in ("sandbox.model.elf", "ps7_bound.h", "scenarios.json", "sandbox.disasm.txt"):
        check((model/item).read_bytes() == (trace2/"model"/item).read_bytes(), "nonrepeatable "+item)
        twin[item] = digest(model/item)
    check(twin["sandbox.model.elf"] == MODEL_SHA, "sandbox release mismatch")
    check(digest(audit/"ps7-tables.json") == digest(trace1/"audit/ps7-tables.json") ==
          digest(trace2/"audit/ps7-tables.json"), "mismatched table extraction")
    step(VERIFY, first)
    step(TRACE, model)
    guard, traces, actual = read(first/"guard-check.json"), read(model/"trace-check.json"), read(model/"scenarios.json")
    check(guard["aggregate"] == traces["aggregate"] == "PASS" and
          guard["input"]["sha256"] == PIN and traces["input"]["sha256"] == twin["scenarios.json"], "binding")
    check(guard["input"]["matches_first_snapshot"] and guard["frozen_spec_sha256"] == SPEC_SHA,
          "unexpected independent snapshot")
    check(len(guard["results"]) == 44 and len(guard["preflight_mutations"]) == 11, "G3 coverage")
    for case, result in guard["results"].items():
        check(result["error"] is None, ("host/emulator failure", case))
        check(all((0x20000 <= addr and addr+n <= 0x21004) or (0x27000 <= addr and addr+n <= 0x27020)
                  or (addr, n) == (0x27100, 4) for addr, n in result["reads"]), (case, "read set"))
        check(all(n == 4 and 0x27000 <= addr <= 0x2701c and addr % 4 == 0
                  for addr, n, _ in result["writes"]), (case, "write set"))
        check(not any(kind != "I" for kind, _, *_ in result["post_commit_accesses"]), (case, "post commit"))
        if result["status"] == "PARKED":
            f = result["fields"]
            check(result["terminal_pc"] == 0x20248 and result["cpsr"] & 0x1c0 == 0x1c0 and
                  f[:2] == [0x57334731, 1] and 1 <= f[2] <= 3 and f[3] >> 16 == f[2] and
                  1 <= (f[3] & 0xffff) <= 6 and f[5] <= 4096 and f[7] == 0x5041524b,
                  (case, "unsafe park inference"))
    validated = check_full_trace(actual, read(audit/"ps7-tables.json"))
    check(len(actual["cases"]) == 22 and traces["cases"].keys() == actual["cases"].keys(), "G4 coverage")
    check(all(case["verdict"] == "PASS" for case in [*guard["results"].values(), *traces["cases"].values()]),
          "incomplete independent cases")
    # Exercise the actual checkers on negative copies. No change to sealed artifacts.
    for defect in ("short-page", "dirty-state", "write-mismatch", "missing-case"):
        bad = fresh("negative-"+defect)
        bad.mkdir()
        if defect in ("short-page", "dirty-state"):
            b = bytearray((first/"guard.elf").read_bytes())
            ph, = struct.unpack_from("<I", b, 28)
            if defect == "short-page":
                struct.pack_into("<II", b, ph+16, 4092, 4092)
            else:
                ofs, = struct.unpack_from("<I", b, ph+2*32+4)
                b[ofs+28] = 1
            (bad/"guard.elf").write_bytes(b)
            step(VERIFY, bad, True)
            result = read(bad/"guard-check.json")
            check(result["aggregate"] in ("FAIL", "INCOMPLETE") and result.get("fatal"), defect)
        else:
            doc = read(model/"scenarios.json")
            if defect == "missing-case":
                del doc["cases"]["loss-during-final"]
            else:
                event = next(e for e in doc["cases"]["normal-2"]["events"] if e[0] == 0x2b98 and e[1] == "W")
                event[3] ^= 1
            dump(bad/"scenarios.json", doc)
            step(TRACE, bad, True)
            result = read(bad/"trace-check.json")
            check(result["aggregate"] == "INCOMPLETE" and "SHA-256 mismatch" in result["fatal"], defect)
            # Exercise the separate value/coverage comparison too, without
            # changing the independent checker's frozen-input policy.
            try:
                check_full_trace(doc, read(audit/"ps7-tables.json"))
            except ValueError as exc:
                expected = "full bus mismatch" if defect == "write-mismatch" else "missing or extra bus scenario"
                check(expected in str(exc), (defect, exc))
                dump(log / ("semantic-"+defect+".json"), dict(rejected=True, defect=defect,
                     input_sha256=digest(bad/"scenarios.json"), reason=str(exc)))
            else:
                raise ValueError("missed trace defect "+defect)
        dump(log / ("refused-"+defect+".json"), result)
    check(sources == manifest(), "sources changed within run")
    classic = read(audit/"original/original.json")["cases"]
    h = read(ddr/"handoff.json")
    boundaries = read(first/"boundaries.json")
    check((len(classic), len(h["cases"]), len(boundaries["cases"])) == (43, 9, 55), "missing model")
    model_outcomes = {k: dict(reason=v["reason"], stage=v["stage"], tables=v["completed_tables"],
                               pc=hex(v["stop_pc"]), lock=v["lock_state"], parked=v["parked"],
                               returned_events=len(v["events"]), pending=v["pending"], cut=v["disconnected_after_events"])
                      for k, v in actual["cases"].items()}
    common = {"guard": first, "repeat": repeat, "audit": audit, "handoff": ddr, "model": model,
              "repeat-model": trace2/"model"}
    proof = {f"{key}/{f.relative_to(folder).as_posix()}": digest(f) for key, folder in common.items()
             for f in sorted(folder.rglob("*")) if f.is_file()}
    info = dict(scope="OFFLINE_ONLY", baseline=BASE, sources=sources,
                inputs={str(p.relative_to(ROOT).as_posix()): digest(p) for p in (FSBL, XSA)},
                executable=sys.executable, python=sys.version, python_sha256=digest(Path(sys.executable)),
                unicorn_version=actual["unicorn"], unicorn_dll=digest(ROOT/"build/w3-matrix/emulator/unicorn/lib/unicorn.dll"),
                build_root=WORK.relative_to(ROOT).as_posix(), log=log.name, tools=read(first/"build-record.json")["tools"],
                directories={k: v.relative_to(WORK).as_posix() for k,v in common.items()},
                repeated_bytes=twin, outputs=proof, calls=len(calls), negative_controls=4,
                original=len(classic), observer=len(h["cases"]), native_boundaries=boundaries["counts"],
                independent_guard=dict(collections.Counter(v["status"] for v in guard["results"].values())),
                independent_guard_count=len(guard["results"]), trace_count=len(traces["cases"]), traces=model_outcomes,
                full_events_checked=validated,
                result="OFFLINE_CHECKS_COMPLETE", six_gates="HOLD", deployable=False, board_tested=False,
                real_dma=False, cpu_clock_loss_bounded=False, device_latency_bounded=False, watchdog="NOT_CONFIGURED",
                measured_hz=None, approved_for_power=False)
    dump(log/"receipt.json", info)
    print("OFFLINE_CHECKS_COMPLETE", log/"receipt.json", digest(log/"receipt.json"), "SIX_GATES_HOLD")


if __name__ == "__main__":
    check(len(sys.argv) == 1, "this entry has no field, connection, or selection options")
    run()
