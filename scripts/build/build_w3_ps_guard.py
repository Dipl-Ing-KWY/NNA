#!/usr/bin/env python3
"""Build the freestanding Cortex-A9 W3 target-side loss guard."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "tests/dma/board/w3_standalone/guard"
TOOLBIN = Path(r"D:/vivado/2025.2/gnu/aarch32/nt/gcc-arm-none-eabi/bin")
FNV_OFFSET = 2166136261
FNV_PRIME = 16777619


def run(command, *, cwd, log):
    rendered = [str(x) for x in command]
    log.append({"command": rendered})
    result = subprocess.run(rendered, cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, check=False)
    log[-1]["returncode"] = result.returncode
    log[-1]["output"] = result.stdout
    if result.returncode:
        raise RuntimeError("command failed: " + " ".join(rendered) + "\n" + result.stdout)
    return result.stdout


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    out = args.output_dir.resolve()
    build_root = (ROOT / "build/w3-ps-guard").resolve()
    if out.parent != build_root or not re.fullmatch(r"(?:impl|guard-run|repeat)-[A-Za-z0-9]+", out.name):
        parser.error("output must be a new build/w3-ps-guard/{impl|guard-run|repeat}-<alphanumeric> directory")
    for path in (SOURCE / "guard.S", SOURCE / "guard.ld"):
        if not path.is_file():
            parser.error(f"missing source: {path}")
    if not TOOLBIN.is_dir():
        parser.error(f"missing ARM toolchain directory: {TOOLBIN}")
    gcc = TOOLBIN / "arm-none-eabi-gcc.exe"
    objcopy = TOOLBIN / "arm-none-eabi-objcopy.exe"
    objdump = TOOLBIN / "arm-none-eabi-objdump.exe"
    for tool in (gcc, objcopy, objdump):
        if not tool.is_file():
            parser.error(f"missing tool: {tool}")

    out.mkdir(parents=True, exist_ok=False)
    log = []
    elf = out / "guard.elf"
    try:
        run([gcc, "-c", "-x", "assembler-with-cpp", "-mcpu=cortex-a9", "-marm",
             "-ffreestanding", "-fno-pic", "-fno-pie", "-nostdlib",
             SOURCE / "guard.S", "-o", out / "guard.o"], cwd=ROOT, log=log)
        run([gcc, "-nostdlib", "-Wl,--build-id=none", "-Wl,-T," + str(SOURCE / "guard.ld"),
             "-Wl,--fatal-warnings", "-Wl,-Map," + str(out / "guard.map"),
             out / "guard.o", "-o", elf], cwd=ROOT, log=log)
        image = out / "guard-page.bin"
        run([objcopy, "-O", "binary", "--only-section=.vectors", "--only-section=.text",
             "--gap-fill=0", "--pad-to=0x21000", elf, image], cwd=ROOT, log=log)
        page = image.read_bytes()
        if len(page) != 4096:
            raise RuntimeError(f"image page size is {len(page)}, expected 4096 bytes")
        fnv = FNV_OFFSET
        for value in page:
            fnv = ((fnv ^ value) * FNV_PRIME) & 0xFFFFFFFF
        checksum = out / "checksum.bin"
        checksum.write_bytes(struct.pack("<I", fnv))
        patched = out / "guard.patched.elf"
        run([objcopy, "--update-section", ".checksum=" + str(checksum), elf, patched], cwd=ROOT, log=log)
        patched.replace(elf)
        run([objcopy, "-O", "binary", "--only-section=.vectors", "--only-section=.text",
             "--gap-fill=0", "--pad-to=0x21000", elf, image], cwd=ROOT, log=log)
        final_page = image.read_bytes()
        final_fnv = FNV_OFFSET
        for value in final_page:
            final_fnv = ((final_fnv ^ value) * FNV_PRIME) & 0xFFFFFFFF
        raw = elf.read_bytes()
        ph, = struct.unpack_from("<I", raw, 28)
        kind, ofs, va, pa, size, mem, flags, _ = struct.unpack_from("<8I", raw, ph)
        if ((kind, va, pa, size, mem, flags) != (1, 0x20000, 0x20000, 4096, 4096, 5)
                or raw[ofs:ofs+4096] != final_page):
            raise RuntimeError("actual first PT_LOAD must supply the entire checksum page")
        if final_fnv != fnv:
            raise RuntimeError(f"self-checksum mismatch: expected 0x{fnv:08x}, got 0x{final_fnv:08x}")
        run([objdump, "-d", "-s", "-h", elf], cwd=ROOT, log=log)
        (out / "guard.disasm.txt").write_text(log[-1]["output"], encoding="utf-8")
        record = {
            "artifact": "guard.elf",
            "elf_sha256": sha256(elf),
            "page_sha256": hashlib.sha256(final_page).hexdigest(),
            "image_fnv1a32": f"0x{fnv:08x}",
            "page_bytes": len(final_page),
            "address_range": ["0x00020000", "0x00021000"],
            "state_address": "0x00027000",
            "mailbox_address": "0x00027100",
            "toolchain": str(TOOLBIN),
            "commands": log, "board_tested": False, "deployable": False,
            "source": {n: sha256(SOURCE / n) for n in ("guard.S", "guard.ld")},
            "tools": {p.name: sha256(p) for p in (gcc, objcopy, objdump)},
        }
        (out / "build-record.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({k: record[k] for k in ("artifact", "elf_sha256", "image_fnv1a32", "page_bytes")}, indent=2))
        return 0
    except (OSError, RuntimeError) as error:
        (out / "build-error.txt").write_text(str(error) + "\n", encoding="utf-8")
        print(f"W3 guard build failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
