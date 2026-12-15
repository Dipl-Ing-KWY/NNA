#!/usr/bin/env python3
"""NNA-owned offline bridge for the pinned Bee C worker + the fenced J2 XSim top.

No changes to the Bee runner or its signed-off source list. A fresh directory and
a new isolated process are used for each logical order. All exchange files, logs
and executable code stay under this checkout's build/j2-verify.
"""
import argparse
import hashlib
import json
import operator
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess as sp
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_mai_j2_fenced as sim

base, ROOT = sim.base, sim.ROOT
require = base.require
TRACE = "pl/tb/integration/mai_j2_link_trace.svh"
SELF = "scripts/verification/run_mai_j2_link.py"
RECEIPT = "build/drivers/rtl-split_all-17lgp5je"
WORKLOAD = "docs/j2/link/workload.json"
BIND = {
    "evidence.json": "73b286e6fd432ed9fa9e1d4d1154e3564c95a3546cc495dd8192f772acae39a7",
    "headers/bee_freeze.h": "dbdc0cfe9ee672ad975be77e1286173147137fc5a94c16c13e918e7dd5d638c8",
}
INDEX = "344f0fd162a0a8b0f6e9db1b4778388ea08d668ab8f146047ba929ebd6a7eca3"
HANDOFF = "fc92d43e2b0499c7fc16fd672ad4ef340e7e34bf073e212f3a26637b0ac33052"
N1_LOCK = "reports/J4/20261215-normal/worker-inputs.json"
N1_LOCK_SHA = "2a2ee505140522d0060715d313da282df9bff7b6aef49bef604c48d364ba8167"
N1_BEE_BASE_HEAD = "4a8f57369321ecdcaf9e5c4bb823bbef3d1342ae"
HOST = Path("D:/vivado/2025.2/tps/mingw/10.0.0/win64.o/nt/bin/gcc.exe")
CROSS = Path("D:/vivado/2025.2/gnu/aarch32/nt/gcc-arm-linux-gnueabi/bin/arm-linux-gnueabihf-gcc.exe")
LABELS = ("out", "ffn3", "seam", "split_all", "last_hp2")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path, expected):
    value = path.read_bytes()
    require(digest(value) == expected, f"source receipt mismatch {path}")
    return value


def bind(bee, link):
    for name, pin in BIND.items():
        read(bee / RECEIPT / name, pin)
    index = json.loads(read(link / WORKLOAD, INDEX))
    read(link / "docs/j2/link/HANDOFF.md", HANDOFF)
    old = json.loads((bee / RECEIPT / "evidence.json").read_bytes())
    require(old["nna"] == "814f00bfc0c57d6d4f3880d208049ccf66f84bef" and not old["deployable"] and
            not index["deployable"], "wrong reference slice")
    for name, pin in old["source_sha256"].items():
        if name.startswith("ports/zynq/mai2/") or name == "tools/mai2.lock.json":
            read(bee / name, pin)
    return index["local_cases"]


def bind_n1(bee, link):
    """Authenticate the actual N1 worker checkout and the same pinned handoff."""
    lock_bytes = read(ROOT / N1_LOCK, N1_LOCK_SHA)
    lock = json.loads(lock_bytes)
    require(lock.get("version") == "N1-worker-inputs-v1" and lock.get("deployable") is False,
            "invalid N1 worker lock")
    revision = sp.check_output(["git", "-C", bee, "rev-parse", "HEAD"], text=True).strip()
    require(lock.get("bee_start_head") == N1_BEE_BASE_HEAD and
            lock.get("bee_observed_head") == N1_BEE_BASE_HEAD,
            "N1 worker starting/observed HEAD receipt mismatch")
    ancestry = sp.run(["git", "-C", str(bee), "merge-base", "--is-ancestor",
                       N1_BEE_BASE_HEAD, revision], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    require(ancestry.returncode == 0, f"N1 worker HEAD is not descended from locked base: {revision}")
    for rel, expected in lock["source_sha256"].items():
        path = (bee / rel).resolve(strict=True)
        require(path.is_relative_to(bee.resolve()), f"N1 source escapes Bee checkout: {rel}")
        read(path, expected)
    require(lock["mai_lock_sha256"] == lock["source_sha256"]["tools/mai2.lock.json"],
            "N1 MAI lock binding mismatch")
    for rel, expected in lock["generated_headers"].items():
        require(lock["source_sha256"].get(rel) == expected, f"N1 generated-header lock mismatch: {rel}")
    require(Path(lock["link_root"]).resolve() == link.resolve(), "N1 handoff root mismatch")
    for rel, expected in lock["link_sha256"].items():
        read(link / rel, expected)
    index = json.loads(read(link / WORKLOAD, lock["link_sha256"][WORKLOAD]))
    table = index["local_cases"]
    for label, digest in lock["expected_cases"].items():
        entries = [item for item in table.values() if item.get("case_sha256") == digest]
        require(len(entries) == 1, f"N1 {label} case not bound in workload")
        case_dir = link / "build/link/handoff" / ("ffn3" if label == "ffn3" else "")
        require(base.sha(case_dir / "case.json") == digest, f"N1 {label} fixture hash mismatch")
    return table, lock


def fixture(label, link, table, c):
    if label in ("out", "ffn3"):
        src = link / "build/link/handoff"
        if label == "ffn3":
            src = src / "ffn3"
        receipt, = (v for v in table.values() if base.sha(src / "case.json") == v["case_sha256"])
        data = json.loads(read(src / "case.json", receipt["case_sha256"]))
        require(all(receipt[k] == v for k, v in data.items()), "wrong fixture receipt")
        a, b, gold = (src / f"{role}.bin" for role in "ABC")
        for path in (a, b, gold):
            read(path, data["sha256"][path.name])
        data.update(op="GEMM", tiles=[dict(data, op="GEMM", m0=0, k0=0, n0=0)])
        pin = receipt["case_sha256"]
    else:
        name = "split_all" if label == "last_hp2" else label
        index = base.CONTRACT / "golden/index.json"
        data, = (v for v in json.loads(index.read_bytes())["cases"] if v["id"] == name)
        src = index.parent / name
        a, b, gold = (src / f for f in ("a.u8", "b.i8", "c.i32le"))
        pin = base.sha(index)
    m, k, n, za = (data[key] for key in ("m", "k", "n", "za"))
    aa, bb, cc = (path.read_bytes() for path in (a, b, gold))
    require((len(aa), len(bb), len(cc)) == (m*k, k*n, 4*m*n), "bad logical lengths")
    # Independent integer arithmetic, with explicit final bounds. The B
    # columns here are read from raw KxN, never from a physical panel.
    columns = [memoryview(bb[j::n]).cast("b").tolist() for j in range(n)]
    actual = bytearray()
    for i in range(m):
        row = [x - za for x in aa[i*k:(i+1)*k]]
        for col in columns:
            val = sum(map(operator.mul, row, col))
            require(-(1 << 31) <= val < 1 << 31, "oracle i32 overflow")
            actual.extend(struct.pack("<i", val))
    require(actual == cc, "host integer oracle and supplied reference differ")
    info = dict(case_or_index_sha256=pin, sha256=[base.sha(p) for p in (a, b, gold)],
                logical=[m, k, n, za], op=c["OP_" + data["op"]], elements=m*n)
    return data, a, b, cc, info


def build_worker(bee, folder):
    src = bee / "ports/zynq/mai2"
    exe = folder / "bee-matrix-rtl.exe"
    sysroot = sp.check_output([CROSS, "-print-sysroot"], cwd=folder, text=True).strip()
    headers = Path(sysroot) / "usr/include"
    require(sysroot and (headers / "linux/ioctl.h").is_file(), "missing ARM Linux UAPI headers")
    files = [src / name for name in ("mai2.c", "mai2_phys.c", "mai2_cli.c", "linux/bee_matrix2_core.c",
                                     "linux/bee_matrix2_ioctl_bridge.c", "rtl/driver_adapter.c")]
    local = folder / "include"
    local.mkdir()
    shutil.copyfile(bee / RECEIPT / "headers/bee_freeze.h", local / "bee_freeze.h")
    shutil.copyfile(base.CONTRACT / "generated/mai_v2.h", local / "mai_v2.h")
    argv = [HOST, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-DMAI2_EXTERNAL_DRIVER",
            "-I", local, "-I", src, "-I", src / "linux", "-idirafter", headers, "-o", exe, *files]
    env = dict(os.environ, PATH=str(HOST.parent) + os.pathsep + os.environ["PATH"])
    with (folder / "compile.log").open("xb") as log:
        sp.run(argv, env=env, cwd=folder, stdout=log, stderr=sp.STDOUT, timeout=100, check=True)
    return exe, list(map(str, argv))


def build_worker_n1(bee, folder, lock):
    """Compile the same-version N1 host ioctl/read worker with its own frozen headers."""
    src = bee / "ports/zynq/mai2"
    exe = folder / "bee-matrix-rtl.exe"
    sysroot = sp.check_output([CROSS, "-print-sysroot"], cwd=folder, text=True).strip()
    headers = Path(sysroot) / "usr/include"
    require(sysroot and (headers / "linux/ioctl.h").is_file(), "missing ARM Linux UAPI headers")
    files = [src / name for name in ("mai2.c", "mai2_phys.c", "mai2_cli.c",
                                     "linux/bee_matrix2_core.c", "linux/bee_matrix2_ioctl_bridge.c",
                                     "rtl/driver_adapter.c")]
    local = folder / "include"
    local.mkdir()
    generated = bee / "build/j2/generated"
    for name in ("bee_freeze.h", "mai_v2.h"):
        rel = f"build/j2/generated/{name}"
        shutil.copyfile(generated / name, local / name)
        require(digest((local / name).read_bytes()) == lock["generated_headers"][rel],
                f"N1 copied header hash mismatch: {name}")
    argv = [HOST, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-DMAI2_EXTERNAL_DRIVER",
            "-I", local, "-I", src, "-I", src / "linux", "-idirafter", headers, "-o", exe, *files]
    env = dict(os.environ, PATH=str(HOST.parent) + os.pathsep + os.environ["PATH"])
    with (folder / "compile.log").open("xb") as log:
        sp.run(argv, env=env, cwd=folder, stdout=log, stderr=sp.STDOUT, timeout=100, check=True)
    # Refuse a build if the external, read-only worker changed while compiling.
    for rel, expected in lock["source_sha256"].items():
        read((bee / rel).resolve(strict=True), expected)
    return exe, list(map(str, argv))


J3_RTL = ["pl/rtl/integration/mai_j3_platform.sv", "pl/rtl/integration/mai_j3_plane.sv"]
J3_DRIVER = "pl/tb/integration/mai_j3_transport.svh"


def board_bench(top, trace, tail):
    """Replace only the transport in the generated bench, keeping the worker protocol."""
    first = top.index("  task automatic fence_open(")
    top = top[:first] + (ROOT / J3_DRIVER).read_text(encoding="utf-8") + "\n" + top[top.index("  task automatic axil_write(", first):]
    for old, new in [
        ("  mai_j2_fenced_top dut (.*);", ""),
        ("32'h4a320002", "32'h4a330003"),
        ("s_axi_awaddr=addr;", "s_axi_awaddr=32'h43c00000+addr;"),
        ("s_axi_araddr=addr;s_axi_arvalid=1;s_axi_rready=0;\n    do",
         "s_axi_araddr=32'h43c00000+addr;s_axi_arvalid=1;s_axi_rready=0;\n    do"),
    ]:
        require(top.count(old) == 1, "J3 unexpected fixture " + old)
        top = top.replace(old, new)
    # A bad proof now latches permanent isolation. Exercise it separately
    # in tb_platform. The live path must remain stalled until all 9 words.
    start = tail.index("vis_ack_epoch=ep;")
    end = tail.index("cycles=0;", start)
    tail = tail[:start] + """repeat(8) begin
          @(posedge clk); check(vis_req && !irq,"published without visibility");
        end
        emio_proof(ep,tag,9);
        """ + tail[end:]
    return top, trace.replace("dut.", "dut.accelerator."), tail


def normal_n1_bench(top, trace, tail):
    # N1 is a normal-workload-only candidate. Keep every positive identity,
    # admission, descriptor, completion, visibility and ACK check while
    # removing J3's four deliberate address-rejection probes.
    probes = (
        "      j3_read_reject(32'h43c00000);\n",
        "      j3_read_reject(32'h00000000);\n",
        "      j3_read_reject(32'h43c01000);\n",
        "      j3_read_reject(32'h43c00001);\n",
    )
    for probe in probes:
        require(top.count(probe) == 1, "N1 expected one J3 negative-read probe")
        top = top.replace(probe, "")
    window = '      $display("J3_WINDOW closed/relative/page/unaligned rejected");\n'
    require(top.count(window) == 1, "N1 expected J3_WINDOW marker")
    top = top.replace(window, "")
    task_start = top.find("  task automatic j3_read_reject(")
    require(task_start >= 0, "N1 negative-read helper missing")
    task_end = top.find("  endtask", task_start)
    require(task_end >= 0, "N1 negative-read helper unterminated")
    top = top[:task_start] + top[task_end + len("  endtask"):]
    marker = '  bit j3_identity_checked=0;\n'
    require(top.count(marker) == 1, "N1 identity declaration changed")
    top = top.replace(marker, marker + "  logic [31:0] N1_BUILD_ID_READBACK;\n")
    check_id = "      check_reg(MAI_REG_BUILD_ID,BEE_SIM_BUILD_ID);"
    require(top.count(check_id) == 1, "N1 BUILD_ID check changed")
    top = top.replace(check_id,
                      "      axil_read(MAI_REG_BUILD_ID,N1_BUILD_ID_READBACK);\n"
                      "      check(N1_BUILD_ID_READBACK==32'h4a340101,\"N1 BUILD_ID mismatch\");")
    identity = '      $display("J3_IDENTITY pre_write=1 hashes=8 limits=16 disarmed=1");'
    require(top.count(identity) == 1, "N1 identity marker changed")
    top = top.replace(identity,
                      '      $display("N1_IDENTITY pre_write=1 hashes=8 limits=16 disarmed=1 build_id=%08x negative_reads=0", N1_BUILD_ID_READBACK);')
    require("j3_read_reject(" not in top and "J3_WINDOW" not in top,
            "N1 generated bench retained a deliberate negative-window check")
    return top, trace, tail


def bench(bee, folder, board=False, g0=False, normal_n1=False):
    # Compose two reviewed pin drivers in build/, without importing any Bee
    # program or modifying a Bee checkout. The extra audit precedes C export.
    tb = (ROOT / sim.TB).read_text(encoding="utf-8")
    top = tb[:tb.index("  task automatic run_tile(")]
    first = tb.index("  task automatic reset_and_arm(")
    top += tb[first:tb.index("endtask", first)] + "endtask\n"
    top = top.replace('  `include "mai_j2_vectors.svh"',
                      "  localparam logic [31:0] BEE_SIM_BUILD_ID = 32'h4a320002;")
    tail = (bee / "ports/zynq/mai2/rtl/driver_tx.svh").read_text(encoding="utf-8")
    # Additional MMIO observations live only in this generated simulation
    # fixture. Do not change the pinned 17-word response or any driver file.
    for key, mask in (("SUBMIT", "0000ffff"), ("ARM_COMMIT", "000f0000")):
        needle = "axil_write(MAI_REG_" + key + ","
        require(top.count(needle) == 1, "control task drift")
        top = top.replace(needle, f"check_reg(MAI_REG_DIRTY,32'h{mask});" + needle)
    check_ack = "axil_write(MAI_REG_ACK_COMMIT,MAI_ACK_KEY);"
    require(tail.count(check_ack) == 2, "tagged ACK test drift")
    tail = tail.replace(check_ack, "check_reg(MAI_REG_DIRTY,32'h00f00000); " + check_ack)
    # Replay an old ACK at the next generation, also rejecting a future
    # ACK on job one. Read the immutable identity before and after the bank.
    tail = tail.replace("ACK_GEN_LO,gen+1", "ACK_GEN_LO,(gen>1 ? gen-1 : gen+1)")
    stable = """check_reg(MAI_REG_IRQ_LEVEL,1);
      check_reg(MAI_REG_STATE,fail ? MAI_STATE_QUARANTINED : MAI_STATE_COMPLETE);
      check_reg(MAI_REG_T_VALID,1);
      check_reg(MAI_REG_EPOCH_LO,ep); check_reg(MAI_REG_EPOCH_HI,0);
      check_reg(MAI_REG_HWM_LO,gen); check_reg(MAI_REG_HWM_HI,0);
      check_reg(MAI_REG_T_EPOCH_LO,ep); check_reg(MAI_REG_T_EPOCH_HI,0);
      check_reg(MAI_REG_T_GEN_LO,gen); check_reg(MAI_REG_T_GEN_HI,0);"""
    tail = tail.replace('check(irq,"expected level IRQ");', 'check(irq,"expected level IRQ");' + stable)
    tail = tail.replace("      if (fail) begin", "      " + stable + "\n      if (fail) begin")
    tail = tail.replace("check_reg(MAI_REG_STATE,MAI_STATE_READY);",
                        "check_reg(MAI_REG_STATE,MAI_STATE_READY); check_reg(MAI_REG_IRQ_LEVEL,0);")
    for anchor, call in [('fp=$fopen({stem,".c.mem"}', "audit_tile(gen,0);"),
                         ("check(fault_used && !vis_req", "audit_tile(gen,1);")]:
        require(tail.count(anchor) == 1, "unexpected SV transport driver")
        tail = tail.replace(anchor, call + "\n        " + anchor)
    bench_file = folder / "link.sv"
    trace = (ROOT / TRACE).read_text(encoding="utf-8")
    if board:
        top, trace, tail = board_bench(top, trace, tail)
        if normal_n1:
            top, trace, tail = normal_n1_bench(top, trace, tail)
        if g0:
            old = "mai_j3_plane dut (.*);"
            expect = "BEE_SIM_BUILD_ID = 32'h4a330003;"
            require(top.count(old) == 1 and top.count(expect) == 1, "G0 fixture changed")
            top = top.replace(old, "mai_j3_plane #(.G0_SYNC_GUARD(1'b1)) dut (.*);")
            top = top.replace(expect, "BEE_SIM_BUILD_ID = 32'h4a340001;")
        elif normal_n1:
            old = "mai_j3_plane dut (.*);"
            expect = "BEE_SIM_BUILD_ID = 32'h4a330003;"
            require(top.count(old) == 1 and top.count(expect) == 1, "N1 fixture changed")
            top = top.replace(old, "mai_j3_plane #(.NORMAL_N1(1'b1)) dut (.*);")
            top = top.replace(expect, "BEE_SIM_BUILD_ID = 32'h4a340101;")
    bench_file.write_text(top + trace + tail, encoding="utf-8", newline="\n")
    return bench_file


def records(log, label, count):
    rows = [dict((k, int(v)) for k, v in re.findall(r"(\w+)=(-?\d+)", line))
            for line in log.splitlines() if line.startswith(label + " ")]
    require([r["gen"] for r in rows] == list(range(1, count+1)), "incomplete " + label)
    return rows


def audit(folder, label, c, data, aa, bb, gold, proc, log):
    tiles = data["tiles"]
    count = len(tiles)
    fail = label == "last_hp2"
    worker = json.loads((folder / "worker.log").read_bytes())
    require(proc.returncode == int(fail) and worker["issues"] == count and
            worker["ok"] is (not fail) and worker["published"] == int(not fail) and
            worker["isolated"] == int(fail) and
            all(worker[key] == count-int(fail) for key in ("ready", "consumed", "confirmed", "merged")),
            f"unexpected C worker state {worker}")
    require(log.count(f"BEE2_RTL_COMPLETE tiles={count}") == 1 and "$finish called" in log and
            not re.search(r"(?im)^\s*(?:fatal:|error:)", log), "incomplete XSim link")
    logical = (folder / "result.i32le").read_bytes()
    require(logical == (b"unpublished" if fail else gold), "logical result mismatch or failure published")
    ticks = records(log, "J2_LINK", count)
    wire = records(log, "J2_WIRE", count)
    receipts = []
    for gen, tile in enumerate(tiles, 1):
        m, k, n = (tile[key] for key in ("m", "k", "n"))
        inject = fail and gen == count
        cmd = list(map(int, (folder / f"t{gen}.command").read_text().split()))
        require(cmd == [1, gen, c["OP_"+tile["op"]], m, k, n, data["za"], int(gen == count), int(inject)],
                f"command {gen} differs from intended tile")
        status = list(map(int, (folder / f"t{gen}.status").read_text().split()))
        require(len(status) == 17 and status[:2] == status[-2:] == [1, gen], "foreign terminal")
        if "path" in tile:
            expected = [(base.CONTRACT / tile["path"] / (x + ".bin")).read_bytes() for x in "abc"]
        else:
            width = c["PANEL_COLS"]
            require(n % width == 0 and k % c["BEAT_BYTES"] == 0, "unexpected unpadded host fixture")
            packed = b"".join(bb[r*n+j:r*n+j+width] for j in range(0, n, width) for r in range(k))
            expected = [aa, packed, gold]
        for role, value in zip("abc", expected):
            path = folder / f"t{gen}.{role}.mem"
            if role == "c" and inject:
                require(not path.exists(), "failed C exported to worker")
                continue
            require(bytes.fromhex(path.read_text(encoding="ascii")) == value,
                    f"tile {gen} physical {role} mismatch")
        if inject:
            require(status[2:4] == [c["ERR_RD2"], 0] and status[13:15] == [c["STATE_QUARANTINED"], 1],
                    "missing failed terminal/IRQ")
        else:
            require(status[2:4] == [0, c["SUCCESS_MASK"]] and status[13:15] == [c["STATE_READY"], 0] and
                    status[7:13:2] == status[8:13:2] and sum(status[4:6]) == len(expected[0])+len(expected[1]) and
                    status[6] == len(expected[2]), "retirement mismatch")
        receipts.append(dict(command=cmd, terminal=status, wire=wire[gen-1], ticks=ticks[gen-1],
                             physical_c_sha256=None if inject else digest(expected[2])))
    return dict(worker=worker, output_sha256=digest(logical), tiles=receipts)


def run(bee, link, label, folder, board=False, g0=False, normal_n1=False):
    require(not g0 or board, "G0 requires --board-plane")
    require(not normal_n1 or (board and not g0), "N1 requires --board-plane and excludes G0")
    require(not normal_n1 or label in ("ffn3", "out"), "N1 permits only ffn3/out")
    c = json.loads((base.CONTRACT / "schema.json").read_bytes())["constants"]
    verified = base.verify_inputs()
    before = sim.snapshot() | {key: base.sha(ROOT/key) for key in (SELF, TRACE)}
    if board:
        before.update({p: base.sha(ROOT/p) for p in [*J3_RTL, J3_DRIVER]})
    n1_lock = None
    if normal_n1:
        table, n1_lock = bind_n1(bee, link)
    else:
        table = bind(bee, link)
    data, a, b, gold, info = fixture(label, link, table, c)
    folder.mkdir(parents=True)
    exe, build = build_worker_n1(bee, folder, n1_lock) if normal_n1 else build_worker(bee, folder)
    tb = bench(bee, folder, board, g0, normal_n1)
    rtl = sim.RTL + (J3_RTL if board else [])
    programs = {tool: shutil.which(tool) for tool in ("xvlog", "xelab", "xsim")}
    require(all(programs.values()), "missing XSim")
    commands = {
        "build": build,
        "xvlog": [programs["xvlog"], "--sv", *[str(ROOT / r) for r in rtl], str(tb)],
        "xelab": [programs["xelab"], "--mt", "2", "--timescale", "1ns/1ps",
                  "--override_timeunit", "--override_timeprecision", "tb_mai_j2_fenced", "-s", "linked"],
        "xsim": [programs["xsim"], "linked", "--runall", "--onerror", "quit"],
    }
    output = folder / "result.i32le"
    output.write_bytes(b"unpublished")
    args = [str(exe), "--backend", "sim", "run", data["op"].lower(),
            *(str(data[key]) for key in ("m", "k", "n", "za")), str(a), str(b), str(output)]
    if label == "last_hp2":
        args += ["--fault", "last_hp2"]
    receipt = ({"kind": "N1 worker-input lock", "path": N1_LOCK, "sha256": N1_LOCK_SHA}
               if normal_n1 else BIND)
    report = dict(pins=verified, deployable=False, scope="NNA offline link, Bee C dispatcher and XSim",
                  label=label, inputs=info, cli=args, commands=commands, source_sha256=before,
                  receipt=receipt, workload=INDEX, handoff=HANDOFF, worker_sha256=base.sha(exe),
                  generated_bench_sha256=base.sha(tb))
    if board:
        report.update(scope="J3 plane with PS/DDR/attestation BFMs and real Bee dispatcher",
                      candidate_id="0x4a340101" if normal_n1 else ("0x4a340001" if g0 else "0x4a330003"),
                      not_simulated=["PS7", "GIC", "real DDR", "Linux cache"])
    if g0:
        report.update(scope="J4 gate 0 source-only guard, simulated PS/DDR/attestation, real Bee dispatcher",
                      paired_hardware=False, hardware_executed=False)
    if normal_n1:
        report.update(scope="J4 N1 normal profile, simulated PS/DDR/attestation, real Bee dispatcher",
                      profile="NORMAL_N1", paired_hardware=False, hardware_executed=False,
                      worker_lock=N1_LOCK, worker_lock_sha256=N1_LOCK_SHA,
                      bee_start_head=n1_lock["bee_start_head"],
                      bee_observed_head=sp.check_output(["git", "-C", bee, "rev-parse", "HEAD"], text=True).strip(),
                      handoff_sha256=n1_lock["link_sha256"],
                      worker_source_sha256=n1_lock["source_sha256"],
                      worker_generated_headers=n1_lock["generated_headers"])
    base.save(folder / "inputs.json", report)
    for key in ("xvlog", "xelab"):
        base.invoke(key, commands[key], folder, folder, 300)
    for i in range(len(data["tiles"])):
        (folder / f"t{i+1}.go").touch(exist_ok=False)
    with (folder / "worker.log").open("xb") as out, (folder / "driver.log").open("xb") as err:
        proc = sp.Popen(args, cwd=folder, stdout=out, stderr=err)
        try:
            until = time.monotonic() + 15
            while not (folder / "t1.go").stat().st_size:
                require(proc.poll() is None and time.monotonic() < until, "worker did not submit")
                time.sleep(.02)
            log = base.invoke("xsim", commands["xsim"], folder, folder, 360)
            proc.wait(timeout=15)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    if board:
        count = len(data["tiles"]) - int(label == "last_hp2")
        proofs = re.findall(r"^J3_EMIO op=9 ep=1 gen=(\d+)", log, re.M)
        if normal_n1:
            require(len(re.findall(r"^N1_IDENTITY pre_write=1 hashes=8 limits=16 disarmed=1 build_id=4a340101 negative_reads=0$", log, re.M)) == 1 and
                    "J3_WINDOW" not in log and "J3_IDENTITY" not in log,
                    "incomplete N1 positive identity trace or unexpected negative check")
        else:
            require(log.count("J3_IDENTITY pre_write=1 hashes=8 limits=16 disarmed=1") == 1 and
                    log.count("J3_WINDOW closed/relative/page/unaligned rejected") == 1,
                    "incomplete J3 identity/window trace")
        require(log.count("J3_EMIO op=8 ep=1 gen=0") == 1 and
                list(map(int, proofs)) == list(range(1, count+1)), "incomplete J3 EMIO proof trace")
    report.update(audit(folder, label, c, data, a.read_bytes(), b.read_bytes(), gold, proc, log))
    final_table = bind_n1(bee, link)[0] if normal_n1 else bind(bee, link)
    require(final_table == table and base.verify_inputs() == verified and
            fixture(label, link, table, c)[4] == info and all(base.sha(ROOT / p) == h for p, h in before.items())
            and base.sha(exe) == report["worker_sha256"] and base.sha(tb) == report["generated_bench_sha256"],
            "unstable simulation inputs")
    report.update(status="PASS", log_sha256={p.name: base.sha(p) for p in sorted(folder.glob("*.log"))})
    base.save(folder / "result.json", report)
    tag = "J4_N1_LINK_OK" if normal_n1 else ("J4_G0_LINK_OK" if g0 else ("J3_LINK_OK" if board else "J2_LINK_OK"))
    print(tag, label, report["worker"], report["output_sha256"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory under build/j2-verify")
    parser.add_argument("--bee", type=Path, default=ROOT.parent / "Bienenstock-J2")
    parser.add_argument("--link", type=Path, default=ROOT.parent / "Bienenstock-J2-Link")
    parser.add_argument("--board-plane", action="store_true", help="J3 PL with simulated PS pins and EMIO")
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument("--g0-sync-guard", action="store_true", help="source-only ID 0x4a340001 with --board-plane")
    profile.add_argument("--normal-n1", action="store_true", help="NORMAL_N1 ID 0x4a340101 with --board-plane")
    parser.add_argument("--cases", choices=LABELS, nargs="+", default=None)
    args = parser.parse_args()
    if args.normal_n1 and not args.board_plane:
        parser.error("--normal-n1 requires --board-plane")
    if args.normal_n1:
        cases = args.cases if args.cases is not None else ["ffn3", "out"]
        if any(label not in ("ffn3", "out") for label in cases):
            parser.error("--normal-n1 permits only ffn3 and out cases")
    else:
        cases = args.cases if args.cases is not None else list(LABELS)
    folder = args.out.resolve()
    require(base.ALLOWED in folder.parents and ROOT in base.ALLOWED.parents and not folder.exists() and
            re.fullmatch(r"[a-zA-Z0-9_./-]+", folder.relative_to(base.ALLOWED).as_posix()), "select a fresh run")
    for label in cases:
        run(args.bee.resolve(), args.link.resolve(), label, folder / label, args.board_plane, args.g0_sync_guard, args.normal_n1)


if __name__ == "__main__":
    main()
