"""Report ARM epoch-zero rejection without choosing a new cross-domain error order."""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/verification"))
import run_mai_j2_fenced as sim

base = sim.base


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    folder = args.out.resolve()
    base.require(ROOT in base.ALLOWED.parents and base.ALLOWED in folder.parents and not folder.exists(),
                 "choose a fresh build/j2-verify path")
    pins, src = base.verify_inputs(), sim.snapshot()
    constants = json.loads((base.CONTRACT / "schema.json").read_bytes())["constants"]
    folder.mkdir(parents=True)
    prefix = (ROOT / sim.EDGE).read_text(encoding="utf-8").split("    task automatic launch;")[0]
    tag = "mai_j2_fenced_top dut (.*);"
    base.require(prefix.count(tag) == 1, "edge fixture drift")
    results = {}
    for mode in ("legacy", "guard"):
        tb = prefix
        if mode == "legacy":
            tb = tb.replace(tag, "mai_j2_top dut (.*); assign online=0; assign isolated=0;")
        tb += """
    initial begin
        tag=0;
        tick();
        cold();
        CHECK_ADMISSION
        check(MAI_REG_STATE,MAI_STATE_DISARMED);
        submit_arm(0,fence_floor);
        s_axi_araddr=MAI_REG_CONTROL_RC;
        s_axi_arvalid=1;
        while (!s_axi_arready) tick();
        tick();
        s_axi_arvalid=0;
        if (!s_axi_rvalid || s_axi_rresp!==0 || s_axi_rdata===0)
            $fatal(1,"zero epoch not rejected cleanly");
        $display("OBSERVED_ZERO_RC %0d",s_axi_rdata);
        tick();
        check(MAI_REG_STATE,MAI_STATE_DISARMED);
        check(MAI_REG_DIRTY,0);
        check(MAI_REG_HWM_LO,0);
        check(MAI_REG_HWM_HI,0);
        check(MAI_REG_T_VALID,0);
        if (irq || vis_req || m_hp0_arvalid || m_hp2_arvalid || m_hp0_awvalid || m_hp0_wvalid)
            $fatal(1,"unexpected side effect");
        submit_arm(fence_epoch,fence_floor);
        check(MAI_REG_CONTROL_RC,MAI_ERR_OK);
        check(MAI_REG_STATE,MAI_STATE_READY);
        $display("ARM_REJECTION_SAFE");
        $finish;
    end
endmodule
""".replace("CHECK_ADMISSION", "admit();" if mode == "guard" else "")
        bench = folder / (mode + ".sv")
        bench.write_text(tb, encoding="utf-8", newline="\n")
        base.invoke(mode + "-compile", [shutil.which("iverilog"), "-g2012", "-s", "tb_mai_j2_fence_edges",
                    "-o", mode + ".vvp", *[str(ROOT / name) for name in sim.RTL], str(bench)], folder, folder, 120)
        out = base.invoke(mode, [shutil.which("vvp"), "-n", mode + ".vvp"], folder, folder, 120)
        rc, = [int(x.split()[1]) for x in out.splitlines() if x.startswith("OBSERVED_ZERO_RC ")]
        base.require(rc != 0 and out.count("ARM_REJECTION_SAFE") == 1 and "$finish called" in out,
                     "missing rejection witness")
        results[mode] = dict(rc=rc, label=next(k for k, v in constants.items() if k.startswith("ERR_") and v == rc),
                             log=base.sha(folder / (mode+"-console.log")), test=base.sha(bench))
    base.require(base.verify_inputs() == pins and sim.snapshot() == src, "unstable source")
    print(json.dumps(results, sort_keys=True))
    base.save(folder / "result.json", dict(results=results, source_sha256=src, deployable=False,
                                          scope="observation only, no priority decision"))


if __name__ == "__main__":
    main()
