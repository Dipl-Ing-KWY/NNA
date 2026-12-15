#!/usr/bin/env python3
"""Read-only FIT/DT/CPIO cross-check for the COLD1 profile, never executes a target."""
import argparse
import gzip
import json
from pathlib import Path
import re
import struct
import sys
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parent))
import review_mai_n4_release as common
from check_mai_n4_route import BEE, REPORT, PIN, read, sha, need, digest
from review_mai_n3_boot import fdt, boot_audit
import run_mai_n4_peer as joint

NEW_RUN = common.ROOT/"build/j2-verify/n4-normal-06"
NEW_SHA = "5cda0db861ab0deb5d804087d5e0e3d2b299ce72453e65694b8d6b4d5134c518"


def be(*words):
    return struct.pack(">"+str(len(words))+"I",*words)


def audit_device(dt):
    c = read(REPORT/"platform-contract.json")
    need(sha(REPORT/"platform-contract.json")==PIN, "contract")
    dev = dt["/axi/matrix@43c00000"]
    need(dev["status"]==b"okay\0","matrix node is not enabled")
    need(dev["reg"]==be(0x43c00000,4096) and
         dev["compatible"]==c["device"]["compatible_candidate"].encode()+b"\0" and
         dev["bienenstock,profile"]==c["id"].encode()+b"\0" and
         dev["bienenstock,build-id"]==be(int(c["candidate_build_id"],0)) and
         dev["bienenstock,contract-sha256"]==PIN.encode()+b"\0","DT MMIO/profile")
    need(dt["/memory@0"]["reg"]==be(0,0x40000000) and
         dt["/axi"]["ranges"]==b"" and
         all("dma-coherent" not in p and not p.get("dma-ranges") and not p.get("iommus")
             for p in (dt[""],dt["/axi"],dev)), "DMA view")
    ram = dt["/reserved-memory"]
    pool = dt["/reserved-memory/dma-pool@18000000"]
    need(ram["ranges"]==b"" and ram["#address-cells"]==ram["#size-cells"]==be(1) and
         pool["reg"]==be(0x18000000,0x400000) and pool["no-map"]==b"" and
         pool["compatible"]==b"shared-dma-pool\0" and "reusable" not in pool and
         dev["memory-region"]==pool["phandle"] and
         [k for k,p in dt.items() if p.get("memory-region")==pool["phandle"]]==["/axi/matrix@43c00000"],
         "dedicated DDR node")
    gpio = dt["/axi/gpio@e000a000"]
    clk = dt["/axi/slcr@f8000000/clkc@100"]
    rst = dt["/axi/slcr@f8000000/rstc@200"]
    gic = dt["/axi/interrupt-controller@f8f01000"]
    need(gpio["reg"]==be(0xe000a000,4096) and gpio["#gpio-cells"]==be(2) and
         b"xlnx,zynq-gpio-1.0" in gpio["compatible"].split(b"\0"),"GPIO controller")
    for direction,base in (("tx",54),("rx",86)):
        bank = b"".join(gpio["phandle"]+be(bit,0) for bit in range(base,base+32))
        need(dev["bee-"+direction+"-gpios"]==bank, direction+" EMIO order")
    need(clk["clock-output-names"].split(b"\0")[15]==b"fclk0" and
         dev["clocks"]==clk["phandle"]+be(15) and dev["clock-names"]==b"s_axi_aclk\0" and
         (int.from_bytes(clk["fclk-enable"],"big") & 1)==1 and
         dev["resets"]==rst["phandle"]+be(512) and
         dev["interrupt-parent"]==gic["phandle"] and dev["interrupts"]==be(0,31,4),
         "clock/reset/IRQ")
    return dict(tx=[54,85],rx=[86,117],irq=63,fclk0_index=15,reset=512,
                pool=[0x18000000,0x400000],claim="DT declaration only")


def parts(folder):
    blob=(folder/"image.ub").read_bytes()
    tree=fdt(blob)
    need(tree["/configurations"]["default"]==b"conf-system-top.dtb\0","FIT default")
    cfg=tree["/configurations/conf-system-top.dtb"]
    selected={}
    for role,file in (("kernel","zImage"),("fdt","system.dtb"),("ramdisk","ramdisk.cpio.gz")):
        name="/images/"+cfg[role].rstrip(b"\0").decode()
        data=tree[name]["data"]
        node=tree[name+"/hash-1"]
        need(node["algo"]==b"sha256\0" and node["value"].hex()==digest(data)==sha(folder/file),role)
        selected[role]=data
    return blob,selected


def cold_files(ramdisk):
    raw=gzip.decompress(ramdisk)
    off=0
    files={}
    while off+110<=len(raw):
        header=raw[off:off+110]
        need(header[:6] in (b"070701",b"070702"),"newc header")
        size,count=int(header[54:62],16),int(header[94:102],16)
        mode=int(header[14:22],16)
        off+=110
        name=raw[off:off+count-1].decode().removeprefix("./")
        off=(off+count+3)&~3
        if name=="TRAILER!!!":
            need(not any(raw[off:]),"additional archives")
            return files
        need(count>0 and off+size<=len(raw),"newc record")
        if name.startswith("n4") or name in ("bee_matrix2_n3.ko","bee-matrix-worker"):
            need(name not in files and (mode & 0o077)==0, "root only "+name)
            files[name]=raw[off:off+size]
        off=(off+size+3)&~3
    raise ValueError("incomplete cpio")


def script_check(folder,blob):
    script=(folder/"boot.scr").read_bytes()
    cmd=(folder/"boot.cmd").read_bytes()
    header=bytearray(script[:64])
    magic,crc,_,n,_,_,data_crc=struct.unpack_from(">7I",header)
    header[4:8]=bytes(4)
    need(magic==0x27051956 and zlib.crc32(header)==crc and n==len(script)-64 and
         zlib.crc32(script[64:])==data_crc and script[64:]==be(len(cmd),0)+cmd,"boot.scr")
    expected=be(zlib.crc32(blob))[::-1].hex()
    text=cmd.decode()
    steps=[f"if fatload mmc 0:1 0x10000000 image.ub {len(blob)+1:x};",f'if test "$filesize" = "{len(blob):x}";',
           "if crc32 0x10000000 $filesize 0x12000000;",f"if itest.l *12000000 == {expected};",
           "if setenv verify yes;", "bootm 0x10000000#conf-system-top.dtb","while true; do sleep 60; done"]
    at=[text.index(s) for s in steps]
    need(at==sorted(at) and text.count("bootm ")==1 and "hash sha256" not in text and
         len(blob)<0x02000000,"legacy CRC32 / FIT command text")
    return dict(crc32=f"{zlib.crc32(blob):08x}", le_comparison=expected,
                script=digest(script), scope="bytes and ordered command text, U-Boot not executed")


def pair(release,boot,folder,module,receipt):
    c=read(REPORT/"platform-contract.json")
    b,parts=boot_audit(boot,read(common.board.N3/"hardware.json"))
    need(b["contract_sha256"]==PIN and b["candidate_build_id"]==c["candidate_build_id"] and
         b["sha256"]["FIT"]==sha(folder/"image.ub") and
         b["sha256"]["boot.scr"]==sha(folder/"boot.scr") and
         b["sha256"]["BOOT.BIN"]==release["boot"]["bin_sha256"] and
         parts==release["boot"]["partitions"], "BOOT.BIN / FIT mismatch")
    need(sha(NEW_RUN/"result.json")==NEW_SHA==sha(REPORT/"n4-peer-session.json"), "new XSim binding")
    r=read(NEW_RUN/"result.json")
    plane=NEW_RUN/"plane"
    sources=read(plane/"inputs.json")
    need(joint.identity()==sources["sources"] and sources["preloaded_commands"]==sources["preloaded_returns"]==0 and
         r["peer"]==sources["sources"]["peer_c"] and r["final_e1"] and
         r["simulation_fallbacks"]==0 and r["revoke_writes"]==1 and
         sha(NEW_RUN/"inputs.json")==sources["worker_inputs"],"live peer transport")
    for name,h in r["files"].items():
        need(sha(plane/name)==h,name)
    need(common.batch_agreement(NEW_RUN,r)==release["jobs"] and
         r["tags"]==read(REPORT/"n4-session.json")["tags"],"peer output or terminal mismatches")
    m=read(module/"module.json")
    need(re.fullmatch(r"arm-driver-[0-9]+",m["source"]) and
         sha(module/"bee_matrix2_n3.ko")==m["module_sha256"]==receipt["module_sha256"] and
         len(m["symbol_crc"])==receipt["kernel_module_crc_count"], "installed kernel module input")
    obj=module.parent/m["source"]
    arm=read(obj/"arm-object.json")
    cmd=obj/"commands.json"
    need(arm["commands_sha256"]==sha(cmd) and '"-DBEE4_NORMAL"' in cmd.read_text() and
         arm["kernel"]["arch/arm/boot/zImage"]==receipt["kernel"] and
         arm["generated"]["n4_profile.h"]==read(REPORT/"n4-sideband.json")["profile"],"kernel inputs")
    for name,h in r["peer"].items():
        need(arm["source"][name]==h==sha(plane/"board"/name),name)
    return dict(boot=boot.name,fit=folder.name,module=module.name,arm=obj.name,parts=parts,
                profile=arm["generated"]["n4_profile.h"],source=arm["source"],
                boot_receipt=sha(boot/"boot-review.json"),arm_receipt=sha(obj/"arm-object.json"),
                module_receipt=sha(module/"module.json"),xsim_new_transport=NEW_SHA,
                provider_executed=False,physical=common.event_summary(plane))


def check(folder,boot,module):
    release=common.review()
    blob,chosen=parts(folder)
    dt=audit_device(fdt(chosen["fdt"]))
    receipt=read(folder/"inspection.json")
    previous=read(common.board.N3/"boot-05-fit-05.json")["linux"]
    need(receipt["contract_sha256"]==PIN and receipt["build_match_only"]=="0x4a340301" and
         receipt["batch_sha256"]==common.BATCH_SHA and receipt["route_sha256"]==common.side.ROUTE and
         all(receipt[k] is False for k in ("deployable","platform_granted","hardware_executed",
                                           "user_accepted","load_on_boot")) and
         digest(chosen["kernel"])==previous["kernel"] and receipt["rollback"]==previous["rollback"] and
         receipt["rollback_zip"]==previous["rollback_zip"],"FIT pairing")
    for name in ("image.ub","system.dtb","zImage","ramdisk.cpio.gz","boot.scr","boot.cmd"):
        need(sha(folder/name)==receipt["package"][name],name)
    files=cold_files(chosen["ramdisk"])
    need(set(files)==set(receipt["added"]) and not any(k.endswith(".result") for k in files),"rootfs selection")
    binding=json.loads(files["n4/binding.json"])
    need(all(receipt[k]==v for k,v in binding.items()) and
         digest(files["bee-matrix-worker"])==receipt["worker_sha256"] and
         digest(files["bee_matrix2_n3.ko"])==receipt["module_sha256"] and
         previous["vermagic"].encode() in files["bee_matrix2_n3.ko"] and
         PIN.encode() in files["bee_matrix2_n3.ko"],"module, worker and kernel")
    for k,h in read(common.BATCH/"manifest.json")["files"].items():
        need(digest(files["n4/"+k])==h,k)
    outputs="".join(j["expected_i32le_sha256"]+"  "+j["label"]+".result\n" for j in release["jobs"])
    need(files["n4/output.sha256"]==outputs.encode(),"INT32 output list")
    need(files["n4-run"]==(common.side.PEER/"ports/zynq/mai2_n3/n4-run.sh").read_bytes(),"manual runner")
    return dict(status="N4_FIT_BYTES_ONLY", contract=PIN, deployable=False, user_accepted=False,
                hardware_executed=False, boot_candidate=release["boot"]["bin_sha256"], dt=dt,
                paired=pair(release,boot,folder,module,receipt),fit=digest(blob), component={k:digest(v) for k,v in chosen.items()},
                script=script_check(folder,blob), binding=binding, inspection=sha(folder/"inspection.json"),
                rootfs={k:digest(v) for k,v in files.items()}, checker=sha(Path(__file__)),
                excluded=["installed bytes","U-Boot and actual DT","kernel execution and allocation",
                          "runtime lease, device clocks, DMA, GPIO, IRQ and E1"])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fit",help="exact N4 FIT directory name, e.g. fit-01")
    group.add_argument("--check-old-exclusion",action="store_true")
    parser.add_argument("--boot")
    parser.add_argument("--module")
    args=parser.parse_args()
    if args.check_old_exclusion:
        raw,chosen=parts(BEE/"build/n3/fit-05")
        try:
            audit_device(fdt(chosen["fdt"]))
        except ValueError as e:
            need(str(e)=="matrix node is not enabled","unexpected reason")
            print(json.dumps(dict(old_fit=digest(raw),excluded=True,reason=str(e))))
        else:
            raise ValueError("N3 disabled-node FIT was accepted")
    else:
        need(re.fullmatch(r"fit-[a-z0-9-]+",args.fit),"explicit local FIT")
        need(re.fullmatch(r"boot-[0-9]+",args.boot or "") and
             re.fullmatch(r"module-driver-[0-9]+",args.module or ""),"explicit peer boot and module")
        base=common.side.PEER/"build/n4"
        print(json.dumps(check(base/args.fit,base/args.boot,base/args.module),sort_keys=True,indent=2))
