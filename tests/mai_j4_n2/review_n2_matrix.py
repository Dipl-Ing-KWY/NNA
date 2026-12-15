#!/usr/bin/env python3
"""Independent read-only review of the public-API N2 matrix XSim run."""
from __future__ import annotations

import argparse
import hashlib
import json
import operator
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
REPORTS=ROOT/"build/n2-verify"
BASE_DIR=ROOT/"build/j2-verify"
BASE="514ffa3d3efc90121ead6d4def7b9abe111d1fcc"
CONTRACT="reports/J4/20261215-platform/hardware-contract.json"
CONTRACT_SHA="5dbfb7445087f05d02e9da8c99cbb8b560b7c26dab49b2476ec00f56aff77188"
SCHEMA_SHA="6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e"
N1_PAIR_SHA="4dd0eb1857c96a82d1fb2485815d2421cc4704ee2c98108a52b4c982bd3830c8"
LINK_INDEX_SHA="344f0fd162a0a8b0f6e9db1b4778388ea08d668ab8f146047ba929ebd6a7eca3"
LINK_HANDOFF_SHA="fc92d43e2b0499c7fc16fd672ad4ef340e7e34bf073e212f3a26637b0ac33052"
GOLDEN_INDEX_SHA="c39e19f24e45189651ae1ea38b9b0ad691950b9385b37eda12fa89301a4ed072"
ORDER=("ffn3","out","m17","one_mv","seam")
GENS={"ffn3":(1,),"out":(2,),"m17":(3,),"one_mv":(4,),"seam":(5,6)}

def sha(p:Path)->str: return hashlib.sha256(p.read_bytes()).hexdigest()
def need(ok:bool,msg:str):
    if not ok: raise RuntimeError(msg)
def load(p:Path): return json.loads(p.read_bytes())
def records(text:str,prefix:str):
    return [{k:int(v,0) for k,v in re.findall(r"(\w+)=((?:0x)?[0-9a-fA-F]+)",line)}
            for line in text.splitlines() if line.startswith(prefix+" ")]
def oracle(a:bytes,b:bytes,m:int,k:int,n:int,za:int)->bytes:
    need(len(a)==m*k and len(b)==k*n,"logical A/B byte length mismatch")
    cols=[memoryview(b[j::n]).cast("b").tolist() for j in range(n)]
    out=bytearray()
    for r in range(m):
        ar=[x-za for x in a[r*k:(r+1)*k]]
        for col in cols:
            value=sum(map(operator.mul,ar,col))
            need(-(1<<31)<=value<(1<<31),"INT32 overflow")
            out.extend(struct.pack("<i",value))
    return bytes(out)
def canonical(label:str,link:Path):
    if label in ("ffn3","out"):
        d=link/"build/link/handoff"/("ffn3" if label=="ffn3" else "")
        case=load(d/"case.json")
        expected="d602a20ed00eb196cb34288202508879ed63a520e863d32d73a9cddaf600651d" if label=="ffn3" else "531bea6b6bad94203a4ea22f0fdbf2e6ce6517aaec45696c1fa9448e79e57224"
        need(sha(d/"case.json")==expected,label+" handoff case hash mismatch")
        return case,*(d/n for n in ("A.bin","B.bin","C.bin"))
    index=ROOT/"contracts/mai_v2_j13/golden/index.json"
    need(sha(index)==GOLDEN_INDEX_SHA,"Golden index hash mismatch")
    case,=[c for c in load(index)["cases"] if c["id"]==label]
    src=ROOT/"contracts/mai_v2_j13"/case["tiles"][0]["path"].split("/t000")[0]
    return case,*(src/n for n in ("a.u8","b.i8","c.i32le"))
def physical_inputs(a:bytes,b:bytes,shape:dict,tile:dict):
    m,k,n,za=[shape[x] for x in ("m","k","n","za")]
    m0,k0,n0,tm,tk,tn=[tile[x] for x in ("m0","k0","n0","m","k","n")]
    # A rows padded to 8 bytes; Bpanel orders full 16-column panels, then K rows.
    ap=bytearray()
    astride=(tk+7)&~7
    for r in range(tm):
        row=a[(m0+r)*k+k0:(m0+r)*k+k0+tk]
        ap.extend(row); ap.extend(bytes(astride-tk))
    bp=bytearray()
    for j0 in range(0,(tn+15)//16*16,16):
        for kk in range(tk):
            for jj in range(16):
                col=n0+j0+jj
                bp.append(b[(k0+kk)*n+col] if col<n else 0)
    return bytes(ap),bytes(bp)
def physical_c_logical(mem:bytes,m:int,n:int)->bytes:
    stride=(4*n+7)&~7
    need(len(mem)==m*stride,"physical C byte count/row stride mismatch")
    return b"".join(mem[r*stride:r*stride+4*n] for r in range(m))
def hp_split_panel_bytes(length:int):
    counts=[0,0]; pos=0
    while pos<length:
        step=min(length-pos,512-(pos&511))
        lane=1-((pos//512)&1)
        counts[lane]+=step; pos+=step
    return counts

def main()->int:
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-root",type=Path,required=True)
    ap.add_argument("--bee",type=Path,default=ROOT.parent/"Bienenstock-J4-N2")
    ap.add_argument("--link",type=Path,default=ROOT.parent/"Bienenstock-J2-Link")
    ap.add_argument("--output",type=Path,default=REPORTS/"n2-independent-matrix.json")
    ns=ap.parse_args(); run=ns.run_root.resolve(); bee=ns.bee.resolve(); link=ns.link.resolve()
    need(run.parent==BASE_DIR.resolve(),"run root must be under build/j2-verify")
    head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    need(subprocess.run(["git","merge-base","--is-ancestor",BASE,head],cwd=ROOT,check=False).returncode==0,
         "current source is not descended from N2 baseline")
    contract=ROOT/CONTRACT
    need(sha(contract)==CONTRACT_SHA and load(contract).get("status")=="HOLD" and
         load(contract).get("deployable") is False and load(contract).get("approved_build_ids")==[],
         "N2 contract changed or no longer HOLD")
    need(sha(ROOT/"contracts/mai_v2_j13/schema.json")==SCHEMA_SHA,"frozen schema hash mismatch")
    need(sha(link/"docs/j2/link/workload.json")==LINK_INDEX_SHA and sha(link/"docs/j2/link/HANDOFF.md")==LINK_HANDOFF_SHA,
         "Bienenstock link inputs changed")
    need(sha(ROOT.parent/"NNA-J4-N1/reports/J4/20261215-normal/paired-manifest.json")==N1_PAIR_SHA,
         "sealed N1 manifest changed")
    meta=load(run/"inputs.json"); result=load(run/"result.json")
    need(result.get("status")=="PASS" and result.get("xsim_executed") is True and
         result.get("hardware_executed") is False and result.get("deployable") is False,
         "run result status/scope mismatch")
    need(meta.get("profile")=="N2 normal five-case sequence" and meta.get("deployable") is False and
         meta.get("xsim_executed") is False and meta.get("ack_policy")==
         "remove exactly the single stale/future ACK attempt from generated N1 copy; one correct ACK per generation" and
         meta.get("sequence")==["fence_open once","ffn3","out","m17","one_mv","seam K=2432+1"],
         "run inputs are not the required normal-only sequence")
    need(list(meta.get("cases",{}))==list(ORDER),"run input case order mismatch")
    for label in ORDER:
        need(meta["cases"][label]["files_sha256"]==result["cases"][label]["files_sha256"],label+" result input receipt changed")
    need(sha(run/"link.sv")==meta.get("generated_bench_sha256") and
         sha(run/"mai2-n2-matrix.exe")==meta.get("executable_sha256") and
         sha(ROOT/"pl/tb/integration/mai_n2_matrix.c")==meta.get("caller_sha256"),
         "run executable/bench/caller source binding mismatch")
    lock_path=ROOT/meta.get("worker_lock","")
    need(lock_path.is_file() and sha(lock_path)==meta.get("worker_lock_sha256"),"NNA worker lock changed/missing")
    lock=load(lock_path)
    need(lock.get("source_sha256")==meta.get("worker_source_sha256"),"worker lock source set differs from run input")
    for rel,digest in meta.get("worker_source_sha256",{}).items(): need(sha(bee/rel)==digest,"Bee source drift: "+rel)
    # Matrix output contains one tight INT32 publication, plus six physical DMA images.
    outputs={}; tiles_by_gen={}; whole={}
    for label in ORDER:
        case,a_path,b_path,c_path=canonical(label,link)
        cd=run/"cases"/label; shape=load(cd/"case.json")
        a,b,gold=(p.read_bytes() for p in (a_path,b_path,c_path))
        need([shape[x] for x in ("m","k","n","za")]==[case[x] for x in ("m","k","n","za")],label+" shape drift")
        need(oracle(a,b,*[shape[x] for x in ("m","k","n","za")])==gold,label+" canonical int64 oracle mismatch")
        need((cd/"A.bin").read_bytes()==a and (cd/"B.bin").read_bytes()==b and (cd/"C.bin").read_bytes()==gold,
             label+" run inputs differ from canonical files")
        for fname in ("A.bin","B.bin","C.bin","case.json","published.i32le"):
            recorded=meta["cases"][label]["files_sha256"].get(fname)
            if fname!="published.i32le": need(recorded==sha(cd/fname),label+" recorded file digest mismatch: "+fname)
        pub=(cd/"published.i32le").read_bytes()
        need(pub==gold,label+" logical published INT32 differs from independent oracle")
        tiles=shape["tiles"]; gens=GENS[label]; need(len(tiles)==len(gens),label+" tile count mismatch")
        tile_reports=[]; partial=[]
        for idx,(tile,gen) in enumerate(zip(tiles,gens)):
            command=list(map(int,(run/f"t{gen}.command").read_text(encoding="ascii").split()))
            need(command==[1,gen,1 if shape["op"]=="GEMM" else 2,tile["m"],tile["k"],tile["n"],shape["za"],int(gen==6),0],
                 f"{label}/gen{gen}: command differs from tile/generation contract")
            ap,bp=physical_inputs(a,b,shape,tile)
            amat=bytes.fromhex((run/f"t{gen}.a.mem").read_text(encoding="ascii"))
            bmat=bytes.fromhex((run/f"t{gen}.b.mem").read_text(encoding="ascii"))
            cmat=bytes.fromhex((run/f"t{gen}.c.mem").read_text(encoding="ascii"))
            need(amat==ap and bmat==bp,f"{label}/gen{gen}: packed A or Bpanel differs")
            terminal=list(map(int,(run/f"t{gen}.status").read_text(encoding="ascii").split()))
            need(len(terminal)==17 and terminal[:2]==terminal[-2:]==[1,gen] and
                 terminal[2:4]==[0,0x3f] and terminal[13:15]==[1,0],
                 f"{label}/gen{gen}: terminal tag/error/proof/state/IRQ mismatch")
            need(terminal[7]==terminal[8] and terminal[9]==terminal[10] and terminal[11]==terminal[12],
                 f"{label}/gen{gen}: issue/retire counts differ")
            b0,b2=hp_split_panel_bytes(len(bmat))
            need(terminal[4]==len(amat)+b0 and terminal[5]==b2 and terminal[6]==len(cmat),
                 f"{label}/gen{gen}: HP byte accounting differs from physical images")
            logical_tile=physical_c_logical(cmat,tile["m"],tile["n"])
            partial.append((tile,logical_tile)); tile_reports.append({"generation":gen,"terminal":terminal,
                "A_sha256":hashlib.sha256(amat).hexdigest(),"B_sha256":hashlib.sha256(bmat).hexdigest(),
                "C_padded_sha256":hashlib.sha256(cmat).hexdigest()})
            tiles_by_gen[gen]=tile; whole[gen]=cmat
        # Sum K tiles in private INT64 and compare to tight logical publication.
        if len(partial)==1: reconstructed=partial[0][1]
        else:
            m,k,n,za=[shape[x] for x in ("m","k","n","za")]
            sums=[0]*(m*n)
            for tile,blob in partial:
                vals=struct.unpack("<"+"i"*(m*n),blob)
                for i,v in enumerate(vals): sums[i]+=v
            need(all(-(1<<31)<=v<(1<<31) for v in sums),label+" final INT32 overflow")
            reconstructed=b"".join(struct.pack("<i",v) for v in sums)
        need(reconstructed==gold,label+" physical tile output does not reduce to canonical C")
        outputs[label]={"shape_za":[shape[x] for x in ("m","k","n","za")],"published_sha256":sha(cd/"published.i32le"),"generations":tile_reports}
    need(list(sorted(tiles_by_gen))==list(range(1,7)),"physical generations not exactly 1..6")
    xlog=(run/"xsim.log").read_text(encoding="utf-8",errors="replace")
    dlog=(run/"driver.log").read_text(encoding="utf-8",errors="replace")
    need("N2_MATRIX_PASS logical=5 physical=6 generations=1..6 same_lease=1 op8=1 correct_ACKs=6 final_close=1 fallback=0" in dlog,
         "public API summary missing/mismatched")
    need(len(re.findall(r"^N2_ACK_COMMIT generation=(\d+) count=(\d+)$",xlog,re.M))==6 and
         re.findall(r"^N2_ACK_COMMIT generation=(\d+) count=(\d+)$",xlog,re.M)==[(str(i),str(i)) for i in range(1,7)] and
         xlog.count("N2_ACK_COUNT total=6 generations=1..6")==1 and xlog.count("BEE2_RTL_COMPLETE tiles=6")==1 and "$finish called" in xlog,
         "RTL ACK or orderly close record mismatch")
    ident=re.findall(r"^N1_IDENTITY pre_write=1 .*?build_id=([0-9a-fA-F]+)\s+negative_reads=(\d+)$",xlog,re.M)
    need(ident==[("4a340101","0")],"must check N2 identity once before first write")
    emio=records(xlog,"J3_EMIO"); need([(r.get("op"),r.get("ep"),r.get("gen")) for r in emio]==[(8,1,0)]+[(9,1,i) for i in range(1,7)],"EMIO arm/consume sequence mismatch")
    links=records(xlog,"J2_LINK"); wires=records(xlog,"J2_WIRE")
    need([r.get("gen") for r in links]==list(range(1,7)) and [r.get("gen") for r in wires]==list(range(1,7)),"six physical links not recorded")
    for r in links:
        need(r["ar"]<r["r"]<r["vis"]<r["irq"]<r["ack"]<r["end"] and r["aw"]<r["b"]<r["vis"],
             f"gen {r['gen']}: visibility/IRQ/ACK order invalid")
    for r in wires: need(all(r[k]>0 for k in ("ar0","ar2","r0","r2","aw","w","b")),f"gen {r['gen']}: HP traffic missing")
    report={"status":"PASS_N2_MATRIX_INDEPENDENT_XSIM_EVIDENCE","baseline":BASE,"head":head,"run_root":str(run),
            "run_inputs_sha256":sha(run/"inputs.json"),"runner_result_sha256":sha(run/"result.json"),"cases":outputs,
            "ack_count":6,"generations":6,"limitations":["XSim models PS, DDR, IRQ, cache and file transport; no actual Linux UAPI provider or board DMA exercised.",
            "No physical GP0 timeout proof, CPU-visible DDR/cache measurement, independent clock monitor, or HP2 reset containment (#27) evidence."]}
    out=ns.output.resolve(); need(out.is_relative_to(REPORTS.resolve()),"report must stay under build/n2-verify")
    REPORTS.mkdir(parents=True,exist_ok=True)
    if out.exists(): need(load(out)==report,"existing independent report differs; refusing overwrite"); print("REPLAY_MATCH")
    else: out.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n"); print(report["status"])
    print(out); return 0
if __name__=="__main__":
    try: raise SystemExit(main())
    except Exception as exc: print("N2_MATRIX_REVIEW_FAIL: "+str(exc),file=sys.stderr); raise SystemExit(1)
