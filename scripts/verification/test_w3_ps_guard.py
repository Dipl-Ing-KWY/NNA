#!/usr/bin/env python3
"""Independent instruction-level G3/G5 checker for a W3 guard ELF snapshot."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import traceback

ROOT = Path(__file__).resolve().parents[2]
EMU = ROOT / "build/w3-matrix/emulator"
ELF_BASELINE = "d63ab0dffecdda067886f3e8fde12ba6a2d33e7f87ca063f0c2272a609f0fd2c"
SPEC_SHA = "1af8a470e3784203069330500ced1cc9c374abdbb1f2bde73b8b134091dbc76d"
BASE = 0x20000
PAGE = 0x1000
STATE = 0x27000
MAILBOX = 0x27100
MAGIC = 0x57334731
PARKED = 0x5041524B


def sha(data):
    return hashlib.sha256(data).hexdigest()


def parse_elf(blob):
    if len(blob) < 52 or blob[:7] != b"\x7fELF\x01\x01\x01":
        raise ValueError("ELF must be ELF32 little-endian v1")
    etype, machine, version = struct.unpack_from("<HHI", blob, 16)
    entry, phoff, shoff = struct.unpack_from("<III", blob, 24)
    ehsize, phentsize, phnum = struct.unpack_from("<HHH", blob, 40)
    if (etype, machine, version, entry, ehsize, phentsize) != (2, 40, 1, BASE, 52, 32):
        raise ValueError("ELF ABI/entry/header mismatch")
    if phnum < 1 or phoff + phentsize * phnum > len(blob):
        raise ValueError("invalid program header table")
    segments = []
    for i in range(phnum):
        typ, off, vaddr, paddr, filesz, memsz, flags, align = struct.unpack_from("<8I", blob, phoff + i * phentsize)
        if typ != 1:
            continue
        if filesz > memsz or off + filesz > len(blob) or paddr != vaddr:
            raise ValueError("invalid PT_LOAD segment")
        if paddr < BASE or paddr + memsz > 0x28000:
            raise ValueError("PT_LOAD outside allowed OCM window")
        segments.append((paddr, filesz, memsz, flags, blob[off:off + filesz]))
    segments.sort()
    if len(segments) != 4:
        raise ValueError(f"expected four PT_LOAD segments, got {len(segments)}")
    expected = [(0x20000, 0x1000, 0x1000, 5), (0x21000, 4, 4, 4), (0x27000, 32, 32, 6), (0x27100, 4, 4, 6)]
    for seg, (addr, max_size, exact_size, flags) in zip(segments, expected):
        if seg[0] != addr or seg[2] > max_size or seg[2] != exact_size or seg[1] != exact_size or seg[3] != flags:
            raise ValueError(f"unexpected segment shape: {seg[:4]}")
        if addr in (STATE, MAILBOX) and any(seg[4]):
            raise ValueError("ELF report/mailbox initial bytes must be zero")
    end = BASE
    for start, _, memsz, _, _ in segments:
        if start < end:
            raise ValueError("overlapping PT_LOAD segments")
        end = start + memsz
    code = segments[0][4]
    checksum = struct.unpack("<I", segments[1][4])[0]
    fnv = 2166136261
    for octet in code:
        fnv = ((fnv ^ octet) * 16777619) & 0xFFFFFFFF
    if fnv != checksum:
        raise ValueError(f"code-page FNV mismatch: ELF=0x{checksum:08x}, computed=0x{fnv:08x}")
    return entry, segments


class Run:
    def __init__(self, blob, scenario):
        if str(EMU) not in sys.path:
            sys.path.insert(0, str(EMU))
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_HOOK_MEM_FETCH
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4,
            UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8,
            UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_R12,
            UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR, UC_CPU_ARM_CORTEX_A9)
        self.reg = locals()
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A9)
        self.uc.mem_map(BASE, 0x8000)
        self.entry, self.segments = parse_elf(blob)
        self.blob = blob
        self.scenario = scenario
        self.mailbox_reads = []
        self.reads, self.writes, self.fetches = [], [], []
        self.cp = {"vbar": 0, "mpidr": 0, "sctlr": 0}
        self.cpsr = scenario.get("cpsr", 0x1D3)
        for addr, filesz, memsz, _, data in self.segments:
            self.uc.mem_write(addr, data)
            if memsz > filesz:
                self.uc.mem_write(addr + filesz, b"\0" * (memsz - filesz))
        if scenario.get("bad_image"):
            original = self.uc.mem_read(BASE + 0x100, 1)[0]
            self.uc.mem_write(BASE + 0x100, bytes([original ^ 1]))
        if scenario.get("dirty_state"):
            self.uc.mem_write(STATE, struct.pack("<8I", MAGIC, 1, 3, 0x00030004, 3, 1, 0, PARKED))
        self.uc.reg_write(UC_ARM_REG_CPSR, self.cpsr)
        for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6,
                  UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
                  UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_LR):
            self.uc.reg_write(r, 0)
        self.uc.reg_write(UC_ARM_REG_PC, self.entry)
        self.reg.update({"UC_ARM_REG_PC": UC_ARM_REG_PC, "UC_ARM_REG_CPSR": UC_ARM_REG_CPSR})
        self.uc.hook_add(UC_HOOK_CODE, self.on_code)
        self.uc.hook_add(UC_HOOK_MEM_READ, self.on_read)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self.on_write)
        self.uc.hook_add(UC_HOOK_MEM_FETCH, self.on_fetch)
        self.cp_override = scenario.get("entry_override")
        self.cp_override_value = scenario.get("cp_override_value")
        self.injected = False
        self.cpsr_injections_done = set()
        self.instructions = 0
        self.terminal = None
        self.terminal_kind = None
        self.commit_seen = False
        self.state_writes = []
        self.after_commit_access = []

    def arm_reg(self, name):
        return self.reg[name]

    def on_code(self, uc, address, size, _):
        self.instructions += 1
        if self.instructions > 2_000_000:
            raise RuntimeError("HOST_TIMEOUT: instruction budget exhausted")
        word = struct.unpack("<I", uc.mem_read(address, 4))[0]
        injections = self.scenario.get("cpsr_clear_at", {})
        mask = None
        if isinstance(injections, dict):
            mask = injections.get(str(address), injections.get(hex(address)))
        if mask is not None and address not in self.cpsr_injections_done:
            cpsr_reg = self.arm_reg("UC_ARM_REG_CPSR")
            uc.reg_write(cpsr_reg, uc.reg_read(cpsr_reg) & ~int(mask))
            self.cpsr_injections_done.add(address)
        # Stop immediately before the target's commit store. This is a host-injected
        # interruption and must remain INCOMPLETE, never evidence of target park.
        if self.scenario.get("fault_before_commit") and word & 0x0C000000 == 0x04000000 and not word & (1 << 20):
            rn, rd, imm = (word >> 16) & 15, (word >> 12) & 15, word & 0xFFF
            if rn == 4 and rd == 1 and imm == 28 and uc.reg_read(self.arm_reg("UC_ARM_REG_R4")) == STATE:
                self.terminal = None
                uc.emu_stop()
                return
        # A32 MRC/MCR p15; model only the three system registers read by this image.
        if word & 0x0F000010 == 0x0E000010 and ((word >> 8) & 15) == 15:
            is_read = bool(word & (1 << 20))
            opc1, crn, rd, crm, opc2 = (word >> 21) & 7, (word >> 16) & 15, (word >> 12) & 15, word & 15, (word >> 5) & 7
            key = {(0, 12, 0, 0): "vbar", (0, 0, 0, 5): "mpidr", (0, 1, 0, 0): "sctlr"}.get((opc1, crn, crm, opc2))
            if key is None:
                raise RuntimeError(f"UNSUPPORTED: CP15 tuple at 0x{address:08x}")
            if is_read:
                value = self.cp[key]
                if self.cp_override == key:
                    value = value ^ 1 if self.cp_override_value is None else self.cp_override_value
                if rd == 15:
                    raise RuntimeError("UNSUPPORTED: CP15 read into PC")
                uc.reg_write(self.reg[f"UC_ARM_REG_R{rd}"], value)
            else:
                self.cp[key] = uc.reg_read(self.reg[f"UC_ARM_REG_R{rd}"])
            uc.reg_write(self.arm_reg("UC_ARM_REG_PC"), address + 4)
        if self.scenario.get("vector") and not self.injected:
            # Directly execute the selected encoded vector branch; this does not model exception dispatch.
            if self.scenario.get("inject_prearm") and address == self.entry:
                vec = int(self.scenario["vector"])
                uc.reg_write(self.arm_reg("UC_ARM_REG_PC"), BASE + vec * 4)
                self.injected = True
            s = struct.unpack("<I", uc.mem_read(STATE, 4))[0]
            if not self.scenario.get("inject_prearm") and s and address >= BASE + 0x100 and address < BASE + 0x200:
                vec = int(self.scenario["vector"])
                uc.reg_write(self.arm_reg("UC_ARM_REG_PC"), BASE + vec * 4)
                self.injected = True
        # Detect a static unconditional self-branch as terminal only after commit.
        if self.scenario.get("fault_after_first_reason") and not self.injected:
            state_now = bytes(uc.mem_read(STATE, 32))
            if struct.unpack_from("<I", state_now, 12)[0] != 0 and struct.unpack_from("<I", state_now, 28)[0] == 0:
                uc.reg_write(self.arm_reg("UC_ARM_REG_PC"), BASE + 4)
                self.injected = True
        if word == 0xEAFFFFFE and address >= BASE and address < BASE + PAGE:
            state = bytes(uc.mem_read(STATE, 32))
            self.terminal = address
            commit = struct.unpack_from("<I", state, 28)[0]
            self.terminal_kind = "PARKED" if address == 0x20248 and commit == PARKED and any(w[0] == STATE + 28 and w[2] == PARKED for w in self.state_writes) else "REJECTED_NO_REPORT" if address == 0x20254 and not self.state_writes else "INCOMPLETE_TARGET_REJECT" if address == 0x20254 else "UNKNOWN_LOOP"
            uc.emu_stop()
        if self.commit_seen:
            self.after_commit_access.append(("I", address, word))

    def on_read(self, uc, access, address, size, value, _):
        if self.commit_seen:
            self.after_commit_access.append(("R", address, size))
        if address == MAILBOX and size == 4:
            stage = uc.reg_read(self.arm_reg("UC_ARM_REG_R6"))
            count = uc.reg_read(self.arm_reg("UC_ARM_REG_R7")) + 1
            case = self.scenario
            val = stage - 1
            if stage in case.get("token_stages", []):
                val = stage
            if case.get("bad_token_stage") == stage:
                val = case.get("bad_token", 99)
            elif case.get("token_stage") == stage and count >= case.get("token_read", 1):
                val = stage
            self.mailbox_reads.append({"stage": stage, "read": count, "value": val})
            uc.mem_write(MAILBOX, struct.pack("<I", val))
            if self.scenario.get("clear_aif_after_armed") and stage == 3 and val == 3:
                cpsr_reg = self.arm_reg("UC_ARM_REG_CPSR")
                uc.reg_write(cpsr_reg, uc.reg_read(cpsr_reg) & ~0x1C0)
            masks = self.scenario.get("cpsr_clear_at", {})
            if isinstance(masks, dict) and "mailbox_stage3" in masks and stage == 3 and val == 3:
                cpsr_reg = self.arm_reg("UC_ARM_REG_CPSR")
                uc.reg_write(cpsr_reg, uc.reg_read(cpsr_reg) & ~int(masks["mailbox_stage3"]))
        self.reads.append((address, size))

    def on_write(self, uc, access, address, size, value, _):
        if self.commit_seen:
            self.after_commit_access.append(("W", address, size, value))
        self.writes.append((address, size, value))
        if STATE <= address < STATE + 32:
            self.state_writes.append((address, size, value))
        if address == STATE + 28 and value == PARKED:
            self.commit_seen = True

    def on_fetch(self, uc, access, address, size, value, _):
        self.fetches.append((address, size))

    def execute(self):
        from unicorn import UcError
        status = "UNKNOWN"
        error = None
        try:
            self.uc.emu_start(self.entry, BASE + 0x28000, count=2_000_000)
            status = self.terminal_kind if self.terminal is not None else "INCOMPLETE"
        except Exception as exc:
            error = str(exc)
            status = "UNSUPPORTED" if error.startswith("UNSUPPORTED:") else "HOST_TIMEOUT" if error.startswith("HOST_TIMEOUT:") else "INCOMPLETE"
        state = bytes(self.uc.mem_read(STATE, 32))
        fields = struct.unpack("<8I", state)
        raw_terminal = status
        if self.terminal is not None and (status == "INCOMPLETE_TARGET_REJECT" or
                (status == "PARKED" and self.uc.reg_read(self.arm_reg("UC_ARM_REG_CPSR")) & 0x1C0 != 0x1C0)):
            status = "UNKNOWN"
        return {"status": status, "error": error, "fields": list(fields), "terminal_pc": self.terminal,
            "raw_terminal_kind": raw_terminal,
            "cpsr": self.uc.reg_read(self.arm_reg("UC_ARM_REG_CPSR")), "cp15": self.cp,
            "instructions": self.instructions, "mailbox_reads": self.mailbox_reads,
            "reads": self.reads, "writes": self.writes, "state_writes": self.state_writes, "fetches": self.fetches,
            "post_commit_accesses": self.after_commit_access}


def expected_cases():
    cases = {}
    cases["all_tokens"] = {"token_stages": [1, 2, 3]}
    for stage in (1, 2, 3):
        cases[f"loss_stage_{stage}"] = {"token_stages": list(range(1, stage)), "withhold_stage": stage}
    cases["boundary_last_hit"] = {"token_stage": 1, "token_read": 4096}
    cases["bad_token"] = {"bad_token_stage": 1, "bad_token": 7}
    cases["bad_image"] = {"bad_image": True, "token_stages": [1]}
    for cp in ("vbar", "mpidr", "sctlr"):
        cases[f"bad_entry_{cp}"] = {"entry_override": cp}
    for bit, label in ((0x1, "m"), (0x4, "c"), (0x1000, "i"), (0x2000, "v"), (0x40000000, "te"), (0x02000000, "ee")):
        cases[f"bad_entry_sctlr_{label}"] = {"entry_override": "sctlr", "cp_override_value": bit}
    cases["bad_entry_cpsr_e"] = {"cpsr": 0x3D3}
    for vector in range(1, 8):
        cases[f"vector_{vector}"] = {"vector": vector}
    cases["incomplete_commit"] = {"fault_before_commit": True, "token_stages": [1, 2, 3]}
    cases["late_token_no_reopen"] = {"token_stage": 1, "token_read": 4097}
    cases["exception_after_first_reason"] = {"token_stages": [1], "fault_after_first_reason": True}
    for vector in range(1, 8):
        cases[f"prearm_vector_{vector}"] = {"vector": vector, "inject_prearm": True}
    cases["dirty_state"] = {"dirty_state": True}
    cases["clear_aif_after_armed"] = {"clear_aif_after_armed": True, "token_stages": [1, 2, 3]}
    cases["clear_i_after_stage3"] = {"cpsr_clear_at": {"mailbox_stage3": 0x80}, "token_stages": [1, 2, 3]}
    cases["clear_a_after_stage3"] = {"cpsr_clear_at": {"mailbox_stage3": 0x100}, "token_stages": [1, 2, 3]}
    cases["clear_f_after_stage3"] = {"cpsr_clear_at": {"mailbox_stage3": 0x40}, "token_stages": [1, 2, 3]}
    cases["clear_a_before_stage3"] = {"cpsr_clear_at": {"0x200f4": 0x100}, "token_stages": [1, 2]}
    cases["clear_f_before_stage3"] = {"cpsr_clear_at": {"0x200f4": 0x40}, "token_stages": [1, 2]}
    cases["clear_all_before_stage3"] = {"cpsr_clear_at": {"0x200f4": 0x1C0}, "token_stages": [1, 2]}
    cases["clear_i_before_stage3"] = {"cpsr_clear_at": {"0x200f4": 0x80}, "token_stages": [1, 2]}
    cases["clear_all_after_mask_check"] = {"cpsr_clear_at": {"0x2023c": 0x1C0}, "token_stages": [1, 2, 3]}
    return cases


def run_case(blob, config):
    return Run(blob, config).execute()


def input_mutations(blob):
    phoff = struct.unpack_from("<I", blob, 28)[0]
    phent, phnum = struct.unpack_from("<HH", blob, 42)
    loads = []
    for i in range(phnum):
        pos = phoff + i * phent
        if struct.unpack_from("<I", blob, pos)[0] == 1:
            loads.append((pos, struct.unpack_from("<8I", blob, pos)))
    cases = {}
    def mutate(name, offset, fmt, value):
        data = bytearray(blob)
        struct.pack_into(fmt, data, offset, value)
        cases[name] = bytes(data)
    for name, offset, value in (("bad_class", 4, 2), ("bad_endian", 5, 2), ("bad_machine", 18, 3), ("bad_entry", 24, BASE + 4)):
        mutate(name, offset, "<B" if name in ("bad_class", "bad_endian") else "<H" if name == "bad_machine" else "<I", value)
    first = loads[0][0]
    second = loads[1][0]
    state = loads[2][0]
    mailbox = loads[3][0]
    mutate("short_code_page", first + 16, "<I", 0x0FFF)
    mutate("wrong_code_permissions", first + 24, "<I", 7)
    mutate("overlap_segment", second + 12, "<I", 0x20000)
    mutate("out_of_range_segment", second + 12, "<I", 0x30000)
    for name, segment in (("dirty_report", state), ("dirty_mailbox", mailbox)):
        pos = struct.unpack_from("<I", blob, segment + 4)[0]
        data = bytearray(blob)
        data[pos] = 1
        cases[name] = bytes(data)
    data = bytearray(blob)
    data[0x1000 + 0x40] ^= 1
    cases["checksum_mismatch"] = bytes(data)
    return cases


def classify(name, result):
    f = result["fields"]
    status = result["status"]
    expected = None
    if name == "all_tokens":
        expected = status == "PARKED" and f[:4] == [MAGIC, 1, 3, 0x00030004] and f[4] == 3 and 1 <= f[5] <= 4096 and f[6] == 0 and f[7] == PARKED
    elif name.startswith("loss_stage_"):
        stage = int(name[-1])
        expected = status == "PARKED" and f[0] == MAGIC and f[2] == stage and f[3] == (stage << 16 | 1) and f[5] == 4096 and f[7] == PARKED
    elif name == "boundary_last_hit":
        expected = status == "PARKED" and any(r["stage"] == 1 and r["read"] == 4096 and r["value"] == 1 for r in result["mailbox_reads"]) and result["fields"][2] == 2
    elif name == "bad_token":
        expected = status == "PARKED" and f[2] == 1 and (f[3] & 0xffff) == 2 and f[5] == 1
    elif name == "bad_image":
        expected = status == "PARKED" and (f[3] & 0xffff) == 6 and f[7] == PARKED
    elif name.startswith("bad_entry_"):
        expected = status == "REJECTED_NO_REPORT" and not result["state_writes"]
    elif name.startswith("vector_"):
        v = int(name.split("_")[1])
        expected = status == "PARKED" and (f[3] & 0xffff) == 3 and f[6] == v and (result["cpsr"] & 0x1C0) == 0x1C0
    elif name.startswith("prearm_vector_"):
        expected = status == "REJECTED_NO_REPORT" and not result["state_writes"]
    elif name == "dirty_state":
        expected = status == "REJECTED_NO_REPORT" and not result["state_writes"]
    elif name == "clear_aif_after_armed":
        expected = status == "UNKNOWN" and result["terminal_pc"] == 0x20254 and f[2] == 3 and f[3] == 0x00030005 and f[7] == 0 and (result["cpsr"] & 0x1C0) != 0x1C0
    elif name in ("clear_i_after_stage3", "clear_a_after_stage3", "clear_f_after_stage3"):
        if name == "clear_i_after_stage3":
            expected = status == "PARKED" and f[2] == 3 and f[3] == 0x00030005 and f[7] == PARKED and (result["cpsr"] & 0x1C0) == 0x1C0
        else:
            expected = status == "UNKNOWN" and result["terminal_pc"] == 0x20254 and f[2] == 3 and f[3] == 0x00030005 and f[7] == 0 and (result["cpsr"] & 0x1C0) != 0x1C0
    elif name in ("clear_i_before_stage3", "clear_a_before_stage3", "clear_f_before_stage3", "clear_all_before_stage3"):
        if name == "clear_i_before_stage3":
            expected = status == "PARKED" and f[2] == 3 and (f[3] & 0xFFFF) == 5 and f[7] == PARKED and (result["cpsr"] & 0x1C0) == 0x1C0
        else:
            expected = status == "UNKNOWN" and result["terminal_pc"] == 0x20254 and f[2] == 3 and (f[3] & 0xFFFF) == 5 and f[7] == 0
    elif name == "clear_all_after_mask_check":
        expected = status == "UNKNOWN" and result["terminal_pc"] == 0x20248 and f[7] == PARKED and (result["cpsr"] & 0x1C0) != 0x1C0
    elif name == "late_token_no_reopen":
        expected = status == "PARKED" and f[2] == 1 and f[3] == 0x00010001 and f[5] == 4096 and len(result["mailbox_reads"]) == 4096
    elif name == "exception_after_first_reason":
        reason_writes = [w[2] for w in result["state_writes"] if w[0] == STATE + 12 and w[2] != 0]
        expected = status == "UNKNOWN" and result["terminal_pc"] == 0x20254 and f[3] == 0x00020001 and f[7] == 0 and reason_writes == [0x00020001]
    elif name == "incomplete_commit":
        expected = status == "INCOMPLETE" and f[7] != PARKED
    return "PASS" if expected else "FAIL"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("snapshot", type=Path)
    args = ap.parse_args()
    snap = args.snapshot.resolve()
    candidates = [p for p in snap.iterdir() if p.is_file() and p.name.lower() == "w3-guard.elf"] if snap.is_dir() else []
    if not candidates and snap.is_dir():
        candidates = [p for p in snap.iterdir() if p.is_file() and p.name.lower() == "guard.elf"]
    out = snap / "guard-check.json"
    report = {"criteria": "tests/dma/board/w3_standalone/verify/guard_criteria.md", "frozen_spec_sha256": SPEC_SHA, "results": {}, "preflight_mutations": {}, "aggregate": "FAIL"}
    try:
        spec_path = ROOT / "docs/spec/implementation/NAVIGATOR_W3_PS_GUARD.md"
        if sha(spec_path.read_bytes()) != SPEC_SHA:
            raise ValueError("frozen G3 behavior specification SHA-256 mismatch")
        if not snap.is_dir() or len(candidates) != 1:
            raise ValueError("snapshot must contain exactly one W3-guard.elf (or guard.elf)")
        elf = candidates[0]
        blob = elf.read_bytes()
        entry, segments = parse_elf(blob)
        for name, changed in input_mutations(blob).items():
            try:
                parse_elf(changed)
                report["preflight_mutations"][name] = "FAIL"
            except ValueError as exc:
                report["preflight_mutations"][name] = {"verdict": "PASS", "rejection": str(exc)}
        report["input"] = {"path": str(elf), "sha256": sha(blob), "frozen_first_snapshot_sha256": ELF_BASELINE,
            "matches_first_snapshot": sha(blob) == ELF_BASELINE, "entry": entry,
            "segments": [{"address": hex(a), "filesz": fs, "memsz": ms, "flags": fl} for a, fs, ms, fl, _ in segments],
            "code_page_fnv1a32": f"0x{struct.unpack('<I', segments[1][4])[0]:08x}",
            "zero_initial_state": not any(segments[2][4]), "zero_initial_mailbox": not any(segments[3][4]),
            "unicorn_version": "2.1.4"}
        names = expected_cases()
        for name, cfg in names.items():
            scenario = dict(cfg)
            if name == "all_tokens":
                # Stage-specific token provisioning is implemented by on_read callback.
                scenario["token_stages"] = [1, 2, 3]
            if name == "boundary_last_hit":
                scenario.update({"token_stage": 1, "token_read": 4096})
            result = run_case(blob, scenario)
            result["verdict"] = classify(name, result)
            report["results"][name] = result
        report["aggregate"] = "PASS" if all(x.get("verdict") == "PASS" for x in report["results"].values()) and all(isinstance(v, dict) and v.get("verdict") == "PASS" for v in report["preflight_mutations"].values()) else "FAIL"
    except Exception as exc:
        report["fatal"] = f"{type(exc).__name__}: {exc}"
        report["aggregate"] = "INCOMPLETE"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"aggregate": report["aggregate"], "output": str(out), "case_verdicts": {k: v["verdict"] for k, v in report.get("results", {}).items()}}, indent=2))
    return 0 if report["aggregate"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
