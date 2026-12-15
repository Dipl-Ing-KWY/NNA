#!/usr/bin/env python3
"""Independent read-only review of the N1 offline run and physical receipts.

This program never invokes simulators, Vivado, board tools, or services. It
consumes already produced records and recomputes logical INT32 results.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import operator
from pathlib import Path
import re
import struct
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/n1-verify"
BASELINE = "874fde9ce660b23e0d4c4a342b2052b0a1e986ff"
N1_ID = "0x4a340101"
CASE_PINS = {
    "ffn3": {
        "case": "d602a20ed00eb196cb34288202508879ed63a520e863d32d73a9cddaf600651d",
        "A.bin": "5d11367c6b0279f471e0f73e43b566dfb76a49cd30f6781b7e8741572f64e460",
        "B.bin": "3666fad16d5093df478272dabbde67d0745824bea90d5e17b090327bc1c8b8e3",
        "C.bin": "3f81a8f3f48cbf27a87723ac88b57718b415e271d87c2f0d44ac3dfe33a639c0",
        "shape": [32, 640, 192, 1],
    },
    "out": {
        "case": "531bea6b6bad94203a4ea22f0fdbf2e6ce6517aaec45696c1fa9448e79e57224",
        "A.bin": "783e1e1df6f86a207a5e881ff70c76e007c25793c4705bd15b0f5e977cea4c83",
        "B.bin": "82f9dd274b298967f2bac24a44be2e8e792a11b43cf518ffec872bc75208f646",
        "C.bin": "403342e41d62688a826ac35a8ae7a6c4579ea93bed38fdfda53e502631484046",
        "shape": [32, 2432, 192, 76],
    },
}
LINK_HASHES = {
    "docs/j2/link/workload.json": "344f0fd162a0a8b0f6e9db1b4778388ea08d668ab8f146047ba929ebd6a7eca3",
    "docs/j2/link/HANDOFF.md": "fc92d43e2b0499c7fc16fd672ad4ef340e7e34bf073e212f3a26637b0ac33052",
}
FROZEN_SCHEMA = "6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e"
N1_WORKER_LOCK = "reports/J4/20261215-normal/worker-inputs.json"
N1_WORKER_LOCK_SHA = "2a2ee505140522d0060715d313da282df9bff7b6aef49bef604c48d364ba8167"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def need(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def load(path: Path):
    return json.loads(path.read_bytes())


def store_replay(path: Path, payload: dict) -> str:
    raw = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if path.exists():
        need(load(path) == payload, f"existing evidence differs on replay: {path}")
        return "REPLAY_MATCH"
    path.write_text(raw, encoding="utf-8", newline="\n")
    return payload["status"]


def git_ancestor() -> dict:
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                         capture_output=True, check=True).stdout.strip()
    rc = subprocess.run(["git", "merge-base", "--is-ancestor", BASELINE, head],
                        cwd=ROOT, check=False).returncode
    need(rc == 0, f"pinned input {BASELINE} is not an ancestor of HEAD {head}")
    return {"head": head, "ancestor": BASELINE}


def expected_case(link: Path, label: str):
    receipt = CASE_PINS[label]
    folder = link / "build/link/handoff"
    if label == "ffn3":
        folder /= "ffn3"
    case_path = folder / "case.json"
    case = load(case_path)
    need(sha(case_path) == receipt["case"], f"{label}: case receipt hash mismatch")
    shape = [case[k] for k in ("m", "k", "n", "za")]
    need(shape == receipt["shape"], f"{label}: dimensions/Za differ: {shape}")
    raw = {}
    for name in ("A.bin", "B.bin", "C.bin"):
        path = folder / name
        digest = sha(path)
        need(digest == receipt[name] == case["sha256"][name], f"{label}: {name} hash mismatch")
        raw[name] = path.read_bytes()
    m, k, n, za = shape
    need((len(raw["A.bin"]), len(raw["B.bin"]), len(raw["C.bin"])) == (m*k, k*n, 4*m*n),
         f"{label}: logical buffer length mismatch")
    a = raw["A.bin"]
    b = raw["B.bin"]
    # Independent Python integer oracle over raw KxN signed-B data.
    columns = [memoryview(b[j::n]).cast("b").tolist() for j in range(n)]
    oracle = bytearray()
    for row in range(m):
        aa = [v - za for v in a[row*k:(row+1)*k]]
        for col in columns:
            value = sum(map(operator.mul, aa, col))
            need(-(1 << 31) <= value < (1 << 31), f"{label}: INT32 overflow")
            oracle.extend(struct.pack("<i", value))
    need(bytes(oracle) == raw["C.bin"], f"{label}: independent INT32 oracle differs from frozen C")
    return folder, case, raw, bytes(oracle)


def check_case(runroot: Path, bee: Path, link: Path, label: str, source_hashes: dict):
    folder = runroot / label
    inp = load(folder / "inputs.json")
    result = load(folder / "result.json")
    need(result.get("status") == "PASS", f"{label}: runner result is not PASS")
    need(result.get("label") == label and result.get("profile") == "NORMAL_N1" and
         result.get("candidate_id") == N1_ID and result.get("paired_hardware") is False and
         result.get("hardware_executed") is False and result.get("deployable") is False,
         f"{label}: wrong profile or scope declaration")
    need(inp.get("label") == label and inp.get("candidate_id") == N1_ID and
         inp.get("profile") == "NORMAL_N1" and inp.get("deployable") is False,
         f"{label}: input record not bound to N1 normal profile")
    need(inp.get("source_sha256") == source_hashes, f"{label}: RTL/bench/source snapshot mismatch")
    need(result.get("source_sha256") == source_hashes, f"{label}: final source hashes changed")
    for rel, expected in source_hashes.items():
        candidate = (ROOT / rel).resolve()
        if candidate.is_file():
            need(sha(candidate) == expected, f"{label}: source changed since runner snapshot: {rel}")
    need(result.get("worker_sha256") == inp.get("worker_sha256"), f"{label}: worker hash changed")
    lock_path = ROOT / N1_WORKER_LOCK
    need(sha(lock_path) == N1_WORKER_LOCK_SHA, "N1 Bee worker input lock hash mismatch")
    lock = load(lock_path)
    need(inp.get("worker_lock") == N1_WORKER_LOCK and
         inp.get("worker_lock_sha256") == N1_WORKER_LOCK_SHA and
         inp.get("worker_source_sha256") == lock.get("source_sha256") and
         inp.get("worker_generated_headers") == lock.get("generated_headers") and
         inp.get("bee_start_head") == lock.get("bee_start_head") and
         inp.get("bee_observed_head") == lock.get("bee_observed_head"),
         f"{label}: run is not bound to the frozen Bienenstock-J4-N1 worker lock")
    need(Path(lock.get("link_root", "")).resolve() == link.resolve(),
         "N1 worker lock points to a different handoff checkout")
    for rel, expected in lock.get("link_sha256", {}).items():
        need(sha(link / rel) == expected, f"N1 worker-lock handoff digest mismatch: {rel}")
    for rel, expected in lock["source_sha256"].items():
        path = (bee / rel).resolve(strict=True)
        need(path.is_relative_to(bee.resolve()), f"Bee worker source escapes checkout: {rel}")
        need(sha(path) == expected, f"Bee worker source digest changed: {rel}")
    exe = folder / "bee-matrix-rtl.exe"
    need(exe.is_file() and sha(exe) == inp["worker_sha256"], f"{label}: executable hash mismatch")
    need(result.get("generated_bench_sha256") == inp.get("generated_bench_sha256"),
         f"{label}: generated bench hash mismatch")
    bench = folder / "link.sv"
    need(bench.is_file() and sha(bench) == inp["generated_bench_sha256"], f"{label}: bench bytes mismatch")

    fixture, case, raw, oracle = expected_case(link, label)
    need(inp.get("inputs", {}).get("case_or_index_sha256") == sha(fixture / "case.json"),
         f"{label}: case not bound to handoff case")
    need(inp["inputs"].get("sha256") == [sha(fixture / x) for x in ("A.bin", "B.bin", "C.bin")],
         f"{label}: handoff vector hashes mismatch")
    need((folder / "result.i32le").read_bytes() == oracle, f"{label}: exported logical C differs from independent oracle")
    need(result.get("output_sha256") == hashlib.sha256(oracle).hexdigest(), f"{label}: result output digest mismatch")

    worker = load(folder / "worker.log")
    need(worker.get("ok") is True and worker.get("published") == 1 and worker.get("isolated") == 0 and
         worker.get("issues") == 1 and all(worker.get(k) == 1 for k in ("ready", "consumed", "confirmed", "merged")),
         f"{label}: worker ownership/handoff state incomplete: {worker}")
    xlog = (folder / "xsim.log").read_text(encoding="utf-8", errors="replace")
    dlog = (folder / "driver.log").read_text(encoding="utf-8", errors="replace")
    need("N1_IDENTITY pre_write=1 hashes=8 limits=16 disarmed=1 build_id=4a340101 negative_reads=0" in xlog,
         f"{label}: N1 identity not observed before writes")
    need("J3_IDENTITY" not in xlog and "J3_WINDOW" not in xlog and "FAULT" not in xlog,
         f"{label}: wrong identity mode or fault-injection trace")
    need("J3_EMIO op=8 ep=1 gen=0" in xlog and "J3_EMIO op=9 ep=1 gen=1" in xlog,
         f"{label}: missing admission/visibility proof request")
    need("BEE2_RTL_COMPLETE tiles=1" in xlog and "$finish called" in xlog,
         f"{label}: incomplete XSim normal run")
    need("--fault" not in " ".join(inp.get("cli", [])), f"{label}: fault option supplied")
    need(result.get("worker", {}).get("published") == 1, f"{label}: NNA runner did not publish logical output")
    need(len(re.findall(r"(?im)^\s*(?:fatal:|error:)", xlog)) == 0, f"{label}: XSim fatal/error")
    for record in ("J2_LINK", "J2_WIRE"):
        lines = [line for line in xlog.splitlines() if line.startswith(record + " ")]
        need(len(lines) == 1, f"{label}: expected one {record} record")
        metrics = {k: int(v) for k, v in re.findall(r"(\w+)=(-?\d+)", lines[0])}
        need(metrics.get("gen") == 1, f"{label}: {record} generation mismatch")
        if record == "J2_LINK":
            ar, last_r, first_aw, last_b, pd, vis, irq, ack, end = [metrics.get(k, -1)
                for k in ("ar", "r", "aw", "b", "pd", "vis", "irq", "ack", "end")]
            need(ar >= 0 and last_r > ar and first_aw >= ar and last_b > first_aw and
                 pd >= 0 and vis > max(last_r, last_b, pd) and irq > vis and ack > irq and end > ack,
                 f"{label}: retire/visibility/IRQ/ACK order invalid: {[ar,last_r,first_aw,last_b,pd,vis,irq,ack,end]}")
            need(metrics.get("ticks", 0) > 0, f"{label}: cycle count missing")
        else:
            need(all(metrics.get(k, 0) > 0 for k in ("ar0", "ar2", "r0", "r2", "aw", "w", "b")),
                 f"{label}: both HP reads or HP0 writes not observed: {metrics}")

    command = [int(x) for x in (folder / "t1.command").read_text().split()]
    # command format: epoch, generation, op=GEMM(1), m,k,n,za,last=1,fail=0.
    need(command == [1, 1, 1, case["m"], case["k"], case["n"], case["za"], 1, 0],
         f"{label}: command fields drifted")
    terminal = [int(x) for x in (folder / "t1.status").read_text().split()]
    need(len(terminal) == 17 and terminal[:2] == terminal[-2:] == [1, 1],
         f"{label}: stale/foreign terminal identity")
    need(terminal[2:4] == [0, 0x3f] and terminal[13:15] == [1, 0],
         f"{label}: terminal lacks success proof/READY/no IRQ: {terminal}")
    need(terminal[7] == terminal[8] and terminal[9] == terminal[10] and terminal[11] == terminal[12],
         f"{label}: DMA issue/retire mismatch")
    need(terminal[4] > 0 and terminal[5] > 0 and terminal[6] > 0,
         f"{label}: missing HP0/HP2 or output-byte accounting")
    need(terminal[7] > 0 and terminal[9] > 0 and terminal[11] > 0,
         f"{label}: missing DMA transaction issue counts")
    need(sum(terminal[4:6]) == case["m"]*((case["k"]+7)&~7) + ((case["n"]+15)//16)*case["k"]*16,
         f"{label}: read byte accounting mismatch")
    need(terminal[6] == case["m"]*((4*case["n"]+7)&~7), f"{label}: write byte accounting mismatch")

    # Reconstruct packed physical memory images independently.
    a = raw["A.bin"]
    b = raw["B.bin"]
    packed_b = b"".join(b[r*case["n"]+j:r*case["n"]+j+16]
                        for j in range(0, case["n"], 16) for r in range(case["k"]))
    expected_mem = {"a": a, "b": packed_b, "c": oracle}
    for role, expected in expected_mem.items():
        actual = bytes.fromhex((folder / f"t1.{role}.mem").read_text(encoding="ascii"))
        need(actual == expected, f"{label}: physical {role} image differs")

    return {"status": "PASS", "shape_za": case_shape(case), "case_sha256": sha(fixture/"case.json"),
            "worker_sha256": sha(exe), "logical_c_sha256": hashlib.sha256(oracle).hexdigest(),
            "worker_source_sha256": lock["source_sha256"],
            "status_words": terminal, "xsim_sha256": sha(folder/"xsim.log"),
            "driver_sha256": sha(folder/"driver.log"), "source_sha256": source_hashes}


def case_shape(case):
    return [case[k] for k in ("m", "k", "n", "za")]


def physical_review(hw: Path, build_hw: Path | None, paired: Path | None):
    # Metadata-only check. Never invokes a build tool. Missing fields are HOLD.
    doc = load(hw)
    raw = load(build_hw) if build_hw is not None and build_hw.is_file() else None
    report = {"path": str(hw), "sha256": sha(hw), "hardware": doc,
              "build_hardware_path": str(build_hw) if build_hw else None,
              "build_hardware_sha256": sha(build_hw) if raw is not None else None,
              "build_hardware": raw, "checks": []}
    def check(name, ok, reason):
        report["checks"].append({"check": name, "status": "PASS" if ok else "HOLD", "detail": reason})
    def find_objects(value, name=""):
        found = []
        if isinstance(value, dict):
            if "path" in value and any(k in value for k in ("sha256", "digest")):
                found.append((name.lower(), value))
            for key, child in value.items():
                found.extend(find_objects(child, str(key)))
        elif isinstance(value, list):
            for child in value:
                found.extend(find_objects(child, name))
        return found
    artifacts = find_objects(doc)
    artifact_checks = []
    for label, item in artifacts:
        ref = Path(str(item["path"]))
        path = ref if ref.is_absolute() else ROOT / ref
        path = path.resolve()
        exists = path.is_file() and path.is_relative_to(ROOT.parent.resolve())
        expected = item.get("sha256", item.get("digest"))
        actual = sha(path) if exists else None
        ok = exists and actual == expected
        artifact_checks.append({"label": label, "path": str(path), "expected_sha256": expected,
                                "actual_sha256": actual, "status": "PASS" if ok else "HOLD"})
    report["artifact_hash_checks"] = artifact_checks
    check("deployable-disabled", doc.get("deployable") is False and doc.get("authorized") is False and
          doc.get("board_tested") is False and doc.get("hardware_executed") is False,
          "outer hardware package must remain offline and unauthorized")
    check("candidate-id", doc.get("candidate_build_id") == N1_ID and
          doc.get("device", {}).get("candidate_build_id") == N1_ID,
          f"outer candidate IDs={doc.get('candidate_build_id')}/{doc.get('device', {}).get('candidate_build_id')}")
    check("normal-profile", doc.get("stage") == "N1" and doc.get("profile", {}).get("matrix") is not None,
          f"stage={doc.get('stage')} profile present={bool(doc.get('profile'))}")
    check("xsa-and-bit-present", isinstance(doc.get("xsa"), dict) and isinstance(doc.get("bitstream"), dict),
          f"xsa={doc.get('xsa')} bitstream={doc.get('bitstream')}")
    check("artifact-path-hashes", bool(artifact_checks) and all(x["status"] == "PASS" for x in artifact_checks),
          f"verified {sum(x['status']=='PASS' for x in artifact_checks)}/{len(artifact_checks)} path/hash records")
    expected_guard = {"NORMAL_N1": "1'b1", "G0_SYNC_GUARD": "1'b1", "GUARDED_BUILD_ID": "1244922113"}
    check("synthesis-n1-binding", doc.get("synthesis_bindings") == expected_guard,
          str(doc.get("synthesis_bindings")))
    check("design-target-100mhz", doc.get("expected_clock_hz") == 100000000,
          f"expected_clock_hz={doc.get('expected_clock_hz')}; this is target, not a board measurement")
    timing = doc.get("timing", {})
    check("routed-wns-whs", isinstance(timing, dict) and
          all(isinstance(timing.get(k), (int,float)) and timing[k] >= 0 for k in ("wns_ns","whs_ns","wpws_ns")) and
          all(timing.get(k,0) > 0 for k in ("wns_endpoints","whs_endpoints","wpws_endpoints")),
          str(timing))
    check("sta-record", bool(doc.get("physical_evidence", {}).get("routed_timing.rpt")) and
          bool(doc.get("physical_evidence", {}).get("clocks.rpt")),
          f"routed_timing={bool(doc.get('physical_evidence',{}).get('routed_timing.rpt'))} clocks={bool(doc.get('physical_evidence',{}).get('clocks.rpt'))}")
    check("drc-record", bool(doc.get("physical_evidence", {}).get("drc.rpt")) and
          not doc.get("vivado_critical_warnings"),
          f"drc_report={bool(doc.get('physical_evidence',{}).get('drc.rpt'))} critical={doc.get('vivado_critical_warnings')}")
    file_notes = []
    if raw is not None:
        route = ROOT / "build/j3/n1" / raw.get("artifact_dir", ".")
        selected_xsa = route / "export/navigator_mai_j3.xsa"
        selected_bit = route / "export/navigator_mai_j3.bit"
        check("raw-receipt-disabled", raw.get("deployable") is False and
              raw.get("production_build_allowlist") == [], str(raw.get("deployable")))
        check("raw-part-top", raw.get("part") == "xc7z020clg400-2" and
              raw.get("top") == "navigator_mai_j3", f"part/top={raw.get('part')}/{raw.get('top')}")
        check("raw-sta-closed", raw.get("path_slacks_nonnegative") is True and
              raw.get("checkpoint_slack_ns") == raw.get("timing", {}).get("routed"),
              f"path slack={raw.get('path_slacks_nonnegative')} checkpoint={raw.get('checkpoint_slack_ns')}")
        build_root = ROOT / "build/j3/n1"
        post_root = build_root / "post"
        post_input_path = post_root / "input.json"
        post_input = load(post_input_path) if post_input_path.is_file() else {}
        check("post-input-binding", bool(post_input) and
              raw.get("refinement", {}).get("input") == sha(post_input_path) and
              raw.get("refinement", {}).get("selected") is True,
              f"post input SHA={sha(post_input_path) if post_input else None}")
        initial_hashes = post_input.get("sha256", {})
        initial_files = {}
        for rel, expected in initial_hashes.items():
            path = build_root / (rel.split("/",1)[1] if rel.startswith("original/") else rel)
            digest = sha(path) if path.is_file() else None
            initial_files[rel] = {"expected": expected, "actual": digest,
                                  "status": "PASS" if digest == expected else "HOLD"}
        check("pre-refine-root-artifacts", bool(initial_files) and
              all(v["status"] == "PASS" for v in initial_files.values()),
              f"verified {sum(v['status']=='PASS' for v in initial_files.values())}/{len(initial_files)} initial artifacts in build root")
        refinement_hashes = raw.get("refinement", {}).get("sha256", {})
        refinement_files = {}
        for rel, expected in refinement_hashes.items():
            path = post_root / (rel.split("/",1)[1] if rel.startswith("original/") else rel)
            digest = sha(path) if path.is_file() else None
            refinement_files[rel] = {"expected": expected, "actual": digest,
                                     "status": "PASS" if digest == expected else "HOLD"}
        check("post-refine-overrides", bool(refinement_files) and
              all(v["status"] == "PASS" for v in refinement_files.values()),
              f"verified {sum(v['status']=='PASS' for v in refinement_files.values())}/{len(refinement_files)} post artifacts")
        actual_files = {}
        for rel, expected in raw.get("sha256", {}).items():
            if rel.startswith("original/"):
                path = post_root / rel.split("/",1)[1]
            elif rel in refinement_hashes:
                path = post_root / rel
            elif rel in ("navigator_mai_j3.bit", "navigator_mai_j3.xsa"):
                path = post_root / "export" / rel
            elif rel.startswith("export/"):
                path = post_root / rel
            elif rel.startswith("original/"):
                path = build_root / rel
            else:
                path = build_root / rel
            digest = sha(path) if path.is_file() else None
            actual_files[rel] = {"expected": expected, "actual": digest, "status": "PASS" if digest == expected else "HOLD"}
        check("raw-artifact-hashes", bool(actual_files) and all(v["status"] == "PASS" for v in actual_files.values()),
              f"verified {sum(v['status']=='PASS' for v in actual_files.values())}/{len(actual_files)} raw hashes")
        file_notes.append({"final_merged": actual_files, "pre_refine_build_root": initial_files,
                           "post_refine": refinement_files})
        # Independently parse the supplied routed reports; do not treat their
        # presence or the producer's summary as proof of timing/DRC closure.
        timing_path = route / "routed_timing.rpt"
        timing_text = timing_path.read_text(encoding="utf-8", errors="replace") if timing_path.is_file() else ""
        row = re.search(r"(?m)^\s*WNS\(ns\)[^\n]*TPWS Total Endpoints\s*\n[- \t\r]+\n([0-9.\t -]+)", timing_text)
        timing_values = None
        if row:
            fields = row[1].split()
            if len(fields) == 12:
                timing_values = {}
                for i, key in enumerate(("wns_ns", "whs_ns", "wpws_ns")):
                    worst, total, failed, endpoints = fields[4*i:4*i+4]
                    timing_values[key] = float(worst)
                    timing_values[key[:-3]+"_endpoints"] = int(endpoints)
        check("independent-timing-parse", timing_values is not None and
              all(timing_values[k] >= 0 and timing_values[k[:-3]+"_endpoints"] > 0
                  for k in ("wns_ns", "whs_ns", "wpws_ns")) and
              "All user specified timing constraints are met." in timing_text and
              re.search(r"clk_fpga_0\s+.*10\.000\s+100\.000", timing_text) is not None and
              all(timing_values[k] == raw.get("timing", {}).get("routed", {}).get(k)
                  for k in ("wns_ns", "whs_ns")) and
              all(timing_values[k] == doc.get("timing", {}).get(k) for k in timing_values),
              f"parsed={timing_values}; recorded={raw.get('timing',{}).get('routed')}")
        drc_path = route / "drc.rpt"
        drc_text = drc_path.read_text(encoding="utf-8", errors="replace") if drc_path.is_file() else ""
        drc_rows = re.findall(r"(?m)^\|\s*([\w-]+)\s*\|\s*(Warning|Advisory)\s*\|[^|\n]*\|\s*(\d+)\s*\|", drc_text)
        found = re.search(r"Checks found:\s+(\d+)", drc_text)
        drc_counts = {name: int(n) for name, _, n in drc_rows}
        check("independent-drc-parse", bool(found) and sum(drc_counts.values()) == int(found[1]) and
              drc_counts == doc.get("drc_warnings"), f"parsed={drc_counts}, total={found[1] if found else None}")
        util_path = route / "routed_utilization.rpt"
        util_text = util_path.read_text(encoding="utf-8", errors="replace") if util_path.is_file() else ""
        util_actual = {}
        for key in ("Slice LUTs", "Slice Registers", "Block RAM Tile", "DSPs"):
            match = re.search(r"(?m)^\| " + re.escape(key) + r"\s*\|\s*([\d.]+)\s*\|\s*\d+\s*\|\s*\d+\s*\|\s*(\d+)\s*\|", util_text)
            if match:
                util_actual[key] = {"used": float(match[1]), "available": int(match[2])}
        util_ok = len(util_actual)==4 and all(v["used"] > 0 and v["used"] <= v["available"] for v in util_actual.values())
        check("independent-resource-parse", util_ok and util_actual == doc.get("resources"), str(util_actual))
        log_texts = [p.read_text(encoding="utf-8", errors="replace") for p in
                     (build_root / "vivado.log",) if p.is_file()]
        log_text = "\n".join(log_texts)
        bind_values = {key: sorted(set(re.findall(r"Parameter " + key + r" bound to: (\S+)", log_text)))
                       for key in ("NORMAL_N1", "G0_SYNC_GUARD", "GUARDED_BUILD_ID")}
        check("vivado-synthesis-binding-log", bind_values == {
              "NORMAL_N1": ["1'b1"], "G0_SYNC_GUARD": ["1'b1"],
              "GUARDED_BUILD_ID": ["1244922113"]}, str(bind_values))
        preview_path = ROOT / "reports/J4/20261215-normal/ps-preview.json"
        preview_ok = preview_path.is_file() and sha(preview_path) == "48c0d6f023ae654d254419914ed831020094e0fe7e25845e846984311152ef4b"
        preview = load(preview_path) if preview_ok else {}
        check("frozen-ps-preview", preview_ok and doc.get("ps_preview_sha256") == sha(preview_path) and
              doc.get("ps7_init_sha256") == preview.get("ps_only", {}).get("init"),
              "PS7 initialization must match the pinned N1 PS preview")
        source_hashes = raw.get("source_sha256", {})
        changed_sources = [rel for rel, digest in source_hashes.items()
                           if (ROOT / rel).is_file() and sha(ROOT / rel) != digest]
        check("physical-source-snapshot", doc.get("guard_source_sha256") == source_hashes and not changed_sources,
              f"changed={changed_sources}")
        ref = preview.get("prior_xsa_reference", {})
        old_xsa = ROOT / ref.get("path", "missing")
        bit_ref = doc.get("bitstream", {})
        bit_path = ROOT / bit_ref.get("path", "missing")
        new_bit_hash = sha(bit_path) if bit_path.is_file() else None
        old_bit_hash = None
        try:
            with zipfile.ZipFile(old_xsa) as zold:
                old_bits = [n for n in zold.namelist() if n.lower().endswith(".bit")]
                if len(old_bits) == 1:
                    old_bit_hash = hashlib.sha256(zold.read(old_bits[0])).hexdigest()
        except Exception:
            pass
        check("r03-not-substitute", bool(old_bit_hash and new_bit_hash and old_bit_hash != new_bit_hash),
              f"prior_bit_sha256={old_bit_hash}; candidate_bit_sha256={new_bit_hash}")
        xsa_ref, bit_ref = doc.get("xsa", {}), doc.get("bitstream", {})
        xsa_path = ROOT / xsa_ref.get("path", "missing")
        bit_path = ROOT / bit_ref.get("path", "missing")
        check("external-xsa-bit-hashes", xsa_path.is_file() and bit_path.is_file() and
              sha(xsa_path) == xsa_ref.get("sha256") and sha(bit_path) == bit_ref.get("sha256"),
              f"xsa={xsa_ref.get('sha256')} bit={bit_ref.get('sha256')}")
        check("native-export-pair", selected_xsa.is_file() and selected_bit.is_file() and
              sha(selected_xsa) == sha(xsa_path) and sha(selected_bit) == sha(bit_path),
              "published XSA/bit must match selected native export byte-for-byte")
        try:
            with zipfile.ZipFile(xsa_path) as z:
                names = z.namelist()
                bit_members = [n for n in names if n.lower().endswith(".bit")]
                members = {n: hashlib.sha256(z.read(n)).hexdigest() for n in names}
                file_notes.append({"xsa_members": members})
                check("embedded-bit-exact", len(bit_members) == 1 and
                      z.read(bit_members[0]) == bit_path.read_bytes() and
                      members == raw.get("xsa_members"), "XSA must contain exactly the byte-identical exported bit and match member hashes")
                ps_names = ("ps7_init.c", "ps7_init.h", "ps7_init.tcl")
                ps_hashes = {k: members.get(k) for k in ps_names}
                check("ps7-init", all(ps_hashes.values()) and
                      all(ps_hashes[k] == doc.get("ps7_init_sha256", {}).get(k) for k in ps_names), str(ps_hashes))
                check("hwh", members.get("j3_ps.hwh") == doc.get("hwh_sha256"), str(members.get("j3_ps.hwh")))
        except Exception as exc:
            check("xsa-readable", False, f"{type(exc).__name__}: {exc}")
        check("configuration-identity", doc.get("configuration") == raw.get("configuration") and
              raw.get("configuration", {}).get("device") == "7z020clg400" and
              str(raw.get("configuration", {}).get("design", "")).startswith("navigator_mai_j3;"),
              str(doc.get("configuration")))
        routed=raw.get("timing",{}).get("routed",{})
        check("physical-drc-and-routed-timing-same-route", doc.get("route") == raw.get("artifact_dir") and
              doc.get("timing",{}).get("wns_ns") == routed.get("wns_ns") and
              doc.get("timing",{}).get("whs_ns") == routed.get("whs_ns"),
              f"outer route/timing={doc.get('route')}/{doc.get('timing')} raw={routed}")
    else:
        check("build-receipt-present", False, "build/j3/n1/hardware.json not provided")
    report["build_file_hash_checks"] = file_notes
    if paired is not None:
        p = load(paired)
        report["paired_manifest"] = {"path": str(paired), "sha256": sha(paired), "data": p}
        pair_xsa = p.get("xsa", {}).get("sha256")
        pair_bit = p.get("bitstream", {}).get("sha256")
        check("paired-hashes-match", pair_xsa == doc.get("xsa", {}).get("sha256") and
              pair_bit == doc.get("bitstream", {}).get("sha256"), f"manifest xsa={pair_xsa} bit={pair_bit}")
        check("same-snapshot-id", p.get("candidate_build_id", p.get("build_id")) in
              (N1_ID, 1244922113),
              f"candidate_build_id={p.get('candidate_build_id')} build_id={p.get('build_id')}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=Path, default=ROOT / "build/j2-verify/n1-link01")
    parser.add_argument("--bee", type=Path, default=ROOT.parent / "Bienenstock-J2")
    parser.add_argument("--link", type=Path, default=ROOT.parent / "Bienenstock-J2-Link")
    parser.add_argument("--hardware", type=Path, default=ROOT / "reports/J4/20261215-normal/hardware.json")
    parser.add_argument("--build-hardware", type=Path, default=ROOT / "build/j3/n1/hardware.json")
    parser.add_argument("--paired", type=Path, default=ROOT / "reports/J4/20261215-normal/paired-manifest.json")
    parser.add_argument("--phase", choices=("run", "physical"), default="run")
    parser.add_argument("--output", type=Path, default=None, help="new or replayed report path under build/n1-verify")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    evidence = {"base": git_ancestor(), "phase": args.phase, "checks": [], "limitations": []}
    if args.phase == "run":
        link = args.link.resolve()
        for name, pin in LINK_HASHES.items():
            path = link / name
            need(sha(path) == pin, f"Bienenstock-J2-Link {name} hash mismatch")
        schema = ROOT / "contracts/mai_v2_j13/schema.json"
        need(sha(schema) == FROZEN_SCHEMA, "frozen schema hash mismatch")
        need(sha(ROOT / N1_WORKER_LOCK) == N1_WORKER_LOCK_SHA,
             "Bienenstock-J4-N1 worker-input lock hash mismatch")
        runroot = args.run_root.resolve()
        need(runroot.is_dir(), f"run root missing: {runroot}")
        cases = {}
        first = load(runroot / "ffn3/inputs.json")
        src_hashes = first.get("source_sha256")
        need(isinstance(src_hashes, dict) and src_hashes, "missing source hash binding")
        for label in ("ffn3", "out"):
            cases[label] = check_case(runroot, args.bee.resolve(), link, label, src_hashes)
        # Each case is compiled in an isolated folder. Bind each executable to
        # its own SHA and the identical N1 source/input lock; do not require
        # byte-identical PE files from separate compiler invocations.
        need(cases["ffn3"]["worker_source_sha256"] == cases["out"]["worker_source_sha256"],
             "FFN3 and OUT N1 worker source snapshots differ")
        evidence.update({"status": "PASS_NORMAL_RUN_EVIDENCE", "workload_link_hashes": LINK_HASHES,
                         "schema_sha256": FROZEN_SCHEMA, "cases": cases,
                         "limitations": ["XSim PS/DDR/attestation are simulated; no physical DDR, PS, GIC, Linux cache or board clock evidence.",
                                         "Each per-case host executable is independently hashed and source-pinned to the Bee build receipt; the two PE hashes need not match across isolated compiler invocations.",
                                         "The host dispatcher/RTL adapter is not a Linux kernel module or deployed driver."]})
    else:
        hw = args.hardware.resolve()
        need(hw.is_file(), f"hardware receipt missing: {hw}")
        paired = args.paired.resolve() if args.paired.exists() else None
        build_hw = args.build_hardware.resolve() if args.build_hardware.exists() else None
        physical = physical_review(hw, build_hw, paired)
        evidence["physical"] = physical
        evidence["status"] = "PHYSICAL_REVIEW_HOLD" if any(c["status"] != "PASS" for c in physical["checks"]) else "PHYSICAL_RECEIPTS_REVIEWED_NOT_BOARD_TESTED"
        evidence["limitations"] = ["No Vivado, hardware, device or service was invoked by this verifier.",
                                   "Recorded timing/DRC and file hashes are checked as supplied evidence only; not independently regenerated."]
    target = (args.output.resolve() if args.output else OUT / f"n1-independent-{args.phase}.json")
    need(target.is_relative_to(OUT.resolve()), "report output must remain under build/n1-verify")
    print(store_replay(target, evidence))
    print(target)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"N1_INDEPENDENT_REVIEW_FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
