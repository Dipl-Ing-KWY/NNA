#!/usr/bin/env python3
"""Independent check of a completed two-request N1 normal sequence record."""
from __future__ import annotations

import argparse
import hashlib
import json
import operator
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/n1-verify"
BASELINE = "874fde9ce660b23e0d4c4a342b2052b0a1e986ff"
LOCK = ROOT / "reports/J4/20261215-normal/worker-inputs.json"
LOCK_SHA = "2a2ee505140522d0060715d313da282df9bff7b6aef49bef604c48d364ba8167"
CASES = {
    "ffn3": {"shape": [32,640,192,1],
             "case": "d602a20ed00eb196cb34288202508879ed63a520e863d32d73a9cddaf600651d",
             "A.bin": "5d11367c6b0279f471e0f73e43b566dfb76a49cd30f6781b7e8741572f64e460",
             "B.bin": "3666fad16d5093df478272dabbde67d0745824bea90d5e17b090327bc1c8b8e3",
             "C.bin": "3f81a8f3f48cbf27a87723ac88b57718b415e271d87c2f0d44ac3dfe33a639c0"},
    "out": {"shape": [32,2432,192,76],
            "case": "531bea6b6bad94203a4ea22f0fdbf2e6ce6517aaec45696c1fa9448e79e57224",
            "A.bin": "783e1e1df6f86a207a5e881ff70c76e007c25793c4705bd15b0f5e977cea4c83",
            "B.bin": "82f9dd274b298967f2bac24a44be2e8e792a11b43cf518ffec872bc75208f646",
            "C.bin": "403342e41d62688a826ac35a8ae7a6c4579ea93bed38fdfda53e502631484046"},
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def need(ok: bool, msg: str) -> None:
    if not ok:
        raise RuntimeError(msg)


def load(path: Path):
    return json.loads(path.read_bytes())


def put(path: Path, doc: dict) -> str:
    if path.exists():
        need(load(path) == doc, f"existing evidence differs on replay: {path}")
        return "REPLAY_MATCH"
    path.write_text(json.dumps(doc, indent=2, sort_keys=True)+"\n", encoding="utf-8", newline="\n")
    return doc["status"]


def oracle(case_dir: Path, label: str):
    pin = CASES[label]
    case_path = case_dir / "case.json"
    case = load(case_path)
    shape = [case[k] for k in ("m","k","n","za")]
    need(shape == pin["shape"] and sha(case_path) == pin["case"], f"{label}: wrong frozen case")
    data = {}
    for name in ("A.bin","B.bin","C.bin"):
        path = case_dir / name
        data[name] = path.read_bytes()
        need(sha(path) == pin[name] == case["sha256"][name], f"{label}: {name} hash mismatch")
    m,k,n,za = shape
    need(tuple(map(len,(data["A.bin"],data["B.bin"],data["C.bin"]))) == (m*k,k*n,m*n*4),
         f"{label}: logical buffer length mismatch")
    cols = [memoryview(data["B.bin"][j::n]).cast("b").tolist() for j in range(n)]
    out = bytearray()
    a = data["A.bin"]
    for row in range(m):
        ar = [v-za for v in a[row*k:(row+1)*k]]
        for col in cols:
            x = sum(map(operator.mul,ar,col))
            need(-(1<<31) <= x < (1<<31), f"{label}: signed INT32 overflow")
            out.extend(struct.pack("<i",x))
    need(bytes(out) == data["C.bin"], f"{label}: independent oracle differs from frozen C")
    return case, bytes(out)


def records(log: str, prefix: str):
    rows=[]
    for line in log.splitlines():
        if line.startswith(prefix+" "):
            rows.append({k:int(v) for k,v in re.findall(r"(\w+)=(-?\d+)",line)})
    return rows


def main() -> int:
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-root", type=Path, required=True, help="sequence compile and output directory")
    ap.add_argument("--worker-log", type=Path, default=None)
    ap.add_argument("--xsim-log", type=Path, default=None)
    ap.add_argument("--link", type=Path, default=ROOT.parent/"Bienenstock-J2-Link")
    ap.add_argument("--output", type=Path, default=None, help="new or replayed report path under build/n1-verify")
    args=ap.parse_args()
    run=args.run_root.resolve()
    head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    anc=subprocess.run(["git","merge-base","--is-ancestor",BASELINE,head],cwd=ROOT,check=False)
    need(anc.returncode==0,f"HEAD {head} does not descend from {BASELINE}")
    need(sha(LOCK)==LOCK_SHA,"Bee worker lock hash mismatch")
    lock=load(LOCK)
    record=load(run/"sequence.json")
    result=load(run/"result.json")
    need(record.get("deployable") is False and record.get("hardware_executed") is False and
         record.get("xsim_executed") is False and record.get("profile")=="NORMAL_N1",
         "sequence preparation must be offline and non-deployable")
    need(record.get("worker_lock_sha256")==LOCK_SHA and
         record.get("worker_source_sha256")==lock.get("source_sha256") and
         record.get("handoff_sha256")==lock.get("link_sha256"),"worker/handoff source lock mismatch")
    need(result.get("status")=="PASS" and result.get("profile")=="NORMAL_N1" and
         result.get("deployable") is False and result.get("hardware_executed") is False and
         result.get("xsim_executed") is True,"sequence run did not finish in the offline normal-only scope")
    for rel,digest in result.get("source_sha256",{}).items():
        path=ROOT/rel
        if path.is_file():
            need(sha(path)==digest,f"source changed since sequence run: {rel}")
    exe=run/"mai-n1-sequence.exe"
    need(exe.is_file() and sha(exe)==record.get("binary_sha256"),"sequence worker binary hash mismatch")
    bench=run/"link.sv"
    need(bench.is_file() and sha(bench)==record.get("generated_bench_sha256"),"sequence bench hash mismatch")
    pair_source=ROOT/"pl/tb/integration/mai_n1_pair.c"
    need(sha(pair_source)==record.get("caller_source_sha256"),"sequence caller source changed")
    for rel,digest in lock["source_sha256"].items():
        path=(ROOT.parent/"Bienenstock-J4-N1"/rel).resolve(strict=True)
        need(sha(path)==digest,f"Bee input changed: {rel}")
    need(Path(lock["link_root"]).resolve()==args.link.resolve(),"link root mismatch")
    for rel,digest in lock["link_sha256"].items():
        need(sha(args.link/rel)==digest,f"link input changed: {rel}")
    case_results={}
    for label in ("ffn3","out"):
        case_dir=run/"cases"/label
        case,expected=oracle(case_dir,label)
        files={name:sha(case_dir/name) for name in ("A.bin","B.bin","C.bin","case.json")}
        need(files==record["cases"][label]["files_sha256"],f"{label}: copied handoff payload differs")
        need(record["cases"][label]["logical"]["m"]==case["m"] and
             record["cases"][label]["logical"]["k"]==case["k"] and
             record["cases"][label]["logical"]["n"]==case["n"] and
             record["cases"][label]["logical"]["za"]==case["za"],f"{label}: run metadata differs")
        case_results[label]={"shape_za":[case[k] for k in ("m","k","n","za")],
                             "C_sha256":hashlib.sha256(expected).hexdigest(),"case_sha256":sha(case_dir/"case.json")}
    for generation,label in ((1,"ffn3"),(2,"out")):
        case_dir=run/"cases"/label
        case=load(case_dir/"case.json")
        m,k,n,za=(case[x] for x in ("m","k","n","za"))
        a=(case_dir/"A.bin").read_bytes(); b=(case_dir/"B.bin").read_bytes(); c=(case_dir/"C.bin").read_bytes()
        packed=b"".join(b[r*n+j:r*n+j+16] for j in range(0,n,16) for r in range(k))
        for role,expected in {"a":a,"b":packed,"c":c}.items():
            path=run/f"t{generation}.{role}.mem"
            need(bytes.fromhex(path.read_text(encoding="ascii"))==expected,
                 f"generation {generation}: physical {role} image differs from frozen logical input/output")
        command=[int(x) for x in (run/f"t{generation}.command").read_text().split()]
        need(command==[1,generation,1,m,k,n,za,int(generation==2),0],
             f"generation {generation}: unexpected physical command {command}")
        receipt=result.get("tiles",[])[generation-1]
        need(receipt.get("label")==label and receipt.get("command")==command and
             receipt.get("c_sha256")==hashlib.sha256(c).hexdigest(),
             f"generation {generation}: runner receipt disagrees with independently checked payload")

    worker_path=args.worker_log.resolve() if args.worker_log else run/"driver.log"
    xsim_path=args.xsim_log.resolve() if args.xsim_log else run/"xsim-console.log"
    worker_log=worker_path.read_text(encoding="utf-8",errors="replace") if worker_path.is_file() else ""
    xsim_log=xsim_path.read_text(encoding="utf-8",errors="replace") if xsim_path.is_file() else ""
    need(worker_log and xsim_log,"completed sequence worker and XSim logs are required")
    expect=["N1_PAIR_BEGIN lease=", "N1_PAIR_SUBMIT label=ffn3 generation=1 lease=",
            "handoff gen=1 bytes=24576 confirmed=1",
            "N1_PAIR_RESULT label=ffn3 generation=1 lease=",
            "N1_PAIR_SUBMIT label=out generation=2 lease=",
            "handoff gen=2 bytes=24576 confirmed=1",
            "N1_PAIR_RESULT label=out generation=2 lease=",
            "N1_PAIR_PASS same_lease=1 generations=1,2 confirmed_before_rebind=1 final_close=1"]
    positions=[worker_log.find(x) for x in expect]
    need(all(p>=0 for p in positions) and positions==sorted(positions),"worker results missing or out of order")
    begin=re.search(r"N1_PAIR_BEGIN lease=(\d+) epoch=1 cases=ffn3,out",worker_log)
    first=re.search(r"N1_PAIR_RESULT label=ffn3 generation=1 lease=(\d+) confirmed=1 elements=6144 is_last=0",worker_log)
    second=re.search(r"N1_PAIR_RESULT label=out generation=2 lease=(\d+) confirmed=1 elements=6144 is_last=1",worker_log)
    need(begin and first and second and begin.group(1)==first.group(1)==second.group(1),
         "lease/generation/confirmation sequence mismatch")
    ids=re.findall(r"(?:N1_PAIR_BEGIN lease=|N1_PAIR_SUBMIT label=\w+ generation=\d+ lease=|N1_PAIR_RESULT label=\w+ generation=\d+ lease=|release lease=)(\d+)",worker_log)
    need(ids and set(ids)=={begin.group(1)},"lease ID changed during sequence or handle retirement")
    need("N1_PAIR_FAIL" not in worker_log and "FAULT" not in xsim_log and "--fault" not in record.get("compile_command",[]),
         "failure/fault injection present")
    need(len(re.findall(r"^N1_IDENTITY .*build_id=4a340101 negative_reads=0$",xsim_log,re.M))==1,
         "N1 identity not read exactly once")
    op8=re.findall(r"^J3_EMIO op=8 ep=(\d+) gen=(\d+)$",xsim_log,re.M)
    op9=re.findall(r"^J3_EMIO op=9 ep=(\d+) gen=(\d+)$",xsim_log,re.M)
    need(op8==[("1","0")] and op9==[("1","1"),("1","2")],
         f"expected one lease open and two tagged visibility proofs: op8={op8} op9={op9}")
    links=records(xsim_log,"J2_LINK")
    wires=records(xsim_log,"J2_WIRE")
    need([r.get("gen") for r in links]==[1,2] and [r.get("gen") for r in wires]==[1,2],
         "both physical generations missing from traces")
    for r in links:
        ar,last_r,first_aw,last_b,pd,vis,irq,ack,end=[r.get(k,-1) for k in ("ar","r","aw","b","pd","vis","irq","ack","end")]
        need(ar>=0 and last_r>ar and first_aw>=ar and last_b>first_aw and pd>=0 and
             vis>max(last_r,last_b,pd) and irq>vis and ack>irq and end>ack,
             f"generation {r.get('gen')}: retirement/visibility/IRQ/ACK order invalid")
    for r in wires:
        need(all(r.get(k,0)>0 for k in ("ar0","ar2","r0","r2","aw","w","b")),
             f"generation {r.get('gen')}: missing one HP path")
    for gen in (1,2):
        status_path=run/f"t{gen}.status"
        if status_path.is_file():
            s=[int(x) for x in status_path.read_text().split()]
            need(len(s)==17 and s[:2]==s[-2:]==[1,gen] and s[2:4]==[0,0x3f] and s[13:15]==[1,0],
                 f"generation {gen}: terminal/proof/IRQ status mismatch")
            need(s[7]==s[8] and s[9]==s[10] and s[11]==s[12] and min(s[4:7])>0,
                 f"generation {gen}: unretired or missing HP bytes")
            need(result["tiles"][gen-1].get("terminal")==s,
                 f"generation {gen}: result.json terminal differs from raw status words")
        else:
            raise RuntimeError(f"missing generation {gen} status file")
    report={"baseline":BASELINE,"head":head,"status":"PASS_NORMAL_SEQUENCE_EVIDENCE",
            "sequence_root":str(run),"sequence_record_sha256":sha(run/"sequence.json"),
            "binary_sha256":sha(exe),"bench_sha256":sha(bench),
            "worker_log":{"path":str(worker_path),"sha256":sha(worker_path)},
            "xsim_log":{"path":str(xsim_path),"sha256":sha(xsim_path)},
            "cases":case_results,"op8":op8,"op9":op9,
            "limitations":["Offline XSim with synthetic PS/DDR/attestation and host worker only.",
                            "No Linux driver, hardware DMA, physical cache/DDR visibility, GIC, clock measurement, board or deployment evidence."]}
    out=args.output.resolve() if args.output else OUT/"n1-independent-sequence.json"
    OUT.mkdir(parents=True,exist_ok=True)
    need(out.is_relative_to(OUT.resolve()),"report output must remain under build/n1-verify")
    print(put(out,report))
    print(out)
    return 0


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"N1_SEQUENCE_REVIEW_FAIL: {exc}",file=sys.stderr)
        raise SystemExit(1)
