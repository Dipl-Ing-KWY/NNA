#!/usr/bin/env python3
"""Build a non-deployable ARM six-gate experiment from the pinned W3 inputs."""
from pathlib import Path
import json
import os
import re
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"scripts/verification"))
from audit_w3_guard_fsbl import TOOLS, XSA, GROUPS, check, compiler, digest, dump, sha, run as audit
from replay_w3_guard_handoff import inventory

WORK = ROOT / "build/w3-ps-contain"
SOURCE = ROOT / "tests/dma/board/w3_standalone/contain"
SPEC = ROOT / "docs/spec/implementation/NAVIGATOR_W3_PS_CONTAINMENT.md"
CONTRACT = "91cd8be30cb1333bf5a3f271233a4befb9fee429e8558b3cc68cec019be70267"
HWH = "c6e54f03283d80962fba748db466edca00e95dcf40bc80ead1343845773bc4e1"


def clock_evidence():
    with zipfile.ZipFile(XSA) as z:
        data = z.read("navigator_ps.hwh")
    check(sha(data) == HWH, "HWH")
    params = {e.get("NAME"): e.get("VALUE") for e in ET.fromstring(data).iter("PARAMETER")}
    pinned = {"PCW_WDT_PERIPHERAL_CLKSRC": "CPU_1X", "PCW_EN_EMIO_WDT": "0", "PCW_EN_WDT": "0",
              "PCW_WDT_PERIPHERAL_ENABLE": "0", "PCW_WDT_WDT_IO": "<Select>",
              "PCW_FCLK0_PERIPHERAL_CLKSRC": "IO PLL", "PCW_FCLK0_PERIPHERAL_DIVISOR0": "6",
              "PCW_FCLK0_PERIPHERAL_DIVISOR1": "3"}
    for n in range(4):
        pinned[f"PCW_FPGA_FCLK{n}_ENABLE"] = "1" if n == 0 else "0"
    for bank in range(2):
        for clock in range(3):
            pinned[f"PCW_TTC{bank}_CLK{clock}_PERIPHERAL_CLKSRC"] = "CPU_1X"
    for name, value in pinned.items():
        check(params.get(name) == value, name)
    return dict(hwh=HWH, xsa=digest(XSA), parameters=pinned, measured_hz=None, independent_source_proven=False)


def encode(tables):
    rows, offsets = [], []
    for rev in range(1, 4):
        index = [len(rows)]
        for group in GROUPS:
            table = tables[f"ps7_{group}_init_data_{rev}_0"]
            commands = table["commands"]
            check(commands[-1] == ["EXIT"] and sum(len(x)*4 for x in commands) == table["length"], group)
            for cmd in commands[:-1]:
                op, addr = cmd[:2]
                check(addr & 3 == 0 and (addr >> 12) in (0xf8000, 0xf8006, 0xe0000, 0xe000d, 0xf8007),
                      "unexpected register range")
                if op == "WRITE":
                    check((addr, cmd[2]) in ((0xf8000008, 0xdf0d), (0xf8000004, 0x767b)), "lock pair")
                    fields = (0x22, addr, 0xffffffff, cmd[2])
                elif op == "MASKWRITE":
                    fields = (0x33, addr, cmd[2], cmd[3])
                else:
                    check(op == "MASKPOLL", op)
                    fields = (0x42, addr, cmd[2], 0)
                rows.append(fields)
            index.append(len(rows))
        offsets.append(index)
    def array(name, entries):
        return name+"={\n"+",\n".join("{"+",".join(hex(x)+"u" for x in row)+"}" for row in entries)+"};\n"
    header = array("static const command commands[]", rows)+array("static const u32 offsets[3][6]", offsets)
    return header.encode(), b"".join(struct.pack("<4I", *r) for r in rows), offsets


def build(out):
    check(out.parent == WORK.resolve() and re.fullmatch(r"[a-z]+-[a-zA-Z0-9]+", out.name), "new model folder")
    check(digest(SPEC) == CONTRACT, "contract")
    out.mkdir(parents=True)
    env = dict(os.environ, TEMP=str(out), TMP=str(out))
    tables = audit(out/"audit")
    segs, legacy = inventory(out)
    dump(out/"payload.json", legacy)
    header, tape, offsets = encode(tables)
    (out/"bound_tables.h").write_bytes(header)
    src = [SOURCE/file for file in ("boot.S", "chain.c", "chain.ld")]
    gcc = TOOLS / "arm-none-eabi-gcc.exe"
    flags = [str(gcc), "-mcpu=cortex-a9", "-marm", "-mfloat-abi=soft", "-ffreestanding", "-fno-builtin",
             "-ffixed-r7", "-fno-stack-protector", "-fno-unwind-tables", "-nostdlib", "-fno-pic", "-Os", "-Wall",
             "-Wextra", "-Werror", "-I."]
    commands = [flags+["-c", str(src[i]), "-o", name] for i, name in enumerate(("boot.o", "chain.o"))]
    commands.append(flags+["-Wl,--build-id=none", "-Wl,--fatal-warnings", "-Wl,-T,"+str(src[-1]),
                           "boot.o", "chain.o", "-o", "chain.model.elf"])
    logs = []
    for cmd in commands:
        p = subprocess.run(cmd, env=env, cwd=out, capture_output=True, timeout=60)
        logs.append(dict(argv=cmd, rc=p.returncode, stdout=p.stdout.decode(), stderr=p.stderr.decode()))
        check(not p.returncode, logs[-1])
    image = out/"chain.model.elf"
    for method, flags in (("nm", ("-n",)), ("objdump", ("-d",)), ("readelf", ("-lW",))):
        (out/(method+".txt")).write_bytes(compiler(out, method, *flags, image.name))
    data = image.read_bytes()
    check(data[:7] == b"\x7fELF\x01\x01\x01" and struct.unpack_from("<HHII", data, 16) ==
          (2, 40, 1, 0x20000) and struct.unpack_from("<HH", data, 42) == (32, 1), "ELF ABI")
    ph, = struct.unpack_from("<I", data, 28)
    k, offset, va, pa, size, mem, flags, _ = struct.unpack_from("<8I", data, ph)
    check(k == 1 and va == pa == 0x20000 and 0 < size == mem <= 0xc000 and flags == 5, "range")
    body = data[offset:offset+size]
    check(len(body) == size and body.count(tape) == 1 and
          struct.pack("<18I", *(x for row in offsets for x in row)) in body, "linked tables")
    check(all((word >> 24) == 0xea for word in struct.unpack_from("<8I", body)), "vector words")
    r7 = [row.split()[:2] for row in (out/"objdump.txt").read_text().splitlines() if "\tr7," in row]
    check(r7 == [["20024:", "e3a07000"], ["200b4:", "e35700a5"], ["200bc:", "e3a07000"],
                 ["20130:", "e3a07000"], ["2060c:", "e3a070a5"]], "trap activation lifetime")
    facts = dict(trap_lifetime=r7, contract=CONTRACT, clock=clock_evidence(), sources={f.name: digest(f) for f in [*src, Path(__file__)]},
                 commands=logs, gcc=digest(gcc), image=digest(image), entry=pa, offset=offset,
                 size=size, linked_tape_sha256=sha(tape), offsets=offsets, table_header=sha(header),
                 observer=legacy["files"]["FFN3-ps.elf"], payload=sha(b"".join(t[1] for t in segs)),
                 payload_size=sum(len(t[1]) for t in segs), model_only=True, deployable=False, board_tested=False)
    dump(out/"build.json", facts)
    print("W3_CONTAIN_MODEL_ONLY", facts["image"], facts["size"], "bytes")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
