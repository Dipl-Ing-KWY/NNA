#!/usr/bin/env python3
"""Run two N1 requests with the real C driver adapter and one XSim DUT."""
import argparse
import json
import time
import re
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_mai_j2_link as linkrun

ROOT = linkrun.ROOT
PAIR_C = "pl/tb/integration/mai_n1_pair.c"
HOST = linkrun.HOST
CROSS = linkrun.CROSS


def run_pair(folder, tb, exe, record, bee, handoff, locked):
    """Two independent physical requests on one simulated lease, one DUT, no re-arm."""
    base, sim, need = linkrun.base, linkrun.sim, linkrun.require
    frozen = base.verify_inputs()
    inputs = sim.snapshot() | {k:base.sha(ROOT/k) for k in [
        *linkrun.J3_RTL, linkrun.J3_DRIVER, linkrun.SELF, linkrun.TRACE, PAIR_C,
        Path(__file__).resolve().relative_to(ROOT).as_posix()]}
    programs = {tool:shutil.which(tool) for tool in ("xvlog", "xelab", "xsim")}
    need(all(programs.values()), "missing XSim")
    cmd = {
        "xvlog":[programs["xvlog"], "--sv", *[str(ROOT/p) for p in (sim.RTL + linkrun.J3_RTL)], str(tb)],
        "xelab":[programs["xelab"], "--mt", "2", "--timescale", "1ns/1ps",
                 "--override_timeunit", "--override_timeprecision", "tb_mai_j2_fenced", "-s", "linked"],
        "xsim":[programs["xsim"], "linked", "--runall", "--onerror", "quit"],
        "caller":[str(exe), "cases/ffn3", "cases/out"],
    }
    for key in ("xvlog","xelab"):
        base.invoke(key, cmd[key], folder, folder, 300)
    for gen in (1, 2):
        (folder/f"t{gen}.go").touch(exist_ok=False)
    with (folder/"driver.log").open("xb") as stream:
        proc = sp.Popen(cmd["caller"], cwd=folder, stdout=stream, stderr=sp.STDOUT)
        try:
            until = time.monotonic() + 15
            while not (folder/"t1.go").stat().st_size:
                need(proc.poll() is None and time.monotonic() < until, "no initial request")
                time.sleep(.02)
            log = base.invoke("xsim",cmd["xsim"],folder,folder,360)
            need(proc.wait(timeout=15)==0, "C caller failed")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    status = (folder/"driver.log").read_text()
    need(log.count("J3_EMIO op=8 ep=1 gen=0") == 1 and
         re.findall(r"^J3_EMIO op=9 ep=1 gen=(\d+)",log,re.M)==["1","2"] and
         log.count("N1_IDENTITY pre_write=1 hashes=8 limits=16 disarmed=1 build_id=4a340101 negative_reads=0")==1 and
         log.count("BEE2_RTL_COMPLETE tiles=2")==1 and "$finish called" in log and
         not re.search(r"(?im)^\s*(?:fatal:|error:)",log), "expected single guarded admission and two proofs")
    ticks, wire = [linkrun.records(log, name, 2) for name in ("J2_LINK","J2_WIRE")]
    marks, tiles = [], []
    for i, label in enumerate(("ffn3","out"),1):
        m,k,n,za = ((32,640,192,1) if i==1 else (32,2432,192,76))
        marks.extend([f"N1_PAIR_SUBMIT label={label} generation={i} lease=1",
                      f"terminal epoch=1 gen={i} error=0 proof=3f ",
                      f"handoff gen={i} bytes=24576 confirmed=1",
                      f"N1_PAIR_RESULT label={label} generation={i} lease=1 confirmed=1 elements=6144 is_last={i-1}"])
        command = list(map(int,(folder/f"t{i}.command").read_text().split()))
        term = list(map(int,(folder/f"t{i}.status").read_text().split()))
        ref = record["cases"][label]
        directory = folder/"cases"/label
        need({p.name:base.sha(p) for p in directory.iterdir()}==ref["files_sha256"], "case drift")
        a,b,c = [(directory/name).read_bytes() for name in ("A.bin","B.bin","C.bin")]
        packed = b"".join(b[r*n+j:r*n+j+16] for j in range(0,n,16) for r in range(k))
        for role, expected in zip("abc",(a,packed,c)):
            need(bytes.fromhex((folder/f"t{i}.{role}.mem").read_text()) == expected, label+" "+role)
        w, t = wire[i-1], ticks[i-1]
        need(command == [1,i,1,m,k,n,za,i-1,0] and len(term)==17 and
             term[:7]==[1,i,0,63,len(a)+len(b)//2,len(b)//2,len(c)] and term[13:]==[1,0,1,i] and
             term[7:13:2]==term[8:13:2] and all(x>0 for x in term[7:13]) and
             [w["r0"]*8,w["r2"]*8,w["w"]*8]==term[4:7] and w["aw"]==w["w"]==w["b"] and
             w["cause"]==0 and max(t["r"],t["b"],t["pd"])<t["vis"]<t["irq"]<t["ack"]<t["end"], label)
        tiles.append(dict(label=label, command=command, terminal=term, ticks=t, wire=w, c_sha256=linkrun.digest(c)))
    marks.append("N1_PAIR_PASS same_lease=1 generations=1,2 confirmed_before_rebind=1 final_close=1")
    need(all(status.count(k)==1 for k in marks) and
         [status.index(k) for k in marks]==sorted(status.index(k) for k in marks), "sequence order")
    need(linkrun.bind_n1(bee,handoff)[1]==locked and frozen==base.verify_inputs() and
         all(base.sha(ROOT/p)==v for p,v in inputs.items()) and base.sha(exe)==record["binary_sha256"] and
         base.sha(tb)==record["generated_bench_sha256"], "input changed")
    result = dict(record, commands=cmd, source_sha256=inputs, pins=frozen, xsim_executed=True, tiles=tiles,
                  status="PASS", log_sha256={p.name:base.sha(p) for p in sorted(folder.glob("*.log"))})
    base.save(folder/"result.json",result)
    print("N1_SEQUENCE_XSIM_OK", [(t["label"],t["ticks"]["irq"],t["c_sha256"]) for t in tiles])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True, help="fresh directory under build/j2-verify")
    ap.add_argument("--bee", type=Path, default=Path(r"D:\Github_Project\Bienenstock-J4-N1"))
    ap.add_argument("--link", type=Path, default=Path(r"D:\Github_Project\Bienenstock-J2-Link"))
    args = ap.parse_args()
    folder = args.out.resolve()
    allowed = (ROOT / "build/j2-verify").resolve()
    linkrun.require(allowed in folder.parents and ROOT in allowed.parents and not folder.exists(),
                    "select a fresh directory under build/j2-verify")
    folder.mkdir(parents=True)
    for name in ("TMP", "TEMP", "TMPDIR"):
        os.environ[name] = str(folder)
    bee, handoff = args.bee.resolve(), args.link.resolve()
    table, lock = linkrun.bind_n1(bee, handoff)
    constants = json.loads((linkrun.base.CONTRACT / "schema.json").read_bytes())["constants"]
    cases = {}
    for label in ("ffn3", "out"):
        data, a, b, gold, receipt = linkrun.fixture(label, handoff, table, constants)
        target = folder / "cases" / label
        target.mkdir(parents=True)
        for src, dst in ((a, target / "A.bin"), (b, target / "B.bin"),
                         (handoff / "build/link/handoff" / ("ffn3" if label == "ffn3" else "") / "case.json",
                          target / "case.json"),
                         ((handoff / "build/link/handoff" / ("ffn3" if label == "ffn3" else "") / "C.bin"),
                          target / "C.bin")):
            shutil.copyfile(src, dst)
        cases[label] = {"logical": data, "receipt": receipt,
                        "files_sha256": {p.name: linkrun.base.sha(p) for p in target.iterdir()}}

    tb = linkrun.bench(bee, folder, board=True, normal_n1=True)
    sources = [bee / rel for rel in lock["compile_sources"] if not rel.endswith("/mai2_cli.c")]
    local_headers = folder / "include"
    local_headers.mkdir()
    for name in ("bee_freeze.h", "mai_v2.h"):
        shutil.copyfile(bee / "build/j2/generated" / name, local_headers / name)
    sysroot = sp.check_output([CROSS, "-print-sysroot"], cwd=folder, text=True).strip()
    linux_headers = Path(sysroot).resolve() / "usr/include"
    linkrun.require((linux_headers / "linux/ioctl.h").is_file(), "missing ARM Linux UAPI headers")
    exe = folder / "mai-n1-sequence.exe"
    argv = [HOST, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-DMAI2_EXTERNAL_DRIVER",
            "-I", local_headers, "-I", bee / "ports/zynq/mai2",
            "-I", bee / "ports/zynq/mai2/linux", "-idirafter", linux_headers,
            "-o", exe, ROOT / PAIR_C, *sources]
    env = dict(os.environ, PATH=str(HOST.parent) + os.pathsep + os.environ["PATH"])
    with (folder / "compile.log").open("xb") as log:
        sp.run(argv, cwd=folder, env=env, stdout=log, stderr=sp.STDOUT, timeout=100, check=True)
    # Revalidate the external source and handoff lock after compilation.
    table_after, lock_after = linkrun.bind_n1(bee, handoff)
    linkrun.require(table_after == table and lock_after == lock, "N1 worker inputs changed during compile")
    record = {"deployable": False, "hardware_executed": False, "xsim_executed": False,
              "profile": "NORMAL_N1", "cases": cases,
              "worker_lock": linkrun.N1_LOCK,
              "worker_lock_sha256": linkrun.N1_LOCK_SHA,
              "worker_source_sha256": lock["source_sha256"],
              "handoff_sha256": lock["link_sha256"],
              "generated_bench_sha256": linkrun.base.sha(tb),
              "caller_source_sha256": linkrun.base.sha(ROOT / PAIR_C),
              "compile_command": list(map(str, argv)),
              "binary_sha256": linkrun.digest(exe.read_bytes()),
              "sequence": ["fence_open once", "FFN3 generation 1", "consume private C",
                           "CONFIRM_HANDOFF generation 1", "OUT generation 2", "consume private C",
                           "CONFIRM_HANDOFF generation 2", "testbench-only final simulated lease close"],
              "limitations": ["same simulated lease/core, not a Linux CLI process",
                              "synthetic PS/DDR/IRQ/cache and file-based XSim transport",
                              "no kernel module/provider, board or real DMA"]}
    (folder / "sequence.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print("N1_SEQUENCE_PREPARE_PASS", flush=True)
    print(f"binary={exe}", flush=True)
    print("xsim_tb=" + str(tb), flush=True)
    print(f"binary_sha256={record['binary_sha256']}", flush=True)
    run_pair(folder, tb, exe, record, bee, handoff, lock)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError, sp.SubprocessError) as exc:
        sys.exit(f"FAIL: {exc}")
