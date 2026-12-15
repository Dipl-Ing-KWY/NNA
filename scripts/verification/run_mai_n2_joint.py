#!/usr/bin/env python3
"""Single-session, file-coupled XSim run with both unmodified Bee C layers.

The public tiler runs concurrently with the register caller and RTL, using
the same keys. No captured command, terminal or output is staged for replay.
The simulated external DDR sink is not available in a physical N1 system.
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
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_mai_n2_matrix as worker
import run_mai_n2_wire as wire

ROOT, b, need = wire.ROOT, wire.b, wire.need
IO = "pl/tb/integration/mai_n2_joint_io.h"
SESSION = "9da748b408a8586f666dc16b2798f380e9157b26eb2a8b6eacbb3fba9affe870"


def load(p):
    return json.loads(p.read_bytes())


def identity():
    path = wire.hw.N2/"session-manifest.json"
    need(b.sha(path)==SESSION, "reconcile recorded peer and NNA runs first")
    receipt = load(path)
    pins = wire.snapshot()
    need(receipt["n2_wire_software"]==pins["bee"] and receipt["status"]=="HOLD" and
         pins==load(wire.BASE/"n2-wire02/inputs.json")["sources"],"wire source changed")
    for p in (worker.CALLER, worker.SELF):
        need(b.sha(ROOT/p)==receipt["source_files"][p],"public API test changed")
    return {"prior_session":SESSION, "wire":pins, "io":b.sha(ROOT/IO),
            "runner":b.sha(Path(__file__)), "worker_entry":b.sha(ROOT/worker.SELF),
            "caller":b.sha(ROOT/worker.CALLER)}


def replace_one(src, old, new):
    need(src.count(old)==1,"fixture marker drift: "+old)
    return src.replace(old,new)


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
    bench.write_text(sv,encoding="utf-8",newline="\n")
    src=(ROOT/wire.C).read_text(encoding="utf-8")
    src=replace_one(src,"int main(void)",'#include "mai_n2_joint_io.h"\nint main(void)')
    src=replace_one(src,"epoch=0x100000001ull,floor_gen=0xfffffffdull","epoch=1ull,floor_gen=0ull")
    src=replace_one(src,'        char name[32];','        joint_wait(phase);\n        char name[32];')
    end="        CHECK(exchange(RELEASE,phase,0)==d.c_bytes);"
    src=replace_one(src,end,end+"\n        joint_return(phase,&t);")
    host=folder/"joint_host.c"
    host.write_text(src,encoding="utf-8",newline="\n")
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
                      "-DESTALE="+stale,"-DPAIRED_BUILD_ID="+pins["wire"]["build_id"],
                      *["-DTEST_"+k+"=0x"+v for k,v in addr.items()],
                      host,code,"-o",folder/"wire.exe"],
        "xvlog":[tools["xvlog"],"--sv",*[ROOT/r for r in wire.RTL],bench],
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


def wait_file(p,proc):
    limit=time.monotonic()+15
    while not (p.exists() and p.stat().st_size):
        need(time.monotonic()<limit and proc.poll() is None,"no initial handoff "+p.name)
        time.sleep(.02)


def simulate(folder,cmd):
    for i in wire.PHASES:
        (folder/f"t{i}.go").touch(exist_ok=False)
    procs=[]
    with (folder/"worker.log").open("xb") as a,(folder/"wire.log").open("xb") as b_log:
        try:
            for k,log,path in [("worker",a,"t1.go"),("host",b_log,"q1.req")]:
                p=sp.Popen(cmd[k],cwd=folder,stdout=log,stderr=sp.STDOUT)
                procs.append(p)
                wait_file(folder/path,p)
            need(not list(folder.glob("t[2-6].command")) and not list(folder.glob("t?.c.mem"))
                 and not list(folder.glob("t?.status")), "unexpected work before RTL")
            output=b.invoke("xsim",cmd["xsim"],folder,folder,420)
            need(all(proc.wait(timeout=20)==0 for proc in procs),"joint caller or API failure")
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    return output


def audit(folder,s):
    stream=(folder/"wire.log").read_text(encoding="ascii")
    driver=(folder/"worker.log").read_text(encoding="ascii")
    need("N2_WIRE_C_OK" in stream and "$finish called" in s and
         not re.search(r"(?mi)^\s*(fatal|error):", s) and
         driver.count("N2_MATRIX_PASS logical=5 physical=6 generations=1..6 same_lease=1 op8=1 correct_ACKs=6 final_close=1 fallback=0")==1,
         "incomplete session")
    (requests,)=re.findall(r"(?m)^N2_WIRE_SV_OK requests=(\d+) submits=6 starts=6 irqs=6 acks=6$",s)
    need(int(requests)==sum(line.startswith("TX ") for line in stream.splitlines()),"TX count")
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
    b.save(folder.parent/"result.json",dict(status="PASS_N2_JOINT_XSIM_ONLY",deployable=False,
           hardware_executed=False,real_fallbacks=None,logical=5,physical=6,elements=12611,
           tags=result,published=published,requests=int(requests),prior_session=SESSION,
           files={p:b.sha(folder/p) for p in ["inputs.json","wire.log","worker.log","xsim-console.log"]},
           served_by="one API worker, one C wire host, one XSim N1 plane, shared epoch/generation",
           omitted=["physical PS and DDR","real external op9 provider","Linux device","GIC","ARM cache","ASR"]))
    print("N2_JOINT_XSIM_OK logical=5 tiles=6 commands="+requests+" elements=12611",flush=True)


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
