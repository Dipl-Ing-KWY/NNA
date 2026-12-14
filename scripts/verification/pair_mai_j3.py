#!/usr/bin/env python3
"""Bind a single disabled local hardware/Linux record. Never deploy or enable."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import sys
import zipfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/build"))
import run_mai_j3 as hw
import package_mai_j3 as pkg
sys.path.insert(0, str(ROOT / "scripts/verification"))
import report_mai_j3 as physical

REPORT = ROOT / "reports/J3/20261214-navigator"
BEE = ROOT.parent / "Bienenstock-J3"
LINUX = BEE / REPORT.relative_to(ROOT) / "linux-candidate.json"
STAGE = ROOT / "artifacts/local/J3"
OUTPUT = REPORT / "paired-manifest.json"
IFACE_SHA = "e3bba26f3056fb8d529c43595f3f9f08f323deaff8c47ec73c4ea060b41793e7"
PS_SHA = "3b261fbe098730bb323d24d70b401f551ffc435444d240343b6682f755101aee"
require, sha = hw.require, hw.sha


def read(p):
    return json.loads(p.read_bytes())


def ref(path):
    return dict(path=os.path.relpath(path, ROOT).replace("\\", "/"), sha256=sha(path), bytes=path.stat().st_size)


def digest_member(z, name):
    return hashlib.sha256(z.read(name)).hexdigest()


def topology(z):
    raw = z.read("j3_ps.hwh")
    stripped, n = re.subn(rb'(<EDKSYSTEM [^>]*?) TIMESTAMP="[^"]+"', rb'\1', raw, count=1)
    require(n == 1, "unexpected HWH root")
    return {"sha256": hashlib.sha256(raw).hexdigest(),
            "exclude_root_timestamp_only": hashlib.sha256(stripped).hexdigest()}


def linux_file(entry):
    path = (BEE / entry["path"]).resolve(strict=True)
    require(any(base.resolve() in path.parents for base in (BEE, ROOT.parent / "Bienenstock-J2")),
            "unexpected Linux input location")
    require(sha(path) == entry["sha256"] and entry.get("bytes", path.stat().st_size) == path.stat().st_size,
            f"Linux bytes changed: {path}")
    return {**entry, **ref(path)}


def bind_linux(record, linux):
    require(linux["stage"] == "J3" and linux["deployable"] is False and
            linux["production_build_allowlist"] == [] and linux["user_accepted"] is False and
            linux["hardware_executed"] is False and linux["boot_image"] is None, "unsafe Linux record")
    require(linux["interface"]["sha256"] == IFACE_SHA and linux["nna_base"] == record["source"]["base"] and
            linux["contract"] == record["contract"] and linux["ps_only"]["sha256"] == PS_SHA and
            linux["ps7_init_sha256"] == record["ps_only"]["members"]["ps7_init.c"], "different inputs")
    require(linux["nna_revision"] == record["revision"] and
            linux["candidate_build_id"] == record["candidate_build_id"], "Linux targets another candidate")
    require(linux["dtb"]["status"] == "disabled" and linux["driver"]["state"] == "NO_PROOF" and
            linux["driver"]["compatible_allowlist"] == [] and
            linux["driver"]["kernel_release"] == linux["kernel"]["release"], "unsafe driver or wrong kernel")
    for key in ("dtb", "kernel", "driver", "ps_only_fsbl"):
        record[key] = linux_file(linux[key])
    record["sdk"] = {k: linux_file(linux["sdk"][k]) for k in ("library", "probe", "receipt")}
    record["linux_source_snapshot"] = linux_file(linux["source_snapshot"])
    record["software_revision"] = linux["software_revision"]
    record["linux_source_base"] = linux["bienenstock_base"]
    record["linux_source_tree"] = linux["input_tree"]
    record["j4_offline_preview"] = linux_file(linux["j4"]["offline_preview"])
    record["build_inputs"] = linux_file(linux["dependencies"]["build_inputs"])
    require(linux["j4"]["executed"] is False, "non-offline manifest")
    record["qemu_evidence"] = {k: linux_file(linux["qemu"][k]) for k in ("receipt","log","module_build")}
    require(bool(linux.get("xsa")) == bool(linux.get("bitstream")), "incomplete peer hardware hashes")
    if linux.get("xsa"):
        for key in ("xsa", "bitstream"):
            require(record[key] and linux[key]["sha256"] == record[key]["sha256"] and
                    linux[key]["path"] == record[key]["path"], "peer hardware mismatch: " + key)
        require(linux.get("pl_timing") == record["timing"], "timing mismatch")
        record["fsbl"] = linux_file(linux["fsbl"])
        require(record["fsbl"]["sha256"] == record["ps_only_fsbl"]["sha256"], "unexpected FSBL")
        record["cross_checked"] = True
    else:
        require(linux.get("fsbl") is None, "unpaired boot firmware")
    record["linux_candidate"] = {**ref(LINUX), "status": linux["status"]}
    require(read(LINUX) == linux, "Linux contribution changed during pairing")


def make(run, include_hw, include_linux, publish):
    iface = REPORT / "interface.json"
    ps = STAGE / "navigator_mai_j3_ps_only.xsa"
    require(sha(iface) == IFACE_SHA and sha(ps) == PS_SHA, "unexpected PS handoff")
    data = read(iface)
    delta = REPORT / (run + ".json")
    update = read(delta)
    require(update["input_interface_sha256"] == IFACE_SHA and update["revision"] == run and
            update["deployable"] is False and update["production_build_allowlist"] == [], "invalid revision")
    folder = ROOT / "build/j3" / run
    sources = hw.inputs()
    require(sources == read(folder / "rtl.json"), "different hardware sources")
    build_id = update["candidate_build_id"]
    text = (ROOT / "pl/rtl/integration/mai_j3_plane.sv").read_text()
    require(re.findall(r"GUARDED_BUILD_ID\(32'h([0-9a-f]{8})\)", text) == [build_id[2:]], "BUILD_ID mismatch")
    with zipfile.ZipFile(ps) as z:
        require(z.testzip() is None and not any(k.endswith(".bit") for k in z.namelist()), "PS-only archive")
        members = {k: digest_member(z, k) for k in z.namelist()}
        topology_hashes = {"shared_preview":topology(z)}
    with zipfile.ZipFile(folder / "ps_only.xsa") as z:
        topology_hashes["build_preview"] = topology(z)
        for k in ("ps7_init.c", "ps7_init.h", "ps7_init.tcl"):
            require(members[k] == digest_member(z, k), "different PS initialization")
    record = dict(stage="J3", revision=run, status="PS_METADATA_ONLY", deployable=False, user_accepted=False,
                  hardware_executed=False, cross_checked=False, production_build_allowlist=[],
                  contract=data["contract"], interface={"path": iface.relative_to(ROOT).as_posix(), "sha256": IFACE_SHA},
                  revision_record=ref(delta), candidate_build_id=build_id, handoff=ref(ROOT / "docs/j3/HANDOFF.md"),
                  source=dict(base=data["input_commit"], sha256=sources, command=ref(folder / "command.json"),
                              verifier=ref(Path(__file__)), launcher=ref(ROOT / "scripts/build/run_mai_j3.py")),
                  rtl=ref(REPORT/(run+"-rtl-ordered.json")), topology=topology_hashes,
                  build_preview=ref(folder/"ps_only.xsa"), vivado="2025.2 SW 6299465", ps_only={**ref(ps), "members": members, "has_bitstream": False},
                  xsa=None, bitstream=None, dtb=None, kernel=None, driver=None, fsbl=None, boot_image=None,
                  linux_candidate=None, linux_expected=os.path.relpath(LINUX,ROOT).replace("\\","/"),
                  blockers=data["handoff"]["not_proven"] + ["exclusive pool, persistent epoch and trusted platform",
                      "boot image, recovery and joint user acceptance"],
                  rollback=["unchanged CPU-only dual-core GE_PS and SSH", "separate W3-P1 and WR4.5"],
                  j4_plan=ref(ROOT / "docs/j3/J4_CHECKLIST.md"))
    regression = read(REPORT / (run+"-rtl-ordered.json"))
    require(regression["build_id"] == build_id and regression["source_sha256"] == sources and
            regression["deployable"] is False, "simulation/hardware mismatch")
    for name, value in data["contract"]["sha256"].items():
        require(sha(ROOT / name) == value, "contract drift")
    record["source"]["packager"] = ref(pkg.PACKAGE)
    record["source"]["export_tcl"] = ref(pkg.EXPORT)
    require(read(folder / "command.json")["script"] in {record["source"][k]["sha256"]
            for k in ("launcher", "packager")}, "launcher drift")
    if include_hw:
        summary = pkg.inspect(folder)
        require(summary == read(folder / "hardware.json"), "hardware evidence mismatch")
        for key in ("ps7_init.c", "ps7_init.h", "ps7_init.tcl"):
            require(members[key] == summary["xsa_members"][key], "PS-only and implemented XSA mismatch")
        active = folder / summary["artifact_dir"]
        record["physical_variant"] = summary["artifact_dir"]
        with zipfile.ZipFile(active / "export" / (hw.TOP+".xsa")) as z:
            topology_hashes["with_bit"] = topology(z)
        for key, name in (("xsa", hw.TOP + ".xsa"), ("bitstream", hw.TOP + ".bit")):
            out = STAGE / name
            src = active / "export" / name
            require(sha(src) == summary["sha256"][name], "export drift: " + name)
            record[key] = dict(path=out.relative_to(ROOT).as_posix(), sha256=sha(src),
                               bytes=src.stat().st_size)
            if not publish or out.exists():
                require(out.resolve() == out and ref(out) == record[key], "staged file mismatch: " + name)
        record["hardware"] = ref(folder / "hardware.json")
        record["routed_dcp_sha256"] = summary["sha256"]["routed.dcp"]
        record["path_slacks_nonnegative"] = summary["path_slacks_nonnegative"]
        record["verified_on_board"] = False
        record["configuration"] = summary["configuration"]
        joint = read(REPORT/"r03-r5.json")
        require(joint["ordered"] == record["rtl"]["sha256"] and joint["deployable"] is False and
                joint["board_tested"] is False and joint["elements"] == 18674 and
                joint["peer"] == sha(BEE/"build/j3/evidence/compare-r03-r5-q/report.json"),
                "cross-check drift")
        record["r5_simulation"] = ref(REPORT/"r03-r5.json")
        record["reports"] = ref(REPORT/"routes.json")
        runs = read(REPORT/"routes.json")
        selected_run = run if summary["artifact_dir"] == "." else run + "/" + summary["artifact_dir"]
        chosen = [r for r in runs["runs"] if r["run"] == selected_run]
        require(runs["selected"] == selected_run and len(chosen) == 1 and
                runs["deployable"] is runs["board_tested"] is runs["accept"] is False and
                chosen[0] == physical.one(selected_run) and
                runs["source"] == sha(ROOT/"scripts/verification/report_mai_j3.py") and
                chosen[0]["nonnegative_timing"] == record["path_slacks_nonnegative"] and
                all(summary["sha256"].get(k) == v for k,v in chosen[0]["sha256"].items()),
                "inconsistent physical evidence")
        record["signoff"] = dict(accepted=False, board_clock_measured=False,
                                 timing=chosen[0]["timing"], check_timing=chosen[0]["checks"],
                                 resources=chosen[0]["resources"], drc=chosen[0]["drc"],
                                 methodology=chosen[0]["methodology"], cdc_external_verified=False)
        record["source"]["checkpoint_export_command"] = ref(active / "export/command.json")
        if "refinement" in summary:
            record["source"]["refine_tcl"] = ref(pkg.REFINE)
            record["source"]["refine_command"] = ref(folder / "post/command.json")
        record["source"]["export_recovered"] = bool(summary["original_export_error"])
        record["timing"] = summary["timing"]
        record["status"] = "HARDWARE_ONLY_DISABLED"
        if not summary["path_slacks_nonnegative"]:
            record["blockers"].append("negative routed timing slack at 100 MHz")
    require(len({x["exclude_root_timestamp_only"] for x in topology_hashes.values()}) == 1,
            "HWH differs beyond root timestamp")
    if include_linux:
        bind_linux(record, read(LINUX))
        if record["cross_checked"]:
            record["status"] = ("MATCHED_DISABLED_OFFLINE" if record["path_slacks_nonnegative"]
                                else "MATCHED_DISABLED_TIMING_FAILED")
        elif record["xsa"]:
            record["status"] = "PENDING_LINUX_HARDWARE_RECHECK"
    return record


def publish_local(result):
    # One writer across the previous-record check, both files and final replacement.
    # Windows releases the temporary lock file even on abnormal process exit.
    lock = STAGE/".pairing.lock"
    require(os.name == "nt", "publication requires the Windows checkout")
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_TEMPORARY)
    try:
        publish_locked(result)
    finally:
        os.close(fd)


def publish_locked(result):
    # No canonical bytes are created until both the record and the old state pass.
    # Hard links from private, closed files provide no-clobber publication on NTFS.
    previous = read(OUTPUT) if OUTPUT.exists() else {}
    require(not previous or (previous.get("deployable") is False and
            previous["interface"]["sha256"] == IFACE_SHA and
            all(not previous.get(k) or result.get(k) for k in ("xsa","linux_candidate","cross_checked")) and
            all(not previous.get(k) or previous[k] == result[k] for k in ("xsa","bitstream"))),
            "refuse to overwrite another candidate or regress an established pairing")
    require(result["deployable"] is False and result["production_build_allowlist"] == [] and
            result["user_accepted"] is False and result["hardware_executed"] is False and
            result["boot_image"] is None and bool(result["xsa"]) == bool(result["bitstream"]),
            "invalid disabled candidate")
    with tempfile.TemporaryDirectory(prefix="stage-", dir=STAGE) as tmp:
        tmp = Path(tmp)
        replacements = []
        if result["xsa"]:
            selected = ROOT/"build/j3"/result["revision"]/result["physical_variant"]/"export"
            require(selected.resolve() == selected and ROOT in selected.parents, "unexpected artifact path")
            for key, name in (("xsa", hw.TOP+".xsa"), ("bitstream", hw.TOP+".bit")):
                dest = STAGE/name
                entry = result[key]
                require(entry["path"] == dest.relative_to(ROOT).as_posix(), "unexpected output path")
                if dest.exists():
                    require(dest.resolve() == dest and ref(dest) == entry, "immutable candidate conflict")
                    continue
                scratch = tmp/name
                scratch.write_bytes((selected/name).read_bytes())
                require(sha(scratch) == entry["sha256"] and scratch.stat().st_size == entry["bytes"],
                        "candidate changed while staging")
                replacements.append((scratch, dest))
        pending = tmp/"paired-manifest.json"
        hw.save(pending, result)
        require((read(OUTPUT) if OUTPUT.exists() else {}) == previous, "concurrent manifest update")
        if result["linux_candidate"]:
            require(sha(LINUX) == result["linux_candidate"]["sha256"], "peer record changed")
        created = []
        try:
            for src, dst in replacements:
                os.link(src, dst)
                created.append((src,dst))
            os.replace(pending, OUTPUT)
        except BaseException:
            for src, dst in created:
                if dst.exists() and dst.samefile(src):
                    dst.unlink()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default="r03")
    parser.add_argument("--hardware", action="store_true")
    parser.add_argument("--linux", action="store_true")
    parser.add_argument("--publish-local", action="store_true",
                        help="stage immutable hardware files and update only the local disabled manifest")
    args = parser.parse_args()
    require(re.fullmatch("r[0-9]{2}", args.run) and args.run >= "r02", "invalid revision")
    require(ROOT.drive.upper() == "D:" and ROOT in STAGE.resolve().parents and
            ROOT in REPORT.resolve().parents, "unexpected output location")
    result = make(args.run, args.hardware, args.linux, args.publish_local)
    if args.publish_local:
        publish_local(result)
    require(read(OUTPUT) == result, "manifest drift")
    print("J3_PAIR", result["status"], "cross_checked", result["cross_checked"], "deployable=false", sha(OUTPUT))


if __name__ == "__main__":
    main()
