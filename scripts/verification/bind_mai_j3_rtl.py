#!/usr/bin/env python3
"""Bind offline CLI receipts and raw traces to the same hardware build inputs."""
from pathlib import Path
import argparse
import json
import re
import sys
import struct

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/build"))
import run_mai_j3 as hw

REPORT = ROOT / "reports/J3/20261214-navigator"
need, sha = hw.require, hw.sha


def path_ref(path):
    return {"path": path.relative_to(ROOT).as_posix(), "sha256": sha(path)}


def checked(folder):
    obj = json.loads((folder/"result.json").read_bytes())
    need(obj["status"] == "PASS" and obj["deployable"] is False, str(folder))
    for k,v in obj["source_sha256"].items():
        need(sha(ROOT/k) == v, k)
    for k,v in obj.get("log_sha256", {}).items():
        need(sha(folder/k) == v, str(folder/k))
    if "trace_sha256" in obj:
        need(sha(folder/"xsim.log") == obj["trace_sha256"], "PD trace")
    return obj


def collect(run):
    rev = run[1:]
    src = hw.inputs()
    need(src == json.loads((ROOT / "build/j3" / run / "rtl.json").read_bytes()), "different hardware snapshot")
    folder = ROOT / "build/j2-verify"
    expected_id = json.loads((REPORT/(run+".json")).read_bytes())["candidate_build_id"]
    result = dict(deployable=False, board_tested=False, build_id=expected_id, run=run,
                  timing_reference="BFM cycles from PL launch; overlapping events; no CPU timebase",
                  calibration="simulated DDR readiness and EMIO witness; no PS7, GIC, Linux cache or clock measurement",
                  source_sha256=src, regression={}, links={})
    for key, path in {
        "base": folder / ("j3-base"+rev), "guard": folder / ("j3-compat"+rev),
        "pd_single": ROOT / ("build/pd03/j3-single"+rev), "pd_dual": ROOT / ("build/pd03/j3-p1"+rev),
    }.items():
        obj = checked(path)
        fields = {k:obj[k] for k in ("edges","guards","descriptors","extra","config","suite") if k in obj}
        result["regression"][key] = dict(receipt=path_ref(path/"result.json"), trace=path_ref(path/"xsim.log"),
                                         cases=len(obj.get("cases",obj.get("trace",[]))), **fields)
    for label, count in (("ffn3",1),("out",1),("seam",2),("split_all",8),("last_hp2",8)):
        path = folder / ("j3-link"+rev+"-ordered") / label
        obj = checked(path)
        log = (path/"xsim.log").read_text(errors="replace")
        need(log.count("J3_IDENTITY pre_write=1 hashes=8 limits=16 disarmed=1") == 1, "identity/read order")
        need(obj["candidate_id"] == expected_id and len(obj["tiles"]) == count and
             sha(path/"link.sv") == obj["generated_bench_sha256"], "bench mismatch")
        for src_name in src:
            if src_name.endswith(".sv") and not src_name.endswith("navigator_mai_j3.sv"):
                need(obj["source_sha256"].get(src_name) == src[src_name], src_name)
        need(sha(path/"result.i32le") == obj["output_sha256"], "output changed")
        if label == "seam":
            values = struct.unpack("<17i", (path/"result.i32le").read_bytes())
            need(values == (40778627,) + (0,)*14 + (-1280,892), "seam mismatch")
        for i,tile in enumerate(obj["tiles"],1):
            t,w,k = tile["terminal"], tile["wire"], tile["ticks"]
            if label == "last_hp2" and i == count:
                need(t[2:4] == [15,0] and t[13:15] == [4,1] and k["vis"] == k["ack"] == -1
                     and w["cause"] == 7 and w["aw"] == w["w"] == w["b"] == 0
                     and (path/"result.i32le").read_bytes() == b"unpublished", "failed tile exposed")
            else:
                need(0 <= k["r"] <= k["vis"] < k["irq"] < k["ack"] <= k["end"] and
                     k["pd"] <= k["vis"] and k["b"] <= k["vis"] and t[2:4] == [0,63] and
                     t[13:15] == [1,0] and t[7:13:2] == t[8:13:2] and
                     t[4:7] == [8*w["r0"],8*w["r2"],8*w["w"]] and w["aw"] == w["w"] == w["b"],
                     f"unretired {label} {i}")
        result["links"][label] = dict(receipt=path_ref(path/"result.json"), trace=path_ref(path/"xsim.log"),
            **{k:obj[k] for k in ("worker","worker_sha256","inputs","output_sha256","tiles","workload","handoff")})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default="r02")
    parser.add_argument("--record", action="store_true", help="create a fresh receipt, never overwrite")
    args = parser.parse_args()
    need(re.fullmatch("r[0-9]{2}", args.run) and args.run >= "r02", "invalid revision")
    target = REPORT / (args.run+"-rtl-ordered.json")
    result = collect(args.run)
    if args.record:
        hw.save(target, result)
    need(json.loads(target.read_bytes()) == result, "receipt drift")
    print("J3_RTL_BOUND", sha(target), "5 links, 4 compatibility suites, offline only")


if __name__ == "__main__":
    main()
