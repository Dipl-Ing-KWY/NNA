#!/usr/bin/env python3
"""Read-only, same-machine N3 pairing. No target, service or programming tool."""
from pathlib import Path
import hashlib
import json
import subprocess as sp
import sys

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/J4/20261215-board"
RUN = ROOT / "build/j2-verify/n3-normal06"
VERIFY = ROOT / "build/n3-verify"
SCHEMA = "6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e"
PAIR = "a3e002d040aa4eab22f8e9c61dee654120d5d7aa17266f853729108949d45a1d"
SESSION = "898fe000b94ea5ff315120a26e717e02066b5e7c6e224b109377658daf8f680f"


def need(ok, what):
    if not ok:
        raise ValueError(what)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def review(name, *args):
    return json.loads(sp.check_output([sys.executable, "-I", "-B",
                      str(Path(__file__).with_name(name)), *args], cwd=ROOT))


def check():
    pair_path = REPORT / "boot-05-fit-05.json"
    need(sha(pair_path) == PAIR, "wrong pairing")
    pair = read(pair_path)
    need(review("review_mai_n3_boot.py", "--boot", "boot-05", "--fit", "fit-05",
                "--module", "module-driver-05", "--transport", "transport-328939de") == pair,
         "peer bytes changed")
    hw = read(REPORT / "hardware.json")
    profile = read(REPORT / "platform-contract.json")
    need(sha(REPORT / "hardware.json") == pair["hardware_sha256"] and
         sha(REPORT / "platform-contract.json") == pair["platform_contract"] and
         sha(ROOT / "contracts/mai_v2_j13/schema.json") == SCHEMA == hw["schema_sha256"] and
         sha(ROOT / "reports/J1/20261214-j13-errata/MAI-v2-J1.3-E1.md") == hw["E1_sha256"] and
         hw["candidate_build_id"] == pair["build_id"] == profile["candidate_build_id"] and
         not profile["approved_build_ids"] and not hw["production_build_allowlist"], "unsafe identity")
    need(pair["linux"]["status"] == "disabled" and not pair["linux_authorized"] and
         pair["boot_receipt_fit_matches"] and pair["same_as_transport_source"], "unexpected pairing")
    paths = read(REPORT / "native-paths.json")
    need(review("review_mai_n3_paths.py") == paths and paths["afi_bits_matched"] == 50 and
         paths["dcp_sha256"] == sha(ROOT / "build/j3/n3b/routed.dcp"), "routed path review")
    for path, digest in hw["source_sha256"].items():
        need(sha(ROOT / path) == digest, path)
    transport = read(RUN / "transport.json")
    result = read(RUN / "result.json")
    need(sha(RUN / "result.json") == SESSION == transport["result_sha256"] ==
         sha(REPORT / "session-328939de.json") and sha(RUN / "transport.json") ==
         pair["transport_receipt"] and transport["peer_c"] == pair["linux"]["adapter_source"],
         "different transport")
    for filename, digest in result["files"].items():
        need(sha(RUN / "plane" / filename) == digest, filename)
    inp = read(RUN / "plane/inputs.json")
    need(inp["preloaded_commands"] == inp["preloaded_returns"] == 0 and
         inp["sources"]["peer_c"] == transport["peer_c"], "not a live XSim session")
    rtl = {k: v for k, v in hw["source_sha256"].items()
           if k.endswith(".sv") and not k.endswith("navigator_mai_n3.sv")}
    pins = {**inp["sources"]["wire"]["nna"], **inp["sources"]["n3"]}
    xvlog = inp["commands"]["xvlog"]
    need(len(rtl) == 17 and all(pins[k] == v and str(ROOT / k) in xvlog for k, v in rtl.items()),
         "XSim and routed inputs differ")
    independent = read(VERIFY / "n3-normal06-independent-matrix.json")
    audit = read(VERIFY / "n3-final-hardware-independent.json")
    need(independent["result_sha256"] == SESSION and independent["inputs_sha256"] ==
         sha(RUN / "inputs.json") and independent["generations"] == list(range(1, 7)) and
         independent["ack_count"] == 6 and independent["fallback"] == 0 and
         sum(case["elements"] for case in independent["cases"].values()) == result["elements"] == 12611
         and independent["status"] == "PASS_N3_INDEPENDENT_XSIM_MATRIX", "matrix oracle")
    need(audit["checker_sha256"] == sha(ROOT / "tests/mai_j4_n3/independent_n3_final_audit.py") and
         audit["criteria_sha256"] == sha(ROOT / "tests/mai_j4_n3/criteria.md") and
         audit["frames"]["source_sha256"] == transport["peer_c"] and
         audit["frames"]["frames"]["success"] == 126 and audit["frames"]["reader"]["success"] == 38 and
         audit["edge_replay"]["success"] == 84 and
         audit["normal"]["wire_sha256"] == result["files"]["wire.log"] and
         audit["normal"]["console_sha256"] == result["files"]["xsim-console.log"], "independent transport")
    # The peer references this *earlier* three-file set to avoid cyclic manifest hashes.
    bee = ROOT.parent / "Bienenstock-J4-N3"
    other = bee / "reports/J4/20261215-board"
    reply = other / "joint-crosscheck.json"
    linux = other / "linux-candidate.json"
    need(sha(reply) == "dca65ee082f5203bf626a7617ae32a4aff6db2f877cb79b5c54baeb64f865791", "unexpected peer reply")
    cross = read(reply)
    need(cross["linux_candidate_sha256"] == sha(linux), "peer package digest")
    peer = read(linux)
    need(cross["published"] == result["published"] and cross["real_fallbacks"] is None and
         len(cross["peer"]) == 3 and all(sha(REPORT / name) == d for name, d in cross["peer"].items()),
         "peer bound another session")
    need(len(cross["same_bytes"]) == 38 and
         all(sha(RUN / name) == d for name, d in cross["same_bytes"].items()), "matrix byte mismatch")
    need(all(sha(bee / "build/n3" / name) == d for name, d in peer["receipts"].items()), "peer receipts")
    meta = pair["linux"]
    payload = meta["fit_payloads"]
    parts = pair["partitions"]
    need(peer["sha256"] == {
        "BOOT.BIN": pair["boot_bin"], "FIT": payload["image.ub"], "XSA": hw["xsa"]["sha256"],
        "bit": hw["bitstream"]["sha256"], "board_source": transport["peer_c"]["bee_board.c"],
        "boot.scr.review": payload["boot.scr.review"], "control_dtb": parts[3]["file_sha256"],
        "driver": meta["inspected_module"], "dtb": payload["system.dtb"], "fsbl": parts[0]["file_sha256"],
        "kernel": meta["kernel"], "ramdisk": payload["ramdisk.cpio.gz"], "u_boot": parts[2]["file_sha256"],
        "worker": meta["worker"]}, "PS and PL package mismatch")
    need(not peer["authorized"] and not peer["application_pl_ready"] and not peer["boot"]["automatic_module_load"]
         and peer["boot"]["dt_status"] == "disabled" and peer["candidate_build_id"] == pair["build_id"]
         and peer["schema_sha256"] == SCHEMA and peer["E1_sha256"] == hw["E1_sha256"]
         and peer["hardware_manifest_sha256"] == pair["hardware_sha256"]
         and peer["contract_sha256"] == pair["platform_contract"], "peer scope")
    for obj in [hw, profile, pair, paths, transport, result, peer, cross]:
        need(not obj["deployable"] and not obj["hardware_executed"], "evidence class")
    return dict(status="HOLD", deployable=False, hardware_executed=False, user_accepted=False,
                check="MATCHED_OFFLINE_BYTES_AND_XSIM_ONLY", build_id=pair["build_id"],
                contract=profile["contract"], schema_sha256=SCHEMA, E1_sha256=hw["E1_sha256"],
                boot_fit_receipt_sha256=PAIR, session_sha256=SESSION,
                hardware_sha256=pair["hardware_sha256"], contract_sha256=pair["platform_contract"],
                boot_bin=pair["boot_bin"], image_ub=pair["linux"]["fit_payloads"]["image.ub"],
                bit=hw["bitstream"]["sha256"], xsa=hw["xsa"]["sha256"], rtl_inputs=len(rtl),
                hashes={p.relative_to(ROOT).as_posix(): sha(p) for p in [
                    REPORT / "observer-peer-review-07.json", REPORT / "native-paths.json",
                    VERIFY / "n3-normal06-independent-matrix.json", VERIFY / "n3-final-hardware-independent.json",
                    RUN / "transport.json", Path(__file__).resolve()]},
                linux_candidate_sha256=sha(linux), crosscheck_sha256=sha(reply), matched_matrix_files=38,
                paired_component_hashes=peer["sha256"], matched_receipts=len(peer["receipts"]),
                blockers=profile["hold"][:-1] + ["Inspection set paired. Approved Linux provider and release review absent."],
                simulated={"logical": 5, "physical": 6, "ack": 6, "fallback": 0, "elements": 12611},
                real_matrix=None, real_fallback=None, real_asr=None)


if __name__ == "__main__":
    print(json.dumps(check(), indent=2, sort_keys=True))
