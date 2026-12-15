#!/usr/bin/env python3
"""N3 OBS1 through the existing N2 public C worker, C wire caller and XSim.
The external visibility event comes only from the simulated memory sink.
No physical authority, GIC, kernel, DMA mapping or CPU cache is exercised.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_mai_n2_joint as joint

ROOT, b, need, wire = joint.ROOT, joint.b, joint.need, joint.wire
worker, IO, SESSION = joint.worker, joint.IO, joint.SESSION
load, replace_one, simulate = joint.load, joint.replace_one, joint.simulate
PROFILE="reports/J4/20261215-board/platform-contract.json"
PROFILE_SHA="b48d7b83e01b8fde89bce52484bea50e0e8e1f6135bad4859890d103a48b2e96"
EXTRA=["pl/rtl/integration/mai_n3_"+s+".sv" for s in ("observer","platform","plane")]
OBSERVER="pl/tb/integration/mai_n3_observer.h"
QUERY="pl/tb/integration/mai_n3_query.svh"
RTL=wire.link.sim.RTL+EXTRA


def identity():
    original=joint.identity()
    need(b.sha(ROOT/PROFILE)==PROFILE_SHA, "wrong OBS1 profile")
    p=load(ROOT/PROFILE)
    need(p["status"]=="HOLD" and not p["approved_build_ids"] and not p["deployable"] and
         p["candidate_build_id"]=="0x4a340301", "unexpected authority")
    return dict(original,n3={f:b.sha(ROOT/f) for f in [PROFILE,OBSERVER,QUERY,*EXTRA,
                        "scripts/verification/run_mai_n2_joint.py"]},
                build_id=p["candidate_build_id"],n3_runner=b.sha(Path(__file__)))


def adapt_sv(sv):
    # The PS7 IP itself is not simulated. These are queue occupancy indicators
    # of this particular sink only. Never claim these as AFI measurements.
    sv=replace_one(sv,"mai_j3_plane #(.NORMAL_N1(1'b1)) dut (.*);","""wire [24:0] hp0_queues = {7'b0,wr_have_w[0],5'b0,wr_have_aw[0],
                                 7'b0,m_hp0_rvalid,2'b0,rd0_active[0]};
  wire [24:0] hp2_queues = {14'b0,7'b0,m_hp2_rvalid,2'b0,rd2_active[0]};
  mai_n3_plane dut (.*);""")
    sv=replace_one(sv,"BEE_SIM_BUILD_ID = 32'h4a340101","BEE_SIM_BUILD_ID = 32'h4a340301")
    sv=replace_one(sv,"step<=2048","step<=4096")
    anchor='        default: $fatal(1,"unknown command");'
    return replace_one(sv,anchor,(ROOT/QUERY).read_text()+anchor)


def adapt_host(src):
    src=replace_one(src,"++serial<=2048","++serial<=4096")
    src=replace_one(src,"int main(void)",'#include "mai_n3_observer.h"\nint main(void)')
    src=replace_one(src,"    bundle(epoch,floor_gen,8);",
                   "    observe(0,0,0,0,0,0,0);\n    bundle(epoch,floor_gen,8);")
    for step,anchor in enumerate(("bundle(epoch,key.generation,9);",
                                 "expect(MAI_REG_IRQ_LEVEL,1);",
                                 "CHECK(exchange(RELEASE,phase,0)==d.c_bytes);"),1):
        call=f"observe({step},epoch,key.generation,d.c_iova,d.c_bytes,bytes[0],bytes[1]);"
        src=replace_one(src,anchor,call+"\n        "+anchor)
    return src


def prepare(outer, folder, pins):
    args=[sys.executable,"-I","-B",str(ROOT/worker.SELF),"--prepare-only","--out",str(outer)]
    sp.run(args,cwd=ROOT,timeout=140,check=True)
    folder.mkdir()
    # Only the testbench's expected keys and synchronization change. The C
    # adapter mints 1..6 on one lease. No high-word key translation is used.
    bench,addr=wire.bench(folder)
    sv=replace_one(bench.read_text(encoding="utf-8"),
                   "TEST_EPOCH=64'h0000000100000001, TEST_FLOOR=64'h00000000fffffffd",
                   "TEST_EPOCH=64'd1, TEST_FLOOR=64'd0")
    bench.write_text(adapt_sv(sv),encoding="utf-8",newline="\n")
    src=(ROOT/wire.C).read_text(encoding="utf-8")
    src=replace_one(src,"int main(void)",'#include "mai_n2_joint_io.h"\nint main(void)')
    src=replace_one(src,"epoch=0x100000001ull,floor_gen=0xfffffffdull","epoch=1ull,floor_gen=0ull")
    src=replace_one(src,'        char name[32];','        joint_wait(phase);\n        char name[32];')
    end="        CHECK(exchange(RELEASE,phase,0)==d.c_bytes);"
    src=replace_one(src,end,end+"\n        joint_return(phase,&t);")
    host=folder/"joint_host.c"
    host.write_text(adapt_host(src),encoding="utf-8",newline="\n")
    for p in wire.WFILES:
        target=folder/"source"/p
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(wire.link.read(wire.BEE/p,pins["wire"]["bee"][p]))
    code=folder/"source"/wire.WFILES[0]
    common=ROOT/"contracts/mai_v2_j13/generated"
    arm=Path(sp.check_output([wire.link.CROSS,"-print-sysroot"],text=True).strip())
    stale,=re.findall(r"(?m)^#define\s+ESTALE\s+(\d+)\b",(arm/"usr/include/asm-generic/errno.h").read_text())
    tools={t:shutil.which(t) for t in ("xvlog","xelab","xsim")}
    need(all(tools.values()),"missing XSim")
    cmd={
        "prepare":args,
        "host_build":[wire.link.HOST,"-std=c11","-O2","-Wall","-Wextra","-Werror",
                      "-I",common,"-I",code.parent,"-I",(ROOT/IO).parent,
                      "-DESTALE="+stale,"-DPAIRED_BUILD_ID="+pins["build_id"],
                      *["-DTEST_"+k+"=0x"+v for k,v in addr.items()],
                      host,code,"-o",folder/"wire.exe"],
        "xvlog":[tools["xvlog"],"--sv",*[ROOT/r for r in RTL],bench],
        "xelab":[tools["xelab"],"--mt","2","--timescale","1ns/1ps",
                 "--override_timeunit","--override_timeprecision","tb_mai_j2_fenced","-s","joint"],
        "xsim":[tools["xsim"],"joint","--runall","--onerror","quit"],
        "worker":[outer/"mai2-n2-matrix.exe",outer/"jobs.txt","6"],
        "host":[folder/"wire.exe"]
    }
    cmd={k:list(map(str,v)) for k,v in cmd.items()}
    for key in ("host_build","xvlog","xelab"):
        b.invoke(key,cmd[key],folder,folder,300)
    meta=load(outer/"inputs.json")
    need("MAI2_DRIVER_CPU_MOCK" not in json.dumps(meta["compile_commands"]) and
         meta["executable_sha256"]==b.sha(outer/"mai2-n2-matrix.exe"), "unexpected worker")
    need(not list(folder.glob("t[0-9].*")) and not list(folder.glob("q*.req")) and
         not list(outer.glob("cases/*/published.i32le")), "stale transport")
    b.save(folder/"inputs.json",dict(sources=pins,commands=cmd,worker_inputs=b.sha(outer/"inputs.json"),
           generated={p.name:b.sha(p) for p in (bench,host,folder/"wire.exe",code)},
           epoch=1,first_gen=1,last_gen=6,preloaded_commands=0,preloaded_returns=0,
           deployable=False,hardware_executed=False))
    return cmd


def audit(folder,s):
    stream=(folder/"wire.log").read_text(encoding="ascii")
    driver=(folder/"worker.log").read_text(encoding="ascii")
    need("N2_WIRE_C_OK" in stream and "$finish called" in s and
         not re.search(r"(?mi)^\s*(fatal|error):", s) and
         driver.count("N2_MATRIX_PASS logical=5 physical=6 generations=1..6 same_lease=1 op8=1 correct_ACKs=6 final_close=1 fallback=0")==1,
         "incomplete session")
    (requests,)=re.findall(r"(?m)^N2_WIRE_SV_OK requests=(\d+) submits=6 starts=6 irqs=6 acks=6$",s)
    need(int(requests)==sum(line.startswith("TX ") for line in stream.splitlines()),"TX count")
    obs=[line.split() for line in stream.splitlines() if line.startswith("OBS ")]
    need(len(obs)==19 and all(len(r)==27 and int(r[5],16)==i for i,r in enumerate(obs,1)),
         "missing OBS1 capture")
    need(sum(l.split()[3]=="11" for l in stream.splitlines() if l.startswith("TX "))==19*97,
         "observer transfer count")
    receipt=load(wire.hw.N2/"session-manifest.json")
    rows=[list(map(int,l.split()[1:])) for l in stream.splitlines() if l.startswith("WIRE ")]
    need(len(rows)==6 and [int(x) for x in re.findall(r"handoff gen=(\d+) bytes=\d+ confirmed=1",driver)]==list(wire.PHASES),
         "unconfirmed tile")
    result=[]
    # Only now read comparison data. No previous DDR file was a DUT input.
    for i,row in enumerate(rows,1):
        need(row[:3]==[i,1,i], "generation remapped")
        f=f"t{i}."
        for ext in ("command","a.mem","b.mem","c.mem","status"):
            need(b.sha(folder/(f+ext))==b.sha(wire.BASE/"n2-matrix02"/(f+ext)) or
                 (ext=="status" and (folder/(f+ext)).read_text().split()==
                  (wire.BASE/"n2-matrix02"/(f+ext)).read_text().split()),"transport diff "+f+ext)
        term=list(map(int,(folder/(f+"status")).read_text().split()))
        need(term==[1,i,0,row[-1],*row[3:-1],1,0,1,i],"status did not come from T")
        result.append(dict(epoch=row[1],generation=i,terminal=term,
                           padded_c=hashlib.sha256(bytes.fromhex((folder/(f+"c.mem")).read_text())).hexdigest()))
    published={}
    for job in receipt["jobs"]:
        out=folder.parent/"cases"/job["label"]/"published.i32le"
        need(b.sha(out)==job["result_sha256"],"publication differs from independent result")
        published[job["label"]]=b.sha(out)
    b.save(folder.parent/"result.json",dict(status="PASS_N3_JOINT_XSIM_ONLY",deployable=False,
           hardware_executed=False,real_fallbacks=None,logical=5,physical=6,elements=12611,
           snapshots=len(obs),build_id="0x4a340301",tags=result,published=published,requests=int(requests),prior_session=SESSION,
           files={p:b.sha(folder/p) for p in ["inputs.json","wire.log","worker.log","xsim-console.log"]},
           served_by="one API worker, one C wire host, one XSim N3 plane, shared epoch/generation",
           omitted=["physical PS and DDR","real external op9 provider","Linux device","GIC","ARM cache","ASR"]))
    print("N3_JOINT_XSIM_OK snapshots=19 logical=5 tiles=6 commands="+requests+" elements=12611",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",required=True,type=Path)
    outer=parser.parse_args().out.resolve()
    need(outer.parent==wire.BASE.resolve() and not outer.exists() and
         os.environ.get("N2_STOP_AT_FIRST_TILE") is None, "fresh non-probe build/j2-verify run required")
    pins=identity()
    folder=outer/"plane"
    cmd=prepare(outer,folder,pins)
    need(identity()==pins,"source drift")
    output=simulate(folder,cmd)
    need(identity()==pins,"source drift during run")
    audit(folder,output)


if __name__=="__main__":
    main()
