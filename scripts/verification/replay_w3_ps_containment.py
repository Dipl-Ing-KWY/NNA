#!/usr/bin/env python3
"""Exercise the actual A32 boot path and a separate Icarus supervisor in one offline session."""
from pathlib import Path
import json
import re
import struct
import sys

sys.dont_write_bytecode = True
from audit_w3_guard_fsbl import FSBL, ROOT, check, digest, dump, sha
from check_w3_matrix_arm import PS, ENTRY, LOG, a, u
from w3_aon_bridge import EPOCH, Supervisor, compile_rtl

BASE, STATE, PORT, SOURCE, XOR = 0x20000, 0x2d000, 0x30000000, 0x04000000, 0xc0000000
WORK = ROOT/"build/w3-ps-contain"
STATUS, RESET, LOCK, UNLOCK = 0xf800700c, 0xf8000244, 0xf8000004, 0xf8000008
EXPECTED = "c0c5c544ee9ece9b72962caf604e8e6f8b3a40b7b2d22e5e5f0c14494299d18f"
SEGS = ((ENTRY, 747296), (0x80b7000, 70672), (LOG, 464))
RW = u.UC_HOOK_MEM_READ | u.UC_HOOK_MEM_WRITE
SLOT = 4000000
IMAGE = "830995c0872ee666cde2ba8f9d44325b5e7c4c3408dc8052f74a186a6b6c0739"
PAYLOAD = "ba21a5912f002b36e16deeda286699b05dcd4f2b6f724d042938228c6cde6d25"
PINS = {
    "nm.txt": "7521101c8ad1226b988b51e1fc3ee4bfaa9438cd65c3c5994d72213f96c875fd",
    "payload.json": "b08b8605c772595e23cae30e6c11503b36ac9005cf37d7f29a9090efbae3ea10",
    "audit/ps7-tables.json": "b58ffe1c8ef58bc44952695c9d6672e4a1108d0ecc29e60c946b8ebababcabfa",
}
SCENARIOS = """
precheck-failed before-fetch reset-first vector-gap report-init
stale-ocm wrong-boot wrong-revision cpu1-unexpected busy-master
sticky-high high-then-low unknown-status status-vector mio-pending
pll-stall ddr-stall ddr-pending second-gate-high prior-tag
lock-pending rst2-pending rst22-pending relock-pending tail-stuck
unclean-scu dirty-ddr partial-write first-read-pending first-corrupt
second-pass-corrupt second-read-pending host-live-cpu lost-gate-ack cpu-reset
ref-stop no-ack broken-block broken-cores broken-masters
late-ack drop normal-1 normal-2 normal-3
handoff-stop ddr-vector-gap observer-first observer-last publication
late-mask late-corrupt other-master freeze-after-ack host-1
host-2 host-3 host-4 host-5 host-6
cpu-1 cpu-2 cpu-3 cpu-4 cpu-5
cpu-6 complete-no-ack post-action-pending observer-reject host-tail-complete
stale-event missing-premise wrong-ack reset2-ineffective reset22-ineffective
relock-ineffective stale-report-flag stale-vector mid-load-pl-pulse
old-feedback lost-drain drain-gap old-sensors
""".split()


def read(f):
    return json.loads(f.read_bytes())


def simulate(folder, exe, name):
    s = Supervisor(exe)
    try:
        return boot(folder, s, name)
    finally:
        s.close()


def boot(folder, s, name):
    for file, pin in PINS.items():
        check(digest(folder/file) == pin, file)
    b = read(folder/"build.json")
    legacy = read(folder/"payload.json")
    program = (folder/"chain.model.elf").read_bytes()
    check(sha(program) == b["image"] == IMAGE and b["entry"] == BASE and b["deployable"] is False, "boot input")
    check(struct.unpack_from("<II", program, 24) == (BASE, 52) and
          struct.unpack_from("<HH", program, 42) == (32, 1) and
          struct.unpack_from("<8I", program, 52) == (1, 4096, BASE, BASE, 9768, 9768, 5, 4096) and
          (b["offset"], b["size"]) == (4096, 9768), "load header")
    symbols = {k: int(x, 16) for x, k in re.findall(r"^([0-9a-f]+) \w (\w+)$",
               (folder/"nm.txt").read_text(), re.M)}
    check(symbols["_start"] == BASE and symbols["silent"] == 0x20104, "branch addresses")
    data = b"".join((FSBL.parent/f"FFN3-{i}.bin").read_bytes() for i in range(3))
    check(sha(data) == b["payload"] == PAYLOAD and len(data) == 818432 and legacy["expected_report"] == EXPECTED, "staged")
    cpu = u.Uc(u.UC_ARCH_ARM, u.UC_MODE_ARM)
    cpu.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_A9)
    cpu.reg_write(a.UC_ARM_REG_CPSR, 0x1d3)
    reg = a.UC_ARM_REG_PC
    rd, wr, ex = u.UC_PROT_READ, u.UC_PROT_WRITE, u.UC_PROT_EXEC

    def put(pa, value):
        cpu.mem_write(pa, struct.pack("<I", value))

    def get(pa):
        return struct.unpack("<I", cpu.mem_read(pa, 4))[0]

    def mirror(pa, value):
        put(pa ^ XOR, value)
        if pa in PS:
            put(pa, value)

    def report():
        return list(struct.unpack("<12I", cpu.mem_read(STATE, 48)))

    def map_region(addr, size, mode):
        cpu.mem_map(addr, (size+4095) & ~4095, mode)

    map_region(BASE, b["size"], rd | ex)
    cpu.mem_write(BASE, program[b["offset"]:b["offset"]+b["size"]])
    map_region(STATE, 0x3000, rd | wr)
    map_region(PORT, 4096, rd | wr)
    map_region(SOURCE, len(data), rd)
    cpu.mem_write(SOURCE, data)
    put(PORT, EPOCH)
    put(PORT+4, 62 if name == "missing-premise" else 63)
    if name == "stale-event":
        put(PORT+12, (EPOCH-1) << 8 | 1)
    for pa, size in SEGS:
        map_region(pa, size, rd | wr)
        if pa != LOG:
            cpu.mem_write(pa, b"\xcd"*size)
    if name == "dirty-ddr":
        put(LOG, 0x57335231)
    if name == "stale-report-flag":
        put(LOG+460, 7)
    if name == "stale-vector":
        put(STATE, 0x57334331)
        put(STATE+4, EPOCH)
        put(STATE+8, 5)
    if name == "stale-ocm":
        put(STATE+12, 0x10007)
    for page in {x & ~4095 for x in PS}:
        # Memory hooks reject any guest write to the observer view. Its model
        # must be host-writable for lock and reset side effects during callbacks.
        map_region(page, 4096, rd | wr)
    for page in (0xf8000000, 0xf8003000, 0xf8005000, 0xf8006000, 0xf8007000,
                 0xf8f00000, 0xf8f02000, 0xe0000000, 0xe000d000):
        map_region(page ^ XOR, 4096, rd | wr)

    revision = {"normal-1": 1, "normal-2": 2, "wrong-revision": 4}.get(name, 3)
    seeds = {**PS, 0xf8007080: (revision-1) << 28, RESET: 0, 0xf8000108: 8, 0xf8000170: 0,
             0xf8000b74: 8192, 0xf8f00040: 0x100000, 0xf8f00044: 0xffe00000, 0xf8007000: 0x40000000}
    if name == "wrong-boot":
        seeds[0xf800025c] = 5
    if name == "cpu1-unexpected":
        seeds[RESET] = 2
    if name == "pll-stall":
        seeds[0xf800010c] = 0
    if name == "ddr-stall":
        seeds[0xf8006054] = 0
    if name in ("sticky-high", "high-then-low"):
        seeds[STATUS] = 4
    if name == "busy-master":
        seeds[0xf8003138] = 1
    for pa, value in seeds.items():
        mirror(pa, value)

    markers, writes, samples, reads, log_writes, blocks = [], [], [], [], [], []
    outstanding, cut, requests = [], [], []
    stats = dict(entry=0, stop=0, early=0, slots=0, observer=False, vector=False,
                 witness_satisfied=False, payload_complete=False, bus_ops=0, first_pc=None, witness=None)
    state = {"last": 0, "obs": 0, "tables": 0, "pending_clear": False}
    table_events = []
    stats["revision"] = revision

    def halt(label, mode="normal", pending=None):
        if not cut:
            cut.append(dict(point=label, pc=cpu.reg_read(reg), stage=s.o["stage"], ref=s.o["cycle"], mode=mode))
            if pending:
                outstanding.append(pending)
        cpu.emu_stop()

    def tick():
        if not s.tick()["release_cpu"]:
            halt("supervisor-withdrew-release")

    def record(c, op, pa, size, value, _):
        if cut:
            return
        pc = c.reg_read(reg)
        check(BASE <= pc < BASE+b["size"] and size == 4 and pa < STATE+48, ("state", hex(pc), hex(pa)))
        if pa == STATE+20 and value > 1:
            return
        markers.append([s.o["cycle"], pc, pa-STATE, value])
        if pa == STATE+16:
            state["tables"] = value
            tick()
        if pa == STATE+36:
            stats["bus_ops"] = value
        if pa == STATE+24 or pa == STATE+28:
            check(len(blocks) == (0 if pa == STATE+24 else 27) + value-1 and
                  s.o["stage"] == (5 if pa == STATE+24 else 6) and 1 <= value <= 27, "DDR order")
            base, length, expected = legacy["ddr_blocks"][value-1]
            check(sha(bytes(c.mem_read(base, length))) == expected, "completed block differs")
            blocks.append([s.o["stage"], value, base, length, expected])
            if name == "mid-load-pl-pulse" and pa == STATE+24 and value == 4:
                mirror(STATUS, 4)
                s.i["precheck_ok"] = 0  # model independent, continuously sampled veto
                tick()
                mirror(STATUS, 0)
                s.i["precheck_ok"] = 1
            else:
                tick()
        if name == "report-init" and pa == STATE+8:
            halt("ocm-report-initialization")
        if name == "host-live-cpu" and pa == STATE+24 and value == 1:
            stats["host_cut"] = s.o["cycle"]
            s.heart = False
        if name == "second-pass-corrupt" and pa == STATE+28 and value == 1:
            put(ENTRY+0x8000, get(ENTRY+0x8000) ^ 1)

    def port(c, op, pa, size, value, _):
        if cut:
            return
        check(size == 4 and BASE <= c.reg_read(reg) < BASE+b["size"], "mailbox access")
        if op == u.UC_MEM_READ:
            check(pa in (PORT, PORT+4, PORT+12), "unexpected request")
            return
        code, epoch = value & 255, value >> 8
        check(pa == PORT+8 and epoch == EPOCH and code in (1, 2, 3, 4, 5, 15), "event identity")
        check(code == 15 or s.o["stage"] == get(STATE+8) == code, "phase divergence")
        check((code == 15) == bool(get(STATE+12)), "first cause")
        if code == 5:
            check(len(blocks) == 27 and get(STATE+32) == 204608, "partial staging")
        requests.append([s.o["cycle"], c.reg_read(reg), epoch, code])
        s.event(code, epoch)
        if not s.o["release_cpu"]:
            halt("target-fault" if code == 15 else "event-refusal")
            return
        check(s.o["stage"] == code+1 and s.i["req_toggle"] == s.o["ack_toggle"], "unconfirmed ack")
        if name != "lost-gate-ack" or code != 1:
            put(PORT+12, value+1 if name == "wrong-ack" else value)
        if name == f"host-{code+1}":
            halt("host-disconnected", "host")
        if name == f"cpu-{code+1}":
            halt("core-no-progress")
        if name == "second-gate-high" and code == 1:
            mirror(STATUS, 4)
        if name == "cpu-reset" and code == 2:
            halt("core-reset", "cpu-reset")
        if name == "unclean-scu" and code == 3:
            mirror(0xf8f02100, 1)
        if name == "prior-tag" and code == 1:
            mirror(0xf8000258, 0xf0000000)

    def access(c, op, raw, size, value, _):
        if cut:
            return
        pc, stage = c.reg_read(reg), s.o["stage"]
        pa = raw ^ XOR
        read_op = op == u.UC_MEM_READ
        check(BASE <= pc < BASE+b["size"] and size == 4 and pa%4 == 0 and
              pa not in (0xf8000200, 0xf8007034), ("invalid device proxy", hex(pa)))
        if read_op:
            if ((name in ("unknown-status", "status-vector") and pa == STATUS) or
                (name == "mio-pending" and pa == 0xf8000b40) or
                (name == "ddr-pending" and pa == 0xf8006054) or
                (name == "lock-pending" and stage == 3 and pa == 0xf800000c and get(raw) == 0)):
                halt("nonreturning-register", "vector" if name == "status-vector" else "normal",
                     ["R", pa, pc])
                return
            if stage == 3 and ((name == "reset2-ineffective" and pa == RESET and get(raw) == 2)
                               or (name == "reset22-ineffective" and pa == RESET and get(raw) == 34)
                               or (name == "relock-ineffective" and pa == 0xf800000c and
                                   get(RESET ^ XOR) == 34 and get(raw) == 1)):
                mirror(pa, 0)
                stats["ineffective_readback"] = pa
            value = get(raw)
            samples.append([stage, pc, pa, value])
            if name == "high-then-low" and pa == STATUS:
                state["pending_clear"] = True
        else:
            if stage == 3 and ((name == "rst2-pending" and pa == RESET and value == 2)
                               or (name == "rst22-pending" and pa == RESET and value == 34)
                               or (name == "relock-pending" and pa == LOCK)):
                halt("nonreturning-control-write", pending=["W", pa, pc, value])
                return
            check(stage in (1, 3) and pa not in (STATUS, 0xf8000900, 0xf8000240, 0xf8000258),
                  ("unapproved write", stage, hex(pa)))
            if pa in (UNLOCK, LOCK):
                check((pa, value) in ((UNLOCK, 0xdf0d), (LOCK, 0x767b)), "lock command")
                mirror(0xf800000c, int(pa == LOCK))
            if pa == RESET:
                check(stage == 3 and not get(0xf800000c ^ XOR), "CPU1 outside protected window")
            if pa in PS:
                put(pa, value)
            writes.append([stage, pc, pa, value])
        if state["tables"] and stage == 1 and stats["bus_ops"] < {1:154, 2:156, 3:155}.get(revision, 0):
            table_events.append(["R" if read_op else "W", pa, value])

    def code(c, pc, width, _):
        if cut:
            return
        if stats["first_pc"] is None:
            stats["first_pc"] = pc
        if pc == BASE:
            stats["entry"] += 1
            if name in ("cpu-1", "reset-first"):
                halt("entry", "cpu-reset" if name == "reset-first" else "normal")
            if name == "host-1":
                halt("host-disconnected", "host")
        if pc == BASE+0x68:
            stats["ocm_vbar"] = c.reg_read(a.UC_ARM_REG_R1)  # guest MRC at 0x20064
        if pc == BASE+0x5c and name == "vector-gap":
            halt("before-vbar")
        if pc == symbols["chain"] and name == "stale-vector":
            halt("vector-before-clean-record", "vector")
        if pc == symbols["tail"] and name == "tail-stuck":
            halt("before-tail")
        if pc == symbols["silent"]:
            stats["early"] += 1
            if stats["early"] == 4:
                halt("silent-local-loop")
        if pc == symbols["enter_observer"]:
            check(s.o["stage"] == 6 and len(blocks) == 54 and get(STATE+28) == 27 and not get(STATE+12),
                  "early DDR attempt")
            stats["payload_complete"] = True
            if name == "handoff-stop":
                halt("before-ddr-handoff")
                return
            c.mem_protect(ENTRY, (SEGS[0][1]+4095) & ~4095, rd | ex)
        if pc == ENTRY:
            check(not stats["observer"] and stats["payload_complete"] and s.o["stage"] == 6, "duplicate DDR entry")
            if name == "observer-reject":
                put(LOG, 1)  # after transfer, before the original observer validates its clean report
            if name == "host-tail-complete":
                stats["host_cut"] = s.o["cycle"]
                s.heart = False
            stats["observer"] = True
            stats["cpsr_at_ddr"] = c.reg_read(a.UC_ARM_REG_CPSR)
            check(stats["cpsr_at_ddr"] == 0x400001df, ("DDR CPSR", hex(stats["cpsr_at_ddr"])))
        if pc == ENTRY+0x74 and name == "ddr-vector-gap":
            halt("DDR-vbar-not-installed")
        if pc == ENTRY+0x7c:
            stats["vector_isb"] = True
        if pc == ENTRY+0x22c:
            stats["vbar"] = c.reg_read(a.UC_ARM_REG_R3)  # original guest MRC at 0x08000228
            stats["vector"] = stats["vbar"] == ENTRY and stats.get("ocm_vbar") == BASE and stats.get("vector_isb")
        if pc == ENTRY+0x134:
            halt("observer-rejection")
        if pc == ENTRY+0xcc:
            stats["stop"] += 1
            if stats["stop"] == 1 and name == "late-mask":
                cr = a.UC_ARM_REG_CPSR
                c.reg_write(cr, c.reg_read(cr) & ~0x40)
            if stats["stop"] == 1 and name == "late-corrupt":
                put(LOG+96, get(LOG+96) ^ 1)
            if stats["stop"] == 1 and name == "other-master":
                mirror(0xf8003100, 1)
            if stats["stop"] == 8:
                c.emu_stop()

    def observer(c, op, pa, size, value, _):
        if cut:
            return
        check(stats["observer"] and op == u.UC_MEM_READ and size == 4 and pa in PS, "observer device access")
        if ((name == "observer-first" and pa == 0xf800025c) or
                (name == "observer-last" and pa == STATUS)):
            halt("observer-read-pending", pending=["R", pa, c.reg_read(reg)])
            return
        reads.append([c.reg_read(reg), pa, get(pa)])

    def publish(c, op, pa, size, value, _):
        if cut or not stats["observer"]:
            return
        pc = c.reg_read(reg)
        if name == "publication" and pa == LOG+4 and value == 2:
            halt("publication-not-confirmed", pending=["W", pa, pc, value])
            return
        log_writes.append([pc, pa, size, value])

    def inject_ddr(c, op, pa, size, value, _):
        if cut or stats["observer"]:
            return
        if name == "partial-write" and op == u.UC_MEM_WRITE:
            halt("partial-ddr-word", pending=["W", pa, c.reg_read(reg), value])
        if name == "first-read-pending" and op == u.UC_MEM_READ:
            halt("first-verify-incomplete", pending=["R", pa, c.reg_read(reg)])
        if name == "first-corrupt" and op == u.UC_MEM_READ:
            put(pa, get(pa) ^ 1)
        if name == "second-read-pending" and op == u.UC_MEM_READ and s.o["stage"] == 6:
            halt("second-verify-incomplete", pending=["R", pa, c.reg_read(reg)])

    def change(c, pc, size, _):
        if state["pending_clear"]:
            state["pending_clear"] = False
            mirror(STATUS, 0)
            stats["cleared_at"] = pc

    def hook(kind, callback, start, end=None):
        cpu.hook_add(kind, callback, begin=start, end=start if end is None else end)

    def outside(c, op, pa, size, value, _):
        raise ValueError(("page padding touched", hex(pa), hex(c.reg_read(reg))))
    for addr, length in (*SEGS, (SOURCE, len(data)), (BASE, b["size"])):
        if length % 4096:
            hook(RW, outside, addr+length, addr+((length+4095) & ~4095)-1)
    for addr in [BASE, BASE+0x5c, BASE+0x68, ENTRY+0x22c, symbols["chain"], symbols["tail"], symbols["silent"], symbols["enter_observer"],
                 ENTRY, ENTRY+0x74, ENTRY+0x7c, ENTRY+0xcc, ENTRY+0x134]:
        hook(u.UC_HOOK_CODE, code, addr)
    if name == "high-then-low":
        hook(u.UC_HOOK_CODE, change, BASE, BASE+0x900)
    hook(u.UC_HOOK_MEM_WRITE, record, STATE, STATE+0xfff)
    hook(RW, port, PORT, PORT+4095)
    hook(RW, access, 0x20000000, 0x2000dfff)
    hook(RW, access, 0x38000000, 0x38f02fff)
    hook(RW, observer, 0xf8000000, 0xf8ffffff)
    hook(u.UC_HOOK_MEM_WRITE, publish, LOG, LOG+463)
    for addr in (ENTRY+0x1234,):
        hook(RW, inject_ddr, addr)

    # The POR/identity inputs below are test stimuli, not physical observations.
    s.arm(eligible=name != "precheck-failed")
    if s.o["release_cpu"] and name in ("before-fetch", "ref-stop", "no-ack", "broken-block",
                                        "broken-cores", "broken-masters", "late-ack", "drop",
                                        "drain-gap", "old-sensors"):
        halt("released-no-fetch", "reference" if name == "ref-stop" else "normal")
    if name == "host-live-cpu":
        check(s.heart, "initial lease")
    pc = BASE
    while s.o["release_cpu"] and not cut and stats["stop"] < 8:
        cpu.emu_start(pc, 0xfffffffc, count=SLOT, timeout=30000000)
        pc = cpu.reg_read(reg)
        stats["slots"] += 1
        check(not cpu.query(u.UC_QUERY_TIMEOUT), ("HOST emulation wall timeout", name))
        if cut and cut[-1]["mode"] == "vector":
            # Explicit body injection after the stopped read. No guarantee that
            # a real transaction delivers a synchronous abort, so retain pending.
            cut[0]["mode"] = "injected-body"
            stats["direct_vector"] = True
            cpu.reg_write(a.UC_ARM_REG_CPSR, 0x1d7)
            cpu.emu_start(BASE+16, 0xfffffffc, count=96)
            pc = cpu.reg_read(reg)
            expected = 0 if name == "stale-vector" else 0x10084
            check(pc == symbols["silent"] and get(STATE+12) == expected, ("direct trap", hex(pc), report()))
            stats["direct_vector_first"] = get(STATE+12)
        if not cut and stats["stop"] < 8:
            tick()
        check(stats["slots"] <= 100, "model step cutoff")
    if stats["stop"] == 8:
        raw = bytes(cpu.mem_read(LOG, 464))
        terminal_mask = cpu.reg_read(a.UC_ARM_REG_CPSR) & 0x1c0
        # Both views must still agree. Only this witness is allowed to issue 6.
        witness = dict(one_entry=stats["entry"] == 1, vector=stats["vector"], observer=stats["observer"],
                       pc=pc == ENTRY+0xcc and get(pc) == 0xeafffffe, mask=terminal_mask == 0x1c0,
                       payload=stats["payload_complete"], report=sha(raw) == EXPECTED,
                       samples=[x[1:] for x in reads] == [[k, v] for k, v in PS.items()],
                       isolated=all(get(k) == get(k ^ XOR) == v for k, v in PS.items()),
                       last_report_write=log_writes[-1][1:] == [LOG+4, 4, 2],
                       session=report()[:4] == [0x57334331, EPOCH, 6, 0])
        stats["report_hex"] = raw.hex()
        stats["witness"], stats["report_sha256"] = witness, sha(raw)
        if all(witness.values()):
            stats["witness_satisfied"] = True
            stats["witness_start"] = s.o["cycle"]
            s.event(6)
            stats["witness_accepted"] = s.o["cycle"] if s.o["complete"] else None
        else:
            halt("witness-refused")
    if s.o["release_cpu"]:
        check(cut, "no terminal disposition")
        if name == "old-sensors":
            s.sensors = [1, 1, 1, 1, 1, EPOCH]
        s.wait_action(cut[-1]["mode"])
    if s.o["isolate_req"]:
        for pa in range(0xf8003100, 0xf8003140, 8):
            if get(pa ^ XOR) & 15:
                outstanding.append(["PL330-active", pa, get(pa ^ XOR)])
        if name == "post-action-pending":
            outstanding.append(["external-master", "not-drained"])
        s.finish("no-ack" if name == "complete-no-ack" else name, pending=bool(outstanding))
    ref_lost = any(not row[0][0] for row in s.trace)
    lost_log = name == "host-tail-complete"
    conclusion = ("UNKNOWN" if ref_lost or lost_log or s.o["unknown"] or not s.o["contained"] else
                  "MODEL_SIX_HELD" if s.o["complete"] else "MODEL_FAULT_HELD")
    return dict(name=name, cpu=stats, ref=s.evidence(), state=report(), pc=cpu.reg_read(reg),
                first_cut=cut, unresolved=outstanding, cpu_cpsr=cpu.reg_read(a.UC_ARM_REG_CPSR),
                table_events=table_events, control_writes=writes, control_reads=samples, samples=reads,
                report_writes=log_writes, blocks=blocks, state_writes=markers, events=requests,
                result=conclusion, physical_isolation_proven=False, reference_lost=ref_lost,
                terminal_host_record_lost=lost_log, emulated_initial_ps=sorted(seeds.items()))


def run(folder, out):
    check(folder.parent == out.parent == WORK.resolve() and re.fullmatch("run-[0-9]+", out.name), "model folders")
    check(len(SCENARIOS) == len(set(SCENARIOS)), "case inventory")
    out.mkdir()
    raw = out/"cases"
    raw.mkdir()
    exe = compile_rtl(out)
    results = {}
    for name in SCENARIOS:
        v = simulate(folder, exe, name)
        file = raw/(name+".json")
        dump(file, v)
        results[name] = digest(file)
        print(name, v["result"], v["ref"]["final"]["stage"], v["ref"]["final"]["reason"], flush=True)
    dump(out/"manifest.json", dict(cases=results, model=IMAGE, inputs=PINS, boot=digest(folder/"build.json"),
        rtl=digest(out/"rtl-build.json"), supervisor=digest(Path(__file__).with_name("w3_aon_bridge.py")),
        stimulus=digest(Path(__file__)), unicorn=u.__version__, python=sys.version, vvp_rc=0,
        reference_phase_ns="2+(slot%5)", period_ns=10, instructions_per_slice=SLOT, deployable=False,
        step_policy="one per table header/block/slice, handshake ticks and explicit fault wait, heartbeat every 6",
        board="NOT_RUN", no_simulated_time_to_hardware_conversion=True))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: replay_w3_ps_containment.py BUILD FRESH_RUN")
    run(*(Path(x).resolve() for x in sys.argv[1:]))
