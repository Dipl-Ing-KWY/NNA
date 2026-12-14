#!/usr/bin/env python3
"""Offline MAI v2 fenced transport. Never calls a hardware or deployment tool."""
import argparse
from pathlib import Path
import re
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_mai_j2 as base

ROOT = base.ROOT
RTL = [*base.RTL, "pl/rtl/dataflow/mai_j2_bus_watch.sv", "pl/rtl/integration/mai_j2_fenced_top.sv"]
EDGE = "pl/tb/integration/tb_mai_j2_fence_edges.sv"
TB = "pl/tb/integration/tb_mai_j2_fenced.sv"
TRACK = [*base.TRACK, *RTL, EDGE, TB, "tests/mai_j2_fenced/criteria.md",
         "docs/spec/implementation/MAI_V2_J2_FENCED.md",
         "reports/J2/20261214-platform-guard/device-profile.json",
         "scripts/verification/run_mai_j2_fenced.py"]
EDGES = "admission authorized_tags missing_aw_w held_b_r hp2_held_ar hp0_held_write timeout_missing_b early_b_fresh_ack stray_after_complete revoke_wins response_wins reset_reentry".split()
require = base.require


def snapshot():
    return {name: base.sha(ROOT / name) for name in sorted(set(TRACK))}


def check_edges(log):
    marks = [line.strip() for line in log.splitlines() if line.startswith("EDGE_PASS ")]
    require(marks == ["EDGE_PASS " + case for case in EDGES] and
            log.count("J2F_EDGES_DONE") == 1 and "$finish called" in log and
            not re.search(r"(?im)^\s*(?:fatal:|error:)", log), "missing edge or unsuccessful simulation")
    return marks


def check_trace(log):
    rows = base.verify_trace(log)
    for row in rows:
        if not row.startswith("MAI_J2_CASE "):
            continue
        v = dict(field.split("=", 1) for field in row.split()[2:])
        r0, r2, size = map(int, v["bytes"].split("/"))
        require((v["online"], v["isolated"]) == ("1", "0") and
                0 < int(v["obs_wait"]) < int(v["obs_cycles"]) <= int(v["cycles"]) and
                v["rbeats"] == f"{r0 // 8}/{r2 // 8}" and int(v["wr_w"]) == size // 8,
                "invalid observation record: " + row)
    extra = [line for line in log.splitlines() if line.startswith("J2F_")]
    fences = [f"J2F_FENCE epoch={e} floor={floor} online=1 isolated=0"
              for e, floor in enumerate((0, 13, 14, 15, 16, 18), 1)]
    cancel = ("J2F_CANCEL_DISCARD epoch=5 gen=18 ready=1 consumed=0 discarded=1 "
              "merged=0 published=0 tail_submitted=0")
    tail = ("J2F_SEAM_TAIL_FAULT epoch=6 gen=19 M=1 K=1 N=17 error=RD2 "
            "t_valid=1 vis_req=0 c_unchanged=1")
    require(extra == [*fences[:5], cancel, fences[5], tail],
            "missing or reordered fault, cancellation or fence observation")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="fresh directory under build/j2-verify")
    parser.add_argument("--edges-only", action="store_true", help="run the Icarus subset only")
    args = parser.parse_args()
    folder = args.out.resolve()
    if (base.ALLOWED not in folder.parents or ROOT not in base.ALLOWED.parents or folder.exists() or
            not re.fullmatch(r"[a-zA-Z0-9_./-]+", folder.relative_to(base.ALLOWED).as_posix())):
        parser.error("choose a fresh path inside build/j2-verify")
    pins, before = base.verify_inputs(), snapshot()
    print("J2F_PINS", pins["version"], "E1", pins["package_members"], "members", flush=True)
    required = ("iverilog", "vvp") + (() if args.edges_only else ("xvlog", "xelab", "xsim"))
    tools = {name: shutil.which(name) for name in required}
    require(all(tools.values()), f"missing simulation tools: {tools}")
    sources = [str(ROOT / name) for name in RTL]
    commands = {
        "prepare": [sys.executable, "-I", "-B", str(ROOT / base.PREPARE), "--out", str(folder)],
        "iverilog": [tools["iverilog"], "-g2012", "-Wall", "-s", "tb_mai_j2_fence_edges",
                     "-o", "edge.vvp", *sources, str(ROOT / EDGE)],
        "vvp": [tools["vvp"], "-n", "edge.vvp"],
    }
    if not args.edges_only:
        commands.update({
            "xvlog": [tools["xvlog"], "--sv", "--include", str(folder), *sources, str(ROOT / TB)],
            "xelab": [tools["xelab"], "--mt", "2", "--timescale", "1ns/1ps",
                      "--override_timeunit", "--override_timeprecision", "tb_mai_j2_fenced", "-s", "j2f"],
            "xsim": [tools["xsim"], "j2f", "--runall", "--onerror", "quit"],
        })
    folder.mkdir(parents=True)
    run = dict(pins=pins, commands=commands, source_sha256=before, deployable=False,
               scope="offline common-clock edges" if args.edges_only else "offline common-clock edges + AXI DDR BFM")
    base.save(folder / "inputs.json", run)
    oracle = base.invoke("prepare", commands["prepare"], ROOT, folder, 300)
    require([x.split()[1] for x in oracle.splitlines() if x.startswith("PREP_CASE ")] == list(base.CASES)
            and "PREP_PASS " in oracle, "incomplete integer/vector preparation")
    vectors = base.vectors(folder)
    base.save(folder / "vectors.json", vectors)
    base.invoke("iverilog", commands["iverilog"], folder, folder, 120)
    edges = check_edges(base.invoke("vvp", commands["vvp"], folder, folder, 120))
    rows, extra = [], []
    if not args.edges_only:
        for name in ("xvlog", "xelab", "xsim"):
            base.invoke(name, commands[name], folder, folder, 2400 if name == "xsim" else 300)
        trace = (folder / "xsim.log").read_text(encoding="utf-8", errors="replace")
        rows = check_trace(trace)
        extra = [s for s in trace.splitlines() if s.startswith("J2F_")]
    require(snapshot() == before and base.verify_inputs() == pins and base.vectors(folder) == vectors,
            "source, package or test vector changed during execution")
    logs = {p.name: base.sha(p) for p in sorted(folder.glob("*-console.log"))}
    if not args.edges_only:
        logs["xsim.log"] = base.sha(folder / "xsim.log")
    run.update(status="PASS", source_stable=True, log_sha256=logs,
               vectors_sha256=base.sha(folder / "vectors.json"), edges=edges, trace=rows, extra=extra,
               prepare=[x for x in oracle.splitlines() if x.startswith("PREP_CASE ")])
    base.save(folder / "result.json", run)
    for row in edges + rows + extra:
        print(row)
    print("Evidence", folder / "result.json")


if __name__ == "__main__":
    main()
