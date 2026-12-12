"""Verify PD_GEMV_ON cannot enable modes while PD_OPT_ON is absent."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
ALLOWED_OUT = ROOT / "build/pd01/verify"
sys.path.insert(0, str(ROOT / "scripts/verification"))
import run_m8_prefill_decode as suite


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "build/pd01/verify/default-priority-gemv-only")
    args = parser.parse_args()
    out = args.out.resolve()
    if ALLOWED_OUT not in out.parents:
        raise ValueError(f"output must be below {ALLOWED_OUT}")
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"use a fresh evidence directory: {out}")
    out.mkdir(parents=True, exist_ok=True)

    cases = [suite.real_case("FFN3", 1, 0)]
    for label, mode, m in (("mode1_disabled", 1, 2), ("mode2_disabled", 2, 1)):
        case = suite.Case(label, m, 1, 1, 0, mode, expected_error=1)
        cases.append((case,
                      np.zeros((m, 1), dtype=np.uint8),
                      np.zeros((1, 1), dtype=np.int8),
                      np.zeros((m, 1), dtype=np.int64)))

    rows = [str(len(cases))]
    manifests = []
    for i, (case, a, b, c) in enumerate(cases):
        input_blob = suite.pack_input(a, b)
        output_blob = suite.pack_output(c)
        in_path = out / f"input_{i:03d}.hex"
        exp_path = out / f"expected_{i:03d}.txt"
        in_path.write_text(suite.u64_lines(input_blob), encoding="ascii")
        exp_path.write_bytes(output_blob)
        rows.append(f"{case.label} {case.m} {case.n} {case.k} {case.za} {case.mode} {case.pace} {case.expected_error} {case.busy_probe} {case.pace_seed} {in_path.name} {exp_path.name}")
        manifests.append({"label": case.label, "M": case.m, "N": case.n, "K": case.k,
                          "ZA": case.za, "mode": case.mode, "expected_error": case.expected_error,
                          "input_sha256": sha(input_blob), "expected_sha256": sha(output_blob)})
    (out / "cases.txt").write_text("\n".join(rows) + "\n", encoding="ascii")

    sources = [ROOT / "pl/rtl/dataflow/m7_a_panel_cache.sv",
               ROOT / "pl/rtl/compute/systolic_array.sv",
               ROOT / "pl/rtl/compute/compute_engine_top.sv",
               ROOT / "pl/rtl/compute/m8_pd_gemv.sv",
               ROOT / "pl/rtl/compute/m8_prefill_decode_top.sv",
               ROOT / "pl/tb/compute/tb_m8_prefill_decode.sv"]
    before = {str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in sources}
    spec_hash = sha((ROOT / "docs/spec/implementation/M8_PREFILL_DECODE_V01.md").read_bytes())
    identity = {"working_commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                                  capture_output=True, check=True).stdout.strip(),
                "spec_sha256": spec_hash, "runner_sha256": sha(Path(__file__).read_bytes()),
                "compile_defines": ["PD_GEMV_ON"], "PD_OPT_ON": "absent",
                "source_hashes_before": before}
    (out / "snapshot_before.json").write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")

    xvlog, xelab, xsim = (shutil.which(x) for x in ("xvlog", "xelab", "xsim"))
    if not (xvlog and xelab and xsim):
        raise RuntimeError("XSim requires xvlog, xelab, xsim")
    commands = [[xvlog, "--sv", "--define", "PD_GEMV_ON", *map(str, sources)],
                [xelab, "--mt", "2", "--timescale", "1ns/1ps", "--override_timeunit",
                 "--override_timeprecision", "tb_m8_prefill_decode", "-s", "pd_verify"],
                [xsim, "pd_verify", "--runall", "--onerror", "quit"]]
    logs = [out / "xvlog.log", out / "xelab.log", out / "xsim.log"]
    for command, log in zip(commands, logs):
        proc = subprocess.run(command, cwd=out, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=1200 if log.name == "xsim.log" else 300)
        log.write_text(proc.stdout, encoding="utf-8")
        if proc.returncode:
            (out / "failure.json").write_text(json.dumps({"phase": log.stem, "returncode": proc.returncode,
                                                           "command": command, "log": log.name}, indent=2) + "\n",
                                                   encoding="utf-8")
            raise RuntimeError(f"{log.stem} failed; see {log}")
    sim_log = logs[-1].read_text(encoding="utf-8", errors="replace")
    passed_cases = re.findall(r"^PD_CASE_PASS case=(\S+)", sim_log, re.MULTILINE)
    metrics = [dict(re.findall(r"(\w+)=([^ ]+)", line)) for line in sim_log.splitlines()
               if line.startswith("PD_METRIC ")]
    after = {str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in sources}
    stable = before == after
    status = "PASS" if stable and len(passed_cases) == 3 and "PD_ALL_CASES_PASS" in sim_log else "FAIL"
    report = {"status": status, "runner_sha256": identity["runner_sha256"], "PD_OPT_ON": False, "PD_GEMV_ON": True,
              "effective_ENABLE_PD": 0, "effective_DECODE_IMPL": 1,
              "cases": manifests, "cases_passed": passed_cases, "metrics": metrics,
              "source_stable_during_run": stable, "source_hashes_before": before,
              "source_hashes_after": after, "commands": commands,
              "logs": [p.name for p in logs], "spec_sha256": spec_hash}
    (out / "result.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if status != "PASS":
        raise RuntimeError(f"default-priority probe failed; see {logs[-1]}")
    print(json.dumps({"status": status, "out": str(out), "cases_passed": passed_cases}, indent=2))


if __name__ == "__main__":
    main()