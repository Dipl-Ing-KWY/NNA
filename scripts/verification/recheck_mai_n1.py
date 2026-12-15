#!/usr/bin/env python3
"""Replay N1 file and independent result checks. No Vivado, board or deployment commands."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess as sp
import sys

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT/"reports/J4/20261215-normal"
PIN = {
    "paired-manifest.json":"4dd0eb1857c96a82d1fb2485815d2421cc4704ee2c98108a52b4c982bd3830c8",
    "hardware.json":"e996c7b3d0e78f51c79fa10236ebdf17fd45575d9597dfa6a8ee9266ce17c0a3",
    "independent-binding.json":"cf5396cbe7fb00a183eeaae4a5421ea68adcb7e0c699ab51a4faa5995032c3f5",
    "independent-run.json":"ca1f3cec8fcc454ed42f35f462a20875b1de300e19b798e41764b21b949297d4",
    "independent-physical.json":"67e865ab2892f9009814ac4d47e6e9051ae73f507256cb5375b463c0c6f7bc53",
    "independent-sequence.json":"a6604eeafe19717d9cd85ba858e0cdc02b1e8fe2a2c3e9cb14fbcfc1c07b9b3c",
}
SEQ = ROOT/"build/j2-verify/n1-seq02"
CLI = ROOT/"build/j2-verify/n1-link01"


def need(ok, what):
    if not ok:
        raise RuntimeError(what)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, help="fresh name under build/n1-verify/")
    args = parser.parse_args()
    need(re.fullmatch(r"[a-z][a-z0-9_-]{1,39}", args.run), "invalid run")
    out = ROOT/"build/n1-verify"/args.run
    need(ROOT.drive.upper()=="D:" and out.resolve()==out, "expected D: isolated tree")
    for p, h in PIN.items():
        need(hashlib.sha256((REPORT/p).read_bytes()).hexdigest()==h, p)
    for name, run in (("ffn3",CLI/"ffn3"),("out",CLI/"out"),("sequence",SEQ)):
        for log, copy in (("result.json","result.json"),("driver.log","driver.txt"),("xsim-console.log","xsim.txt")):
            need((REPORT/(name+"-"+copy)).read_bytes()==(run/log).read_bytes().replace(b"\r\n",b"\n"),
                 name+" "+log)
    out.mkdir(parents=True,exist_ok=False)
    tests, build, scripts = "tests/mai_j4_n1/", "scripts/build/", "scripts/verification/"
    checks = []

    def step(entry, *opts, py=sys.executable, result=None, expect=None):
        cmd = [py, "-I", "-B", entry, *map(str,opts)]
        if result:
            cmd.extend(["--output",str(out/result)])
        file = out/(str(len(checks)+1)+"-"+Path(entry).stem+".txt")
        with file.open("xb") as f:
            sp.run(cmd,cwd=ROOT,stdout=f,stderr=sp.STDOUT,check=True,timeout=180)
        if result:
            obj = json.loads((out/result).read_bytes())
            need(obj.get("status")==expect, (result, obj.get("status")))
            if result=="physical.json":
                need(obj["physical"]["paired_manifest"]["sha256"]==PIN["paired-manifest.json"] and
                     all(x["status"]=="PASS" for x in obj["physical"]["checks"]), result)
        checks.append(dict(command=cmd,log=file.name,sha256=hashlib.sha256(file.read_bytes()).hexdigest()))
        print("OK",entry,expect or "",flush=True)

    step(build+"package_mai_j3.py","--run","n1","--verify")
    step(build+"publish_mai_n1.py")
    step(build+"pair_mai_n1.py")
    step(scripts+"check_mai_n1_boot.py")
    step(scripts+"check_mai_n1_fit.py")
    step(scripts+"compare_mai_n1.py","--run",CLI)
    step(scripts+"audit_mai_n1.py","--review","build/n1-review/n1",py="D:/anaconda3/python.exe")
    step(tests+"check_n1_binding.py",result="binding.json",expect="PASS_SOURCE_BINDING_ONLY")
    step(tests+"review_n1_evidence.py","--phase","run","--bee",ROOT.parent/"Bienenstock-J4-N1",
         "--link",ROOT.parent/"Bienenstock-J2-Link",result="run.json",expect="PASS_NORMAL_RUN_EVIDENCE")
    step(tests+"review_n1_sequence.py","--run-root",SEQ,"--worker-log",SEQ/"driver.log",
         "--xsim-log",SEQ/"xsim-console.log",result="sequence.json",expect="PASS_NORMAL_SEQUENCE_EVIDENCE")
    step(tests+"review_n1_evidence.py","--phase","physical",
         result="physical.json",expect="PHYSICAL_RECEIPTS_REVIEWED_NOT_BOARD_TESTED")
    report = dict(pins=PIN,checks=checks,deployable=False,board_tested=False,decision="HOLD")
    with (out/"report.json").open("xb") as f:
        f.write((json.dumps(report,indent=2,sort_keys=True)+"\n").encode())
    print("N1_RECHECK",len(checks),"HOLD deployable=false",out)


if __name__=="__main__":
    main()
