#!/usr/bin/env python3
"""Read-only, offline verification of a sealed W3 matrix candidate."""
import hashlib
import json
from pathlib import Path
import struct
import sys


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate(root, read):
    files = set(read)
    require("SHA256SUMS" in files, "no inventory")
    hashes = {}
    for line in read["SHA256SUMS"].decode("utf-8").splitlines():
        digest, name = line.split("  ", 1)
        require(name not in hashes and name in files and ".." not in name.split("/")
                and not name.startswith("/") and "\\" not in name, "invalid inventory")
        require(hashlib.sha256(read[name]).hexdigest() == digest, f"hash mismatch {name}")
        hashes[name] = digest
    require(set(hashes) == files - {"SHA256SUMS"}, "missing or extra file")
    manifest = json.loads(read["manifest.json"])
    require(manifest["base"] == "3fda6fb0b71ff27233eeea06dfbaa5190f19dd84"
            and manifest["scope"] == "PS_ONLY_HOLD_PL" and manifest["deployable"] is False
            and manifest["board_tested"] is False and manifest["authorization"] == "NONE",
            "release classification")
    build = json.loads(read["evidence/build.json"])
    require(set(n for n in files if n.startswith("PS-only/")) == {
        "PS-only/" + n for n in ("clock-only-fsbl.elf", "FFN3-ps.elf", "observe.tcl",
                                "FFN3-0.bin", "FFN3-1.bin", "FFN3-2.bin")}, "entry set")
    require(hashes["PS-only/clock-only-fsbl.elf"] ==
            "a507af4e2ee974594cac4dfa940ce522c18c2180867d4eadfe02cfc3dced1e1f"
            and hashes["PL-HOLD/navigator_w3_p1.bit"] ==
            "4ddf144542ba5bdfa251ba91586ad0b6b7e77ff9d6a78d72618bf4f1ad070a7d"
            and hashes["PL-HOLD/w3_100mhz.xsa"] ==
            "29ff9332e5561e1e8ab3d45c145f445d987ae08c724d7906e9eed387744e5d7d",
            "pinned board inputs")
    tcl = read["PS-only/observe.tcl"].decode()
    require(hashes["PS-only/observe.tcl"] == json.loads(read["evidence/tcl-check.json"])["script"]
            and "connect -url tcp:localhost:3121" in tcl
            and not any(x in tcl.lower() for x in ("fpga -file", "--program", "0x43c", "-force")),
            "unexpected observer")
    for job, directory in (("FFN3", "PS-only/"), ("OUT", "audit/")):
        rec = build["jobs"][job]
        elf = read[directory + job + "-ps.elf"]
        require(hashlib.sha256(elf).hexdigest() == rec["sha256"] and
                elf[:7] == b"\x7fELF\x01\x01\x01" and
                struct.unpack_from("<HHII", elf, 16) == (2, 40, 1, 0x08000000) and
                struct.unpack_from("<HH", elf, 42) == (32, 3), "entry " + job)
        ph, = struct.unpack_from("<I", elf, 28)
        last = 0x08000000
        for i, segment in enumerate(rec["segments"]):
            kind, ofs, va, pa, size, mem, flags, _ = struct.unpack_from("<8I", elf, ph + 32*i)
            require(kind == 1 and va == pa == segment["pa"] and pa >= last and 0 <= size <= mem
                    and mem == segment["length"] and flags == (5, 6, 6)[i] and
                    (pa + mem <= 0x08200000 if i < 2 else pa == 0x08200000 and mem <= 4096),
                    "DDR extent")
            data = elf[ofs:ofs+size] + bytes(mem-size)
            require(hashlib.sha256(data).hexdigest() == segment["sha256"], "segment digest")
            if job == "FFN3":
                require(data == read[directory + segment["file"]] and segment["sha256"] in tcl,
                        "PS payload mismatch")
            last = pa + mem
    require(not any(n.lower().endswith(("boot.bin", "image.ub", "boot.scr")) for n in files),
            "boot media file")
    sim = json.loads(read["evidence/rtl.json"])
    reference = json.loads(read["evidence/reference.json"])["golden"]
    for job in ("FFN3", "OUT"):
        for suffix, expected in reference[job]["sha256"].items():
            require(hashes[f"golden/{job}.{suffix}"] == expected, "fixture mismatch")
        for pace in ("full", "half"):
            case = f"{job}-{pace}"
            require(read[f"traces/{case}.i32le"] == read[f"golden/{job}.c.i32le"]
                    and hashes[f"traces/{case}.log"] == sim["cases"][case]["log_sha256"],
                    "XSim readback")
    return len(hashes)


def main():
    directory = Path(__file__).resolve().parent
    if len(sys.argv) != 1:
        raise ValueError("no board or release options supported")
    content = {p.relative_to(directory).as_posix(): p.read_bytes()
               for p in directory.rglob("*") if p.is_file()}
    print("OFFLINE_INVENTORY_OK", validate(directory, content), "board=UNTESTED PL=HOLD DMA=DENIED")


if __name__ == "__main__":
    main()
