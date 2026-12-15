#!/usr/bin/env python3
"""Independent, read-only review of a completed N2 C-wire/XSim run."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "build/n2-verify"
BASE = ROOT / "build/j2-verify"
CONTRACT_SHA = "5dbfb7445087f05d02e9da8c99cbb8b560b7c26dab49b2476ec00f56aff77188"
SCHEMA_SHA = "6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e"
N1_PAIR_SHA = "4dd0eb1857c96a82d1fb2485815d2421cc4704ee2c98108a52b4c982bd3830c8"
FLAGS = 0x08000000 | 0x04000000 | 0x02000000
ACK_REG = 0xB4
ACK_KEY = 0x41434B32


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def need(condition: bool, why: str) -> None:
    if not condition:
        raise RuntimeError(why)


def load(p: Path):
    return json.loads(p.read_bytes())


def parse_tx(text: str):
    rows=[]
    for line in text.splitlines():
        m=re.fullmatch(r"TX (\d+) (\d+) (\d+) ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8})",line)
        if m:
            serial,phase,code,a,b,reply=m.groups()
            rows.append((int(serial),int(phase),int(code),int(a,16),int(b,16),int(reply,16)))
    return rows


def frame_bundle(op: int, value: int, seen0: int):
    # C pack: 0xa0000000 | auth/HP0/HP2 | seen<<23 | op<<19 | u16 payload.
    return [0xA0000000|FLAGS|((seen0^edge)<<23)|(op<<19)|value for edge in (0,1)]


def expected_frames():
    out=[]
    def bundle(epoch: int, gen: int, op: int):
        for j in range(8):
            out.append((j, ((epoch if j<4 else gen) >> (16*(j&3))) & 0xffff))
        out.append((op,0))
    bundle(0x100000001,0xfffffffd,8)
    for gen in range(0xfffffffe,0x100000004):
        bundle(0x100000001,gen,9)
    return out


def main() -> int:
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-root",type=Path,required=True)
    ap.add_argument("--matrix",type=Path,required=True)
    ap.add_argument("--output",type=Path,default=REPORTS/"n2-independent-wire.json")
    ns=ap.parse_args()
    run=ns.run_root.resolve(); matrix=ns.matrix.resolve()
    need(run.parent==BASE.resolve() and matrix.parent==BASE.resolve(),"runs must be under build/j2-verify")
    mres=load(matrix/"result.json")
    need(mres.get("status")=="PASS" and mres.get("xsim_executed") is True and
         mres.get("hardware_executed") is False,"matrix run is not a completed passing run")
    mdlog=(matrix/"driver.log").read_text(encoding="utf-8",errors="replace")
    need("N2_MATRIX_PASS logical=5 physical=6 generations=1..6 same_lease=1 op8=1 correct_ACKs=6 final_close=1 fallback=0" in mdlog,
         "matrix driver does not prove all five publications without fallback")
    schema=json.loads((ROOT/"contracts/mai_v2_j13/schema.json").read_bytes())
    success_mask=int(schema["constants"]["SUCCESS_MASK"])
    reg={r["name"]:int(r["offset"]) for r in schema["registers"]}
    need(int(schema["constants"]["ACK_KEY"])==ACK_KEY and
         [reg[n] for n in ("SUBMIT","ACK_EPOCH_LO","ACK_EPOCH_HI","ACK_GEN_LO","ACK_GEN_HI","ACK_COMMIT")] ==
         [0xb8,0xa4,0xa8,0xac,0xb0,0xb4] and
         [reg[n] for n in ("ACK_EPOCH_LO","ACK_EPOCH_HI","ACK_GEN_LO","ACK_GEN_HI","ACK_COMMIT")] ==
         [0xa4,0xa8,0xac,0xb0,0xb4] and
         [reg[n] for n in ("T_EPOCH_LO","T_EPOCH_HI","T_GEN_LO","T_GEN_HI","T_ERROR","T_PROOF","T_VALID")] ==
         [0x100,0x104,0x108,0x10c,0x110,0x114,0x13c],
         "hard-coded independent check constants disagree with frozen schema")
    n1=ROOT.parent/"NNA-J4-N1/reports/J4/20261215-normal/paired-manifest.json"
    need(sha(n1)==N1_PAIR_SHA,"N1 sealed paired manifest changed")
    inputs=load(run/"inputs.json"); result=load(run/"result.json")
    need(inputs.get("sources",{}).get("nna",{}).get("reports/J4/20261215-platform/hardware-contract.json")==CONTRACT_SHA,
         "wire run N2 contract binding mismatch")
    need(inputs.get("deployable") is False and inputs.get("board_tested") is False and
         result.get("status")=="PASS_WIRE_XSIM_ONLY" and result.get("deployable") is False and
         result.get("board_tested") is False and result.get("ready_for_live_mmio") is False,
         "wire run scope/safety state mismatch")
    need(result.get("matrix")==matrix.as_posix(),"wire run does not name this matrix run")

    # Bind the actual copied transport files to the matrix's six physical inputs.
    transport=load(run/"transport.json")
    names=[f"t{i}.{s}" for i in range(1,7) for s in ("command","a.mem","b.mem")]
    for name in names:
        digest=transport.get(name)
        need(isinstance(digest,str) and sha(run/name)==digest==sha(matrix/name),f"transport copy differs: {name}")
    for i in range(1,7):
        c=run/f"t{i}.c.mem"; mc=matrix/f"t{i}.c.mem"
        need(c.is_file() and mc.is_file() and c.read_bytes()==mc.read_bytes(),f"generation {i}: wire C differs from matrix C")

    log=(run/"wire.log").read_text(encoding="ascii")
    console=(run/"xsim-console.log").read_text(encoding="utf-8",errors="replace")
    need(log.count("N2_WIRE_C_OK")==1 and "$finish called" in console and
         not re.search(r"(?im)^\s*(fatal|error):",console),"wire simulation did not finish cleanly")
    tx=parse_tx(log)
    need(tx and [r[0] for r in tx]==list(range(1,len(tx)+1)),"TX serials missing or duplicated")
    wire_rows=[]
    for line in log.splitlines():
        if line.startswith("WIRE "):
            vals=[int(x) for x in line.split()[1:]]
            need(len(vals)==13,"malformed WIRE record")
            wire_rows.append(vals)
    need(len(wire_rows)==6,"must have six per-generation retirement records")
    for i,row in enumerate(wire_rows,1):
        tile,epoch,gen,*counts=row
        need((tile,epoch,gen)==(i,0x100000001,0xfffffffd+i),f"generation {i}: 64-bit key/carry mismatch")
        rd0,rd2,wr,rd0i,rd0r,rd2i,rd2r,wri,wrr,proof=counts
        need(rd0>0 and rd2>0 and wr>0 and rd0i==rd0r and rd2i==rd2r and wri==wrr and proof==success_mask,
             f"generation {i}: terminal DMA/retirement record mismatch")
        need(wr==len((run/f"t{i}.c.mem").read_text(encoding="ascii").splitlines()),
             f"generation {i}: terminal output byte count differs from readback")

    # The raw wire driver must send one neutral initialization, one op8 arm
    # bundle and six op9 consume bundles, each frame double-sampled with a
    # toggling seen bit and fixed authorization/HP flags.
    frames=[r for r in tx if r[2]==3]
    groups=expected_frames()
    need(len(frames)==len(groups)*2,f"EMIO frame transaction count {len(frames)}")
    seen=0
    for g,(op,payload) in enumerate(groups):
        pair=frames[g*2:g*2+2]
        words=[r[3] for r in pair]
        expected=[0xA0000000|FLAGS|((seen^edge)<<23)|(op<<19)|payload for edge in (0,1)]
        need(words==expected,f"EMIO frame {g}: op/payload/flags/seen mismatch")
        # Returned packed input carries captured opcode/payload in the documented bits.
        for r in pair:
            decoded=r[5]
            need(((decoded>>17)&0xf)==op and (decoded&0xffff)==payload and ((decoded>>31)&1)==((r[3]>>23)&1),
                 f"EMIO frame {g}: echo did not preserve captured op/payload")
        seen^=1
    ack_writes=[r for r in tx if r[2]==2 and r[3]==ACK_REG]
    need(len(ack_writes)==6 and [r[4] for r in ack_writes]==[ACK_KEY]*6,
         "must issue exactly one correctly keyed ACK for each generation")
    # Readback of T_VALID happens before ACK; status helper reads terminal fields
    # only after IRQ masking, then ACK is followed by control/HWM readback.
    # Verify per-generation ACK ordering via the C transaction phases.
    phases=[r[1] for r in ack_writes]
    need(phases==list(range(1,7)),"ACK phase/generation mismatch")
    # Read the actual MMIO transcript around each ACK, including the stable T
    # snapshot key, success proof and high-word carry. T_VALID must be read as
    # 1 before ACK and 0 after it; the committed HWM is read back afterward.
    for gen in range(1,7):
        phase=[r for r in tx if r[1]==gen]
        acks=[i for i,r in enumerate(phase) if r[2]==2 and r[3]==ACK_REG]
        need(len(acks)==1,"phase %d duplicate/missing ACK commit"%gen)
        ai=acks[0]
        submits=[i for i,r in enumerate(phase[:ai]) if r[2]==2 and r[3]==reg["SUBMIT"]]
        need(len(submits)==1 and phase[submits[0]][4]==int(schema["constants"]["SUBMIT_KEY"]),
             f"gen {gen}: exact single submission key missing")
        si=submits[0]
        pre=[r for r in phase[:ai] if r[2]==1]
        post=[r for r in phase[ai+1:] if r[2]==1]
        need(any(r[3]==0x13c and r[5]==1 for r in pre),f"gen {gen}: T_VALID not observed before ACK")
        need(any(r[3]==0x13c and r[5]==0 for r in post),f"gen {gen}: T_VALID retirement not read after ACK")
        gen64=0xfffffffd+gen
        def all_reads(rows,addr,value):
            vals=[r[5] for r in rows if r[2]==1 and r[3]==addr]
            need(vals and all(v==value for v in vals),f"gen {gen}: terminal read 0x{addr:03x} expected 0x{value:x}, got {vals}")
        term=list(map(int,(matrix/f"t{gen}.status").read_text(encoding="ascii").split()))
        treads=((0x110,term[2]),(0x114,success_mask),(0x118,term[4]),(0x11c,term[5]),
                (0x120,term[6]),(0x124,term[7]),(0x128,term[8]),(0x12c,term[9]),
                (0x130,term[10]),(0x134,term[11]),(0x138,term[12]))
        for addr,value in ((reg["T_EPOCH_LO"],1),(reg["T_EPOCH_HI"],1),
                           (reg["T_GEN_LO"],gen64&0xffffffff),(reg["T_GEN_HI"],gen64>>32),*treads):
            all_reads(pre,addr,value)
        # All four tag words are explicitly written before the sole commit.
        write_words=[(r[3],r[4]) for r in phase[:ai+1] if r[2]==2]
        need(write_words[-5:]==[(0xa4,1),(0xa8,1),(0xac,gen64&0xffffffff),(0xb0,gen64>>32),(ACK_REG,ACK_KEY)],
             f"gen {gen}: ACK tag words/commit are not exact and contiguous")
        # Both halves are checked before ACK and HWM high-word is read again
        # after ACK, including the 0xffffffff -> 0x100000000 transition.
        before_submit=[r for r in phase[:si] if r[2]==1]
        after_submit=[r for r in phase[si+1:ai] if r[2]==1]
        prev=0xfffffffd+gen-1
        need(any(r[3]==reg["HWM_LO"] and r[5]==(prev&0xffffffff) for r in before_submit) and
             any(r[3]==reg["HWM_HI"] and r[5]==(prev>>32) for r in before_submit),
             f"gen {gen}: previous HWM not observed before submit")
        all_reads(after_submit,reg["HWM_LO"],gen64&0xffffffff)
        all_reads(after_submit,reg["HWM_HI"],gen64>>32)
        all_reads(post,reg["HWM_LO"],gen64&0xffffffff)
        all_reads(post,reg["HWM_HI"],gen64>>32)
        need(phase[ai][4]==ACK_KEY,f"gen {gen}: wrong ACK key")
    ddr=re.findall(r"^N2_DDR tile=(\d+) epoch=([0-9a-fA-F]+) gen=([0-9a-fA-F]+) base=([0-9a-fA-F]+) committed=(\d+)$",console,re.M)
    need(len(ddr)==6 and [int(r[0]) for r in ddr]==list(range(1,7)),"missing simulated DDR closure witness per tile")
    summary=re.findall(r"^N2_WIRE_SV_OK requests=(\d+) submits=6 starts=6 irqs=6 acks=6$",console,re.M)
    need(len(summary)==1 and int(summary[0])==len(tx),"RTL/host transaction and ACK totals disagree")
    need("fault_mode=0" in (run/"link.sv").read_text(encoding="utf-8",errors="replace"),"wire bench not explicitly normal mode")

    report={"status":"PASS_N2_WIRE_INDEPENDENT_XSIM_EVIDENCE","run_root":str(run),
            "matrix_run":str(matrix),"inputs_sha256":sha(run/"inputs.json"),
            "wire_log_sha256":sha(run/"wire.log"),"xsim_console_sha256":sha(run/"xsim-console.log"),
            "matrix_result_sha256":sha(matrix/"result.json"),"frame_count":len(groups),
            "generations":[{"generation":r[0],"epoch":r[1],"generation_key":r[2],"rd0_bytes":r[3],"rd2_bytes":r[4],"wr_bytes":r[5],"proof":r[-1],"c_sha256":sha(run/f"t{r[0]}.c.mem")} for r in wire_rows],
            "ack_count":len(ack_writes),"tx_count":len(tx),"limitations":["XSim mailbox, GPIO/EMIO and DDR sink are simulated; no physical wire, PS, Linux provider, cache, IRQ controller or board DMA exercised.","Offline result does not prove hardware visibility, CPU-readable DDR, GP0 bounded access or physical HP2 fault isolation."]}
    out=ns.output.resolve(); need(out.is_relative_to(REPORTS.resolve()),"report must stay under build/n2-verify")
    REPORTS.mkdir(parents=True,exist_ok=True)
    if out.exists():
        need(load(out)==report,"existing report differs; refusing overwrite")
        print("REPLAY_MATCH")
    else:
        out.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
        print(report["status"])
    print(out)
    return 0


if __name__=="__main__":
    try: raise SystemExit(main())
    except Exception as exc:
        print(f"N2_WIRE_REVIEW_FAIL: {exc}",file=sys.stderr); raise SystemExit(1)
