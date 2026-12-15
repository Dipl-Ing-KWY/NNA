#!/usr/bin/env python3
"""Independent offline N1 constants, source, and frozen-input binding check."""
from __future__ import annotations

import hashlib
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/n1-verify"
BASELINE = "874fde9ce660b23e0d4c4a342b2052b0a1e986ff"
EXPECTED = {
    "docs/j4/G0_SPEC.md": "d3d8fa1f31792787db4d475ba6559a5651b8fd9e32d114e7ef86619add2bdd03",
    "docs/j4/N1_SPEC.md": "55b9074cd311ebab1407eade75706afc2b2e7659b339c4d789ae70ef055cd66a",
    "reports/J4/20261215-normal/interface.json": "5284cd4c024fd9c99f103a8c9b9fbc1afa618d6aac6f6f116f69750b83aadfad",
    "reports/J2/20261214-pd03-rtl/freeze.json": "0542037e0d9d646430a1a43d67ab56b9bcb89c02828c779852f1b93b6d53b671",
    "contracts/mai_v2_j13/schema.json": "6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e",
    "contracts/mai_v2_j13/manifest.json": "cad54c7c6846bb4b4d61e3232734ee6c09dad45e8572e0fd4390528c4147f016",
    "reports/J1/20261214-j13-errata/binding.json": "a90ebdaeb4be956206a9bc33409ca4c00832b3e8a0a7cbb25d51d35984a461eb",
    "pl/rtl/integration/mai_j3_platform.sv": "7dc0f5a50803967f3acc402f955f78fecbeaad2d49b5763acb9b654edd1ef7ce",
    "scripts/build/mai_j3_bd.tcl": "730beabf8c2afbf1199b39cb68c7b6a8214c4f22b024a5d601755bfe2fe94c53",
}
SOURCES = (
    "pl/rtl/integration/mai_j3_plane.sv",
    "pl/rtl/integration/navigator_mai_j3.sv",
    "pl/rtl/integration/mai_j3_platform.sv",
    "pl/rtl/integration/mai_j2_fenced_top.sv",
    "scripts/build/mai_j3_bd.tcl",
    "scripts/build/build_navigator_mai_j3.tcl",
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def need(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT / "source-binding-recheck.json",
                        help="new evidence path under build/n1-verify")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    result_path = args.output.resolve()
    need(result_path.is_relative_to(OUT.resolve()), "output must remain under build/n1-verify")
    checks = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})
        need(ok, f"{name}: {detail}")

    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, capture_output=True, check=True).stdout.strip()
    ancestor = subprocess.run(["git", "merge-base", "--is-ancestor", BASELINE, head],
                              cwd=ROOT, text=True, capture_output=True, check=False)
    check("baseline-ancestor", ancestor.returncode == 0,
          f"HEAD={head}; pinned source baseline={BASELINE}; exit={ancestor.returncode}")

    digests = {name: sha(ROOT / name) for name in EXPECTED}
    for name, expected in EXPECTED.items():
        check("sha256:" + name, digests[name] == expected, f"actual={digests[name]} expected={expected}")

    freeze = json.loads((ROOT / "reports/J2/20261214-pd03-rtl/freeze.json").read_bytes())
    check("frozen-deployable", freeze.get("deployable") is False, str(freeze.get("deployable")))
    frozen_files = freeze.get("files", {})
    for name, digest in frozen_files.items():
        path = ROOT / name
        check("frozen-file:" + name, path.is_file() and sha(path) == digest,
              f"recorded={digest}; actual={sha(path) if path.is_file() else 'MISSING'}")
    binding = json.loads((ROOT / "reports/J1/20261214-j13-errata/binding.json").read_bytes())
    schema = json.loads((ROOT / "contracts/mai_v2_j13/schema.json").read_bytes())
    check("frozen-version", schema.get("version") == "MAI v2 2.0.0-j1.3" or "j1.3" in schema.get("version", ""),
          str(schema.get("version")))
    check("frozen-binding-disabled", binding.get("deployable") is False,
          str(binding.get("deployable")))
    check("binding-schema", binding.get("schema_sha256") == EXPECTED["contracts/mai_v2_j13/schema.json"],
          str(binding.get("schema_sha256")))

    plane = (ROOT / "pl/rtl/integration/mai_j3_plane.sv").read_text(encoding="utf-8")
    board = (ROOT / "pl/rtl/integration/navigator_mai_j3.sv").read_text(encoding="utf-8")
    platform = (ROOT / "pl/rtl/integration/mai_j3_platform.sv").read_text(encoding="utf-8")
    bd = (ROOT / "scripts/build/mai_j3_bd.tcl").read_text(encoding="utf-8")
    build = (ROOT / "scripts/build/build_navigator_mai_j3.tcl").read_text(encoding="utf-8")

    check("plane-parameters", bool(re.search(r"parameter\s+bit\s+G0_SYNC_GUARD\s*=\s*1'b0\s*,\s*parameter\s+bit\s+NORMAL_N1\s*=\s*1'b0", plane)),
          "legacy/G0 defaults must stay closed")
    check("board-forces-n1", len(re.findall(r"mai_j3_plane\s*#\s*\(\s*\.NORMAL_N1\s*\(\s*1'b1\s*\)\s*\)\s*board_plane", board)) == 1,
          "navigator_mai_j3 must force NORMAL_N1=1")
    check("platform-guard-binding", ".G0_SYNC_GUARD(G0_SYNC_GUARD | NORMAL_N1)" in plane,
          "NORMAL_N1 must force the G0 synchronizer guard")
    id_binding = ".GUARDED_BUILD_ID(NORMAL_N1 ? 32'h4a340101 : (G0_SYNC_GUARD ? 32'h4a340001 : 32'h4a330003))"
    check("three-build-identities", id_binding in plane,
          "N1/G0/r03 IDs must remain 0x4a340101 / 0x4a340001 / 0x4a330003")
    check("g0-platform-param", "parameter bit G0_SYNC_GUARD = 1'b0" in platform,
          "G0 guard parameter default changed")
    n1_interface = json.loads((ROOT / "reports/J4/20261215-normal/interface.json").read_bytes())
    check("interface-stage", n1_interface.get("stage") == "N1 interface for offline assembly only" and
          n1_interface.get("deployable") is False, "interface is not clearly disabled/offline")
    check("interface-identity", n1_interface.get("candidate_build_id") == "0x4a340101" and
          n1_interface.get("sim_only_id") == "0x4a340001" and
          n1_interface.get("fallback_build_id") == "0x4a330003", "N1/G0/r03 IDs overlap or drift")
    device = n1_interface.get("device", {})
    check("interface-not-authorized", device.get("status") == "disabled" and
          device.get("memory", {}).get("dma_pool_assigned") is False and
          device.get("memory", {}).get("exclusive_pool") is None and
          n1_interface.get("production_build_allowlist") == [], "offline N1 interface exposes DMA authorization")
    check("interface-no-artifacts", n1_interface.get("bitstream") is None and
          n1_interface.get("xsa") is None and n1_interface.get("board_tested") is False,
          "candidate interface already claims built/board-tested artifacts")
    check("clock100-bd", "CONFIG.PCW_CLK0_FREQ {100000000}" in bd and "CONFIG.FREQ_HZ 100000000" in bd,
          "BD FCLK0 or interface clock frequency is not 100 MHz")
    check("clock10ns", bool(re.search(r"FCLK0.*10ns|10ns.*FCLK0", build, re.I)),
          "build script must retain its FCLK0 10 ns check")

    report = {
        "baseline": BASELINE,
        "head": head,
        "spec_sha256": EXPECTED["docs/j4/G0_SPEC.md"],
        "source_sha256": {name: sha(ROOT / name) for name in SOURCES},
        "input_sha256": digests,
        "frozen_file_count": len(frozen_files),
        "checks": checks,
        "status": "PASS_SOURCE_BINDING_ONLY",
        "limitations": ["No RTL simulation, Vivado build, timing, XSA/bit pairing, or hardware check was run."],
    }
    if result_path.exists():
        need(json.loads(result_path.read_bytes()) == report, f"existing evidence differs on replay: {result_path}")
        print("N1_SOURCE_BINDING_REPLAY_MATCH")
    else:
        result_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                               encoding="utf-8", newline="\n")
        print(f"N1_SOURCE_BINDING_PASS checks={len(checks)} frozen_files={len(frozen_files)}")
    print(result_path)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"N1_SOURCE_BINDING_FAIL {error}", file=sys.stderr)
        raise SystemExit(1)
