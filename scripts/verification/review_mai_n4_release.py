#!/usr/bin/env python3
"""Replay the exact COLD1 hardware, peer batch and XSim byte bindings, offline."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_mai_n4_sideband as side
import check_mai_n4_route as board
import review_mai_n3_boot as n3
from check_mai_n4_route import ROOT, REPORT, PREV, PIN, read, need, sha

BATCH = side.PEER/"build/n4/batch-01"
BATCH_SHA = "2b31feb34c8056cb88f0c08a9908f66f370164e778e2b4df27e52ef76f3894a4"
RESULT = "6835095706cdf16195d2c2f2d569263518dac42a64e01055ab35f2becf628f3d"
SIDEBAND = "23bdd0d55f307f134538f130b04ae47354872d96f1e75c8a2051133dc6b38b36"
RUN = ROOT/"build/j2-verify/n4-normal-05"
BOOT = board.BEE/"build/n3/boot-05"
GOLDEN = "artifacts/local/MAI-v2-J1-6e51f022/MAI-v2-2.0.0-j1.3-6e51f022.zip"


def prepare_inputs():
    """Only copy bound N3 inputs into an isolated D-drive checkout. Never replace."""
    need(ROOT.drive.upper()=="D:" and ROOT.name=="NNA-J4-N4", "wrong destination")
    need(sha(REPORT/"platform-contract.json")==PIN, "wrong contract")
    obs = PREV/"build/n3-observer/obs07"
    peer = read(obs/"peer.json")["peer"]
    files = [f"build/j2-verify/n2-matrix02/t{i}.{ext}" for i in range(1,7)
             for ext in ("command","a.mem","b.mem","c.mem","status")]
    files += ["build/j2-verify/n2-wire02/inputs.json", GOLDEN]
    files += [x.relative_to(PREV).as_posix() for x in obs.rglob("*")
              if x.is_file() and (x.name in peer or x.suffix in (".h",".json"))]
    need(len(files)==42 and sha(PREV/GOLDEN)=="6b3ab0fbd9c9feed673ddfb4d514321b452eabffc9cbcbc531c16848f6cfac4e",
         "changed N3 inputs")
    for path in files:
        src, dst = PREV/path, ROOT/path
        need(src.resolve().is_relative_to(PREV) and dst.resolve().is_relative_to(ROOT), path)
        if src.name in peer:
            need(sha(src)==peer[src.name], path)
        if not dst.exists():
            dst.parent.mkdir(parents=True,exist_ok=True)
            with dst.open("xb") as f:
                f.write(src.read_bytes())
        need(sha(dst)==sha(src),path)
    return dict(prepared=len(files), golden=sha(ROOT/GOLDEN), offline=True)


def previous_boot():
    receipt = board.N3/"boot-05-fit-05.json"
    need(sha(receipt)=="a3e002d040aa4eab22f8e9c61dee654120d5d7aa17266f853729108949d45a1d","old boot receipt")
    old = read(receipt)
    boot, parts = n3.boot_audit(BOOT, read(board.N3/"hardware.json"))
    need(sha(BOOT/"boot-review.json")==old["boot_review"] and parts==old["partitions"] and
         boot["sha256"]["BOOT.BIN"]==old["boot_bin"],"bootgen partition identity")
    return dict(examined=old["boot_path"], bin_sha256=old["boot_bin"], partitions=parts,
                rollback_from_previous_receipt=old["linux"]["rollback"],
                rollback_archive_from_previous_receipt=old["linux"]["rollback_zip"],
                reuse_scope="BOOT.BIN byte comparison only, not N3 disabled-node FIT or SD contents")


def batch_agreement(run, result):
    need(sha(BATCH/"manifest.json")==BATCH_SHA,"peer manifest changed")
    batch = read(BATCH/"manifest.json")
    order = read(REPORT/"platform-contract.json")["first_session"]
    need(batch["profile"]==PIN and batch["expected_build"]==result["build_id"] and
         batch["first_session"]==order and batch["expected_tiles"]==result["physical"]==6 and
         batch["expected_elements"]==result["elements"]==12611 and batch["cpu_fallbacks_allowed"]==0 and
         not batch["deployable"] and not batch["hardware_executed"], "COLD1 agreement")
    names = [j["label"] for j in batch["jobs"]]
    need(names==order["ordered_logical_cases"] and len(names)==5,"logical order")
    rows = (BATCH/"batch.txt").read_text(encoding="ascii").splitlines()
    need(len(rows)==5 and sha(BATCH/"batch.txt")==batch["files"]["batch.txt"],"batch.txt")
    bindings = []
    for job,line in zip(batch["jobs"],rows):
        label = job["label"]
        here = run/"cases"/label
        case = read(here/"case.json")
        dims = [case[k] for k in ("m","k","n","za")]
        need(dims==[job[k] for k in ("m","k","n","za")] and
             case["op"].lower()==job["operation"] and case["physical"]==job["tiles"],label)
        need(line.split()==[job["operation"],*map(str,dims),label+".a",label+".b",label+".result"],label)
        for operand in ("a","b"):
            file = label+"."+operand
            need(sha(here/(operand.upper()+".bin"))==sha(BATCH/file)==job[operand+"_sha256"]==
                 batch["files"][file], file)
        out = here/"published.i32le"
        need(sha(out)==sha(here/"C.bin")==result["published"][label]==job["expected_i32le_sha256"]
             and out.stat().st_size==dims[0]*dims[2]*4==job["expected_bytes"],label+" output")
        bindings.append(job)
    return bindings


def event_summary(p):
    # Raw B timestamps and OBS1 ticks are only compared in this harness.
    wire = (p/"wire.log").read_text()
    obs = [[int(v,16) for v in x.split()[3:]] for x in wire.splitlines() if x.startswith("OBS ")]
    need([o[4] for o in obs]==[1,1]+[11,11,19,3]*6,"observer flag order")
    last_b, counts = {}, {}
    with (p/"axi.log").open(encoding="ascii") as f:
        for line in f:
            cycle, gen, op, *t = line.split()
            i = int(gen)
            need(1<=i<=6 and op in ("AR0","AR2","R0","R2","AW","W","B"),"raw log shape")
            cnt = counts.setdefault(i,dict.fromkeys(("AR0","AR2","R0","R2","AW","W","B"),0))
            cnt[op]+=1
            if op=="B":
                need(t==["0","0"],"HP0 BID/response")
                last_b[i]=int(cycle)
    ticks = [dict((k,int(v)) for k,v in re.findall(r"(\w+)=(\d+)",line))
             for line in (p/"xsim-console.log").read_text().splitlines() if line.startswith("J2_LINK ")]
    need([x["gen"] for x in ticks]==list(range(1,7)), "missing stage log")
    out = []
    for i in range(1,7):
        a,b,irq,ack=obs[4*i-2:4*i+2]
        need(last_b[i]<a[3]<b[3]<irq[3]<ack[3] and
             a[5:18]==b[5:18] and a[5:9]==[1,0,i,0] and a[9]==0x180b0000 and
             a[11:18]==list(counts[i].values()),"VIS proof comparison")
        out.append(dict(generation=i, last_b_harness_cycle=last_b[i], flags=[a[4],b[4],irq[4],ack[4]],
                        first_vis_page_tick=a[3], second_vis_page_tick=b[3], hp_counts=counts[i],
                        read0_read2_write0_bytes=[a[13]*8,a[14]*8,a[10]], xsim_stages=ticks[i-1]))
    return out


def review():
    p = RUN/"plane"
    need(sha(REPORT/"n4-sideband.json")==SIDEBAND and side.inspect()==read(REPORT/"n4-sideband.json"),
         "post-route path")
    need(sha(RUN/"result.json")==RESULT==sha(REPORT/"n4-session.json"),"XSim result")
    r = read(RUN/"result.json")
    for f,h in r["files"].items():
        need(sha(p/f)==h, f)
    sources = read(p/"inputs.json")
    import run_mai_n4_joint as test
    need(sources["sources"]==test.identity(ROOT/"build/n3-observer/obs07") and
         sha(RUN/"inputs.json")==sources["worker_inputs"] and
         sources["preloaded_commands"]==sources["preloaded_returns"]==0,"live source binding")
    need(r["contract_sha256"]==PIN and r["simulated_ddr"]==test.ADDR and r["dma_pool"]==list(test.POOL)
         and r["final_e1"] and r["ack_count"]==6 and r["revoke_writes"]==1 and
         not r["hardware_executed"] and not r["deployable"] and r["simulation_fallbacks"]==0,
         "COLD1 scope")
    review = dict(status="N4_OFFLINE_BYTES_AND_XSIM_ONLY", user_accepted=False, deployable=False,
                  hardware_executed=False, real_linux_execution=False, peer_fit_audited_here=False,
                  contract=PIN, route=side.ROUTE, sideband=SIDEBAND, result=RESULT, batch=BATCH_SHA,
                  boot=previous_boot(), jobs=batch_agreement(RUN,r), physical=event_summary(p),
                  stage_limit="XSim testbench exchanges and OBS1 waits included. No performance inference.",
                  checker=sha(Path(__file__)))
    return review


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-inputs", action="store_true",
                        help="copy only the 42 fixed local N3 inputs before a fresh XSim run")
    print(json.dumps(prepare_inputs() if parser.parse_args().prepare_inputs else review(),sort_keys=True,indent=2))
