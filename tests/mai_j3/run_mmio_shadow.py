#!/usr/bin/env python3
"""Independent current-vs-529a92a MMIO descriptor-validation replay."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_ROOT = (ROOT / "build" / "j3-check").resolve()
BASELINE = "529a92a8f082f9286797dd9920a738831ae54671"


def sha(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def run(cmd: list[str], cwd: Path, log: Path) -> None:
    p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, encoding="utf-8", errors="replace",
                       env={**os.environ, "TEMP": str(ROOT / "build" / "j3-temp"),
                            "TMP": str(ROOT / "build" / "j3-temp")})
    log.write_text(p.stdout, encoding="utf-8")
    print(p.stdout, end="")
    if p.returncode:
        raise RuntimeError(f"command failed rc={p.returncode}; see {log}")


def parse_cases(log: Path) -> dict[str, dict]:
    out = {}
    pattern = re.compile(
        r"^J3_MMIO_CASE\s+(\S+)\s+rc=(\d+)\s+expected=(\d+)\s+"
        r"starts=(\d+)\s+expected_starts=(\d+)\s+submit_cycles=(\d+)$", re.M)
    for m in pattern.finditer(log.read_text(encoding="utf-8", errors="replace")):
        name, rc, exp, starts, exp_starts, cycles = m.groups()
        out[name] = {"rc": int(rc), "expected_rc": int(exp), "starts": int(starts),
                     "expected_starts": int(exp_starts), "submit_cycles": int(cycles)}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--iverilog", type=Path, default=Path(r"D:\iverilog\bin\iverilog.exe"))
    ap.add_argument("--vvp", type=Path, default=Path(r"D:\iverilog\bin\vvp.exe"))
    ap.add_argument("--git", default="git")
    args = ap.parse_args()
    if ROOT != Path(r"D:\Github_Project\NNA-J3"):
        raise SystemExit(f"unexpected checkout root {ROOT}")
    out = args.out.resolve()
    if not out.is_relative_to(OUT_ROOT):
        raise SystemExit(f"--out must remain below {OUT_ROOT}")
    out.mkdir(parents=True, exist_ok=False)
    git_out = subprocess.run([args.git, "show", f"{BASELINE}:pl/rtl/control/mai_j2_mmio.sv"],
                             cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if git_out.returncode:
        raise SystemExit(git_out.stderr.decode(errors="replace"))
    baseline_text = git_out.stdout.decode("utf-8")
    old_decl = "module mai_j2_mmio #("
    if baseline_text.count(old_decl) != 1:
        raise SystemExit("baseline declaration not unique; refusing to alter generated copy")
    baseline_text = baseline_text.replace(old_decl, "module mai_j2_mmio_baseline #(", 1)
    baseline_file = out / "mai_j2_mmio_baseline.sv"
    baseline_file.write_text(baseline_text, encoding="utf-8", newline="\n")

    pkg = ROOT / "contracts" / "mai_v2_j13" / "generated" / "mai_v2_pkg.sv"
    tb = ROOT / "tests" / "mai_j3" / "tb_mmio_shadow.sv"
    current = ROOT / "pl" / "rtl" / "control" / "mai_j2_mmio.sv"
    run([str(args.iverilog), "-g2012", "-Wall", "-s", "tb_mmio_shadow", "-o", "current.vvp",
         str(pkg), str(current), str(tb)], out, out / "compile-current.log")
    run([str(args.vvp), "-n", "current.vvp"], out, out / "current.log")
    run([str(args.iverilog), "-g2012", "-Wall", "-DMAI_BASELINE", "-s", "tb_mmio_shadow",
         "-o", "baseline.vvp", str(pkg), str(baseline_file), str(tb)], out,
        out / "compile-baseline.log")
    run([str(args.vvp), "-n", "baseline.vvp"], out, out / "baseline.log")

    current_cases = parse_cases(out / "current.log")
    baseline_cases = parse_cases(out / "baseline.log")
    if len(current_cases) != 14 or len(baseline_cases) != 14:
        raise SystemExit(f"expected 14 cases each, got current={len(current_cases)} baseline={len(baseline_cases)}")
    diffs = []
    for name in sorted(current_cases):
        cur, old = current_cases[name], baseline_cases.get(name)
        if old is None:
            diffs.append(f"missing baseline case {name}")
            continue
        for key in ("rc", "expected_rc", "starts", "expected_starts"):
            if cur[key] != old[key]:
                diffs.append(f"{name}.{key}: current={cur[key]} baseline={old[key]}")
        if cur["rc"] != cur["expected_rc"] or cur["starts"] != cur["expected_starts"]:
            diffs.append(f"{name}: expected semantic result mismatch")
    summary = {
        "baseline": BASELINE,
        "baseline_source_sha256": sha(baseline_file),
        "current_source_sha256": sha(current),
        "testbench_sha256": sha(tb),
        "package_sha256": sha(pkg),
        "baseline_cases": baseline_cases,
        "current_cases": current_cases,
        "differences": diffs,
        "cases": len(current_cases),
        "deployable": False,
        "status": "FAIL" if diffs else "PASS",
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"J3_MMIO_COMPARE {summary['status']} cases={len(current_cases)} output={out / 'summary.json'}")
    for d in diffs:
        print(f"J3_MMIO_DIFF {d}")
    return 2 if diffs else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"J3_MMIO_RUN_ERROR {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(2)
