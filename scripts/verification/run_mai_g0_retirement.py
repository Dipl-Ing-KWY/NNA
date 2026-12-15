"""Pin-only missing-response scenarios. Reuse J2 helpers and the G0 EMIO sender."""
from pathlib import Path
import argparse
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_mai_j2_link as link

base, root = link.base, link.ROOT
edge = root/link.sim.EDGE
boundary = root/"pl/tb/integration/tb_mai_g0_boundary.sv"
gaps = root/"pl/tb/integration/mai_g0_retirement.svh"
rtl = [root/n for n in link.sim.RTL + link.J3_RTL]


def bench(guard):
    fixture = edge.read_text(encoding="utf-8")
    top = fixture[:fixture.index("    task automatic admit;")]
    helpers = fixture[fixture.index("    task automatic launch;"):fixture.index("    task automatic trapped(")]
    sender = boundary.read_text(encoding="utf-8")
    sender = sender[sender.index("  task automatic send_word"):sender.index("  task automatic read_gp")]
    init = fixture[fixture.index("    initial begin\n        tag = 0;"):fixture.index("        hp2_up = 0; fence_valid = 1;")]
    top = top.replace("mai_j2_fenced_top dut (.*);", """
    localparam bit GUARD = %d;
    logic [63:0] gpio_o=0, gpio_t=64'hffffffff_00000000;
    wire [63:0] gpio_i;
    mai_j3_plane #(.G0_SYNC_GUARD(GUARD)) dut (.*);""" % guard)
    top = top.replace("tag = tag + 1;", "tag = tag + 1; gpio_o = 0;")
    for chan in ["aw", "ar"]:
        old = f"s_axi_{chan}addr = addr;"
        base.require(top.count(old) == 1, "MMIO driver changed")
        top = top.replace(old, f"s_axi_{chan}addr = 32'h43c0_0000 + addr;")
    top = top.replace("task automatic tick;", "task automatic tick(input integer n=1);").replace(
        "begin @(negedge clk); end", "begin repeat(n) @(negedge clk); end")
    return top + sender + helpers + gaps.read_text(encoding="utf-8") + init + """
        gaps();
        $finish;
    end
endmodule
`default_nettype wire
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    dest = args.out.resolve()
    base.require(root/"build/g0-retirement" in dest.parents and not dest.exists(), "fresh build/g0-retirement run")
    inputs = [*rtl, edge, boundary, gaps, Path(__file__)]
    pins = base.verify_inputs()
    before = {str(f): base.sha(f) for f in inputs}
    iv, vvp = shutil.which("iverilog"), shutil.which("vvp")
    base.require(iv and vvp, "Icarus required")
    for guard in (0, 1):
        run = dest/f"guard{guard}"
        run.mkdir(parents=True)
        for key in "abc":
            buf = (base.CONTRACT/f"golden/min/t000/{key}.bin").read_bytes()
            (run/f"min_t000_{key}.mem").write_bytes(b"".join(b"%02x\n" % b for b in buf))
        tb = run/"fixture.sv"
        tb.write_text(bench(guard), encoding="utf-8", newline="\n")
        commands = {"iverilog": [iv, "-g2012", "-s", "tb_mai_j2_fence_edges", "-o", "gaps.vvp", *map(str,rtl), str(tb)],
                    "vvp": [vvp, "-n", "gaps.vvp"]}
        for k, cmd in commands.items():
            text = base.invoke(k, cmd, run, run, 120)
        rows = [s for s in text.splitlines() if s.startswith("G0_")]
        print(*rows, sep="\n")
        base.require([s.split()[1] for s in rows[:3]] == ["HP2_RLAST", "HP0_B", "WITNESS"] and
                     rows[3:] == [f"G0_GAPS_OBSERVED guard={guard} gate=HOLD"], "missing observations")
        base.require(pins == base.verify_inputs() and before == {str(f): base.sha(f) for f in inputs}, "source drift")
        base.save(run/"result.json", dict(guard=guard, source_sha256=before, commands=commands, gate="HOLD",
                  observations=rows, logs={p.name: base.sha(p) for p in run.glob("*.log")},
                  bench_sha256=base.sha(tb), deployable=False, board_tested=False))


if __name__ == "__main__":
    main()
