#!/usr/bin/env python3
"""Run native read-only STA queries on the actual N1 route; no hardware commands."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import publish_mai_n1 as n


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", required=True, help="fresh name under build/n1-review/")
    args = parser.parse_args()
    n.need(re.fullmatch(r"[a-z][a-z0-9_-]{1,14}", args.review), "run name")
    exe = shutil.which("vivado")
    n.need(exe, "Vivado 2025.2 on PATH")
    receipt, _ = n.bind()
    n.need(n.read(n.rep/"hardware.json") == receipt, "unpublished or changed package")
    dcp = n.root/receipt["physical_evidence"]["routed.dcp"]["path"]
    out = n.root/"build/n1-review"/args.review
    n.need(not out.exists() and out == out.resolve(), "use a fresh directory")
    tmp = out/"tmp"
    tmp.mkdir(parents=True)
    tcl = n.root/"scripts/build/review_mai_n1.tcl"
    command = [exe, "-mode", "batch", "-notrace", "-source", str(tcl), "-tclargs", str(dcp)]
    record = dict(command=command, dcp_sha256=n.sha(dcp), tcl_sha256=n.sha(tcl),
                  inventory_sha256=n.sha(n.root/"scripts/build/audit_mai_g0_paths.tcl"))
    (out/"command.json").write_bytes(n.encode(record))
    with (out/"console.txt").open("xb") as f:
        sp.run(command, cwd=out, env=dict(os.environ, TEMP=str(tmp), TMP=str(tmp)), check=True,
               stdout=f, stderr=sp.STDOUT)
    n.need(n.sha(dcp) == record["dcp_sha256"] and n.sha(tcl) == record["tcl_sha256"]
           and "N1_REVIEW_COMPLETE count=648" in (out/"console.txt").read_text(errors="replace"),
           "review drift or incomplete")
    print("N1_NATIVE_REPORTS", out, "deployable=false")


if __name__ == "__main__":
    main()
