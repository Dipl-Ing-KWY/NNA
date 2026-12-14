#!/usr/bin/env python3
"""Independent J1.3 Golden preparer for tb_mai_j2; standard library only."""
from __future__ import annotations
import argparse, hashlib, json, re, struct, sys
from pathlib import Path, PurePosixPath

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/"contracts"/"mai_v2_j13"
REQUIRED={"MAX_M":32,"MAX_K":2432,"MAX_N":192,"BEAT_BYTES":8,"PANEL_COLS":16,"OP_GEMM":1,"OP_GEMV":2}
SELECTED=("min","one_mm","one_mv","m02","m15","m16","m17","m31","m32","p2","p1","seam")
HEX64=re.compile(r"^[0-9a-f]{64}$")
class Invalid(Exception): pass
def need(ok,msg):
    if not ok: raise Invalid(msg)
def sha(b): return hashlib.sha256(b).hexdigest()
def read_json(path):
    raw=path.read_bytes(); need(not raw.startswith(b"\xef\xbb\xbf"),f"BOM: {path}")
    def pairs(xs):
        d={}
        for k,v in xs:
            need(k not in d,f"duplicate JSON key {k}: {path}"); d[k]=v
        return d
    try: return json.loads(raw.decode("utf-8"),object_pairs_hook=pairs),raw
    except (UnicodeDecodeError,json.JSONDecodeError) as e: raise Invalid(f"invalid JSON {path}: {e}") from e
def safe_path(root,rel):
    p=PurePosixPath(rel)
    need(not p.is_absolute() and "\\" not in rel and all(x not in ("",".","..") for x in p.parts),f"unsafe path {rel}")
    out=root.joinpath(*p.parts); need(out.is_file(),f"missing {rel}"); return out
def align(x,n): return (x+n-1)//n*n
def s8(x): return x if x<128 else x-256
def i32le(vals):
    need(all(-(1<<31)<=v<(1<<31) for v in vals),"i32 output overflow")
    return struct.pack("<"+"i"*len(vals),*vals)
def check_package(schema,sd):
    pkg=(BUNDLE/"generated"/"mai_v2_pkg.sv").read_text(encoding="ascii")
    c=(BUNDLE/"generated"/"mai_v2.h").read_text(encoding="ascii")
    constants=schema["constants"]; regs=schema["registers"]
    expected={f"MAI_{n}":v for n,v in constants.items()}
    expected.update({f"MAI_REG_{r['name']}":r["offset"] for r in regs})
    raw=bytes.fromhex(sd)
    expected.update({f"MAI_HASH_LE{i}":int.from_bytes(raw[4*i:4*i+4],"little") for i in range(8)})
    for i,r in enumerate(x for x in regs if x["name"].startswith("D_")): expected[f"MAI_DW_{r['name'][2:]}"]=i
    for i,name in enumerate(schema["user_record"]["words"]): expected[f"MAI_UW_{name}"]=i
    cdefs={n:int(v,16) for n,v in re.findall(r"^\s*#define\s+(MAI_[A-Z0-9_]+)\s+0x([0-9a-fA-F]{8})u\s*$",c,re.M)}
    svdefs={n:int(v,16) for n,v in re.findall(r"^\s*localparam\s+logic\s+\[31:0\]\s+(MAI_[A-Z0-9_]+)\s*=\s*32'h([0-9a-fA-F]{8})\s*;\s*$",pkg,re.M|re.I)}
    need(cdefs==expected,"C generated constants/register/DW/UW differ from schema")
    need(svdefs==expected,"SV generated constants/register/DW/UW differ from schema")
    need(re.findall(r'^\s*localparam\s+logic\s+\[255:0\]\s+MAI_SCHEMA_SHA256\s*=\s*256\'h([0-9a-f]{64})\s*;\s*$',pkg,re.M|re.I)==[sd],"SV schema digest differs")
    need(re.findall(r'^\s*#define\s+MAI_SCHEMA_SHA256\s+"([0-9a-f]{64})"\s*$',c,re.M)==[sd],"C schema digest differs")
    need(re.findall(r'^\s*#define\s+MAI_CONTRACT_VERSION\s+"([^"]+)"\s*$',c,re.M)==[schema["version"]],"generated C version differs")
def source(case):
    m,k,n,za,pat=(case[x] for x in ("m","k","n","za","pattern"))
    a=bytearray(m*k); b=bytearray(k*n)
    if pat in ("p1","p2"):
        a=(ROOT/"reports/P7-001/20261201-u2-t5-byte-02"/f"{pat}.a.bin").read_bytes()
        b=(ROOT/"reports/P7-001/20261201-u2-t5-byte-02"/f"{pat}.b.bin").read_bytes()
        need(len(a)==m*k and len(b)==k*n,f"frozen {pat} shape mismatch")
        fixture=SCHEMA_GOLDEN["fixtures"][pat]
        need(sha(a)==fixture["a_sha256"] and sha(b)==fixture["b_sha256"],f"frozen {pat} input SHA mismatch")
    elif pat=="seam":
        need((m,k,n,za,case["op"])==(1,2433,17,131,"GEMV"),"seam shape/op/Za mismatch")
        a[2431]=255; a[2432]=132
        for q in range(1,2431): b[q*n]=128
        b[0*n]=129; b[2431*n]=127; b[2432*n]=2
        for q,v in zip((0,2431,2432),(7,-3,9)): b[q*n+15]=v&255
        for q,v in zip((0,2431,2432),(-5,2,-11)): b[q*n+16]=v&255
    else:
        for r in range(m):
            for q in range(k): a[r*k+q]=(73*r+29*q+11)%256
        for q in range(k):
            for j in range(n): b[q*n+j]=(151*q+47*j+128)%256
    return bytes(a),bytes(b)
def pack_a(a,k,m0,k0,tm,tk):
    stride=align(tk,8); out=bytearray(tm*stride)
    for r in range(tm): out[r*stride:r*stride+tk]=a[(m0+r)*k+k0:(m0+r)*k+k0+tk]
    return bytes(out)
def pack_b(b,k,n,k0,n0,tk,tn):
    out=bytearray(((tn+15)//16)*tk*16)
    for j in range(tn):
        p,l=divmod(j,16)
        for q in range(tk): out[(p*tk+q)*16+l]=b[(k0+q)*n+n0+j]
    return bytes(out)
def calc_tile(a,b,k,n,za,m0,k0,n0,tm,tk,tn):
    out=[]
    for r in range(tm):
        for j in range(tn):
            acc=0
            for q in range(tk): acc+=(a[(m0+r)*k+k0+q]-za)*s8(b[(k0+q)*n+n0+j])
            out.append(acc)
    return out
def pack_c(vals,tm,tn):
    stride=align(4*tn,8); out=bytearray(tm*stride)
    for r in range(tm): out[r*stride:r*stride+4*tn]=i32le(vals[r*tn:(r+1)*tn])
    return bytes(out)
def run(out):
    need(out.is_absolute(),"--out must resolve to an absolute path")
    safe_root=(ROOT/"build"/"j2-verify").resolve(); out=out.resolve()
    need(out==safe_root or safe_root in out.parents,"--out must remain under build/j2-verify")
    sb=(BUNDLE/"schema.json").read_bytes(); sd=sha(sb); schema=read_json(BUNDLE/"schema.json")[0]
    mb=(BUNDLE/"manifest.json").read_bytes(); manifest=read_json(BUNDLE/"manifest.json")[0]
    need(schema.get("version")=="2.0.0-j1.3" and schema.get("status")=="J1_CANDIDATE" and schema.get("deployable") is False,"wrong/nondeployable schema")
    need(manifest.get("schema_sha256")==sd and manifest.get("version")==schema["version"],"manifest/schema mismatch")
    need(manifest.get("status")=="J1_CANDIDATE" and manifest.get("deployable") is False,"manifest must remain nondeployable")
    files=manifest.get("files"); need(isinstance(files,dict),"manifest files malformed")
    listed=set()
    for rel,h in files.items():
        need(isinstance(h,str) and HEX64.fullmatch(h),f"bad manifest SHA: {rel}")
        p=safe_path(BUNDLE,rel); need(sha(p.read_bytes())==h,f"manifest SHA mismatch: {rel}"); listed.add(rel)
    actual={p.relative_to(BUNDLE).as_posix() for p in BUNDLE.rglob("*") if p.is_file() and p.name!="manifest.json" and p.suffix.lower() not in (".md",".txt")}
    need(actual==listed,f"manifest coverage differs: extra={actual-listed}, missing={listed-actual}")
    check_package(schema,sd)
    constants=schema["constants"]
    for k,v in REQUIRED.items(): need(constants.get(k)==v,f"constant {k} changed")
    global SCHEMA_GOLDEN
    SCHEMA_GOLDEN=schema["golden"]
    cases={x["id"]:x for x in SCHEMA_GOLDEN["cases"]}
    index=read_json(BUNDLE/"golden"/"index.json")[0]
    need(index.get("schema_sha256")==sd,"Golden index digest mismatch")
    indexed={x["id"]:x for x in index["cases"]}
    need(set(SELECTED)<=cases.keys(),"one or more required cases missing")
    out.mkdir(parents=True,exist_ok=True)
    entries=[]; physical=[]
    for cid in SELECTED:
        case=cases[cid]; m,k,n,za=(case[x] for x in ("m","k","n","za")); a,b=source(case)
        entry=indexed[cid]; need(entry["result"] in ("OK","OVERFLOW"),f"bad golden result {cid}")
        need(entry["op"]==case["op"] and (case["op"]!="GEMV" or m==1),f"case OP/M invalid {cid}")
        need((BUNDLE/"golden"/cid/"a.u8").read_bytes()==a and (BUNDLE/"golden"/cid/"b.i8").read_bytes()==b,f"source golden mismatch {cid}")
        full=[0]*(m*n); expected_tiles=[]; tile_num=0
        for m0 in range(0,m,constants["MAX_M"]):
            for n0 in range(0,n,constants["MAX_N"]):
                for k0 in range(0,k,constants["MAX_K"]):
                    tm=min(constants["MAX_M"],m-m0); tn=min(constants["MAX_N"],n-n0); tk=min(constants["MAX_K"],k-k0)
                    rel=f"golden/{cid}/t{tile_num:03d}"; partial=calc_tile(a,b,k,n,za,m0,k0,n0,tm,tk,tn)
                    need(all(-(1<<31)<=v<(1<<31) for v in partial),f"tile i32 overflow {cid}/{tile_num}")
                    pa=pack_a(a,k,m0,k0,tm,tk); pb=pack_b(b,k,n,k0,n0,tk,tn); pc=pack_c(partial,tm,tn)
                    for leaf,data in (("a.bin",pa),("b.bin",pb),("c.bin",pc)):
                        got=(BUNDLE/rel/leaf).read_bytes(); need(got==data,f"tile {leaf} mismatch {rel}")
                    index_tile=entry["tiles"][tile_num]
                    want={"path":rel,"m0":m0,"k0":k0,"n0":n0,"m":tm,"k":tk,"n":tn,"op":case["op"]}
                    need(all(index_tile.get(x)==v for x,v in want.items()),f"tile index mismatch {rel}")
                    for r in range(tm):
                        for j in range(tn): full[(m0+r)*n+n0+j]+=partial[r*tn+j]
                    stem=f"{cid}_t{tile_num:03d}"
                    for suffix,data in (("a",pa),("b",pb),("c",pc)):
                        (out/f"{stem}_{suffix}.mem").write_text("\n".join(f"{v:02x}" for v in data)+"\n",encoding="ascii",newline="\n")
                    physical.append((cid,stem,tm,tk,tn,za,constants[f"OP_{case['op']}"]))
                    tile_num+=1
        need(len(entry["tiles"])==tile_num,f"extra/missing tile entries {cid}")
        overflow=any(v<-(1<<31) or v>=(1<<31) for v in full)
        need(entry["result"]==("OVERFLOW" if overflow else "OK"),f"result class mismatch {cid}")
        if overflow: need(not (BUNDLE/"golden"/cid/"c.i32le").exists(),f"overflow case has published C {cid}")
        else:
            c=i32le(full); need((BUNDLE/"golden"/cid/"c.i32le").read_bytes()==c,f"independent logical C mismatch {cid}")
            if cid=="seam": need(sha(c)=="c9154c969d389810c17aedcba2012c5173b0a490967cb286724e5a4576d221a3","seam final C hash mismatch")
            (out/f"{cid}_final.mem").write_text("\n".join(f"{v:02x}" for v in c)+"\n",encoding="ascii",newline="\n")
        entries.append((cid,m,k,n,za,constants[f"OP_{case['op']}"],entry["result"],tile_num))
        print(f"PREP_CASE {cid} M={m} K={k} N={n} OP={case['op']} tiles={tile_num} result={entry['result']}")
    # Compact SystemVerilog include; TB loops this table and loads the checked byte files.
    def svstr(x): return '"'+x.replace('\\','\\\\').replace('"','\\"')+'"'
    def arr(name,typ,vals):
        nonlocal inc
        inc.append(f"localparam {typ} {name}[0:{len(vals)-1}] = '{{"+", ".join(vals)+"};")
    inc=["// generated by independent prepare.py; do not edit","localparam int MAI_J2_TILE_COUNT = "+str(len(physical))+";","localparam int MAI_J2_CASE_COUNT = "+str(len(entries))+";"]
    arr("MAI_J2_TILE_CASE","string",[svstr(x[0]) for x in physical])
    arr("MAI_J2_TILE_STEM","string",[svstr(x[1]) for x in physical])
    for col,name in ((2,"M"),(3,"K"),(4,"N"),(5,"ZA"),(6,"OP")):
        arr("MAI_J2_TILE_"+name,"int",[str(x[col]) for x in physical])
    arr("MAI_J2_TILE_CASE_COUNT","int",[str(x[7]) for x in entries])
    arr("MAI_J2_CASE","string",[svstr(x[0]) for x in entries])
    arr("MAI_J2_CASE_M","int",[str(x[1]) for x in entries]); arr("MAI_J2_CASE_K","int",[str(x[2]) for x in entries])
    arr("MAI_J2_CASE_N","int",[str(x[3]) for x in entries]); arr("MAI_J2_CASE_ZA","int",[str(x[4]) for x in entries])
    arr("MAI_J2_CASE_OP","int",[str(x[5]) for x in entries])
    digest=bytes.fromhex(sd)
    hash_words=[int.from_bytes(digest[4*i:4*i+4],"little") for i in range(8)]
    inc.append("localparam logic [31:0] MAI_J2_HASH_WORD[0:7] = '{"+", ".join(f"32'h{x:08x}" for x in hash_words)+"};")
    inc.append(f"localparam logic [31:0] MAI_J2_CAPS_EXPECT = 32'h{constants['REQUIRED_CAPS']:08x};")
    inc.append(f"localparam logic [31:0] MAI_J2_MAX_M_EXPECT = 32'h{constants['MAX_M']:08x};")
    inc.append(f"localparam logic [31:0] MAI_J2_MAX_K_EXPECT = 32'h{constants['MAX_K']:08x};")
    inc.append(f"localparam logic [31:0] MAI_J2_MAX_N_EXPECT = 32'h{constants['MAX_N']:08x};")
    limits=[r for r in schema["registers"] if r["name"].startswith("LIMIT_")]
    inc.append(f"localparam int MAI_J2_LIMIT_COUNT = {len(limits)};")
    inc.append("localparam logic [31:0] MAI_J2_LIMIT_OFFSET[0:MAI_J2_LIMIT_COUNT-1] = '{"+", ".join(f"32'h{r['offset']:08x}" for r in limits)+"};")
    inc.append("localparam logic [31:0] MAI_J2_LIMIT_VALUE[0:MAI_J2_LIMIT_COUNT-1] = '{"+", ".join(f"32'h{constants[r['name'][6:]]:08x}" for r in limits)+"};")
    inc.append(f"localparam string MAI_J2_SCHEMA_SHA256 = {svstr(sd)};")
    (out/"mai_j2_vectors.svh").write_text("\n".join(inc)+"\n",encoding="ascii",newline="\n")
    print(f"PREP_PASS schema_sha256={sd} tiles={len(physical)} cases={len(entries)} out={out}")
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--out",required=True,type=Path); args=ap.parse_args()
    try: run(args.out)
    except (Invalid,OSError,KeyError,ValueError,TypeError,struct.error) as e:
        print("PREP_FAIL: "+str(e),file=sys.stderr); return 1
    return 0
if __name__=="__main__": raise SystemExit(main())
