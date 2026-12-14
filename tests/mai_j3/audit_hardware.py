#!/usr/bin/env python3
"""Read-only XSA/HWH and final report auditor for MAI J3.

This utility never extracts to disk. Its only output is an audit.json below
build/j3-check/ and it always records deployable=false.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
OUT_ROOT = (REPO / "build" / "j3-check").resolve()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def safe_out(path: Path) -> Path:
    out = path.resolve()
    if not out.is_relative_to(OUT_ROOT):
        raise ValueError(f"output must remain below {OUT_ROOT}: {out}")
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"output directory must be empty: {out}")
    out.mkdir(parents=True, exist_ok=True)
    return out


def parse_hwh(data: bytes) -> dict:
    root = ET.fromstring(data)
    sysinfo = root.find("SYSTEMINFO")
    modules = list(root.iter("MODULE"))
    ps = [m for m in modules if m.attrib.get("MODTYPE") == "processing_system7"]
    if len(ps) != 1:
        raise ValueError(f"expected exactly one processing_system7, found {len(ps)}")
    ps = ps[0]
    params = {
        p.attrib.get("NAME"): p.attrib.get("VALUE")
        for p in ps.iter("PARAMETER") if p.attrib.get("NAME")
    }
    busifs = {
        b.attrib.get("NAME"): b
        for b in ps.iter("BUSINTERFACE") if b.attrib.get("NAME")
    }
    memranges = [e.attrib for e in root.iter("MEMRANGE")]
    ports = [e.attrib for e in ps.iter("PORT")]
    # Keep a compact connection index for manually reviewing IRQ and AXI paths.
    connections = [e.attrib for e in root.iter("CONNECTION")]
    module_index = {}
    for module in modules:
        instance = module.attrib.get("INSTANCE")
        if not instance:
            continue
        module_index[instance] = {
            "attrs": module.attrib,
            "params": {p.attrib.get("NAME"): p.attrib.get("VALUE")
                       for p in module.iter("PARAMETER") if p.attrib.get("NAME")},
            "ports": {
                port.attrib.get("NAME"): {
                    **port.attrib,
                    "connections": [c.attrib for c in port.iter("CONNECTION")],
                }
                for port in module.iter("PORT") if port.attrib.get("NAME")
            },
        }
    ext_group = root.find("EXTERNALPORTS")
    external_ports = [
        {**e.attrib, "connections": [c.attrib for c in e.iter("CONNECTION")]}
        for e in (list(ext_group) if ext_group is not None else []) if e.tag == "PORT"
    ]
    return {
        "systeminfo": sysinfo.attrib if sysinfo is not None else {},
        "ps_instance": ps.attrib.get("INSTANCE"),
        "ps_params": params,
        "ps_businterfaces": {
            name: {
                **b.attrib,
                "params": {
                    p.attrib.get("NAME"): p.attrib.get("VALUE")
                    for p in b.iter("PARAMETER") if p.attrib.get("NAME")
                },
            }
            for name, b in busifs.items()
        },
        "ps_ports": ports,
        "memranges": memranges,
        "connections": connections,
        "modules": module_index,
        "external_ports": external_ports,
    }


def require(checks: list[dict], name: str, ok: bool, observed: object, expected: object,
            detail: str = "") -> None:
    checks.append({
        "name": name,
        "status": "PASS" if ok else "FAIL",
        "observed": observed,
        "expected": expected,
        **({"detail": detail} if detail else {}),
    })


def hwh_checks(hw: dict) -> list[dict]:
    checks: list[dict] = []
    info, p, bifs = hw["systeminfo"], hw["ps_params"], hw["ps_businterfaces"]
    part = f"xc{info.get('DEVICE','').replace('7z','7z')}{info.get('PACKAGE','')}-{info.get('SPEEDGRADE','')}"
    # HWH SYSTEMINFO spells DEVICE=7z020, PACKAGE=clg400, SPEEDGRADE=-2.
    part = f"xc{info.get('DEVICE','')}{info.get('PACKAGE','')}{info.get('SPEEDGRADE','')}"
    require(checks, "part", part == "xc7z020clg400-2", part, "xc7z020clg400-2")

    # Capacities are config intent; physical DIMM topology must be source-linked separately.
    ddr = {
        "device_capacity": p.get("PCW_UIPARAM_DDR_DEVICE_CAPACITY"),
        "dram_width": p.get("PCW_UIPARAM_DDR_DRAM_WIDTH"),
        "ps_dq_width": p.get("PCW_DQ_WIDTH"),
        "base": p.get("PCW_DDR_RAM_BASEADDR"),
        "high": p.get("PCW_DDR_RAM_HIGHADDR"),
    }
    ddr_ok = (ddr["device_capacity"] == "4096 MBits" and ddr["dram_width"] == "16 Bits"
              and ddr["ps_dq_width"] == "32" and ddr["high"] == "0x3FFFFFFF")
    require(checks, "ddr_config_1GiB_board_topology", ddr_ok, ddr,
            "2 x 4-Gbit x16 devices, 32-bit bus, upper address 0x3fffffff",
            "HWH config alone is not physical board proof")
    fclk = {k: p.get(k) for k in ("PCW_CLK0_FREQ", "PCW_ACT_FPGA0_PERIPHERAL_FREQMHZ")}
    fclk_ok = fclk["PCW_CLK0_FREQ"] == "100000000" and fclk["PCW_ACT_FPGA0_PERIPHERAL_FREQMHZ"] == "100.000000"
    require(checks, "fclk0_100MHz_config", fclk_ok, fclk, "100 MHz configuration",
            "not a board measurement or routed timing result")
    for label, enable, pin_key, pin_value in (
        ("uart0", "PCW_UART0_PERIPHERAL_ENABLE", "PCW_UART0_UART0_IO", "MIO 14 .. 15"),
        ("sd0", "PCW_SD0_PERIPHERAL_ENABLE", "PCW_SD0_SD0_IO", "MIO 40 .. 45"),
    ):
        observed = {enable: p.get(enable), pin_key: p.get(pin_key)}
        require(checks, label, p.get(enable) == "1" and p.get(pin_key) == pin_value,
                observed, {enable: "1", pin_key: pin_value})
    cd = {"PCW_SD0_GRP_CD_ENABLE": p.get("PCW_SD0_GRP_CD_ENABLE"),
          "PCW_SD0_GRP_CD_IO": p.get("PCW_SD0_GRP_CD_IO")}
    require(checks, "sd0_card_detect", cd["PCW_SD0_GRP_CD_ENABLE"] == "1" and cd["PCW_SD0_GRP_CD_IO"] == "MIO 10",
            cd, {"PCW_SD0_GRP_CD_ENABLE": "1", "PCW_SD0_GRP_CD_IO": "MIO 10"})

    gp = bifs.get("M_AXI_GP0", {})
    gp_params = gp.get("params", {})
    gp_ok = (p.get("PCW_USE_M_AXI_GP0") == "1" and gp.get("DATAWIDTH") == "32"
             and gp_params.get("PROTOCOL") == "AXI3")
    require(checks, "gp0", gp_ok, {"enabled": p.get("PCW_USE_M_AXI_GP0"),
                                    "bus": gp}, "enabled PS M_AXI_GP0 control master")
    mmio = [m for m in hw["memranges"]
            if m.get("BASEVALUE", "").lower() == "0x43c00000"]
    mmio_ok = (len(mmio) == 1 and mmio[0].get("HIGHVALUE", "").lower() == "0x43c00fff"
               and mmio[0].get("MASTERBUSINTERFACE") == "M_AXI_GP0")
    require(checks, "mai_mmio_window", mmio_ok, mmio,
            "exactly 0x43c00000..0x43c00fff via M_AXI_GP0")

    for hp in ("HP0", "HP2"):
        bus_name = f"S_AXI_{hp}"
        b = bifs.get(bus_name, {})
        bp = b.get("params", {})
        enable = p.get(f"PCW_USE_S_AXI_{hp}")
        ok = (enable == "1" and b.get("DATAWIDTH") == "64"
              and bp.get("DATA_WIDTH") == "64" and bp.get("PROTOCOL") == "AXI3")
        require(checks, hp.lower(), ok,
                {"enabled": enable, "bus": b}, "enabled 64-bit AXI3 PS port")

    irq_en = p.get("PCW_USE_FABRIC_INTERRUPT") == "1"
    irq_port = next((x for x in hw["ps_ports"] if x.get("NAME") == "IRQ_F2P"), {})
    irq_connected = any(c.get("INSTANCE") == hw["ps_instance"] and c.get("PORT") == "IRQ_F2P"
                         for c in hw["connections"])
    irq_width = int(irq_port.get("LEFT", "-1")) - int(irq_port.get("RIGHT", "0")) + 1 if irq_port else 0
    mods = hw["modules"]
    concat = mods.get("irqvec", {})
    in0 = concat.get("ports", {}).get("In0", {})
    in1 = concat.get("ports", {}).get("In1", {})
    in2 = concat.get("ports", {}).get("In2", {})
    dout = concat.get("ports", {}).get("dout", {})
    irqzero = mods.get("irqzero", {})
    ext_joint = next((x for x in hw["external_ports"] if x.get("NAME") == "joint_irq"), {})
    level_high = "LEVEL_HIGH" in irq_port.get("SENSITIVITY", "")
    try:
        irqzero_value = int(irqzero.get("params", {}).get("CONST_VAL", "-1"), 0)
    except ValueError:
        irqzero_value = -1
    irq_route_ok = (
        concat.get("attrs", {}).get("MODTYPE") == "xlconcat"
        and concat.get("params", {}).get("NUM_PORTS") == "3"
        and concat.get("params", {}).get("dout_width") == "3"
        and in0.get("connections") == [{"INSTANCE": "irqzero", "PORT": "dout"}]
        and in1.get("connections") == [{"INSTANCE": "irqzero", "PORT": "dout"}]
        and in2.get("connections") == [{"INSTANCE": "External_Ports", "PORT": "joint_irq"}]
        and dout.get("connections") == [{"INSTANCE": "ps7", "PORT": "IRQ_F2P"}]
        and irqzero.get("attrs", {}).get("MODTYPE") == "xlconstant"
        and irqzero_value == 0
        and ext_joint.get("DIR") == "I"
        and "LEVEL_HIGH" in ext_joint.get("SENSITIVITY", "")
        and ext_joint.get("connections") == [{"INSTANCE": "irqvec", "PORT": "In2"}]
    )
    require(checks, "irq_f2p_bit2", irq_en and irq_connected and irq_width == 3 and level_high and irq_route_ok,
            {"enabled": irq_en, "connected": irq_connected, "port": irq_port, "width": irq_width,
             "level_high": level_high, "irqvec": concat, "irqzero": irqzero,
             "joint_irq": ext_joint},
            "joint_irq -> irqvec.In2 -> dout[2] -> IRQ_F2P[2], lower bits tied low, LEVEL_HIGH; SPI 31 / INTID 63")

    return checks


def report_metrics(path: Path, kind: str) -> dict:
    txt = path.read_text(errors="replace")
    result = {"path": str(path), "sha256": sha256(path)}
    if kind == "timing":
        # Vivado timing summary has 12 columns; indexes 1/2/5/6 are WNS/TNS/WHS/THS.
        # Use the first data row after the exact header, never nearby endpoint counts.
        lines = txt.splitlines()
        hdr = next((i for i, line in enumerate(lines)
                    if "WNS(ns)" in line and "WHS(ns)" in line and "THS(ns)" in line
                    and "TNS Failing Endpoints" in line), None)
        cols = None
        if hdr is not None:
            for line in lines[hdr + 1:hdr + 6]:
                fields = line.split()
                if len(fields) == 12 and re.fullmatch(r"[-+]?\d+(?:\.\d+)?", fields[0]):
                    try:
                        # Header/data order: WNS,TNS,fail,total,WHS,THS,fail,total,WPWS,TPWS,fail,total.
                        cols = {"WNS": float(fields[0]), "TNS": float(fields[1]),
                                "WHS": float(fields[4]), "THS": float(fields[5])}
                    except ValueError:
                        pass
                    if cols is not None:
                        break
        result["metrics_ns"] = cols or {}
        result["status"] = "PASS" if cols and cols["WNS"] >= 0 and cols["WHS"] >= 0 else "FAIL"
        result["unconstrained_clock_mentions"] = [line.strip() for line in lines
                                                     if "unconstrained" in line.lower()][:10]
    else:
        found = {}
        for line in txt.splitlines():
            fields = line.split("|")
            if len(fields) >= 6:
                label = fields[1].strip().rstrip("*")
                if label in ("Slice LUTs", "Slice Registers", "Block RAM Tile", "DSPs"):
                    found[label] = line.strip()
        result["resource_lines"] = found
        result["status"] = "PASS" if {"Slice LUTs", "Slice Registers", "Block RAM Tile", "DSPs"}.issubset(found) else "FAIL"
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--xsa", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--bit", type=Path)
    ap.add_argument("--timing-report", type=Path)
    ap.add_argument("--util-report", type=Path)
    ap.add_argument("--manifest", type=Path, help="SHA-256/version manifest from same implementation run")
    args = ap.parse_args()
    try:
        out = safe_out(args.out)
        xsa = args.xsa.resolve(strict=True)
        record: dict = {
            "deployable": False,
            "mode": "raw-xsa" if not args.bit else "final-paired-candidate",
            "inputs": {"xsa": {"path": str(xsa), "sha256": sha256(xsa)}},
            "checks": [],
            "unverified": ["physical board revision", "measured FCLK0", "real DDR/cache visibility", "IRQ on silicon", "safe reset/CDC"],
        }
        with zipfile.ZipFile(xsa) as z:
            bad = z.testzip()
            hwhs = [n for n in z.namelist() if n.lower().endswith(".hwh")]
            require(record["checks"], "xsa_zip_integrity", bad is None, bad, None)
            require(record["checks"], "unique_hwh", len(hwhs) == 1, hwhs, "one .hwh")
            if bad or len(hwhs) != 1:
                raise ValueError("XSA must be an intact ZIP with exactly one HWH")
            hw = parse_hwh(z.read(hwhs[0]))
        record["hwh_member"] = hwhs[0]
        record["checks"].extend(hwh_checks(hw))
        record["hwh_summary"] = {
            "systeminfo": hw["systeminfo"],
            "ps_instance": hw["ps_instance"],
            "gp0": hw["ps_businterfaces"].get("M_AXI_GP0"),
            "hp0": hw["ps_businterfaces"].get("S_AXI_HP0"),
            "hp2": hw["ps_businterfaces"].get("S_AXI_HP2"),
            "mmio_matches": [m for m in hw["memranges"] if m.get("BASEVALUE", "").lower() == "0x43c00000"],
        }
        embedded_bits = []
        with zipfile.ZipFile(xsa) as z:
            embedded_bits = [n for n in z.namelist() if n.lower().endswith(".bit")]
            record["embedded_bitstreams"] = [{"member": n, "sha256": hashlib.sha256(z.read(n)).hexdigest()} for n in embedded_bits]
        if args.bit:
            bit = args.bit.resolve(strict=True)
            record["inputs"]["bit"] = {"path": str(bit), "sha256": sha256(bit)}
            bitsha = sha256(bit)
            match = any(item["sha256"] == bitsha for item in record["embedded_bitstreams"])
            require(record["checks"], "bit_paired_in_xsa", match, bitsha,
                    "bitstream bytes also embedded in the supplied XSA")
        if args.manifest:
            mp = args.manifest.resolve(strict=True)
            manifest = json.loads(mp.read_text(encoding="utf-8"))
            record["manifest"] = {"path": str(mp), "sha256": sha256(mp), "content": manifest}
            # Final pairing manifest names inputs by basename and SHA-256.
            bound = manifest.get("sha256", {})
            expected_pairs = {
                "navigator_mai_j3.xsa": sha256(xsa),
                "navigator_mai_j3.bit": sha256(args.bit.resolve()) if args.bit else None,
                "routed_timing.rpt": sha256(args.timing_report.resolve()) if args.timing_report else None,
                "routed_utilization.rpt": sha256(args.util_report.resolve()) if args.util_report else None,
            }
            for key, digest in expected_pairs.items():
                if digest is None:
                    continue
                require(record["checks"], f"manifest_binds_{key}", bound.get(key) == digest,
                        bound.get(key), digest)
        if args.timing_report:
            record["timing_report"] = report_metrics(args.timing_report.resolve(strict=True), "timing")
            require(record["checks"], "timing_nonnegative", record["timing_report"]["status"] == "PASS",
                    record["timing_report"].get("metrics_ns"), "WNS >= 0 and WHS >= 0")
        if args.util_report:
            record["util_report"] = report_metrics(args.util_report.resolve(strict=True), "util")
            require(record["checks"], "resource_report_present", record["util_report"]["status"] == "PASS",
                    record["util_report"].get("resource_lines"), "LUT, FF, BRAM/DSP resource evidence")
        final_inputs = all((args.bit, args.timing_report, args.util_report, args.manifest))
        if not final_inputs:
            record["checks"].append({"name": "final_pairing_inputs", "status": "UNVERIFIED",
                                     "expected": "bit + timing report + utilization report + manifest"})
        failures = [c for c in record["checks"] if c["status"] == "FAIL"]
        if failures:
            record["status"] = "FAIL"
        elif not final_inputs:
            record["status"] = "RAW_PASS_FINAL_UNVERIFIED"
        else:
            record["status"] = "PASS"
        record["scope"] = "static XSA/HWH parsing and report binding only; no synthesis, implementation or device access"
        (out / "audit.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        for c in record["checks"]:
            print(f"J3_AUDIT {c['status']} {c['name']}")
        print(f"J3_AUDIT_RESULT {record['status']} mode={record['mode']} deployable=false output={out / 'audit.json'}")
        return 0 if record["status"] in ("PASS", "RAW_PASS_FINAL_UNVERIFIED") else 2
    except Exception as exc:
        print(f"J3_AUDIT_ERROR {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
