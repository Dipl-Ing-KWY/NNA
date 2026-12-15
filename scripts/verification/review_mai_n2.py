#!/usr/bin/env python3
"""Verify the frozen N2 offline candidate and its two distinct XSim runs.

This is an evidence reader. It can only produce HOLD. It neither probes a
device nor accepts a flag granting permission or replacing platform evidence.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_mai_n2_wire as wire

ROOT, PEER, R = wire.ROOT, wire.BEE, wire.hw.N2
P = PEER / "reports/J4/20261215-platform"
M, W, OLD = (wire.BASE/r for r in ("n2-matrix02","n2-wire02","n2-wire01"))
need, sha = wire.need, wire.b.sha
PEER_SHA = "5b8369325d20f4edee5d6d7fb2e44da77403ccaced6f0f81545886879eb1bdc8"
R2_SHA = "6370f1cef5a64b959e1d6fd9df4ebae3007eeaeb9029135a91f5062f858f9d67"


def load(p):
    return json.loads(p.read_bytes())


def original(entry):
    p = Path(entry["path"])
    need(p.drive.lower()=="d:" and p.stat().st_size==entry["bytes"] and
         sha(p)==entry["sha256"],"artifact drift "+str(p))


def mem(p):
    return bytes.fromhex(p.read_text(encoding="ascii"))


def layout(c):
    # A and C depend only on (M,K) and (M,N). Enumerate these complete
    # subdomains, without counting arithmetic cases or claiming RTL coverage.
    out = {}
    for kind, width, end in (("A",1,c["MAX_K"]),("C",4,c["MAX_N"])):
        beat = c["BEAT_BYTES"]
        total = diff = pages = maximum = 0
        for m in range(1,c["MAX_M"]+1):
            for d in range(1,end+1):
                tight=m*d*width
                dma=m*((d*width+beat-1)//beat)*beat
                need(tight<=dma<=c["MAX_"+kind+"_BYTES"],"padded span")
                total+=1
                diff+=tight!=dma
                pages+=(tight+4095)//4096 != (dma+4095)//4096
                maximum=max(maximum,dma-tight)
        out[kind]=dict(row_shapes=total,needs_padding=diff,more_4KiB_pages=pages,max_padding=maximum)
    return out


def ack_boundary(folder, hw):
    """Distinguish terminal identity, actual full-key write and observation."""
    regs={x["name"]:x["offset"] for x in hw["registers"]}
    c=hw["constants"]
    rows=[l.split() for l in (folder/"wire.log").read_text().splitlines() if l.startswith("TX ")]
    tx=[(int(t[1]), int(t[3]), int(t[4],16), int(t[5],16), int(t[6],16))
        for t in rows if t[2]=="3"]
    acks=[x for x in tx if x[1]==2 and x[2]==regs["ACK_COMMIT"]]
    need(len(acks)==1 and acks[0][3]==c["ACK_KEY"],"single third ACK")
    serial=acks[0][0]
    written={off:q for i,op,off,q,r in tx if i<serial and op==2}
    observed={off:r for i,op,off,q,r in tx if i>serial and op==1}
    def joined(bank,name):
        return bank[regs[name+"_LO"]] | (bank[regs[name+"_HI"]]<<32)
    need(joined(written,"ACK_EPOCH")==joined(observed,"EPOCH")==0x100000001 and
         joined(written,"ACK_GEN")==joined(observed,"HWM")==0x100000000 and
         observed[regs["STATE"]]==c["STATE_READY"] and
         all(observed[regs[name]]==0 for name in ("CONTROL_RC","T_VALID","IRQ_LEVEL","DIRTY")),
         "third ACK evidence mismatch")
    old=(folder==OLD)
    log=(folder/"wire.log").read_text()
    if old:
        need("!bee2_n2_ack(&bus,&key)" in log and rows[-1][2]=="3" and
             not any(t[3]=="8" and t[2]=="3" for t in rows),"old wire did not quarantine the tile")
    else:
        need("N2_WIRE_C_OK" in log and any(t[3]=="8" and t[2]=="3" for t in rows),"no corrected handoff")
    return dict(ack_commit_tx=serial,epoch=joined(written,"ACK_EPOCH"),
                generation=joined(written,"ACK_GEN"),observed_hwm=joined(observed,"HWM"),
                pl_ready=True,irq=0,t_valid=0,control_rc=0,host_accepted=not old)


def check_run():
    pins = wire.snapshot()
    hw = load(ROOT/wire.N2)
    peer = load(P/"paired-replays.json")
    r2 = load(P/"wire-r2.json")
    need(sha(P/"paired-replays.json")==PEER_SHA and sha(P/"wire-r2.json")==R2_SHA,
         "peer changed, reconcile rather than accepting a new release")
    need(peer["status"]=="HOLD" and not any(peer[k] for k in ("deployable","accepted","hardware_executed"))
         and all(peer[k] is None for k in ("actual_irq","actual_clock","actual_fallbacks"))
         and peer["hardware"]==r2["hardware_contract_sha256"]==wire.HANDSHAKE and
         peer["matrix_receipt"]==sha(M/"result.json") and peer["wire_receipt"]==sha(W/"result.json")
         and peer["wire_input"]==sha(W/"inputs.json") and peer["software"]==pins["bee"] and
         pins==load(W/"inputs.json")["sources"],"joint inputs differ")
    need(sha(OLD/"inputs.json")==r2["baseline_inputs_sha256"] and
         sha(OLD/"wire.log")==r2["baseline_wire_log_sha256"] and
         sha(OLD/"source"/wire.WFILES[0])==r2["baseline_wire_sha256"] and
         sha(W/"source"/wire.WFILES[0])==r2["current_wire_sha256"]==pins["bee"][wire.WFILES[0]]
         and sha(W/"source"/wire.WFILES[1])==r2["current_header_sha256"] and
         pins["bee"][wire.DEP]==r2["dependencies_sha256"],"wire ACK repair source drift")
    pair = load(Path(hw["paired_manifest"]))
    for e in [*pair["offline_inputs"]["ge_ps_rollback"].values(),
              *pair["linux_candidate"]["files"].values()]:
        original(e)
    mr, wr = load(M/"result.json"), load(W/"result.json")
    need(mr["status"]=="PASS" and wr["status"]=="PASS_WIRE_XSIM_ONLY" and
         not mr["hardware_executed"] and not wr["board_tested"],"missing run")
    for folder,files in ((M,mr["logs_sha256"]),(W,wr["pins"])):
        for f,d in files.items():
            need(sha(folder/f)==d,"run drift: "+f)
    meta = load(M/"inputs.json")
    need(meta["caller_sha256"]==sha(ROOT/"pl/tb/integration/mai_n2_matrix.c") and
         sha(M/"link.sv")==meta["generated_bench_sha256"] and
         sha(M/"mai2-n2-matrix.exe")==meta["executable_sha256"],"matrix binary drift")
    audit = {k: load(R/(k+".json")) for k in
             ("n2-freeze-binding","n2-independent-matrix","n2-independent-wire")}
    ma, wa = audit["n2-independent-matrix"], audit["n2-independent-wire"]
    need(audit["n2-freeze-binding"]["status"]=="PASS_FROZEN_INPUT_BINDING_ONLY" and
         ma["status"]=="PASS_N2_MATRIX_INDEPENDENT_XSIM_EVIDENCE" and
         ma["runner_result_sha256"]==peer["matrix_receipt"] and
         ma["run_inputs_sha256"]==sha(M/"inputs.json") and
         wa["status"]=="PASS_N2_WIRE_INDEPENDENT_XSIM_EVIDENCE" and
         ma["generations"]==ma["ack_count"]==wa["ack_count"]==6 and wa["tx_count"]==wr["requests"] and
         wa["matrix_result_sha256"]==peer["matrix_receipt"] and
         wa["wire_log_sha256"]==sha(W/"wire.log") and wa["inputs_sha256"]==peer["wire_input"] and
         wa["xsim_console_sha256"]==sha(W/"xsim-console.log"),"independent run binding mismatch")
    need(peer["logical_count"]==5 and peer["physical_count"]==6 and
         peer["simulated_fallbacks"]==0 and peer["wire_requests"]==wr["requests"] and
         [q["id"] for q in peer["case_results"]]==hw["first_session"]["ordered_logical_cases"] and
         [t for q in peer["case_results"] for t in q["wire_tiles"]]==wr["tiles"],"case order or tiles")
    timeline = [dict((k,int(v)) for k,v in re.findall(r"(\w+)=(\d+)",line))
                for line in (M/"xsim-console.log").read_text().splitlines() if line.startswith("J2_LINK ")]
    need([row["gen"] for row in timeline]==list(range(1,7)), "missing timeline")
    jobs = []
    for job,q in enumerate(peer["case_results"],1):
        label=q["id"]
        case=M/"cases"/label
        logical=meta["cases"][label]["logical"]
        need([logical[k] for k in ["m","k","n"]]==q["shape"] and q["op"]==logical["op"] and
             q["zero_point"]==logical["za"] and q["elements"]==logical["m"]*logical["n"] and
             q["cpu_and_api_sha256"]==sha(case/"published.i32le")==sha(case/"C.bin")==
             ma["cases"][label]["published_sha256"],"logical mismatch: "+label)
        tiles=[]
        for t in q["wire_tiles"]:
            i=t["tile"]
            stem=f"t{i}."
            command=list(map(int,(M/(stem+"command")).read_text().split()))
            ep,gen,op,m,k,n,za,last,fail=command
            need(ep==1 and i==gen and not fail and last==(i==6) and
                 op==hw["constants"]["OP_"+q["op"]] and
                 t["epoch"]==0x100000001 and t["generation"]==0xfffffffd+i, "transport key")
            for f in ("command","a.mem","b.mem","c.mem"):
                need(sha(M/(stem+f))==sha(W/(stem+f)), "worker/wire transport disagreement")
            a,b,c=(mem(W/(stem+f+".mem")) for f in "abc")
            need(len(a)==m*((k+7)&~7) and len(b)==((n+15)//16)*k*16 and
                 len(c)==m*((4*n+7)&~7) and len(a)+len(b)==t["rd0_bytes"]+t["rd2_bytes"] and
                 len(c)==t["wr_bytes"] and hashlib.sha256(c).hexdigest()==t["C_padded_sha256"],
                 "physical bytes or padding")
            idx=len(tiles)
            origin=logical["tiles"][idx].get("path")
            if origin:
                golden=ROOT/"contracts/mai_v2_j13"/origin
                for file,raw in zip(("a.bin","b.bin","c.bin"),(a,b,c)):
                    need((golden/file).read_bytes()==raw, "individual Golden tile mismatch "+str(golden/file))
            tiles.append(dict(worker_generation=i,wire=t,m=m,k=k,n=n,za=za,
                              tile_golden=origin,
                              tight_A=m*k,dma_A=len(a),dma_B=len(b),tight_C=m*n*4,dma_C=len(c),
                              worker_ticks_from_start=timeline[i-1]))
        jobs.append(dict(logical_job=job,label=label,operation=q["op"],shape=q["shape"],
                         elements=q["elements"],result_sha256=q["cpu_and_api_sha256"],tiles=tiles))
    need(sum(j["elements"] for j in jobs)==peer["elements"]==12611,"element count")
    return dict(status="HOLD",ack_carry={"before":ack_boundary(OLD,hw),"after":ack_boundary(W,hw)},deployable=False,authorized=False,board_tested=False,
                user_accepted=False,production_build_allowlist=[],candidate_build_id=hw["candidate_build_id"],
                coverage="offline only, independent public-API and C wire replays, different epoch domains",
                baseline=hw["source_commit"],hardware_contract=wire.HANDSHAKE,
                paired_n1_sha256=hw["paired_manifest_sha256"],schema=hw["schema_sha256"],
                E1=pair["contract"]["sha256"][pair["contract"]["errata"]],
                hardware=hw["bindings"],platform=hw["platform"],timing_n1_ns=pair["timing"],
                linux_n1_files_rechecked=pair["linux_candidate"]["files"],
                linux_n2_boot_pair=None,ge_ps_rollback_rechecked=pair["offline_inputs"]["ge_ps_rollback"],
                n2_wire_software=peer["software"],peer_replay_sha256=PEER_SHA,peer_wire_r2_sha256=R2_SHA,
                source_files={p:sha(ROOT/p) for p in [
                    "scripts/verification/run_mai_n2_matrix.py","pl/tb/integration/mai_n2_matrix.c",
                    "scripts/verification/describe_mai_n2.py","scripts/verification/review_mai_n2.py",
                    "tests/mai_j4_n2/criteria.md","tests/mai_j4_n2/check_n2_freeze.py",
                    "tests/mai_j4_n2/review_n2_matrix.py","tests/mai_j4_n2/review_n2_wire.py"]},
                evidence={k:sha(R/(k+".json")) for k in audit},
                raw={str(d.relative_to(ROOT).as_posix()):{k:sha(d/k) for k in names} for d,names in
                     [(M,["inputs.json","result.json","driver.log","xsim-console.log"]),
                      (W,["inputs.json","result.json","wire.log","xsim-console.log"]),
                      (OLD,["inputs.json","wire.log","xsim-console.log"])]},
                layout_analysis_only=layout(hw["constants"]),jobs=jobs,simulated_fallbacks=0,
                actual={"pl_jobs":None,"fallbacks":None,"irq":None,"clock":None,"asr":None},
                unresolved=hw["stop"],physical_release="separate review by user required")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--record",action="store_true",help="first record only; never replace a receipt")
    args=p.parse_args()
    payload=(json.dumps(check_run(),indent=2,sort_keys=True)+"\n").encode()
    file=R/"session-manifest.json"
    if args.record:
        with file.open("xb") as f: f.write(payload)
    need(file.read_bytes()==payload,"N2 evidence changed")
    print("OFFLINE_MATCH",sha(file),"HOLD, no hardware authorization")
