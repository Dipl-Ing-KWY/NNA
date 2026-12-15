#!/usr/bin/env python3
"""Bind a native guarded N1 Vivado export. Default operation is read-only."""
from pathlib import Path
import argparse
import json
import re
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package_mai_j3 as package

root, sha, need, read = package.ROOT, package.sha, package.need, package.read
rep = root / "reports/J4/20261215-normal"
dst = root / "artifacts/local/J4/N1"
run = root / "build/j3/n1"
interface_sha = "5284cd4c024fd9c99f103a8c9b9fbc1afa618d6aac6f6f116f69750b83aadfad"
preview_sha = "48c0d6f023ae654d254419914ed831020094e0fe7e25845e846984311152ef4b"
evidence = ("routed.dcp", "routed_timing.rpt", "routed_utilization.rpt", "drc.rpt",
            "methodology.rpt", "clocks.rpt", "cdc.rpt", "route.rpt", "check_timing.rpt")


def info(p, deliver=None):
    return dict(path=(deliver or p).relative_to(root).as_posix(), sha256=sha(p), bytes=p.stat().st_size)


def encode(obj):
    return (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode()


def timing_report(route):
    data = (route/"routed_timing.rpt").read_text(errors="strict")
    row = re.search(r"(?m)^\s*WNS\(ns\)[^\n]*TPWS Total Endpoints\s*\n[- \t\r]+\n([0-9.\t -]+)", data)
    need(row and "All user specified timing constraints are met." in data, "timing constraints not met")
    fields = row[1].split()
    need(len(fields) == 12 and re.search(r"clk_fpga_0\s+.*10\.000\s+100\.000", data), "10 ns summary")
    out = {}
    for i, key in enumerate(("wns_ns", "whs_ns", "wpws_ns")):
        worst, total, failed, endpoints = fields[4*i:4*i+4]
        need(float(worst) >= 0 and not float(total) and not int(failed) and int(endpoints) > 0, key)
        out[key] = float(worst)
        out[key[:-3] + "_endpoints"] = int(endpoints)
    return out


def resources(route):
    util = (route/"routed_utilization.rpt").read_text()
    out = {}
    for k in ("Slice LUTs", "Slice Registers", "Block RAM Tile", "DSPs"):
        m = re.search(r"(?m)^\| " + k + r"\s*\|\s*([\d.]+)\s*\|\s*\d+\s*\|\s*\d+\s*\|\s*(\d+)\s*\|", util)
        need(m and 0 < float(m[1]) <= int(m[2]), k)
        out[k] = dict(used=float(m[1]), available=int(m[2]))
    drc = (route/"drc.rpt").read_text()
    counts = re.findall(r"(?m)^\|\s*([\w-]+)\s*\|\s*(Warning|Advisory)\s*\|[^|\n]*\|\s*(\d+)\s*\|", drc)
    need(sum(int(n) for _, _, n in counts) == int(re.search(r"Checks found:\s+(\d+)", drc)[1]),
         "unclassified DRC, critical warning or error")
    return out, {k:int(n) for k, _, n in counts}


def inputs():
    need(root.drive.upper() == "D:" and root.name == "NNA-J4-N1" and
         all(p.resolve() == p for p in (root, rep, dst, run)), "D: isolated candidate required")
    need(sha(rep/"interface.json") == interface_sha and sha(rep/"ps-preview.json") == preview_sha,
         "unrecognized interface or preview")
    iface, preview = read(rep/"interface.json"), read(rep/"ps-preview.json")
    for p, digest in iface["contract"]["sha256"].items():
        need(sha(root/p) == digest, p)
    need(sha(run/"rtl.json") == preview["rtl_input_sha256"] and
         sha(run/"ps_only.xsa") == preview["ps_only"]["sha256"], "changed PS or PL inputs")
    log = (run/"vivado.log").read_text(errors="replace")
    guard = {"NORMAL_N1":"1'b1", "G0_SYNC_GUARD":"1'b1", "GUARDED_BUILD_ID":"1244922113"}
    for k, v in guard.items():
        values = re.findall("Parameter "+k+r" bound to: (\S+)", log)
        need(values and set(values) == {v}, (k, values))
    need(int(guard["GUARDED_BUILD_ID"]) == int(iface["candidate_build_id"], 0), "ID mismatch")
    return iface, preview, guard


def bind():
    iface, preview, guard = inputs()
    receipt = package.inspect(run)
    need(receipt == read(run/"hardware.json") and receipt["path_slacks_nonnegative"], "Vivado receipt/STA")
    route = run / receipt["artifact_dir"]
    need(route.resolve() in (run, run/"post"), "unrecognized route")
    export = route/"export"
    timing = timing_report(route)
    for k, v in receipt["checkpoint_slack_ns"].items():
        need(timing[k] == v, k)
    util, warnings = resources(route)
    xsa, bit = [export/(package.TOP+ext) for ext in (".xsa",".bit")]
    init = preview["ps_only"]["init"]
    need(init == preview["prior_xsa_reference"]["init"], "PS versus J3")
    need({k:receipt["xsa_members"][k] for k in init} == init, "PS versus preview")
    need(receipt["xsa_members"]["j3_ps.hwh"] == preview["ps_only"]["hwh"], "HWH")
    with zipfile.ZipFile(root / preview["prior_xsa_reference"]["path"]) as old:
        need(sha(Path(old.filename)) == preview["prior_xsa_reference"]["sha256"] and
             package.bit_identity(old.read(bit.name)) != receipt["configuration"], "unexpected r03 bit")
    hw = {k:iface[k] for k in ("input_commit", "contract", "candidate_build_id", "platform",
                               "device", "profile", "registers", "production_build_allowlist")}
    hw.update(stage="N1", version="NNA-J4-N1-v1", paired_scope="native XSA with its embedded bitstream only",
              interface_sha256=interface_sha, ps_preview_sha256=preview_sha,
              bitstream=info(bit, dst/bit.name), xsa=info(xsa, dst/xsa.name),
              configuration=receipt["configuration"], ps7_init_sha256=init,
              hwh_sha256=receipt["xsa_members"]["j3_ps.hwh"], synthesis_bindings=guard,
              guard_source_sha256=receipt["source_sha256"], physical_build=info(run/"hardware.json"),
              flow="Vivado 2025.2", physical_evidence={p:info(route/p) for p in evidence},
              route=receipt["artifact_dir"], routed_nets=receipt["routed_nets"], resources=util,
              timing=timing, stages=receipt["timing"], drc_warnings=warnings,
              vivado_critical_warnings=receipt["critical_warnings"],
              scope="Constrained endpoints only. No timing guarantee for asynchronous or excluded paths.",
              linux_candidate=None, user_accepted=False, board_tested=False, hardware_executed=False,
              authorized=False, hardware_accessed=False, deployable=False, expected_clock_hz=100000000,
              hold=iface["handoff"]["not_proven"], packaging_script=info(Path(__file__).resolve()))
    return hw, (xsa, bit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="create immutable local files once")
    args = parser.parse_args()
    hw, parts = bind()
    manifest = rep/"hardware.json"
    files = {dst/p.name:p.read_bytes() for p in parts}
    files[manifest] = encode(hw)
    if args.publish:
        dst.mkdir(parents=True, exist_ok=True)
        for p, blob in files.items():
            need(not p.exists() or p.read_bytes() == blob, "preserve existing file "+str(p))
        for p, blob in files.items():
            if not p.exists():
                with p.open("xb") as f:
                    f.write(blob)
    for p, blob in files.items():
        need(p.read_bytes() == blob, p)
        print(sha(p), p.relative_to(root))
    print("N1_HARDWARE_PAIR_OK", hw["timing"], "deployable=false")


if __name__ == "__main__":
    main()
