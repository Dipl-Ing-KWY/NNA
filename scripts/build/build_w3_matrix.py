#!/usr/bin/env python3
"""Build the two immutable PS-only RAM images without touching a device."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import struct
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "tests/dma/board/w3_standalone"
DRIVER = ROOT / "ps/driver"
WORK = ROOT / "build/w3-matrix"
GOLD = ROOT / "build/w3-asr/inputs/golden"
REF = ROOT / "reports/P7-003/20261212-w3-asr/reference.json"
BASE = ROOT / "artifacts/local/W3-P1-9eddeb9"
SD = ROOT / "build/w3-asr/sd-w3"
FILES = {
    BASE / "navigator_w3_p1.bit": "4ddf144542ba5bdfa251ba91586ad0b6b7e77ff9d6a78d72618bf4f1ad070a7d",
    BASE / "w3_100mhz.xsa": "29ff9332e5561e1e8ab3d45c145f445d987ae08c724d7906e9eed387744e5d7d",
    SD / "inputs/fsbl.elf": "a507af4e2ee974594cac4dfa940ce522c18c2180867d4eadfe02cfc3dced1e1f",
    SD / "rollback/BOOT.BIN": "098eb883b51a82c3353b0214c771bc4fb2b2bd6bd0ab44ae3607d5449d0c9649",
    SD / "rollback/boot.scr": "4c7ed60cad10872084bf727b2c9ab0eca9eab992635cf3abf67dfe7ed9cc7807",
    SD / "rollback/image.ub": "d1a9094765992820d0eaff97ee9a446d337c3c1fe6087db4beb567abffbeb43b",
}
TOOL = Path("D:/vivado/2025.2/gnu/aarch32/nt/gcc-arm-none-eabi/bin")
SPEC = ROOT / "docs/spec/implementation/NAVIGATOR_W3_MATRIX_STANDALONE.md"


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def normalized(f):
    return hashlib.sha256(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def inputs():
    if normalized(REF) != "bb074cf8ca7dbb46b04aada927b1cb8b80edf3fa38902ce0c57622d2ed98e7a2":
        raise RuntimeError("unrecognized frozen golden manifest")
    ref = json.loads(REF.read_text(encoding="utf-8"))["golden"]
    files = dict(FILES)
    for job in ("FFN3", "OUT"):
        for ext, digest in ref[job]["sha256"].items():
            files[GOLD / (job + "." + ext)] = digest
    for f, digest in files.items():
        if sha(f) != digest:
            raise RuntimeError(f"mismatched input {f}")
    sources = [SRC / name for name in ("matrix.c", "matrix.h", "platform.c", "arm_types.h",
                                       "standalone.ld", "start.S")]
    sources += [SPEC, REF, Path(__file__).resolve(), DRIVER / "asr_w0_linux_sha256.c",
                DRIVER / "asr_w0_linux_sha256.h"]
    return {f.relative_to(ROOT).as_posix(): sha(f) for f in [*files, *sources]}


def emit_payloads(out):
    (out / "linux").mkdir()
    shutil.copyfile(SRC / "arm_types.h", out / "linux/types.h")
    asm = ['.file "payload.S"', '.section .rodata.payloads,"a",%progbits']
    hashes = ["static const struct { const unsigned char *data; unsigned size;",
              "    unsigned char digest[32]; } payloads[] = {"]
    for job in ("FFN3", "OUT"):
        for ext in ("a.u8", "bpanel.i8", "c.i32le"):
            f = GOLD / (job + "." + ext)
            symbol = "w3_" + job.lower() + "_" + ext.replace(".", "_")
            asm.extend([".balign 16", ".global " + symbol, symbol + ":",
                        '.incbin "' + f.as_posix() + '"'])
            items = ",".join("0x%02x" % x for x in bytes.fromhex(sha(f)))
            hashes.append("    {%s, %d, {%s}}," % (symbol, f.stat().st_size, items))
    (out / "payload.S").write_text("\n".join(asm) + "\n", encoding="utf-8")
    (out / "payload_hashes.h").write_text("\n".join(hashes) + "\n};\n", encoding="ascii")


def segments(path):
    data = path.read_bytes()
    if data[:7] != b"\x7fELF\x01\x01\x01" or struct.unpack_from("<HHII", data, 16) != (2, 40, 1, 0x08000000):
        raise ValueError("not a static ARM ELF32 LE RAM entry")
    phoff, = struct.unpack_from("<I", data, 28)
    entsz, count = struct.unpack_from("<HH", data, 42)
    if (entsz, count) != (32, 3):
        raise ValueError("program header layout")
    entries, end = [], 0x08000000
    for i, access in enumerate((5, 6, 6)):
        kind, ofs, va, pa, size, mem, flags, align = struct.unpack_from("<8I", data, phoff + entsz*i)
        if (kind != 1 or va != pa or flags != access or pa % 4096 or size > mem or mem == 0
                or ofs + size > len(data) or (mem | size) & 3 or pa < end
                or i == 0 and pa != 0x08000000 or i < 2 and pa + mem > 0x08200000
                or i == 2 and (pa != 0x08200000 or mem > 4096 or size != 0)):
            raise ValueError(f"unsafe PT_LOAD {i}")
        entries.append((pa, data[ofs:ofs+size] + bytes(mem-size), flags))
        end = pa + mem
    return entries


def main():
    before = inputs()
    out = WORK / ("arm-" + str(time.time_ns()))
    out.mkdir(parents=True)
    print(out, flush=True)
    os.environ.update(TEMP=str(out), TMP=str(out), SOURCE_DATE_EPOCH="0")
    tools = {t: TOOL / ("arm-none-eabi-" + t + ".exe") for t in ("gcc", "nm", "objdump", "readelf")}
    calls = []

    def invoke(tool, *args):
        cmd = [str(x) for x in [tools[tool], *args]]
        calls.append(cmd)
        return subprocess.check_output(cmd, cwd=out, text=True, timeout=90)

    emit_payloads(out)
    info = dict(scope="ARM_PS_OBSERVATION_ONLY", deployable=False, board_tested=False,
                gcc=invoke("gcc", "--version").splitlines()[0],
                tools={k: sha(v) for k, v in tools.items()}, inputs=before, jobs={})
    for job, jid in (("FFN3", 0), ("OUT", 1)):
        elf = out / (job + "-ps.elf")
        (out / "job.c").write_text(f"const unsigned selected_job = {jid}u;\n", encoding="ascii")
        invoke("gcc", "-mcpu=cortex-a9", "-marm", "-mfloat-abi=soft", "-std=c11",
               "-O2", "-Wall", "-Wextra", "-Werror", "-fno-common", "-fno-pic",
               "-ffreestanding", "-fno-builtin", "-fno-stack-protector", "-nostdlib",
               "-fno-unwind-tables", "-fno-asynchronous-unwind-tables", "-fno-ident",
               "-I", out, "-I", DRIVER, "-T", SRC / "standalone.ld", "-Wl,--build-id=none",
               f"-Wl,-Map,{job}.map", "-o", elf, SRC / "start.S", SRC / "platform.c",
               SRC / "matrix.c", DRIVER / "asr_w0_linux_sha256.c", "payload.S", "job.c", "-lgcc")
        if invoke("nm", "-u", elf).strip():
            raise ValueError("unresolved symbol")
        nm = invoke("nm", "-n", elf)
        syms = {name: int(addr, 16) for addr, typ, name in
                (line.split() for line in nm.splitlines() if len(line.split()) == 3)}
        for name in ("_start", "w3_ps_main", "w3_matrix_run", "observe", "record",
                     "w3_stopped", "early_stop", "__stack_top", "__bss_start", "__bss_end"):
            if name not in syms:
                raise ValueError(name)
        (out / (job + ".nm")).write_text(nm, encoding="utf-8")
        (out / (job + ".dis")).write_text(invoke("objdump", "-d", elf), encoding="utf-8")
        (out / (job + ".headers")).write_text(invoke("readelf", "-hlA", elf), encoding="utf-8")
        segs = []
        for i, (pa, data, perms) in enumerate(segments(elf)):
            binary = out / f"{job}-{i}.bin"
            binary.write_bytes(data)
            segs.append(dict(file=binary.name, pa=pa, length=len(data), flags=perms, sha256=sha(binary)))
        info["jobs"][job] = dict(file=elf.name, sha256=sha(elf), segments=segs,
                                 stop=syms["w3_stopped"], trap_stop=syms["early_stop"])
        print(elf.name, sha(elf), flush=True)
    if before != inputs():
        raise ValueError("input drift")
    (out / "build.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    (out / "commands.json").write_text(json.dumps(calls, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
