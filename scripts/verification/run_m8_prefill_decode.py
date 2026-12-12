#!/usr/bin/env python3
"""Generate independent PD-01 vectors, run the real M8 PD top, and retain logs."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "reports/P7-001/20261201-u2-t5-byte-02"
ALLOWED_OUT = ROOT / "build/pd01/verify"


@dataclass
class Case:
    label: str
    m: int
    n: int
    k: int
    za: int
    mode: int
    pace: int = 0
    kind: str = "random"
    seed: int = 0x5EED0001
    expected_error: int = 0
    busy_probe: int = 0
    pace_seed: int = 0


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def u64_lines(data: bytes) -> str:
    if len(data) % 8:
        raise ValueError("stream is not a multiple of 8 bytes")
    return "".join(f"{int.from_bytes(data[i:i+8], 'little'):016x}\n" for i in range(0, len(data), 8))


def pack_input(a: np.ndarray, b: np.ndarray) -> bytes:
    m, k = a.shape
    _, n = b.shape
    chunks: list[bytes] = []
    for r in range(m):
        for k0 in range(0, k, 8):
            row = bytes(int(x) for x in a[r, k0:k0+8])
            chunks.append(row + bytes([0xD5]) * (8 - len(row)))
    for n0 in range(0, n, 16):
        for kk in range(k):
            for half in range(2):
                col0 = n0 + 8 * half
                row = b[kk, col0:min(n, col0+8)].astype(np.int8, copy=False).tobytes()
                chunks.append(row + bytes([0xA6]) * (8 - len(row)))
    return b"".join(chunks)


def pack_output(c: np.ndarray) -> bytes:
    m, n = c.shape
    out = bytearray()
    beat_count = m * ((n + 1) // 2)
    emitted = 0
    for n0 in range(0, n, 16):
        valid_n = min(16, n - n0)
        for m0 in range(0, m, 16):
            valid_m = min(16, m - m0)
            for r in range(m0, m0 + valid_m):
                for col in range(0, valid_n, 2):
                    low = int(c[r, n0 + col]) & 0xFFFFFFFF
                    high_valid = col + 1 < valid_n
                    high = (int(c[r, n0 + col + 1]) & 0xFFFFFFFF) if high_valid else 0
                    data = low | (high << 32)
                    keep = 0xFF if high_valid else 0x0F
                    emitted += 1
                    last = int(emitted == beat_count)
                    out.extend(f"{data:016x} {keep:02x} {last}\n".encode("ascii"))
    if emitted != beat_count:
        raise AssertionError(f"bad output serialization: {emitted} != {beat_count}")
    return bytes(out)


def real_case(projection: str, m: int, mode: int, pace: int = 0) -> tuple[Case, np.ndarray, np.ndarray, np.ndarray]:
    tag = "p1" if projection == "OUT" else "p2"
    k = 2432 if projection == "OUT" else 640
    za = 114 if projection == "OUT" else 1
    a = np.fromfile(FIXTURE / f"{tag}.a.bin", np.uint8).reshape(32, k)[:m].copy()
    b = np.fromfile(FIXTURE / f"{tag}.b.bin", np.int8).reshape(k, 192).copy()
    c = (a.astype(np.int64) - za) @ b.astype(np.int64)
    return Case(f"real_{projection.lower()}_m{m}_mode{mode}_pace{pace}", m, 192, k, za, mode, pace, "real"), a, b, c


def synth_case(case: Case) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    rng = np.random.default_rng(case.seed)
    a = rng.integers(0, 256, size=(case.m, case.k), dtype=np.uint8)
    b = rng.integers(-128, 128, size=(case.k, case.n), dtype=np.int16).astype(np.int8)
    if case.kind == "extrema":
        a[...] = 255
        a[:, ::2] = 0
        bwide = np.full((case.k, case.n), -128, dtype=np.int16)
        bwide[:, 1::2] = 127
        if case.k > 1:
            bwide[case.k // 2:, :] = -bwide[case.k // 2:, :]
        b = bwide.astype(np.int8)
    elif case.kind == "gemv_extreme":
        a[...] = 0
        bwide = np.zeros((case.k, case.n), dtype=np.int16)
        lane_values = (-128, 127, -1, 0)
        for col in range(case.n):
            bwide[:, col] = lane_values[col % len(lane_values)]
        if case.k > 1 and case.n > 2:
            bwide[:case.k // 2, 2] = -1
            bwide[case.k // 2:, 2] = 1
        if case.k > 1 and case.n > 5:
            bwide[:case.k // 2, 5] = 127
            bwide[case.k // 2:, 5] = -127
        b = bwide.astype(np.int8)
    c64 = (a.astype(np.int64) - case.za) @ b.astype(np.int64)
    if np.any(c64 < -(1 << 31)) or np.any(c64 > (1 << 31) - 1):
        raise AssertionError("the defined INT8 contract must remain in signed INT32")
    return a, b, c64


def build_cases(variant: str, suite: str) -> list[tuple[Case, np.ndarray, np.ndarray, np.ndarray]]:
    result: list[tuple[Case, np.ndarray, np.ndarray, np.ndarray]] = []
    impl_pd = variant != "generic"
    if suite == "pipeline":
        if variant != "shared":
            raise ValueError("the pipeline comparison uses the shared array")
        for projection in ("FFN3", "OUT"):
            for m in (1, 16, 17, 32):
                result.append(real_case(projection, m, 2 if m == 1 else 1))
        return result
    if suite == "throughput":
        if variant != "shared":
            raise ValueError("the throughput audit is defined only for the shared-array build")
        for m, mode in ((1, 2), (32, 1)):
            profiles = ((0, "none"), (1, "combined"), (4, "input_only"), (5, "sink_only"))
            for pace, tag in profiles:
                case, a, b, c = real_case("FFN3", m, mode, pace)
                case.label = f"throughput_ffn3_m{m}_mode{mode}_{tag}"
                result.append((case, a, b, c))
        case, a, b, c = real_case("FFN3", 32, 1, 6)
        case.label = "throughput_ffn3_m32_mode1_sink_1of4"
        result.append((case, a, b, c))
        return result
    if suite in ("core", "all"):
        for projection in ("OUT", "FFN3"):
            for m in ((1, 16, 32) if variant == "generic" else (32,)):
                result.append(real_case(projection, m, 0))
            if impl_pd:
                for m in (16, 32):
                    result.append(real_case(projection, m, 1))
                result.append(real_case(projection, 1, 2))
        # Matched real-FFN3 mode0 pacing in generic/shared/GEMV builds.
        result.append(real_case("FFN3", 1, 0, 1))
        result.append(real_case("FFN3", 16, 0, 1))
        if variant == "shared" or variant == "gemv":
            result.append(real_case("FFN3", 16, 1, 1))
            result.append(real_case("FFN3", 1, 2, 1))
        if variant == "generic":
            invalid = Case("disabled_mode_rejected", 2, 16, 9, 0, 1, expected_error=1)
            result.append((invalid, np.zeros((2, 9), dtype=np.uint8), np.zeros((9, 16), dtype=np.int8),
                           np.zeros((2, 16), dtype=np.int64)))
        else:
            busy = Case("busy_command_probe", 2, 9, 9, 0, 1, busy_probe=1, seed=0x5EED0101)
            result.append((busy, *synth_case(busy)))
    if suite in ("boundaries", "all") and impl_pd:
        # This small deterministic set spans all required M/N/K edge classes;
        # real projections above cover K=640/2432 at full scale.
        boundary = [
            Case("edge_m1_n1_k1_extreme", 1, 1, 1, 255, 2, kind="extrema", seed=0x5EED0001),
            Case("edge_m2_n7_k7", 2, 7, 7, 0, 1, pace=2, seed=0x5EED0002, pace_seed=0x1ACE0002),
            Case("edge_m16_n8_k8_extreme", 16, 8, 8, 255, 1, kind="extrema", seed=0x5EED0003),
            Case("edge_m17_n9_k9", 17, 9, 9, 0, 1, pace=2, seed=0x5EED0004, pace_seed=0x1ACE0004),
            Case("edge_m32_n15_k1", 32, 15, 1, 255, 1, kind="extrema", seed=0x5EED0005),
            Case("edge_m2_n16_k640", 2, 16, 640, 0, 1, pace=2, seed=0x5EED0006, pace_seed=0x1ACE0006),
            Case("edge_m2_n17_k2432", 2, 17, 2432, 255, 1, pace=2, seed=0x5EED0007, pace_seed=0x1ACE0007),
            Case("edge_m32_n192_k7", 32, 192, 7, 0, 1, seed=0x5EED0008),
            Case("invalid_mode3", 1, 1, 1, 0, 3, expected_error=1),
            Case("invalid_prefill_m1", 1, 16, 9, 0, 1, expected_error=1),
            Case("invalid_zero_dimension", 0, 16, 9, 0, 0, expected_error=1),
            Case("invalid_m33", 33, 1, 1, 0, 0, expected_error=1),
            Case("invalid_n193", 1, 193, 1, 0, 0, expected_error=1),
            Case("invalid_k2433", 1, 1, 2433, 0, 0, expected_error=1),
            Case("invalid_n0", 1, 0, 1, 0, 0, expected_error=1),
            Case("invalid_decode_m2", 2, 1, 1, 0, 2, expected_error=1),
            Case("invalid_zero_k", 1, 16, 0, 0, 0, expected_error=1),
            Case("early_s_last", 2, 9, 9, 0, 1, expected_error=2),
            Case("missing_s_last", 2, 16, 9, 255, 1, expected_error=3),
            Case("gemv_extremes_za255_k2432_n17", 1, 17, 2432, 255, 2, kind="gemv_extreme", seed=0x5EED0009),
            Case("gemv_bad_last_1x1_k1", 1, 1, 1, 255, 2, expected_error=3),
            Case("gemv_retry_after_bad_last", 1, 1, 1, 255, 2, seed=0x5EED0010),
            Case("shared_bad_last_1x1_k1", 2, 1, 1, 0, 1, expected_error=3),
            Case("shared_retry_after_bad_last", 2, 1, 1, 0, 1, seed=0x5EED0011),
            Case("gemv_bad_last_mid_k1", 1, 1, 2, 255, 2, expected_error=4),
            Case("gemv_retry_after_mid_bad_last", 1, 1, 2, 255, 2, seed=0x5EED0018),
            Case("shared_bad_last_mid_k1", 2, 1, 2, 0, 1, expected_error=4),
            Case("shared_retry_after_mid_bad_last", 2, 1, 2, 0, 1, seed=0x5EED0019),
            Case("ack_busy_ignored", 2, 9, 9, 0, 1, busy_probe=8, seed=0x5EED0020),
            Case("os_sticky_fault_immediate_ack", 2, 2, 2, 0, 0, expected_error=1, busy_probe=7, seed=0x5EED0021),
            Case("retry_after_os_fault_mode_switch", 1, 1, 1, 255, 2, seed=0x5EED0022),
            Case("reset_active_a", 2, 9, 9, 0, 0, busy_probe=5, seed=0x5EED0012),
            Case("reset_active_b_half", 1, 1, 1, 0, 2, busy_probe=6, seed=0x5EED0013),
            Case("reset_stalled_result", 1, 1, 1, 0, 2, pace=3, busy_probe=4, seed=0x5EED0014),
            Case("reset_from_success_terminal", 1, 1, 1, 0, 2, busy_probe=2, seed=0x5EED0015),
            Case("reset_from_error_terminal", 1, 1, 1, 0, 3, expected_error=1, busy_probe=3, seed=0x5EED0016),
            Case("retry_after_reset", 1, 1, 1, 0, 2, seed=0x5EED0017),
        ]
        for case in boundary:
            if case.expected_error:
                a = np.zeros((case.m, case.k), dtype=np.uint8)
                b = np.zeros((case.k, case.n), dtype=np.int8)
                c = np.zeros((case.m, case.n), dtype=np.int64)
                result.append((case, a, b, c))
            else:
                result.append((case, *synth_case(case)))
    return result


def run(args: argparse.Namespace) -> dict:
    variant_bits = {"generic": (0, 0), "shared": (1, 0), "gemv": (1, 1)}[args.variant]
    out = args.out.resolve()
    if ALLOWED_OUT not in out.parents:
        raise ValueError(f"output must be below {ALLOWED_OUT}")
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"use a fresh evidence directory: {out}")
    out.mkdir(parents=True, exist_ok=True)
    if args.overlap and args.variant != "shared":
        raise ValueError("--overlap selects the PD-02 shared build")
    cases = build_cases(args.variant, args.suite)
    if args.overlap and args.suite in ("boundaries", "all"):
        extra = [
            Case("ring_wrap_tail", 1, 191, 137, 255, 2, pace=2, seed=121, pace_seed=0x1ACE0010),
            Case("three_panel_tail", 17, 49, 13, 37, 1, pace=2, seed=122, pace_seed=0x1ACE0011),
            Case("late_bad_last_queued_c", 1, 32, 48, 1, 2, pace=3, expected_error=3),
            Case("recover_queued_error", 32, 35, 7, 127, 1, pace=6, seed=123),
            Case("reset_queued_c", 32, 32, 7, 255, 1, pace=3, busy_probe=4, seed=124),
            Case("recover_queued_reset", 1, 192, 7, 0, 2, seed=125),
        ]
        for c in extra:
            cases.append((c, *synth_case(c)))
    if args.case_filter:
        cases = [entry for entry in cases if entry[0].label == args.case_filter]
        if not cases:
            raise ValueError(f"case filter did not match: {args.case_filter}")
    rows = [str(len(cases))]
    case_manifest = []
    for index, (case, a, b, c) in enumerate(cases):
        input_blob = pack_input(a, b)
        output_blob = pack_output(c)
        inp = out / f"input_{index:03d}.hex"
        exp = out / f"expected_{index:03d}.txt"
        inp.write_text(u64_lines(input_blob), encoding="ascii")
        exp.write_bytes(output_blob)
        rows.append(f"{case.label} {case.m} {case.n} {case.k} {case.za} {case.mode} {case.pace} {case.expected_error} {case.busy_probe} {case.pace_seed} {inp.name} {exp.name}")
        case_manifest.append({"label": case.label, "m": case.m, "n": case.n, "k": case.k, "za": case.za,
                              "mode": case.mode, "pace": case.pace, "kind": case.kind, "seed": case.seed,
                              "expected_error": case.expected_error,
                              "busy_probe": case.busy_probe,
                              "pace_seed": case.pace_seed,
                              "a_sha256": sha256(a.tobytes()), "b_sha256": sha256(b.tobytes()),
                              "input_stream_sha256": sha256(input_blob), "expected_stream_sha256": sha256(output_blob),
                              "expected_output_beats": case.m * ((case.n + 1) // 2)})
    (out / "cases.txt").write_text("\n".join(rows) + "\n", encoding="ascii")
    sim = args.sim
    sources = [ROOT / "pl/rtl/dataflow/m7_a_panel_cache.sv", ROOT / "pl/rtl/compute/systolic_array.sv",
               ROOT / "pl/rtl/compute/compute_engine_top.sv", ROOT / "pl/rtl/compute/m8_pd_gemv.sv",
               ROOT / "pl/rtl/compute/m8_prefill_decode_top.sv", ROOT / "pl/tb/compute/tb_m8_prefill_decode.sv"]
    source_hashes_before = {str(p.relative_to(ROOT)): sha256(p.read_bytes()) for p in sources}
    spec_path = ROOT / "docs/spec/implementation/M8_PREFILL_DECODE_V01.md"
    if args.overlap:
        spec_path = ROOT / "docs/spec/implementation/M8_SHARED_OVERLAP_V02.md"
    spec_hash = sha256(spec_path.read_bytes())
    runner_hash = sha256(Path(__file__).read_bytes())
    identity = {"baseline_commit": "4759826ce45eed69122ed3d3dec9eb1292aab926",
                "working_commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                                   capture_output=True, check=True).stdout.strip(),
                "spec_sha256": spec_hash, "runner_sha256": runner_hash,
                "variant": args.variant, "suite": args.suite, "simulator": args.sim,
                "case_filter": args.case_filter, "overlap": args.overlap,
                "source_hashes_before_compile": source_hashes_before}
    (out / "snapshot_before.json").write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
    if sim == "xsim":
        xvlog, xelab, xsim = (shutil.which(x) for x in ("xvlog", "xelab", "xsim"))
        if not (xvlog and xelab and xsim):
            raise RuntimeError("XSim requires xvlog, xelab, xsim")
        commands = [
            [xvlog, "--sv", *( ["--define", "PD_OPT_ON"] if variant_bits[0] else [] ),
             *( ["--define", "PD_GEMV_ON"] if variant_bits[1] else [] ),
             *( ["--define", "PD_OVERLAP"] if args.overlap else [] ), *map(str, sources)],
            [xelab, "--mt", "2", "--timescale", "1ns/1ps", "--override_timeunit", "--override_timeprecision", "tb_m8_prefill_decode", "-s", "pd_verify"],
            [xsim, "pd_verify", "--runall", "--onerror", "quit"],
        ]
        log_paths = [out / "xvlog.log", out / "xelab.log", out / "xsim.log"]
    else:
        iverilog, vvp = shutil.which("iverilog"), shutil.which("vvp")
        if not (iverilog and vvp):
            raise RuntimeError("iverilog and vvp are required")
        defines = (["-DPD_OPT_ON"] if variant_bits[0] else []) + (["-DPD_GEMV_ON"] if variant_bits[1] else [])
        if args.overlap:
            defines.append("-DPD_OVERLAP")
        commands = [[iverilog, "-g2012", "-s", "tb_m8_prefill_decode", *defines,
                     "-o", str(out/"sim"), *map(str, sources)],
                    [vvp, str(out/"sim")]]
        log_paths = [out / "compile.log", out / "sim.log"]
    for command, log in zip(commands, log_paths):
        result = subprocess.run(command, cwd=out, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=1200 if log.name == "xsim.log" else 300)
        log.write_text(result.stdout, encoding="utf-8")
        if result.returncode:
            (out / "failure.json").write_text(json.dumps({"status": "FAIL", "phase": log.stem,
                "returncode": result.returncode, "command": [str(x) for x in command],
                "log": log.name, "snapshot_before": "snapshot_before.json"}, indent=2) + "\n", encoding="utf-8")
            raise RuntimeError(f"command failed ({result.returncode}): {' '.join(map(str, command))}; see {log}")
    sim_log = log_paths[-1].read_text(encoding="utf-8", errors="replace")
    metrics = [dict(re.findall(r"(\w+)=([^ ]+)", line)) for line in sim_log.splitlines() if line.startswith("PD_METRIC ")]
    if args.suite == "throughput":
        metric_fields = ["case", "mode", "M", "N", "K", "ZA", "pace", "pace_seed",
                         "E0", "first_C", "last_C", "DONE", "cmd_to_first_C", "cmd_to_last_C", "cmd_to_done",
                         "A_fire", "B_fire", "C_fire", "A_stall", "B_stall", "C_stall",
                         "ACK_TO_E0", "PREV_MODE", "MODE_SWITCH"]
        with (out / "throughput.csv").open("w", newline="", encoding="utf-8") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=metric_fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(metrics)
    cases_passed = len(re.findall(r"^PD_CASE_PASS case=", sim_log, re.MULTILINE))
    passed = "PD_ALL_CASES_PASS" in sim_log and cases_passed == len(cases)
    source_hashes_after = {str(p.relative_to(ROOT)): sha256(p.read_bytes()) for p in sources}
    source_stable = source_hashes_before == source_hashes_after
    passed = passed and source_stable
    report = {"status": "PASS" if passed else "FAIL", "variant": args.variant, "suite": args.suite,
              "simulator": args.sim, "compile_defines": {"PD_ENABLE": variant_bits[0], "PD_DECODE_IMPL": variant_bits[1],
                                  **({"PD_OVERLAP": 1} if args.overlap else {})},
              "case_filter": args.case_filter,
              "cases_passed": cases_passed,
              "baseline_commit": "4759826ce45eed69122ed3d3dec9eb1292aab926",
              "spec_sha256": spec_hash, "runner_sha256": runner_hash,
              "cases": case_manifest, "metrics": metrics,
              "pacing_profiles": ({"0":"no throttling", "1":"combined: input (cycle%13)<9 and sink (cycle%17)>=4",
                                   "4":"input only: (cycle%13)<9", "5":"sink only: (cycle%17)>=4",
                                   "6":"M32 sink only: ready when cycle%4==0"} if args.suite == "throughput" else {}),
              "source_hashes_before": source_hashes_before, "source_hashes_after": source_hashes_after,
              "source_stable_during_run": source_stable,
              "commands": [[str(x) for x in cmd] for cmd in commands],
              "logs": [p.name for p in log_paths]}
    (out / "result.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if not passed:
        (out / "failure.json").write_text(json.dumps({"status": "FAIL", "phase": "simulation",
            "snapshot_before": "snapshot_before.json", "log": log_paths[-1].name,
            "metrics_seen": len(metrics), "cases_expected": len(cases)}, indent=2) + "\n", encoding="utf-8")
        raise RuntimeError(f"simulation did not report all cases PASS; see {log_paths[-1]}")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", choices=("generic", "shared", "gemv"), required=True)
    parser.add_argument("--suite", choices=("core", "boundaries", "all", "throughput", "pipeline"), default="core")
    parser.add_argument("--sim", choices=("xsim", "iverilog"), default="xsim")
    parser.add_argument("--overlap", action="store_true", help="enable PD-02 in the shared build")
    parser.add_argument("--case-filter", default="", help="run one exact named case for fast replay")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = run(args)
    print(json.dumps({"status": report["status"], "variant": report["variant"], "suite": report["suite"],
                      "out": str(args.out.resolve()), "metrics": len(report["metrics"])}, indent=2))


if __name__ == "__main__":
    main()
