#!/usr/bin/env python3
"""Check the frozen COLD1 Bee wire helper in a new XSim session. No kernel grant."""
import argparse
from pathlib import Path
import os
import re
import shutil
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_mai_n4_joint as joint
from run_mai_n4_joint import ROOT, BOARD, b, need, route, load

ADAPTER = "5c558ef6361f3574ffdcf397ae2a4dac6c9a14bb1529ce33ff876a72192ce67d"
PEER = BOARD/"ports/zynq/mai2_n3"
PREV = ROOT/"build/n3-observer/obs07"


def identity():
    original = joint.identity(PREV)
    pin = dict(original["peer_c"], **{"bee_board.c":ADAPTER})
    for name,digest in pin.items():
        need(b.sha(PEER/name)==digest, "changed COLD1 peer "+name)
    # This host test compiles all wire helpers verbatim with no Linux provider
    # authority. Both BEE4_NORMAL guards must be outside those helper bodies.
    code = (PEER/"bee_board.c").read_text(encoding="utf-8")
    main = code.index("static u32 obs_word(")
    need(code.count("#ifdef BEE4_NORMAL")==2 and "BEE4_NORMAL" not in code[main:] and
         "legacy_transfer_from_observer(io,seen,0,words[0],deadline)" in code[main:],
         "wire helper conditional or entry changed")
    return dict(original, peer_c=pin, n4_peer_entry=b.sha(Path(__file__)),
                previous_peer_c=original["peer_c"], provider_executed=False,
                binding="Exact COLD1 peer transport with host callbacks; no Linux authority or target")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",required=True,type=Path)
    opt=parser.parse_args()
    outer=opt.out.resolve()
    need(outer.parent==joint.wire.BASE.resolve() and re.fullmatch("n4-normal-[a-z0-9-]+",outer.name)
         and not outer.exists() and os.environ.get("N2_STOP_AT_FIRST_TILE") is None,"fresh N4 run required")
    need(route.verify()==load(route.REPORT/"n4-route.json"),"unbound hardware")
    pins=identity()
    snapshot=ROOT/"build/n4-peer"/outer.name
    snapshot.mkdir(parents=True,exist_ok=False)
    for name in pins["peer_c"]:
        shutil.copyfile(PEER/name,snapshot/name)
    shutil.copytree(PREV/"linux",snapshot/"linux")
    folder=outer/"plane"
    cmd=joint.prepare(outer,folder,pins,snapshot)
    def recheck():
        need(identity()==pins and all(b.sha(folder/"board"/f)==v for f,v in pins["peer_c"].items()),
             "peer transport or sources changed")
    recheck()
    output=joint.simulate(folder,cmd)
    recheck()
    joint.audit(folder,output)


if __name__=="__main__":
    main()
