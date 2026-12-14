#!/usr/bin/env python3
"""Read only the existing Bee R5 CLI replay and the matched NNA r03 RTL campaign."""
from pathlib import Path
import argparse
import hashlib
import json

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT/"reports/J3/20261214-navigator"
BEE = ROOT.parent/"Bienenstock-J3/build/j3"
PEER = BEE/"evidence/compare-r03-r5-q"
ORDERED = REPORT/"r03-rtl-ordered.json"


def need(ok, what):
    if not ok:
        raise ValueError(what)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def collect():
    x = read(PEER/"report.json")
    y = read(ORDERED)
    need(x["revision"] == y["run"] == "r03" and x["build_id"] == y["build_id"] == "0x4a330003"
         and x["ordered_sha256"] == sha(ORDERED), "pair identity")
    need(x["deployable"] is x["board_tested"] is x["model_execution_with_j3_rtl"] is False
         and y["deployable"] is y["board_tested"] is False, "offline scope")
    need(sha(BEE/"preview-r5/driver-mock/driver-mock/bee-matrix-v2-mock.exe") == x["binary"],
         "different mock binary")
    need(sha(BEE/"pair/cross-link-r03.py") == x["source"], "different peer source")
    names = {"out","ffn3","seam","split_all","last_hp2"}
    need(set(x["cases"]) == set(y["links"]) == names, "missing or extra case")
    results = {}
    total = 0
    for label in sorted(names):
        case, rtl = x["cases"][label], y["links"][label]
        run = ROOT/"build/j2-verify/j3-link03-ordered"/label
        for key, source, filename in (("xsim","receipt","result.json"),("trace","trace","xsim.log")):
            need(case[key] == rtl[source] and sha(run/filename) == case[key]["sha256"], label+" receipt")
        need(case["worker"] == rtl["worker"] and case["logical"] == rtl["inputs"]["logical"] and
             case["input_sha256"] == rtl["inputs"]["sha256"], label+" inputs/state")
        left, right = PEER/(label+".i32le"), run/"result.i32le"
        need(sha(right) == rtl["output_sha256"], label+" changed RTL bytes")
        n = case["elements_compared"]
        if label == "last_hp2":
            need(n == 0 and case["output_sha256"] is None and case["failure_sentinels_preserved"] is True
                 and left.read_bytes() == b"bee-j3-not-published" and right.read_bytes() == b"unpublished",
                 "partial output exposed")
            w = case["worker"]
            need(w["ok"] is False and w["isolated"] == 1 and w["published"] == 0 and
                 w["issues"] == 8 and w["confirmed"] == 7 and rtl["tiles"][-1]["ticks"]["ack"] == -1,
                 "failure acknowledged")
        else:
            need(n == rtl["inputs"]["elements"] and n*4 == left.stat().st_size and
                 case["output_sha256"] == case["input_sha256"][2] == sha(left) and
                 left.read_bytes() == right.read_bytes() and case["worker"]["published"] == 1,
                 label+" different successful outputs")
        results[label] = dict(elements=n, mock_sha256=sha(left), rtl_sha256=sha(right),
                              published=case["worker"]["published"], isolated=case["worker"]["isolated"])
        total += n
    need(total == 18674, "unexpected campaign")
    return dict(ordered=sha(ORDERED), peer=sha(PEER/"report.json"), peer_mock=x["binary"], results=results,
                elements=total, deployable=False, board_tested=False, model_execution_with_j3_rtl=False,
                scope="Re-read of distinct Bee R5 simulated CLI and r03 XSim with frozen J2 worker",
                checker=sha(Path(__file__)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    got = collect()
    out = REPORT/"r03-r5.json"
    if args.record:
        with out.open("x", encoding="utf-8", newline="\n") as f:
            json.dump(got, f, sort_keys=True, indent=2)
            f.write("\n")
    need(got == read(out), "peer evidence drift")
    print("J3_R03_R5_BOUND", sha(out), "18674 integers, failed tile unpublished")


if __name__ == "__main__":
    main()
