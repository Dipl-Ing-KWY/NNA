#!/usr/bin/env python3
"""G3 supplemental native Unicorn CP15 run, including incomplete publication cutpoints.
No CP15 substitution, internal-function calls, host breakpoints for success, or physical access.
"""
from pathlib import Path
import collections
import hashlib
import struct
import sys

sys.dont_write_bytecode = True
from audit_w3_guard_fsbl import WORK, check, digest, dump
from check_w3_matrix_arm import a, u

PIN = "d63ab0dffecdda067886f3e8fde12ba6a2d33e7f87ca063f0c2272a609f0fd2c"
ENTRY, REPORT, MAIL, PARK, REJECT = 0x20000, 0x27000, 0x27100, 0x20248, 0x20254
COMMIT = 0x5041524b


MASKS = {"mask-irq": 0x80, "mask-a": 0x100, "mask-f": 0x40, "mask-all": 0x1c0}


def mask_probe():
    opcodes = (0xf10c01c0, 0xf57ff06f, 0xe10f0000)
    pairs = []
    for bits in range(8):
        core = u.Uc(u.UC_ARCH_ARM, u.UC_MODE_ARM)
        core.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_A9)
        core.mem_map(ENTRY, 4096, u.UC_PROT_READ | u.UC_PROT_EXEC)
        core.mem_write(ENTRY, struct.pack("<3I", *opcodes))
        initial = 0x13 | (bits << 6)
        core.reg_write(a.UC_ARM_REG_CPSR, initial)
        core.emu_start(ENTRY, ENTRY+12, count=4)
        after = core.reg_read(a.UC_ARM_REG_R0)
        check(after == initial | 0x80, (initial, after))
        pairs.append([initial, after])
    return {"opcodes": opcodes, "before_after": pairs}


def run_case(raw, name, kind, site, stage):
    core = u.Uc(u.UC_ARCH_ARM, u.UC_MODE_ARM)
    core.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_A9)
    core.mem_map(ENTRY, 0x1000, u.UC_PROT_READ | u.UC_PROT_EXEC)
    core.mem_map(0x21000, 0x1000, u.UC_PROT_READ)
    core.mem_map(REPORT, 0x1000, u.UC_PROT_READ | u.UC_PROT_WRITE)
    # Poison every otherwise unused byte before loading the actual segments.
    for base in (ENTRY, 0x21000, REPORT):
        core.mem_write(base, bytes([0xcd])*4096)
    ph, = struct.unpack_from("<I", raw, 28)
    for i, (base, n, prot) in enumerate(((ENTRY, 4096, 5), (0x21000, 4, 4), (REPORT, 32, 6), (MAIL, 4, 6))):
        k, off, va, pa, sz, msz, flags, _ = struct.unpack_from("<8I", raw, ph+32*i)
        check((k, va, pa, sz, msz, flags) == (1, base, base, n, n, prot), "file-backed layout")
        core.mem_write(base, raw[off:off+n])
    check(bytes(core.mem_read(REPORT, 32)) == bytes(32) and core.mem_read(MAIL, 4) == bytes(4), "initial")
    if kind == "tail":
        core.mem_write(0x20fff, b"\x01")
    core.reg_write(a.UC_ARM_REG_CPSR, 0x1d3)
    core.reg_write(a.UC_ARM_REG_R3, 0x91ce)  # challenge the clear at 0x20024
    counts, tokens = collections.Counter(), collections.Counter()
    writes, after, samples, boundary = [], [], [], []
    reg = a.UC_ARM_REG_PC
    pc_digest = hashlib.sha256()
    posted = []
    late = []

    def data(c, op, addr, width, value, _):
        pc = c.reg_read(reg)
        if posted:
            after.append([pc, addr])
        if op == u.UC_MEM_WRITE:
            check(REPORT <= addr < REPORT+32 and width == 4 and addr % 4 == 0, (name, hex(addr)))
            if addr == REPORT+28:
                posted.append(pc)
            if addr not in (REPORT+16, REPORT+20) or len(writes) < 8:
                writes.append([pc, addr-REPORT, value])
            return
        if addr == MAIL:
            s = c.reg_read(a.UC_ARM_REG_R6)
            check(s in (1, 2, 3) and width == 4 and pc == 0x20124, "bad mailbox access")
            tokens[s] += 1
            if (kind == "loss" and s >= stage) or (kind == "last" and tokens[s] < 4096):
                return
            val = (s+1 if kind == "skip" and s == stage else s)
            c.mem_write(MAIL, struct.pack("<I", val))
            samples.append([s, tokens[s], val])
        else:
            check((ENTRY <= addr and addr+width <= 0x21004) or (REPORT <= addr and addr+width <= REPORT+32),
                  (name, hex(addr)))

    def trace(c, pc, width, _):
        check(ENTRY <= pc < 0x202c0 and width == 4, (name, hex(pc)))
        pc_digest.update(struct.pack("<I", pc))
        counts[pc] += 1
        if kind in MASKS and pc == 0x201c8 and counts[pc] == site:
            reg_status = a.UC_ARM_REG_CPSR
            c.reg_write(reg_status, c.reg_read(reg_status) & ~MASKS[kind])
            boundary.append([pc, bytes(c.mem_read(REPORT, 32)).hex()])
        if kind == "late-mask" and site == pc and not boundary:
            reg_status = a.UC_ARM_REG_CPSR
            c.reg_write(reg_status, c.reg_read(reg_status) & ~0x1c0)
            boundary.append([pc, bytes(c.mem_read(REPORT, 32)).hex()])
        if site == pc and not boundary:
            boundary.append([pc, bytes(c.mem_read(REPORT, 32)).hex()])
            c.emu_stop()
        if pc == 0x20154 and kind == "loss":
            # Immediately after the last miss, too late to change the decision.
            c.mem_write(MAIL, struct.pack("<I", stage))
            late.append(pc)
        if pc in (PARK, REJECT) and counts[pc] == 16:
            c.emu_stop()

    core.hook_add(u.UC_HOOK_CODE, trace)
    core.hook_add(u.UC_HOOK_MEM_READ | u.UC_HOOK_MEM_WRITE, data)
    core.emu_start(ENTRY, 0xfffffffc, count=500000, timeout=10000000)
    if kind.startswith("mask-") or kind == "late-mask":
        check(len(boundary) == 1, name)
    elif site:
        check(boundary and core.reg_read(reg) == site, name)
    if kind in ("vector", "stale-tag"):
        # Explicit body injection, never a claim about physical exception routing.
        core.reg_write(a.UC_ARM_REG_CPSR, 0x1d7)
        core.emu_start(ENTRY+16, 0xfffffffc, count=256)
    pc, mask = core.reg_read(reg), core.reg_read(a.UC_ARM_REG_CPSR) & 0x1c0
    data = bytes(core.mem_read(REPORT, 32))
    fields = struct.unpack("<8I", data)
    first, commit = fields[3], fields[7]
    check(not after and posted in ([], [0x2023c]) and sum(w[1] == 12 and w[2] != 0 for w in writes) <= 1, name)
    if kind == "cut":
        check(not counts[PARK] and not counts[REJECT] and data.hex() == boundary[0][1], name)
        outcome = "UNKNOWN_NO_TERMINAL"
    elif kind == "late-mask":
        check(pc == PARK and counts[pc] == 16 and mask == 0 and posted and commit == COMMIT
              and first == 0x30004, (name, fields, hex(pc), hex(mask)))
        outcome = "UNKNOWN_MASK_AFTER_SAMPLE"
    elif kind == "stale-tag":
        # Deliberately violate the entry contract. Even a matching old r3 value
        # and a directly entered vector cannot establish a valid current report.
        check(pc == PARK and posted and commit == COMMIT and fields[:4] == (0, 0, 0, 3), (name, fields))
        outcome = "UNKNOWN_BEFORE_ARM"
    elif kind in ("mask-all", "mask-a", "mask-f"):
        check(pc == REJECT and counts[pc] == 16 and mask == ((0x1c0 & ~MASKS[kind]) | 0x80) and not posted and commit == 0
              and first == ((stage << 16) | 5), (name, fields, hex(pc), hex(mask)))
        outcome = "UNKNOWN_MASK_INCOMPLETE"
    elif kind == "vector" and (site <= 0x200b4 or site >= 0x20200):
        check(pc == REJECT and counts[pc] == 16 and boundary[0][1] == data.hex() and mask == 0x1c0, name)
        outcome = "REJECT_NOT_PARKED"
    else:
        expected = {"loss": 1, "skip": 2, "vector": 3, "tail": 6, "mask-irq": 5}.get(kind, 4)
        check(pc == PARK and counts[pc] == 16 and mask == 0x1c0 and posted and commit == COMMIT
              and fields[:4] == (0x57334731, 1, stage, (stage<<16) | expected)
              and fields[6] == (4 if kind == "vector" else 0), (name, fields, hex(pc)))
        outcome = "OBSERVED_PARK"
    if kind == "loss":
        check(fields[4:6] == (stage-1, 4096) and tokens[stage] == 4096 and late == [0x20154], name)
    if kind == "last":
        check(tokens == {1: 4096, 2: 4096, 3: 4096}, name)
    return dict(observation=outcome, pc=pc, masks=mask, visits=counts[pc], stage_first=hex(first),
                fields=fields, steps=sum(counts.values()), pc_sequence_sha256=pc_digest.hexdigest(),
                code_page_bytes_read=counts[0x20180], token_reads=dict(tokens), deliveries=samples,
                late_delivery=late, post_commit_data=after, selected_writes=writes,
                before_injection=boundary, vector_entry=ENTRY+16 if kind in ("vector", "stale-tag") else None)


def run(folder):
    image = folder/"guard.elf"
    check(digest(image) == PIN and u.__version__ == "2.1.4", "ELF or emulator")
    raw = image.read_bytes()
    cases = {"responsive": ("ok", 0, 3), "last-possible-all": ("last", 0, 3),
             "damage-last-page-byte": ("tail", 0, 2)}
    for stage in (1, 2, 3):
        for kind in ("loss", "skip"):
            cases[f"{kind}-{stage}"] = (kind, 0, stage)
    cases["vector-before-clear-with-stale-r3"] = ("stale-tag", 0x20024, None)
    for site in (0x2023c, 0x20240, 0x20248):
        cases[f"mask-after-sample-{site:x}"] = ("late-mask", site, None)
    for index, stage in enumerate((1, 3, 3), 1):
        for kind in MASKS:
            cases[f"{kind}-check-{index}"] = (kind, index, stage)
    for site in (0x20060, 0x20090, 0x20094, 0x2009c, 0x200a0, 0x200a8, 0x200ac, 0x200b0, 0x200b4, 0x200b8,
                 0x20180, 0x200fc, 0x20200, 0x2022c, 0x20230, 0x202a8, 0x202b8, 0x2023c, 0x20240, 0x20244):
        cases[f"vector-at-{site:x}"] = ("vector", site, {0x200b8: 1, 0x20180: 2, 0x200fc: 3}.get(site))
    for site in (0x20020, 0x20058, 0x20078, 0x200b0, 0x20124, 0x2022c, 0x20234, 0x2023c, 0x20240, 0x20244):
        cases[f"cut-at-{site:x}"] = ("cut", site, None)
    runs = {n: run_case(raw, n, *cfg) for n, cfg in cases.items()}
    counts = dict(collections.Counter(r["observation"] for r in runs.values()))
    dump(folder/"boundaries.json", dict(elf_sha256=PIN, cases=runs, counts=counts, unicorn=u.__version__,
         cp15="Unicorn built-in", mask_probe=mask_probe(), script=digest(Path(__file__)), deployable=False, board_tested=False))
    print("G3_NATIVE_MODEL", len(cases), counts)


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve()
    check(path.parent == WORK.resolve(), "use one isolated build folder")
    run(path)
