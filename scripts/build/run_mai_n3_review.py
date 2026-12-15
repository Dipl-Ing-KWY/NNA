#!/usr/bin/env python3
"""Run native read-only STA queries on the actual N3 route; no hardware commands."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import package_mai_n3 as package

n = package.hw



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--review", required=True, help="fresh name under build/n3-review/")
    args = parser.parse_args()
    n.require(re.fullmatch(r"[a-z][a-z0-9_-]{1,14}", args.review), "run name")
    exe = shutil.which("vivado")
    n.require(exe, "Vivado 2025.2 on PATH")
    n.require(re.fullmatch(r"[a-z][a-z0-9_-]{1,11}", args.run),"invalid build")
    build = n.ROOT / "build/j3" / args.run
    sp.run([sys.executable,"-I","-B",str(package.BASE / "package_mai_n3.py"),
            "--run",args.run,"--verify"], check=True, cwd=n.ROOT)
    receipt = json.loads((build / "hardware.json").read_bytes())
    dcp = build / receipt["artifact_dir"] / "routed.dcp"
    n.require(dcp.resolve() == dcp and n.ROOT in dcp.parents, "DCP outside checkout")
    out = n.ROOT/"build/n3-review"/args.review
    n.require(not out.exists() and out == out.resolve(), "use a fresh directory")
    tmp = out/"tmp"
    tmp.mkdir(parents=True)
    tcl = n.ROOT/"scripts/build/review_mai_n3.tcl"
    command = [exe, "-mode", "batch", "-notrace", "-source", str(tcl), "-tclargs", str(dcp)]
    record = dict(command=command, dcp_sha256=n.sha(dcp), tcl_sha256=n.sha(tcl),
                  inventory_sha256=n.sha(n.ROOT/"scripts/build/audit_mai_g0_paths.tcl"))
    n.save(out/"command.json", record)
    with (out/"console.txt").open("xb") as f:
        sp.run(command, cwd=out, env=dict(os.environ, TEMP=str(tmp), TMP=str(tmp)), check=True,
               stdout=f, stderr=sp.STDOUT)
    n.require(n.sha(dcp) == record["dcp_sha256"] and n.sha(tcl) == record["tcl_sha256"]
           and "N3_REVIEW_COMPLETE count=584" in (out/"console.txt").read_text(errors="replace"),
           "review drift or incomplete")
    print("N3_NATIVE_REPORTS", out, "deployable=false")


if __name__ == "__main__":
    main()
