#!/usr/bin/env python3
"""Compile and exercise production matrix.c with a host-only ops substitute.

Positive result bytes come from a SHA-bound XSim run of the real RTL. The C
platform models register/IRQ/time/memory callbacks only; it has no MAC loop.
"""
from __future__ import annotations

import hashlib
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
VERIFY = Path(__file__).resolve().parent
TREE = ROOT / "tests/dma/board/w3_standalone"
REF = ROOT / "reports/P7-003/20261212-w3-asr/reference.json"
XDIR = ROOT / "build/w3-matrix/xsim-1797121654191842000"
EXPECTED_SOURCES = {
    "pl/rtl/integration/navigator_matrix_w0_engine.sv": "ca8af28a381d7458e6a28958413cd63df18454f6a2832725d03f50f34c63494b",
    "pl/rtl/integration/matrix_w0_mmio.sv": "3f341c03ada370f3ff9767e86d66ef378ed248dac91e26621dd5f1102a349c0b",
    "pl/rtl/integration/matrix_w0_projection.sv": "8ef4ff4da2cd0fa0b4f38e540140636e45cedb325b8932520f6bcfc9960904bc",
    "pl/tb/dataflow/tb_matrix_w3_engine.sv": "10ce2e320f57781a2fe7a1d6bb1438d6f7f09d64f607433f602e562a7173118d",
}
PERMITS = [
    "version", "board_part_ok", "boot_jtag_sd_removed", "no_os_or_other_debugger",
    "cpu0_exclusive", "cpu1_held_reset", "all_other_masters_quiescent",
    "ddr_exclusive_range", "elf_and_report_nonoverlap", "arm_privileged_cpu0",
    "mmu_dcache_icache_off", "pl310_disabled_clean", "no_cached_alias_or_dma_speculation",
    "ps_init_identity_ok", "bitstream_identity_ok", "fabric_postconfig_ok",
    "hp0_hp2_reset_and_quiescence_proven", "gp0_access_upper_bound_proven",
    "irq63_cpu0_exclusive_configured", "independent_timer_valid", "input_payload_hashes_ok",
    "ps_clock_tree_identity_ok", "fclk0_ungated_no_bypass", "clock_measurement_accepted",
    "clock", "clock_error", "nonce", "job",
]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(path: Path) -> str:
    return sha(path.read_bytes())


def die(message: str) -> None:
    raise SystemExit("BLOCKED: " + message)


def check_xsim(name: str, manifest: dict) -> Path:
    xname = f"{name}-full"
    result = json.loads((XDIR / "result.json").read_text(encoding="utf-8"))
    if result.get("scope") != "XSIM_ENGINE_MOCK_MOVERS" or result.get("board_tested") is not False or result.get("deployable") is not False:
        die("XSim evidence does not carry the required HOST/non-deployable labels")
    for rel, expected in EXPECTED_SOURCES.items():
        current = digest(ROOT / rel)
        if current != expected or result.get("sources", {}).get(rel) != expected:
            die(f"XSim source snapshot mismatch: {rel}")
    case = result["cases"].get(xname)
    if not case:
        die(f"missing XSim case {xname}")
    path = XDIR / f"{xname}.i32le"
    raw = path.read_bytes()
    if len(raw) != 24576 or sha(raw) != manifest["golden"][name]["sha256"]["c.i32le"] or sha(raw) != case["c_sha256"]:
        die(f"XSim result {xname} is not the fixed full golden byte-for-byte")
    log = (XDIR / f"{xname}.log").read_text(encoding="utf-8", errors="replace")
    if "W3_RESULT" not in log or "all_match=1" not in log or "W3_RAM_PASS" not in log:
        die(f"XSim transcript lacks positive result for {xname}")
    counts = [int(x) for x in re.findall(r"W3_COUNT idx=\d+ raw=(\d+)", log)]
    if counts != case["counts"]:
        die(f"XSim W3_COUNT transcript mismatch for {xname}: {counts}")
    fixed_counts = ([52,384,143360,24576,0,0,15360,24925,0,494] if name == "FFN3"
                    else [150,384,544768,24576,0,0,58368,75129,0,494])
    if counts != fixed_counts:
        die(f"platform-substitute frozen counts do not match XSim {xname}: {counts}")
    return path


def emit_array(name: str, raw: bytes) -> str:
    lines = [f"const uint8_t {name}[] = {{"]
    for at in range(0, len(raw), 24):
        lines.append("    " + ",".join(f"0x{x:02x}" for x in raw[at:at+24]) + ",")
    lines.append("};")
    return "\n".join(lines)


def make_fixture(manifest: dict, out: Path) -> None:
    chunks = []
    for projection, sym in (("FFN3", "ffn3"), ("OUT", "out")):
        for suffix, tail in (("a.u8", "a_u8"), ("bpanel.i8", "bpanel_i8"), ("c.i32le", "c_i32le")):
            raw = (ROOT / "build/w3-asr/inputs/golden" / f"{projection}.{suffix}").read_bytes()
            expected = manifest["golden"][projection]["sha256"][suffix]
            if sha(raw) != expected:
                die(f"fixed fixture hash mismatch: {projection}.{suffix}")
            chunks.append(emit_array(f"w3_{sym}_{tail}", raw))
    out.write_text("#include <stdint.h>\n" + "\n".join(chunks) + "\n", encoding="ascii")


def call(binary: Path, run_dir: Path, scenario: str, job: str, xsim: Path) -> tuple[dict, str]:
    cmd = [str(binary), scenario, job, str(xsim)]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=30)
    stem = f"{job.lower()}-{scenario}"
    (run_dir / f"{stem}.command.txt").write_text(subprocess.list2cmdline(cmd), encoding="utf-8")
    (run_dir / f"{stem}.stdout.txt").write_text(proc.stdout, encoding="utf-8")
    (run_dir / f"{stem}.stderr.txt").write_text(proc.stderr, encoding="utf-8")
    (run_dir / f"{stem}.exit-code.txt").write_text(str(proc.returncode), encoding="ascii")
    m = re.search(r"^RESULT (.+)$", proc.stdout, re.MULTILINE)
    if proc.returncode != 0 or not m:
        raise AssertionError(f"{scenario}/{job}: no RESULT, rc={proc.returncode}; {proc.stderr}")
    fields = dict(re.findall(r"(\w+)=([^ ]+)", m.group(1)))
    for k in ("rc", "error", "phase", "failure_phase", "starts", "acks", "eoi", "mmio_reads", "mmio_writes", "mem_reads", "mem_writes", "c_reads", "preflight", "live", "live_after_irq", "live_after_ack", "mismatches", "guards", "reentry_same"):
        fields[k] = int(fields[k])
    fields["counters"] = [int(x) for x in fields["counters"].split(",")]
    return fields, proc.stdout


def run_case(binary: Path, run_dir: Path, scenario: str, job: str,
             xsim: Path, expected_class: str) -> dict:
    fields, trace = call(binary, run_dir, scenario, job, xsim)
    if expected_class == "positive":
        exp_counts = [52,384,143360,24576,0,0,15360,24925,0,494] if job == "FFN3" else [150,384,544768,24576,0,0,58368,75129,0,494]
        assert fields["rc"] == 0 and fields["error"] == 0 and fields["phase"] == 9, fields
        assert (fields["starts"], fields["acks"], fields["eoi"]) == (1,1,1), fields
        assert fields["counters"] == exp_counts, fields
        assert fields["mismatches"] == 0 and fields["guards"] == 0 and fields["c_reads"] > 0, fields
        assert fields["live_after_irq"] >= 1 and fields["live_after_ack"] >= 1, fields
    else:
        assert fields["rc"] != 0 and fields["phase"] == 10, fields
        assert fields["starts"] <= 1 and fields["acks"] <= 1 and fields["eoi"] <= 1, fields
        if expected_class in ("preflight", "identity", "before_start"):
            assert fields["starts"] == fields["acks"] == fields["c_reads"] == 0, fields
        if expected_class in ("preflight", "identity"):
            assert fields["mmio_writes"] == 0 and fields["mem_writes"] == 0, fields
        if expected_class == "post_start_no_ack":
            assert fields["starts"] == 1 and fields["acks"] == 0 and fields["eoi"] == 0 and fields["c_reads"] == 0, fields
        if expected_class == "post_ack_no_publish":
            assert fields["starts"] == 1 and fields["acks"] == 1 and fields["rc"] != 0, fields
            assert (fields["c_reads"] > 0) if scenario == "c_mismatch" else (fields["c_reads"] == 0), fields
        if scenario == "reentry":
            assert fields["reentry_same"] == 1 and fields["preflight"] == 1 and fields["mmio_reads"] == 0, fields
        if scenario == "drift_after_wait":
            lines = [x for x in trace.splitlines() if x.startswith("EV ")]
            irq_at = max(i for i, x in enumerate(lines) if x == "EV irq iar=63")
            assert lines[irq_at + 1].startswith("EV live_guard"), lines[irq_at:irq_at+4]
            assert not any(x.startswith(("EV mmio_read", "EV mmio_write")) for x in lines[irq_at+2:]), lines[irq_at:]
        if scenario == "drift_after_ack":
            lines = [x for x in trace.splitlines() if x.startswith("EV ")]
            ack_at = max(i for i, x in enumerate(lines) if x == "EV ack n=1")
            assert lines[ack_at + 1].startswith("EV live_guard"), lines[ack_at:ack_at+4]
            assert not any(x.startswith(("EV mmio_read", "EV mmio_write")) for x in lines[ack_at+2:]), lines[ack_at:]
        if scenario == "late_irq":
            m = re.search(r"EV late_irq iar=63 tick=(\d+) deadline=(\d+)", trace)
            assert m and int(m.group(1)) >= int(m.group(2)), trace
            assert fields["acks"] == 0 and fields["c_reads"] == 0, fields
    return {"scenario": scenario, "job": job, "class": expected_class, **fields}


def main() -> int:
    global XDIR
    if sys.flags.optimize:
        die("Python -O disables independent assertions; run without optimization")
    parser = argparse.ArgumentParser()
    parser.add_argument("--xsim", type=Path, default=Path(os.environ.get("W3_XSIM_DIR", XDIR)))
    args = parser.parse_args()
    XDIR = args.xsim if args.xsim.is_absolute() else ROOT / args.xsim
    run_id = time.strftime("%Y%m%d-%H%M%S") + "-host"
    run_dir = ROOT / "build/w3-matrix/verify" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    manifest_raw = REF.read_bytes()
    manifest = json.loads(manifest_raw)
    xsim = {name: check_xsim(name, manifest) for name in ("FFN3", "OUT")}
    fixture = run_dir / "fixed_inputs.generated.c"
    make_fixture(manifest, fixture)
    compiler = os.environ.get("CC", "gcc")
    binary = run_dir / "w3-matrix-host.exe"
    cmd = [compiler, "-std=c11", "-O1", "-Wall", "-Wextra", "-I", str(TREE),
           str(TREE / "matrix.c"), str(VERIFY / "host_platform.c"), str(fixture), "-o", str(binary)]
    (run_dir / "compile.command.txt").write_text(subprocess.list2cmdline(cmd), encoding="utf-8")
    cp = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
    (run_dir / "compile.stdout.txt").write_text(cp.stdout, encoding="utf-8")
    (run_dir / "compile.stderr.txt").write_text(cp.stderr, encoding="utf-8")
    (run_dir / "compile.exit-code.txt").write_text(str(cp.returncode), encoding="ascii")
    if cp.returncode:
        die(f"host compile failed; see {run_dir}")

    result = []
    result.append(run_case(binary, run_dir, "positive", "FFN3", xsim["FFN3"], "positive"))
    result.append(run_case(binary, run_dir, "positive", "OUT", xsim["OUT"], "positive"))
    for case in PERMITS:
        result.append(run_case(binary, run_dir, f"deny_{case}", "FFN3", xsim["FFN3"], "preflight"))
    result.append(run_case(binary, run_dir, "reentry", "FFN3", xsim["FFN3"], "preflight"))
    for case in ("id0", "id1", "id2", "id3", "id_w0", "id_unknown", "id_mixed"):
        result.append(run_case(binary, run_dir, case, "FFN3", xsim["FFN3"], "identity"))
    before_start = ("readback_mismatch", "descriptor_last_write", "memread_error", "memwrite_error",
                    "mmio_read_error", "mmio_write_error", "drift_before_submit", "tamper_a", "tamper_b")
    for case in before_start:
        result.append(run_case(binary, run_dir, case, "FFN3", xsim["FFN3"], "before_start"))
    post_start = ("status_busy", "status_offline", "status_error", "bad_pending", "bad_count",
                  "counter_saturated", "descriptor_drift", "bad_iar", "irq_error", "timeout",
                  "late_irq", "timer_error", "timer_stall", "stuck_with_irq", "timer_backwards",
                  "ack_timer_backwards", "drift_after_wait", "drift_after_ack")
    for case in post_start:
        cls = "post_ack_no_publish" if case in ("drift_after_ack", "ack_timer_backwards") else "post_start_no_ack"
        result.append(run_case(binary, run_dir, case, "FFN3", xsim["FFN3"], cls))
    for case in ("ack_stuck", "eoi_error", "duplicate_irq", "descriptor_after_ack", "c_mismatch",
                 "guard_corrupt", "guard_a_before", "guard_a_after", "guard_b_before",
                 "guard_b_after", "guard_c_before", "guard_c_after"):
        result.append(run_case(binary, run_dir, case, "FFN3", xsim["FFN3"], "post_ack_no_publish"))

    version = subprocess.run([compiler, "--version"], capture_output=True, text=True, timeout=15)
    (run_dir / "compiler-version.stdout.txt").write_text(version.stdout, encoding="utf-8")
    bindings = {}
    bind_paths = [TREE / "matrix.h", TREE / "matrix.c", TREE / "platform.c",
                  VERIFY / "criteria.md", VERIFY / "reference_check.py", VERIFY / "run_host.py",
                  VERIFY / "host_platform.c", fixture, binary,
                  run_dir / "compiler-version.stdout.txt", REF, XDIR / "result.json"]
    bind_paths.extend([XDIR / name for name in ("compile.log", "elab.log", "xvlog.log", "xelab.log",
                                                "FFN3-full.log", "OUT-full.log")])
    for name in ("FFN3", "OUT"):
        bind_paths.extend([ROOT / "build/w3-asr/inputs/golden" / f"{name}.{suffix}"
                           for suffix in ("a.u8", "b.i8", "bpanel.i8", "c.i32le")])
        bind_paths.append(xsim[name])
    for path in bind_paths:
        bindings[str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)] = digest(path)
    (run_dir / "hashes.json").write_text(json.dumps(bindings, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = {"classification": "HOST_MATRIX_C_WITH_XSIM_RESULT_PLATFORM_SUBSTITUTE",
               "board_tested": False, "deployable": False,
               "dut_arithmetic_simulated_in_host": False,
               "xsim_outputs_verified_against_fixed_golden": True,
               "xsim_run_dir": str(XDIR), "python_version": sys.version,
               "compiler_version": version.stdout.splitlines()[0] if version.stdout else "unknown",
               "case_count": len(result),
               "limitations": [
                   "Host callbacks do not prove physical HP0/HP2 routing or distinct source handshakes.",
                   "Host callbacks do not prove measured board clock, GP0 bounded completion, DDR or GIC delivery.",
                   "Raw AXI STS tag/KEEP/LAST fault injection is not represented by this host API run.",
                   "late_irq injects IAR=63 exactly at the deadline and verifies rejection; it does not prove a physical IRQ delivered after process return.",
               ],
               "manifest_sha256": sha(manifest_raw), "cases": result,
               "status": "PASS" if all(c["rc"] == 0 if c["class"] == "positive" else c["rc"] != 0 for c in result) else "FAIL"}
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"run_dir": str(run_dir), "status": summary["status"], "case_count": len(result),
                      "classification": summary["classification"]}, indent=2))
    return 0 if summary["status"] == "PASS" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (AssertionError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"FAIL: {exc}")
