#!/usr/bin/env python3
"""Read Vivado reports directly. No clock extrapolation or hardware access."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"scripts/build"))
import package_mai_j3 as package

need, sha = package.need, package.sha
REPORT = ROOT / "reports/J3/20261214-navigator"


def matching(s, pattern):
    m = re.search(pattern, s, re.M)
    need(m, "absent report field " + pattern)
    return m[1].strip()


def count_rules(s):
    rows = re.findall(r"^\|\s*([A-Z0-9]+-\d+)\s*\|\s*([^|]+?)\s*\|[^|]*\|\s*(\d+)\s*\|", s, re.M)
    rules = {k:dict(severity=kind.strip(), count=int(n)) for k, kind, n in rows}
    checks = re.search(r"Checks found:\s*(\d+)", s)
    need(checks and sum(x["count"] for x in rules.values()) == int(checks[1]), "unparsed policy check")
    return rules


def one(run):
    p = ROOT/"build/j3"/run
    hashes = {}

    def text(name):
        hashes[name] = sha(p/name)
        return (p/name).read_text(errors="replace")

    log = text("vivado.log")
    design = text("routed_timing.rpt")
    state = "Physopt postRoute" if run == "r03/post" else "Routed"
    need(matching(design, r"^\| Design State : (.*)$") == state and
         matching(design, r"^\| Design +: (.*)$") == package.TOP and
         "7z020-clg400" in design and "-2  PRODUCTION" in design, "wrong design")
    rows = design.split("Design Timing Summary", 1)[1]
    matches = re.findall(r"^\s*WNS\(ns\)[^\n]*\n[ -]*\n([^\n]+)", rows, re.M)
    need(matches, "missing timing table")
    fields = matches[0].split()
    need(len(fields) == 12, "invalid timing columns")
    timings = {}
    for i, label in enumerate(("setup", "hold", "pulse_width")):
        worst, total, failures, count = fields[i*4:i*4+4]
        timings[label] = dict(worst_ns=float(worst), total_negative_ns=float(total),
                              failed=int(failures), endpoints=int(count))
    stages = {k:[float(a),float(b)] for k,a,b in (s.split() for s in text("metrics.tsv").splitlines())}
    need(stages["routed"] == [timings[k]["worst_ns"] for k in ("setup", "hold")], "timing drift")
    need(all(x["endpoints"] > 0 for x in timings.values()), "no paths")
    passes = all(x["worst_ns"] >= 0 and not x["failed"] and x["total_negative_ns"] == 0
                 for x in timings.values())
    need(("Timing constraints are not met." in design) == (not passes) and
         ("All user specified timing constraints are met." in design) == passes, "conflicting timing reports")
    util = text("routed_utilization.rpt")
    resources = {}
    for key in ("Slice LUTs","Slice Registers","Block RAM Tile","DSPs"):
        row = matching(util, r"^\|\s*" + key + r"\s*\|([^\n]+)")
        values = [v.strip() for v in row.split("|")]
        resources[key] = dict(used=float(values[0]), available=int(values[-3]), pct=float(values[-2]))
    clocks = text("clocks.rpt")
    main_clock = matching(clocks, r"^(clk_fpga_0\s+10\.000\s+[^\n]*FCLKCLK\[0\][^\n]*)$")
    checks = {k:int(v) for k,v in re.findall(r"checking (\w+) \((\d+)\)",text("check_timing.rpt"))}
    need(len(checks) == 12, "missing check_timing fields")
    paths = text("routed_paths.rpt")
    drc, methods = count_rules(text("drc.rpt")), count_rules(text("methodology.rpt"))
    cdc = text("cdc.rpt")
    text("clock_interaction.rpt")
    text("route.rpt")
    return dict(run=run, design_state=state, measured_clock=False, main_clock=main_clock, constrained_ns=10,
                setup_hold_by_stage_ns=stages, timing=timings, nonnegative_timing=passes,
                checks=checks, routed_nets=package.routes(p/"route.rpt"), resources=resources,
                drc=drc, methodology=methods, cdc_declares_all_timed="All paths are Safely Timed." in cdc,
                worst_setup={k:matching(paths,r"^\s*"+k+r":\s*([^\n]+)") for k in
                             ("Source","Destination","Data Path Delay")},
                critical=[x for x in log.splitlines() if x.startswith("CRITICAL WARNING:")],
                copy_gpio_warnings=log.count("[BD 41-1306]"), sha256=hashes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    p = REPORT / "routes.json"
    runs = [one(k) for k in ("r01","r02","r03")]
    bound = package.inspect(ROOT/"build/j3/r03")
    if "refinement" in bound:
        runs.append(one("r03/post"))
    chosen = runs[3 if bound["artifact_dir"] == "post" else 2]
    need(all(bound["sha256"][n] == h for n,h in chosen["sha256"].items()), "hardware hashes")
    need(bound["path_slacks_nonnegative"] == chosen["nonnegative_timing"], "timing decision")
    result = dict(selected=chosen["run"], runs=runs, deployable=False, board_tested=False, accept=False,
                  source=sha(Path(__file__)), caveat="FCLK0 only. No external PS, EMIO or HP reset evidence.")
    if args.record:
        package.hw.save(p, result)
    need(json.loads(p.read_bytes()) == result, "route evidence drift")
    print("J3_REPORTS_BOUND", sha(p), "r03_timing", chosen["nonnegative_timing"], "deployable=false")


if __name__ == "__main__":
    main()
