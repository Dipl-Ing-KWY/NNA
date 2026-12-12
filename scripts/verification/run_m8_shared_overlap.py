"""Reproduce the PD-02 RTL-only regression and validate both timing windows."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
VERIFY = ROOT / "scripts/verification"
ALLOWED = (ROOT / "build/pd01/verify").resolve()


def run(cwd, tool, *args, log=None):
    binary = shutil.which(tool)
    if not binary:
        raise FileNotFoundError(tool)
    cmd = [binary, *map(str, args)]
    if log is None:
        subprocess.run(cmd, check=True, cwd=cwd, timeout=1800)
    else:
        with (cwd / log).open("wb") as stream:
            subprocess.run(cmd, check=True, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT, timeout=300)


def unit(folder, name):
    folder.mkdir()
    top = f"tb_matrix_overlap_{name}"
    files = ["dataflow/m7_a_panel_cache.sv", "dataflow/matrix_raw_loader.sv",
             "dataflow/matrix_private_c_writer.sv"]
    if name == "reject":
        files += ["control/matrix_w0_panel_read.sv", "integration/matrix_w0_projection_input.sv",
                  "integration/matrix_w0_projection.sv"]
    sources = [ROOT / "pl/rtl" / f for f in files] + [ROOT / f"pl/tb/dataflow/{top}.sv"]
    run(folder, "iverilog", "-g2012", "-Wall", "-s", top, "-o", "check.vvp", *sources, log="compile.log")
    run(folder, "vvp", "check.vvp", log="iverilog.log")
    run(folder, "xvlog", "--sv", *sources)
    run(folder, "xelab", "--mt", 2, "--timescale", "1ns/1ps", "--override_timeunit",
        "--override_timeprecision", top, "-s", top)
    run(folder, "xsim", top, "--runall", "--onerror", "quit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory below build/pd01/verify")
    parser.add_argument("--jobs", type=int, default=1, choices=range(1, 5))
    args = parser.parse_args()
    base = args.out.resolve()
    if ALLOWED not in base.parents or base.exists():
        parser.error("--out must be a new directory below build/pd01/verify")
    base.mkdir(parents=True)
    suites = {"pipe-control": ["pipeline"], "pipe-a": ["pipeline", "--overlap"],
              "stress-a": ["throughput", "--overlap"], "edge-a": ["boundaries", "--overlap"],
              "mode0-a": ["core", "--overlap", "--case-filter", "real_ffn3_m32_mode0_pace0"]}

    def simulate(name):
        folder = base / ("pd02-" + name)
        if name in ("faults", "reject"):
            unit(folder, name)
            return
        flags = []
        if name in suites:
            script = "run_m8_prefill_decode.py"
            flags = ["--sim", "xsim", "--variant", "shared", "--suite", *suites[name]]
        elif name == "disabled-a":
            script = "run_m8_prefill_decode_default_priority.py"
        else:
            script = "run_m8_prefill_decode_w0_baseline.py"
            flags = ["--sim", "xsim", "--private-c", "--mmio"]
            if name[-2] == "1":
                flags.append("--prefetch-b")
            if name[-1] == "1":
                flags.append("--queue-c")
        run(ROOT, sys.executable, "-B", VERIFY / script, *flags, "--out", folder)
        if name == "w0-11":
            # Preserve the unthrottled log and vector file for comparison.
            half = base / "pd02-w0-half"
            half.mkdir()
            shutil.copytree(folder / "xsim.dir", half / "xsim.dir")
            for path in folder.glob("p?.?.hex"):
                shutil.copyfile(path, half / path.name)
            run(half, "xsim", "ffn3_replay", "--testplusarg", "W0_READ_HALF", "--runall", "--onerror", "quit")

    tasks = [*suites, "w0-11", "w0-00", "w0-10", "w0-01", "disabled-a", "faults", "reject"]
    with ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(simulate, tasks))
    run(ROOT, sys.executable, "-B", ROOT / "scripts/benchmark/m8_shared_overlap.py",
        "--root", base, "--out", base / "summary")


if __name__ == "__main__":
    main()
