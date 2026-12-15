"""Read the paired Vivado archive without invoking a tool startup script.

This is a structural check of this one EDIF dialect and pin set. There is
no static timing engine here. External placement/timing is separately pinned.
"""
from pathlib import Path
import argparse
import collections
import hashlib
import json
import re
import zipfile

import zstandard


ROOT = Path(__file__).resolve().parents[2]
DCP = "9eb6eee0abbfd54db18c8d4d66f9f65c6c72922d025a8165ec569bb0610dadc9"
PAIR = "de2edd7cb1740d3d6c5f4aa301078510d73b121861b40b4e211bb5b19eef161c"
SCOPE = {"navigator_mai_j3", "mai_j3_plane", "mai_j3_platform", "j3_ps",
         "j3_ps_ps7_0", "processing_system7_v5_5_processing_system7",
         "j3_ps_ps_reset_0", "proc_sys_reset", "lpf", "xpm_cdc_single",
         "xpm_cdc_single__1"}
PS = "ps/ps7/inst/PS7_i"
PL = "board_plane/platform/"
LPF = "ps/ps_reset/U0/EXT_LPF/"
EXT = LPF + "ACTIVE_LOW_EXT.ACT_LO_EXT"
AUX = LPF + "ACTIVE_HIGH_AUX.ACT_HI_AUX"
CLK = "ps/ps7/inst/buffer_fclk_clk_0.FCLK_CLK_0_BUFG"
BRAM = "board_plane/accelerator/engine/pd/core/a_high/row_bank[0].mem_reg/CLKARDCLK"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def names(edif):
    # Join through hierarchy using raw EDIF member indices on both sides.
    # A leaf of an unvisited subdesign remains a load, never discarded.
    marks = list(re.finditer(r"(?m)^   \(cell (\S+)", edif))
    cells = {m[1]: edif[m.start():marks[i+1].start() if i+1 < len(marks) else len(edif)]
             for i, m in enumerate(marks) if m[1] in SCOPE}
    require(cells.keys() == SCOPE, "cell list")
    inst = re.compile(r'^         \(instance (?:\(rename (\S+) "([^"]+)"\)|(\S+)) '
                      r'\(viewref \S+ \(cellref (\S+) ', re.M)
    net = re.compile(r'^         \(net ', re.M)
    pin = re.compile(r'\(portref (?:\(member (\S+) (\d+)\)|([^\s()]+))'
                     r'(?: \(instanceref ([^\s()]+)\))?\)')
    nets, leaves, attrs = collections.defaultdict(list), set(), {}

    def walk(cell, here):
        src = cells[cell]
        ixs, nxs = list(inst.finditer(src)), list(net.finditer(src))
        require(len(ixs) == src.count("(instance ") and nxs, "instances " + cell)
        children = {}
        for j, m in enumerate(ixs):
            key, label, typ = m[1] or m[3], m[2] or m[3], m[4]
            full = here + label
            require(key not in children and full not in attrs, "duplicate " + full)
            children[key] = full
            attrs[full] = (typ, src[m.start():ixs[j+1].start() if j+1 < len(ixs) else nxs[0].start()])
            if typ in SCOPE:
                walk(typ, full + "/")
        for j, m in enumerate(nxs):
            block = src[m.start():nxs[j+1].start() if j+1 < len(nxs) else len(src)]
            points = pin.findall(block)
            require(len(points) == block.count("(portref ") and (points or "(joined)" in block), "pins " + block[:90])
            node = (here, j)
            for vec, member, scalar, owner in points:
                obj = children[owner] if owner else here.rstrip("/")
                point = obj + "/" + (vec + ":" + member if vec else scalar)
                if owner and attrs[obj][0] not in SCOPE:
                    leaves.add(point)
                nets[node].append(point)
                nets[point].append(node)
    walk("navigator_mai_j3", "")
    linked = {}

    def peers(pin_id):
        if pin_id not in linked:
            seen, todo = set(), [pin_id]
            while todo:
                p = todo.pop()
                if p not in seen:
                    seen.add(p)
                    todo.extend(nets[p])
            ends = seen & leaves
            require(pin_id in ends, "not leaf " + pin_id)
            for p in ends:
                linked[p] = ends
        return linked[pin_id] - {pin_id}

    def check(obj, typ, prop=""):
        require(obj in attrs and attrs[obj][0] == typ and prop in attrs[obj][1], "cell " + obj)
    return peers, check

def topology(edif, xdc, tree):
    peers, check = names(edif)
    for pin, high in (("EMIOGPIOO", 63), ("EMIOGPIOTN", 63), ("EMIOGPIOI", 63),
                      ("FCLKRESETN", 3), ("FCLKCLK", 3), ("IRQF2P", 19)):
        require(f'rename {pin} "{pin}[{high}:0]"' in edif, "PS vector " + pin)

    def wire(src, *sinks):
        require(peers(src) == set(sinks), src + " connectivity " + str(sorted(peers(src))[:6]))

    def inverted(src, lut, dst):
        check(lut, "LUT1", """(property INIT (string "2'h1"))""")
        wire(src, lut + "/I0")
        wire(lut + "/O", dst)

    def grounded(dst, gnd="ps/ps7/inst/GND"):
        check(gnd, "GND")
        require(gnd + "/G" in peers(dst), dst + " not grounded")

    buf, loads = {}, collections.defaultdict(set)
    for s in tree.splitlines():
        kind, site, obj, *count = s.split("\t")
        if kind == "BUFG":
            buf[site] = (obj, int(count[0]))
        else:
            require(kind == "LOAD" and obj not in loads[site], s)
            loads[site].add(obj)
    main, early = "BUFGCTRL_X0Y16", "BUFGCTRL_X0Y17"
    require(buf == {main: (CLK, 12938), early: (CLK+"_replica", 2)}, "BUFGs")
    require(loads.keys() == buf.keys() and len(loads[main]) == 12938 and
            loads[early] == {BRAM, CLK+"/I"} and not loads[early] & loads[main], "clock tree")
    check(CLK, "BUFG")
    check(CLK + "_replica", "BUFG")
    wire(PS + "/FCLKCLK:3", CLK + "_replica/I")
    wire(CLK + "_replica/O", CLK + "/I", "board_plane/accelerator/FCLK_CLK0_repN_alias")
    fanout = peers(CLK + "/O")

    def clocked(ff, async_reg=True):
        check(ff, "FDRE", "(property ASYNC_REG (boolean (true)))" if async_reg else "")
        require(ff + "/C" in fanout & loads[main], ff + " clock")

    inputs, returns = [], []
    for group, n, prefix in (("EMIOGPIOO", 32, ""), ("EMIOGPIOTN", 64, "dir_")):
        for i in range(n):
            src = PS + f"/{group}:{63-i}"
            meta, sync, sample = [PL + prefix + f"{k}_reg[{i}]" for k in ("meta", "sync", "sample")]
            clocked(meta)
            clocked(sync)
            clocked(sample, False)
            inv = None
            if prefix:
                inv = f"ps/ps7/inst/GPIO_T[{i}]_INST_0"
                inverted(src, inv, meta+"/D")
            else:
                wire(src, meta+"/D")
            wire(meta+"/Q", sync+"/D")
            require(sample+"/D" in peers(sync+"/Q"), sample)
            inputs.append(dict(source=PS+f"/{group}[{i}]", invert=inv, first=meta,
                               sole_next=sync, sample=sample, sync_q_loads=len(peers(sync+"/Q"))))
    for i in range(32, 64):
        ff = PL + f"gpio_i_reg[{i}]"
        clocked(ff, False)
        wire(ff+"/Q", PS+f"/EMIOGPIOI:{63-i}")
        grounded(PS+f"/EMIOGPIOI:{95-i}")
        returns.append([ff+"/Q", PS+f"/EMIOGPIOI[{i}]"])
    scopes = []
    for x in xdc.values():
        scope = ""
        for row in x.splitlines():
            if row.startswith("current_instance "):
                scope = row.split()[1]
            if re.match("set_(?:false_path|max_delay|min_delay|multicycle_path|clock_groups|bus_skew)", row):
                require(row == "set_false_path -to [get_cells {syncstages_ff_reg[0]}]", row)
                scopes.append(scope)
    require(sorted(scopes) == sorted([EXT, AUX]), "exception scopes")
    for chain in scopes:
        stages = [chain+f"/syncstages_ff_reg[{i}]" for i in range(4)]
        for ff in stages:
            clocked(ff)
        for a, b in zip(stages, stages[1:]):
            wire(a+"/Q", b+"/D")
        if chain == EXT:
            inverted(PS+"/FCLKRESETN:3", EXT+"_i_1", stages[0]+"/D")
            sinks = sorted(peers(stages[-1]+"/Q"))
            require(LPF+"EXT_LPF[1].exr_lpf_reg[1]/D" in sinks, "filter missing")
        else:
            grounded(stages[0]+"/D", AUX+"/GND")

    check("ps/gp0_to_mai", "j3_ps_gp0_to_mai_0")
    axi = {}
    for port in ("MAXIGP0", "SAXIHP0", "SAXIHP2"):
        clk = PS+"/"+port+"ACLK"
        require(clk in fanout and clk in loads[main], "clock "+clk)
        for channel in (("AR", "R") if port == "SAXIHP2" else ("AR", "R", "AW", "W", "B")):
            for signal in ("VALID", "READY"):
                short = channel+signal
                end = peers(PS+"/"+port+short)
                require(len(end) == 1, port+short)
                obj = next(iter(end))
                if port == "MAXIGP0":
                    require(obj == "ps/gp0_to_mai/s_axi_"+short.lower(), obj)
                else:
                    require(obj.startswith("board_plane/accelerator/"), obj)
                axi[port+short] = obj
    for channel in ("AWVALID", "WVALID"):
        grounded(PS+"/SAXIHP2"+channel)
    wire(PS+"/IRQF2P:17", "ps/irqvec/dout:0")
    return dict(inputs=inputs, returns=returns, reset_false_path_scopes=scopes,
                aux_grounded=True, reset_stage_count=4, external_stage3_sinks=sinks,
                buffers=buf, replica_sinks=sorted(loads[early]), common_clock_axi_pins=axi,
                hp2_aw_w_grounded=True, irq="IRQF2P[2]")

def audit(j3):
    prefix = "build/j3/r03/"
    reset_dir = "build/q/build/j3/r03/p/j3.gen/sources_1/bd/j3_ps/"
    files = {}

    def record(path, pin=None):
        target = j3/path
        files[path] = sha(target)
        require(not pin or files[path] == pin, path)
        return target

    def read(rel):
        return record(prefix+rel).read_text(encoding="utf-8", errors="replace")

    record("reports/J3/20261214-navigator/paired-manifest.json", PAIR)
    dcp = record(prefix+"post/routed.dcp", DCP)
    with zipfile.ZipFile(dcp) as z:
        with z.open("navigator_mai_j3.edf") as stream:
            edif = zstandard.ZstdDecompressor().stream_reader(stream).read()
        xdc = {n: z.read(n).decode() for n in z.namelist() if n.endswith(".xdc")}
    require(len(xdc) == 3, "constraint files")
    tree = read("clock_review/clock_tree.tsv")
    require(files[prefix+"clock_review/clock_tree.tsv"] ==
            "dffff9bc9b26d31704bc0f12c34e771e7f352080017ba21b6b04eea9604c5eed", "clock export")
    evidence = topology(edif.decode(), xdc, tree)
    reset = record(reset_dir+"ip/j3_ps_ps_reset_0/synth/j3_ps_ps_reset_0.vhd").read_text()
    require("C_EXT_RST_WIDTH => 4" in reset and "C_EXT_RESET_HIGH => '0'" in reset, "reset polarity")
    record(reset_dir+"ipshared/9438/hdl/proc_sys_reset_v5_0_vh_rfs.vhd",
           "df892cc9994a5a02f7089876a26e2129d449d8221c4e6cbf45f46e28e4a32696")
    timing = read("clock_review/reopened_timing.rpt")
    require("7z020-clg400" in timing and "-2  PRODUCTION" in timing and
            "Physopt postRoute" in timing and "10.000          100.000" in timing and
            re.search(r"Total Input Jitter\s+\(TIJ\):\s+0\.300ns", timing), "device/clock")
    counts = re.findall(r"(?m)^(Max|Min) Delay\s+(\d+) Endpoints?\s*$", timing)
    require(counts == [("Max", "1"), ("Min", "1"), ("Max", "96"), ("Min", "96")], "timing groups")
    summary = next(row.split() for row in timing.splitlines() if row.lstrip().startswith("0.023 ") and "50134" in row)
    require(summary == "0.023 0.000 0 50134 0.036 0.000 0 50134 3.870 0.000 0 12938".split(), summary)
    paths = []
    for group in re.split(r"(?m)^  Source:\s+", timing)[1:]:
        def field(expr):
            return re.search(expr, group)[1].strip()
        paths.append(dict(src=group.splitlines()[0].strip(), dst=field(r"Destination:\s+(.+)"),
                          kind=field(r"Path Type:\s+(.+)"), data_ns=float(field(r"Data Path Delay:\s+([\d.]+)ns")),
                          false_path=bool(re.search("Timing Exception: +False Path", group))))
    require(len(paths) == 6 and all(p["src"] == PS+"/FCLKRESETN[0]" and p["false_path"] and
            p["dst"] == EXT+"/syncstages_ff_reg[0]/D" for p in paths[2:4]), "live reset exception")
    require({p["src"] for p in paths[-2:]} == {PS+"/EMIOGPIOO[8]", PS+"/EMIOGPIOTN[19]"}, "examples")
    require("Physopt 32-703" in read("post/vivado.log") and BRAM.rsplit("/", 1)[0] in read("post/vivado.log"),
            "clock replication log")
    route = read("post/route.rpt")
    for title, count in (("routable nets", 38659), ("fully routed nets", 38659), ("nets with routing errors", 0)):
        require(re.search(r"# of " + title + r"\.+\s*:\s*"+str(count)+r"\s*:", route), title)

    def warnings(report):
        rows = re.findall(r"(?m)^\| ([\w-]+)\s*\|\s*(Critical Warning|Warning|Error|Advisory)\s*\|[^|]*\|\s*(\d+)\s*\|", read(report))
        require(rows and all(severity == "Warning" for _, severity, _ in rows), report)
        return {key: int(count) for key, _, count in rows}
    drc, methodology = warnings("post/drc.rpt"), warnings("post/methodology.rpt")
    require(drc == warnings("clock_review/reopened_drc.rpt") ==
            {"DPIP-1": 6, "DPOP-1": 2, "DPOP-2": 195, "PLBUFGOPT-1": 1}, "DRCs")
    require(methodology == {"SYNTH-6": 64}, "methodology")
    for name in ("clock_review/reopened_cdc.rpt", "clock_review/reopened_max.rpt",
                 "clock_review/reopened_min.rpt", "post/routed_timing.rpt",
                 "post/check_timing.rpt", "post/clocks.rpt", "post/metrics.tsv", "hardware.json"):
        record(prefix+name)
    return dict(design="r03/post only", gate="HOLD", deployable=False, board_tested=False,
                edif_sha256=hashlib.sha256(edif).hexdigest(), source_sha256=files, topology=evidence,
                routed=38659, drc_warnings=drc, methodology_warnings=methodology,
                period_ns=10, jitter_ns=0.300, setup_hold_endpoints_each=50134, pulse_endpoints=12938,
                slack_ns=dict(zip(("setup", "hold", "pulse"), map(float, summary[::4]))),
                ignored_and_unconstrained=counts, report_samples_only=paths,
                bitwise_timing_proven=False, physical_reset_safety_proven=False,
                note="Raw structural evidence from r03. No G0 implementation, physical PS or board inference.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--j3", type=Path, default=ROOT.parent/"NNA-J3")
    parser.add_argument("--out", type=Path, help="new file inside build/ only; default compares committed evidence")
    args = parser.parse_args()
    result = audit(args.j3.resolve())
    data = (json.dumps(result, indent=2, sort_keys=True) + "\n").encode()
    if args.out:
        dest = args.out.resolve()
        require((ROOT/"build").resolve() in dest.parents, "output outside build/")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as f:
            f.write(data)
    else:
        dest = ROOT/"reports/J4/20261215-gate0/r03-structure.json"
        require(dest.read_bytes() == data, "evidence mismatch")
    print("G0_R03_STRUCTURE_OK", len(result["topology"]["inputs"]), len(result["topology"]["returns"]),
          result["slack_ns"], "gate=HOLD", sha(dest))


if __name__ == "__main__":
    main()
