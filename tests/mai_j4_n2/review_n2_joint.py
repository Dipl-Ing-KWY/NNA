#!/usr/bin/env python3
"""Independent read-only review of the single-session N2 worker+wire run."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

ROOT=Path(__file__).resolve().parents[2]
RUNS=ROOT/"build/j2-verify"
REPORTS=ROOT/"build/n2-verify"
MATRIX=RUNS/"n2-matrix02"
CONTRACT_SHA="5dbfb7445087f05d02e9da8c99cbb8b560b7c26dab49b2476ec00f56aff77188"
SCHEMA_SHA="6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e"
ACK_KEY=0x41434b32
FLAGS=0x08000000|0x04000000|0x02000000
ORDER=("ffn3","out","m17","one_mv","seam")
GENS={"ffn3":(1,),"out":(2,),"m17":(3,),"one_mv":(4,),"seam":(5,6)}

def sha(p:Path)->str: return hashlib.sha256(p.read_bytes()).hexdigest()
def need(ok:bool,msg:str):
    if not ok: raise RuntimeError(msg)
def load(p:Path): return json.loads(p.read_bytes())
def txrows(text:str):
    out=[]
    for line in text.splitlines():
        m=re.fullmatch(r"TX (\d+) (\d+) (\d+) ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8})",line)
        if m:
            s,p,c,a,b,r=m.groups(); out.append((int(s),int(p),int(c),int(a,16),int(b,16),int(r,16)))
    return out
def recs(text:str,prefix:str):
    out=[]
    for line in text.splitlines():
        if line.startswith(prefix+" "):
            out.append({k:int(v,0) for k,v in re.findall(r"(\w+)=((?:0x)?[0-9a-fA-F]+)",line)})
    return out
def oracle(a:bytes,b:bytes,m:int,k:int,n:int,za:int)->bytes:
    cols=[memoryview(b[j::n]).cast("b").tolist() for j in range(n)]
    out=bytearray()
    for i in range(m):
        ar=[v-za for v in a[i*k:(i+1)*k]]
        for col in cols:
            v=sum(x*y for x,y in zip(ar,col))
            need(-(1<<31)<=v<(1<<31),"INT32 overflow")
            out.extend(struct.pack("<i",v))
    return bytes(out)
def logical_c(blob:bytes,m:int,n:int)->bytes:
    stride=(4*n+7)&~7
    need(len(blob)==m*stride,"physical C stride/length mismatch")
    return b"".join(blob[r*stride:r*stride+4*n] for r in range(m))
def expected_frames():
    out=[]
    def bundle(epoch,gen,op):
        for j in range(8): out.append((j,((epoch if j<4 else gen)>>(16*(j&3)))&0xffff))
        out.append((op,0))
    bundle(1,0,8)
    for gen in range(1,7): bundle(1,gen,9)
    return out

def main()->int:
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-root",type=Path,required=True)
    ap.add_argument("--matrix",type=Path,default=MATRIX)
    ap.add_argument("--output",type=Path,default=REPORTS/"joint01-independent.json")
    ns=ap.parse_args(); run=ns.run_root.resolve(); matrix=ns.matrix.resolve()
    need(run.parent==RUNS.resolve() and matrix==MATRIX.resolve(),"joint/matrix root mismatch")
    for p,d in ((ROOT/"reports/J4/20261215-platform/hardware-contract.json",CONTRACT_SHA),
                (ROOT/"contracts/mai_v2_j13/schema.json",SCHEMA_SHA)):
        need(sha(p)==d,"frozen N2 input changed: "+str(p))
    matrixres=load(matrix/"result.json")
    need(matrixres.get("status")=="PASS" and "N2_MATRIX_PASS logical=5 physical=6 generations=1..6 same_lease=1 op8=1 correct_ACKs=6 final_close=1 fallback=0" in (matrix/"driver.log").read_text(encoding="utf-8"),
         "independently reviewed matrix reference is not complete/pass")
    schema=load(ROOT/"contracts/mai_v2_j13/schema.json"); c=schema["constants"]
    regs={x["name"]:int(x["offset"]) for x in schema["registers"]}
    need(int(c["ACK_KEY"])==ACK_KEY and [regs[n] for n in ("SUBMIT","ACK_EPOCH_LO","ACK_EPOCH_HI","ACK_GEN_LO","ACK_GEN_HI","ACK_COMMIT")] ==
         [0xb8,0xa4,0xa8,0xac,0xb0,0xb4],"register/ACK constants mismatch frozen schema")
    plane=run/"plane"; meta=load(plane/"inputs.json"); result=load(run/"result.json")
    need(plane.is_dir() and meta.get("deployable") is False and meta.get("hardware_executed") is False and
         result.get("status")=="PASS_N2_JOINT_XSIM_ONLY" and result.get("deployable") is False and
         result.get("hardware_executed") is False,
         "joint run missing plane artifacts or claims deployability/hardware")
    need(meta.get("sources",{}).get("prior_session")=="9da748b408a8586f666dc16b2798f380e9157b26eb2a8b6eacbb3fba9affe870" and
         meta.get("epoch")==1 and meta.get("first_gen")==1 and meta.get("last_gen")==6 and
         meta.get("preloaded_commands")==0 and meta.get("preloaded_returns")==0,
         "joint run session, generation or anti-replay binding mismatch")
    need(result.get("prior_session")==meta["sources"]["prior_session"] and result.get("logical")==5 and result.get("physical")==6 and
         result.get("elements")==12611 and result.get("real_fallbacks") is None,
         "joint receipt scope/logical count mismatch")
    n2dir=ROOT/"reports/J4/20261215-platform"
    session=n2dir/"session-manifest.json"
    need(sha(session)==meta["sources"]["prior_session"],"prior joint session manifest digest mismatch")
    receipt=load(session)
    wire_inputs=load(RUNS/"n2-wire02/inputs.json")
    need(receipt.get("status")=="HOLD" and receipt.get("n2_wire_software")==meta["sources"]["wire"]["bee"] and
         meta["sources"]["wire"]==wire_inputs["sources"],"prior wire session/source pins changed")
    need(sha(ROOT/"pl/tb/integration/mai_n2_joint_io.h")==meta["sources"]["io"] and
         sha(ROOT/"scripts/verification/run_mai_n2_joint.py")==meta["sources"]["runner"] and
         sha(ROOT/"pl/tb/integration/mai_n2_matrix.c")==meta["sources"]["caller"] and
         sha(ROOT/"scripts/verification/run_mai_n2_matrix.py")==meta["sources"]["worker_entry"],
         "joint source snapshots changed")
    for rel,digest in meta["sources"]["wire"]["nna"].items():
        need(sha(ROOT/rel)==digest,"NNA wire dependency drift: "+rel)
    bee=ROOT.parent/"Bienenstock-J4-N2"
    for rel,digest in meta["sources"]["wire"]["bee"].items():
        need(sha(bee/rel)==digest,"Bee wire dependency drift: "+rel)
    prep=load(run/"inputs.json")
    need(sha(run/"inputs.json")==meta["worker_inputs"] and prep.get("worker_lock_sha256"),
         "public API prepare input changed/missing")
    for label,record in prep.get("cases",{}).items():
        cd=run/"cases"/label
        for fname,digest in record.get("files_sha256",{}).items():
            need(sha(cd/fname)==digest,f"worker prepared input hash mismatch: {label}/{fname}")
    for name,digest in meta.get("generated",{}).items():
        candidates=list(plane.rglob(name))
        need(len(candidates)==1 and sha(candidates[0])==digest,"generated joint source/binary hash mismatch: "+name)
    # Files in plane must be fresh artifacts from this run, not links to older
    # runs; the matrix input vectors are allowed to be identical by design.
    matrix_time=(matrix/"result.json").stat().st_mtime_ns
    fresh=[plane/f"t{i}.{s}" for i in range(1,7) for s in ("go","command","a.mem","b.mem","c.mem","status","done")]
    for p in fresh:
        need(p.is_file() and p.stat().st_mtime_ns>matrix_time,f"missing/stale joint artifact: {p.name}")
    worker=(plane/"worker.log").read_text(encoding="utf-8",errors="replace")
    need("N2_MATRIX_PASS logical=5 physical=6 generations=1..6 same_lease=1 op8=1 correct_ACKs=6 final_close=1 fallback=0" in worker,
         "worker did not publish five jobs / six generations without fallback")
    # Check every public input and publication against the frozen independent
    # run and a fresh INT64 arithmetic pass.
    outputs={}
    for label in ORDER:
        cd=run/"cases"/label; mcd=matrix/"cases"/label
        case=load(cd/"case.json"); m,k,n,za=[int(case[x]) for x in ("m","k","n","za")]
        for f in ("A.bin","B.bin","C.bin","case.json"):
            need((cd/f).read_bytes()==(mcd/f).read_bytes(),f"{label}: joint public input not bound to independent matrix input")
        a=(cd/"A.bin").read_bytes(); b=(cd/"B.bin").read_bytes(); golden=(cd/"C.bin").read_bytes()
        need(oracle(a,b,m,k,n,za)==golden and (cd/"published.i32le").read_bytes()==golden,
             f"{label}: joint logical publication differs from independent INT64 oracle")
        need(result.get("published",{}).get(label)==sha(cd/"published.i32le"),
             f"{label}: joint receipt does not bind published result")
        gens=GENS[label]; need(len(case["tiles"])==len(gens),label+" physical tiling count")
        logical_parts=[]; subreports=[]
        for tile,gen in zip(case["tiles"],gens):
            stem=plane/f"t{gen}"
            cmd=list(map(int,(stem.with_suffix(".command")).read_text(encoding="ascii").split()))
            need(cmd==list(map(int,(matrix/f"t{gen}.command").read_text(encoding="ascii").split())),
                 f"{label}/gen{gen}: public API physical descriptor differs")
            for role in ("a.mem","b.mem","c.mem"):
                need((stem.with_suffix("."+role)).read_bytes()==(matrix/f"t{gen}.{role}").read_bytes(),
                     f"{label}/gen{gen}: fresh plane {role} differs from independently reviewed API job")
            status=list(map(int,stem.with_suffix(".status").read_text(encoding="ascii").split()))
            mstatus=list(map(int,(matrix/f"t{gen}.status").read_text(encoding="ascii").split()))
            need(status==mstatus and len(status)==17 and status[:2]==status[-2:]==[1,gen] and
                 status[2:4]==[0,int(c["SUCCESS_MASK"])] and status[13:15]==[1,0],
                 f"{label}/gen{gen}: live joint T snapshot does not match exact key/proof/status")
            phys=bytes.fromhex((stem.with_suffix(".c.mem")).read_text(encoding="ascii"))
            part=logical_c(phys,tile["m"],tile["n"]); logical_parts.append((tile,part))
            subreports.append({"generation":gen,"terminal":status,"c_padded_sha256":sha(stem.with_suffix(".c.mem"))})
        if len(logical_parts)==1: reduced=logical_parts[0][1]
        else:
            sums=[0]*(m*n)
            for tile,blob in logical_parts:
                values=struct.unpack("<"+"i"*(m*n),blob)
                for i,v in enumerate(values): sums[i]+=v
            need(all(-(1<<31)<=v<(1<<31) for v in sums),label+" final INT32 overflow")
            reduced=b"".join(struct.pack("<i",v) for v in sums)
        need(reduced==golden,label+" joint physical C reduction mismatch")
        outputs[label]={"shape_za":[m,k,n,za],"publication_sha256":sha(cd/"published.i32le"),"physical":subreports}

    wlog=(plane/"wire.log").read_text(encoding="ascii")
    console=(plane/"xsim-console.log").read_text(encoding="utf-8",errors="replace")
    need(wlog.count("N2_WIRE_C_OK")==1 and "$finish called" in console and
         not re.search(r"(?im)^\s*(fatal|error):",console),"wire lane did not finish normally")
    tx=txrows(wlog); need([r[0] for r in tx]==list(range(1,len(tx)+1)),"joint TX serial gaps/duplicates")
    frames=[r for r in tx if r[2]==3]; groups=expected_frames()
    need(len(frames)==len(groups)*2,"joint EMIO frame count mismatch")
    seen=0
    for i,(op,payload) in enumerate(groups):
        pair=frames[i*2:i*2+2]
        expect=[0xa0000000|FLAGS|((seen^edge)<<23)|(op<<19)|payload for edge in (0,1)]
        need([r[3] for r in pair]==expect,f"joint EMIO frame {i} input mismatch")
        for r in pair:
            need(((r[5]>>17)&15)==op and (r[5]&0xffff)==payload and ((r[5]>>31)&1)==((r[3]>>23)&1),
                 f"joint EMIO frame {i} capture mismatch")
        seen^=1
    wires=[]
    for line in wlog.splitlines():
        if line.startswith("WIRE "):
            vals=[int(x) for x in line.split()[1:]]; need(len(vals)==13,"malformed wire report"); wires.append(vals)
    need(len(wires)==6,"joint wire generations not six")
    for gen,row in enumerate(wires,1):
        tile,epoch,tag,*vals=row
        need((tile,epoch,tag)==(gen,1,gen),f"joint key not epoch=1 generation={gen}")
        rd0,rd2,wr,r0i,r0r,r2i,r2r,wi,wr_ret,proof=vals
        need(rd0>0 and rd2>0 and wr>0 and r0i==r0r and r2i==r2r and wi==wr_ret and proof==int(c["SUCCESS_MASK"]),
             f"joint generation {gen}: retired counts/proof invalid")
        need((plane/f"t{gen}.c.mem").read_bytes()==(matrix/f"t{gen}.c.mem").read_bytes(),
             f"joint generation {gen}: wire C differs from same-generation API output")
        st=list(map(int,(plane/f"t{gen}.status").read_text(encoding="ascii").split()))
        expected=[1,gen,0,proof,rd0,rd2,wr,r0i,r0r,r2i,r2r,wi,wr_ret,1,0,1,gen]
        need(st==expected,f"joint generation {gen}: trusted status is not the observed terminal plus post-ACK state")
    commit=regs["ACK_COMMIT"]; key=ACK_KEY
    ack=[r for r in tx if r[2]==2 and r[3]==commit]
    need(len(ack)==6 and [r[1] for r in ack]==list(range(1,7)) and all(r[4]==key for r in ack),
         "joint actual MMIO must commit exactly one correctly keyed ACK per generation")
    for gen in range(1,7):
        phase=[r for r in tx if r[1]==gen]; ai=next(i for i,r in enumerate(phase) if r[2]==2 and r[3]==commit)
        ack_writes=[(r[3],r[4]) for r in phase[:ai+1] if r[2]==2]
        g=gen
        need(ack_writes[-5:]==[(regs["ACK_EPOCH_LO"],1),(regs["ACK_EPOCH_HI"],0),
                               (regs["ACK_GEN_LO"],g),(regs["ACK_GEN_HI"],0),(commit,key)],
             f"joint generation {gen}: ACK tag words/commit mismatch")
        pre=[r for r in phase[:ai] if r[2]==1]; post=[r for r in phase[ai+1:] if r[2]==1]
        need(any(r[3]==regs["T_VALID"] and r[5]==1 for r in pre) and
             any(r[3]==regs["T_VALID"] and r[5]==0 for r in post),
             f"joint generation {gen}: T_VALID not read before and after ACK")
        need(any(r[3]==regs["HWM_LO"] and r[5]==g for r in post) and
             any(r[3]==regs["HWM_HI"] and r[5]==0 for r in post),
             f"joint generation {gen}: post-ACK HWM readback mismatch")
        terminal=wires[gen-1]
        _,ep,tag,rd0,rd2,wr,r0i,r0r,r2i,r2r,wi,wr_ret,proof=terminal
        def all_reads(rows,addr,value):
            found=[r[5] for r in rows if r[2]==1 and r[3]==addr]
            need(found and all(v==value for v in found),
                 f"joint gen {gen}: register 0x{addr:03x} expected 0x{value:x}, got {found}")
        treads=(("T_ERROR",0),("T_PROOF",int(c["SUCCESS_MASK"])),("T_RD0_BYTES",rd0),
                ("T_RD2_BYTES",rd2),("T_WR_BYTES",wr),("T_RD0_ISSUED",r0i),
                ("T_RD0_RETIRED",r0r),("T_RD2_ISSUED",r2i),("T_RD2_RETIRED",r2r),
                ("T_WR_ISSUED",wi),("T_WR_RETIRED",wr_ret))
        for name,value in (("T_EPOCH_LO",1),("T_EPOCH_HI",0),("T_GEN_LO",gen),("T_GEN_HI",0),*treads):
            all_reads(pre,regs[name],value)
        submits=[i for i,r in enumerate(phase[:ai]) if r[2]==2 and r[3]==regs["SUBMIT"]]
        need(len(submits)==1 and phase[submits[0]][4]==int(c["SUBMIT_KEY"]),
             f"joint gen {gen}: no exact single SUBMIT")
        si=submits[0]
        prev=gen-1
        before=[r for r in phase[:si] if r[2]==1]
        after=[r for r in phase[si+1:ai] if r[2]==1]
        need(any(r[3]==regs["HWM_LO"] and r[5]==prev for r in before) and
             any(r[3]==regs["HWM_HI"] and r[5]==0 for r in before),
             f"joint gen {gen}: floor/HWM before submit mismatch")
        all_reads(after,regs["HWM_LO"],gen); all_reads(after,regs["HWM_HI"],0)
        release_i=next((i for i,r in enumerate(phase) if r[2]==8),None)
        need(release_i is not None and release_i>ai,"release did not follow ACK")
        readback=phase[release_i+1:release_i+9]
        addrs=[regs[n] for n in ("T_VALID","STATE","IRQ_LEVEL","CONTROL_RC","EPOCH_HI","EPOCH_LO","HWM_LO","HWM_HI")]
        vals=[0,int(c["STATE_READY"]),0,0,0,1,gen,0]
        need(len(readback)==8 and all(r[2]==1 for r in readback) and
             [r[3] for r in readback]==addrs and [r[5] for r in readback]==vals,
             f"joint gen {gen}: post-release register readback order/state/HWM mismatch")
    need(re.search(r"N2_WIRE_SV_OK requests=\d+ submits=6 starts=6 irqs=6 acks=6",console) is not None,
         "joint RTL did not show six submits/starts/IRQs/ACKs")
    # File chronology proves the worker consumes each retired tile before it
    # asks the public API for the next physical command.
    for gen in range(1,6):
        need((plane/f"t{gen}.done").stat().st_mtime_ns <= (plane/f"t{gen+1}.command").stat().st_mtime_ns,
             f"generation {gen+1} command predates previous generation's done marker")
    handoffs=re.findall(r"^handoff gen=(\d+) bytes=(\d+) confirmed=1$",worker,re.M)
    need(handoffs and [int(x[0]) for x in handoffs]==list(range(1,7)),"E1 handoff confirmations are not six ordered generations")
    release=[r for r in tx if r[2]==8]
    need(len(release)==6 and [r[1] for r in release]==list(range(1,7)),"release/consume handoff missing or reordered")
    need(not re.search(r"N2_FALLBACK|FAULT_INJECT|fault_mode\s*=\s*[1-9]",worker+wlog+console),"unexpected fault/fallback")
    report={"status":"PASS_N2_JOINT_INDEPENDENT_XSIM_EVIDENCE","run_root":str(run),
            "input_sha256":sha(plane/"inputs.json"),"worker_log_sha256":sha(plane/"worker.log"),
            "plane_wire_log_sha256":sha(plane/"wire.log"),"plane_console_sha256":sha(plane/"xsim-console.log"),
            "tx_count":len(tx),"emio_frame_count":len(groups),"ack_count":len(ack),"cases":outputs,
            "limitations":["All execution is XSim with simulated PS, mailbox, EMIO and DDR; no board/Linux/cache/physical IRQ run.",
            "Does not establish GP0 bounded access, hardware CPU visibility, independent clock monitor, or HP2 reset containment (#27)."]}
    out=ns.output.resolve(); need(out.is_relative_to(REPORTS.resolve()),"report must stay under build/n2-verify")
    REPORTS.mkdir(parents=True,exist_ok=True)
    if out.exists(): need(load(out)==report,"existing independent report differs; refusing overwrite"); print("REPLAY_MATCH")
    else: out.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n"); print(report["status"])
    print(out); return 0
if __name__=="__main__":
    try: raise SystemExit(main())
    except Exception as exc: print("N2_JOINT_REVIEW_FAIL: "+str(exc),file=sys.stderr); raise SystemExit(1)
