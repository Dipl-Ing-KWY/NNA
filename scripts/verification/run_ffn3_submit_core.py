"""Run the W0 FFN3 submit core, backing or register integration on HOST."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
CORE = "ps/driver/asr_matrix_w0_submit_core.c"
TEST = "tests/dma/board/w0_fixed_smoke/submit_core_test.c"
BACKING = "ps/driver/asr_matrix_w0_backing.c"
BACKING_TEST = "tests/dma/board/w0_fixed_smoke/backing_test.c"
REGISTERS = "ps/driver/asr_matrix_w0_regs.c"
REGISTER_TEST = "tests/dma/board/w0_fixed_smoke/register_test.c"
SESSION_TEST = "tests/dma/board/w0_fixed_smoke/linux_session_test.c"
SHA = "ps/driver/asr_w0_linux_sha256.c"
FLAGS = ["-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-Ips/driver", "-Ips/include"]


def run(*args, capture=False):
    result = subprocess.run(args, cwd=ROOT, timeout=60, check=True, text=True,
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout.strip() if capture else None


def host_headers(out):
    if os.name != "nt":
        return []
    linux = out / "host-uapi/linux"
    linux.mkdir(parents=True)
    (linux / "types.h").write_text(
        "#pragma once\n#include <stddef.h>\n#include <stdint.h>\n"
        "typedef uint32_t __u32;\ntypedef uint64_t __u64;\n")
    (linux / "ioctl.h").write_text(
        "#pragma once\n#define _IOW(type,nr,arg) (0x40000000u | ((unsigned)sizeof(arg)<<16)"
        " | ((unsigned)(type)<<8) | (unsigned)(nr))\n"
        "#define _IOR(type,nr,arg) (0x80000000u | ((unsigned)sizeof(arg)<<16)"
        " | ((unsigned)(type)<<8) | (unsigned)(nr))\n"
        "#define _IO(type,nr) (((unsigned)(type)<<8) | (unsigned)(nr))\n")
    (linux / "errno.h").write_text("#pragma once\n#include <errno.h>\n")
    return ["-I" + str(linux.parent)]


def verify_register_contract(receipt):
    header = (ROOT / "ps/driver/asr_matrix_w0_regmap.h").read_text()
    rtl = (ROOT / "pl/rtl/integration/matrix_w0_mmio.sv").read_text()
    tb = (ROOT / "pl/tb/dataflow/matrix_mmio_driver.svh").read_text()
    defs = {name: int(number) for name, number in
            re.findall(r"^#define ASR_W0_(\w+)\s+(\d+)u$", header, re.M)}
    # Validate both pinned identities and the unselected W0 default on the same MMIO.
    if not re.search(r"\bparameter\s+bit\s+W3_BOARD\s*=\s*1'b0\b", rtl):
        raise ValueError("matrix default no longer selects W0")
    fields = ("32'h4d4a5631", "W3_BOARD ? 32'hf6060003 : 32'hf6060002",
              "W3_BOARD ? 32'hf6064301 : 32'hf6064001", "1",
              "state", "error_code", "node", "generation[31:0]", "generation[63:32]",
              "a_base", "b_base", "c_base", "za_word", "{16'h0001,15'b0,irq}")
    keys = ("ID", "BUILD", "CONFIG", "ABI", "STATUS", "ERROR", "NODE", "GEN_LO",
            "GEN_HI", "A", "B", "C", "ZA", "IRQ_SOURCE")
    reads = dict(re.findall(r"^\s*(\d+):\s+reg_rdata=(.*?);", rtl, re.M))
    for key, field in zip(keys, fields):
        if reads.get(str(defs["REG_" + key])) != field:
            raise ValueError(f"W0 RTL read-map mismatch for {key}")
    for key, field in zip(keys[6:-1], fields[6:-1]):
        if not re.search(rf"^\s*{defs['REG_' + key]}:\s+{re.escape(field)}<=reg_wdata;", rtl, re.M):
            raise ValueError(f"W0 RTL shadow-map mismatch for {key}")
    compact = re.sub(r"\s+", "", rtl)
    clauses = (
        f"wirectrl=wr_addr=={defs['REG_CONTROL']}&&wr_strb==15;",
        f"reg_wdata=={defs['CMD_START']}&&state==READY",
        f"wireack=wr_commit&&ctrl&&reg_wdata=={defs['CMD_ACK']}&&state==COMPLETE;",
        f"READY={defs['STATUS_READY']},BUSY=1,COMPLETE={defs['STATUS_COMPLETE']}",
        "elseif(ack)beginstate<=READY;irq<=0;end",
        "reg_rdata=count[(rd_addr-56)>>2];",
        "count[2]==(ffn3?143360:544768)&&count[3]==24576&&count[4]==0&&count[5]==0",
    )
    if not all(clause in compact for clause in clauses):
        raise ValueError("W0 RTL START, ACK or retirement contract changed")
    for index, key in enumerate(("RD_BYTES", "WR_BYTES", "RD_PENDING", "WR_PENDING"), 2):
        if defs["REG_" + key] != 56 + 4 * index:
            raise ValueError(f"W0 RTL counter-map mismatch for {key}")
    terminal_order = ("STATUS", "ERROR", "NODE", "GEN_LO", "GEN_HI",
                      "RD_BYTES", "WR_BYTES", "RD_PENDING", "WR_PENDING")
    exporter = tb.split("task export_ffn3_terminal;", 1)[1].split("endtask", 1)[0]
    reads = re.findall(r"\bmm_read\((\d+),", exporter)
    expected = [str(defs["REG_" + key]) for key in (*terminal_order, "STATUS")]
    if reads != expected or f"mm_write({defs['REG_CONTROL']},{defs['CMD_ACK']})" not in exporter:
        raise ValueError("W0 XSim receipt exporter differs from the register map")
    profile = json.loads((ROOT / "configs/model_preparation/matrix_job_v1_candidate.json").read_text())
    if (profile["build"] != "0xf6060002" or
            profile["register_offsets"]["IRQ_SOURCE"] != defs["REG_IRQ_SOURCE"]):
        raise ValueError("W0 profile lacks the IRQ source revision")
    print("PASS W0 C offsets match RTL IRQ source, shadow writes, START/ACK and XSim terminal export")
    if not receipt:
        return "RTL and exporter checked; receipt files not supplied"
    evidence = ROOT / "reports/P7-003/20261204-v06-08-ffn3-runtime-replay"
    pinned = dict(line.split("=", 1) for line in (evidence / "replay.manifest").read_text().splitlines())
    hashes = {
        "descriptor.hex": json.loads((evidence / "inputs.json").read_text())["rtl_descriptors"][0],
        "identity.txt": pinned["identity_sha256"],
        "terminal.txt": pinned["terminal0_sha256"],
        "ack.txt": pinned["ack0_sha256"],
    }
    for name, expected_hash in hashes.items():
        if hashlib.sha256((receipt / name).read_bytes()).hexdigest() != expected_hash:
            raise ValueError(f"prior XSim receipt mismatch: {name}")
    terminal = list(map(int, (receipt / "terminal.txt").read_text().split()))
    ack = list(map(int, (receipt / "ack.txt").read_text().split()))
    descriptor = [int(word, 16) for word in (receipt / "descriptor.hex").read_text().split()]
    if (terminal != [descriptor[1] | (descriptor[2] << 32), defs["STATUS_COMPLETE"], 0,
                     descriptor[0], 143360, 24576, 0, 0]
            or ack != [1, 0, defs["STATUS_READY"]]):
        raise ValueError("XSim receipt does not match the fixed terminal and ACK contract")
    print("PASS archived pre-witness XSim generation-1 descriptor, identity, terminal and ACK fingerprints")
    return hashes


def arm_compile(cc, out, source, label):
    target = run(cc, "-dumpmachine", capture=True)
    if target not in ("arm-amd-linux-gnueabi", "arm-linux-gnueabihf"):
        raise ValueError(f"unexpected ARM compiler target: {target}")
    readelf = cc.with_name(cc.name.replace("gcc", "readelf"))
    if readelf == cc or not readelf.is_file():
        raise ValueError("the ARM toolchain must have its matching readelf")
    obj = out / f"w0-{label}.arm.o"
    run(cc, *FLAGS, "-mcpu=cortex-a9", "-mfloat-abi=soft", "-ffreestanding",
        "-fno-builtin", "-fno-pic", "-fno-pie", "-c", source, "-o", obj)
    attrs = run(readelf, "-h", "-A", obj, capture=True)
    if (not all(x in attrs for x in ("ELF32", "Version5 EABI", "Tag_CPU_arch: v7"))
            or "Tag_ABI_VFP_args: VFP registers" in attrs):
        raise ValueError("unexpected core ELF ABI")
    elf_log = "arm-elf.txt" if label == "submit-core" else f"{label}-arm-elf.txt"
    (out / elf_log).write_text(attrs + "\n", encoding="utf-8")
    print(f"PASS {target}: {label} compiled as Cortex-A9 ARMv7 EABI soft-float object")
    return {
        "compiler": run(cc, "--version", capture=True).splitlines()[0],
        "sha256": hashlib.sha256(obj.read_bytes()).hexdigest(),
        "scope": "freestanding C with installed Linux UAPI headers, no configured kernel build",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("cc", "out", "arm-cc"):
        parser.add_argument("--" + arg, type=lambda s: Path(s).resolve(), required=arg != "arm-cc")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--backing", action="store_true", help="run the dedicated backing integration")
    modes.add_argument("--registers", action="store_true", help="run the ordered register integration")
    modes.add_argument("--linux-session", action="store_true", help="run Linux session and UAPI checks")
    parser.add_argument("--xsim-receipt", type=Path, help="existing generation-1 XSim output directory")
    args = parser.parse_args()
    if args.xsim_receipt and not args.registers:
        parser.error("--xsim-receipt requires --registers")
    out = args.out
    if ROOT / "build" not in out.parents or out.exists():
        parser.error("--out must be a fresh directory beneath checkout build/")
    out.mkdir(parents=True)
    host = out / ("w0-submit-core.exe" if os.name == "nt" else "w0-submit-core")
    contract = verify_register_contract(args.xsim_receipt) if args.registers else None
    test_sources = ((BACKING, REGISTERS, REGISTER_TEST) if args.registers else
                    (BACKING, BACKING_TEST) if args.backing else
                    (SHA, SESSION_TEST) if args.linux_session else (TEST,))
    run(args.cc, *FLAGS, *host_headers(out), CORE, *test_sources, "-o", host)
    log = run(host, capture=True)
    (out / "host.log").write_text(log + "\n", encoding="utf-8")
    print(log, flush=True)
    evidence = {
        "scope": "same C core with injected HOST backend, no Linux device or hardware",
        "host_compiler": run(args.cc, "--version", capture=True).splitlines()[0],
        "arm_core": arm_compile(args.arm_cc, out, CORE, "submit-core") if args.arm_cc else "not requested",
    }
    if args.backing or args.registers:
        evidence["arm_backing"] = (arm_compile(args.arm_cc, out, BACKING, "backing")
                                   if args.arm_cc else "not requested")
    if args.registers:
        evidence["rtl_contract"] = contract
        evidence["arm_registers"] = (arm_compile(args.arm_cc, out, REGISTERS, "registers")
                                     if args.arm_cc else "not requested")
    if args.linux_session and args.arm_cc:
        evidence["arm_sha256"] = arm_compile(args.arm_cc, out, SHA, "sha256")
    (out / "inputs.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
