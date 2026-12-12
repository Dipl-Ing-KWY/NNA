"""Read-only W3 hardware handoff checks. No JTAG, MMIO or software deployment."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[2]
# Frozen W0 100 MHz reference from the run-26 RAM preflight, not a boot witness.
PS7_C = "de789ae3b9cdbb49b4f01c5ae413517699a8925f4a757837a6e6d8919d414c48"
CLOCK = "ps7_FCLK_CLK0"
RESET = "accel_reset_peripheral_aresetn"


def require(ok, what):
    if not ok:
        raise ValueError(f"W3 handoff check failed: {what}")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inspect(xsa: Path):
    with zipfile.ZipFile(xsa) as z:
        require(z.testzip() is None and len(z.namelist()) == len(set(z.namelist())), "XSA integrity")
        payload = {n: z.read(n) for n in ("navigator_ps.hwh", "ps7_init.c", "ps7_init.tcl")}
    require(sha(payload["ps7_init.c"]) == PS7_C, "review PS7 initialization change")
    clocks = re.findall(r"^\s*mask_write\s+0xf8000170\s+(\S+)\s+(\S+)",
                        payload["ps7_init.tcl"].decode().lower(), re.M)
    require(clocks == [("0x03f03f30", "0x00300600")] * 3, "PS7 TCL FCLK0 writes")
    subprocess.run([sys.executable, "-B", ROOT / "scripts/verification/check_w0_fsbl_clock.py",
                    "xsa", xsa], check=True, stdout=subprocess.PIPE)
    hw = ET.fromstring(payload["navigator_ps.hwh"])
    require(hw.get("VIVADOVERSION") == "2025.2", "tool version")

    def module(name):
        mod, = (m for m in hw.iter("MODULE") if m.get("INSTANCE") == name)
        return mod

    def params(name):
        return {p.get("NAME"): p.get("VALUE") for p in module(name).iter("PARAMETER")}

    def nets(name):
        return {p.get("NAME"): p.get("SIGNAME") for p in module(name).iter("PORT")}

    def windows(name):
        return sorted((p.get("MASTERBUSINTERFACE"), p.get("SLAVEBUSINTERFACE"),
                       int(p.get("BASEVALUE"), 16), int(p.get("HIGHVALUE"), 16))
                      for p in module(name).iter("MEMRANGE"))

    ps, wires, irq = params("ps7"), nets("ps7"), nets("accel_irq")
    require(float(ps["PCW_ACT_FPGA0_PERIPHERAL_FREQMHZ"]) == 100 and wires["FCLK_CLK0"] == CLOCK,
            "PS7 FCLK0")
    for hp in ("HP0", "HP1", "HP2"):
        require(ps[f"PCW_USE_S_AXI_{hp}"] == "1" and ps[f"PCW_S_AXI_{hp}_DATA_WIDTH"] == "64"
                and wires[f"S_AXI_{hp}_ACLK"] == CLOCK, hp)
    require(irq["In2"] == "External_Ports_joint_irq" and irq["dout"] == wires["IRQ_F2P"]
            and irq["In3"] == "audio_dma_s2mm_introut" and irq["In4"] == "tx_dma_mm2s_introut",
            "PS IRQ wiring")
    gp = windows("ps7")
    require(("M_AXI_GP0", "M6_AXI", 0x43c40000, 0x43c4ffff) in gp and len(gp) == 6 and
            {w[2] for w in gp} == {0x40410000, 0x40420000, 0x43c10000, 0x43c20000,
                                   0x43c30000, 0x43c40000}, "GP0 windows")
    masters = {"hp2_mover": (2, ["MM2S"]), "w0_mover": (0, ["MM2S", "S2MM"]),
               "audio_dma": (1, ["S2MM", "SG"]), "tx_dma": (1, ["MM2S", "SG"])}
    for name, (port, directions) in masters.items():
        expected = sorted(("M_AXI_"+d, f"S_AXI_HP{port}", 0, 0x3fffffff) for d in directions)
        require(windows(name) == expected, name)
    for name in ("hp2_mover", "w0_mover"):
        values = params(name)
        for k, v in {"C_INCLUDE_MM2S": 1, "C_INCLUDE_MM2S_DRE": 0, "C_MM2S_BTT_USED": 23,
                     "C_MM2S_BURST_SIZE": 16, "C_M_AXIS_MM2S_TDATA_WIDTH": 64,
                     "C_M_AXI_MM2S_DATA_WIDTH": 64, "C_M_AXI_MM2S_ADDR_WIDTH": 32,
                     "C_INCLUDE_S2MM": int(name == "w0_mover")}.items():
            require(int(values[k]) == v, (name, k))
        for pin in ("m_axi_mm2s", "m_axis_mm2s_cmdsts"):
            require(nets(name)[pin+"_aclk"] == CLOCK and nets(name)[pin+"_aresetn"] == RESET,
                    (name, pin))
    require(params("hp2_mover")["C_M_AXI_MM2S_ID_WIDTH"] == ps["PCW_S_AXI_HP2_ID_WIDTH"] == "6"
            and params("hp2_mover")["C_M_AXI_MM2S_ARID"] == "0", "HP2 IDs")
    bridge = nets("hp2_axi")
    for prefix in ("", "S00_", "M00_"):
        require(bridge[prefix+"ACLK"] == CLOCK, prefix+"ACLK")
        require(bridge[prefix+"ARESETN"] == (RESET if prefix else "accel_reset_interconnect_aresetn"),
                prefix+"ARESETN")
    return {"xsa_sha256": sha(xsa.read_bytes()), "members": {n: sha(v) for n, v in payload.items()},
            "version": hw.get("VIVADOVERSION"), "clock_mhz_configured": 100,
            "ddr_windows": {m: windows(m) for m in masters}, "gp_windows": gp,
            "scope": "generated platform only", "board_tested": False, "deployable": False}


FILES = ("w3_100mhz.xsa", "navigator_w3_p1.bit", "w3_routed.dcp")
# Read-only, 32-bit cold observations. CTRL (+0x10) is intentionally absent.
COLD = {0x43C40000: 0x4D4A5631, 0x43C40004: 0xF6060003, 0x43C40008: 0xF6064301,
        0x43C4000C: 1, 0x43C40014: 0, 0x43C40018: 0, 0x43C40060: 0x00010000}


def check_cold_capture(text: str):
    """Compare a separately recorded text dump. This cannot attest to its origin."""
    actual = {}
    for line in text.splitlines():
        require(re.fullmatch(r"0x[0-9A-Fa-f]{8}\s+0x[0-9A-Fa-f]{8}", line), "readback format")
        address, value = (int(word, 16) for word in line.split())
        require(address in COLD and address not in actual, f"unexpected/duplicate word {address:#x}")
        require(value == COLD[address], f"readback mismatch at {address:#x}")
        actual[address] = value
    require(actual == COLD, "incomplete cold snapshot")
    return {"words_matched": len(actual), "scope": "provided text only"}


def check_bundle(xsa: Path, manifest: Path):
    """Bind the three co-located files to an independently selected report."""
    receipt = json.loads(manifest.read_bytes())
    require(receipt["profile"] == "NAVIGATOR_W3_P1" and receipt["deployable"] is False
            and receipt["board_tested"] is False and xsa.name == FILES[0], "artifact profile")
    for name in FILES:
        require(sha((xsa.parent / name).read_bytes()) == receipt["files_sha256"][name], name)
    return {"files_matched": list(FILES), "manifest_sha256": sha(manifest.read_bytes())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xsa", type=Path)
    parser.add_argument("--out", type=Path, help="new JSON report path")
    parser.add_argument("--manifest", type=Path, help="trusted report with sibling bit/DCP/XSA hashes")
    parser.add_argument("--cold-readback", type=Path, help="previously recorded 0xADDRESS 0xVALUE pairs")
    args = parser.parse_args()
    result = inspect(args.xsa)
    if args.manifest:
        result["bundle"] = check_bundle(args.xsa, args.manifest)
    if args.cold_readback:
        result["capture"] = check_cold_capture(args.cold_readback.read_text(encoding="ascii"))
    summary = json.dumps(result, indent=2) + "\n"
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="\n") as report:
            report.write(summary)
    print(summary, end="")
