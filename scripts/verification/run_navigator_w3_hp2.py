#!/usr/bin/env python3
"""Compile/run the bounded HP2 Rev.37 reader/DataMover XSim check."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
DIRECT_ERROR_RESULT = ROOT / "build/pd04/ip-test-direct-error"
DIRECT_FLOW_RESULT = ROOT / "build/pd04/ip-test-direct-flow"
BRIDGE_ERROR_RESULT = ROOT / "build/pd04/ip-test-bridge-error"
BRIDGE_FLOW_RESULT = ROOT / "build/pd04/ip-test-bridge-flow"
TB = ROOT / "pl/tb/dataflow/tb_navigator_w3_hp2.sv"
READER = ROOT / "pl/rtl/control/matrix_w0_panel_read.sv"
CRITERIA = ROOT / "pl/tb/dataflow/tb_navigator_w3_hp2.md"
SPEC_W3 = ROOT / "docs/spec/implementation/NAVIGATOR_W3_P1.md"
SPEC_PD = ROOT / "docs/spec/implementation/M8_DUAL_HP_V03.md"
BD_SIM = Path("project/w0.gen/sources_1/bd/navigator_ps/sim/navigator_ps.v")
PC_SIM = Path("project/w0.gen/sources_1/bd/navigator_ps/ip/navigator_ps_hp2_axi_imp_auto_pc_0/sim/navigator_ps_hp2_axi_imp_auto_pc_0.v")
IP_REL = Path("project/w0.gen/sources_1/bd/navigator_ps/ip/navigator_ps_hp2_mover_0/sim/navigator_ps_hp2_mover_0.vhd")
TRACK = [TB, READER, CRITERIA, SPEC_W3, SPEC_PD, Path(__file__).resolve()]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=ROOT / "build/pd04/r03",
                        help="generated output root, defaults to build/pd04/r03")
    parser.add_argument("--out", type=Path, help="fresh result directory under build/pd04/ip-test*/")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--require-rstall", action="store_true",
                       help="apply the original strict criterion requiring an AXI RREADY stall")
    modes.add_argument("--slverr", action="store_true",
                       help="inject one AXI RRESP=SLVERR beat and check DataMover/reader isolation")
    parser.add_argument("--with-bridge", action="store_true",
                        help="insert the generated HP2 AXI4-to-AXI3 protocol converter and BD coupler")
    args = parser.parse_args()
    build = args.build.resolve()
    if args.with_bridge:
        default_result = BRIDGE_ERROR_RESULT if args.slverr else BRIDGE_FLOW_RESULT
    else:
        default_result = DIRECT_ERROR_RESULT if args.slverr else DIRECT_FLOW_RESULT
    result_dir = (args.out or default_result).resolve()
    allowed = (ROOT / "build/pd04").resolve()
    if allowed not in result_dir.parents or not result_dir.name.startswith("ip-test"):
        parser.error("--out must be a directory named ip-test* below build/pd04")
    if result_dir.exists() and any(result_dir.iterdir()):
        parser.error("--out must be a fresh or empty directory")
    ip = build / IP_REL
    if not ip.is_file():
        parser.error(f"generated HP2 IP wrapper missing: {ip}")
    bd_sim = build / BD_SIM
    pc_sim = build / PC_SIM
    if args.with_bridge and (not bd_sim.is_file() or not pc_sim.is_file()):
        parser.error(f"generated HP2 bridge sources missing: {bd_sim} or {pc_sim}")
    out_dir = result_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    tracked = [*TRACK, ip]
    if args.with_bridge:
        tracked += [bd_sim, pc_sim]
    absent = [str(p) for p in tracked if not p.is_file()]
    if absent:
        raise FileNotFoundError("required source missing: " + ", ".join(absent))
    before = {str(p.relative_to(ROOT)): sha(p) for p in tracked}
    out = out_dir.resolve()
    tools = {n: shutil.which(n) for n in ("xvhdl", "xvlog", "xelab", "xsim")}
    if not all(tools.values()):
        raise RuntimeError(f"XSim command missing from PATH: {tools}")
    xvlog_cmd = [tools["xvlog"], "--sv"]
    if args.with_bridge:
        xvlog_cmd += ["--define", "W3_HP2_WITH_BRIDGE", str(bd_sim), str(pc_sim)]
    xvlog_cmd += [str(READER), str(TB)]
    xelab_cmd = [tools["xelab"], "--mt", "2", "--timescale", "1ns/1ps", "-L", "axi_datamover_v5_1_37"]
    if args.with_bridge:
        for library in ("axi_protocol_converter_v2_1_37", "axi_infrastructure_v1_1_0",
                        "axi_data_fifo_v2_1_36", "fifo_generator_v13_2_14",
                        "axi_register_slice_v2_1_36", "xpm", "unisims_ver", "secureip"):
            xelab_cmd += ["-L", library]
    xelab_cmd += ["tb_navigator_w3_hp2", "-s", "hp2_ip_test"]
    xsim_cmd = [tools["xsim"], "hp2_ip_test", "--runall", "--onerror", "quit"]
    if args.require_rstall:
        xsim_cmd += ["--testplusarg", "REQUIRE_RSTALL"]
    elif args.slverr:
        xsim_cmd += ["--testplusarg", "SLVERR"]
    commands = [
        [tools["xvhdl"], "--work", "work", str(ip)],
        xvlog_cmd,
        xelab_cmd,
        xsim_cmd,
    ]
    stages = []
    env = os.environ.copy()
    env["XILINX_VIVADO"] = str(Path(tools["xvlog"]).resolve().parents[1])
    for tool, cmd in zip(("xvhdl", "xvlog", "xelab", "xsim"), commands):
        t0 = time.time()
        p = subprocess.run(cmd, cwd=out, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, errors="replace", timeout=180)
        log = out_dir / f"{tool}.log"
        log.write_text(p.stdout, encoding="utf-8")
        stages.append({"stage": tool, "command": [str(x) for x in cmd],
                       "returncode": p.returncode, "elapsed_s": round(time.time()-t0, 3),
                       "log": log.name})
        if p.returncode:
            break
    trace = (out_dir / "xsim.log").read_text(encoding="utf-8", errors="replace") if (out_dir / "xsim.log").exists() else ""
    after = {str(p.relative_to(ROOT)): sha(p) for p in tracked}
    if args.slverr:
        expected_witness = next((x for x in trace.splitlines() if x.startswith("HP2_IP_SLVERR_PASS ")), "")
        observations_line = next((x for x in trace.splitlines() if x.startswith("HP2_IP_SLVERR_OBS ")), "")
        observations = dict(re.findall(r"(\w+)=([^\s]+)", observations_line))
        case_passed = (bool(expected_witness) and observations.get("slverr_beats") == "1"
                       and observations.get("offline") == "1" and observations.get("cmd") == "1"
                       and observations.get("commit") == "0"
                       and (observations.get("mover_err") == "1" or observations.get("bad_sts") == "1"))
        task = "W3-generated-HP2-DataMover-SLVERR-isolation"
    else:
        expected_witness = next((x for x in trace.splitlines() if x.startswith("HP2_IP_PASS ")), "")
        observations_line = expected_witness
        observations = dict(re.findall(r"(\w+)=([^\s]+)", observations_line))
        case_passed = ("cmd=3 sts=3 payload=520 bytes=4160 ar=34" in expected_witness)
        case_passed = (case_passed and ("window=2000" in trace) and "quiet=" in trace
                       and "last_ar=" in trace and "last_r=" in trace)
        task = "W3-generated-HP2-DataMover-SF-flow-control-observation"
    passed = (case_passed and "$finish called" in trace and "Fatal:" not in trace and "ERROR:" not in trace
              and (out_dir / "xsim.log").is_file() and any(s["stage"] == "xsim" for s in stages)
              and before == after)
    result = {"task": task,
              "status": "PASS" if passed and all(s["returncode"] == 0 for s in stages) else "FAIL",
              "commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                                        text=True, check=True).stdout.strip(),
              "build": str(build), "criteria": str(CRITERIA.relative_to(ROOT)),
              "require_rstall": args.require_rstall,
              "slverr": args.slverr,
              "with_bridge": args.with_bridge,
              "rready_backpressure_claim": "required" if args.require_rstall else "not claimed; report observed count",
              "source_sha256_before": before,
              "source_sha256_after": after, "source_stable": before == after,
              "commands": commands, "stages": stages,
              "observations": observations,
              "witness": expected_witness or None,
              "scope": "generated Rev.37 IP simulation only; not physical HP2/DDR/clock or deployable evidence"}
    (out_dir / "result.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "out": str(out_dir), "witness": result["witness"]}, indent=2))
    if result["status"] != "PASS":
        raise RuntimeError(f"simulation failed; inspect {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
