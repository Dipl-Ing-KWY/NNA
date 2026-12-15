#!/usr/bin/env python3
"""Check private frame formatting against XSim; no ARM or op9 grants provided."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import review_mai_n3_reader as reader

ROOT, b, need = reader.ROOT, reader.b, reader.need
RUNS=ROOT/"build/n3-observer"
PATCH=ROOT/"artifacts/local/J4/N3/obs1-fbf035b7-review.patch"

SOURCE = r'''
#include <stdio.h>
#include "bee_board.c"
static const u32 frames[63][5]={@FRAMES@};
struct cursor {unsigned row,step,n,old,t;};
static int issue(void *ctx,u32 word){
    struct cursor *p=ctx;
    if(p->step>=2 || word!=frames[p->row][1+2*p->step])return -EIO;
    p->step++; p->n=0; return 0;
}
static int read_hi(void *ctx,u32 *value){
    struct cursor *p=ctx;
    unsigned slot=p->step;
    if(slot && p->old && !p->n)slot--;
    *value=frames[p->row][2*slot]; p->n++;
    return 0;
}
static u64 ticks(void *ctx){return ++((struct cursor*)ctx)->t;}
int main(void){
    if(bee3_board_get(NULL)!=NULL)return 1;
    for(unsigned j=0;j<63;++j){
        u32 word=frames[j][1],seen=(word>>23)&1,op=(word>>19)&15;
        if(op!=(j%9==8?(j==8?8u:9u):j%9))return 2;
        for(unsigned delay=0;delay<2;++delay){
            struct cursor c={j,0,0,delay,0};
            const struct bee3_emio_transport io={.ctx=&c,.sample_hi32=read_hi,
                .write_lo32=issue,.now_ns=ticks,.output_flags=0x0e000000u};
            u32 reply=0;
            int rc=legacy_transfer(&io,seen,j>=9,j>=9,op,word&65535u,100000u,&reply);
            if(!rc && (c.step!=2 || reply!=frames[j][4]))return 3;
            if(!rc && op==8)rc=legacy_wait_online(&io,seen^1u,100000u);
            printf("%u %u %u %d %u\n",j+1,op,delay,rc,c.step);
        }
    }
    return 0;
}
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",required=True,help="host source snapshot from review_mai_n3_reader")
    parser.add_argument("--id",required=True)
    parser.add_argument("--reference",action="store_true")
    args=parser.parse_args()
    need(all(re.fullmatch(r"[a-z0-9_-]+",s) for s in (args.source,args.id)),"run name")
    source,out=RUNS/args.source,RUNS/args.id
    need(ROOT.drive=="D:" and source.resolve()==source and out.resolve()==out,"isolation")
    out.mkdir()
    trace=ROOT/"build/j2-verify/n3-normal03/plane/wire.log"
    proof=reader.joint.load(source/"peer.json")
    need(proof["trace"]==b.sha(trace) and proof["peer"]==proof["compiled"],"snapshot mismatch")
    for f in [*reader.C_FILES,"reader.c"]:
        shutil.copyfile(source/f,out/f)
    for name in ("headers","linux"):
        shutil.copytree(source/name,out/name)
    need({f:b.sha(out/f) for f in reader.C_FILES}==proof["peer"],"source drift")
    if args.reference:
        need(proof["peer"]["bee_board.c"]=="fbf035b74c6829e8eaa8f3d343dc2fb39d254d017999b620a3c8fdbf6d3f7c09",
             "proposal applies to fbf035b7 only")
        sp.run(["git","apply","--no-index","--whitespace=nowarn",str(PATCH)],cwd=out,check=True)
    rows=[]
    previous=None
    for line in trace.read_text().splitlines():
        p=line.split()
        if p[0]!="TX" or int(p[3]) not in (3,11):
            continue
        query,answer=int(p[4],16),int(p[6],16)
        if p[3]=="3":
            if not rows or len(rows[-1])==5:
                rows.append([previous,query,answer])
            else:
                need(rows[-1][1]^query==0x00800000,"not a toggle")
                rows[-1].extend([query,answer])
        previous=answer
    need(len(rows)==63 and all(len(r)==5 for r in rows),"not 7 full bundles")
    data=",\n".join("{"+",".join("0x%08xu"%n for n in r)+"}" for r in rows)
    (out/"frames.c").write_text(SOURCE.replace("@FRAMES@",data),encoding="ascii")
    report=dict(review_only=args.reference,peer=proof["peer"],trace=b.sha(trace),status="HOLD",
                compiled={f:b.sha(out/f) for f in reader.C_FILES},deployable=False,hardware_executed=False,
                patch_sha256=b.sha(PATCH) if args.reference else None,runner=b.sha(Path(__file__)),
                scope="Host format tests only. No external grants provided. No Linux, GIC, CPU cache or physical DDR.")
    for role,files,count in (("reader",["reader.c","bee_board.c"],38),("frames",["frames.c"],126)):
        exe=out/(role+".exe")
        cmd=[str(reader.joint.wire.link.HOST),"-std=c11","-Wall","-Wextra","-Werror",
             "-I.","-Iheaders/mai2_n3",*files,"-o",str(exe)]
        sp.run(cmd,cwd=out,check=True,timeout=60)
        text=sp.check_output([exe],cwd=out,text=True,timeout=30)
        (out/(role+".log")).write_text(text,encoding="ascii")
        results=[list(map(int,l.split())) for l in text.splitlines()]
        need(len(results)==count,"incomplete transcript")
        report[role]=dict(success=sum(r[3]==0 for r in results),total=count,
                          delayed=sum(r[3]==0 and r[2]==1 for r in results),
                          command=cmd,log_sha256=b.sha(out/(role+".log")))
        print(role,report[role]["success"],"/",count)
    b.save(out/"check.json",report)
    if any(report[r]["success"]!=report[r]["total"] for r in ("reader","frames")):
        raise SystemExit(3)


if __name__=="__main__":
    main()
