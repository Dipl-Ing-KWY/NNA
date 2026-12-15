#!/usr/bin/env python3
"""Bind independent 05/06 XSim reports and candidate-02 without substituting a pass."""
from pathlib import Path
import json
import sys
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import review_mai_n4_candidate as pair
from check_mai_n4_route import ROOT, REPORT, PIN, need, read, sha

FROZEN = {
    "05":"6400672d6676e733d7f2b14e0149ec97b40beb532d1164131577174373d2a4b3",
    "06":"37542d2a7f35e6ce3099fa416313ae832952f729ec8c551c4890449bb9ee2917",
}
PAIR_REVIEW = "e48adcff83d25b542515a380f0ad7c5d3453ff308679ef16c6b74707096189d0"


def independent(n):
    path=ROOT/f"build/n4-verify/lf/n4-normal-{n}-independent.json"
    run=ROOT/f"build/j2-verify/n4-normal-{n}"
    need(sha(path)==FROZEN[n],"independent report "+n)
    data=read(path)
    need(data["contract_sha256"]==PIN and data["status"]=="PASS_N4_NORMAL_XSIM_ONLY" and
         Path(data["run_root"])==run and data["run_result_sha256"]==sha(run/"result.json") and
         data["checker_sha256"]==sha(ROOT/"tests/mai_j4_n4/independent_n4_normal.py") and
         data["criteria_sha256"]==sha(ROOT/"tests/mai_j4_n4/criteria.md"),"independent binding "+n)
    for group,base in (("source_hashes",ROOT),("files",ROOT),("run_file_hashes",run)):
        for f,h in data[group].items():
            need(sha(base/f)==h,f)
    math,obs,dma,stop=data["checks"]
    need([item["id"] for item in data["checks"]]==
         ["T-N4-MATH-01","T-N4-OBS-AXI-01","T-N4-AXI-DMA-01","T-N4-STOP-01"] and
         all(item["status"]=="PASS" for item in data["checks"]) and
         math["elements"]==12611 and obs["pages"]==26 and
         len(obs["generations"])==len(dma["report"]["generations"])==6 and
         stop["checked_status_high11"]=="0xe0e00000","independent coverage")
    counts=[]
    for job in obs["generations"]:
        raw=len(job["axi_events"])
        need(raw==sum(job["axi_count"].values()),"event count")
        counts.append(raw)
    return dict(result=data["run_result_sha256"], independent_sha256=FROZEN[n],
                raw_report=path.relative_to(ROOT).as_posix(), independent_status=data["status"],
                elements=math["elements"], logical=math["cases"], pages=obs["pages"],
                axi_events_by_generation=counts, physical=dma["report"], stop=stop)


def review():
    record=REPORT/"n4-candidate-02.json"
    need(sha(record)==PAIR_REVIEW and sha(pair.CAND/"pair.json")==pair.PAIR and
         read(record)==pair.match(read(pair.CAND/"pair.json")), "candidate-02 replay")
    # Extra build is a reproducibility comparison, never a new candidate selection.
    other=pair.N4/"candidate-03"
    need(sha(other/"pair.json")=="0858ce3d01cfa972a2ad863ef0b4c6388314cdb6fa4b62a28490cdfb5a60785d" and
         sha(other/"Bienenstock-N4-COLD1.zip")==pair.ARCHIVE,"comparison ZIP")
    replay=read(other/"pair.json")
    first=read(pair.CAND/"pair.json")
    need(replay["components"]==first["components"] and replay["contract_sha256"]==PIN,
         "comparison components")
    for p,h in replay["receipts"].items():
        need(sha(pair.BEE/p)==h,p)
    with zipfile.ZipFile(other/"Bienenstock-N4-COLD1.zip") as z:
        for name,f in replay["files"].items():
            need(f["sha256"]==first["files"][name]["sha256"] and
                 z.read(name)==(pair.BEE/f["path"]).read_bytes(),name)
    return dict(status="N4_OFFLINE_REVIEW_REPRODUCED",primary_candidate="02",review=PAIR_REVIEW,
                contract=PIN, deployable=False, hardware_executed=False, user_accepted=False,
                authorization=False, independent_runs={n:independent(n) for n in FROZEN},
                independent_checker=sha(ROOT/"tests/mai_j4_n4/independent_n4_normal.py"),
                criteria=sha(ROOT/"tests/mai_j4_n4/criteria.md"),reviewer=sha(Path(__file__)),
                same_archive=pair.ARCHIVE, secondary_comparison_only=sha(other/"pair.json"),
                excludes=["board boot and PS settings","Linux execution and physical DMA",
                          "actual clock, GP0, IRQ, cache, close and power-off","ASR and recovery"])


if __name__=="__main__":
    print(json.dumps(review(),sort_keys=True,indent=2))
