#!/usr/bin/env python3
"""Independent MAI v2 contract and golden verifier (standard library only)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import sys
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BUNDLE = ROOT / "contracts" / "mai_v2"
SOURCE_FIXTURES = ROOT / "reports" / "P7-001" / "20261201-u2-t5-byte-02"
P7_VERIFIED = ROOT / "reports" / "P7-003" / "20261213-w3d-psgap" / "verified.json"
LOCKED_FIXTURE_SHA = {
    "p1": ("7a6034fa5fb4f3fdf197a23fff9330764efcaa7582feb28678ad8d7a44a9f558",
           "82f9dd274b298967f2bac24a44be2e8e792a11b43cf518ffec872bc75208f646",
           "8c57825ce509ba9c142662fcc1e82ecfa6342996702629a348ff5a9cd71aaab6"),
    "p2": ("0bf74a4774196a8363057e8e89e73da4f7582cf82a2aa1ebf35b906b993c8a0c",
           "3666fad16d5093df478272dabbde67d0745824bea90d5e17b090327bc1c8b8e3",
           "7a43e98330d44143f1725f88043c0c5b6a7670f2d8865105b8aefef1bf81ddcb"),
}
REQUIRED_CONSTANTS = {
    "MAX_M": 32, "MAX_K": 2432, "MAX_N": 192,
    "BEAT_BYTES": 8, "PANEL_COLS": 16, "OP_GEMM": 1, "OP_GEMV": 2,
}
HEX64 = re.compile(r"^[0-9a-f]{64}$")

class Invalid(Exception):
    pass

def need(ok, message):
    if not ok:
        raise Invalid(message)

def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def read_json(path: Path):
    raw = path.read_bytes()
    need(not raw.startswith(b"\xef\xbb\xbf"), f"BOM forbidden: {path}")
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as e:
        raise Invalid(f"not strict UTF-8: {path}: {e}")
    def pairs(items):
        d = {}
        for k, v in items:
            need(k not in d, f"duplicate JSON key {k!r}: {path}")
            d[k] = v
        return d
    try:
        return json.loads(text, object_pairs_hook=pairs), raw
    except (ValueError, TypeError) as e:
        raise Invalid(f"invalid JSON {path}: {e}")

def safe_rel(s: str) -> PurePosixPath:
    need(isinstance(s, str) and s and "\\" not in s, f"invalid bundle path {s!r}")
    p = PurePosixPath(s)
    need(not p.is_absolute() and all(x not in ("", ".", "..") for x in p.parts), f"unsafe bundle path {s!r}")
    return p

def bpath(root: Path, rel: str) -> Path:
    p = safe_rel(rel)
    return root.joinpath(*p.parts)

def file_bytes(root: Path, rel: str) -> bytes:
    p = bpath(root, rel)
    need(p.is_file(), f"missing file {rel}")
    return p.read_bytes()

def align(x, n):
    return (x + n - 1) // n * n

def signed8(x):
    return x if x < 128 else x - 256

def signed32le(raw: bytes):
    need(len(raw) % 4 == 0, "i32 payload length is not divisible by four")
    return list(struct.unpack("<" + "i" * (len(raw) // 4), raw))

def i32le(values):
    try:
        return struct.pack("<" + "i" * len(values), *values)
    except struct.error as e:
        raise Invalid(f"i32 out of range: {e}")

def derive(case):
    m, k, n, za, pat = (case[x] for x in ("m", "k", "n", "za", "pattern"))
    need(all(type(x) is int for x in (m,k,n,za)) and m > 0 and k > 0 and n > 0, f"invalid dimensions/za in {case['id']}")
    need(0 <= za <= 255, f"Za out of range in {case['id']}")
    need(case["op"] in ("GEMM", "GEMV"), f"invalid op in {case['id']}")
    need(case["op"] != "GEMV" or m == 1, f"GEMV requires M=1 in {case['id']}")
    need(pat in ("mix", "p1", "p2", "positive", "negative", "cancel"), f"unknown pattern {pat!r}")
    if pat in ("p1", "p2"):
        need(m == 32 and n == 192, f"{pat} must use 32xK and Kx192 fixture shape")
    if pat == "cancel":
        need(k == 70528 and m == n == 1 and za == 255, "cancel must be M=N=1,K=70528,Za=255")
    a = bytearray(m*k)
    b = bytearray(k*n)
    for r in range(m):
        base = r*k
        for q in range(k):
            if pat == "mix": x = (73*r + 29*q + 11) % 256
            elif pat in ("positive", "cancel"): x = 0
            elif pat == "negative": x = 255
            else: x = 0
            a[base+q] = x
    if pat in ("p1", "p2"):
        tag = pat
        pa = SOURCE_FIXTURES / f"{tag}.a.bin"
        pb = SOURCE_FIXTURES / f"{tag}.b.bin"
        need(pa.is_file() and pb.is_file(), f"missing frozen source fixture for {pat}")
        source_a, source_b = pa.read_bytes(), pb.read_bytes()
        need(len(source_a) == len(a) and len(source_b) == len(b), f"{pat} dimensions disagree with frozen P7 source")
        a[:] = source_a
        b[:] = source_b
    else:
        for q in range(k):
            for col in range(n):
                if pat == "mix": x = (151*q + 47*col + 128) % 256
                elif pat == "positive": x = 128
                elif pat == "negative": x = 128
                elif pat == "cancel": x = 128 if q < 68096 else 127
                else: x = 0
                b[q*n+col] = x
    return bytes(a), bytes(b)

def calc_tile(a, b, m, k, n, za, m0, k0, n0, tm, tk, tn):
    out = []
    for r in range(tm):
        for c in range(tn):
            acc = 0
            for q in range(tk):
                av = a[(m0+r)*k + (k0+q)] - za
                bv = signed8(b[(k0+q)*n + n0+c])
                acc += av * bv
            out.append(acc)
    return out

def tile_origins(m,k,n,mm,kk,nn):
    # Contract order: m0, n0, k0.
    for m0 in range(0,m,mm):
        for n0 in range(0,n,nn):
            for k0 in range(0,k,kk):
                yield m0,k0,n0,min(mm,m-m0),min(kk,k-k0),min(nn,n-n0)

def pack_a(a,m,k,m0,k0,tm,tk):
    stride=align(tk,8); out=bytearray(tm*stride)
    for r in range(tm):
        src=(m0+r)*k+k0; out[r*stride:r*stride+tk]=a[src:src+tk]
    return bytes(out)

def pack_b(b,k,n,k0,n0,tk,tn):
    # Bpanel-v1 panel-major; K is dense and final panel columns are zero.
    panel_count=(tn+15)//16
    out=bytearray(panel_count*tk*16)
    for j in range(tn):
        global_n=n0+j
        panel=j//16; lane=j%16
        for q in range(tk):
            out[(panel*tk+q)*16+lane]=b[(k0+q)*n+global_n]
    return bytes(out)

def pack_c(vals,tm,tn):
    stride=align(4*tn,8); out=bytearray(tm*stride)
    for r in range(tm):
        out[r*stride:r*stride+4*tn]=i32le(vals[r*tn:(r+1)*tn])
    return bytes(out)

def parse_generated(root, schema, schema_hash):
    constants=schema.get("constants")
    regs=schema.get("registers")
    need(isinstance(constants,dict) and isinstance(regs,list), "schema constants/registers shape invalid")
    need(all(type(v) is int and 0 <= v <= 0xffffffff for v in constants.values()), "constants must be flat u32")
    for k,v in REQUIRED_CONSTANTS.items(): need(constants.get(k)==v, f"required constant {k} must equal {v}")
    names=set(); offsets=set()
    for r in regs:
        need(isinstance(r,dict) and isinstance(r.get("name"),str) and re.fullmatch(r"[A-Z][A-Z0-9_]*",r["name"]), "invalid register entry/name")
        need(r["name"] not in names, f"duplicate register name {r['name']}")
        names.add(r["name"])
        off=r.get("offset")
        need(type(off) is int and 0 <= off <= 0xffffffff and off % 4 == 0, f"invalid register offset {r['name']}")
        need(off not in offsets, f"duplicate register offset {off:#x}")
        offsets.add(off)
        need(isinstance(r.get("access"),str) and r["access"], f"missing register access for {r['name']}")
    h=file_bytes(root,"generated/mai_v2.h").decode("ascii")
    sv=file_bytes(root,"generated/mai_v2_pkg.sv").decode("ascii")
    cdef={}
    for nm,val in re.findall(r"^\s*#define\s+(MAI_[A-Z0-9_]+)\s+(0x[0-9a-fA-F]{8})u\s*$",h,re.M):
        need(nm not in cdef,f"duplicate C constant {nm}"); cdef[nm]=int(val,16)
    csha=re.findall(r'^\s*#define\s+MAI_SCHEMA_SHA256\s+"([0-9a-f]{64})"\s*$',h,re.M)
    cversion=re.findall(r'^\s*#define\s+MAI_CONTRACT_VERSION\s+"([^"]+)"\s*$',h,re.M)
    svdef={}
    for nm,val in re.findall(r"^\s*localparam\s+logic\s+\[31:0\]\s+(MAI_[A-Z0-9_]+)\s*=\s*32'h([0-9a-fA-F]{8})\s*;\s*$",sv,re.M|re.I):
        need(nm not in svdef,f"duplicate SV constant {nm}"); svdef[nm]=int(val,16)
    svsha=re.findall(r"^\s*localparam\s+logic\s+\[255:0\]\s+MAI_SCHEMA_SHA256\s*=\s*256'h([0-9a-f]{64})\s*;\s*$",sv,re.M|re.I)
    expected={f"MAI_{n}":v for n,v in constants.items()}
    expected.update({f"MAI_REG_{r['name']}":r["offset"] for r in regs})
    digest_bytes=bytes.fromhex(schema_hash)
    expected.update({f"MAI_HASH_LE{i}":int.from_bytes(digest_bytes[i*4:(i+1)*4],"little") for i in range(8)})
    descriptor_words=[r["name"][2:] for r in regs if r["name"].startswith("D_")]
    for i,name in enumerate(descriptor_words): expected[f"MAI_DW_{name}"]=i
    for i,name in enumerate(schema.get("user_record",{}).get("words",[])):
        expected[f"MAI_UW_{name}"]=i
    need(cdef==expected,f"C definitions differ from schema: got={cdef!r} expected={expected!r}")
    need(svdef==expected,f"SV definitions differ from schema: got={svdef!r} expected={expected!r}")
    c_names=set(re.findall(r"^\s*#define\s+(MAI_[A-Z0-9_]+)\b",h,re.M))
    need(c_names==set(expected)|{"MAI_SCHEMA_SHA256","MAI_CONTRACT_VERSION"},"C has malformed or unexpected MAI definitions")
    sv_names=set(re.findall(r"^\s*localparam\s+logic\s+\[[^]]+\]\s+(MAI_[A-Z0-9_]+)\b",sv,re.M|re.I))
    need(sv_names==set(expected)|{"MAI_SCHEMA_SHA256"},"SV has malformed or unexpected MAI localparams")
    need(len(csha)==1 and csha[0]==schema_hash, "C MAI_SCHEMA_SHA256 missing/incorrect")
    need(len(cversion)==1 and cversion[0]==schema.get("version"), "C MAI_CONTRACT_VERSION missing/incorrect")
    need(len(svsha)==1 and svsha[0].lower()==schema_hash, "SV MAI_SCHEMA_SHA256 missing/incorrect")

def check_manifest(root):
    schema, schema_raw=read_json(root/"schema.json")
    need(schema_raw.endswith(b"\n") and b"\r" not in schema_raw,"schema.json must be LF UTF-8 with final LF and no CR")
    manifest, _=read_json(root/"manifest.json")
    digest=sha(schema_raw)
    need(isinstance(manifest,dict) and manifest.get("schema_sha256")==digest,"manifest schema_sha256 mismatch")
    need(isinstance(manifest.get("version"),str) and manifest["version"]==schema.get("version"),"manifest/schema version mismatch")
    files=manifest.get("files")
    need(isinstance(files,dict),"manifest files must be mapping")
    listed=set()
    for rel,expected in files.items():
        p=safe_rel(rel); key=p.as_posix()
        need(key not in listed,"duplicate manifest path"); listed.add(key)
        need(isinstance(expected,str) and HEX64.fullmatch(expected),f"invalid manifest hash for {key}")
        payload=file_bytes(root,key)
        need(sha(payload)==expected,f"manifest hash mismatch: {key}")
    actual=set()
    for p in root.rglob("*"):
        if p.is_file():
            rel=p.relative_to(root).as_posix()
            if rel=="manifest.json" or rel.lower().endswith((".md",".txt")):
                continue
            actual.add(rel)
    need(actual==listed,f"manifest coverage mismatch; unlisted={sorted(actual-listed)}, missing={sorted(listed-actual)}")
    need("schema.json" in listed,"manifest must cover schema.json")
    return schema,digest

def check_cases(root,schema,schema_hash):
    golden=schema.get("golden")
    need(isinstance(golden,dict) and isinstance(golden.get("cases"),list),"schema golden.cases missing")
    fixtures=golden.get("fixtures",{})
    need(isinstance(fixtures,dict),"golden.fixtures must be mapping")
    index, _=read_json(root/"golden"/"index.json")
    need(index.get("schema_sha256")==schema_hash,"golden index schema hash mismatch")
    cases=index.get("cases")
    need(isinstance(cases,list) and len(cases)==len(golden["cases"]),"index cases count mismatch")
    ids=set()
    maxm=schema["constants"]["MAX_M"]; maxk=schema["constants"]["MAX_K"]; maxn=schema["constants"]["MAX_N"]
    expected_files={"schema.json","generated/mai_v2.h","generated/mai_v2_pkg.sv","golden/index.json"}
    # Frozen P7 output SHA values are a separate historical oracle, independent of this bundle.
    verified, _ = read_json(P7_VERIFIED)
    p7_outputs={}
    for pair in verified.get("pairs",[]):
        for item in pair.get("ddr",[]):
            p7_outputs[item.get("name")]=item.get("golden_payload_sha256")
    for src,entry in zip(golden["cases"],cases):
        need(isinstance(src,dict),"case must be object")
        cid=src.get("id")
        need(isinstance(cid,str) and re.fullmatch(r"[A-Za-z0-9_-]+",cid) and cid not in ids,"invalid/duplicate case id")
        ids.add(cid)
        for key in ("id","op","m","k","n","za","pattern"):
            need(entry.get(key)==src.get(key),f"index source fields disagree for {cid}.{key}")
        m,k,n,za,pat=(src[x] for x in ("m","k","n","za","pattern"))
        need(all(type(x) is int for x in (m,k,n,za)) and min(m,k,n)>0 and max(m,k,n)<=0xffffffff and 0<=za<=255,f"invalid case dimensions/Za: {cid}")
        need(src["op"] in ("GEMM","GEMV") and (src["op"]!="GEMV" or m==1),f"invalid op/M: {cid}")
        need(src["op"]=="GEMM" or m==1,f"GEMV M != 1: {cid}")
        a,b=derive(src)
        need(len(a)==m*k and len(b)==k*n,"internal source generation size mismatch")
        if pat in ("p1","p2"):
            f=fixtures.get(pat)
            need(isinstance(f,dict),f"missing {pat} fixture hashes")
            for key,raw in (("a_sha256",a),("b_sha256",b)):
                need(f.get(key)==sha(raw),f"{pat} {key} mismatch")
            locked=LOCKED_FIXTURE_SHA[pat]
            need(sha(a)==locked[0] and sha(b)==locked[1],f"{pat} frozen P7 A/B source hash changed")
            need(f.get("a_sha256")==locked[0] and f.get("b_sha256")==locked[1] and f.get("c_sha256")==locked[2],f"{pat} fixture hashes differ from independently frozen P7 hashes")
        full=[0]*(m*n)
        rootdir=f"golden/{cid}"
        expected_files.add(rootdir+"/a.u8"); expected_files.add(rootdir+"/b.i8")
        need(file_bytes(root,rootdir+"/a.u8")==a,f"source A mismatch {cid}")
        need(file_bytes(root,rootdir+"/b.i8")==b,f"source B mismatch {cid}")
        expected_tiles=[]; all_by_mn={}
        tile_id=0
        for m0,k0,n0,tm,tk,tn in tile_origins(m,k,n,maxm,maxk,maxn):
            rel=f"{rootdir}/t{tile_id:03d}"
            expected_tiles.append({"path":rel,"m0":m0,"k0":k0,"n0":n0,"m":tm,"k":tk,"n":tn})
            expected_files.update({rel+"/a.bin",rel+"/b.bin",rel+"/c.bin"})
            need(file_bytes(root,rel+"/a.bin")==pack_a(a,m,k,m0,k0,tm,tk),f"packed A mismatch {rel}")
            need(file_bytes(root,rel+"/b.bin")==pack_b(b,k,n,k0,n0,tk,tn),f"packed B mismatch {rel}")
            vals=calc_tile(a,b,m,k,n,za,m0,k0,n0,tm,tk,tn)
            need(all(-2147483648<=v<=2147483647 for v in vals),f"tile i32 partial overflow {rel}")
            need(file_bytes(root,rel+"/c.bin")==pack_c(vals,tm,tn),f"partial C mismatch {rel}")
            for rr in range(tm):
                for cc in range(tn):
                    pos=(m0+rr)*n+n0+cc
                    full[pos]+=vals[rr*tn+cc]
                    need(-(1<<63)<=full[pos]<(1<<63),f"cross-K i64 accumulation overflow {cid}")
            tile_id+=1
        overflow=any(v < -2147483648 or v > 2147483647 for v in full)
        expected_result="OVERFLOW" if overflow else "OK"
        need(entry.get("result")==expected_result,f"wrong result class in {cid}: expected {expected_result}")
        if pat=="cancel":
            need(k==70528 and m==n==1 and full==[2143893120],"cancel expected final value mismatch")
            prefix=sum((a[q]-za)*signed8(b[q]) for q in range(68096))
            need(prefix==2222653440,"cancel prefix expected value mismatch")
        if not overflow:
            expected_files.add(rootdir+"/c.i32le")
            c=file_bytes(root,rootdir+"/c.i32le")
            need(c==i32le(full),f"independent arithmetic mismatch {cid} c.i32le")
            if pat in ("p1","p2"):
                need(sha(c)==fixtures[pat]["c_sha256"],f"{pat} compact C SHA mismatch")
                need(sha(c)==p7_outputs.get("out_c" if pat=="p1" else "ffn3_c"),f"{pat} C differs from independent P7-003 verified output hash")
        else:
            need(not (root/rootdir/"c.i32le").exists(),f"overflow case must omit c.i32le: {cid}")
        got_tiles=entry.get("tiles")
        need(isinstance(got_tiles,list) and len(got_tiles)==len(expected_tiles),f"tile count mismatch for {cid}")
        fields=("path","m0","k0","n0","m","k","n")
        for got,want in zip(got_tiles,expected_tiles):
            need(isinstance(got,dict) and all(got.get(k)==want[k] for k in fields),f"tile index/order/dimensions mismatch for {cid}")
        # Index may carry allowed metadata, but all required fields must match exact values.
    protocol, _=read_json(root/"golden"/"protocol.json")
    expected_files.add("golden/protocol.json")
    need(protocol.get("schema_sha256")==schema_hash,"protocol schema hash mismatch")
    need(protocol.get("traces")==schema.get("traces"),"protocol traces differ from schema")
    need(protocol.get("kind")=="simulated_only","protocol must be marked simulated_only")
    need(type(protocol.get("epoch")) is int and 0 < protocol["epoch"] < 1<<64,"protocol synthetic epoch invalid")
    need(type(protocol.get("previous_generation")) is int and 0 <= protocol["previous_generation"] < 1<<64,"protocol previous_generation invalid")
    ph=protocol.get("handles")
    need(isinstance(ph,list) and len(ph)==3 and all(type(x) is int and 0<x<1<<64 for x in ph) and len(set(ph))==3,"protocol synthetic handles invalid")
    need(protocol.get("fixture") in ids,"protocol fixture is not a golden case")
    controls=protocol.get("controls")
    need(isinstance(controls,list),"protocol controls missing")
    control_ids=set(); kinds=set()
    user_words=schema.get("user_record",{}).get("words",[])
    desc_regs=[r for r in schema["registers"] if r["name"].startswith("D_")]
    for item in controls:
        need(isinstance(item,dict),"control item must be an object")
        cid=item.get("id"); kind=item.get("kind"); rel=item.get("path")
        need(isinstance(cid,str) and cid and cid not in control_ids,"bad/duplicate control id")
        control_ids.add(cid)
        need(kind in ("user","descriptor"),f"bad control kind {cid}")
        expected=item.get("expected")
        need(isinstance(expected,str) and (expected=="OK" or re.fullmatch(r"[A-Z][A-Z0-9_]*",expected)),f"bad control expected code {cid}")
        if expected!="OK": need(f"ERR_{expected}" in schema["constants"],f"control expected error is not in schema: {cid}")
        need(rel==f"golden/controls/{cid}.bin",f"control path is not canonical for {cid}")
        raw=file_bytes(root,rel); expected_files.add(rel); kinds.add(kind)
        if item["expected"]=="OK":
            if kind=="user":
                need(len(raw)==schema["constants"]["USER_BYTES"]==64,f"user control length {cid}")
                words=list(struct.unpack("<16I",raw))
                need(len(user_words)==16,"user word schema must have 16 words")
                u=dict(zip(user_words,words))
                need(u["ABI"]==schema["constants"]["ABI_VERSION"],f"user ABI word mismatch {cid}")
                opcodes={"GEMM":schema["constants"]["OP_GEMM"],"GEMV":schema["constants"]["OP_GEMV"]}
                need(u["OP"] in opcodes.values() and 1<=u["M"]<=schema["constants"]["MAX_M"] and 1<=u["K"]<=schema["constants"]["MAX_K"] and 1<=u["N"]<=schema["constants"]["MAX_N"],f"user shape/op invalid {cid}")
                need(u["OP"]!=opcodes["GEMV"] or u["M"]==1,f"GEMV M invalid {cid}")
                need(u["ZA"]<=schema["constants"]["MAX_ZA"] and u["FLAGS"]==0,f"user Za/flags invalid {cid}")
                handles=[u[x+"_LO"] | (u[x+"_HI"]<<32) for x in ("A_HANDLE","B_HANDLE","C_HANDLE")]
                need(all(handles) and len(set(handles))==3,f"user handles invalid {cid}")
                need(u["A_BYTES"]==u["M"]*u["K"] and u["B_BYTES"]==((u["N"]+15)//16)*u["K"]*16 and u["C_BYTES"]==u["M"]*u["N"]*4,f"user lengths invalid {cid}")
            else:
                need(len(raw)==len(desc_regs)*4,f"descriptor length {cid}")
                words=list(struct.unpack("<"+"I"*len(desc_regs),raw))
                d=dict((r["name"],v) for r,v in zip(desc_regs,words))
                need(d["D_EPOCH_LO"] or d["D_EPOCH_HI"],f"descriptor zero epoch {cid}")
                need(d["D_GEN_LO"] or d["D_GEN_HI"],f"descriptor zero generation {cid}")
                need(d["D_OP"] in (schema["constants"]["OP_GEMM"],schema["constants"]["OP_GEMV"]),f"descriptor op {cid}")
                need(1<=d["D_M"]<=schema["constants"]["MAX_M"] and 1<=d["D_K"]<=schema["constants"]["MAX_K"] and 1<=d["D_N"]<=schema["constants"]["MAX_N"],f"descriptor shape {cid}")
                need(d["D_OP"]!=schema["constants"]["OP_GEMV"] or d["D_M"]==1,f"descriptor GEMV M {cid}")
                need(d["D_ZA"]<=schema["constants"]["MAX_ZA"] and d["D_FLAGS"]==0,f"descriptor Za/flags {cid}")
                need(all(d[x] and d[x]%schema["constants"]["BASE_ALIGN"]==0 for x in ("D_A_IOVA","D_B_IOVA","D_C_IOVA")),f"descriptor address alignment {cid}")
                need(d["D_A_BYTES"]==d["D_M"]*align(d["D_K"],8) and d["D_B_BYTES"]==((d["D_N"]+15)//16)*d["D_K"]*16 and d["D_C_BYTES"]==d["D_M"]*align(4*d["D_N"],8),f"descriptor lengths {cid}")
    need(kinds=={"user","descriptor"},"protocol must include successful user and descriptor controls")
    actual={p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p.relative_to(root).as_posix() not in ("manifest.json",) and not p.relative_to(root).as_posix().lower().endswith((".md",".txt"))}
    need(actual==expected_files,f"unexpected/missing payload paths; extra={sorted(actual-expected_files)}, missing={sorted(expected_files-actual)}")

def validate(root):
    need(root.is_dir(),f"bundle directory does not exist: {root}")
    schema,digest=check_manifest(root)
    parse_generated(root,schema,digest)
    check_cases(root,schema,digest)
    return digest

def check_manual_vector():
    # A hand-solvable vector catches shared source/layout assumptions in the oracle.
    a=(0,255); b=(-128,127); za=128
    result=sum((x-za)*y for x,y in zip(a,b))
    need(result==32513,"manual arithmetic vector mismatch")
    need(signed8(0x80)==-128 and signed8(0x7f)==127,"manual signed-byte conversion mismatch")

def self_test(bundle):
    # Negative mutations are run on temp copies, never on the submitted bundle.
    cases=[]
    def refresh_generated_identity(d):
        schema_raw=(d/"schema.json").read_bytes(); digest=sha(schema_raw)
        raw=bytes.fromhex(digest)
        hp=d/"generated/mai_v2.h"; sp=d/"generated/mai_v2_pkg.sv"
        h=hp.read_text(encoding="ascii"); sv=sp.read_text(encoding="ascii")
        h=re.sub(r'(#define MAI_SCHEMA_SHA256 ")[0-9a-f]{64}(")',r'\g<1>'+digest+r'\2',h)
        sv=re.sub(r"(MAI_SCHEMA_SHA256\s*=\s*256'h)[0-9a-f]{64}",r'\g<1>'+digest,sv)
        for i in range(8):
            val=int.from_bytes(raw[i*4:(i+1)*4],"little")
            h=re.sub(rf"(#define MAI_HASH_LE{i} )0x[0-9a-fA-F]{{8}}u",rf"\g<1>0x{val:08x}u",h)
            sv=re.sub(rf"(\bMAI_HASH_LE{i}\s*=\s*32'h)[0-9a-fA-F]{{8}}",rf"\g<1>{val:08x}",sv)
        hp.write_text(h,encoding="ascii",newline="\n"); sp.write_text(sv,encoding="ascii",newline="\n")
    def refresh_manifest(d):
        refresh_generated_identity(d)
        schema_raw=(d/"schema.json").read_bytes()
        schema=json.loads(schema_raw.decode("utf-8"))
        files={}
        for p in d.rglob("*"):
            if not p.is_file(): continue
            rel=p.relative_to(d).as_posix()
            if rel=="manifest.json" or rel.lower().endswith((".md",".txt")): continue
            files[rel]=sha(p.read_bytes())
        manifest={"schema_sha256":sha(schema_raw),"version":schema["version"],"files":files}
        (d/"manifest.json").write_text(json.dumps(manifest,sort_keys=True,indent=2)+"\n",encoding="utf-8",newline="\n")
    def run_mut(name, mutate, refresh=False):
        scratch=ROOT/"build"/"j1-independent"/"selftest-tmp"
        scratch.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mai-v2-selftest-",dir=scratch) as td:
            dst=Path(td)/"bundle"
            import shutil
            shutil.copytree(bundle,dst)
            mutate(dst)
            if refresh: refresh_manifest(dst)
            # A changed payload without a matching manifest digest must reject.
            try:
                validate(dst)
            except Invalid:
                cases.append(name); return
            raise Invalid(f"self-test mutation was accepted: {name}")
    run_mut("manifest/schema tamper",lambda d:(d/"schema.json").write_bytes((d/"schema.json").read_bytes()+b" "))
    run_mut("missing payload",lambda d:(d/"generated/mai_v2.h").unlink())
    run_mut("C/SV generation mismatch",lambda d:(d/"generated/mai_v2.h").write_bytes((d/"generated/mai_v2.h").read_bytes().replace(b"MAI_MAX_M",b"MAI_BAD_M",1)),True)
    def truncate_a(d):
        index=json.loads((d/"golden/index.json").read_text(encoding="utf-8"))
        case=index["cases"][0]["id"]
        p=d/"golden"/case/"a.u8"
        p.write_bytes(p.read_bytes()[:-1])
    run_mut("truncated source payload",truncate_a,True)
    def corrupt_output(d):
        index=json.loads((d/"golden/index.json").read_text(encoding="utf-8"))
        found=next(x for x in index["cases"] if x["result"]=="OK")
        p=d/"golden"/found["id"]/"c.i32le"
        raw=bytearray(p.read_bytes()); raw[0]^=1; p.write_bytes(raw)
    run_mut("arithmetic corruption with refreshed hashes",corrupt_output,True)
    def illegal_gemv(d):
        sp=d/"schema.json"; ip=d/"golden/index.json"
        schema=json.loads(sp.read_text(encoding="utf-8")); index=json.loads(ip.read_text(encoding="utf-8"))
        next(x for x in schema["golden"]["cases"] if x["id"]=="m02")["op"]="GEMV"
        next(x for x in index["cases"] if x["id"]=="m02")["op"]="GEMV"
        sp.write_text(json.dumps(schema,indent=2)+"\n",encoding="utf-8",newline="\n")
        ip.write_text(json.dumps(index,indent=2)+"\n",encoding="utf-8",newline="\n")
    run_mut("illegal GEMV shape",illegal_gemv,True)
    def missing_c(d):
        index=json.loads((d/"golden/index.json").read_text(encoding="utf-8"))
        found=next(x for x in index["cases"] if x["result"]=="OK")
        (d/"golden"/found["id"]/"c.i32le").unlink()
    run_mut("missing successful output",missing_c,True)
    print("SELF-TEST PASS: " + ", ".join(cases))

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--bundle",type=Path,default=DEFAULT_BUNDLE)
    ap.add_argument("--self-test",action="store_true")
    args=ap.parse_args()
    root=args.bundle.resolve()
    try:
        check_manual_vector()
        digest=validate(root)
        print(f"PASS independent MAI v2 bundle validation: {root}")
        print(f"schema_sha256={digest}")
        if args.self_test: self_test(root)
        return 0
    except (Invalid,OSError,KeyError,TypeError,ValueError,struct.error) as e:
        print(f"FAIL: {e}",file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
