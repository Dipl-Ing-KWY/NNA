#!/usr/bin/env python3
"""Read only the archived ELF and W3 XSA. Cross-check linked tables and emit raw listings."""
from pathlib import Path
import collections
import hashlib
import json
import re
import struct
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "build/w3-ps-guard"
FSBL = ROOT / "artifacts/local/W3-PS-910dc8b/W3-PS-BATCH/PS-only/clock-only-fsbl.elf"
ALT = ROOT / "build/w3-asr/sd-w3/inputs/fsbl.elf"
XSA = ROOT / "artifacts/local/W3-P1-9eddeb9/w3_100mhz.xsa"
TOOLS = Path("D:/vivado/2025.2/gnu/aarch32/nt/gcc-arm-none-eabi/bin")
ELF_SHA = "a507af4e2ee974594cac4dfa940ce522c18c2180867d4eadfe02cfc3dced1e1f"
XSA_SHA = "29ff9332e5561e1e8ab3d45c145f445d987ae08c724d7906e9eed387744e5d7d"
GROUPS = ("mio", "pll", "clock", "ddr", "peripherals")
PIN = {
    "ps7_init.c": "de789ae3b9cdbb49b4f01c5ae413517699a8925f4a757837a6e6d8919d414c48",
    "ps7_init.h": "3a497f8b108da86b2d8b435414119c60faaed0b82676426c6e8378c69831ee75",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    return sha(path.read_bytes())


def check(value, error):
    if not value:
        raise ValueError(error)


def dump(path, obj):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, indent=2, sort_keys=True, ensure_ascii=False)
        f.write("\n")


def compiler(out, verb, *params):
    tool = TOOLS / ("arm-none-eabi-" + verb + ".exe")
    r = subprocess.run([str(tool), *map(str, params)], cwd=out, check=True, capture_output=True, timeout=90)
    check(not r.stderr.strip(), r.stderr[:512])
    return r.stdout.replace(b"\r\n", b"\n")


def inputs():
    check(digest(FSBL) == digest(ALT) == ELF_SHA and digest(XSA) == XSA_SHA, "provenance")
    e = FSBL.read_bytes()
    check(e[:7] == b"\x7fELF\x01\x01\x01" and struct.unpack_from("<HHII", e, 16) == (2, 40, 1, 0), "ELF32")
    with zipfile.ZipFile(XSA) as z:
        files = {}
        for file, expected in PIN.items():
            name, = [name for name in z.namelist() if name.split("/")[-1] == file]
            data = z.read(name)
            check(sha(data) == expected, name)
            files[file] = data.decode()
    return e, files


def segments(e):
    ph, = struct.unpack_from("<I", e, 28)
    stride, count = struct.unpack_from("<HH", e, 42)
    check((stride, count) == (32, 4), "program table")
    loads = []
    for i in range(count):
        kind, ofs, va, pa, size, mem, flags, _ = struct.unpack_from("<8I", e, ph+i*32)
        if kind == 1:
            check(va == pa and size <= mem and ofs+size <= len(e), "PT_LOAD")
            loads.append((pa, ofs, size, mem, flags))
    check(loads == [(0, 0x1000, 0x105ac, 0x105ac, 7), (0x14000, 0x12000, 0x4010, 0x84e0, 6),
                    (0xffff0000, 0, 0, 0xd400, 6)], "layout")
    return loads


def init_tables(e, sources, nm):
    source = re.sub(r"/\*.*?\*/|//[^\n]*", "", sources["ps7_init.c"], flags=re.S)
    code = {k: int(v) for k, v in re.findall(r"#define\s+OPCODE_(\w+)\s+([0-9]+)U", sources["ps7_init.h"])}
    check(code == dict(EXIT=0, CLEAR=1, WRITE=2, MASKWRITE=3, MASKPOLL=4, MASKDELAY=5), code)
    symbols = {k: (int(a, 16), int(n, 16)) for a, n, k in
               re.findall(r"^(\w+) (\w+) D (ps7_\w+_[123]_0)$", nm, flags=re.M)}
    tables = {}
    for name, body in re.findall(r"unsigned long (ps7_\w+_[123]_0)\[\]\s*=\s*\{(.*?)\};", source, re.S):
        address, size = symbols[name]
        words, decoded = [], []
        for opname, values in re.findall(r"EMIT_(\w+)\(([^)]*)\)", body):
            args = [int(x.strip().rstrip("Uu"), 0) for x in values.split(",") if x.strip()]
            check(len(args) == dict(EXIT=0, WRITE=2, MASKWRITE=3, MASKPOLL=2)[opname], name)
            words += [code[opname]*16+len(args), *args]
            decoded.append([opname, *args])
        blob = struct.pack("<%dI" % len(words), *words)
        check(size == len(blob) and address+size <= 0x105ac and blob == e[4096+address:4096+address+size],
              "XSA / ELF table mismatch " + name)
        check(words[-1] == 0 and decoded.count(["EXIT"]) == 1 and name not in tables, name)
        tables[name] = dict(address=address, length=size, sha256=sha(blob), commands=decoded)
    check(len(tables) == 21 and symbols.keys() == tables.keys(), "incomplete table coverage")
    return tables


def run(out):
    out.mkdir()
    elf, sources = inputs()
    loads = segments(elf)
    outputs = {}
    for method, params in [("nm", ["-n", "-S"]), ("objdump", ["-d", "-z"]), ("readelf", ["-aW"])]:
        raw = compiler(out, method, *params, FSBL)
        path = out / ("fsbl-" + method + ".txt")
        path.write_bytes(raw)
        outputs[path.name] = digest(path)
    tables = init_tables(elf, sources, (out/"fsbl-nm.txt").read_text(encoding="utf-8"))
    dump(out / "ps7-tables.json", tables)
    listing = (out / "fsbl-objdump.txt").read_text(encoding="utf-8")
    ins = {int(a, 16): " ".join(line.split()) for a, line in re.findall(
        r"^\s*([0-9a-f]+):\s+([0-9a-f]{8}\s+.+)$", listing, re.M)}
    calls = [(0x0, "b 12c"), (0x144, "ldr r1, [r0]"), (0x308, "bne 300"),
             (0x398, "b 3e90"), (0x520, "b 520"), (0x3ee4, "bl e0c4"),
             (0x2b3c, "bcc 2b34"), (0x2b4c, "ldr r3, [r1]"),
             (0x2b54, "#57600"), (0x2b58, "#1525"), (0x2b74, "beq 2b64"),
             (0x2b9c, "add r6"), (0x4600, "bne 45f4"), (0x466c, "bne 4660"),
             (0xe0c8, "bl 2c58"), (0xe0e0, "beq e0d8"), (0xe1d0, "beq e1c8"),
             (0xe1d8, "bl 2500"), (0xe224, "#604"), (0xe230, "ldrls pc"),
             (0xe34c, "ldr r3, [r3, #12]"), (0xe354, "bne e3b0"),
             (0xe374, "bl e3c8"), (0xe388, "beq e380"), (0xe3b0, "bl 2bd8"),
             (0xe3e4, "wfe"), (0xe3e8, "b e3e4")]
    for pc, match in calls:
        check(match in ins[pc], (hex(pc), match, ins[pc]))
        check(int(ins[pc].split()[0], 16) == struct.unpack_from("<I", elf, pc+4096)[0], "opcode")
    check(struct.unpack_from("<7I", elf, 0x1000+0xe238) ==
          (0xe344, 0xe254, 0xe300, 0xe254, 0xe254, 0xe31c, 0xe2c0), "boot jump targets")
    revisions = {}
    for rev in (1, 2, 3):
        names = [f"ps7_{g}_init_data_{rev}_0" for g in GROUPS]
        ops = [cmd for name in names for cmd in tables[name]["commands"]]
        polls = [c[1:] for c in ops if c[0] == "MASKPOLL"]
        check(polls == [[0xf800010c, 1], [0xf800010c, 2], [0xf800010c, 4], [0xf8000b74, 8192],
                        [0xf8006054, 7]], polls)
        check([c for c in ops if c[1:2] == [0xf8000170]] ==
              [["MASKWRITE", 0xf8000170, 0x03f03f30, 0x00300600]], "clock")
        revisions[str(rev)] = dict(order=names, counts=dict(collections.Counter(c[0] for c in ops)),
                                   polls=polls, bytes=sum(tables[n]["length"] for n in names))
    facts = dict(elf_sha256=ELF_SHA, xsa_sha256=XSA_SHA, generated_sha256=PIN, segments=loads,
                 tables_sha256=digest(out / "ps7-tables.json"), linked_tables=21, active_per_revision=5,
                 revisions=revisions, maskpoll_max_returned_reads=100000001, maskdelay_reachable=False,
                 poll_is_time_bound=False, startup_mmio_bounded=False, physical_safety_proven=False,
                 boot_jump_table=["JTAG", "fallback", "NOR", "fallback", "fallback", "SD", "SD", "fallback"],
                 bound_instructions={hex(pc): ins[pc] for pc, match in calls}, listings=outputs,
                 tools={key: digest(TOOLS/("arm-none-eabi-"+key+".exe")) for key in ("nm", "objdump", "readelf")})
    dump(out / "audit.json", facts)
    print("PINNED_FSBL_ELF_XSA", len(tables), "exact linked tables", facts["tables_sha256"])
    return tables


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve()
    check(path.parent == WORK.resolve(), "use a fresh directory within build/w3-ps-guard")
    run(path)
