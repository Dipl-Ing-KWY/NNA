#!/usr/bin/env python3
"""Bind a fixed N3 PS handoff and a single routed PL configuration for offline review."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess as sp
import sys
import xml.etree.ElementTree as ET
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import publish_mai_n1 as prior
from package_mai_n3 import PIN, CONTRACT

ROOT, sha, need, read = prior.root, prior.sha, prior.need, prior.read
REPORT = ROOT / "reports/J4/20261215-board"
DST = ROOT / "artifacts/local/J4/N3"
OLD = ROOT.parent / "NNA-J4-N1/artifacts/local/J4/N1/navigator_mai_j3.xsa"
TOP = "navigator_mai_n3"


def describe_ps(run, profile):
    files = read(run/"rtl.json")
    for p,d in files.items():
        need(sha(ROOT/p)==d,"source changed: "+p)
    need(files[CONTRACT]==PIN and profile["candidate_build_id"]=="0x4a340301" and
         profile["status"]=="HOLD" and not profile["approved_build_ids"],"profile")
    log = (run/"vivado.log").read_text(errors="replace")
    guard = {"G0_SYNC_GUARD":"1'b1","STAGED_W0":"1'b1",
             "GUARDED_BUILD_ID":str(int(profile["candidate_build_id"],0))}
    for key,v in guard.items():
        need(set(re.findall("Parameter "+key+r" bound to: (\S+)",log))=={v},key)
    ps = run/"ps_only.xsa"
    need(sha(OLD)=="d5620571fe173e056b04606d58b8893663758ff36ece39fe9356fd4d8135d2df","N1 reference")
    with zipfile.ZipFile(ps) as z, zipfile.ZipFile(OLD) as old:
        need(z.testzip() is None and not any(p.endswith(".bit") for p in z.namelist()),"PS preview")
        hwh = z.read("j3_ps.hwh")
        init = {n:hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist() if n.startswith("ps7_init")}
        need(len(init)==6 and all(z.read(n)==old.read(n) for n in init),"FSBL input changed")
        need(hwh!=old.read("j3_ps.hwh"),"legacy HWH")
    root=ET.fromstring(hwh)
    mods={m.get("INSTANCE"):m for m in root.findall(".//MODULE")}
    def pin(m,n):
        return mods[m].find("./PORTS/PORT[@NAME='"+n+"']").attrib
    def prop(m,n):
        return mods[m].find("./PARAMETERS/PARAMETER[@NAME='"+n+"']").get("VALUE")
    def net(m,n):
        return pin(m,n)["SIGNAME"]
    config={"PCW_CLK0_FREQ":"100000000","PCW_EN_CLK1_PORT":"0","PCW_USE_M_AXI_GP0":"1",
            "PCW_USE_S_AXI_HP0":"1","PCW_USE_S_AXI_HP1":"0","PCW_USE_S_AXI_HP2":"1",
            "PCW_USE_S_AXI_HP3":"0","PCW_S_AXI_HP0_DATA_WIDTH":"64","PCW_S_AXI_HP2_DATA_WIDTH":"64",
            "PCW_DDR_RAM_HIGHADDR":"0x3FFFFFFF","PCW_ENET0_ENET0_IO":"MIO 16 .. 27",
            "PCW_ENET0_GRP_MDIO_IO":"MIO 52 .. 53","PCW_GPIO_EMIO_GPIO_IO":"64",
            "PCW_UART0_PERIPHERAL_ENABLE":"1","PCW_SD0_PERIPHERAL_ENABLE":"1"}
    for k,v in config.items():
        need(prop("ps7",k)==v,k)
    gp=root.find(".//MEMRANGE[@INSTANCE='M_MAI']").attrib
    need(gp["MASTERBUSINTERFACE"]=="M_AXI_GP0" and int(gp["BASEVALUE"],0)==0x43c00000 and
         int(gp["HIGHVALUE"],0)==0x43c00fff,"GP0")
    fclk=net("ps7","FCLK_CLK0")
    need(fclk==net("gp0_to_mai","aclk")==net("ps_reset","slowest_sync_clk") and
         all(net("ps7",x+"_ACLK")==fclk for x in ("M_AXI_GP0","S_AXI_HP0","S_AXI_HP2")),"clock nets")
    need(net("ps7","FCLK_RESET0_N")==net("ps_reset","ext_reset_in") and
         prop("ps_reset","C_EXT_RESET_HIGH")=="0" and
         net("gp0_to_mai","aresetn")==net("ps_reset","peripheral_aresetn")==
         root.find(".//PORT[@NAME='j3_resetn']").get("SIGNAME"),"reset")
    need(net("irqvec","In2")=="External_Ports_joint_irq" and
         net("ps7","IRQ_F2P")==net("irqvec","dout") and
         pin("ps7","IRQ_F2P")["SENSITIVITY"]=="LEVEL_HIGH:NULL:NULL","F2P")
    afi={}
    for port in (0,2):
        for kind,bits in (("RACOUNT",3),("RCOUNT",8),("WACOUNT",6),("WCOUNT",8)):
            name=f"S_AXI_HP{port}_{kind}"
            outer=f"hp{port}_{kind.lower()}"
            p=pin("ps7",name)
            q=root.find(".//PORT[@NAME='"+outer+"']").attrib
            need(p["SIGNAME"]==q["SIGNAME"] and p["DIR"]==q["DIR"]=="O" and
                 p["LEFT"]==q["LEFT"]==str(bits-1) and p["RIGHT"]==q["RIGHT"]=="0",name)
            afi[name]=dict(bits=bits,net=p["SIGNAME"],external=outer)
    return dict(status="HOLD",stage="N3 PS metadata only",contract_sha256=PIN,deployable=False,
                candidate_build_id=profile["candidate_build_id"],synthesis_bindings=guard,
                source_manifest=prior.info(run/"rtl.json"),ps_only=prior.info(ps),
                n1_xsa_reference=sha(OLD),ps7_init_sha256=init,ps7_init_matches_N1=True,
                hwh_sha256=hashlib.sha256(hwh).hexdigest(),parameters=config,afi=afi,mmio=gp,
                fclk0=fclk,irq=profile["device"]["irq"],hardware_executed=False,
                scope="No bitstream in preview. 100 MHz is configured only. No boot/DDR/CPU/IRQ proof.")


def bind(run,preview,profile):
    sp.run([sys.executable,"-I","-B",str(ROOT/"scripts/build/package_mai_n3.py"),
            "--run",run.name,"--verify"],cwd=ROOT,check=True)
    receipt=read(run/"hardware.json")
    route=run/receipt["artifact_dir"]
    need(route.resolve() in (run,run/"post"),"unknown route")
    export=route/"export"
    bit,xsa=[export/(TOP+ext) for ext in (".bit",".xsa")]
    with zipfile.ZipFile(xsa) as z:
        need(z.read(bit.name)==bit.read_bytes(),"mismatched pair")
        for name,val in dict(preview["ps7_init_sha256"],**{"j3_ps.hwh":preview["hwh_sha256"]}).items():
            need(hashlib.sha256(z.read(name)).hexdigest()==val,"PS mismatch: "+name)
    need(receipt["path_slacks_nonnegative"],"timing not closed: preserve as experiment only")
    timing=prior.timing_report(route)
    for k,v in receipt["checkpoint_slack_ns"].items():
        need(timing[k]==v,k)
    util,warnings=prior.resources(route)
    need(read(REPORT/"ps-preview.json")==preview,"preview mismatch")
    peer=read(ROOT.parent/"Bienenstock-J4-N3/reports/J4/20261215-board/linux-dependencies.json")
    need(peer["contract"]["sha256"]==PIN and peer["state"]=="HOLD","peer changed")
    hw=dict(status="HOLD",stage="N3",version="NNA-J4-N3-OBS1",deployable=False,
            user_accepted=False,board_tested=False,hardware_executed=False,authorized=False,
            production_build_allowlist=[],candidate_build_id=profile["candidate_build_id"],
            paired_scope="offline PL pair only; not a Linux boot pair and not authorization",
            interface_sha256=PIN,baseline=profile["base_commit"],contract=profile["contract"],
            schema_sha256=profile["schema_sha256"],E1_sha256=profile["E1_sha256"],
            ps_preview=prior.info(REPORT/"ps-preview.json"),device=profile["device"],
            ps7_init_sha256=preview["ps7_init_sha256"],hwh_sha256=preview["hwh_sha256"],
            synthesis_bindings=preview["synthesis_bindings"],physical_build=prior.info(run/"hardware.json"),
            bitstream=prior.info(bit,DST/bit.name),xsa=prior.info(xsa,DST/xsa.name),
            source_sha256=receipt["source_sha256"],configuration=receipt["configuration"],
            route=receipt["artifact_dir"],routed_nets=receipt["routed_nets"],flow="Vivado 2025.2",
            timing=timing,stages=receipt["timing"],resources=util,drc_warnings=warnings,
            scope="Constrained endpoints only. No timing guarantee for asynchronous or excluded paths.",
            physical_evidence={p:prior.info(route/p) for p in prior.evidence},
            vivado_critical_warnings=receipt["critical_warnings"],hold=profile["hold"],
            linux_candidate=None,packaging_script=prior.info(Path(__file__).resolve()))
    return {DST/bit.name:bit.read_bytes(),DST/xsa.name:xsa.read_bytes(),REPORT/"hardware.json":prior.encode(hw)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",required=True)
    parser.add_argument("--preview",action="store_true")
    parser.add_argument("--publish",action="store_true")
    opt=parser.parse_args()
    need(re.fullmatch(r"[a-z][a-z0-9_-]{1,11}",opt.run),"run name")
    run=ROOT/"build/j3"/opt.run
    need(ROOT.drive.upper()=="D:" and run.resolve()==run and DST.resolve()==DST,"location")
    profile=read(ROOT/CONTRACT)
    preview=describe_ps(run,profile)
    files={REPORT/"ps-preview.json":prior.encode(preview)}
    if not opt.preview:
        files.update(bind(run,preview,profile))
    if opt.publish:
        for path,blob in files.items():
            need(not path.exists() or path.read_bytes()==blob,"preserve "+str(path))
        for path,blob in files.items():
            path.parent.mkdir(parents=True,exist_ok=True)
            if not path.exists():
                with path.open("xb") as f:
                    f.write(blob)
    for path,blob in files.items():
        need(path.read_bytes()==blob,path)
        print(sha(path),path.relative_to(ROOT))
    print("N3 PS preview only" if opt.preview else "N3 matched physical exports only","HOLD")


if __name__=="__main__":
    main()
