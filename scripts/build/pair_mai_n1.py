#!/usr/bin/env python3
"""Read only Bee's local receipts. No boot image creation or device access."""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_mai_n1 as n

require, read, sha = n.need, n.read, n.sha
bee = n.root.parent/"Bienenstock-J4-N1"
preview = bee/"build/n1/preview-binding.json"
record = n.rep/"paired-manifest.json"
required = {"BOOT.BIN", "image.ub", "boot.scr", "fsbl.elf", "system.dtb", "control.dtb",
            "u-boot.elf", "zImage", "ramdisk.cpio.gz", "bee_matrix2_n1.ko",
            "navigator_mai_j3.xsa", "navigator_mai_j3.bit"}


def file(p):
    p = p.resolve(strict=True)
    require(n.root.parent in p.parents and p.drive.upper() == "D:", p)
    return dict(path=p.as_posix(), sha256=sha(p), bytes=p.stat().st_size)


def verify(p, ref):
    f = file(p)
    require(f["sha256"] == ref["sha256"] and f["bytes"] == ref["bytes"], f)
    return f


def offline_inputs():
    pre = read(preview)
    require(sha(preview) == "eda25463a299496b08769c861873ca5ac8c6b7354312c2ffa7e34a076fab20f4"
            and not any(pre[k] for k in ("deployable","hardware_executed","user_accepted")), "PS baseline")
    for k in ("interface", "worker_inputs", "ps_only"):
        verify(n.root/pre[k]["path"], pre[k])
    fsbl = verify(bee/pre["fsbl"]["path"], pre["fsbl"])
    rollback = {name:verify(n.root.parent/"Bienenstock-J2"/ref["path"], ref)
                for name, ref in pre["geps_recovery"].items()}
    require(set(rollback) == {"BOOT.BIN","image.ub","boot.scr"}, "rollback set")
    return pre, dict(bee_preview=file(preview), fsbl_from_ps_preview=fsbl, ge_ps_rollback=rollback)


def check_linux(path, hw, base):
    require(bee in path.parents and path.name == "linux-candidate.json", "select Bee N1 candidate only")
    m = read(path)
    require(m["deployable"] is False and m["contract"] == hw["contract"]["version"] and
            m["candidate_build_id"] == hw["candidate_build_id"], "candidate binding")
    require(required.issubset(m["files"]), f"missing {required-set(m['files'])}")
    files = {}
    for name, ref in m["files"].items():
        p = Path(ref["path"]).resolve(strict=True)
        require(name == p.name and (bee in p.parents or
                (n.root in p.parents and name in ("navigator_mai_j3.xsa","navigator_mai_j3.bit","interface.json"))),
                "unexpected input "+name)
        files[name] = verify(p, ref)
    for name, h in (("navigator_mai_j3.xsa", hw["xsa"]["sha256"]),
                    ("navigator_mai_j3.bit", hw["bitstream"]["sha256"]),
                    ("fsbl.elf", base["fsbl_from_ps_preview"]["sha256"])):
        require(files[name]["sha256"] == h, name)
    if "interface.json" in files:
        require(files["interface.json"]["sha256"] == n.interface_sha, "interface")
    evidence = path.with_name("manifest.json")
    package = read(evidence)
    require(not package["errors"] and all(package[k] is False for k in
            ("authorized", "deployable", "hardware_accessed")), "package status")
    require(package["checks"]["nna_hardware"]["sha256"] == sha(n.rep/"hardware.json"), "receipt linkage")
    archive = package.get("archive")
    local = None
    if archive:
        ar = Path(archive["path"]).resolve(strict=True)
        require(bee in ar.parents and sha(ar) == archive["sha256"], "Bee archive mismatch")
        with zipfile.ZipFile(ar) as z:
            require(z.testzip() is None and len(z.namelist()) == len(set(z.namelist())), "Bee ZIP")
            require(json.loads(z.read("linux-candidate.json")) == m, "archived manifest")
            for name, f in files.items():
                require(hashlib.sha256(z.read("candidate/"+name)).hexdigest() == f["sha256"], name)
        local = file(ar)
    return dict(receipt=file(evidence), manifest=file(path), files=files, archive=local,
                bee_state=package["state"], bee_blockers=package.get("blockers", []),
                scope="local byte binding only; no boot, driver activation or hardware evidence")


def bind(linux):
    hw, parts = n.bind()
    require(hw == read(n.rep/"hardware.json"), "hardware")
    for p in parts:
        require(p.read_bytes() == (n.dst/p.name).read_bytes(), "artifact "+p.name)
    pre, base = offline_inputs()
    require(hw["ps7_init_sha256"]["ps7_init.c"] == pre["ps"]["ps7_init_c"]
            and hw["hwh_sha256"] == pre["ps"]["hwh"] and not pre["ps"]["bit_embedded"], "PS compatibility")
    check = read(n.rep/"cross-check.json")
    require(check["worker_lock_sha256"] == pre["worker_inputs"]["sha256"] and
            {k:c["different"] for k, c in check["cases"].items()} == {"out":0, "ffn3":0}, "link results")
    pair = check_linux(linux, hw, base) if linux else None
    data = {k:hw[k] for k in ("version","candidate_build_id","contract","bitstream","xsa","platform",
                              "device","timing","production_build_allowlist","authorized","deployable",
                              "hardware_accessed","hardware_executed","user_accepted","board_tested")}
    data.update(offline_inputs=base, hardware=n.info(n.rep/"hardware.json"),
                interface=n.info(n.rep/"interface.json"), link=n.info(n.rep/"cross-check.json"),
                independent_run=n.info(n.rep/"independent-run.json"), pair_tool=n.info(Path(__file__).resolve()),
                linux_candidate=pair, paired_scope="PL + PS preview FSBL + offline XSim worker" if not pair
                else "N1 PL and listed Linux files; byte agreement only",
                linux_file_set_matched=bool(pair), paired_archive_verified=bool(pair and pair["archive"]),
                status="HOLD", reasons=hw["hold"]+[
                    "No trusted platform proof provider or production authorization",
                    "Boot, GIC, MMIO deadline, clock and physical DMA require separate review"])
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--linux", type=Path, help="Bee linux-candidate.json for actual file-level pairing")
    parser.add_argument("--record", action="store_true", help="create a new review record; never overwrite")
    parser.add_argument("--preview", action="store_true", help="limited handoff while Linux files are pending")
    opt = parser.parse_args()
    require(not (opt.linux and opt.preview), "select preview or a real candidate")
    out = n.rep/"hardware-preview-pair.json" if opt.preview else record
    linux = opt.linux.resolve(strict=True) if opt.linux else None
    if not opt.preview and not linux:
        require(not opt.record and out.exists(), "explicit Linux input required")
        linux = Path(read(out)["linux_candidate"]["manifest"]["path"])
    blob = n.encode(bind(linux))
    if opt.record:
        with out.open("xb") as f:
            f.write(blob)
    require(out.read_bytes() == blob, "pairing evidence drift")
    print("N1_PAIR_RECHECKED", out, sha(out), "linux_files=", bool(linux), "deployable=false")


if __name__ == "__main__":
    main()
