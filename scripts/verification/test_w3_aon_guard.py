#!/usr/bin/env python3
"""Build and run the independent reference-domain C6 testbench."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "docs/spec/implementation/NAVIGATOR_W3_PS_CONTAINMENT.md"
DUT = ROOT / "tests/dma/board/w3_standalone/contain/w3_aon_guard.sv"
TB = ROOT / "tests/dma/board/w3_standalone/verify/tb_w3_aon_guard.sv"
CRITERIA = ROOT / "tests/dma/board/w3_standalone/verify/containment_criteria.md"
SPEC_SHA = "91cd8be30cb1333bf5a3f271233a4befb9fee429e8558b3cc68cec019be70267"
CRITERIA_SHA = "f1c02c2e38e9557ab55543f9f9c050a04fd2d53a1a43474b97a0ba0f09d2550c"
DUT_SHA = "67b2419b7b5fe8bb289dc91190eb83a464b4b79972d26d6d5f10374f0e9fe71d"
BASELINE = "f29672b4e651404ef5dcb1bbee1883c753946fa2"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def expected_cases():
    def snap(stage, reason, release, isolate, complete=0, contained=0, unknown=0):
        return {"stage": stage, "reason": reason, "release": release, "isolate": isolate,
                "complete": complete, "contained": contained, "unknown": unknown}
    active1 = snap(1, 0, 1, 0)
    fail = lambda reason, stage=1, complete=0, unknown=0: snap(stage, reason, 0, 1, complete, 0, unknown)
    return {
        "arm_before_por_5": snap(0, 1, 0, 1), "arm_on_fifth_edge": snap(0, 1, 0, 1),
        "precheck_reject": snap(0, 1, 0, 1), "zero_epoch_reject": snap(0, 1, 0, 1),
        "cpu_unhealthy_at_arm": snap(0, 1, 0, 1), "old_safe_ack_at_arm": snap(0, 1, 0, 1, unknown=1),
        "unknown_epoch_prearm": snap(0, 1, 0, 1), "unknown_epoch_active": fail(2),
        "unknown_arm_active": fail(6),
        "valid_arm": active1, "rearm_active": fail(6), "arm_held_high_active": fail(6),
        "six_events_action": snap(6, 0, 0, 1, complete=1),
        "fresh_ack_contained": snap(6, 0, 0, 1, complete=1, contained=1),
        "ack_drop_unknown_latched": snap(6, 0, 0, 1, complete=1, unknown=1),
        "host_tick_23": active1, "host_tick_24": fail(3), "heartbeat_refresh": active1,
        "stage_tick_63": active1, "stage_tick_64": fail(4),
        "stage_beats_host_same_edge": fail(4),
        "stage_last_legal_event": snap(2, 0, 1, 0), "stage_expiry_beats_event": fail(4),
        "host_expiry_beats_event": fail(3), "wrong_epoch": fail(6), "wrong_stage": fail(6),
        "target_fault": fail(7), "unknown_event_epoch": fail(6),
        "duplicate_out_of_order": fail(6, stage=2),
        "cpu_reset_active": fail(2), "cpu_recovery_no_reopen": fail(2),
        "cpu_beats_early_ack_same_edge": fail(2, unknown=1),
        "ack_on_action_edge_rejected": fail(0, stage=6, complete=1, unknown=1),
        "ack_wait_tick_15": snap(6, 0, 0, 1, complete=1),
        "ack_wait_tick_16": fail(0, stage=6, complete=1, unknown=1),
        "late_ack_no_recovery": fail(0, stage=6, complete=1, unknown=1),
        "ack_visible_tick_15": snap(6, 0, 0, 1, complete=1, contained=1),
        "ack_visible_tick_16_too_late": fail(0, stage=6, complete=1, unknown=1),
        "subcycle_ack_not_trusted": fail(0, stage=6, complete=1, unknown=1),
        "unknown_safe_ack_not_trusted": fail(0, stage=6, complete=1, unknown=1),
        "ref_clock_loss_external_unknown": active1,
        "ref_clock_resume_budget": fail(3), "cpu_reset_keeps_aon_reason": fail(3),
        "ref_clock_loss_in_ackwait_external_unknown": snap(6, 0, 0, 1, complete=1),
        "ref_clock_ackwait_resume": fail(0, stage=6, complete=1, unknown=1),
        "aon_por_clears_generation": snap(0, 0, 0, 0),
        "total_tick_319": snap(6, 0, 1, 0), "total_beats_stage": fail(5, stage=6),
        "event_ack_not_containment": snap(2, 0, 1, 0),
    }


def parse_cases(output):
    found = {}
    for line in output.splitlines():
        if not line.startswith("CASE|"):
            continue
        parts = line.split("|")
        if len(parts) != 4:
            continue
        name, result, raw = parts[1], parts[2], parts[3]
        values = {k: int(v) for k, v in re.findall(r"(stage|reason|release|isolate|complete|contained|unknown|ack|active_cycles)=(-?\d+)", raw)}
        found[name] = {"tb_verdict": result, "observed": values, "raw_line": line}
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output_dir", type=Path, help="new directory under build/w3-ps-contain")
    args = ap.parse_args()
    out = args.output_dir.resolve()
    build_root = (ROOT / "build/w3-ps-contain").resolve()
    report_path = out / "aon-check.json"
    if out.parent != build_root or out.exists():
        ap.error("output directory must be new and directly under build/w3-ps-contain")
    if not SPEC.is_file() or sha(SPEC.read_bytes()) != SPEC_SHA:
        ap.error("frozen containment specification hash mismatch")
    if not CRITERIA.is_file() or sha(CRITERIA.read_bytes()) != CRITERIA_SHA:
        ap.error("independent containment criteria hash mismatch")
    if not DUT.is_file() or not TB.is_file():
        ap.error("missing DUT or independent testbench")
    if sha(DUT.read_bytes()) != DUT_SHA:
        ap.error("DUT does not match the bound RTL snapshot")
    iverilog = Path("D:/iverilog/bin/iverilog.exe")
    vvp = Path("D:/iverilog/bin/vvp.exe")
    if not iverilog.is_file() or not vvp.is_file():
        ap.error("Icarus Verilog tools not found at required paths")
    out.mkdir(parents=True, exist_ok=False)
    exe = out / "aon-test.vvp"
    compile_cmd = [str(iverilog), "-g2012", "-s", "tb_w3_aon_guard", "-o", str(exe), str(DUT), str(TB)]
    build = subprocess.run(compile_cmd, cwd=ROOT, capture_output=True, text=True, timeout=60, check=False)
    sim = None
    if build.returncode == 0:
        sim = subprocess.run([str(vvp), str(exe)], cwd=ROOT, capture_output=True, text=True, timeout=120, check=False)
    raw = "" if sim is None else sim.stdout + sim.stderr
    (out / "simulator.log").write_text(raw, encoding="utf-8")
    observed = parse_cases(raw)
    expectations = expected_cases()
    results = {}
    for name, exp in expectations.items():
        got = observed.get(name)
        if got is None:
            results[name] = {"verdict": "ERROR", "expected": exp, "observed": None}
            continue
        fields = got["observed"]
        matched = got["tb_verdict"] == "PASS" and all(fields.get(k) == v for k, v in exp.items())
        external = "UNKNOWN" if name.startswith("ref_clock_loss_") else None
        results[name] = {"verdict": "PASS" if matched else "FAIL", "expected": exp,
                         "observed": fields, "external_verdict": external, "tb_verdict": got["tb_verdict"]}
    extras = sorted(set(observed) - set(expectations))
    aggregate = "PASS" if build.returncode == 0 and sim is not None and sim.returncode == 0 and not extras and all(r["verdict"] == "PASS" for r in results.values()) else "FAIL"
    report = {
        "task": "C6 independent reference-domain RTL verification",
        "baseline": BASELINE,
        "spec_sha256": SPEC_SHA,
        "criteria_sha256": CRITERIA_SHA,
        "dut": {"path": str(DUT), "sha256": sha(DUT.read_bytes())},
        "testbench": {"path": str(TB), "sha256": sha(TB.read_bytes())},
        "tools": {"iverilog": "12.0 devel", "vvp": "12.0 devel"},
        "commands": [{"argv": compile_cmd, "returncode": build.returncode,
                      "stdout": build.stdout, "stderr": build.stderr},
                     None if sim is None else {"argv": [str(vvp), str(exe)], "returncode": sim.returncode,
                                               "stdout": sim.stdout, "stderr": sim.stderr}],
        "cases": results,
        "unexpected_cases": extras,
        "case_count": len(results),
        "aggregate": aggregate,
        "scope_limit": "reference-domain simulation only; clock loss is externally classified UNKNOWN",
    }
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"aggregate": aggregate, "case_count": len(results), "failed": [k for k, v in results.items() if v["verdict"] != "PASS"], "output": str(report_path)}, indent=2))
    return 0 if aggregate == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
