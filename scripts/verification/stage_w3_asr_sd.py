"""Build the W3-P1 owner-off review files in a NEW subdirectory of build/w3-asr only."""
import argparse
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import zipfile

import check_navigator_w3 as w3
from stage_w0_sd_review import (BOOTGEN, fit_payloads, parse_fdt, partitions, ps_match, sha256,
                                verify_script)

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "reports/P7-003/20261212-w3-p1/manifest.json"
BUNDLE = ROOT / "artifacts/local/W3-P1-9eddeb9"
RCPT = "77a725462c59a40bdff4a8345e30a8f553f6e8094a969a90bf4c6c44ef9046b8"
TRIAL = "472a6adf637b28c5c60c18b02b24b05773647011ed6520f39ca73fb95cfb0ddf"
COLD = "dcc20579bc8637166edf9a60399045818a2368be9a111dc42ff1ddf5115e9ffa"
FILE_NAMES = ("BOOT.BIN", "boot.scr", "image.ub")


def need(valid, message):
    if not valid:
        raise ValueError(message)


def pinned(path, digest):
    data = path.read_bytes()
    need(sha256(data) == digest, f"source changed: {path.name}")
    return data


def swapped(bit):
    raw = bit[135:]
    need(bit[130:135] == b"e" + struct.pack(">I", len(raw)) and len(raw) % 4 == 0, "bit header")
    data = bytearray(len(raw))
    for i in range(4):
        data[i::4] = raw[3-i::4]
    return bytes(data) + bytes.fromhex("00000020")


def inspect_boot(old, new, bit):
    before, after = partitions(old, 4), partitions(new, 4)
    need([p[:3] for p in after] == [(16, 0, 0), (32, 0, 0), (16, 0x4000000, 0x4000000),
                                    (19, 0x100000, 0)], "load/entry addresses or attributes")
    need(before[0] == after[0] and before[2:] == after[2:], "non-PL partitions changed")
    need(before[1] != after[1] and after[1][3] == swapped(bit), "PL payload")
    # Bootgen also records the 32-bit word-swapped PL basename in its image header.
    need(old[2384:2392] == b"b.0w\0\0ti", "unexpected historical PL image name")
    expected = old[:2386] + b"3" + old[2387:]
    need(old.count(before[1][3]) == 1 and expected.replace(before[1][3], after[1][3]) == new,
         "unexpected Bootgen delta outside PL")
    return [dict(attrs=a, load=l, entry=e, bytes=len(d), sha256=sha256(d)) for a, l, e, d in after]


def check_fdt(data):
    tree, rsv = parse_fdt(data)
    def walk(n):
        yield n
        for c in n.children:
            yield from walk(c)
    nodes = list(walk(tree))
    asr = [n for n in nodes if b"asr," in n.props.get("compatible", b"")]
    need(not rsv and not any(n.name.startswith("reserved-memory") for n in nodes), "unexpected pool")
    need(len(asr) == 1 and asr[0].props["compatible"] == b"asr,w0-sd-observer-v1\0"
         and asr[0].props["reg"] == struct.pack(">II", 0x43c40000, 0x10000)
         and "memory-region" not in asr[0].props, "expected passive DT only")


def stage(archive, name):
    workspace = ROOT / "build/w3-asr"
    need(re.fullmatch(r"sd-[A-Za-z0-9-]+", name) and workspace.resolve().is_relative_to(ROOT)
         and ROOT.drive.lower() == "d:", "use a new sd-NAME within the D: build directory")
    out = workspace / name
    base = archive / "build/w0-native-sd-owner-off-candidate-r3"
    trial = archive / "build/sd-r3-pre-owner-off-20261211T223448933Z"
    r = json.loads(pinned(base / "receipt.json", RCPT))
    t = json.loads(pinned(trial / "trial-write.json", TRIAL))
    c = json.loads(pinned(trial / "owner-off-cold-receipt.json", COLD))
    need(t["candidate_receipt_sha256"] == c["candidate_receipt_sha256"] == RCPT
         and c["fit_payload_hashes_verified"] and c["cpu_online"] == "0-1", "cold provenance")
    pinned(trial / "owner-off-effective.dtb", c["effective_fdt_sha256"])
    def old(key):
        return pinned(base / key, r["files"][key]["sha256"])
    restore = {f: old("fat/" + f) for f in FILE_NAMES}
    need(all(sha256(restore[f]) == t["boot_files"][f]["sha256"] for f in FILE_NAMES), "readback")
    verify_script(restore["boot.scr"])
    fit = fit_payloads(restore["image.ub"])
    check_fdt(fit["fdt"])
    xsa = BUNDLE / "w3_100mhz.xsa"
    pinned(MANIFEST, "44cb5b6b9ad3cd16a5e8dd77c6cdd4d197f4942b0e64c0032efe18980fd62eb8")
    binding = w3.check_bundle(xsa, MANIFEST)
    platform = w3.inspect(xsa)
    old("inputs/historical-clock-handoff.xsa")
    for path in (base / "inputs/historical-clock-handoff.xsa", xsa):
        with zipfile.ZipFile(path) as z:
            ps_match(z.read("navigator_ps.hwh"))
            need(sha256(z.read("ps7_init.c")) == w3.PS7_C, "PS init differs")
    inputs = {f: old("inputs/" + f) for f in ("fsbl.elf", "system.dtb", "u-boot.elf")}
    inputs["w3.bit"] = (BUNDLE / "navigator_w3_p1.bit").read_bytes()
    need(partitions(restore["BOOT.BIN"], 4)[1][3] == swapped(old("inputs/w0.bit")), "rollback PL")
    observer = pinned(trial / "readonly-followup/asr_stock_ccf_observer.ko",
                      "ccfdf9fce43bdc0d8447ff2abae4d141bd6bf468924c48da5a2a2e3f70f24a66")
    out.mkdir(parents=True)
    for dirname, files in [("inputs", inputs), ("rollback", restore), ("fat", {k: restore[k] for k in FILE_NAMES[1:]}),
                           ("optional", {"asr_stock_ccf_observer.ko": observer})]:
        (out / dirname).mkdir()
        for f, data in files.items():
            (out / dirname / f).write_bytes(data)
    (out / "boot.bif").write_bytes(old("boot.bif").replace(b"inputs/w0.bit", b"inputs/w3.bit"))
    with (out / "bootgen.log").open("xb") as log:
        subprocess.run([BOOTGEN, "-arch", "zynq", "-image", "boot.bif", "-o", "fat/BOOT.BIN"],
                       cwd=out, env=dict(os.environ, TMP=str(out), TEMP=str(out)), check=True,
                       stdout=log, stderr=subprocess.STDOUT)
    boot = out / "fat/BOOT.BIN"
    parts = inspect_boot(restore["BOOT.BIN"], boot.read_bytes(), inputs["w3.bit"])
    for kind, path in [("boot", boot), ("elf", out / "inputs/fsbl.elf")]:
        subprocess.run([sys.executable, "-B", ROOT / "scripts/verification/check_w0_fsbl_clock.py",
                        kind, path], check=True)
    info = {"profile": "W3-P1-cold-observation-only", "deployable": False, "board_tested": False,
            "owner_admitted": False, "only_delta": "BOOT.BIN PL payload and PL image basename byte at offset 2386",
            "previous_boot": {k: c[k] for k in ("same_boot_id", "kernel", "effective_fdt_sha256",
                                                "boot_source", "uboot_console_version")},
            "previous_receipts_sha256": [RCPT, TRIAL, COLD], "platform": platform, "binding": binding,
            "boot_partitions": parts, "fit_sha256": {k: sha256(v) for k, v in fit.items()},
            "files_sha256": {p.relative_to(out).as_posix(): sha256(p.read_bytes())
                              for p in sorted(out.rglob("*")) if p.is_file()}}
    (out / "receipt.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8", newline="\n")
    print("OFFLINE ONLY", info["files_sha256"]["fat/BOOT.BIN"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True, help="read-only 20261211 v0.6 archive")
    parser.add_argument("--name", default="sd-review")
    args = parser.parse_args()
    stage(args.archive, args.name)
