#!/usr/bin/env python3
"""Extract observed pages and check the peer's unchanged, private C helper offline.
This is source-level ABI review against real XSim returns, not a Linux/device test.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess as sp
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_mai_n3_joint as joint

ROOT, b, need = joint.ROOT, joint.b, joint.need
PEER = ROOT.parent/"Bienenstock-J4-N3/ports/zynq/mai2_n3"
C_FILES = ("bee_board.c","bee_board.h","bee_board_private.h")


def trace(folder):
    wires = folder/"plane/wire.log"
    summary = joint.load(folder/"result.json")
    need(summary["build_id"] == "0x4a340301" and summary["snapshots"] == 19 and
         summary["files"]["wire.log"] == b.sha(wires), "unexpected run")
    pages, events = [], []
    raw = []
    for line in wires.read_text().splitlines():
        p = line.split()
        if p[0]=="TX" and p[3]=="11":
            events.append([int(p[1]), int(p[2]), *[int(v,16) for v in p[4:]]])
        elif p[0]=="OBS":
            phase, stage = map(int,p[1:3])
            words = [int(x,16) for x in p[3:]]
            serial = len(pages)+1
            need(len(events)==97 and len(words)==24 and words[2]==serial, "page shape")
            data = struct.pack("<24I",*words)
            seen = events[0][2]>>23 & 1
            nonce = serial & 1
            for j, (seq,job,out,tag,reply) in enumerate(events):
                i = 255 if not j else j-1
                val = 0xc3 if not j else data[i]
                need(seq==events[0][0]+j and tag==stage and job==phase and
                     out==(0xae7d0000 | seen<<23 | nonce<<8 | i) and
                     reply & 0x1fffff == (0x1c0000 | nonce<<16 | i<<8 | val) and
                     reply >> 21 == events[0][-1] >> 21,"wire trace not stable")
            pages.append(dict(serial=serial,job=phase,stage=stage,first_tx=events[0][0],seen=seen,
                              nonce=nonce,prepare=hex(events[0][2]),reply=hex(events[0][-1]),
                              le96=data.hex(),sha256=hashlib.sha256(data).hexdigest()))
            raw.append(events)
            events=[]
    need(not events and len(pages)==19,"capture count")
    return dict(status="XSIM_OBSERVATIONS_ONLY",deployable=False,hardware_executed=False,
                contract=joint.PROFILE_SHA,wire_sha256=b.sha(wires),pages=pages),raw


def exercise(out,data,raw,reference=False):
    inc=out/"linux"
    inc.mkdir()
    # Host compilation type definitions only. The callback never opens a device.
    for name,value in {
        "types.h":"#include <stdint.h>\ntypedef uint32_t u32; typedef uint64_t u64; typedef uint8_t u8; typedef uint16_t u16;\n#define U32_MAX UINT32_MAX\n",
        "device.h":"struct device;\n","string.h":"#include <string.h>\n",
        "errno.h":"#include <errno.h>\n#ifndef EPROTO\n#define EPROTO 71\n#endif\n"
    }.items():
        (inc/name).write_text(value,encoding="ascii")
    # Forward declarations for the unused external Linux-only grants. No grant
    # implementation, emulated authority or platform data is linked.
    (out/"headers/mai2_n3").mkdir(parents=True)
    (out/"headers/mai2_n2").mkdir()
    (out/"headers/mai2_n2/n2_linux.h").write_text(
        "struct bee2_core_key {u64 lease,device,epoch,generation,c_handle;}; struct bee2_n2_descriptor;\n", encoding="ascii")
    source_dir = ROOT/"build/n3-observer/obs02" if reference else PEER
    source={f:b.sha(source_dir/f) for f in C_FILES}
    for f in C_FILES:
        (out/f).write_bytes((source_dir/f).read_bytes())
        need(source[f]==b.sha(out/f),"peer changed")
    if reference:
        need(source==joint.load(ROOT/"reports/J4/20261215-board/observer-peer-test-01.json")["peer"],
             "reference patch is limited to the reviewed C snapshot")
        patch=ROOT/"artifacts/local/J4/N3/obs1-ffd34c9d-review.patch"
        sp.run(["git","apply","--no-index","--whitespace=nowarn",str(patch)],cwd=out,check=True)
    calls=[]
    for page,events in zip(data["pages"],raw):
        for event in events:
            calls.append("{0x%08xu,0x%08xu}"%(event[2],event[4]))
    wrapper = r'''
#include <stdio.h>
#include "bee_board_private.h"
static const u32 pairs[19*97][2]={@VALUES@};
struct cursor {unsigned page, count, reads, delayed, time;};
static int send(void *ctx,u32 word){
    struct cursor *c=ctx;
    if(c->count>=97 || word!=pairs[c->page*97+c->count][0])return 1;
    c->count++; c->reads=0; return 0;
}
static int sample(void *ctx,u32 *p){
    struct cursor *c=ctx;
    if(!c->count){*p=pairs[c->page*97][1]&0xffe00000u;return 0;}
    unsigned i=c->page*97+c->count-1;
    if(c->delayed && c->count>1 && !c->reads)i--;
    c->reads++;
    *p=pairs[i][1]; return 0;
}
static u64 clock_sample(void *ctx){return ++((struct cursor*)ctx)->time;}
int main(void){
    if(bee3_board_get(NULL)!=NULL)return 1;
    for(unsigned i=0;i<19;++i){
        u32 first=pairs[i*97][0], seen=(first>>23)&1, nonce=(first>>8)&1;
        u8 buf[96];
        for(unsigned j=0;j<96;++j)buf[j]=(u8)pairs[i*97+1+j][1];
        struct bee3_obs1 v;
        if(bee3_obs1_decode(buf,0x4a340301u,i+1,&v) || v.serial!=i+1)return 2;
        for(unsigned delayed=0;delayed<2;++delayed){
            struct cursor c={i,0,0,delayed,0};
            const struct bee3_emio_transport io={.ctx=&c,.sample_hi32=sample,.write_lo32=send,.now_ns=clock_sample,.output_flags=0x0e000000u};
            int rc=bee3_obs1_capture(&io,seen,nonce,100000u,0x4a340301u,&v);
            if(!rc && (v.serial!=i+1 || c.count!=97))return 3;
            printf("%u %u %u %d %u\n",i+1,nonce,delayed,rc,c.count);
        }
    }
    return 0;
}
'''
    if reference:
        wrapper=wrapper.replace("0x4a340301u,&v);",
                "0x4a340301u,i+1,i==0?1u:(i%3==1?11u:i%3==2?19u:3u),&v);")
    elif "previous_serial" in (out/"bee_board_private.h").read_text():
        wrapper=wrapper.replace("seen,nonce,100000u","seen,nonce,i,i!=0,100000u")
    (out/"reader.c").write_text(wrapper.replace("@VALUES@",",\n".join(calls)),encoding="ascii")
    prog=out/"reader.exe"
    cmd=[str(joint.wire.link.HOST),"-std=c11","-Wall","-Wextra","-Werror","-I.","-Iheaders/mai2_n3",
         "reader.c","bee_board.c","-o",str(prog)]
    sp.run(cmd,cwd=out,check=True,timeout=60)
    text=sp.check_output([prog],cwd=out,text=True,timeout=15)
    (out/"capture.log").write_text(text,encoding="ascii")
    rows=[list(map(int,l.split())) for l in text.splitlines()]
    need(len(rows)==38,"incomplete C callback tests")
    return dict(peer=source,compiler=cmd,source_sha256=b.sha(Path(__file__)),trace=data["wire_sha256"],
                compiled={f:b.sha(out/f) for f in C_FILES}, review_patch_only=reference,
                review_patch_sha256=b.sha(patch) if reference else None,
                status="HOLD",deployable=False,hardware_executed=False,
                scope="Host C parser, no kernel calls. First page precedes admission. Old echo held one sample on byte transitions in delayed variant.",
                decoded=19,applied=len(rows),succeeded=sum(r[3]==0 for r in rows),
                rows_serial_nonce_delayed_rc_words=rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",default="n3-normal03")
    parser.add_argument("--id",required=True)
    parser.add_argument("--reference",action="store_true",help="test local proposal only; never modify peer")
    opt=parser.parse_args()
    need(all(re.fullmatch(r"[a-z0-9_-]+",s) for s in (opt.run,opt.id)),"run name")
    out=ROOT/"build/n3-observer"/opt.id
    need(out.resolve()==out and ROOT.drive=="D:", "private run")
    out.mkdir(parents=True)
    data,raw=trace(ROOT/"build/j2-verify"/opt.run)
    b.save(out/"pages.json",data)
    report=exercise(out,data,raw,opt.reference)
    b.save(out/"peer.json",report)
    print("OBS1 offline decode and reader",report["decoded"],report["succeeded"],"/",report["applied"],"HOLD")
    if report["succeeded"]!=report["applied"]:
        raise SystemExit(3)


if __name__=="__main__":
    main()
