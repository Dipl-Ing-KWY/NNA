#!/usr/bin/env python3
"""Stage a fully pinned PS-only procedure. This module has no hardware calls."""
import hashlib
import re
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "build"))
from build_w3_matrix import ROOT, WORK, SD, inputs, segments, sha

FSBL = SD / "inputs/fsbl.elf"
OLD = {
    "w0_ps_entry_transition.tcl": "a634f2c1e363461b382f8e0c6d81b64b1bb0dca8db6c2cd4d10971917aebbf01",
    "w0_cold_pl_witness.tcl": "4ab56b4cb85ff0c7c5490fe95d8a90019973fbe202f33c27d21cd5ab9899a8a3",
    "w0_smp_staged_launch.tcl": "cc39adf212b945422ffd16238fab0bc8283e68140952c08b6ec66bb0a9ed9211",
}


def frozen(name):
    t = (HERE / name).read_text(encoding="utf-8")
    if hashlib.sha256(t.encode()).hexdigest() != OLD[name]:
        raise ValueError("review helper changes before reuse " + name)
    return t


def helpers():
    cold = frozen("w0_cold_pl_witness.tcl")
    cpu = frozen("w0_ps_entry_transition.tcl")
    smp = frozen("w0_smp_staged_launch.tcl")
    # Only import definitions, never historical entry points, payloads, or PL readers.
    defs = ["namespace eval w0cold {variable deadline}",
            cold[cold.index("proc w0cold::limit "):cold.index("proc w0cold::pinned ")],
            cold[cold.index("proc w0cold::word "):cold.index("proc w0cold::program ")],
            smp[smp.index("proc pa "):smp.index("proc reg_value ")],
            smp[smp.index("proc ps_quiet "):smp.index("proc before_tail ")]
            .replace("ps_quiet {}", "ps_quiet {held}")
            .replace("0xf8000244 0 ", "")
            .replace("    set swdt ", "    expect_read pa 0xf8000244 $held\n    set swdt "),
            cpu[cpu.index("proc ps_read "):cpu.index("set connected 0")]
            .replace("ps_expect 0xf8f02100 0", "expect_read core_word 0xf8f02100 0")]
    return "\n".join(defs)


def stage(folder):
    arm = Path(folder).resolve()
    if arm.parent != WORK.resolve():
        raise ValueError("use a local ARM build")
    build = json.loads((arm / "build.json").read_text())
    evidence = json.loads((arm / "arm-check.json").read_text())
    if (build["inputs"] != inputs() or build["deployable"] or
            evidence["build_sha256"] != sha(arm / "build.json") or
            evidence["source"] != sha(HERE / "check_w3_matrix_arm.py") or
            any(len(evidence["jobs"][j]) != 35 for j in ("FFN3", "OUT"))):
        raise ValueError("stale ARM receipt")
    job = build["jobs"]["FFN3"]
    elf = arm / "FFN3-ps.elf"
    if sha(elf) != job["sha256"] or job["file"] != elf.name:
        raise ValueError("wrong PS image")
    files = {"clock-only-fsbl.elf": FSBL, elf.name: elf}
    rules = []
    mappings = segments(elf)
    for i, (pa, raw, flags) in enumerate(mappings):
        name = f"FFN3-{i}.bin"
        path = arm / name
        if raw != path.read_bytes():
            raise ValueError("segment drift")
        files[name] = path
        rules.append(f"{name} 0x{pa:08x} {len(raw)} {sha(path)}")
    length = len(mappings[2][1])
    template = (HERE / "w3_matrix_ps.tcl.in").read_text(encoding="utf-8")
    text = (template.replace("@HELPERS@", helpers()).replace("@SEGMENTS@", "\n".join(rules))
            .replace("@FSBL@", sha(FSBL)).replace("@ELF@", sha(elf))
            .replace("@STOP@", hex(job["stop"])).replace("@SIZE@", str(length))
            .replace("@WORDS@", str(length // 4)))
    # No new debugger request after a late response. Host timeouts never
    # cancel an in-flight command. Disconnect is local channel cleanup.
    ops = ("connect|jtag|targets|mrd|mwr|rrd|rwr|state|stpi|stop|dow|con|"
           "bplist|bpadd|fpga")
    text = re.sub(r"(?m)(^[ \t]*|[\[{;][ \t]*)(" + ops + r")(?=[\s}\]])",
                  r"\1::w3_checked \2", text)
    for forbidden in ("fpga -file", "memmap", "0x43c", "--program", "--witness",
                      "0x0a100000", "dow -data", "rst -", "-force", "linux_entry", "@"):
        if forbidden in text.lower():
            raise ValueError(forbidden)
    out = arm / "PS-only"
    out.mkdir()
    for name, f in files.items():
        shutil.copyfile(f, out / name)
    (out / "observe.tcl").write_bytes(text.encode())
    print(out)
    print("observe.tcl", sha(out / "observe.tcl"))


if __name__ == "__main__":
    stage(sys.argv[1])
