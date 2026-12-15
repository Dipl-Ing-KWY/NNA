#!/usr/bin/env python3
"""Call the unchanged N2 wire C against one N1 RTL instance through XSim.

Only the BFM has a simulated DDR witness. No hardware provider, GIC, CPU
cache, BSP, operating system or user ABI is exercised by this entry point.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import describe_mai_n2 as hw
import run_mai_j2_link as link

ROOT, b, need = link.ROOT, link.base, link.require
BASE = ROOT / "build/j2-verify"
BEE = ROOT.parent / "Bienenstock-J4-N2"
LINK = ROOT.parent / "Bienenstock-J2-Link"
DEP = "reports/J4/20261215-platform/linux-dependencies.json"
N2 = "reports/J4/20261215-platform/hardware-contract.json"
C = "pl/tb/integration/mai_n2_wire_host.c"
SV = "pl/tb/integration/mai_n2_wire.svh"
HANDSHAKE = "5dbfb7445087f05d02e9da8c99cbb8b560b7c26dab49b2476ec00f56aff77188"
WFILES = ["ports/zynq/mai2_n2/n2_wire.c", "ports/zynq/mai2_n2/n2_wire.h",
          "ports/zynq/mai2/linux/bee_matrix2_core.h"]
RTL = link.sim.RTL + link.J3_RTL
SUFFIXES = ["command", "a.mem", "b.mem"]
PHASES = range(1, 7)


def snapshot():
    link.bind_n1(BEE, LINK)
    b.verify_inputs()
    c = json.loads(link.read(ROOT/N2, HANDSHAKE))
    need(hw.describe() == c, "N1 sources or hardware drift")
    d = json.loads((BEE/DEP).read_bytes())
    need(d["hardware_contract_sha256"] == HANDSHAKE and
         all(c[k] == d[k] for k in ("paired_manifest_sha256", "schema_sha256", "candidate_build_id")) and
         d["status"] == "HOLD" and not d["production_build_allowlist"] and d["deployable"] is False,
         "unexpected Bee dependency declaration")
    files = [*RTL, C, SV, N2, link.sim.TB, link.TRACE, link.J3_DRIVER, link.SELF,
             "contracts/mai_v2_j13/generated/mai_v2.h", Path(__file__).relative_to(ROOT).as_posix()]
    return {"nna": {p: b.sha(ROOT/p) for p in files},
            "bee": {p: b.sha(BEE/p) for p in [*WFILES, DEP]}, "build_id": c["candidate_build_id"]}


def bench(folder):
    # Reuse HP protocol agents, N1 plane and bus tasks only. No driver from
    # either N1 or the API session may supply MMIO values to this experiment.
    path = link.bench(BEE, folder, board=True, normal_n1=True)
    full = path.read_text(encoding="utf-8")
    top = full[:full.index("  task automatic emio_send(")]
    top += full[full.index("  task automatic axil_write("):full.index("  task automatic write_desc(")]
    top += full[full.index("// Simulation-only adapter instrumentation."):full.index("// Appended to the pinned")]
    sink = "if (!wr_pending_b && aw_eff && w_eff) begin"
    need(top.count(sink) == 1 and top.count("integer wr_seen") == 1, "DDR BFM drift")
    top = top.replace("integer wr_seen", "integer committed=0;\n  integer wr_seen")
    top = top.replace(sink, sink + "\n        committed<=committed+1;")
    top += (ROOT/SV).read_text(encoding="utf-8")
    need(top.count("mai_j3_plane #(.NORMAL_N1(1'b1)) dut") == 1 and
         "emio_proof" not in top and "task automatic submit" not in top and
         "task automatic drive_tile" not in top and "force " not in top and
         "bad_shape" not in top and "STALE_TAG" not in top and
         len(re.findall(r"\bfault_mode\s*=(?![=])", top)) == 1 and "fault_mode=0" in top,
         "unexpected alternate transport/injection in bench")
    path.write_text(top, encoding="utf-8", newline="\n")
    addresses = dict(re.findall(r"([ABC])_BASE=32'h([0-9a-fA-F]+)", top))
    need(len(addresses) == 3, "missing DMA model bases")
    return path, addresses


def build(folder, pins):
    tb, addresses = bench(folder)
    tools = {t: shutil.which(t) for t in ("xvlog", "xelab", "xsim")}
    need(all(tools.values()), "XSim missing")
    # Keep the C snapshot byte-identical across compiler invocations.
    for p in WFILES:
        target = folder / "source" / p
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(link.read(BEE/p, pins["bee"][p]))
    wire = folder/"source"/WFILES[0]
    out = folder/"wire.exe"
    arm = Path(sp.check_output([link.CROSS, "-print-sysroot"], text=True).strip())
    errno_header = arm/"usr/include/asm-generic/errno.h"
    stale, = re.findall(r"(?m)^#define\s+ESTALE\s+(\d+)\b", errno_header.read_text())
    include = ROOT/"contracts/mai_v2_j13/generated"
    cmd = {
        "linux_syntax": [link.CROSS, "-std=c11", "-Wall", "-Wextra", "-Werror",
                         "-fsyntax-only", "-I", include, wire],
        "host_build": [link.HOST, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                       "-I", include, "-I", wire.parent, "-DESTALE="+stale,
                       "-DPAIRED_BUILD_ID="+pins["build_id"],
                       *["-DTEST_"+k+"=0x"+v for k, v in addresses.items()],
                       ROOT/C, wire, "-o", out],
        "xvlog": [tools["xvlog"], "--sv", *[ROOT/r for r in RTL], tb],
        "xelab": [tools["xelab"], "--mt", "2", "--timescale", "1ns/1ps",
                  "--override_timeunit", "--override_timeprecision", "tb_mai_j2_fenced", "-s", "wire"],
        "xsim": [tools["xsim"], "wire", "--runall", "--onerror", "quit"],
        "host": [out]
    }
    cmd = {k: list(map(str,v)) for k,v in cmd.items()}
    b.save(folder/"inputs.json", dict(sources=pins, generated_tb_sha256=b.sha(tb),
           commands=cmd, linux_errno_sha256=b.sha(errno_header), simulated_iova=addresses,
           deployable=False, board_tested=False))
    for k in ("linux_syntax", "host_build", "xvlog", "xelab"):
        b.invoke(k, cmd[k], folder, folder, 300)
    return cmd


def program(folder, cmd):
    with (folder/"wire.log").open("xb") as log:
        proc = sp.Popen(cmd["host"], cwd=folder, stdout=log, stderr=sp.STDOUT)
        try:
            until = time.monotonic()+15
            while not (folder/"q1.req").is_file():
                need(proc.poll() is None and time.monotonic()<until, "wire host did not start")
                time.sleep(.02)
            output = b.invoke("xsim", cmd["xsim"], folder, folder, 420)
            need(proc.wait(timeout=10)==0, "C wire rejection, see wire.log")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    return output


def audit(folder, matrix, console):
    host = (folder/"wire.log").read_text(encoding="ascii")
    need(host.count("N2_WIRE_C_OK")==1 and "$finish called" in console and
         not re.search(r"(?im)^\s*(fatal|error):",console), "incomplete simulation")
    (requests,) = re.findall(r"(?m)^N2_WIRE_SV_OK requests=(\d+) submits=6 starts=6 irqs=6 acks=6$",console)
    tx = [row.split() for row in host.splitlines() if row.startswith("TX ")]
    need([int(t[1]) for t in tx]==list(range(1,int(requests)+1)), "wire sequence")
    rows = [list(map(int,l.split()[1:])) for l in host.splitlines() if l.startswith("WIRE ")]
    need(len(rows)==6 and console.count("N2_DDR tile=")==6, "missing stages")
    fields = "tile epoch generation rd0_bytes rd2_bytes wr_bytes rd0_issued rd0_retired rd2_issued rd2_retired wr_issued wr_retired proof".split()
    out = []
    for i, raw in enumerate(rows,1):
        row = dict(zip(fields,raw,strict=True))
        need(raw[:3]==[i,0x100000001,0xfffffffd+i], "tag or carry lost")
        blob = lambda p: bytes.fromhex((p/f"t{i}.c.mem").read_text(encoding="ascii"))
        data = blob(folder)
        need(len(data)==row["wr_bytes"] and data==blob(matrix), "API/wire DDR mismatch")
        row["C_padded_sha256"]=hashlib.sha256(data).hexdigest()
        out.append(row)
    result = dict(status="PASS_WIRE_XSIM_ONLY", deployable=False, board_tested=False,
                  ready_for_live_mmio=False, requests=len(tx), tiles=out,
                  reads=sum(t[3]=="1" for t in tx), writes=sum(t[3]=="2" for t in tx),
                  emio_transfers=sum(t[3]=="3" for t in tx), matrix=matrix.as_posix(),
                  pins={p:b.sha(folder/p) for p in ["inputs.json","wire.log","xsim-console.log","link.sv","wire.exe"]},
                  omitted=["Linux provider and barriers", "boot", "PS7 GP0", "GIC + cache", "physical DDR witness",
                           "independent clocks/reset", "E1 handoff", "application fallback"],
                  timing="File handshake delays are not performance evidence")
    b.save(folder/"result.json",result)
    print("N2_WIRE_XSIM_PASS requests=%s tiles=6 gen=4294967294..4294967299" % requests)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build-only",action="store_true")
    mode.add_argument("--matrix",type=Path)
    opt = parser.parse_args()
    folder=opt.out.resolve()
    need(folder.parent==BASE.resolve() and not folder.exists(),"new build/j2-verify run required")
    pins=snapshot()
    folder.mkdir(parents=True)
    cmd=build(folder,pins)
    if opt.build_only:
        need(snapshot()==pins,"source drift")
        return
    matrix=opt.matrix.resolve()
    need(matrix.parent==BASE.resolve() and json.loads((matrix/"result.json").read_bytes())["status"]=="PASS",
         "need completed API run")
    paths=[f"t{i}.{s}" for i in PHASES for s in SUFFIXES]
    data={name:b.sha(matrix/name) for name in paths}
    for name in paths:
        (folder/name).write_bytes(link.read(matrix/name,data[name]))
    b.save(folder/"transport.json",data)
    need(snapshot()==pins,"source drift before simulation")
    console=program(folder,cmd)
    need(snapshot()==pins and all(b.sha(matrix/n)==v==b.sha(folder/n) for n,v in data.items()),
         "source drift or changed transport")
    audit(folder,matrix,console)


if __name__=="__main__":
    main()
