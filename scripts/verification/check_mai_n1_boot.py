"""Independent byte checks for the four local Zynq N1 boot partitions, without running a boot utility."""
from pathlib import Path
import argparse
import hashlib
import json
import struct
import sys
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"build"))
import pair_mai_n1 as joint

n, require, bee = joint.n, joint.require, joint.bee
base = bee/"build/n1/boot-01"
boot_binding = bee/"build/n1/boot-binding.json"


def elf_loads(path, address, entry, blob):
    elf = path.read_bytes()
    h = struct.unpack_from("<16s2H5I6H",elf)
    require(elf[:6] == b"\x7fELF\x01\x01" and h[2] == 40 and h[4] == entry and h[9] == 32, "ELF32 ARM")
    packed = bytearray(len(blob))
    segments = []
    end = 0
    for i in range(h[10]):
        kind, src, _, phys, size, mem, _, _ = struct.unpack_from("<8I", elf, h[5]+i*h[9])
        if kind != 1 or not size:
            continue
        off = phys-address
        require(end <= off and off+size <= len(blob) and size <= mem and src+size <= len(elf), "PT_LOAD")
        packed[off:off+size] = elf[src:src+size]
        segments.append(dict(physical_address=phys, file_bytes=size))
        end = off+size
    require(segments and end == len(blob) and packed == blob, path.name)
    return segments


def inspect():
    hw = n.read(n.rep/"hardware.json")
    anchor = n.read(boot_binding)
    verify = joint.verify
    require(hw["candidate_build_id"] == "0x4a340101" and
            not anchor["hardware_executed"] and not anchor["deployable"] and not anchor["user_accepted"],
            "offline N1")
    for role in ("interface", "worker_inputs", "hardware", "bitstream", "xsa"):
        verify(n.root/anchor[role]["path"], anchor[role])
    for key in ("xsa", "bitstream"):
        verify(base/Path(hw[key]["path"]).name, hw[key])
    verify(base/"fsbl.elf", anchor["fsbl"])
    require(anchor["ps"]["ps7_init_c"] == hw["ps7_init_sha256"]["ps7_init.c"] and
            anchor["ps"]["hwh"] == hw["hwh_sha256"] and anchor["ps"]["bit_embedded"] is False
            and anchor["actual_hwh"]["bit_embedded"] is True and
            {k:v for k,v in anchor["ps"].items() if k != "bit_embedded"} ==
            {k:v for k,v in anchor["actual_hwh"].items() if k != "bit_embedded"}, "PS")
    boot = (base/"BOOT.BIN").read_bytes()
    header = struct.unpack_from("<11I", boot, 0x20)
    require(header[:2] == (0xaa995566, 0x584c4e58) and sum(header)&0xffffffff == 0xffffffff, "BOOT header")
    table = struct.unpack_from("<I", boot, 0x9c)[0]
    end = table+4*64
    parts = {}
    for i, name in enumerate(("fsbl.elf", "navigator_mai_j3.bit", "u-boot.elf", "control.dtb")):
        row = struct.unpack_from("<16I",boot,table+64*i)
        require(sum(row)&0xffffffff == 0xffffffff and row[0] == row[1] == row[2] > 0, name+" PHT")
        pos, size = 4*row[5], 4*row[1]
        require(end <= pos and pos+size <= len(boot), "partition bounds")
        end = pos+size
        data = boot[pos:end]
        parts[name] = dict(offset=pos, length=size, data_sha256=hashlib.sha256(data).hexdigest(),
                           input=joint.file(base/name), load=row[3], entry=row[4], attributes=row[6])
        if i in (0,2):
            require(row[6] == 0x10, "PS partition")
            parts[name]["segments"] = elf_loads(base/name,row[3],row[4],data)
            if i==0:
                require(header[4:9] == (pos,size,row[3],row[4],size), "FSBL header")
        elif i==1:
            raw = (base/name).read_bytes()
            info = n.package.bit_identity(raw)
            require(info == hw["configuration"] and row[6] == 0x20, "N1 PL partition")
            payload = raw[-info["bytes"]:]
            require(len(payload)%4 == 0, "configuration words")
            swapped = bytearray(len(payload))
            for lane in range(4):
                swapped[lane::4] = payload[3-lane::4]
            require(data == swapped+struct.pack("<I",0x20000000), "configuration or trailing word")
            parts[name].update(payload_sha256=info["payload_sha256"], extra_le_word="0x20000000")
        else:
            dt = (base/name).read_bytes()
            require(row[3]==0x100000 and row[6]==0x13 and struct.unpack_from(">II",dt)==(0xd00dfeed,len(dt))
                    and data==dt+bytes((-len(dt))%4), "control DTB")
    require(end==len(boot),"BOOT extent")
    script = (base/"boot.scr").read_bytes()
    magic, hcrc, _, length, _, _, dcrc = struct.unpack_from(">7I", script)
    require(magic==0x27051956 and length==len(script)-64 and
            zlib.crc32(script[:4]+bytes(4)+script[8:64])==hcrc and zlib.crc32(script[64:])==dcrc and
            b"fitimage_name=image.ub" in script and b"bootm 0x10000000" in script, "boot script CRC/target")
    return dict(boot=joint.file(base/"BOOT.BIN"), script=joint.file(base/"boot.scr"), partitions=parts,
                xsa=joint.file(base/"navigator_mai_j3.xsa"), bee_binding=joint.file(boot_binding),
                candidate_build_id=hw["candidate_build_id"], deployable=False, board_tested=False,
                scope="local byte comparison including ELF PT_LOAD; excludes boot execution and media contents")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    file = n.rep/"boot-check.json"
    data = n.encode(inspect())
    if args.record:
        with file.open("xb") as f:
            f.write(data)
    require(file.read_bytes() == data, "boot evidence mismatch")
    print("N1_BOOT_BYTES_OK", n.sha(file), "deployable=false")
