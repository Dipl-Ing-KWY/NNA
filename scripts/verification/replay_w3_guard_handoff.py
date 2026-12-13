#!/usr/bin/env python3
"""Read the sealed batch as data. Replay only the old DDR observer in private Unicorn memory."""
from pathlib import Path
import json
import re
import struct
import sys

sys.dont_write_bytecode = True
from audit_w3_guard_fsbl import FSBL, ROOT, WORK, check, compiler, digest, dump, sha
from check_w3_matrix_arm import a, u, PS, ENTRY, LOG

PIN = "d98d7f64553bc60b2537d4662b96d2bc8101722f9383eee51728e8ad0342153d"
GATES = ("cold", "fsbl-exit", "hold-cpu1", "tail", "stage", "observe")


def inventory(out):
    old = ROOT / "reports/P7-003/20261213-w3-ps-batch/loop-check.json"
    check(digest(old) == PIN, "old batch manifest")
    record = json.loads(old.read_bytes())
    folder = FSBL.parent
    for name, value in record["ps"].items():
        check(digest(folder / name) == value, name)
    check(digest(Path(__file__).with_name("check_w3_matrix_arm.py")) ==
          record["sources"]["scripts/verification/check_w3_matrix_arm.py"], "old PS model")
    # Read as plain text, never source, import, or spawn this program.
    tcl = (folder/"observe.tcl").read_text(encoding="utf-8")
    gate = tcl.split("proc batch_gate ", 1)[1].split("proc w3_batch_main ", 1)[0]
    check(tuple(re.findall(r"^        --([\w-]+) \{", gate, re.M)) == GATES, "unexpected gate")
    body = tcl.split("proc cpu1_contain_batch ", 1)[1].split("proc identity_inventory ", 1)[0]
    pairs = [[int(x, 16), int(y, 16)] for x, y in re.findall(
        r"::w3_checked mwr -arm-ap 0 (0x\w+) (0x\w+)", body)]
    check(pairs == [[0xf8000008, 0xdf0d], [0xf8000244, 2], [0xf8000244, 34], [0xf8000004, 0x767b]],
          "CPU1 programming order changed")
    # Predicted state only if every preceding AP write completed. In-flight remains unknown.
    prefixes = [dict(completed=i, locksta=l, rst_ctrl=r, if_last_write_pending="UNKNOWN",
                     cpu0_pc_if_still_halted="0xe3c8", autonomous_cleanup=False)
                for i, (l, r) in enumerate([(1, 0), (0, 0), (0, 2), (0, 34), (1, 34)])]
    for pattern in ("until 0xe34c", "foreach pc {0xe350 0xe354 0xe358}", "until 0xe3c8",
                    "foreach next {0xe3cc 0xe3d0 0xe3d4 0xe3d8 0xe3dc 0xe3e0 0xe3e4}",
                    "min(32768,$length-$pos)", "transfer_ps 0", "rwr pc 0x08000000", "until $stopPC"):
        check(pattern in tcl, pattern)
    target = folder / "FFN3-ps.elf"
    elf = target.read_bytes()
    check(struct.unpack_from("<HHII", elf, 16) == (2, 40, 1, ENTRY) and
          struct.unpack_from("<HH", elf, 42) == (32, 3), "DDR ABI")
    ph, = struct.unpack_from("<I", elf, 28)
    segs, blocks = [], []
    for i, (pa, sz, flags) in enumerate([(ENTRY, 747296, 5), (0x80b7000, 70672, 6), (LOG, 464, 6)]):
        k, off, v, p, n, length, f, _ = struct.unpack_from("<8I", elf, ph+32*i)
        check((k, v, p, length, f) == (1, pa, pa, sz, flags) and n <= sz, i)
        seg = (folder / f"FFN3-{i}.bin").read_bytes()
        check(elf[off:off+n] + bytes(sz-n) == seg and pa+sz <= 0x10000000, "staged mismatch")
        segs.append((pa, seg, flags))
        for pos in range(0, sz, 32768):
            b = seg[pos:pos+32768]
            blocks.append([pa+pos, len(b), sha(b)])
    check(len(blocks) == 27 and sum(x[1] for x in blocks) == 818432, "fragment coverage")
    raw = compiler(out, "objdump", "-d", "--stop-address=0x8002320", target)
    (out/"observer-objdump.txt").write_bytes(raw)
    for pc, enc in [(0x50, 0xe5923000), (0x60, 0xe5823000), (0x74, 0xee0c3f10),
                    (0x78, 0xf57ff06f), (0xcc, 0xeafffffe), (0x134, 0xeafffffe)]:
        check(struct.unpack_from("<I", segs[0][1], pc)[0] == enc, hex(pc))
        check((f"{ENTRY+pc:x}:\t{enc:08x}").encode() in raw, "disassembly")
    return segs, dict(batch_pin=PIN, files=record["ps"], disassembly_sha256=sha(raw), gates=GATES,
                      write_order=pairs, ap_prefixes_if_writes_completed=prefixes,
                      ddr_blocks=blocks, expected_report=record["records"][0]["report_sha256"])


def simulate(name, segs, expected):
    m = u.Uc(u.UC_ARCH_ARM, u.UC_MODE_ARM)
    m.ctl_set_cpu_model(a.UC_CPU_ARM_CORTEX_A9)
    for pa, data, flags in segs:
        prot = u.UC_PROT_READ | (u.UC_PROT_EXEC if flags == 5 else u.UC_PROT_WRITE)
        m.mem_map(pa, (len(data)+4095) & ~4095, prot)
        m.mem_write(pa, data)
    for page in {x & ~4095 for x in PS}:
        m.mem_map(page, 4096, u.UC_PROT_READ)
    for addr, word in PS.items():
        m.mem_write(addr, struct.pack("<I", word))
    m.reg_write(a.UC_ARM_REG_CPSR, 0x400001df if name != "bad-mode" else 0x400001d3)
    if name == "old-report":
        m.mem_write(LOG, b"used")
    reads, writes, pc_path = [], [], []
    cut = []
    observed = {"terminal": 0}
    pc_reg = a.UC_ARM_REG_PC

    def early(c, pc, width, _):
        if pc in (ENTRY+0xcc, ENTRY+0x134):
            observed["terminal"] += 1
            if observed["terminal"] == 10:
                c.emu_stop()
        pc_path.append(pc)
        if (name, pc) in (("loss-before-vbar", ENTRY+0x74), ("vector-4", ENTRY+0x7c)):
            cut.append([pc, "pre-instruction"])
            c.emu_stop()

    def access(c, op, addr, width, value, _):
        pc = c.reg_read(pc_reg)
        if addr in PS:
            check(op == u.UC_MEM_READ and width == 4, hex(addr))
            if (name == "first-ps-pending" and addr == 0xf800025c or
                    name == "last-ps-pending" and addr == 0xf800700c):
                cut.append([pc, "pending-read", addr])
                c.emu_stop()
            else:
                reads.append([pc, addr])
        elif LOG <= addr < LOG+464:
            if name == "report-read-pending" and pc == ENTRY+0x50:
                cut.append([pc, "pending-read", addr])
                c.emu_stop()
            if op == u.UC_MEM_WRITE:
                if name == "final-store-pending" and addr == LOG+4 and value == 2:
                    # Emulator memory may change on a write hook. Ignore bytes after cutoff.
                    cut.append([pc, "pending-write", addr, value])
                    c.emu_stop()
                else:
                    writes.append([pc, addr, width, value])
        else:
            raise ValueError(hex(addr))

    m.hook_add(u.UC_HOOK_CODE, early, begin=ENTRY, end=ENTRY+0x134)
    for lo, hi in [(0xf8000000, 0xf8ffffff), (LOG, LOG+463)]:
        m.hook_add(u.UC_HOOK_MEM_READ | u.UC_HOOK_MEM_WRITE, access, begin=lo, end=hi)
    m.emu_start(ENTRY, 0xfffffffc, timeout=30000000)
    if name == "vector-4":
        check(cut == [[ENTRY+0x7c, "pre-instruction"]], "vector injection point")
        m.reg_write(a.UC_ARM_REG_CPSR, 0x400001d7)
        m.emu_start(ENTRY+16, 0xfffffffc, count=256)
    pc = m.reg_read(pc_reg)
    data = bytes(m.mem_read(LOG, 464))
    words = struct.unpack("<116I", data)
    tag = "UNCONFIRMED"
    if name == "responsive":
        check([x[1] for x in reads] == list(PS) and len(PS) == 29 and sha(data) == expected and
              pc == ENTRY+0xcc and observed["terminal"] == 10 and words[15] == 0, (name, hex(pc), sha(data)))
        tag = "OLD_PS_ONLY_NO_COMPUTE"
    elif name in ("bad-mode", "old-report", "vector-4"):
        check(pc == ENTRY+0x134 and observed["terminal"] == 10 and not reads, name)
        check(words[1:3] == (3, 4) if name == "vector-4" else not writes, name)
        tag = "INJECTED_VECTOR_BODY" if name == "vector-4" else "OLD_EARLY_REJECT"
    else:
        check(len(cut) == 1 and not observed["terminal"] and pc == cut[0][0], (name, cut, hex(pc)))
        check(len(reads) == {"last-ps-pending": 28, "final-store-pending": 29}.get(name, 0), name)
    return dict(observation=tag, pc=pc, cut=cut, terminal_visits=observed["terminal"],
                header=None if tag == "UNCONFIRMED" else words[:16], ps_reads=reads,
                report_writes_observed=writes, startup_and_tail=pc_path, target_safety_proven=False,
                report_sha256=sha(data) if tag != "UNCONFIRMED" else None)


def run(out):
    out.mkdir()
    segs, info = inventory(out)
    cases = ("responsive", "bad-mode", "old-report", "loss-before-vbar", "report-read-pending",
             "first-ps-pending", "last-ps-pending", "final-store-pending", "vector-4")
    info.update(cases={name: simulate(name, segs, info["expected_report"]) for name in cases},
                scope="SEALED_TCL_AS_TEXT_AND_UNICORN_DDR_ONLY", deployable=False, board_tested=False,
                script=digest(Path(__file__)), unicorn=u.__version__, host_script_executed=False)
    dump(out / "handoff.json", info)
    print("G2_HANDOFF", len(cases), "DDR cases, 27 blocks, 5 conditional AP prefixes")


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve()
    check(path.parent == WORK.resolve(), "use one isolated audit directory")
    run(path)
