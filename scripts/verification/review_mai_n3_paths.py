#!/usr/bin/env python3
"""Check routed observability, including paths omitted by a global WNS summary."""
import csv
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/J4/20261215-board"
AUDIT = ROOT / "build/n3-review/bound01"


def need(ok,name):
    if not ok:
        raise ValueError(name)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def inspect():
    hw=json.loads((REPORT/"hardware.json").read_bytes())
    dcp=hw["physical_evidence"]["routed.dcp"]
    run=json.loads((AUDIT/"command.json").read_bytes())
    need(run["dcp_sha256"]==sha(ROOT/dcp["path"])==dcp["sha256"],"wrong routed checkpoint")
    need(run["tcl_sha256"]==sha(ROOT/"scripts/build/review_mai_n3.tcl") and
         run["inventory_sha256"]==sha(ROOT/"scripts/build/audit_mai_g0_paths.tcl"),"script drift")
    console=(AUDIT/"console.txt").read_text(errors="replace")
    need("N3_REVIEW_COMPLETE count=584 missing=0" in console and "ERROR:" not in console and
         not (AUDIT/"gaps.txt").read_text().strip(),"incomplete review")
    groups=defaultdict(list)
    for name in ("native_paths","sideband"):
        with (AUDIT/(name+".tsv")).open() as fp:
            for row in csv.DictReader(fp,delimiter="\t"):
                group=row.get("kind") or row["group"]
                if group=="reset" and "FCLKRESETN" in row["from"]:
                    group="reset_input"
                if group.startswith("hp"):
                    m=re.search(r"SAXIHP([02])([A-Z]+)\[(\d+)\]$",row["pin"])
                    need(m is not None and row["cone_size"]=="1","AFI connection")
                    hp,signal,bit=m.groups()
                    loc=(20+int(hp)//2)*32+{"RACOUNT":0,"RCOUNT":3,"WACOUNT":11,"WCOUNT":17}[signal]+int(bit)
                    need(row["to"].endswith("/observer/page_q_reg[%d]/D"%loc),"wrong queue bit")
                    need(row["from"].endswith("SAXIHP"+hp+"ACLK"),"wrong queue clock")
                groups[group,row["corner"]].append(row)
    summary={}
    expected={"inbound":96,"resolution":96,"sampling":96,"reset_input":1,"reset":3,
              "return":32,"irq":1,"hp0":25,"hp2":25}
    need(len(groups)==2*len(expected),"unexpected group")
    for group,n in expected.items():
        summary[group]={}
        for corner in ("max","min"):
            rows=groups[group,corner]
            need(len(rows)==n and len({r.get("pin") or r["to"] for r in rows})==n,group)
            delay=[float(r["data_ns"]) for r in rows]
            slack=[float(r["slack"]) for r in rows if r["slack"]!="NA"]
            bounded=group not in ("inbound","return","reset_input","irq")
            need((len(slack)==n and min(slack)>=0) if bounded else not slack,"unexpected constraint: "+group)
            summary[group][corner]=dict(paths=n,data_ns=[min(delay),max(delay)],
                                        finite_slack=len(slack),worst_slack_ns=min(slack) if slack else None)
    bufg=[s.split("\t")[1:] for s in (AUDIT/"clock_tree.tsv").read_text().splitlines() if s.startswith("BUFG\t")]
    need(len(bufg)==1 and "FCLK_CLK_0" in bufg[0][1],"BUFG cascade or clock source drift")
    need("No valid timing exceptions found." in (AUDIT/"exceptions.rpt").read_text(),"review exceptions")
    files=["native_paths.tsv","sideband.tsv","clock_tree.tsv","guard_fanin.tsv","deep_timing.rpt","route.rpt",
           "clocks.rpt","exceptions.rpt","cdc.rpt","drc.rpt","command.json","console.txt","gaps.txt"]
    return dict(status="HOLD",deployable=False,hardware_executed=False,bound_paths=summary,bufg=bufg,
                hardware_sha256=sha(REPORT/"hardware.json"),dcp_sha256=dcp["sha256"],review=sha(Path(__file__)),
                files={p:sha(AUDIT/p) for p in files},afi_bits_matched=50,physical_phase_measured=False,
                notes=["First PS EMIO stage, return, reset origin and PS IRQ have no finite crossing slack.",
                       "The routed data delays do not establish setup/hold at PS, MTBF, or physical sampling.",
                       "No exception added. Native report_exceptions returned no valid exceptions.",
                       "AFI PS7 pins reach the expected page bit. No downstream DDR retirement inferred."])


if __name__=="__main__":
    print(json.dumps(inspect(),indent=2,sort_keys=True))
