#!/usr/bin/env python3
"""Run independent W3 navigator engine replay with XSim and pinned host Golden."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
TB = ROOT / "pl/tb/dataflow/tb_matrix_w3_engine.sv"
FIX = ROOT / "reports/P7-001/20261201-u2-t5-byte-02"
SOURCES = [
    "pl/rtl/integration/navigator_matrix_w0_engine.sv",
    "pl/rtl/integration/matrix_w0_mmio.sv",
    "pl/rtl/integration/matrix_w0_projection.sv",
    "pl/rtl/integration/matrix_w0_projection_input.sv",
    "pl/rtl/integration/matrix_w3_projection_input.sv",
    "pl/rtl/control/axil_frontend.sv",
    "pl/rtl/control/matrix_w0_panel_read.sv",
    "pl/rtl/dataflow/matrix_raw_loader.sv",
    "pl/rtl/dataflow/m7_a_panel_cache.sv",
    "pl/rtl/dataflow/matrix_private_c_writer.sv",
    "pl/rtl/compute/systolic_array.sv",
    "pl/rtl/compute/compute_engine_top.sv",
    "pl/tb/dataflow/matrix_mmio_driver.svh",
    "pl/tb/dataflow/tb_matrix_w3_engine.sv",
    "scripts/benchmark/matrix_job_baseline.py",
    "scripts/verification/run_matrix_w3_engine.py",
    "docs/spec/implementation/NAVIGATOR_W3_P1.md",
    "build/pd03/board04/criteria.md",
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_logged(name: str, cmd: list[str], cwd: Path, out: Path, stages: list[dict], timeout=None) -> None:
    record = {"stage": name, "command": [str(x) for x in cmd]}
    stages.append(record)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace", timeout=timeout, check=False)
    (out / f"{name}.log").write_text(proc.stdout, encoding="utf-8")
    record.update(returncode=proc.returncode, elapsed_s=round(time.time() - t0, 3), log=f"{name}.log")
    if proc.returncode:
        (out / "stages.json").write_text(json.dumps(stages, indent=2) + "\n", encoding="utf-8")
        raise subprocess.CalledProcessError(proc.returncode, cmd, output=proc.stdout)


def make_hex_fixtures(out: Path) -> dict[str, str]:
    manifest_path = out / "baseline_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = {}
    for i, k in ((1, 2432), (2, 640)):
        a_source = FIX / f"p{i}.a.bin"
        b_source = out / f"p{i}.bpanel.i8"
        c_source = out / f"p{i}.c.i32le"
        np.savetxt(out / f"p{i}.a.hex", np.fromfile(a_source, "<u8"), fmt="%016x")
        np.savetxt(out / f"p{i}.b.hex", np.fromfile(b_source, "<u8"), fmt="%016x")
        np.savetxt(out / f"p{i}.c.hex", np.fromfile(c_source, "<u4"), fmt="%08x")
        files.update({str(p.name): sha(p) for p in (a_source, b_source, c_source)})
    files["baseline_manifest.json"] = sha(manifest_path)
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", choices=("single", "p0", "p1"), default="single")
    parser.add_argument("--board-p1", action="store_true", help="select W3_BOARD=1 board P1 identity; only valid with --config p1")
    parser.add_argument("--out", type=Path, help="fresh result directory; legacy W3 default is preserved, board P1 defaults under board04")
    parser.add_argument("--half", action="store_true", help="return each read lane beat every other cycle")
    parser.add_argument("--sim", choices=("xsim",), default="xsim")
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--compile-only", action="store_true", help="compile and elaborate without running simulation")
    args = parser.parse_args()
    if args.board_p1 and args.config != "p1":
        parser.error("--board-p1 is valid only with --config p1")
    pace_tag = "half" if args.half else "fast"
    if args.out is not None:
        out = args.out.resolve()
    elif args.board_p1:
        out = (ROOT / "build/pd03/board04" / f"board-p1-{pace_tag}").resolve()
    else:
        # Preserve the pre-V06-06 default for existing PD-03 callers.
        out = (ROOT / "build/pd03" / f"w3-{args.config}-{pace_tag}").resolve()
    allowed = (ROOT / "build/pd03").resolve()
    if allowed not in out.parents:
        parser.error("--out must be a fresh directory below build/pd03")
    if out.exists() and any(out.iterdir()):
        parser.error(f"--out is not empty: {out}")
    out.mkdir(parents=True, exist_ok=True)
    stages: list[dict] = []
    dual = args.config != "single"
    macros = ["--define", "W3_DUAL"] if dual else []
    if args.config == "p1":
        macros += ["--define", "W3_P1"]
    if args.board_p1:
        macros += ["--define", "W3_BOARD_P1"]
    try:
        absent = [x for x in SOURCES if not (ROOT / x).is_file()]
        if absent:
            raise FileNotFoundError("missing compile source(s): " + ", ".join(absent))
        before = {name: sha(ROOT / name) for name in SOURCES}
        repo_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                                   text=True, check=True).stdout.strip()
        (out / "snapshot_before.json").write_text(json.dumps({"head": repo_head, "config": args.config,
            "source_sha256": before}, indent=2) + "\n", encoding="utf-8")
        run_logged("baseline", [sys.executable, ROOT / "scripts/benchmark/matrix_job_baseline.py",
                                 "--out", out], ROOT, out, stages, timeout=args.timeout)
        fixture_hashes = make_hex_fixtures(out)
        tools = {name: shutil.which(name) for name in ("xvlog", "xelab", "xsim")}
        if not all(tools.values()):
            raise RuntimeError(f"XSim commands not found on PATH: {tools}")
        include_args = ["--include", ROOT / "pl/tb/dataflow"]
        sources = [ROOT / x for x in SOURCES[:12]] + [TB]
        run_logged("xvlog", [tools["xvlog"], "--sv", *macros, *include_args, *sources], out, out, stages,
                   timeout=args.timeout)
        sim_name = f"w3_{args.config}"
        run_logged("xelab", [tools["xelab"], "--mt", "2", "--timescale", "1ns/1ps",
                              "--override_timeunit", "--override_timeprecision",
                              "tb_matrix_w3_engine", "-s", sim_name], out, out, stages,
                   timeout=args.timeout)
        if args.compile_only:
            after = {name: sha(ROOT / name) for name in SOURCES}
            stable = before == after
            result = {"task": "V06-06-W3-board-identity-independent-sim", "status": "COMPILE_ONLY_PASS" if stable else "FAIL",
                      "config": args.config, "board_p1": args.board_p1, "pacing": "half" if args.half else "fast",
                      "repository_head": repo_head, "source_stable_during_run": stable,
                      "source_sha256_before": before, "source_sha256_after": after, "stages": stages}
            (out / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            (out / "stages.json").write_text(json.dumps(stages, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"status": result["status"], "out": str(out), "config": args.config}, indent=2))
            return 0
        sim_cmd = [tools["xsim"], sim_name, "--runall", "--onerror", "quit"]
        if args.half:
            sim_cmd += ["--testplusarg", "W3_READ_HALF"]
        run_logged("xsim", sim_cmd, out, out, stages,
                   timeout=args.timeout)
        after = {name: sha(ROOT / name) for name in SOURCES}
        stable = before == after
        sim_log = (out / "xsim.log").read_text(encoding="utf-8", errors="replace")
        metrics = []
        for line in sim_log.splitlines():
            if line.startswith("W3_METRIC "):
                fields = {}
                for token in line.split()[1:]:
                    if "=" in token:
                        key, value = token.split("=", 1)
                        fields[key] = value
                metrics.append(fields)
        expected_identity = {
            "magic": "4d4a5631",
            "build": "f6060003" if args.board_p1 else "f6060002",
            "config": "f6064301" if args.board_p1 else "f6064001",
            "abi": "1",
        }
        identity_line = next((line for line in sim_log.splitlines() if line.startswith("W3_IDENTITY ")), "")
        identity_ok = all(f"{key}={value}" in identity_line for key, value in [
            ("board_p1", "1" if args.board_p1 else "0"), ("magic", expected_identity["magic"]),
            ("build", expected_identity["build"]), ("config", expected_identity["config"]),
            ("abi", expected_identity["abi"])])
        historical = {
            ("single", False, "fast"): {"OUT": 80022, "FFN3": 26221},
            ("p0", False, "fast"): {"OUT": 77579, "FFN3": 25578},
            ("p1", False, "fast"): {"OUT": 75133, "FFN3": 24930},
            ("p1", True, "fast"): {"OUT": 75133, "FFN3": 24930},
            ("p1", True, "half"): {"OUT": 84841, "FFN3": 27483},
        }
        pace_name = "half" if args.half else "fast"
        expected_cycles = historical.get((args.config, args.board_p1, pace_name))
        observed_cycles = {"OUT" if m.get("node") == "1" else "FFN3": int(m["cycles"]) for m in metrics}
        cycle_match = expected_cycles is None or observed_cycles == expected_cycles
        results = {
            "task": "V06-06-W3-board-identity-independent-sim",
            "status": "PASS" if stable and "W3_PASS" in sim_log and len(metrics) == 2 and identity_ok and cycle_match else "FAIL",
            "config": args.config,
            "board_p1": args.board_p1,
            "pacing": pace_name,
            "repository_head": repo_head,
            "source_stable_during_run": stable,
            "source_sha256_before": before,
            "source_sha256_after": after,
            "fixture_sha256": fixture_hashes,
            "baseline_manifest": json.loads((out / "baseline_manifest.json").read_text(encoding="utf-8")),
            "identity_expected": expected_identity,
            "identity_observed": identity_line,
            "identity_match": identity_ok,
            "historical_cycles_expected": expected_cycles,
            "historical_cycles_observed": observed_cycles,
            "historical_cycle_match": cycle_match,
            "metrics": metrics,
            "stages": stages,
            "sim_log": "xsim.log",
        }
        (out / "result.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        (out / "stages.json").write_text(json.dumps(stages, indent=2) + "\n", encoding="utf-8")
        if results["status"] != "PASS":
            raise RuntimeError("simulation completed without PASS marker, 2 metric rows, or source stability")
        print(json.dumps({"status": results["status"], "out": str(out), "config": args.config,
                          "board_p1": args.board_p1, "identity_match": identity_ok,
                          "historical_cycle_match": cycle_match, "metrics": metrics}, indent=2))
        return 0
    except Exception as exc:
        after = {name: sha(ROOT / name) for name in SOURCES if (ROOT / name).is_file()}
        (out / "failure.json").write_text(json.dumps({"status": "FAIL", "config": args.config, "board_p1": args.board_p1,
            "error": repr(exc), "source_sha256_after": after, "stages": stages}, indent=2) + "\n",
            encoding="utf-8")
        raise


if __name__ == "__main__":
    raise SystemExit(main())