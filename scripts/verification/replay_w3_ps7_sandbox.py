#!/usr/bin/env python3
"""Offline G4, separate from the OCM-only guard. Runs real linked PS7 table instructions in Unicorn."""
from pathlib import Path
import os
import re
import struct
import subprocess
import sys

sys.dont_write_bytecode = True
from audit_w3_guard_fsbl import WORK, ROOT, TOOLS, GROUPS, check, digest, dump, inputs, compiler, sha
from check_w3_matrix_arm import a, u

SOURCE = ROOT / "tests/dma/board/w3_standalone/verify"
ENTRY, R, TOKEN, STATUS = 0x20000, 0x27000, 0x27100, 0xf800700c
SEED = {0xf800010c: 63, 0xf8000b74: 8192, 0xf8006054: 1}
# Keep the original table interpreter and memcpy. Reduce only the two
# conditionally executed immediate loads for the retry counter in model RAM.
RANGES = [(0x2a94, 0x2bd8), (0x5d40, 0x6320), (0xe860, 0x10510)]
PATCH = {0x2b54: (0x03a03ce1, 0x03a03040), 0x2b58: (0x034035f5, 0x03403000)}


def words(buf):
    return struct.unpack("<%dI" % (len(buf)//4), buf)


def compile_model(folder, tables):
    code = []
    banks = []
    elf, _ = inputs()
    for revision in range(1, 4):
        entries = []
        for g in GROUPS:
            t = tables[f"ps7_{g}_init_data_{revision}_0"]
            pa, size = t["address"], t["length"]
            raw = elf[pa+4096:pa+4096+size]
            check(sha(raw) == t["sha256"] and size % 4 == 0, "table input")
            entries.append("{%d,%d,%d}" % (pa, size//4, len(code)))
            code.extend(words(raw))
        banks.append("{"+",".join(entries)+"}")
    header = ("static const table bank[3][5]={" + ",\n".join(banks) + "};\n" +
              "static const u32 expected[]={" + ",".join(hex(x)+"u" for x in code) + "};\n")
    (folder/"ps7_bound.h").write_bytes(header.encode())
    gcc = TOOLS / "arm-none-eabi-gcc.exe"
    src = [SOURCE / ("ps7_sandbox."+s) for s in ("S", "c", "ld")]
    flags = [str(gcc), "-mcpu=cortex-a9", "-marm", "-mfloat-abi=soft", "-ffreestanding", "-fno-builtin",
             "-fno-stack-protector", "-fno-unwind-tables", "-nostdlib", "-fno-pic", "-Os", "-Wall", "-Wextra",
             "-Werror", "-I."]
    # The assembler STT_FILE would otherwise inherit a random cc*.o name.
    commands = [flags+["-c", str(src[i]), "-o", out] for i, out in enumerate(("vectors.o", "sandbox.o"))]
    commands.append(flags+["-Wl,--build-id=none", "-Wl,-T,"+str(src[-1]), "vectors.o", "sandbox.o",
                           "-o", "sandbox.model.elf"])
    log = []
    for cmd in commands:
        run = subprocess.run(cmd, cwd=folder, capture_output=True, timeout=60,
                             env={**os.environ, "TMP": str(folder), "TEMP": str(folder)})
        log.append(dict(argv=cmd, rc=run.returncode, stdout=run.stdout.decode(), stderr=run.stderr.decode()))
        if run.returncode:
            raise RuntimeError(log[-1])
    image = folder / "sandbox.model.elf"
    dis = compiler(folder, "objdump", "-d", image.name)
    (folder / "sandbox.disasm.txt").write_bytes(dis)
    sym = compiler(folder, "nm", "-n", image).decode()
    stop = int(re.search(r"^([0-9a-f]+) T sandbox_stop$", sym, re.M)[1], 16)
    model = bytearray(0x11000)
    for lo, hi in RANGES:
        model[lo:hi] = elf[4096+lo:4096+hi]
    for pc, (before, after) in PATCH.items():
        check(struct.unpack_from("<I", model, pc)[0] == before, "interpreter revision")
        struct.pack_into("<I", model, pc, after)
    meta = dict(scope="MODEL_ONLY_NOT_LINKED_TO_FSBL_ENTRY", elf_sha256=digest(image),
                ps7_bound_sha256=sha(header.encode()), interpreter_sha256=sha(model[0x2a94:0x2bd8]),
                original_sha256=sha(elf), original_interpreter_sha256=sha(elf[0x3a94:0x3bd8]),
                mapped_fragments_sha256=sha(model), compiler=digest(gcc), commands=log,
                source={f.name: digest(f) for f in src}, patch={hex(k): list(map(hex,v)) for k,v in PATCH.items()},
                stop_pc=stop, retry_count=64, script=digest(Path(__file__)), disassembly=sha(dis))
    dump(folder / "model-build.json", meta)
    return image.read_bytes(), bytes(model), stop, meta


def execute(name, revision, image, mapping, stop, tables):
    m = u.Uc(u.UC_ARCH_ARM, u.UC_MODE_ARM)
    m.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_A9)
    check(image[:7] == b"\x7fELF\x01\x01\x01" and
          struct.unpack_from("<HHII", image, 16) == (2, 40, 1, ENTRY), "model ABI")
    ph, = struct.unpack_from("<I", image, 28)
    check(struct.unpack_from("<HH", image, 42) == (32, 1), "model load count")
    kind, ofs, va, pa, size, mem, flags, _ = struct.unpack_from("<8I", image, ph)
    check(kind == 1 and va == pa == ENTRY and size == mem <= 0x5000 and flags == 5, "model load")
    m.mem_map(ENTRY, 0x5000, u.UC_PROT_READ | u.UC_PROT_EXEC)
    m.mem_write(ENTRY, image[ofs:ofs+size])
    m.mem_map(0x25000, 0x3000, u.UC_PROT_READ | u.UC_PROT_WRITE)
    for lo, hi in RANGES:
        low = lo & ~4095
        m.mem_map(low, ((hi+4095)&~4095)-low, u.UC_PROT_READ | (u.UC_PROT_EXEC if lo < 0xe860 else 0))
        m.mem_write(lo, mapping[lo:hi])
    for page in [0xf8000000, 0xf8006000, 0xf8007000, 0xe0000000, 0xe000d000]:
        m.mem_map(page, 4096, u.UC_PROT_READ | u.UC_PROT_WRITE)

    def put(addr, v):
        m.mem_write(addr, struct.pack("<I", v))

    def get(addr):
        return struct.unpack("<I", m.mem_read(addr, 4))[0]

    for addr, value in SEED.items():
        put(addr, value)
    put(TOKEN+4, revision)
    if name in ("sticky-high", "high-then-low"):
        put(STATUS, 4)
    if name == "bad-opcode":
        put(0xfd8c, 0x52)
    if name == "bad-address":
        put(0x10368, 0x43c40000)
    if name == "bad-length":
        put(0xf1e0-4, 0x33)  # 1.0 MIO EXIT
    m.reg_write(a.UC_ARM_REG_CPSR, 0x1d3)
    events, issued, writes = [], [], []
    post = []
    withheld = {"loss-early": 1, "loss-middle": 2, "loss-late": 3}.get(name, 4)
    model = {"stop": 0, "waiting": None, "lock": "locked", "first": 0, "polls": 0, "release": None,
             "abort": None, "commit_seen": False}
    accepted = []
    cuts = {"loss-during-mio": 1, "loss-during-clock": 3, "loss-during-final": 5}
    allowed = {t["address"]: {cmd[1] for cmd in t["commands"] if len(cmd) > 1}
               for k, t in tables.items() if "_init_data_" in k}
    model["lowered"] = False

    def code(c, pc, width, _):
        if not (ENTRY <= pc < ENTRY+mem or 0x2a94 <= pc < 0x2bd8 or 0x5d40 <= pc < 0x6320):
            raise RuntimeError(("escaped", hex(pc)))
        if name == "high-then-low" and events and events[-1][2] == STATUS and not model["lowered"]:
            # Change the source at the next instruction, before the software test.
            put(STATUS, 0)
            model["lowered"] = True
        if pc == 0x2a94:
            issued.append(c.reg_read(a.UC_ARM_REG_R0))
        if pc == stop:
            model["stop"] += 1
            if model["stop"] == 10:
                m.emu_stop()

    def access(c, op, addr, width, value, _):
        pc = c.reg_read(a.UC_ARM_REG_PC)
        if model["stop"] or model["commit_seen"]:
            post.append([pc, addr])
        if addr == TOKEN and op == u.UC_MEM_READ:
            stage = get(R+4)
            if stage < withheld and stage not in accepted:
                check(stage == len(accepted)+1, "token order")
                put(TOKEN, 9 if name == "bad-token" and stage == 2 else stage)
                accepted.append(stage)
            return
        if R <= addr < R+48 and op == u.UC_MEM_WRITE:
            check(not model["commit_seen"], name+" write after commit")
            writes.append([pc, addr-R, value])
            if addr == R+12:
                model["commit_seen"] = True
            return
        if addr < 0xe0000000:
            if op == u.UC_MEM_WRITE:
                check(0x25000 <= addr < 0x26f00, ("outside stack", name, hex(addr)))
            return
        check(width == 4, "non-word peripheral")
        check((0x2a94 <= pc < 0x2bd8 and issued and addr in allowed[issued[-1]]) or
              (ENTRY <= pc < ENTRY+mem and addr == STATUS and op == u.UC_MEM_READ and len(issued) == 5),
              (name, "unlisted simulated peripheral", hex(pc), hex(addr)))
        if name in cuts and len(issued) == cuts[name] and model["release"] is None:
            # One token has already been consumed and cannot be revoked.
            model["release"] = len(events)
        if ((name == "no-return-mio" and len(events) == 1) or
            (name == "no-return-ddr" and addr == 0xf8006054) or
            (name in ("unknown-status", "status-data-abort") and addr == STATUS)):
            # An instruction model cannot synthesize a hardware timeout.
            # Cut observation before a response. Never give the guest success.
            if name == "status-data-abort":
                model["abort"] = [pc, addr]
            else:
                model["waiting"] = [pc, addr, "R" if op == u.UC_MEM_READ else "W"]
            m.emu_stop()
            return
        if op == u.UC_MEM_READ:
            if (name == "pll-stall" and addr == 0xf800010c) or (name == "ddr-stall" and addr == 0xf8006054):
                put(addr, 0)
                model["polls"] += 1
            value = get(addr)
        elif addr == 0xf8000008:
            model["lock"] = "unlocked"
        elif addr == 0xf8000004:
            model["lock"] = "locked"
        events.append([pc, "R" if op == u.UC_MEM_READ else "W", addr, value])

    if name in cuts:
        withheld = (cuts[name]+3)//2
    m.hook_add(u.UC_HOOK_CODE, code)
    m.hook_add(u.UC_HOOK_MEM_READ | u.UC_HOOK_MEM_WRITE, access)
    m.emu_start(ENTRY, 0xfffffffc, count=500000, timeout=8000000)
    if model["abort"]:
        # Explicit test of the data-abort vector entry, not proof of dispatch
        # while a real PS transaction is stalled. No CPU parking PC is set.
        m.emu_start(ENTRY+16, 0xfffffffc, count=1024, timeout=1000000)
    record = bytes(m.mem_read(R, 48))
    magic, stage, reason, commit, completed, current, reads, token, vector, rev, active, status = words(record)
    pc, masks = m.reg_read(a.UC_ARM_REG_PC), m.reg_read(a.UC_ARM_REG_CPSR) & 0x1c0
    check(magic == 0x53494d31 and rev == revision and not post, name)
    expect = {"loss-early": 1, "loss-middle": 1, "loss-late": 1, "loss-during-mio": 1,
              "loss-during-clock": 1, "bad-token": 2, "status-data-abort": 3, "bad-address": 6, "bad-length": 6,
              "bad-opcode": 6, "pll-stall": 7, "ddr-stall": 7, "sticky-high": 8, "high-then-low": 8,
              "bad-revision": 9, "no-return-mio": 0, "no-return-ddr": 0, "unknown-status": 0}.get(name, 4)
    check(reason == expect, (name, reason, expect, hex(pc)))
    status_read = [event for event in events if event[2] == STATUS]
    if reason in (4, 8):
        check(completed == 5 and len(status_read) == 1 and status == status_read[0][-1], name)
        if name == "high-then-low":
            # A change after the first observed high never permits a restart.
            check(model["lowered"] and get(STATUS) == 0, "missing transition")
            m.emu_start(pc, 0xfffffffc, count=16)
            check(bytes(m.mem_read(R, 48)) == record and not post, "reopened")
    else:
        check(not status_read, "unexpected DEVCFG read")
    if name in cuts:
        check(model["release"] is not None and model["release"] < len(events), name)
    if reason in (6, 9):
        check(not events and not issued, "late validation")
    if reason == 7:
        check(model["polls"] == 65, "inexact polling budget")
    if reason == 1:
        check(reads == 4096 and stage == withheld and completed == 2*(stage-1), name)
    if model["waiting"]:
        check(commit == reason == 0 and not model["stop"] and active == 1, name)
    else:
        check(pc == stop and get(pc) == 0xeafffffe and model["stop"] >= 10 and
              masks == 0x1c0 and commit == 0x5041524b and writes[-1][1] == 12, name)
    check(issued == [tables[f"ps7_{g}_init_data_{revision}_0"]["address"] for g in GROUPS[:len(issued)]], name)
    return dict(revision=rev, stage=stage, reason=reason, commit=commit, completed_tables=completed,
                parked=not bool(model["waiting"]), stop_pc=pc, stop_visits=model["stop"], entry=ENTRY,
                pending=model["waiting"], injected_vector=model["abort"], vector=vector,
                issued=issued, active=active, last_address_or_table=current, reads=reads, token=token,
                accepted=accepted, poll_reads=model["polls"], lock_state=model["lock"],
                events=events, writes=writes, report_hex=record.hex(), pcfg_sample=status if status_read else None,
                disconnected_after_events=model["release"], cleared_before_test=model["lowered"],
                post_commit_accesses=post, machine_isolation_proven=False)


def run(folder, tables):
    folder.mkdir()
    image, mapping, stop, meta = compile_model(folder, tables)
    cases = {"normal-1": 1, "normal-2": 2, "normal-3": 3, "bad-revision": 15, "bad-length": 1}
    cases.update(dict.fromkeys(("loss-early", "loss-middle", "loss-late", "loss-during-mio",
                                "loss-during-clock", "loss-during-final",
                                "bad-token", "bad-opcode", "bad-address", "pll-stall", "ddr-stall",
                                "no-return-mio", "no-return-ddr", "sticky-high", "high-then-low",
                                "unknown-status", "status-data-abort"), 3))
    records = {name: execute(name, rev, image, mapping, stop, tables) for name, rev in cases.items()}
    dump(folder / "scenarios.json", dict(cases=records, model_only=True, deployable=False, board_tested=False,
         actual_registers=False, initial_registers=SEED, model_sha256=meta["elf_sha256"],
         original=meta["original_sha256"], unicorn=u.__version__, script=digest(Path(__file__))))
    print("G4_EMULATOR_ONLY", len(records), "cases, unconfirmed", sum(not x["parked"] for x in records.values()))


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve()
    check(path.parent == WORK.resolve(), "use one isolated audit directory")
    from audit_w3_guard_fsbl import run as audit
    path.mkdir()
    run(path / "model", audit(path / "audit"))
