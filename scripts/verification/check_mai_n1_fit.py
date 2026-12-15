"""Verify the paired FIT, disabled device and included module by reading local bytes only."""
from pathlib import Path
import gzip
import hashlib
import json
import struct
import argparse
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'build'))
import pair_mai_n1 as joint

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT/"reports/J4/20261215-normal"


def need(ok, what):
    if not ok:
        raise ValueError(what)


def fdt(data):
    magic, size, pos, names, _, _, _, _, names_len, length = struct.unpack_from(">10I", data)
    need(magic == 0xd00dfeed and size == len(data) and names+names_len <= size and pos+length <= size, "FDT")
    end = pos+length
    tree, stack = {}, []
    while pos < end:
        token, = struct.unpack_from(">I",data,pos)
        pos += 4
        if token == 1:
            stop = data.index(b"\0",pos,end)
            stack.append(data[pos:stop].decode("ascii"))
            pos = (stop+4)&~3
            node = "/".join(stack)
            need(node not in tree, "duplicate node")
            tree[node] = {}
        elif token == 2:
            stack.pop()
        elif token == 3:
            n, offset = struct.unpack_from(">II",data,pos)
            pos += 8
            need(offset < names_len and pos+n <= end, "property bounds")
            key = data[names+offset:data.index(b"\0",names+offset,names+names_len)].decode("ascii")
            props = tree["/".join(stack)]
            need(key not in props, "duplicate property")
            props[key] = data[pos:pos+n]
            pos = (pos+n+3)&~3
        elif token == 9:
            need(not stack, "unterminated FDT node")
            return tree
        else:
            need(token==4,token)
    raise ValueError("missing FDT end")


def members(blob):
    # newc CPIO. Only compare file names, metadata and data in memory.
    data = gzip.decompress(blob)
    pos, result = 0, {}
    while True:
        need(data[pos:pos+6] in (b"070701", b"070702"), "initramfs format")
        fields = [int(data[i:i+8],16) for i in range(pos+6,pos+110,8)]
        mode, size, namelen = fields[1], fields[6], fields[11]
        pos += 110
        need(namelen>0 and data[pos+namelen-1]==0, "initramfs pathname")
        name = data[pos:pos+namelen-1].decode("utf-8").removeprefix("./")
        pos = (pos+namelen+3)&~3
        if name == "TRAILER!!!":
            need(not any(data[pos:]), "unexpected second archive")
            return result
        need(name not in result and pos+size<=len(data), name)
        result[name] = (mode, data[pos:pos+size])
        pos = (pos+size+3)&~3


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def verify():
    receipt = REPORT/"paired-manifest.json"
    pair = json.loads(receipt.read_bytes())
    files = pair["linux_candidate"]["files"]
    need(pair["candidate_build_id"]=="0x4a340101" and pair["paired_archive_verified"]
         and pair["deployable"] is False, "offline pair")

    def get(name):
        p = Path(files[name]["path"])
        need(p.resolve().is_relative_to(ROOT.parent/"Bienenstock-J4-N1"), p)
        blob = p.read_bytes()
        need(digest(blob) == files[name]["sha256"], name)
        return blob

    image = fdt(get("image.ub"))
    default = image["/configurations"]["default"].rstrip(b"\0").decode()
    config = image["/configurations/"+default]
    content = {}
    for prop, name in (("kernel","zImage"),("fdt","system.dtb"),("ramdisk","ramdisk.cpio.gz")):
        path = "/images/"+config[prop].rstrip(b"\0").decode()
        part = image[path]
        entry = image[path+"/hash-1"]
        blob = get(name)
        need(part["data"] == blob and entry["algo"]==b"sha256\0" and
             entry["value"].hex()==digest(blob), name+" FIT")
        content[name] = dict(node=path,sha256=digest(blob),bytes=len(blob))
    tree = fdt(get("system.dtb"))
    node = tree["/axi/matrix@43c00000"]
    ramdisk = members(get("ramdisk.cpio.gz"))
    target = "/axi/matrix@43c00000"
    device = pair["device"]
    need(node["status"]==b"disabled\0" and node["compatible"]==device["compatible_candidate"].encode()+b"\0" and
         struct.unpack(">2I",node["reg"])==(int(device["base"],0),device["size_bytes"]) and
         list(struct.unpack(">3I",node["interrupts"]))==device["irq"]["dt_interrupts"] and
         node["clock-names"]==b"s_axi_aclk\0", "node binding")
    src = pair["offline_inputs"]["ge_ps_rollback"]["image.ub"]
    compressed = Path(src["path"]).read_bytes()
    need(digest(compressed)==src["sha256"], "GE_PS FIT")
    old = fdt(compressed)
    need(old[content["zImage"]["node"]]["data"]==get("zImage"), "kernel bytes")
    baseline = fdt(old[content["system.dtb"]["node"]]["data"])
    need(target not in baseline and {k:v for k,v in tree.items() if k!=target}==baseline, "other DT nodes")
    saved = members(old[content["ramdisk.cpio.gz"]["node"]]["data"])
    extras = {"bee_matrix2_n1.ko","mai2-probe"}
    need(set(ramdisk)-set(saved)==extras and all(ramdisk[k]==v for k,v in saved.items()),
         "original initramfs entries or modes changed")
    module = get("bee_matrix2_n1.ko")
    need(ramdisk["bee_matrix2_n1.ko"][1]==module and b"vermagic=6.12.40-xilinx-bee-geps1 " in module,
         "driver file and kernel release")
    for name in extras:
        data = ramdisk[name][1]
        need(data[:6]==b"\x7fELF\x01\x01" and struct.unpack_from("<H",data,18)==(40,), "ARM ELF")
    boot = json.loads((REPORT/"boot-check.json").read_bytes())
    for name, f in {"BOOT.BIN":boot["boot"], "boot.scr":boot["script"],
                    **{k:v["input"] for k,v in boot["partitions"].items()}}.items():
        need(digest(get(name))==f["sha256"], "paired BOOT member "+name)
    evidence = joint.bind(joint.bee/"build/n1/independent-pack/linux-candidate.json")
    other = evidence["linux_candidate"]
    official = pair["linux_candidate"]
    need(evidence["paired_archive_verified"] and other["manifest"]["sha256"] == official["manifest"]["sha256"]
         and other["files"] == official["files"], "independent archive disagrees")
    return dict(independent_archive=other["archive"], shared_linux_manifest=official["manifest"]["sha256"],
                paired_manifest_sha256=digest(receipt.read_bytes()), fit_configuration=default,
                fit_members=content, node=target, status="disabled", compatible=device["compatible_candidate"],
                reg=[device["base"],device["size_bytes"]], irq=device["irq"]["dt_interrupts"],
                original_dt_nodes=len(baseline), kernel_unchanged=True, original_cpio_modes_and_contents=len(saved),
                ramdisk_additions={k:digest(ramdisk[k][1]) for k in sorted(extras)}, deployable=False,
                scope="static FIT, DT node and CPIO bytes; no kernel boot or device access")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--record",action="store_true")
    args = p.parse_args()
    file = REPORT/"linux-check.json"
    blob = (json.dumps(verify(), indent=2, sort_keys=True)+"\n").encode()
    if args.record:
        with file.open("xb") as f:
            f.write(blob)
    need(file.read_bytes()==blob, "FIT evidence drift")
    print("N1_FIT_OK", digest(blob), "deployable=false")
