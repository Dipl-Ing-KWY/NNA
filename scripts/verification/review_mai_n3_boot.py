#!/usr/bin/env python3
"""Second, read-only check of the peer's offline Zynq packaging, from bytes."""
from pathlib import Path
import argparse
import gzip
import hashlib
import json
import re
import struct
import zlib
import zipfile

ROOT=Path(__file__).resolve().parents[2]
REPORT=ROOT/"reports/J4/20261215-board"
BEE=ROOT.parent/"Bienenstock-J4-N3"
BUILDS=BEE/"build/n3"
PIN="e77ad017bd9c029008dc0d138aa3bb0f68fadc48072927b3b4bc5a3f1033dd55"


def need(ok,key):
    if not ok:
        raise ValueError(key)


def digest(x):
    return hashlib.sha256(x if isinstance(x,bytes) else x.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def fdt(blob):
    # Minimal reader for the generated FIT and its embedded device tree.
    magic,total,off,strings,_,_,_,_,sz_strings,sz_struct=struct.unpack_from(">10I",blob)
    need(magic==0xd00dfeed and total<=len(blob) and strings+sz_strings<=total,"FDT header")
    end=off+sz_struct
    tree,stack={},[]
    while off<end:
        tag=struct.unpack_from(">I",blob,off)[0]
        off+=4
        if tag==1:
            stop=blob.index(b"\0",off,end)
            stack.append(blob[off:stop].decode("ascii"))
            off=(stop+4)&~3
            k="/".join(stack)
            need(k not in tree,"duplicate node")
            tree[k]={}
        elif tag==2:
            stack.pop()
        elif tag==3:
            n,idx=struct.unpack_from(">II",blob,off)
            off+=8
            need(idx<sz_strings and off+n<=end,"FDT property")
            a=strings+idx
            name=blob[a:blob.index(b"\0",a,strings+sz_strings)].decode("ascii")
            node=tree["/".join(stack)]
            need(name not in node,"duplicate property")
            node[name]=blob[off:off+n]
            off=(off+n+3)&~3
        elif tag==4:
            continue
        elif tag==9:
            need(not stack,"FDT unbalanced")
            return tree
        else:
            raise ValueError("unexpected FDT token")
    raise ValueError("missing FDT end")


def appended(blob):
    entries={}
    data=gzip.decompress(blob)
    off=0
    while off+110<=len(data):
        hdr=data[off:off+110]
        need(hdr[:6] in (b"070701",b"070702"),"newc header")
        size=int(hdr[54:62],16)
        n=int(hdr[94:102],16)
        off+=110
        name=data[off:off+n-1].decode("utf-8")
        off=(off+n+3)&~3
        if name=="TRAILER!!!":
            return entries
        if name.split("/")[-1] in ("bee_matrix2_n3.ko","bee-matrix-worker","bee-n3-inspection.json"):
            need(name not in entries and off+size<=len(data),"cpio bounds")
            entries[name]=digest(data[off:off+size])
        off=(off+size+3)&~3
    raise ValueError("no initramfs trailer")


def boot_audit(folder,hw):
    boot=read(folder/"boot-review.json")
    boot_bin=(folder/"BOOT.BIN").read_bytes()
    need(boot["hardware_sha256"]==PIN and boot["sha256"]["XSA"]==hw["xsa"]["sha256"] and
         boot["sha256"]["BOOT.BIN"]==digest(boot_bin) and not boot["deployable"],"boot pin")
    need(struct.unpack_from("<II",boot_bin,0x20)==(0xaa995566,0x584c4e58),"Zynq header")
    table=struct.unpack_from("<I",boot_bin,0x9c)[0]
    parts=[]
    names=["fsbl.elf","navigator_mai_n3.bit","u-boot.elf","control.dtb"]
    end=0
    for i,name in enumerate(names):
        ph=struct.unpack_from("<16I",boot_bin,table+64*i)
        need(sum(ph)&0xffffffff==0xffffffff and ph[0]==ph[1]==ph[2]>0,"partition header")
        base=ph[5]*4
        need(base>=end,"overlap")
        end=base+ph[0]*4
        need(end<=len(boot_bin),"partition overflow")
        body=boot_bin[base:end]
        original=(folder/name).read_bytes()
        desc=boot["partitions"][i]
        need(desc["name"]==name and digest(original)==desc["file_sha256"] and
             digest(body)==desc["payload_sha256"],"partition "+name)
        if name.endswith(".elf"):
            need(original[:6]==b"\x7fELF\x01\x01","ARM ELF32")
            ptr=struct.unpack_from("<I",original,28)[0]
            size,count=struct.unpack_from("<HH",original,42)
            segments=0
            for h in range(count):
                typ,src,_,addr,n,_,_,_=struct.unpack_from("<8I",original,ptr+size*h)
                if typ==1 and n:
                    pos=addr-ph[3]
                    need(pos>=0 and pos+n<=len(body) and body[pos:pos+n]==original[src:src+n],"load segment")
                    segments+=1
            need(segments>0,"ELF loads")
        elif name.endswith(".bit"):
            need(digest(original)==hw["bitstream"]["sha256"],"wrong PL")
            # Bootgen transforms the raw configuration stream by 32-bit byte reversal.
            start=original.index(b"\xff"*32+b"\x00\x00\x00\xbb")
            stream=original[start:]
            need(start>4 and original[start-5]==0x65 and
                 struct.unpack_from(">I",original,start-4)[0]==len(stream) and len(stream)%4==0,"bit header")
            need(all(body[j:len(stream):4]==stream[3-j::4] for j in range(4)) and
                 len(body)-len(stream)==4,"BOOT.BIN differs from routed configuration")
        else:
            need(ph[3]==0x100000 and body.startswith(original),"control DT")
        parts.append(dict(file=name,file_sha256=digest(original),offset=base,physical_bytes=len(body),
                          payload_sha256=digest(body)))
    need(not any(struct.unpack_from("<15I",boot_bin,table+256)),"additional partitions")
    return boot,parts


def linux_audit(fit,mod,hw):
    m=read(fit/"inspection.json")
    for p,d in m["package"].items():
        need(digest(fit/p)==d,p)
    need(not any(m[k] for k in ("deployable","load_on_boot","platform_granted","hardware_executed")) and
         m["contract_sha256"]==hw["interface_sha256"] and m["build_match_only"]==hw["candidate_build_id"],"inspection")
    images=fdt((fit/"image.ub").read_bytes())
    default=images["/configurations"]["default"].rstrip(b"\0").decode()
    cfg=images["/configurations/"+default]
    for key,p in (("kernel","zImage"),("fdt","system.dtb"),("ramdisk","ramdisk.cpio.gz")):
        path="/images/"+cfg[key].rstrip(b"\0").decode()
        need(images[path]["data"]==(fit/p).read_bytes() and
             images[path+"/hash-1"]["algo"]==b"sha256\0" and
             images[path+"/hash-1"]["value"].hex()==m["package"][p],key)
    dt=fdt((fit/"system.dtb").read_bytes())
    node,=[p for p in dt if p.endswith("/matrix@43c00000")]
    dev=dt[node]
    need(dev["compatible"]==hw["device"]["compatible_candidate"].encode()+b"\0" and
         dev["status"]==b"disabled\0" and dev["reg"]==struct.pack(">II",0x43c00000,4096) and
         dev["interrupts"]==struct.pack(">III",0,31,4) and "dma-coherent" not in dev,"disabled PL DT")
    entries=appended((fit/"ramdisk.cpio.gz").read_bytes())
    module=read(mod/"module.json")
    ko=mod/"bee_matrix2_n3.ko"
    need(digest(ko)==module["module_sha256"]==m["module_sha256"] and
         len(entries)==3 and m["worker_sha256"] in entries.values() and digest(ko) in entries.values(),"initramfs")
    arm=BUILDS/module["source"]/"arm-object.json"
    arm_data=read(arm)
    need(arm_data["kernel"]["arch/arm/boot/zImage"]==m["kernel"] and
         module["vermagic"].encode() in ko.read_bytes(),"module and kernel")
    script=(fit/"boot.scr.review").read_bytes()
    command=(fit/"boot.cmd.review").read_bytes()
    header=bytearray(script[:64])
    magic,crc,_,n,_,_,data_crc=struct.unpack_from(">7I",header)
    header[4:8]=bytes(4)
    need(magic==0x27051956 and zlib.crc32(header)==crc and n==len(script)-64 and
         zlib.crc32(script[64:])==data_crc and script[72:72+len(command)]==command and
         digest(fit/"image.ub").encode() in command,"review script binding")
    return dict(directory=fit.as_posix(),module_directory=mod.as_posix(),kernel=m["kernel"],
                fit_payloads=m["package"],node=node,status="disabled",initramfs=entries,
                adapter_source={k:v for k,v in arm_data["source"].items() if k.startswith("bee_board")},
                vermagic=module["vermagic"],module_crc=m["kernel_module_crc_count"],
                inspected_module=digest(ko),worker=m["worker_sha256"],rollback=m["rollback"],
                rollback_zip=m["rollback_zip"],receipt=digest(fit/"inspection.json"),
                module_receipt=digest(mod/"module.json"),arm_receipt=digest(arm))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("boot","fit","module"):
        parser.add_argument("--"+name,required=True)
    parser.add_argument("--transport",default="transport")
    opt=parser.parse_args()
    need(all(re.fullmatch(r"[a-z0-9_-]+",s) for s in vars(opt).values()),"profile")
    hw=read(REPORT/"hardware.json")
    need(digest(REPORT/"hardware.json")==PIN and not hw["deployable"],"hardware")
    bit=ROOT/hw["bitstream"]["path"]
    xsa=ROOT/hw["xsa"]["path"]
    with zipfile.ZipFile(xsa) as z:
        need(digest(xsa)==hw["xsa"]["sha256"] and z.read(bit.name)==bit.read_bytes(),"PL pair")
    peer=read(BEE/"reports/J4/20261215-board/ps-intake.json")
    need(peer["preview_sha256"]==hw["ps_preview"]["sha256"] and
         peer["matching_n1_ps_init"]==hw["ps7_init_sha256"] and peer["hwh"]==hw["hwh_sha256"],"PS match")
    boot,parts=boot_audit(BUILDS/opt.boot,hw)
    linux=linux_audit(BUILDS/opt.fit,BUILDS/opt.module,hw)
    transport_path=REPORT/(opt.transport+".json")
    transport=read(transport_path)
    need(linux["adapter_source"]==transport["peer_c"], "kernel adapter differs from XSim transport")
    need(boot["sha256"]["FIT"]==linux["fit_payloads"]["image.ub"], "boot receipt references a different FIT")
    need(not any(transport[k] for k in ("deployable","production_authority","kernel","hardware_executed")),
         "unrecognized transport evidence class")
    receipt=dict(status="HOLD",deployable=False,hardware_executed=False,user_accepted=False,
                 scope="Binary byte checks only. Disabled inspection image. No external grants, no CPU/DDR evidence.",
                 platform_contract=hw["interface_sha256"],hardware_sha256=PIN,build_id=hw["candidate_build_id"],
                 boot_path=(BUILDS/opt.boot/"BOOT.BIN").as_posix(),boot_review=digest(BUILDS/opt.boot/"boot-review.json"),
                 boot_bin=boot["sha256"]["BOOT.BIN"],bitstream=hw["bitstream"],xsa=hw["xsa"],
                 partitions=parts,pl_payload_bytes=len(bit.read_bytes())-128,linux=linux,
                 boot_receipt_fit_matches=boot["sha256"]["FIT"]==linux["fit_payloads"]["image.ub"],
                 same_as_transport_source=linux["adapter_source"]==transport["peer_c"],
                 transport_receipt=digest(transport_path),transport_file=transport_path.name,
                 boot_script_review_only=True,linux_authorized=False,verification_script=digest(Path(__file__)))
    print(json.dumps(receipt,sort_keys=True,indent=2))


if __name__=="__main__":
    main()
