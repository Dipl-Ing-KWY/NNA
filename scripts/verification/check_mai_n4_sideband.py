#!/usr/bin/env python3
"""Read the pinned N3 DCP and N4 peer byte bindings without invoking a hardware service."""
from pathlib import Path
import json
import re
import subprocess as sp
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_mai_n4_route as board

ROOT, REPORT, sha, need = board.ROOT, board.REPORT, board.sha, board.need
PEER = ROOT.parent/"Bienenstock-J4-N4"
ROUTE = "c7959ee044a6816f21d5c916645e7e4815cf3bd41160442378277372bb3e892e"


def pins(data):
    ps, wrap = "processing_system7_v5_5_processing_system7", "j3_ps_ps7_0"
    bd, top, vec = "j3_ps", "navigator_mai_n3", "j3_ps_irqvec_0"
    cells = {}
    joined = {}
    for key in [ps, wrap, bd, top, vec]:
        marker = f"(cell {key} (celltype GENERIC)".encode()
        need(data.count(marker) == 1, key)
        cell = data.split(marker, 1)[1].split(b"(cell ", 1)[0].decode("ascii")
        cells[key] = cell
        nets = []
        for piece in cell.split("(net ")[1:]:
            net = piece.split("\n         )\n", 1)[0]
            refs = tuple(line.strip() for line in net.splitlines() if "(portref " in line)
            if refs:
                nets.append(frozenset(refs))
        joined[key] = set(nets)

    def pin(name, idx=None, inst=""):
        name = f"(member {name} {idx})" if idx is not None else name
        part = f" (instanceref {inst})" if inst else ""
        return f"(portref {name}{part})"

    def link(key, *args):
        need(frozenset(args) in joined[key], (key, args))

    for bit in range(64):
        # EDIF counts from MSB, GPIO_T = !EMIOGPIOTN.
        i = 63-bit
        inv = f"GPIO_T_{bit}__INST_0"
        decl = f'(instance (rename {inv} "GPIO_T[{bit}]_INST_0")'
        need(cells[ps].count(decl) == 1, inv)
        lut = cells[ps].split(decl)[1].split("(instance ", 1)[0]
        need("(cellref LUT1 " in lut and '(property INIT (string "2\'h1"))' in lut, inv)
        link(ps, pin("EMIOGPIOTN",i,"PS7_i"), pin("I0",inst=inv))
        link(ps, pin("O",inst=inv), pin("GPIO_T",i))
        data_pin = "GPIO_O" if bit < 32 else "GPIO_I"
        link(ps, pin("EMIOGPIO"+data_pin[-1],i,"PS7_i"), pin(data_pin,i))
        for sig in ("GPIO_T",data_pin):
            link(wrap, pin(sig,i,"inst"),pin(sig,i))
            link(bd, pin(sig,i,"ps7"),pin(sig,i))
            dest = {"GPIO_T":"gpio_t","GPIO_I":"GPIO_I","GPIO_O":"gpio_o"}[sig]
            link(top, pin(sig,i,"ps"), pin(dest, i-32 if sig=="GPIO_O" else i, "board_plane"))
    need('(rename IRQF2P "IRQF2P[19:0]")' in data.decode("ascii"), "IRQ width")
    link(top, pin("irq",inst="board_plane"), pin("joint_irq",inst="ps"))
    link(bd, pin("joint_irq"), pin("In2_0_",inst="irqvec"))
    link(vec, pin("In2_0_"), pin("dout",0))
    link(bd, pin("dout",0,"irqvec"),pin("IRQ_F2P",0,"ps7"))
    link(wrap, pin("IRQ_F2P",0,"inst"),pin("IRQ_F2P",0))
    link(ps, pin("IRQ_F2P",0),pin("IRQF2P",17,"PS7_i"))
    clk = "buffer_fclk_clk_0_FCLK_CLK_0_BUFG"
    link(ps, pin("FCLKCLK",3,"PS7_i"),pin("I",inst=clk))
    link(ps, pin("O",inst=clk),pin("FCLK_CLK0"),pin("MAXIGP0ACLK",inst="PS7_i"),
         pin("SAXIHP0ACLK",inst="PS7_i"),pin("SAXIHP2ACLK",inst="PS7_i"))
    return dict(tx_bits=32,rx_bits=32,inverted_tristate_bits=64,
                irq_f2p=2,fclk0=["GP0","HP0","HP2"],independent_fclk_cutoff=False)


def inspect():
    h = board.read(REPORT/"n4-route.json")
    need(sha(REPORT/"n4-route.json")==ROUTE and board.verify()==h,"N3 route")
    profile = PEER/"build/j2/generated/n4_profile.h"
    fields = dict(re.findall(r"^#define (N4_\w+) (.+)$",profile.read_text(),re.M))
    need(fields["N4_DMA_BASE"]=="0x18000000u" and fields["N4_DMA_BYTES"]=="0x00400000u"
         and fields["N4_CONTRACT_SHA256"]=='"'+board.PIN+'"' and fields["N4_BUILD_ID"]=="0x4a340301u"
         and fields["N4_DEVICE_ID"]=="0x43c00000ULL","PS profile")
    need(sha(PEER/"reports/J4/20261215-normal/n4-contract.json")==board.PIN,"peer binding")
    with zipfile.ZipFile(board.PREV/"build/j3/n3b/routed.dcp") as z:
        edf=sp.check_output([str(board.ZSTD),"-dcq"],input=z.read("navigator_mai_n3.edf"))
    need(board.digest(edf)==h["edf_sha256"],"different design")
    return dict(status="COLD1_STATIC_CONNECTIVITY_ONLY",deployable=False,hardware_executed=False,
                route=ROUTE,profile=sha(profile),contract=board.PIN,pins=pins(edf),
                excluded=["Linux GPIO controller ownership","PS configuration in use","DDR allocator",
                          "runtime CDC, clock, IRQ or reset"],checker=sha(Path(__file__)))


if __name__=="__main__":
    print(json.dumps(inspect(),indent=2,sort_keys=True))
