#!/usr/bin/env python3
"""Read-only after --record. Requires both original offline workspaces and review logs."""
from pathlib import Path
import argparse
import json
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"scripts/verification"))
import pair_mai_j3 as joint
import bind_mai_j3_rtl as rtl
import crosscheck_mai_j3 as peer

sha, need, read = joint.sha, joint.require, joint.read
REPORT = joint.REPORT
CHECKS = ROOT/"build/j3-check"
PHYSICAL = ROOT/"build/j3/r03"
INDEX = REPORT/"review-evidence.json"
ARCHIVE = joint.STAGE/"r03-post-evidence.zip"
MATCHED = joint.LINUX.parent/"pair-receipt-matched.json"


def audit():
    pair = joint.make("r03", True, True, False)
    need(pair == read(joint.OUTPUT) and pair["status"] == "MATCHED_DISABLED_OFFLINE" and
         pair["cross_checked"] is True and pair["deployable"] is False, "joint pairing")
    matched = read(MATCHED)
    need(matched["peer_manifest_sha256"] == sha(joint.OUTPUT) and
         matched["linux_sha256"] == sha(joint.LINUX) and matched["peer_bytes_current"] is True and
         matched["in_memory_cross_checked"] is True and matched["hardware_executed"] is False,
         "peer has not confirmed these bytes")
    need(rtl.collect("r03") == read(REPORT/"r03-rtl-ordered.json"), "RTL receipt")
    need(peer.collect() == read(REPORT/"r03-r5.json"), "R5 comparison")
    checked = 0

    def files(obj):
        nonlocal checked
        if isinstance(obj, dict):
            if {"path","sha256"} <= obj.keys() and isinstance(obj["sha256"], str):
                path = (ROOT/obj["path"]).resolve(strict=True)
                need(any(base in path.parents for base in (ROOT, joint.BEE, ROOT.parent/"Bienenstock-J2"))
                     and sha(path) == obj["sha256"], "reference drift " + str(path))
                checked += 1
            for k in obj.values():
                files(k)
        elif isinstance(obj, list):
            for k in obj:
                files(k)

    files(pair)
    oracle = read(CHECKS/"final-lf-r03-full-01/oracle-report.json")
    need(oracle["status"] == "PASS" and oracle["elements_total"] == 18674 and
         oracle["binding_checks"] == 234 and oracle["binding_mismatches"] == [] and
         oracle["failure_is_fail_closed"] and len(oracle["negative_mutation_checks"]) == 3 and
         all(oracle["negative_mutation_checks"].values()), "integer or quarantine check")
    mmio = read(CHECKS/"final-lf-r03-mmio-01/summary.json")
    need(mmio["status"] == "PASS" and mmio["cases"] == 14 and mmio["differences"] == [] and
         mmio["current_source_sha256"] == sha(ROOT/"pl/rtl/control/mai_j2_mmio.sv"), "MMIO comparison")
    w = read(CHECKS/"final-lf-r03-w0-02/summary.json")
    need(w["all_pass"] and {row["prepare_size"] for row in w["results"]} == {0,1} and
         sha(ROOT/"tests/mai_j3/tb_w0_prepare.sv") == w["testbench_sha256"] and
         sha(ROOT/"pl/rtl/control/matrix_w0_panel_read.sv") == w["dut_sha256"], "W0 preparation")
    for row in w["results"]:
        path = CHECKS/"final-lf-r03-w0-02"/("prepare_"+str(row["prepare_size"]))
        need(row["log_sha256"] == sha(path/"vvp.log") and row["compile_sha256"] == sha(path/"compile.log")
             and not row["sim_rc"] and not row["compile_rc"], "W0 test log")
    reject = read(CHECKS/"id-reject03/result.json")
    need(reject["status"] == "REJECTED_BEFORE_WRITES" and reject["actual"] == pair["candidate_build_id"]
         and sha(CHECKS/"id-reject03/xsim.log") == reject["log"], "identity rejection")
    audit = read(CHECKS/"final-r03-physical-01/audit.json")
    bad = read(CHECKS/"final-r03-bit-mismatch-01/audit.json")
    need(audit["manifest"]["sha256"] == pair["hardware"]["sha256"] and audit["status"] == "PASS"
         and len(audit["checks"]) == 20 and all(c["status"] == "PASS" for c in audit["checks"]),
         "physical review")
    need(bad["status"] == "FAIL" and {c["name"] for c in bad["checks"] if c["status"] == "FAIL"} ==
         {"bit_paired_in_xsa","manifest_binds_navigator_mai_j3.bit"}, "bit mismatch not detected")
    tree = (PHYSICAL/"clock_review/clock_tree.tsv").read_text().splitlines()
    loads = [s for s in tree if s.startswith("LOAD\tBUFGCTRL_X0Y17\t")]
    need(len(loads) == 2 and any(s.endswith("a_high/row_bank[0].mem_reg/CLKARDCLK") for s in loads)
         and any(s.endswith("FCLK_CLK_0_BUFG/I") for s in loads), "clock tree change")
    for path in (PHYSICAL/"post/routed_timing.rpt", PHYSICAL/"clock_review/reopened_timing.rpt",
                 CHECKS/"final-r03-physical-01/reopen/timing.rpt"):
        text = path.read_text()
        need(re.search(r"^\s*0\.023\s+0\.000\s+0\s+50134\s+0\.036\s+0\.000\s+0\s+50134"
                       r"\s+3\.870\s+0\.000\s+0\s+12938\s*$", text, re.M), "timing mismatch")
    text = (PHYSICAL/"post/routed_timing.rpt").read_text()
    need(text.count("Timing Exception:       False Path") == 2 and
         len(re.findall(r"^(?:Max|Min) Delay\s+96 Endpoints", text, re.M)) == 2, "boundary change")
    q = read(ROOT/pair["qemu_evidence"]["receipt"]["path"])
    need(q["load_unload"] == 2 and q["hardware_executed"] is False and q["deployable"] is False and
         q["test_dtb"] == pair["dtb"]["sha256"] and q["sha256"]["linux/bee_matrix2_no_proof.ko"]
         == pair["driver"]["sha256"] and len(q["sdk"]) == 2 and
         all(x["execute"] == x["read"] == "refused" and x["reason"] == "NO_PROOF" for x in q["sdk"]),
         "QEMU refusal")
    log = (ROOT/pair["qemu_evidence"]["log"]["path"]).read_text(errors="strict")
    need(log.count("PASS qemu negative checks=8 residual_failures=0") == 2 and
         "BEE3_TEST_ONLY_END" in log, "guest log")
    return dict(matched_file_refs=checked, peer_confirmation=sha(MATCHED), peer_source=sha(joint.LINUX),
                pair_sha256=sha(joint.OUTPUT), route_input=pair["routed_dcp_sha256"],
                inputs_verified=True, user_accepted=False, board_tested=False, deployable=False,
                clock_replica_direct_loads=loads, reset_exceptions=1, emio_unconstrained=96,
                review_tool=sha(Path(__file__)))


def evidence():
    files = set()
    for path in [PHYSICAL, PHYSICAL/"post", PHYSICAL/"post/export", PHYSICAL/"clock_review",
                 CHECKS/"final-lf-r03-full-01",CHECKS/"final-lf-r03-mmio-01",CHECKS/"final-lf-r03-w0-02",
                 CHECKS/"final-r03-physical-01",CHECKS/"final-r03-physical-01/reopen",
                 CHECKS/"final-r03-bit-mismatch-01",CHECKS/"platform-r02-03",CHECKS/"writer-fault-edge-05",
                 CHECKS/"id-reject03",CHECKS/"final-lf-r03-w0-02/prepare_0",CHECKS/"final-lf-r03-w0-02/prepare_1"]:
        files.update(p for p in path.iterdir() if p.is_file() and
                     p.suffix in (".rpt",".tsv",".log",".json",".tcl"))
    for name in ("r03-rtl-ordered.json","paired-manifest.json","interface.json","r03.json","r03-r5.json","routes.json"):
        files.add(REPORT/name)
    for path in (ROOT/"build/j2-verify/j3-base03",ROOT/"build/j2-verify/j3-compat03",
                 ROOT/"build/pd03/j3-single03",ROOT/"build/pd03/j3-p103",
                 *(ROOT/"build/j2-verify/j3-link03-ordered").glob("*")):
        if path.is_dir():
            files.update(p for p in path.iterdir() if p.is_file() and
                         (p.suffix in (".log",".i32le") or p.name in ("link.sv","result.json")))
    for name in ("r01","r02"):
        path = ROOT/"build/j3"/name
        files.update(path/k for k in read(REPORT/"routes.json")["runs"][int(name[-1])-1]["sha256"])
    return {p.relative_to(ROOT).as_posix():sha(p) for p in sorted(files)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="one-time creation of the NNA evidence ZIP")
    args = parser.parse_args()
    facts, expected = audit(), evidence()
    if args.record:
        need(not INDEX.exists() and not ARCHIVE.exists(), "preserve prior review")
        with zipfile.ZipFile(ARCHIVE,"x",compression=zipfile.ZIP_DEFLATED) as z:
            for name in sorted(expected):
                entry = zipfile.ZipInfo(name,(2026,12,15,0,0,0))
                z.writestr(entry,(ROOT/name).read_bytes(),compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(ARCHIVE) as z:
        need(len(z.namelist()) == len(expected) and set(z.namelist()) == set(expected), "archive entries")
        for name in expected:
            need(z.read(name) == (ROOT/name).read_bytes(), "review bytes " + name)
    result = dict(facts=facts, zip=joint.ref(ARCHIVE), files=expected)
    if args.record:
        joint.hw.save(INDEX, result)
    need(read(INDEX) == result, "review drift")
    print("J3_REVIEW_MATCH", facts["matched_file_refs"], "file references,", len(expected),
          "evidence files", sha(ARCHIVE), "deployable=false")


if __name__ == "__main__":
    main()
