#!/usr/bin/env python3
"""Independent numerical, transport, and read-only N3 observer review."""
import argparse, hashlib, json, re, struct, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(Path(__file__).resolve().parent))
import review_normal

CONTRACT="reports/J4/20261215-board/platform-contract.json"
CONTRACT_SHA="b48d7b83e01b8fde89bce52484bea50e0e8e1f6135bad4859890d103a48b2e96"
SCHEMA_SHA="6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e"

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def require(ok,msg):
    if not ok: raise ValueError(msg)
def expected_reply_prefix(seen,stage,nonce,index):
    live=(seen<<31)|(int(stage!=0)<<30)|(int(stage==1)<<28)|(int(stage==2)<<27)|(1<<21)
    return live|(14<<17)|(nonce<<16)|(index<<8)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--run-root",type=Path,required=True); ap.add_argument("--output",type=Path,default=ROOT/"build/n3-verify/n3-observer-independent.json")
    ns=ap.parse_args(); run=ns.run_root.resolve(); raw=run/"plane"; out=ns.output.resolve()
    require(run.name.startswith("n3-normal") and raw.is_dir(),"expected a completed n3-normal run")
    require(out.is_relative_to((ROOT/"build/n3-verify").resolve()),"report must stay inside build/n3-verify")
    contract=ROOT/CONTRACT; require(sha(contract)==CONTRACT_SHA,"N3 immutable platform contract digest mismatch")
    spec=json.loads(contract.read_bytes()); require(spec["status"]=="HOLD" and not spec["deployable"] and not spec["approved_build_ids"] and spec["candidate_build_id"]=="0x4a340301","contract authority scope changed")
    require(sha(ROOT/"contracts/mai_v2_j13/schema.json")==SCHEMA_SHA,"J1.3 frozen schema changed")
    result=json.loads((run/"result.json").read_bytes()); require(result["status"]=="PASS_N3_JOINT_XSIM_ONLY" and result["hardware_executed"] is False and result["deployable"] is False and result["build_id"]=="0x4a340301","run status/scope mismatch")
    run_inputs=json.loads((raw/"inputs.json").read_bytes())
    require(run_inputs["sources"]["n3"][CONTRACT]==CONTRACT_SHA,"run did not bind the frozen N3 contract")
    for rel,digest in run_inputs["sources"]["n3"].items():
        require(sha(ROOT/rel)==digest,"N3 source changed after run: "+rel)
    for name,digest in result["files"].items(): require(sha(raw/name)==digest,"run-result raw-file receipt mismatch: "+name)
    require(sha(ROOT/"scripts/verification/run_mai_n3_joint.py")==run_inputs["sources"]["n3_runner"],"N3 runner source hash changed")
    # Separate mathematical re-derivation of every public output and every physical tile.
    baseline=ROOT.parent/"NNA-J4-N2"; link=ROOT.parent/"Bienenstock-J2-Link"
    matrix=review_normal.check_n2(run,baseline,link)

    wire=(raw/"wire.log").read_text(encoding="ascii",errors="replace")
    xsim=(raw/"xsim-console.log").read_text(encoding="utf-8",errors="replace")
    obs=[]
    for line in wire.splitlines():
        if line.startswith("OBS "):
            fields=line.split(); require(len(fields)==27,"OBS must contain phase, stage and 24 LE32 words")
            phase,stage=map(int,fields[1:3]); words=[int(x,16) for x in fields[3:]]
            obs.append((phase,stage,words))
    expected=[(0,0)]+[(phase,stage) for phase in range(1,7) for stage in (1,2,3)]
    require([(p,s) for p,s,_ in obs]==expected,"observer phases/stages are missing, duplicated, or reordered")
    queue_values=[]; ticks=[]
    for serial,(phase,stage,w) in enumerate(obs,1):
        require(w[0]==0x33414e4e and w[1]==0x4a340301 and w[2]==serial,"page magic/build ID/snapshot sequence mismatch")
        require(w[20]>>25==0 and w[21]>>25==0,"queue field exceeded 25 bits")
        queue_values.append((w[20],w[21]))
        tick=(w[23]<<32)|w[3]; ticks.append(tick)
        require(w[4]==({0:1,1:11,2:19,3:3}[stage]),f"phase {phase} stage {stage} status flags mismatch")
        require(w[22]==(phase-1 if stage==1 else phase),f"phase {phase} IRQ edge count mismatch")
        if stage:
            require(((w[6]<<32)|w[5])==1 and ((w[8]<<32)|w[7])==phase,"snapshot epoch/generation mismatch")
            require(w[9]==0x000b0000,"snapshot C address mismatch")
            term=[int(x) for x in (raw/f"t{phase}.status").read_text(encoding="ascii").split()]
            require(w[10]==term[6],f"phase {phase} C span mismatch")
            wire_row=next(list(map(int,l.split()[1:])) for l in wire.splitlines() if l.startswith(f"WIRE {phase} "))
            bytes0,bytes2,cbytes=wire_row[3:6]
            wire_counter=next({k:int(v,0) for k,v in re.findall(r"(\w+)=((?:0x)?[0-9a-fA-F]+)",line)} for line in xsim.splitlines() if line.startswith(f"J2_WIRE gen={phase} "))
            require(w[11]==wire_counter["ar0"] and w[12]==wire_counter["ar2"],f"phase {phase} AR counters mismatch")
            require(w[13]*8==bytes0 and w[14]*8==bytes2,"queue observer R beat counts disagree with independent byte plan")
            require([w[j] for j in (13,14,15,16,17)]==[wire_counter[j] for j in ("r0","r2","aw","w","b")],f"phase {phase} AXI channel counters differ from RTL monitor")
            require(w[15]==w[16]==w[17]==term[11]==term[12],f"phase {phase} write channels/retirement mismatch")
            require(cbytes==term[6],f"phase {phase} wire C byte count mismatch")
            require(w[18]>0 and w[19]<=w[18],f"phase {phase} cycle/wait counters invalid")
    require(all(b>a for a,b in zip(ticks,ticks[1:])),"snapshot ticks did not increase monotonically")
    # Independently validate the 97-query read/hold transaction per snapshot against the returned page bytes.
    tx=[]
    for line in wire.splitlines():
        m=re.fullmatch(r"TX (\d+) (\d+) (\d+) ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8})",line)
        if m:
            seq,phase,op,addr,data,reply=m.groups();
            if int(op)==11: tx.append((int(seq),int(phase),int(addr,16),int(data,16),int(reply,16)))
    require(len(tx)==19*97,"observer did not issue exactly 97 ordered reads per captured page")
    nonce_expected=1
    for page,(phase,stage,w) in enumerate(obs):
        group=tx[page*97:(page+1)*97]; indexes=[255,*range(96)]; nonce=(page+1)&1
        require(nonce==nonce_expected,"observer nonce alternation error"); nonce_expected^=1
        payload=b"".join(struct.pack("<I",v) for v in w)
        for (seq,qphase,q,stage_arg,reply),index in zip(group,indexes):
            require(qphase==phase and stage_arg==stage,"query phase/stage changed within held page")
            require((q&0xff)==index and ((q>>8)&1)==nonce and (q&0x0000fe00)==0 and (q&0xff7f0000)==0xae7d0000,"query index/nonce/prefix malformed")
            seen=(q>>23)&1
            require((reply&0xffffff00)==expected_reply_prefix(seen,stage,nonce,index),"reply echo/nonce/index did not match held query")
            require((reply&0xff)==(0xc3 if index==255 else payload[index]),"query reply differs from captured 96-byte snapshot")
    require("N2_WIRE_SV_OK requests=3227 submits=6 starts=6 irqs=6 acks=6" in xsim and "$finish called" in xsim,"normal N3 XSim completion markers missing")
    worker=(raw/"worker.log").read_text(encoding="utf-8",errors="replace")
    handoffs=re.findall(r"^handoff gen=(\d+) bytes=(\d+) confirmed=1$",worker,re.M)
    require([int(g) for g,_ in handoffs]==list(range(1,7)) and "fallback=0" in worker and "published=1" in worker,"worker handoff/reversion/fallback record mismatch")
    report={"status":"PASS_N3_INDEPENDENT_XSIM_OBSERVER_AND_MATRIX","run_root":str(run),"run_result_sha256":sha(run/"result.json"),"wire_log_sha256":sha(raw/"wire.log"),"xsim_console_sha256":sha(raw/"xsim-console.log"),"contract_sha256":CONTRACT_SHA,"matrix_review":matrix,"snapshots":len(obs),"held_query_reads":len(tx),"queue_values_distinct":len(set(queue_values)),"queue_observed_nonzero":any(a or b for a,b in queue_values),"queue_value_range":{"hp0":[min(x[0] for x in queue_values),max(x[0] for x in queue_values)],"hp2":[min(x[1] for x in queue_values),max(x[1] for x in queue_values)]},"limitations":["queue source in this XSim run is a modeled sink/RTL status, not PS7 AFI or physical HP queue measurement","XSim does not prove physical DDR visibility, production Linux ownership, GP0 bounds, actual clock, GIC, HP reset containment (#27), or board execution"]}
    out.parent.mkdir(parents=True,exist_ok=True); text=json.dumps(report,indent=2,sort_keys=True)+"\n"
    if out.exists(): require(out.read_text(encoding="utf-8")==text,"refusing to overwrite differing existing report")
    else: out.write_text(text,encoding="utf-8",newline="\n")
    print(report["status"]); print(out); return 0
if __name__=="__main__":
    try: raise SystemExit(main())
    except Exception as e: print("N3_OBSERVER_REVIEW_FAIL: "+str(e),file=sys.stderr); raise SystemExit(1)
