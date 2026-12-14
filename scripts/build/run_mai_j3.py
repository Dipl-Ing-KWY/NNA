#!/usr/bin/env python3
"""Build a fresh isolated Navigator candidate. No programming or board connection."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/verification"))
import run_mai_j2 as pins

SCRIPT = ROOT / "scripts/build/build_navigator_mai_j3.tcl"
TOP = "navigator_mai_j3"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")


def inputs():
    rtl = re.findall(r"^    ((?:pl|contracts)/[a-zA-Z0-9_/.]+\.sv)$", SCRIPT.read_text(), re.M)
    require(len(rtl) == len(set(rtl)) == 17 and rtl[-1].endswith("/" + TOP + ".sv"), "unexpected source list")
    files = [*rtl, "scripts/build/mai_j3_bd.tcl", SCRIPT.relative_to(ROOT).as_posix(),
             "tests/dma/board/w3_standalone/diag/ps_props.tcl"]
    pins.verify_inputs()
    return {f: sha(ROOT / f) for f in files}


def inspect(folder):
    expected = json.loads((folder / "rtl.json").read_bytes())
    require(inputs() == expected, "source changed during build")
    names = [TOP + ".bit", TOP + ".xsa", "ps_only.xsa", "vivado.log", "metrics.tsv",
             "routed_timing.rpt", "routed_utilization.rpt", "routed_paths.rpt",
             "hierarchy.rpt", "drc.rpt", "clocks.rpt", "clock_interaction.rpt",
             "route.rpt", "check_timing.rpt", "methodology.rpt", "cdc.rpt",
             "synth_timing.rpt", "placed_timing.rpt", "synth_utilization.rpt",
             "j3_ps_summary.txt", "rtl.json", "routed.dcp"]
    sums = {name: sha(folder / name) for name in names}
    log = (folder / "vivado.log").read_text(errors="replace")
    require("J3_OFFLINE_CANDIDATE_ONLY" in log and "ERROR:" not in log, "incomplete Vivado run")
    with zipfile.ZipFile(folder / (TOP + ".xsa")) as z:
        require(z.testzip() is None and len(z.namelist()) == len(set(z.namelist())), "XSA damaged")
        bit = [n for n in z.namelist() if n.lower().endswith(".bit")]
        require(len(bit) == 1 and hashlib.sha256(z.read(bit[0])).hexdigest() == sums[TOP + ".bit"],
                "bitstream and XSA not byte-identical")
        members = {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()}
    with zipfile.ZipFile(folder / "ps_only.xsa") as z:
        for name in ("j3_ps.hwh", "ps7_init.c", "ps7_init.h", "ps7_init.tcl"):
            require(hashlib.sha256(z.read(name)).hexdigest() == members.get(name),
                    "PS metadata drift " + name)
    rows = (folder / "metrics.tsv").read_text().splitlines()
    metrics = {}
    for row in rows:
        stage, setup, hold = row.split()
        metrics[stage] = {"wns_ns": float(setup), "whs_ns": float(hold)}
    require(list(metrics) == ["synth", "placed", "routed"], "missing timing stages")
    require(all(v > -1e4 and v < 1e4 for v in metrics["routed"].values()), "invalid slacks")
    return dict(status="OFFLINE_ONLY", deployable=False, production_build_allowlist=[],
                part="xc7z020clg400-2", top=TOP, vivado=log.splitlines()[1].lstrip("# "),
                sha256=sums, source_sha256=expected, xsa_members=members, timing=metrics,
                path_slacks_nonnegative=min(metrics["routed"].values()) >= 0,
                critical_warnings=[s for s in log.splitlines() if s.startswith("CRITICAL WARNING:")])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, help="fresh label, e.g. r02, in build/j3")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--ps-only", action="store_true", help="pre-synthesis export only")
    mode.add_argument("--verify", action="store_true", help="check the completed local run without writing")
    a = parser.parse_args()
    require(re.fullmatch(r"[a-z][a-z0-9_-]{1,11}", a.run), "invalid run label")
    folder = ROOT / "build/j3" / a.run
    require(ROOT in folder.resolve().parents and ROOT.drive.upper() == "D:", "expected isolated D: checkout")
    if a.verify:
        data = inspect(folder)
        require(data == json.loads((folder / "hardware.json").read_bytes()), "evidence drift")
        print("J3_REPLAY_OK", data["timing"], "deployable=false")
        return
    vivado = shutil.which("vivado")
    require(vivado, "Vivado 2025.2 required on PATH")
    snapshot = inputs()
    folder.mkdir(parents=True, exist_ok=False)
    tmp = folder / "tmp"
    tmp.mkdir()
    save(folder / "rtl.json", snapshot)
    env = dict(os.environ, TMP=str(tmp), TEMP=str(tmp))
    args = [vivado, "-mode", "batch", "-notrace", "-source", str(SCRIPT)]
    if a.ps_only:
        args += ["-tclargs", "ps_only"]
    save(folder / "command.json", dict(command=args, cwd=str(folder), script=sha(Path(__file__))))
    with (folder / "console.txt").open("xb") as f:
        sp.run(args, cwd=folder, env=env, check=True, stdout=f, stderr=sp.STDOUT)
    require(inputs() == snapshot, "build input drift")
    if a.ps_only:
        print("J3_PS_ONLY", sha(folder / "ps_only.xsa"))
    else:
        data = inspect(folder)
        save(folder / "hardware.json", data)
        print("J3_BUILT", data["timing"], "deployable=false")


if __name__ == "__main__":
    main()
