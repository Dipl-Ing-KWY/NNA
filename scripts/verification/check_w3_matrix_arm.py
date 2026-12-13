#!/usr/bin/env python3
"""T1. Execute each unchanged ELF as Cortex-A9 code in a local address space."""
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "build/w3-matrix"
sys.dont_write_bytecode = True
sys.path.insert(0, str(WORK / "emulator"))
import unicorn as u
from unicorn import arm_const as a

# Independent values from the FSBL exit records. No MMIO or target API is used.
PS = {
    0xf800025c: 0, 0xf8000170: 0x300600, 0xf8000108: 0x36008, 0xf800010c: 63,
    0xf8000178: 0, 0xf8000244: 0x22, 0xf8006054: 1, 0xf8000910: 0x18,
    0xf800000c: 1, 0xf8f02100: 0, 0xf8005000: 0x1c0, 0xf8f00628: 0,
    0xf8007014: 0x40000000, 0xf8003000: 0, 0xf8003d00: 0, 0xf8003e00: 0x70,
    **{0xf8003100 + i * 8: 0 for i in range(8)},
    0xf8f00000: 3, 0xf8f00004: 0x511, 0xf8000240: 15, 0xf8000900: 0, 0xf800700c: 0,
}
LOG = 0x08200000
ENTRY = 0x08000000


def check(ok, why):
    if not ok:
        raise ValueError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def image(directory, job, rec):
    elf = (directory / (job + "-ps.elf")).read_bytes()
    check(sha(elf) == rec["sha256"], "ELF hash")
    check(elf[:7] == b"\x7fELF\x01\x01\x01", "encoding")
    check(struct.unpack_from("<HHII", elf, 16) == (2, 40, 1, ENTRY), "ABI or entry")
    h = struct.unpack_from("<I", elf, 28)[0]
    check(struct.unpack_from("<HH", elf, 42) == (32, 3), "expected three PT_LOAD")
    syms = {z[2]: int(z[0], 16) for z in (l.split() for l in
            (directory / (job + ".nm")).read_text().splitlines()) if len(z) == 3}
    check(syms["_start"] == ENTRY and syms["record"] == LOG and
          syms["w3_stopped"] == rec["stop"] and syms["early_stop"] == rec["trap_stop"], "symbols")
    segs, end = [], ENTRY
    for i, wanted in enumerate((5, 6, 6)):
        kind, ofs, va, pa, n, length, flags, align = struct.unpack_from("<8I", elf, h+i*32)
        check(kind == 1 and va == pa and pa % 4096 == 0 and flags == wanted and
              pa >= end and 0 <= n <= length and length > 0 and ofs + n <= len(elf), "PT_LOAD")
        end = pa + length
        check((i == 0 and pa == ENTRY and end < LOG and n == length) or
              (i == 1 and end == syms["__stack_top"] <= LOG and
               pa <= syms["__bss_start"] <= syms["__bss_end"] <= end-0x11400) or
              (i == 2 and pa == LOG and end <= LOG+4096 and n == 0), "DDR collision")
        data = elf[ofs:ofs+n] + bytes(length-n)
        check(data == (directory / f"{job}-{i}.bin").read_bytes(), "staged segment")
        segs.append((pa, data, flags))
    for j in ("FFN3", "OUT"):
        for ext in ("a.u8", "bpanel.i8", "c.i32le"):
            addr = syms["w3_" + j.lower() + "_" + ext.replace(".", "_")]
            fixed = (ROOT / "build/w3-asr/inputs/golden" / (j+"."+ext)).read_bytes()
            check(segs[0][1][addr-ENTRY:addr-ENTRY+len(fixed)] == fixed, "embedded fixture")
    return segs, syms


def execute(segs, syms, jid, case, override=None):
    uc = u.Uc(u.UC_ARCH_ARM, u.UC_MODE_ARM)
    uc.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_A9)
    for pa, data, access in segs:
        prot = (u.UC_PROT_READ | (u.UC_PROT_EXEC if access == 5 else u.UC_PROT_WRITE))
        uc.mem_map(pa, (len(data)+4095) & ~4095, prot)
        uc.mem_write(pa, data)
    ps = dict(PS)
    if override is not None:
        ps[override] ^= 4 if override == 0xf800700c else 0x1000 if override == 0xf8007014 else 0x10 if override == 0xf8003e00 else 1
    for page in {x & ~4095 for x in ps}:
        uc.mem_map(page, 4096, u.UC_PROT_READ)
    for addr, word in ps.items():
        uc.mem_write(addr, struct.pack("<I", word))
    reads = []

    def trace(machine, op, addr, size, val, arg):
        check(size == 4 and addr in PS and op == u.UC_MEM_READ, hex(addr))
        reads.append(addr)

    uc.hook_add(u.UC_HOOK_MEM_READ, trace, begin=0xf8000000, end=0xf8ffffff)
    uc.reg_write(a.UC_ARM_REG_CPSR, 0x400001df if case != "mode" else 0x400001d3)
    if case == "cache":
        # Change the active bank via guest MCR. Unicorn's API-level CP15
        # write can target a different security bank from this ARM guest.
        scratch = 0x200000
        uc.mem_map(scratch, 4096)
        uc.mem_write(scratch, struct.pack("<II", 0xee010f10, 0xf57ff06f))
        uc.reg_write(a.UC_ARM_REG_R0, 0xc5007c)
        uc.emu_start(scratch, scratch + 8, timeout=1000000)
        uc.mem_unmap(scratch, 4096)
    if case == "reentry":
        uc.mem_write(LOG, b"used")
    if case == "corrupt":
        offset = syms["w3_out_c_i32le"] + 187
        uc.mem_write(offset, bytes([uc.mem_read(offset, 1)[0] ^ 1]))
    trap = case == "abort"
    if trap:
        uc.reg_write(a.UC_ARM_REG_CPSR, 0x400001d7)
    early = case in ("mode", "cache", "reentry")
    stop = syms["early_stop" if early or trap else "w3_stopped"]
    uc.emu_start(ENTRY + (16 if trap else 0), stop, timeout=15000000)
    check(uc.reg_read(a.UC_ARM_REG_PC) == stop, f"{case} no bounded halt")
    raw = bytes(uc.mem_read(LOG, len(segs[2][1])))
    words = struct.unpack("<" + str(len(raw)//4) + "I", raw)
    if early:
        check(not reads and raw == (b"used" if case == "reentry" else bytes(4)) +
              bytes(len(raw)-4), case + " wrote after refusal")
    elif trap:
        check(not reads and words[1:3] == (3, 4), "abort vector")
    else:
        check(words[:3] == (0x57335231, 2, 0) and words[5] != 0 and words[15] == 0 and
              words[13] == jid and words[48:53] == (1, 10, 1, 3, jid),
              f"{case} did not isolate at preflight {words[:16]} {words[48:54]}")
        if override is not None:
            idx = list(PS).index(override)
            check(words[7] == 1 << idx and reads == list(PS)[:idx+1] and not words[6], case)
        else:
            check(reads == list(PS) and words[7] == 0 and words[11:13] == (ENTRY, 99999999)
                  and words[6] == (31 if case == "corrupt" else 63), case + " PS fields")
    return dict(case=case, stop=hex(stop), ps_reads=len(reads), report_sha256=sha(raw),
                header=words[:16], phase_failure_error=words[49:52])


def main(folder):
    check(u.__version__ == "2.1.4", "emulator version")
    directory = Path(folder).resolve()
    check(directory.parent == WORK.resolve(), "use the isolated ARM output")
    build = json.loads((directory / "build.json").read_text())
    for name, value in build["inputs"].items():
        check(sha((ROOT / name).read_bytes()) == value, "input changed " + name)
    result = dict(scope="ARM_EMULATION_ONLY", emulator="Unicorn 2.1.4 Cortex-A9",
                  source=sha(Path(__file__).read_bytes()), board_tested=False, deployable=False,
                  build_sha256=sha((directory / "build.json").read_bytes()), jobs={})
    for jid, job in enumerate(("FFN3", "OUT")):
        segs, syms = image(directory, job, build["jobs"][job])
        cases = [execute(segs, syms, jid, case) for case in
                 ("cold", "mode", "cache", "reentry", "abort", "corrupt")]
        cases.extend(execute(segs, syms, jid, "bad-" + hex(addr), addr) for addr in PS)
        result["jobs"][job] = cases
        print(job, len(cases), "cases, PS-only, no mapped PL/GIC/DMA", flush=True)
    (directory / "arm-check.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
