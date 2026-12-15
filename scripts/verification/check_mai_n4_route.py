#!/usr/bin/env python3
"""Verify COLD1 reuse against the sealed, routed EDIF. No tool server or board."""
import hashlib
import json
from pathlib import Path
import re
import subprocess as sp
import zipfile

ROOT = Path(__file__).resolve().parents[2]
PREV = ROOT.parent / "NNA-J4-N3"
BEE = ROOT.parent / "Bienenstock-J4-N3"
REPORT = ROOT / "reports/J4/20261215-normal"
N3 = ROOT / "reports/J4/20261215-board"
PIN = "e73b78dc29f7b921203891a9f0057a96ed22333fbfa57b2a444e1c2f9becf802"
ZSTD = Path("D:/anaconda3/Library/bin/zstd.exe")


def need(ok, what):
    if not ok:
        raise ValueError(what)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def sha(path):
    return digest(path.read_bytes())


def read(path):
    return json.loads(path.read_bytes())


def inspect_route(blob):
    # This is intentionally specific to the locked Vivado 2025.2 EDIF dialect.
    # Require exact *joined* nets, cell references and unique port occurrences.
    ps = "processing_system7_v5_5_processing_system7"
    wrap, bd, top = "j3_ps_ps7_0", "j3_ps", "navigator_mai_n3"
    plane, fence, engine = "mai_n3_plane", "mai_j2_fenced_top", "mai_j2_engine"
    wanted = {ps, wrap, bd, top, plane, fence, engine}
    cells = {}
    port = re.compile(r"\(portref (?:\(member (\w+) (\d+)\)|(\w+))(?: \(instanceref (\w+)\))?\)")
    for piece in blob.split(b"(cell ")[1:]:
        key = piece.split(b" ", 1)[0].decode("ascii")
        if key not in wanted:
            continue
        need(key not in cells, "duplicate cell")
        cells[key] = piece.decode("ascii")
    need(set(cells) == wanted, "missing hierarchy")
    for cell, instance, child in [(ps, "PS7_i", "PS7"), (wrap, "inst", ps), (bd, "ps7", wrap),
                                  (top, "ps", bd), (top, "board_plane", plane), (plane, "accelerator", fence),
                                  (fence, "write0", "mai_j2_write_watch"), (fence, "engine", engine),
                                  (engine, "hp0_write", "mai_j2_writer")]:
        marker = r"\(instance " + instance + r" \(viewref \w+ \(cellref " + child + r" "
        need(len(re.findall(marker, cells[cell])) == 1, (cell, instance))
    lookup = {}
    for key, cell in cells.items():
        for piece in cell.split("(net ")[1:]:
            net = piece.split("\n         )\n", 1)[0]
            if not any(t in net for t in ("SAXIHP", "S_AXI_HP", "m_hp0_b", "m_hp2_b")):
                continue
            pins = [(inst, a or b, int(i) if i else None) for a, i, b, inst in port.findall(net)]
            need(len(pins) == net.count("(portref "), "unparsed pin")
            for end in pins:
                if not end[1].startswith(("SAXIHP", "S_AXI_HP", "m_hp0_b", "m_hp2_b")):
                    continue
                need((key, end) not in lookup, "multiply connected pin")
                lookup[(key, end)] = pins

    def direct(cell, source, dest):
        pins = lookup[(cell, source)]
        need(len(pins) == 2 and dest in pins and source != dest, (cell, source, dest, pins))

    ties = {}
    for name, value in {
        "0AWCACHE": "0000", "0AWID": "000000", "0WID": "000000", "0AWSIZE": "11",
        "0AWLEN": "0000", "0AWBURST": "01", "0AWLOCK": "00", "0AWPROT": "000",
        "0WLAST": "1", "0WSTRB": "11111111", "2AWVALID": "0", "2WVALID": "0", "2BREADY": "0"
    }.items():
        name = "SAXIHP" + name
        # EDIF member 0 is the MSB of the descending array.
        if len(value) > 1:
            decl = f'(array (rename {name} "{name}[{len(value)-1}:0]") {len(value)})'
            need(blob.count(decl.encode()) == 1, name)
        for k, bit in enumerate(value):
            net = lookup[(ps, ("PS7_i", name, k if len(value) > 1 else None))]
            need((("GND", "G", None) in net) == (bit == "0") and
                 (("VCC", "P", None) in net) == (bit == "1"), (name, k))
        ties[name] = value
    widths = {"AWVALID": 1, "AWREADY": 1, "AWADDR": 32, "WDATA": 64, "WVALID": 1,
              "WREADY": 1, "BID": 6, "BRESP": 2, "BVALID": 1, "BREADY": 1}
    bits = 0
    for name, width in widths.items():
        for k in range(width):
            i = k if width > 1 else None
            hi, lo = "S_AXI_HP0_" + name, "S_AXI_HP0_" + name.lower()
            direct(ps, ("PS7_i", "SAXIHP0" + name, i), ("", hi, i))
            direct(wrap, ("inst", hi, i), ("", hi, i))
            direct(bd, ("ps7", hi, i), ("", lo, i))
            pins = lookup[(top, ("ps", lo, i))]
            other, = [pin for pin in pins if pin[0] == "board_plane"]
            need(len(pins) == 2 and other[2] == i, (name, i, pins))
            bits += 1
    # Trace the actual returned BVALID to both the writer and the independent watcher.
    for cell, loads in [(plane, ["accelerator"]), (fence, ["engine", "write0"]), (engine, ["hp0_write"])]:
        name = "S_AXI_HP0_bvalid"
        pins = lookup[(cell, ("", name, None))]
        need(all((load, name, None) in pins for load in loads), (cell, pins))
    return dict(ps7_cell=ps, ties=ties, direct_hp0_widths=widths, direct_bits=bits,
                bvalid_loads=["board_plane.accelerator.engine.hp0_write", "board_plane.accelerator.write0"])


def verify():
    contract = REPORT / "platform-contract.json"
    need(sha(contract) == PIN, "COLD1 revision")
    c = read(contract)
    h = c["hardware"]
    record = PREV / h["manifest"]
    need(sha(record) == h["manifest_sha256"] == sha(N3 / "hardware.json"), "hardware")
    hw = read(record)
    nna_seal = PREV / "artifacts/local/J4/N3/0e5c8d1/FINAL.json"
    bee_seal = BEE / "build/n3/seal-01/FINAL.json"
    need(sha(nna_seal) == h["nna_n3_final_sha256"] and sha(bee_seal) == h["bee_n3_final_sha256"], "parents")
    need(read(nna_seal)["head"] == c["base_commit"] and
         read(nna_seal)["release_review"] == sha(N3 / "joint-review.json") == h["n3_joint_sha256"],
         "N3 joint binding")
    need(c["schema_sha256"] == sha(ROOT / "contracts/mai_v2_j13/schema.json") and
         c["E1_sha256"] == sha(ROOT / "reports/J1/20261214-j13-errata/MAI-v2-J1.3-E1.md"),
         "schema and E1")
    for p, expected in hw["source_sha256"].items():
        need(sha(ROOT / p) == expected, p)
    bit, xsa = PREV / h["bit"], PREV / h["xsa"]
    paired = read(bee_seal)["component_sha256"]
    need(sha(bit) == h["bit_sha256"] == hw["bitstream"]["sha256"] == paired["bit"] and
         sha(xsa) == h["xsa_sha256"] == hw["xsa"]["sha256"] == paired["XSA"], "PL pairing")
    with zipfile.ZipFile(xsa) as z:
        need([p for p in z.namelist() if p.endswith(".bit")] == [bit.name] and
             z.read(bit.name) == bit.read_bytes(), "embedded bit")
        hwh, = [p for p in z.namelist() if p.endswith(".hwh")]
        need(digest(z.read(hwh)) == hw["hwh_sha256"], "HWH")
    dcp = PREV / "build/j3/n3b/routed.dcp"
    need(sha(dcp) == h["dcp_sha256"] == read(N3 / "native-paths.json")["dcp_sha256"], "DCP")
    with zipfile.ZipFile(dcp) as z:
        raw = z.read("navigator_mai_n3.edf")
    blob = sp.check_output([str(ZSTD), "-dcq"], input=raw)
    need(blob.startswith(b"(edif navigator_mai_n3\n"), "unexpected EDIF")
    route = inspect_route(blob)
    return dict(status="REUSED_N3_COLD1_DESIGN_ONLY", contract=PIN, build_id=hw["candidate_build_id"],
                source_files=len(hw["source_sha256"]), dcp_sha256=h["dcp_sha256"],
                ps7=route, edf_sha256=digest(blob), zstd_sha256=sha(ZSTD), verifier=sha(Path(__file__)),
                bit=sha(bit), xsa=sha(xsa), routed_10ns=hw["timing"], deployable=False,
                hardware_executed=False, user_accepted=False,
                excludes=["physical clocks and reset", "runtime HP address map or security settings",
                          "actual CPU cache, DDR and GIC", "GP0 hang or HP2 fault containment"])


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2, sort_keys=True))
