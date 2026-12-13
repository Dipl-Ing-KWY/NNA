#!/usr/bin/env python3
"""Stage the frozen six-gate PS-only batch. This module has no hardware calls."""
import hashlib
import re
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "build"))
from build_w3_matrix import ROOT, WORK, sha

FROZEN = ROOT / "artifacts/local/W3-MATRIX-0bf72cb/W3-MATRIX/PS-only"
PINNED = {
    "clock-only-fsbl.elf": "a507af4e2ee974594cac4dfa940ce522c18c2180867d4eadfe02cfc3dced1e1f",
    "FFN3-ps.elf": "11270a7d0fa7900514ca5b6a76913c8359e8ba0a4875eaf333f7cab4c120e89e",
    "FFN3-0.bin": "fe530896ef545eb24979a964633447eb3527c215946a7f822dcd775d016ade0a",
    "FFN3-1.bin": "7b4c16a83598752523350cedde16c1211d58c6dca67c08218344bb4fa11a4136",
    "FFN3-2.bin": "7c4c2b940c41426e36a4cf6c83afababacfb8bb1a1dc39162a95bb812e1d109f",
}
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
    # Definitions only. Reject PCFG_DONE on its first status sample.
    cold_defs = cold[cold.index("proc w0cold::limit "):cold.index("proc w0cold::pinned ")]
    cold_defs += cold[cold.index("proc w0cold::word "):cold.index("proc w0cold::program ")]
    cold_defs = cold_defs.replace("    if {$released} {", "    if {$::batchActive && !$released && ($status & 4)} {error {PCFG_DONE was set on first sample}}\n    if {$released} {")
    defs = ["namespace eval w0cold {variable deadline}", cold_defs,
            smp[smp.index("proc pa "):smp.index("proc reg_value ")],
            smp[smp.index("proc ps_quiet "):smp.index("proc before_tail ")]
            .replace("ps_quiet {}", "ps_quiet {held}")
            .replace("0xf8000244 0 ", "")
            .replace("    set swdt ", "    expect_read pa 0xf8000244 $held\n    set swdt "),
            cpu[cpu.index("proc ps_read "):cpu.index("set connected 0")]
            .replace("ps_expect 0xf8f02100 0", "expect_read core_word 0xf8f02100 0")]
    return "\n".join(defs)


def identity_only(tcl):
    # Extract the common read-only subset after checked-command generation.
    # No write/execute proc, payload or step dispatcher is shipped in this kit.
    def span(first, after):
        start = tcl.index(first)
        return tcl[start:tcl.index(after, start)]

    safe = "# PS identity only. No CPU control or target writes.\nset identityOnly 1\n"
    safe += span("set root ", "set fsblDigest ")
    safe += span("set history ", "proc w0cold::expect ")
    safe += span("proc local_digest ", "proc inventory ")
    safe += span("proc w3_checked ", "proc w3_ps_step ")
    safe += span("# BATCH_IMPLEMENTATION", "proc batch_inventory ")
    safe += span("proc identity_inventory ", "proc batch_gate ")
    main = span("proc w3_batch_main ", "# END_BATCH_IMPLEMENTATION")
    main = main[:main.index("    if {$identity} {")] + (
        "    set consent --owner-approved-identity-only-cold-jtag-no-sd\n"
        "    if {[llength $args] != 3 || !$identity ||\n") + main[main.index("        [lindex $args 1] ne $consent"):]
    main = main.replace("if {$identity} {set batchImages [identity_inventory]} else {set batchImages [batch_inventory]}",
                        "set batchImages [identity_inventory]")
    main = main[:main.index("    set gates ")] + "    set gates {--identify}\n" + main[main.index("    set rc [catch {::w3_checked connect"):]
    main = main.replace("if {$identity} {identity_gate} else {batch_gate $gate}", "identity_gate")
    main = main.replace('set marker [expr {$identity ? "identify.complete" : "batch.complete"}]',
                        "set marker identify.complete")
    main = main[:main.index("        if {$identity} {\n            puts")] + "        " + (
        main[main.index("puts {IDENTIFY_COMPLETE"):].splitlines()[0]) + "\n" + main[main.index("        return\n    }\n    if {!$failed}"):]
    safe += main + 'set rc [catch {w3_batch_main {*}$argv} message]\n'
    safe += 'if {$rc} {puts stderr "BLOCKED $message; preserve session, no retry"}\nexit $rc\n'
    if re.search(r"\b(?:con|mwr|rwr|dow|stpi|bpadd|bplist|rrd|rst|memmap|w3_ps_step|batch_gate)\b"
                 r"|--batch-ps|batch\.complete|\.elf|0x(?:43c|f8007)", safe, flags=re.I):
        raise ValueError("identity build contains an out-of-scope operation")
    return safe


def stage(folder):
    arm = Path(folder).resolve()
    if arm.parent != WORK.resolve() or not arm.name.startswith("batch-"):
        raise ValueError("use a fresh local build/w3-matrix/batch-* directory")
    if arm.exists():
        raise ValueError("refusing to reuse an existing build directory")
    for name, digest in PINNED.items():
        if sha(FROZEN / name) != digest:
            raise ValueError("sealed image drift: " + name)
    arm.mkdir()
    files = {name: FROZEN / name for name in PINNED}
    rules = "FFN3-0.bin 0x08000000 747296 " + PINNED["FFN3-0.bin"] + "\n"
    rules += "FFN3-1.bin 0x080b7000 70672 " + PINNED["FFN3-1.bin"] + "\n"
    rules += "FFN3-2.bin 0x08200000 464 " + PINNED["FFN3-2.bin"]
    template = (HERE / "w3_matrix_ps_batch.tcl.in").read_text(encoding="utf-8")
    text = template.replace("@HELPERS@", helpers()).replace("@SEGMENTS@", rules).replace("@FSBL@", PINNED["clock-only-fsbl.elf"])
    text = text.replace("@ELF@", PINNED["FFN3-ps.elf"]).replace("@STOP@", "0x080000cc")
    text = text.replace("@SIZE@", "464").replace("@WORDS@", "116")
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
    slim = arm / "identity/PS-only"
    slim.mkdir(parents=True)
    (slim / "observe.tcl").write_bytes(identity_only(text).encode())
    for directory in (out, slim):
        digest = sha(directory / "observe.tcl")
        (directory.parent / "entry.sha256").write_bytes((digest + "\n").encode())
        print(directory, "observe.tcl", digest)


if __name__ == "__main__":
    stage(sys.argv[1])
