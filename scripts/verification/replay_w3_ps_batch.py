#!/usr/bin/env python3
"""Run the candidate Tcl, its staged bytes and Cortex-A9 observer in one offline test."""
from pathlib import Path
import hashlib
import json
import shutil
import struct
import sys
import time
import tkinter

sys.dont_write_bytecode = True
from check_w3_matrix_arm import ENTRY, LOG, PS, WORK, ROOT, a, u
from test_w3_matrix_ps import MODEL

ORIGINAL = ROOT / "reports/P7-003/20261213-w3-matrix"
CONTRACT = ROOT / "docs/spec/implementation/NAVIGATOR_W3_PS_BATCH.md"
BATCH = ("--batch-ps", "--owner-approved-single-session-ps-only-cold-jtag-no-sd")
FIXTURE = r"""
# Intercept only test doubles. The candidate itself is sourced unchanged.
set chunks {}
set verifies {}
set disconnected 0
set body {}
set reports 0
set observed_ps 0
rename disconnect fixture_disconnect
proc disconnect {} {incr ::disconnected; fixture_disconnect}
rename puts fixture_puts
proc puts {args} {
    set n [llength $args]
    set israw [expr {$n>1 && [lindex $args 0] eq "-nonewline"}]
    set target stdout
    if {$n-$israw == 2} {set target [lindex $args $israw]}
    if {$target in {stdout stderr}} {
        lappend ::messages [lindex $args end]
        return [real_puts {*}[lrange $args 0 [expr {$israw-1}]] [set ::sink($target)] [lindex $args end]]
    }
    return [real_puts {*}$args]
}
rename mwr fixture_mwr
proc mwr {args} {
    fixture_mwr {*}$args
    if {[lsearch -exact $args -bin] >= 0} {
        lappend ::chunks [lindex $args end-1] [lindex $args end]
    }
}
rename mrd fixture_mrd
proc mrd {args} {
    if {[lsearch -exact $args -bin] >= 0} {
        if {$::running} {
            if {[lindex $args end-1] != 0x08200000 || [lindex $args end] != 116 ||
                [string length $::body] != 464} {error {unmapped report}}
            incr ::reports
            return $::body
        }
        lappend ::verifies [lindex $args end-1] [lindex $args end]
    }
    fixture_mrd {*}$args
}
rename con fixture_con
proc con {args} {
    if {$::bp == $::stopPC} {
        if {$::pc != 0x08000000 || $::cpsr != 0x400001df ||
            $::words(0xf8000244) != 0x22 || ($::sctlr & 0x02003005)} {error {bad handoff}}
        set ::body [arm_run]
        incr ::observed_ps
    }
    fixture_con {*}$args
}
"""


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def verify_elf(directory):
    build = json.loads((ORIGINAL / "build.json").read_bytes())["jobs"]["FFN3"]
    old = json.loads((ORIGINAL / "traceability.json").read_bytes())["ps_only"]
    for name in set(old) - {"observe.tcl"}:
        require(digest(directory / name) == old[name], "foreign payload " + name)
    elf = (directory / "FFN3-ps.elf").read_bytes()
    require(elf[:7] == b"\x7fELF\x01\x01\x01" and
            struct.unpack_from("<HHII", elf, 16) == (2, 40, 1, ENTRY), "ELF ABI")
    ph, = struct.unpack_from("<I", elf, 28)
    require(struct.unpack_from("<HH", elf, 42) == (32, 3), "program table")
    segs = []
    for i, label in enumerate(build["segments"]):
        kind, ofs, va, pa, n, length, flags, _ = struct.unpack_from("<8I", elf, ph+32*i)
        require(kind == 1 and pa == va == label["pa"] and flags == label["flags"]
                and 0 <= n <= length == label["length"], "mapping")
        data = elf[ofs:ofs+n] + bytes(length-n)
        require(data == (directory / label["file"]).read_bytes(), "segment mismatch")
        segs.append((pa, data, flags))
    return segs, build["stop"]


def run_guest(t, segs, stop, case):
    # Feed the guest only the bytes the Tcl script actually transferred.
    uc = u.Uc(u.UC_ARCH_ARM, u.UC_MODE_ARM)
    uc.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_A9)
    chunks = []
    for pa, data, flags in segs:
        loaded = bytearray()
        for off in range(0, len(data), 32768):
            key = f"0x{pa+off:08x}"
            piece = bytes(t.getvar(f"::ram({key})"))
            require(piece == data[off:off+32768], "staged data changed")
            loaded.extend(piece)
            chunks.extend([key, str(len(piece)//4)])
        require(loaded == data, "missing bytes")
        prot = u.UC_PROT_READ | (u.UC_PROT_EXEC if flags == 5 else u.UC_PROT_WRITE)
        uc.mem_map(pa, (len(data)+4095) & ~4095, prot)
        uc.mem_write(pa, bytes(loaded))
    require(t.eval("set ::chunks").split() == chunks and len(chunks) == 54, "write list")
    require(t.eval("set ::verifies").split() == chunks*2, "readback list")
    require(uc.mem_read(LOG, 464) == bytes(464), "stale report")
    # PS pages are read-only. GP0, GIC, DMA buffers and unused DDR stay unmapped.
    for page in {x & ~4095 for x in PS}:
        uc.mem_map(page, 4096, u.UC_PROT_READ)
    for addr in PS:
        value = int(str(t.getvar(f"::words(0x{addr:08x})")), 0)
        if case == "guest-clock-change" and addr == 0xf8000170:
            value ^= 0x100
        uc.mem_write(addr, struct.pack("<I", value))
    if case == "guest-payload-change":
        # Flip a byte inside the known read-only golden after the second readback.
        raw = (ROOT / "build/w3-asr/inputs/golden/OUT.c.i32le").read_bytes()
        base, segment, _ = segs[0]
        require(segment.count(raw) == 1, "golden binding")
        uc.mem_write(base+segment.index(raw)+97, bytes([raw[97] ^ 1]))
    reads = []

    def collect(machine, op, addr, size, val, arg):
        require(addr in PS and size == 4 and op == u.UC_MEM_READ, hex(addr))
        reads.append(addr)

    uc.hook_add(u.UC_HOOK_MEM_READ, collect, begin=0xf8000000, end=0xf8ffffff)
    uc.reg_write(a.UC_ARM_REG_CPSR, 0x400001df)
    uc.emu_start(ENTRY, stop, timeout=15000000)
    require(uc.reg_read(a.UC_ARM_REG_PC) == stop, "ARM did not stop")
    raw = bytes(uc.mem_read(LOG, 464))
    w = struct.unpack("<116I", raw)
    require(w[:3] == (0x57335231, 2, 0) and w[5] == 0xffffffff and w[15] == 0 and
            w[48:53] == (1, 10, 1, 3, 0), "observer escaped PS preflight")
    if case == "guest-clock-change":
        require(reads == list(PS)[:2] and w[7] == 2, "clock fault not detected")
    else:
        require(reads == list(PS) and w[7] == 0 and
                w[6] == (31 if case == "guest-payload-change" else 63), "guest fixture gate")
    return raw, dict(ps_register_reads=len(reads), payload_mask=w[6], bad_ps=w[7],
                     forbidden_calls=w[15], report_sha256=hashlib.sha256(raw).hexdigest(),
                     entry=hex(ENTRY), stopped_at=hex(stop))


def trial(source, out, case, legacy=False):
    work = out / case
    root = work / "PS-only"
    shutil.copytree(source, root)
    segs, stop = verify_elf(root)
    t = tkinter.Tcl()
    t.eval(MODEL)
    t.eval(FIXTURE)
    t.createcommand("local_sha", digest)
    t.setvar("script", (root / "observe.tcl").as_posix())
    result = {}
    captured = []
    errors = []

    def handoff():
        try:
            raw, observations = run_guest(t, segs, stop, case)
            result.update(observations)
            captured.append(raw)
            return raw
        except Exception as exc:
            errors.append(str(exc))
            raise

    t.createcommand("arm_run", handoff)
    for name in ("stdout", "stderr"):
        t.setvar("path", (work / f"{name}.txt").as_posix())
        t.eval(f"set sink({name}) [open $path {{WRONLY CREAT EXCL}}]")
        t.eval(f"fconfigure $sink({name}) -encoding utf-8 -buffering line")
    try:
        session = hashlib.sha256(("OFFLINE:"+case).encode()).hexdigest()[:32]
        if legacy:
            from test_w3_matrix_ps import ORDER, CONSENT
            calls = [(key, CONSENT, session) for key in ORDER]
        else:
            calls = [(*BATCH, session)]
        for args in calls:
            t.setvar("argv", args)
            t.eval("source $script")
            rc = int(t.getvar("status"))
            if rc:
                break
    finally:
        t.eval("close $sink(stdout); close $sink(stderr)")
    (work / "exit-code.txt").write_text(str(rc)+"\n", encoding="ascii")
    expect_fail = case != "normal"
    history = work / "w3-ps-custody"
    require(not errors, errors)
    require(bool(rc) == expect_fail, (case, rc, (work/"stderr.txt").read_text(encoding="utf-8")))
    require(len(captured) == 1 and (history / "ps-report.bin").read_bytes() == captured[0],
            "reported bytes differ from guest")
    want = [len(calls), len(calls), 3, 27, 1, 1, 1]
    names = ("connection_count", "disconnected", "resumes", "writes", "handoffs", "observed_ps", "reports")
    observed = [int(t.getvar(n)) for n in names]
    require(observed == want, (names, observed))
    if not legacy:
        require((history / "batch.complete").exists() == (not expect_fail), "unsafe completion")
        require(not list(history.glob("*.done")), "legacy receipts generated")
        lines = (history / "batch.jsonl").read_text(encoding="utf-8").splitlines()
        require(lines and all(isinstance(json.loads(s), dict) for s in lines), "event log")
        result["event_log_sha256"] = digest(history / "batch.jsonl")
    result.update(dict(zip(names, observed)), rc=rc, case=case, readback_blocks=54,
                  transfer_bytes=sum(len(data) for _, data, _ in segs),
                  stdout_sha256=digest(work / "stdout.txt"), stderr_sha256=digest(work / "stderr.txt"))
    return result


def main():
    directory = Path(sys.argv[1]).resolve()
    require(directory.parent == WORK.resolve() and directory.name.startswith("batch-"),
            "use an isolated batch build")
    source = directory / "PS-only"
    out = directory / f"arm-loop-{time.time_ns()}"
    out.mkdir()
    print(out, flush=True)
    records = [trial(source, out, case) for case in
               ("normal", "guest-clock-change", "guest-payload-change")]
    previous = json.loads((ORIGINAL / "arm-check.json").read_bytes())["jobs"]["FFN3"]
    old_hash = next(entry["report_sha256"] for entry in previous if entry["case"] == "cold")
    require(records[0]["report_sha256"] == old_hash, "report drift vs pinned ARM test")
    data = dict(scope="TCL_DOUBLES_WITH_STAGED_CORTEX_A9_CODE", board_tested=False,
                deployable=False, measured_hz=None, real_dma=False, pl_programmed=False,
                tcl=tkin_version(), unicorn=u.__version__, recovery="manual_only",
                sources={str(p.relative_to(ROOT).as_posix()): digest(p) for p in (
                    Path(__file__).resolve(), CONTRACT, ORIGINAL / "arm-check.json",
                    ROOT / "scripts/verification/test_w3_matrix_ps.py",
                    ROOT / "scripts/verification/check_w3_matrix_arm.py",
                    ROOT / "tests/dma/board/test_w0_ps_entry_transition.py")},
                ps={p.name: digest(p) for p in source.iterdir()}, records=records,
                raw=out.relative_to(ROOT).as_posix())
    with (directory / "loop-check.json").open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    print("HOST_ARM_LOOP_OK", [(r["case"], r["rc"]) for r in records])


def tkin_version():
    return tkinter.Tcl().eval("info patchlevel")


if __name__ == "__main__":
    main()
