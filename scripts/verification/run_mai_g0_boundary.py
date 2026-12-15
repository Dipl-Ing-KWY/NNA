"""J4 gate 0: offline simulation with the matched r03 reset/GP0 generated wrappers."""
import argparse
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_mai_j2_link as link

base, root = link.base, link.ROOT
bd = root.parent/"NNA-J3/build/q/build/j3/r03/p/j3.gen/sources_1/bd/j3_ps/ip"
reset = bd/"j3_ps_ps_reset_0/synth/j3_ps_ps_reset_0.vhd"
gp = bd/"j3_ps_gp0_to_mai_0/synth/j3_ps_gp0_to_mai_0.v"
glbl = Path("D:/vivado/2025.2/Vivado/data/verilog/src/glbl.v")
tb = root/"pl/tb/integration/tb_mai_g0_boundary.sv"
rtl = [root/name for name in link.sim.RTL + link.J3_RTL]
sim_root = root/"build/g0-boundary"


def snapshot():
    return {str(p): base.sha(p) for p in [*rtl, Path(__file__), tb, reset, gp, glbl,
            root/"scripts/build/mai_j3_bd.tcl", root/"pl/rtl/integration/navigator_mai_j3.sv"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory in build/g0-boundary")
    args = parser.parse_args()
    dest = args.out.resolve()
    base.require(sim_root in dest.parents and not dest.exists(), "select new build/g0-boundary subdirectory")
    pins, before = base.verify_inputs(), snapshot()
    base.require(before[str(reset)] == "2c71b4d652f0c955e9e0bbb9f526c69be04fdf200f6336f3ef3fa9fdd623524d"
                 and before[str(gp)] == "a25606ebcd4308f22ea4c2ca1e68314fae4ffcd36394b60a137e54e547578114",
                 "generated J3 IP mismatch")
    tools = {name: shutil.which(name) for name in ["xvhdl", "xvlog", "xelab", "xsim"]}
    base.require(all(tools.values()), "standalone XSim required")
    for guard in (0, 1):
        run = dest/f"guard{guard}"
        run.mkdir(parents=True)
        cmds = [
            [tools["xvhdl"], str(reset)],
            [tools["xvlog"], "--sv", *map(str, rtl), str(gp), str(tb), str(glbl)],
            [tools["xelab"], "-L", "axi_protocol_converter_v2_1_37", "-L", "axi_register_slice_v2_1_36",
             "-L", "proc_sys_reset_v5_0_17", "-L", "xpm", "-L", "unisim", "-L", "unisims_ver",
             "-L", "axi_infrastructure_v1_1_0", "-L", "secureip", "-mt", "2", "-timescale", "1ns/1ps", f"g0_mode{guard}", "glbl", "-s", "g0"],
            [tools["xsim"], "g0", "-runall", "-onerror", "quit"],
        ]
        note = dict(guard=guard, commands=cmds, source_sha256=before, deployable=False, board_tested=False,
                    scope="XSim behavioral only. PS pins emulated, no DMA, physical clock and caches absent.")
        base.save(run/"input.json", note)
        for key, command in zip(tools, cmds):
            base.invoke(key, command, run, run, 300)
        trace = (run/"xsim.log").read_text(encoding="utf-8", errors="replace")
        rows = [r for r in trace.splitlines() if r.startswith("G0_")]
        print(*rows, sep="\n")
        base.require(len(rows) == 11 and rows[-1] ==
                     f"G0_BOUNDARY_OBSERVED guard={guard} reads=3 physical_proof=0 gate=HOLD"
                     and "Fatal:" not in trace and "ERROR:" not in trace, "incomplete boundary observations")
        base.require(snapshot() == before and base.verify_inputs() == pins, "input changed")
        base.save(run/"result.json", dict(note, observations=rows, gate="HOLD",
                  logs={p.name: base.sha(p) for p in run.glob("*.log")}))


if __name__ == "__main__":
    main()
