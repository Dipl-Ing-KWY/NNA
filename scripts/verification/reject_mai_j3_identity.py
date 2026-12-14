#!/usr/bin/env python3
"""Replay the J3 read-before-write test with only the expected BUILD_ID changed."""
import argparse
from pathlib import Path
import json
import re
import shutil
import subprocess as sp
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/verification"))
import run_mai_j2_link as link


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require = link.require
    require(re.fullmatch("r[0-9]{2}", args.run), "revision")
    path = args.out.resolve()
    require(ROOT in path.parents and (ROOT/"build/j3-check") in path.parents and not path.exists(), "fresh output")
    origin = ROOT/"build/j2-verify"/("j3-link"+args.run[1:]+"-ordered")/"seam"
    info = json.loads((origin/"result.json").read_bytes())
    original = origin/"link.sv"
    require(info["status"] == "PASS" and link.base.sha(original) == info["generated_bench_sha256"],
            "unverified source")
    for p,d in info["source_sha256"].items():
        require(link.base.sha(ROOT/p) == d, p)
    actual = info["candidate_id"][2:]
    text = original.read_text()
    old = "BEE_SIM_BUILD_ID = 32'h" + actual + ";"
    require(text.count(old) == 1 and 'J3 access before complete identity' in text, "missing pre-write gate")
    path.mkdir(parents=True)
    bench = path/"reject.sv"
    bench.write_text(text.replace(old,"BEE_SIM_BUILD_ID = 32'hdead0000;"), newline="\n", encoding="utf-8")
    rtl = [str(ROOT/p) for p in (link.sim.RTL + link.J3_RTL)]
    cmds = [["xvlog", "--sv", *rtl, str(bench)],
            ["xelab", "--mt", "2", "--timescale", "1ns/1ps", "--override_timeunit",
             "--override_timeprecision", "tb_mai_j2_fenced", "-s", "reject"],
            ["xsim","reject","--runall","--onerror","quit"]]
    codes = []
    for prog,*argv in cmds:
        with (path/(prog+"-console.log")).open("xb") as f:
            p = sp.run([shutil.which(prog), *argv], cwd=path, stdout=f, stderr=sp.STDOUT, timeout=300)
            codes.append(p.returncode)
            require(prog == "xsim" or not p.returncode, "failed to compile")
    log = (path/"xsim.log").read_text(errors="replace").lower()
    require(log.count("fatal:") == 1 and ("check: reg 0000000c got "+actual+" expected dead0000") in log
            and not any(s in log for s in ("j3_identity", "j3 access before", "bee2_rtl", "j3_emio op=9")),
            "wrong identity not rejected before writes or unexpected failures")
    record = dict(status="REJECTED_BEFORE_WRITES", deployable=False, expected="0xdead0000",
                  actual="0x"+actual, source=link.base.sha(original), bench=link.base.sha(bench),
                  log=link.base.sha(path/"xsim.log"), exit_codes=codes, commands=cmds)
    link.base.save(path/"result.json", record)
    print(record["status"], record["actual"], record["log"])


if __name__ == "__main__":
    main()
