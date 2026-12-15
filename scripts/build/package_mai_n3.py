#!/usr/bin/env python3
"""N3 offline implementation. Reuse the unchanged J3 checkpoint and XSA verifier."""
from pathlib import Path
import re
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import package_mai_j3 as flow

ROOT, hw = flow.ROOT, flow.hw
BASE = ROOT / "scripts/build"
CONTRACT = "reports/J4/20261215-board/platform-contract.json"
PIN = "b48d7b83e01b8fde89bce52484bea50e0e8e1f6135bad4859890d103a48b2e96".lower()


def inputs():
    rtl = re.findall(r"^    ((?:pl|contracts)/[a-zA-Z0-9_/.]+\.sv)$", hw.SCRIPT.read_text(), re.M)
    flow.need(len(rtl) == len(set(rtl)) == 18 and rtl[-1].endswith("/" + hw.TOP + ".sv"), "N3 sources")
    hw.pins.verify_inputs()
    flow.need(hw.sha(ROOT / CONTRACT) == PIN, "platform contract drift")
    files = [*rtl, CONTRACT, "tests/dma/board/w3_standalone/diag/ps_props.tcl",
             "scripts/build/mai_n3_bd.tcl", "scripts/build/run_mai_j3.py",
             "scripts/build/package_mai_j3.py"]
    files.extend(f.relative_to(ROOT).as_posix() for f in (hw.SCRIPT, flow.PACKAGE, flow.EXPORT, flow.REFINE))
    return {f: hw.sha(ROOT / f) for f in files}


def main():
    # Process-local profile. The N1 scripts and sealed artifact paths remain unchanged.
    flow.TOP = hw.TOP = "navigator_mai_n3"
    hw.SCRIPT = BASE / "build_navigator_mai_n3.tcl"
    hw.inputs = inputs
    flow.PACKAGE = Path(__file__).resolve()
    flow.EXPORT = BASE / "export_mai_n3.tcl"
    flow.REFINE = BASE / "refine_mai_n3.tcl"
    flow.main()


if __name__ == "__main__":
    main()
