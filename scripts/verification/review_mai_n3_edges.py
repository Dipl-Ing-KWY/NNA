#!/usr/bin/env python3
"""Replay ONLY observed normal op8/op9 GPIO edges to the private transport parser.
No proof or platform callbacks exist here. No hardware or Linux execution.
"""
import argparse
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import review_mai_n3_reader as reader

ROOT,b,need=reader.ROOT,reader.b,reader.need
RUNS=ROOT/"build/n3-observer"
LIVE=ROOT/"build/j2-verify/n3-normal04"
PATCH=ROOT/"artifacts/local/J4/N3/obs1-74297233-edges.patch"
C_TEST=r'''
#include <stdio.h>
#include "bee_board.c"
static const u32 pairs[7][2][13]={@DATA@};
struct cursor {unsigned job,word,read,skip,t;};
static int issue(void *ctx,u32 word){
    struct cursor *c=ctx;
    if(c->word>=2 || word!=pairs[c->job][c->word][0])return -EIO;
    c->word++; c->read=0;
    return 0;
}
static int sample(void *ctx,u32 *value){
    struct cursor *c=ctx;
    unsigned edge=c->word==2 ? c->skip+c->read : c->read;
    if(!c->word) *value=pairs[c->job][0][1];
    else *value=pairs[c->job][c->word-1][1+(edge<12?edge:11)];
    c->read++;
    return 0;
}
static u64 ticks(void *ctx){return ++((struct cursor*)ctx)->t;}
int main(void){
    if(bee3_board_get(NULL)!=NULL)return 1;
    for(unsigned j=0;j<7;j++){
        u32 word=pairs[j][0][0],seen=(word>>23)&1,op=(word>>19)&15;
        if(op!=(j?9u:8u))return 2;
        for(unsigned skip=0;skip<12;skip++){
            struct cursor c={j,0,0,skip,0};
            const struct bee3_emio_transport io={.ctx=&c,.sample_hi32=sample,
                .write_lo32=issue,.now_ns=ticks,.output_flags=0x0e000000u};
            u32 reply=0;
            int rc=legacy_transfer(&io,seen,j!=0,j!=0,op,0,100000u,&reply);
            if(!rc && (c.word!=2 || reply!=pairs[j][1][12]))return 3;
            if(!rc && op==8)rc=legacy_wait_online(&io,seen^1u,100000u);
            printf("%u %u %u %d %u\n",j,op,skip,rc,c.word);
        }
    }
    return 0;
}
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",required=True)
    parser.add_argument("--id",required=True)
    parser.add_argument("--reference",action="store_true")
    args=parser.parse_args()
    need(all(re.fullmatch(r"[a-z0-9_-]+",s) for s in (args.source,args.id)),"run name")
    source,out=RUNS/args.source,RUNS/args.id
    need(ROOT.drive=="D:" and source.resolve()==source and out.resolve()==out,"isolation")
    out.mkdir()
    raw=LIVE/"plane/xsim-console.log"
    need(b.sha(raw)==reader.joint.load(LIVE/"result.json")["files"]["xsim-console.log"],"raw mismatch")
    proof=reader.joint.load(source/"peer.json")
    need(proof["peer"]==proof["compiled"] and not proof["review_patch_only"],"peer source")
    for f in reader.C_FILES:
        shutil.copyfile(source/f,out/f)
    for name in ("headers","linux"):
        shutil.copytree(source/name,out/name)
    need({f:b.sha(out/f) for f in reader.C_FILES}==proof["peer"],"source drift")
    if args.reference:
        need(proof["peer"]["bee_board.c"]=="742972332d6d968702c5178568e09335788998467a1bfa42536afb0b6831eb2f",
             "proposal applies to 74297233 only")
        sp.run(["git","apply","--no-index","--whitespace=nowarn",str(PATCH)],cwd=out,check=True)
    groups={}
    for tx,w,v in re.findall(r"(?m)^N3_EDGE tx=(\d+) word=([0-9a-f]{8}) echo=([0-9a-f]{8})$",raw.read_text()):
        row=groups.setdefault(int(tx),[int(w,16)])
        need(row[0]==int(w,16),"word changed")
        row.append(int(v,16))
    samples=list(groups.values())
    need(len(samples)==14 and all(len(r)==13 for r in samples) and
         all(a[0]^b1[0]==1<<23 for a,b1 in zip(samples[::2],samples[1::2])),"edge inventory")
    table=["{"+",".join("0x%08xu"%n for n in r)+"}" for r in samples]
    text=",\n".join("{"+a+","+b1+"}" for a,b1 in zip(table[::2],table[1::2]))
    (out/"edges.c").write_text(C_TEST.replace("@DATA@",text),encoding="ascii")
    exe=out/"edges.exe"
    cmd=[str(reader.joint.wire.link.HOST),"-std=c11","-Wall","-Wextra","-Werror",
         "-I.","-Iheaders/mai2_n3","edges.c","-o",str(exe)]
    sp.run(cmd,cwd=out,check=True,timeout=60)
    result=sp.check_output([exe],cwd=out,text=True,timeout=15)
    (out/"edges.log").write_text(result,encoding="ascii")
    tests=[list(map(int,l.split())) for l in result.splitlines()]
    need(len(tests)==84 and all(r[4]<=2 for r in tests),"incomplete trial")
    fails=[r[:4] for r in tests if r[3]]
    b.save(out/"check.json",dict(status="HOLD",deployable=False,hardware_executed=False,
           source_sha256=b.sha(Path(__file__)),trace=b.sha(raw),peer=proof["peer"],review_only=args.reference,
           compiled_c=b.sha(out/"bee_board.c"),patch_sha256=b.sha(PATCH) if args.reference else None,
           scope="12 first sample offsets after each final word. Per-edge held observations; no physical clock model.",
           transitions={t:[hex(x) for x in r] for t,r in groups.items()},total=84,success=84-len(fails),
           failed_job_op_offset_rc=fails,command=cmd,log_sha256=b.sha(out/"edges.log")))
    print("edge offsets",84-len(fails),"/ 84; no grant; HOLD")
    if fails:
        raise SystemExit(3)


if __name__=="__main__":
    main()
