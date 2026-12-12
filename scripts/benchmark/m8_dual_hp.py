"""Cross-check PD-03 application traces and compare like-for-like job windows."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
CFG = ("single", "p0", "p1")
GUARD = [
    "pl/rtl/dataflow/m7_a_panel_cache.sv", "pl/rtl/dataflow/matrix_raw_loader.sv",
    "pl/rtl/dataflow/matrix_private_c_writer.sv", "pl/rtl/control/matrix_w0_panel_read.sv",
    "pl/rtl/control/axil_frontend.sv", "pl/rtl/integration/matrix_w3_projection_input.sv",
    "pl/rtl/integration/matrix_w0_mmio.sv", "pl/rtl/integration/matrix_w0_projection.sv",
    "pl/rtl/integration/matrix_w0_projection_input.sv", "pl/tb/dataflow/tb_matrix_w3_faults.sv",
]


def check(value, context):
    if not value:
        raise ValueError(f"invalid PD-03 evidence {context}")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_guards(folder):
    folder = folder.resolve()
    check((ROOT/"build/pd03").resolve() in folder.parents and not folder.exists(), folder)
    folder.mkdir(parents=True)
    inputs = GUARD + ["pl/tb/dataflow/matrix_mmio_driver.svh"]
    before = {f:sha(ROOT/f) for f in inputs}
    cmds = [
        ["xvlog", "--sv", "-i", str(ROOT/"pl/tb/dataflow"), *[str(ROOT/f) for f in GUARD]],
        ["xelab", "--mt", "2", "--timescale", "1ns/1ps", "--override_timeunit",
         "--override_timeprecision", "tb_matrix_w3_faults", "-s", "guard"],
        ["xsim", "guard", "--runall", "--onerror", "quit"],
    ]
    for tool,*args in cmds:
        with (folder/(tool+"-console.log")).open("wb") as stream:
            subprocess.run([shutil.which(tool),*args],cwd=folder,check=True,timeout=240,
                           stdout=stream,stderr=subprocess.STDOUT)
    log = (folder/"xsim.log").read_text(encoding="utf-8")
    check("$finish called" in log and before=={f:sha(ROOT/f) for f in inputs} and "W3_GUARDS_PASS" in log
          and log.count("W3_GUARD_PASS ")==5 and "Fatal:" not in log, folder)
    data = dict(status="PASS",source_sha256=before,commands=cmds,trace_sha256=sha(folder/"xsim.log"))
    (folder/"result.json").write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")
    print("Five W3 fault and retirement checks passed.")


def result(folder):
    data = json.loads((folder/"result.json").read_bytes())
    log = (folder/"xsim.log").read_text(encoding="utf-8")
    check(data["status"]=="PASS" and "Fatal:" not in log and "$finish called" in log,folder)
    sources = data.get("source_sha256",data.get("source_sha256_before"))
    check(sources and all(sha(ROOT/f)==digest for f,digest in sources.items()),folder)
    if "trace_sha256" in data:
        check(sha(folder/"xsim.log")==data["trace_sha256"],folder)
    return data,log


def trace_rows(log,tag):
    return [dict(re.findall(r"(\w+)=([^ ]+)",line))
            for line in log.splitlines() if line.startswith(tag+" ")]


def local(folder,cfg):
    data,log = result(folder)
    check(data["config"]==cfg and data["suite"]=="full" and data["source_stable"]
          and f"HP_ALL_PASS cases=24 dual={int(cfg!='single')} early={int(cfg=='p1')}" in log
          and data["metrics"]==trace_rows(log,"HP_METRIC")
          and "HP_FAULT_PASS case=reject_stalled_c" in log
          and "HP_RESET_PASS case=reset_active" in log,folder)
    cases = {c["label"]:c for c in data["cases"]}
    check(len(cases)==24 and [r["case"] for r in data["metrics"]]==
          [c["label"] for c in data["cases"] if not c["fault"]],folder)
    for r in data["metrics"]:
        c = cases[r["case"]]
        if r["case"]=="late_success":
            check(int(r["last"])<int(r["sts"])<int(r["done"]),r)
        if not r["case"].startswith("real_"):
            continue
        m,k,p = (c[v] for v in ("m","k","pace"))
        node = {2432:"OUT",640:"FFN3"}[k]
        sizes = [int(r["words0"]), int(r["words2"])]
        check(c["n"]==192 and [m,k,p]==[int(r[v]) for v in ("m","k","pace")]
              and sum(sizes)==m*k//8+24*k and sizes[1]==(0 if cfg=="single" else 12*k)
              and 0<int(r["first"])<int(r["last"])<int(r["done"])
              and int(r["sts"])<int(r["done"]) and (int(r["ab"])>0)==(cfg=="p1")
              and (int(r["both"])>0)==(cfg!="single"),r)
        yield dict(window="PD",cfg=cfg,pace=p,m=m,node=node,k=k,first=int(r["first"]),
                   last=int(r["last"]),cycles=int(r["done"]),both=int(r["both"]),
                   ab=int(r["ab"]),read_cmds=int(r["cmd0"])+int(r["cmd2"]),
                   input_id=c["input_sha256"],golden_id=c["golden_sha256"])


def engine(folder,cfg,pace,*,board=False):
    data,log = result(folder)
    check(data["config"]==cfg and data["source_stable_during_run"] and "W3_PASS " in log
          and data["source_sha256_before"]==data["source_sha256_after"]
          and len(data["metrics"])==2 and data["metrics"]==trace_rows(log,"W3_METRIC"),folder)
    check(data["pacing"]==("half" if pace else "fast"),folder)
    check(not board or cfg=="p1",folder)
    check(data.get("board_p1",False) is board,folder)
    # A board build must never enter a local PD-03 comparison silently.
    board_field = f" board_p1={int(board)}" if "board_p1" in data else ""
    if board_field:
        identity = "build=f6060003 config=f6064301" if board else "build=f6060002 config=f6064001"
        check(f"W3_IDENTITY{board_field} magic=4d4a5631 {identity} abi=1" in log.splitlines(),folder)
    marker = f"W3_PASS cfg={int(cfg!='single')} overlap_a={int(cfg=='p1')}{board_field}"
    check(marker+" nodes=2 private_c_words=12288" in log.splitlines(),folder)
    for i,r in enumerate(data["metrics"],1):
        k,node = [(2432,"OUT"),(640,"FFN3")][i-1]
        a,b = 4*k,24*k
        words = list(map(int,r["lane_beats"].split(",")))
        hp2 = {"single":0,"p0":b//2,"p1":b//2+k}[cfg]
        cmds = list(map(int,r["lane_cmds"].split(",")))
        gaps = list(map(int,r["lane_gaps"].split(",")))
        check(len(cmds)==2 and gaps==[pace*(w-c) for w,c in zip(words,cmds)],r)
        check(int(r["node"])==i and int(r["pace"])==pace and words==[a+b-hp2,hp2]
              and f"W3_RESULT node={i} checked_int32=6144 all_match=1" in log
              and int(r["read_bytes"])==8*(a+b) and r["lane_cmds"]==r["lane_sts"]
              and int(r["c_bytes"])==24576 and r["c_sts"]==r["c_cmds"]=="390"
              and (int(r["p1_a_b0"])>0)==(cfg=="p1")
              and (int(r["read_pairs"])>0)==(cfg!="single"),r)
        start,first,last,status,done,irq = (int(r[key]) for key in
            ("start","first_c_data","last_c_data","last_c_sts","done","irq"))
        check(start<first<last<status<done<irq and int(r["cycles"])==irq-start,r)
        check(int(r["last_read_sts"])<done and status-last==32,r)
        check(int(r["cfg"])==int(cfg!="single") and int(r["overlap_a"])==int(cfg=="p1"),r)
        ident = data["baseline_manifest"]["jobs"][i-1]
        check((ident["node"],ident["m"],ident["k"],ident["n"])==(node,32,k,192),ident)
        for key,ext in (("panel_sha256","bpanel.i8"),("c_sha256","c.i32le")):
            check(ident[key]==sha(folder/f"p{i}.{ext}"),(folder,key))
        yield dict(window="W3",cfg=cfg,pace=pace,m=32,node=node,k=k,first=first-start,
                   last=last-start,cycles=irq-start,both=int(r["read_pairs"]),ab=int(r["p1_a_b0"]),
                   read_cmds=sum(cmds),
                   input_id=ident["a_sha256"]+"+"+ident["panel_sha256"],golden_id=ident["c_sha256"])


def compare(root,out,w3_label=""):
    check(not w3_label or re.fullmatch(r"[a-zA-Z0-9_]+",w3_label),"invalid run label")
    suffix = f"-{w3_label}" if w3_label else ""
    _,log = result(root/"guards")
    check("W3_GUARDS_PASS" in log and log.count("W3_GUARD_PASS ")==5,"guards")
    rows = []
    for cfg in CFG:
        rows.extend(local(root/f"pd-{cfg}-b",cfg))
        for pace,tag in enumerate(("fast","half")):
            rows.extend(engine(root/f"w3-{cfg}-{tag}{suffix}",cfg,pace))
    check(len(rows)==48,"projection count")
    pairs = []
    for window in ("PD","W3"):
        for pace in (0,1):
            for m in ([32] if window=="W3" else [1,32] if pace else [1,16,17,32]):
                ref = None
                for cfg in CFG:
                    group = {r["node"]:r for r in rows if (r["window"],r["pace"],r["m"],r["cfg"])==
                             (window,pace,m,cfg)}
                    check(set(group)=={"OUT","FFN3"},group)
                    identities = {n:(r["input_id"],r["golden_id"]) for n,r in group.items()}
                    cycles = sum(r["cycles"] for r in group.values())
                    if ref is None:
                        ref = identities,cycles
                    check(identities==ref[0],(window,pace,m,cfg))
                    mac = 589824*m
                    pairs.append(dict(window=window,pace=pace,m=m,cfg=cfg,cycles=cycles,
                                      useful_mac=mac,gmac_s_if_100mhz=round(mac/10/cycles,6),
                                      speedup=round(ref[1]/cycles,6),
                                      array_pct=round(100*mac/(256*cycles),4)))
    out.mkdir(parents=True,exist_ok=True)
    for name,table in (("projections",rows),("pairs",pairs)):
        with (out/(name+".csv")).open("w",encoding="utf-8",newline="") as stream:
            writer=csv.DictWriter(stream,fieldnames=table[0],lineterminator="\n")
            writer.writeheader()
            writer.writerows(table)
    print("Reconciled 48 real projections in 24 comparisons and five W3 guard scenarios.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=ROOT/"build/pd03")
    parser.add_argument("--guards",action="store_true",help="run only the directed MMIO guard tests")
    parser.add_argument("--out",type=Path)
    parser.add_argument("--w3-label",default="",help="optional suffix on all six W3 run directories")
    args=parser.parse_args()
    if args.guards:
        run_guards(args.root/"guards")
    elif args.out is not None:
        compare(args.root,args.out,args.w3_label)
    else:
        parser.error("--out is required when comparing the runs")
