#!/usr/bin/env python3
"""Exercise the peer OBS1/legacy C serializers against fresh XSim, without platform grants."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_mai_n3_joint as base

ROOT,b,wire,need,replace_one=base.ROOT,base.b,base.wire,base.need,base.replace_one
worker,IO,RTL,load=base.worker,base.IO,base.RTL,base.load
BRIDGE="pl/tb/integration/mai_n3_peer_transport.h"


def identity(snapshot):
    pins=base.identity()
    data=load(snapshot/"peer.json")
    need(data["peer"]==data["compiled"] and data["succeeded"]==data["applied"]==38 and
         not data["review_patch_only"],"peer snapshot is patched or incomplete")
    for p,d in data["peer"].items():
        need(b.sha(snapshot/p)==d,p)
    pins.update(peer_c=data["peer"],bridge_header=b.sha(ROOT/BRIDGE),bridge_runner=b.sha(Path(__file__)))
    return pins


def adapt_sv(sv):
    s=replace_one(base.adapt_sv(sv),"step<=4096","step<=8192")
    marker='        default: $fatal(1,"unknown command");'
    s=replace_one(s,marker,'        12: begin reply=gpio_i[63:32]; end\n'+marker)
    # Report individual edge values separately; they are not the samples returned
    # to the C host. The held response after propagation is checked independently.
    return replace_one(s,"          repeat(12) @(negedge clk);","""          repeat(12) begin
            @(negedge clk);
            if(a[22:19]>=8 && a[22:19]<=9)
              $display("N3_EDGE tx=%0d word=%08h echo=%08h",step,a,gpio_i[63:32]);
          end""")


def adapt_host(src):
    src=replace_one(base.adapt_host(src),"++serial<=4096","++serial<=8192")
    src=src[:src.index("static void frame(")]+'#include "mai_n3_peer_transport.h"\n'+src[src.index("static void bundle("):]
    src=replace_one(src,'#include "mai_n3_observer.h"\n','')
    return replace_one(src,"    complete=1;",'    CHECK(page_serial==19 && peer_writes==1969);\n'
                       '    printf("N3_PEER pages=%u writes=%u samples=%u\\n",page_serial,peer_writes,peer_reads);\n'
                       '    complete=1;')


def prepare(outer, folder, pins, snapshot):
    args=[sys.executable,"-I","-B",str(ROOT/worker.SELF),"--prepare-only","--out",str(outer)]
    sp.run(args,cwd=ROOT,timeout=140,check=True)
    folder.mkdir()
    (folder/"board").mkdir()
    for f in pins["peer_c"]:
        shutil.copyfile(snapshot/f,folder/"board"/f)
    shutil.copytree(snapshot/"linux",folder/"linux")
    # n2_wire.h already provides the real core key and descriptor types.
    (folder/"mai2_n2").mkdir()
    (folder/"mai2_n2/n2_linux.h").write_text("/* No Linux calls in this transport. */\n",encoding="ascii")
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
                      "-I",folder,"-I",common,"-I",code.parent,"-I",(ROOT/IO).parent,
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



def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--source",required=True)
    opt=parser.parse_args()
    outer=opt.out.resolve()
    need(re.fullmatch(r"[a-z0-9_-]+",opt.source) and outer.parent==wire.BASE.resolve() and
         not outer.exists() and os.environ.get("N2_STOP_AT_FIRST_TILE") is None,"fresh run")
    snapshot=ROOT/"build/n3-observer"/opt.source
    pins=identity(snapshot)
    folder=outer/"plane"
    cmd=prepare(outer,folder,pins,snapshot)
    need(identity(snapshot)==pins,"source drift")
    out=base.simulate(folder,cmd)
    need(identity(snapshot)==pins and all(b.sha(folder/"board"/f)==v for f,v in pins["peer_c"].items()),
         "source drift during run")
    base.audit(folder,out)
    transcript=(folder/"wire.log").read_text()
    m=re.findall(r"N3_PEER pages=19 writes=1969 samples=(\d+)",transcript)
    need(len(m)==1 and int(m[0])>3800,"incomplete GPIO samples")
    b.save(outer/"transport.json",dict(status="XSIM_PRIVATE_TRANSPORT_ONLY",production_authority=False,
        kernel=False,hardware_executed=False,deployable=False,peer_c=pins["peer_c"],reads=int(m[0]),
        writes=1969,pages=19,legacy_words=63,edge_samples=out.count("N3_EDGE tx="),
        result_sha256=b.sha(outer/"result.json"),inputs_sha256=b.sha(folder/"inputs.json")))
    print("N3_PRIVATE_TRANSPORT_XSIM",m[0],"GPIO samples, no grants or kernel")


if __name__=="__main__":
    main()
