#!/usr/bin/env python3
"""Counterexamples from the unchanged, archived ELF. Only local Cortex-A9 instruction emulation."""
from pathlib import Path
import collections
import struct
import sys

sys.dont_write_bytecode = True
from audit_w3_guard_fsbl import FSBL, ROOT, WORK, check, digest, dump, inputs, segments
from check_w3_matrix_arm import a, u

STATUS = 0xf800700c
BOOT = 0xf800025c
UART = 0xe000002c
LOCK = 0xf8000004
RESET = 0xf8000244
CASES = {
    "wrong-pe-sample": (2, 0x300), "boot-invalid-uart-stuck": (2, 0xe258),
    # Never attempt any boot medium, watchdog or reset operation, even as a follow-up.
    "clean-1": (0, 0xe3e4), "clean-2": (1, 0xe3e4), "clean-3": (2, 0xe3e4),
    "sticky-done": (2, 0xe3e4), "early-cpu1": (2, 0xe3e4),
    "sync-blocked": (2, 0x300), "flush-blocked": (2, 0x45f4),
    "disable-blocked": (2, 0x4660), "pll-not-ready": (2, 0x2b6c),
    "ddr1-mismatch": (2, 0x520), "ddr2-mismatch": (2, 0x520),
    "ddr1-uart-stuck": (2, 0xe1c8), "ps-error-uart-stuck": (2, 0xe0d8),
    "pcap-error-uart-stuck": (2, 0xe380), "ps-error-return": (2, 0x520),
    "pcap-error-return": (2, 0x520), "boot-1": (2, 0x1150), "boot-2": (2, 0xe300),
    "boot-3": (2, 0x1150), "boot-4": (2, 0x1150), "boot-5": (2, 0xe31c),
    "boot-6": (2, 0xe2c0), "boot-7": (2, 0x1150),
}
# At a known instruction boundary enter a vector with synthetic mode & LR.
# This tests the linked dispatch bodies, not hardware exception delivery.
VECTORS = {1: (0x1b, 0x4c44, 0x1344), 2: (0x13, 0x4c38, 0x1358),
           3: (0x17, 0x4c40, 0x136c), 4: (0x17, 0x4c3c, 0x1380),
           6: (0x12, 0x4c38, 0x131c), 7: (0x11, 0x4c38, 0x1330)}
INJECT = {}
for vector, (mode, default, poll) in VECTORS.items():
    for label, cut, end in (("default", 0xe0c4, default), ("registered", 0xe188, 0x520),
                            ("registered-uart-stuck", 0xe188, poll)):
        key = f"vector-{vector}-{label}"
        CASES[key] = (2, end)
        INJECT[key] = [cut, vector*4, mode]
WAITS = {x[2] for x in VECTORS.values()} | {0xe258, 0x300, 0x45f4, 0x4660, 0x2b6c, 0xe1c8, 0xe0d8, 0xe380}
MARKS = {0, 0x12c, 0x144, 0x158, 0x168, 0x174, 0x18c, 0x300, 0x38c, 0x398, 0x3e90,
         0x3ed4, 0x3ee4, 0xe0c4, 0x2c58, 0x2a94, 0x2b34, 0xe0cc, 0xe0f4, 0x45f4, 0x4660,
         0xe184, 0xe194, 0xe1a8, 0x2500, 0x2f64, 0xe1dc, 0xe224, 0xe230, 0xe34c, 0xe354,
         0xe3b0, 0x2bd8, 0xe36c, 0xe370, 0xe3c8, 0xe3dc, 0xe3e4, 0xe3e8, 0x520}


def simulate(blob, name, revision, end, folder):
    m = u.Uc(u.UC_ARCH_ARM, u.UC_MODE_ARM)
    m.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_A9)
    # These are synthetic pages. The DDR probes are private model RAM.
    for p, n in [(0, 0x30000), (0xffff0000, 65536), (0xf8000000, 65536), (0xf8f00000, 0x4000),
                 (0xe0000000, 4096), (0xe000d000, 4096), (0x100000, 4096), (0x200000, 4096)]:
        m.mem_map(p, n)
    for p, offset, n, size, flags in segments(blob):
        m.mem_write(p, blob[offset:offset+n] + bytes(size-n))

    def put(addr, v):
        m.mem_write(addr, struct.pack("<I", v))

    boot = int(name[-1]) if name.startswith("boot-") and name[-1].isdigit() else 0
    if name == "boot-invalid-uart-stuck":
        boot = 7
    values = {0xf8007080: revision << 28, 0xf800010c: 63, 0xf8000b74: 8192, 0xf8006054: 1,
              0xf800d010: 128 if name == "early-cpu1" else 0, STATUS: 4 if name == "sticky-done" else 0,
              BOOT: boot, 0xf8f02730: int(name in ("sync-blocked", "wrong-pe-sample"))}
    for address, val in values.items():
        put(address, val)
    m.reg_write(a.UC_ARM_REG_CPSR, 0x1d3)
    counts, events, calls, trace = collections.Counter(), [], [], []
    injected = []
    transitions = collections.Counter()
    previous = []
    vector_test = INJECT.get(name)
    reg = a.UC_ARM_REG_PC

    def instruction(c, pc, width, _):
        if previous and pc != previous[0]+previous[1]:
            transitions[(previous[0], pc)] += 1
        previous[:] = [pc, width]
        counts[pc] += 1
        if vector_test and pc == vector_test[0] and counts[pc] == 1:
            c.emu_stop()
            return
        if name == "wrong-pe-sample" and pc == 0x130:
            c.reg_write(a.UC_ARM_REG_R1, 1)
            injected.append(hex(pc))
        if pc in MARKS and counts[pc] <= 5:
            events.append(hex(pc))
        if pc == 0x2a94:
            calls.append(c.reg_read(a.UC_ARM_REG_R0))
        if (pc == 0xe0cc and name.startswith("ps-error")) or (pc == 0xe1dc and name.startswith("pcap-error")):
            # Explicit return-code injection, not a naturally occurring peripheral error.
            c.reg_write(a.UC_ARM_REG_R0, 1)
            injected.append(hex(pc))
        if pc == end and (pc not in WAITS or counts[pc] == 65):
            c.emu_stop()

    def access(c, op, addr, size, value, _):
        if not (0xe0000000 <= addr < 0xffff0000 or addr in (0x100000, 0x200000)):
            return
        pc = c.reg_read(reg)
        if op == u.UC_MEM_READ:
            if addr == 0xf8f027fc:
                put(addr, int((pc == 0x45f4 and name == "flush-blocked") or
                              (pc == 0x4660 and name == "disable-blocked")))
            if addr == UART:
                put(addr, 0 if name.endswith("uart-stuck") else 8)
            if (addr == 0x100000 and name.startswith("ddr1-")) or (addr == 0x200000 and name == "ddr2-mismatch"):
                put(addr, 0)
            if addr == 0xf800010c and name == "pll-not-ready":
                put(addr, 0)
            value = int.from_bytes(c.mem_read(addr, size), "little")
        trace.append([pc, "R" if op == u.UC_MEM_READ else "W", addr, size, value])

    m.hook_add(u.UC_HOOK_CODE, instruction)
    m.hook_add(u.UC_HOOK_MEM_READ | u.UC_HOOK_MEM_WRITE, access)
    m.emu_start(0, 0xfffffffc, count=500000, timeout=8000000)
    if vector_test:
        cut, offset, mode = vector_test
        check(m.reg_read(reg) == cut, (name, "missed vector injection point"))
        m.reg_write(a.UC_ARM_REG_CPSR, 0x1c0 | mode)
        m.reg_write(a.UC_ARM_REG_LR, cut+4)
        m.emu_start(offset, 0xfffffffc, count=200000, timeout=8000000)
        check(counts[offset] == 1, (name, "vector"))
    pc = m.reg_read(reg)
    check(pc == end and counts[pc] == (65 if pc in WAITS else 1), (name, hex(pc), events[-4:]))
    check(counts[0x2b34] == 0 and not counts[0xe2b0], "unexpected delay or medium")
    check(bool(counts[0xe3b0]) == (name == "sticky-done") and
          bool(counts[0x168]) == (name == "early-cpu1"), name)
    check(bool(injected) == name.startswith(("ps-error", "pcap-error", "wrong-pe")), name)
    if name == "wrong-pe-sample":
        check(not counts[0x144] and counts[0x178] == 1, name)
    check(not any(0x40000000 <= row[2] < 0x80000000 for row in trace), "unexpected PL")
    if end == 0xe3e4:
        check(any(r[2] == STATUS and r[0] == 0xe34c for r in trace), name)
        check([r[2] for r in trace if r[1] == "W" and r[2] < 0xf0000000 and r[0] in
              (0xe194, 0xe1a8)] == [0x100000, 0x200000], name)
    boundary = ("AFTER_WRONG_CORE_COMMON_START" if name == "wrong-pe-sample" else
                "DEFAULT_VECTOR_SELF_BRANCH" if 0x4c38 <= pc <= 0x4c44 else
                "HOST_CUTOFF_NO_PARK_EVIDENCE" if pc in WAITS else
                "STOP_BEFORE_WFE" if pc == 0xe3e4 else "FALLBACK_BRANCH_TO_SELF" if pc == 0x520 else
                "STOP_BEFORE_FALLBACK_OR_MEDIA")
    result = dict(vector_injection=vector_test, nonsequential_pc_edges=[[lo, hi, n] for (lo, hi), n in
                  sorted(transitions.items())], name=name, revision=revision+1, counters={hex(k): v for k, v in counts.items() if k in MARKS},
                  op_count=sum(counts.values()), entry=0, stop_pc=pc, visits_at_cut=counts[pc],
                  observation=boundary, original_elf=True, register_return_injection=injected, model_values=values,
                  blocks=events, calls=calls, transactions=trace)
    filename = folder / (name+".json")
    dump(filename, result)
    return dict(vector_injection=vector_test, observation=boundary, stop_pc=hex(pc), op_count=result["op_count"], calls=calls,
                ptrace_sha256=digest(filename), register_return_injection=injected, visits_at_cut=counts[pc],
                target_park_certified=False, mmio_model_only=True)


def run(folder, tables):
    folder.mkdir()
    elf, sources = inputs()
    results = {name: simulate(elf, name, rev, end, folder) for name, (rev, end) in CASES.items()}
    for version in (1, 2, 3):
        expect = [tables[f"ps7_{g}_init_data_{version}_0"]["address"] for g in
                  ("mio", "pll", "clock", "ddr", "peripherals")]
        check(results[f"clean-{version}"]["calls"] == expect, "table selection")
    check(results["sticky-done"]["calls"] == results["clean-3"]["calls"] + [0xe7ac], "post_config")
    dump(folder/"original.json", dict(elf=digest(FSBL), cases=results, board_tested=False, deployable=False,
          scope="UNCHANGED_ELF_FROM_RESET_VECTOR_UNICORN_ONLY", unicorn=u.__version__, script=digest(Path(__file__))))
    print("ORIGINAL_RESET_VECTOR", len(results), "modeled scenarios")


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve()
    check(path.parent == WORK.resolve(), "use one isolated audit directory")
    import json
    run(path / "original", json.loads((path / "ps7-tables.json").read_bytes()))
