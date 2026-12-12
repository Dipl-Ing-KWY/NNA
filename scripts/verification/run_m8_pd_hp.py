"""Run the PD-03 dual MM2S experiment against the independent PD reference."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

from run_m8_prefill_decode import Case, pack_input, pack_output, real_case, synth_case, u64_lines

ROOT = Path(__file__).resolve().parents[2]
ALLOWED = (ROOT / 'build/pd03').resolve()
FILES = [
    "pl/rtl/dataflow/m7_a_panel_cache.sv", "pl/rtl/compute/systolic_array.sv",
    "pl/rtl/compute/compute_engine_top.sv", "pl/rtl/compute/m8_pd_gemv.sv",
    "pl/rtl/compute/m8_prefill_decode_top.sv", "pl/rtl/control/matrix_w0_panel_read.sv",
    "pl/rtl/integration/m8_pd_hp_top.sv", "pl/tb/compute/tb_m8_pd_hp.sv",
]
TRACK = FILES + ["docs/spec/implementation/M8_DUAL_HP_V03.md",
                 "scripts/verification/run_m8_prefill_decode.py", "scripts/verification/run_m8_pd_hp.py"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def snapshot():
    return {path: sha((ROOT/path).read_bytes()) for path in TRACK}


def vectors(suite):
    if suite in ("smoke", "full", "edges"):
        for i, (name, m, n, k, pace, fault) in enumerate([
            ("one", 1, 1, 1, 0, 0), ("cross_page", 2, 17, 33, 2, 0),
            ("reject_stalled_c", 2, 17, 33, 0, 5), ("late_success", 1, 9, 47, 4, 0), ("late_failure", 1, 9, 47, 0, 1), ("bad_frame", 2, 17, 39, 0, 2),
            ("reset_active", 17, 17, 37, 2, 3), ("bad_range", 2, 16, 8, 0, 4),
            ("ring_wrap", 1, 191, 131, 2, 0), ("odd_tail", 17, 49, 37, 3, 0),
            ("backpressure", 32, 35, 29, 3, 0), ("extremes", 1, 17, 47, 0, 0),
        ]):
            c = Case(name,m,n,k,255 if i%2 else 1,2 if m==1 else 1,pace,
                     kind="gemv_extreme" if name=="extremes" else "random", seed=0x3040+i)
            yield c, *synth_case(c), fault
    if suite in ("full","fast","half","smoke"):
        for proj in (["FFN3"] if suite=="smoke" else ["FFN3","OUT"]):
            for pace in ([0,1] if suite=="full" else [int(suite=="half")]):
                for m in ([1] if suite=="smoke" else [1,32] if pace else [1,16,17,32]):
                    yield *real_case(proj,m,2 if m==1 else 1,pace), 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", choices=("single","p0","p1"), required=True)
    parser.add_argument("--suite",choices=("full","edges","fast","half","smoke"),default="full")
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    folder = args.out.resolve()
    if ALLOWED not in folder.parents or folder.exists():
        parser.error("choose a new path below build/pd03")
    folder.mkdir(parents=True)
    before = snapshot()
    rows, cases = [], []
    for i, (c, a, b, golden, fault) in enumerate(vectors(args.suite)):
        src, dst = f"in{i}.hex", f"golden{i}.txt"
        binary = pack_input(a,b)
        expected = pack_output(golden)
        (folder/src).write_bytes(u64_lines(binary).encode("ascii"))
        (folder/dst).write_bytes(expected)
        rows.append(f"{c.label} {c.m} {c.n} {c.k} {c.za} {c.mode} {c.pace} {fault} {src} {dst}")
        cases.append(dict(label=c.label,m=c.m,n=c.n,k=c.k,za=c.za,mode=c.mode,pace=c.pace,
                          fault=fault,input_sha256=sha(binary),golden_sha256=sha(expected)))
    (folder/"cases.txt").write_text("\n".join([str(len(rows)),*rows])+"\n", encoding="ascii")
    flags = [] if args.config=="single" else ["--define","DUAL_READ"]
    if args.config=="p1":
        flags += ["--define","EARLY_WEIGHT"]
    commands = [
        ["xvlog","--sv",*flags,*[str(ROOT/p) for p in FILES]],
        ["xelab","--mt","2","--timescale","1ns/1ps","--override_timeunit","--override_timeprecision",
         "tb_m8_pd_hp","-s","pd03"],
        ["xsim","pd03","--runall","--onerror","quit"],
    ]
    info = dict(config=args.config,suite=args.suite,cases=cases,source_sha256=before,
                commands=commands,simulator="xsim",deployable=False)
    (folder/"inputs.json").write_text(json.dumps(info,indent=2)+"\n",encoding="utf-8")
    for tool,*argv in commands:
        binary = shutil.which(tool)
        if not binary:
            raise RuntimeError(tool)
        log = folder/(tool+"-console.log")
        with log.open("wb") as stream:
            proc = subprocess.run([binary,*argv],cwd=folder,stdout=stream,
                                  stderr=subprocess.STDOUT,timeout=2400)
        if proc.returncode:
            print(log.read_text(encoding="utf-8",errors="replace")[-1400:],file=sys.stderr)
            proc.check_returncode()
    trace = (folder/"xsim.log").read_text(encoding="utf-8")
    passed = re.findall(r"^HP_(?:METRIC|FAULT_PASS|RESET_PASS) case=(\S+)",trace,re.M)
    final = f"HP_ALL_PASS cases={len(rows)} dual={int(args.config!='single')} early={int(args.config=='p1')}"
    if (passed!=[c["label"] for c in cases] or final not in trace or
            "$finish called" not in trace or "Fatal:" in trace or snapshot()!=before):
        raise RuntimeError(f"source change or failed simulation in {folder}\n{trace[-1100:]}")
    metrics = [dict(re.findall(r"(\w+)=([^ ]+)",line))
               for line in trace.splitlines() if line.startswith("HP_METRIC ")]
    if [m["case"] for m in metrics]!=[c["label"] for c in cases if not c["fault"]]:
        raise RuntimeError("missing performance case")
    info.update(status="PASS",source_stable=True,metrics=metrics,trace_sha256=sha((folder/"xsim.log").read_bytes()))
    (folder/"result.json").write_text(json.dumps(info,indent=2)+"\n",encoding="utf-8")
    print(folder,final)


if __name__=="__main__":
    main()
