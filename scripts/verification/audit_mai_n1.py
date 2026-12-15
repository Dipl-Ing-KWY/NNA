"""Trace the actual routed N1 checkpoint and native timing queries, without changing constraints."""
import argparse
import collections
import csv
import json
from pathlib import Path
import math
import re
import sys
import zipfile

import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_mai_g0_dcp import AUX, CLK, EXT, LPF, PL, PS, ROOT, names, require, sha


# Same physical paths as G0. Discover the N1 placement and clock load counts
# from the new checkpoint instead of carrying over the r03 locations.

def topology(edif, xdc, tree):
    peers, check = names(edif)
    for pin, high in (("EMIOGPIOO", 63), ("EMIOGPIOTN", 63), ("EMIOGPIOI", 63),
                      ("FCLKRESETN", 3), ("FCLKCLK", 3), ("IRQF2P", 19)):
        require(f'rename {pin} "{pin}[{high}:0]"' in edif, "PS vector " + pin)

    def wire(src, *sinks):
        require(peers(src) == set(sinks), src + " connectivity " + str(sorted(peers(src))[:6]))

    def inverted(src, lut, dst):
        check(lut, "LUT1", """(property INIT (string "2'h1"))""")
        wire(src, lut + "/I0")
        wire(lut + "/O", dst)

    def grounded(dst, gnd="ps/ps7/inst/GND"):
        check(gnd, "GND")
        require(gnd + "/G" in peers(dst), dst + " not grounded")

    buf, loads = {}, collections.defaultdict(set)
    for s in tree.splitlines():
        kind, site, obj, *count = s.split("\t")
        if kind == "BUFG":
            buf[site] = (obj, int(count[0]))
        else:
            require(kind == "LOAD" and obj not in loads[site], s)
            loads[site].add(obj)
    require(len(buf) in (1, 2) and len({c[0] for c in buf.values()}) == len(buf) and
            loads.keys() == buf.keys() and all(len(loads[s]) == buf[s][1] for s in buf), "clock tree")
    main, = [s for s in buf if buf[s][0] == CLK]
    check(CLK, "BUFG")
    branch = []
    if len(buf) == 1:
        wire(PS+"/FCLKCLK:3", CLK+"/I")
    else:
        early, = [s for s in buf if buf[s][0] == CLK+"_replica"]
        check(CLK + "_replica", "BUFG")
        wire(PS + "/FCLKCLK:3", CLK + "_replica/I")
        early_net = peers(CLK + "_replica/O")
        branch = sorted(loads[early])
        require(CLK+"/I" in early_net and CLK+"/I" in branch and len(branch) > 1 and
                all(x.startswith("board_plane/accelerator/") or x == CLK+"/I" for x in early_net) and
                all(x == CLK+"/I" or re.fullmatch(r"board_plane/accelerator/.+/CLK(?:ARDCLK|BWRCLK)", x)
                    for x in branch) and not loads[early] & loads[main], "early loads")
    fanout = peers(CLK + "/O")

    def clocked(ff, async_reg=True):
        check(ff, "FDRE", "(property ASYNC_REG (boolean (true)))" if async_reg else "")
        require(ff + "/C" in fanout & loads[main], ff + " clock")

    inputs, returns = [], []
    for group, n, prefix in (("EMIOGPIOO", 32, ""), ("EMIOGPIOTN", 64, "dir_")):
        for i in range(n):
            src = PS + f"/{group}:{63-i}"
            meta, sync, sample = [PL + prefix + f"{k}_reg[{i}]" for k in ("meta", "sync", "sample")]
            clocked(meta)
            clocked(sync)
            clocked(sample, False)
            inv = None
            if prefix:
                inv = f"ps/ps7/inst/GPIO_T[{i}]_INST_0"
                inverted(src, inv, meta+"/D")
            else:
                wire(src, meta+"/D")
            wire(meta+"/Q", sync+"/D")
            require(sample+"/D" in peers(sync+"/Q"), sample)
            inputs.append(dict(source=PS+f"/{group}[{i}]", invert=inv, first=meta,
                               sole_next=sync, sample=sample, sync_q_loads=len(peers(sync+"/Q"))))
    for i in range(32, 64):
        ff = PL + f"gpio_i_reg[{i}]"
        clocked(ff, False)
        wire(ff+"/Q", PS+f"/EMIOGPIOI:{63-i}")
        grounded(PS+f"/EMIOGPIOI:{95-i}")
        returns.append([ff+"/Q", PS+f"/EMIOGPIOI[{i}]"])
    scopes = []
    for x in xdc.values():
        scope = ""
        for row in x.splitlines():
            if row.startswith("current_instance "):
                scope = row.split()[1]
            if re.match("set_(?:false_path|max_delay|min_delay|multicycle_path|clock_groups|bus_skew)", row):
                require(row == "set_false_path -to [get_cells {syncstages_ff_reg[0]}]", row)
                scopes.append(scope)
    require(sorted(scopes) == sorted([EXT, AUX]), "exception scopes")
    for chain in scopes:
        stages = [chain+f"/syncstages_ff_reg[{i}]" for i in range(4)]
        for ff in stages:
            clocked(ff)
        for a, b in zip(stages, stages[1:]):
            wire(a+"/Q", b+"/D")
        if chain == EXT:
            inverted(PS+"/FCLKRESETN:3", EXT+"_i_1", stages[0]+"/D")
            sinks = sorted(peers(stages[-1]+"/Q"))
            require(LPF+"EXT_LPF[1].exr_lpf_reg[1]/D" in sinks, "filter missing")
        else:
            grounded(stages[0]+"/D", AUX+"/GND")

    check("ps/gp0_to_mai", "j3_ps_gp0_to_mai_0")
    axi = {}
    for port in ("MAXIGP0", "SAXIHP0", "SAXIHP2"):
        clk = PS+"/"+port+"ACLK"
        require(clk in fanout and clk in loads[main], "clock "+clk)
        for channel in (("AR", "R") if port == "SAXIHP2" else ("AR", "R", "AW", "W", "B")):
            for signal in ("VALID", "READY"):
                short = channel+signal
                end = peers(PS+"/"+port+short)
                require(len(end) == 1, port+short)
                obj = next(iter(end))
                if port == "MAXIGP0":
                    require(obj == "ps/gp0_to_mai/s_axi_"+short.lower(), obj)
                else:
                    require(obj.startswith("board_plane/accelerator/"), obj)
                axi[port+short] = obj
    for channel in ("AWVALID", "WVALID"):
        grounded(PS+"/SAXIHP2"+channel)
    wire(PS+"/IRQF2P:17", "ps/irqvec/dout:0")
    return dict(inputs=inputs, returns=returns, reset_false_path_scopes=scopes,
                aux_grounded=True, reset_stage_count=4, external_stage3_sinks=sinks,
                buffers=buf, replica_sinks=branch, common_clock_axi_pins=axi,
                hp2_aw_w_grounded=True, irq="IRQF2P[2]")


def crossings(directory):
    # No finite WNS is inferred from a data delay or a missing/exempt path.
    text = (directory/"deep_timing.rpt").read_text()
    groups = re.findall(r"(?m)^(Max|Min) Delay\s+(\d+) Endpoints?\s*$", text)
    rows = list(csv.DictReader((directory/"native_paths.tsv").read_text().splitlines(), delimiter="\t"))
    require(len({(q["from"], q["to"], q["corner"]) for q in rows}) == len(rows) == 648, "query set")
    summary = {}
    for kind, count in (("resolution", 96), ("sampling", 96), ("return", 32), ("inbound", 96), ("reset", 4)):
        summary[kind] = {}
        for edge in ("max", "min"):
            group = [q for q in rows if q["kind"] == kind and q["corner"] == edge]
            require(len(group) == count, (kind, edge))
            slacks, delays = [], []
            mismatch = []
            for q in group:
                if q["data_ns"] == "MISSING":
                    continue
                start = q["from"]
                valid_starts = {start}
                if start.endswith("/C"):
                    valid_starts.add(start[:-1]+"Q")
                if q["start_reported"] not in valid_starts or q["end_reported"] != q["to"]:
                    mismatch.append([q["from"], q["to"], q["start_reported"], q["end_reported"]])
                    continue
                delay = q["data_ns"]
                if delay not in ("NA", "N/A") and math.isfinite(float(delay)):
                    delays.append(float(delay))
                slack = q["slack"]
                if slack not in ("NA", "N/A") and math.isfinite(float(slack)):
                    slacks.append(float(slack))
            if kind in ("resolution", "sampling") or (kind == "reset" and len(slacks)):
                require(len(slacks) >= (3 if kind == "reset" else count) and
                        min(slacks) >= 0, (kind, edge, len(slacks), mismatch[:1]))
            summary[kind][edge] = dict(queries=count, finite_slacks=len(slacks), data_delays=len(delays),
                                       worst_slack_ns=min(slacks, default=None), min_data_ns=min(delays, default=None),
                                       max_data_ns=max(delays, default=None),
                                       missing=sum(q["data_ns"] == "MISSING" for q in group),
                                       mismatches=mismatch)
    require(groups == [("Max", "1"), ("Min", "1"), ("Max", "96"), ("Min", "96")], "timing groups")
    for kind, by_corner in summary.items():
        for edge, row in by_corner.items():
            n = {"resolution":96, "sampling":96, "reset":3, "inbound":0, "return":0}[kind]
            require(not row["mismatches"] and row["queries"] == row["data_delays"] and
                    row["finite_slacks"] == n, (kind, edge, row))
    return dict(explicit_pin_queries=summary, timing_report_groups=groups)


def cones(directory):
    lines = (directory/"guard_fanin.tsv").read_text().splitlines()
    auth = {PL+f"sync_reg[{i}]" for i in range(24, 32)}
    auth.update(PL+f"dir_sync_reg[{i}]" for i in range(64))
    found = collections.defaultdict(set)
    for line in lines:
        sink, src = line.split("\t")
        ff = src.rsplit("/", 1)[0]
        if ff in auth:
            found[sink.rsplit("/", 1)[0]].add(ff)
    wanted = {"board_plane/accelerator/isolated_reg", "board_plane/accelerator/online_reg",
              "board_plane/platform/failed_reg"}
    require(set(found)==wanted and all(ff==auth for ff in found.values()), "guard fan-in")
    return {k:dict(n=len(v), missing=sorted(auth-v)) for k, v in found.items()}


def audit(directory):
    hw = json.loads((ROOT/"reports/J4/20261215-normal/hardware.json").read_bytes())
    dcp = ROOT/hw["physical_evidence"]["routed.dcp"]["path"]
    pin = hw["physical_evidence"]["routed.dcp"]["sha256"]
    cmd = json.loads((directory/"command.json").read_bytes())
    require(hw["candidate_build_id"] == "0x4a340101" and sha(dcp) == pin == cmd["dcp_sha256"] and
            Path(cmd["command"][-1]).resolve() == dcp and
            sha(ROOT/"scripts/build/audit_mai_g0_paths.tcl") == cmd["inventory_sha256"] and
            sha(ROOT/"scripts/build/review_mai_n1.tcl") == cmd["tcl_sha256"], "STA binding")
    require("N1_REVIEW_COMPLETE count=648" in (directory/"console.txt").read_text(errors="replace"),
            "incomplete review")
    with zipfile.ZipFile(dcp) as z:
        with z.open("navigator_mai_j3.edf") as stream:
            edif = zstandard.ZstdDecompressor().stream_reader(stream).read().decode()
        xdc = {n:z.read(n).decode() for n in z.namelist() if n.endswith(".xdc")}
    require(len(xdc) == 3, "constraints")
    tree = (directory/"clock_tree.tsv").read_text()
    result = topology(edif, xdc, tree)
    require(not (directory/"gaps.txt").read_text().strip(), "query gaps")
    require(len(result["buffers"]) == 1, "unexpected clock replica in N1")
    auth_timing = {}
    for corner in ("max", "min"):
        report = (directory/f"guard_{corner}.rpt").read_text()
        slacks = re.findall(r"(?m)^Slack \(MET\)\s*:\s+([\d.]+)ns", report)
        require(len(slacks)==20 and "VIOLATED" not in report, "synchronized control paths")
        auth_timing[corner] = min(map(float, slacks))
    files = {f.relative_to(ROOT).as_posix():sha(f) for f in directory.iterdir()
             if f.is_file() and f.suffix in (".rpt", ".txt", ".tsv", ".json")}
    return dict(topology=result, guard_cones=cones(directory), STA=crossings(directory),
                guarded_source_worst_slack_ns=auth_timing,
                gaps=(directory/"gaps.txt").read_text().splitlines(), dcp_sha256=pin, evidence=files,
                part=hw["platform"]["part"], build_id=hw["candidate_build_id"],
                board_tested=False, deployable=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    directory = args.review.resolve()
    require(directory.parent == ROOT/"build/n1-review", "wrong review directory")
    result = audit(directory)
    dest = ROOT/"reports/J4/20261215-normal/structure.json"
    content = (json.dumps(result, indent=2, sort_keys=True) + "\n").encode()
    if args.record:
        with dest.open("xb") as f:
            f.write(content)
    require(content == dest.read_bytes(), "structural record changed")
    print("N1_ROUTED_REVIEW", sha(dest), result["guard_cones"], result["gaps"], "deployable=false")


if __name__ == "__main__":
    main()
