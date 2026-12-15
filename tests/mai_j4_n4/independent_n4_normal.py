#!/usr/bin/env python3
"""Independent, read-only N4 cold normal-session verifier.

Consumes only a final, hash-bound XSim run. It never invokes the DUT/runner.
"""
from __future__ import annotations
import argparse, collections, hashlib, json, os, re, struct, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_SHA = "e73b78dc29f7b921203891a9f0057a96ed22333fbfa57b2a444e1c2f9becf802"
SCHEMA_SHA = "6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e"
MANIFEST_SHA = "cad54c7c6846bb4b4d61e3232734ee6c09dad45e8572e0fd4390528c4147f016"
E1_SHA = "c779346e362e149c01820a992337eef5ee2df62cf8bcb2b446de3d890d64b62d"
BASE_COMMIT = "0e5c8d1ed408dca5bd8daef3f840629c0c084afc"
BUILD_ID = 0x4A340301
ORDER = ("ffn3", "out", "m17", "one_mv", "seam")
GENERATIONS = {"ffn3": (1,), "out": (2,), "m17": (3,), "one_mv": (4,), "seam": (5, 6)}
FFN3 = (32, 640, 192, 1, "GEMM", "d602a20ed00eb196cb34288202508879ed63a520e863d32d73a9cddaf600651d",
        "5d11367c6b0279f471e0f73e43b566dfb76a49cd30f6781b7e8741572f64e460",
        "3666fad16d5093df478272dabbde67d0745824bea90d5e17b090327bc1c8b8e3",
        "3f81a8f3f48cbf27a87723ac88b57718b415e271d87c2f0d44ac3dfe33a639c0")
OUT = (32, 2432, 192, 76, "GEMM", "531bea6b6bad94203a4ea22f0fdbf2e6ce6517aaec45696c1fa9448e79e57224",
       "783e1e1df6f86a207a5e881ff70c76e007c25793c4705bd15b0f5e977cea4c83",
       "82f9dd274b298967f2bac24a44be2e8e792a11b43cf518ffec872bc75208f646",
       "403342e41d62688a826ac35a8ae7a6c4579ea93bed38fdfda53e502631484046")

class Hold(Exception): pass
class Fail(Exception): pass

def need(ok, msg):
    if not ok: raise Fail(msg)
def read_json(p): return json.loads(Path(p).read_text(encoding="utf-8-sig"))
def sha_bytes(b): return hashlib.sha256(b).hexdigest()
def sha(p): return sha_bytes(Path(p).read_bytes())
def inthex(s): return int(s, 16)
def words(p): return [int(x, 0) for x in Path(p).read_text(encoding="ascii").split()]
def hexfile(p): return bytes.fromhex(Path(p).read_text(encoding="ascii"))
def as_u8(x): return bytes(x)
def oracle(a, b, m, k, n, za):
    need(len(a) == m*k and len(b) == k*n, "logical input size does not match shape")
    out = bytearray()
    for r in range(m):
        for c in range(n):
            v = sum((a[r*k+i]-za) * int.from_bytes(b[(i*n+c):(i*n+c+1)], "little", signed=True) for i in range(k))
            need(-(1<<31) <= v < (1<<31), "final result exceeds INT32")
            out.extend(struct.pack("<i", v))
    return bytes(out)
def pad_a(a, k, tile):
    stride=(tile["k"]+7)&~7; out=bytearray()
    for r in range(tile["m"]):
        start=(tile["m0"]+r)*k+tile["k0"]
        row=a[start:start+tile["k"]]
        out.extend(row); out.extend(bytes(stride-len(row)))
    return bytes(out)
def pad_b(b, n, tile):
    out=bytearray(); panels=(tile["n"]+15)//16
    for p in range(panels):
        for kk in range(tile["k"]):
            for jj in range(16):
                col=tile["n0"]+p*16+jj
                if col<n: out.append(b[(tile["k0"]+kk)*n+col])
                else: out.append(0)
    return bytes(out)
def logical_c(blob, m, n):
    stride=(4*n+7)&~7
    need(len(blob)==m*stride, "padded C byte count differs")
    return b"".join(blob[r*stride:r*stride+4*n] for r in range(m))
def tile_inputs(a,b,m,k,n,t):
    aa=bytearray(); bb=bytearray()
    for r in range(t["m"]):
        aa.extend(a[(t["m0"]+r)*k+t["k0"]:(t["m0"]+r)*k+t["k0"]+t["k"]])
    for kk in range(t["k"]):
        bb.extend(b[(t["k0"]+kk)*n+t["n0"]:(t["k0"]+kk)*n+t["n0"]+t["n"]])
    return bytes(aa),bytes(bb)
def get_case_expected(name, root, refroot):
    d=root/"cases"/name
    meta=read_json(d/"case.json")
    if name in ("ffn3","out"):
        row=FFN3 if name=="ffn3" else OUT
        m,k,n,za,op,receipt,ha,hb,hc=row
        need(meta.get("receipt",{}).get("case_or_index_sha256")==receipt, name+" handoff identity mismatch")
        a=(refroot/"build/j2-verify/n3-normal06/cases"/name/"A.bin").read_bytes()
        b=(refroot/"build/j2-verify/n3-normal06/cases"/name/"B.bin").read_bytes()
        c=(refroot/"build/j2-verify/n3-normal06/cases"/name/"C.bin").read_bytes()
        need((sha_bytes(a),sha_bytes(b),sha_bytes(c))==(ha,hb,hc), name+" frozen handoff bytes changed")
    else:
        idx=read_json(ROOT/"contracts/mai_v2_j13/golden/index.json")
        ent=next((x for x in idx["cases"] if x["id"]==name),None)
        need(ent is not None, "no frozen J1.3 golden for "+name)
        m,k,n,za,op=(ent[x] for x in ("m","k","n","za","op"))
        g=ROOT/"contracts/mai_v2_j13/golden"/name
        a=(g/"a.u8").read_bytes(); b=(g/"b.i8").read_bytes(); c=(g/"c.i32le").read_bytes()
        need(meta.get("receipt",{}).get("case_or_index_sha256")==sha(ROOT/"contracts/mai_v2_j13/golden/index.json"),name+" Golden index digest mismatch")
    need((meta["m"],meta["k"],meta["n"],meta["za"],meta["op"])==(m,k,n,za,op),name+" case descriptor differs from frozen input")
    need((d/"A.bin").read_bytes()==a and (d/"B.bin").read_bytes()==b and (d/"C.bin").read_bytes()==c,name+" input bytes differ from independent frozen source")
    return meta,a,b,c,oracle(a,b,m,k,n,za)

def check_math(run, refroot):
    inp=read_json(run/"inputs.json")
    need(tuple(inp.get("cases",{}).keys())==ORDER,"logical case order mismatch")
    need(inp.get("sequence")==["fence_open once","ffn3","out","m17","one_mv","seam K=2432+1"],"session sequence mismatch")
    gens=[]; reports={}; total=0
    for name in ORDER:
        d=run/"cases"/name; meta,a,b,gold,want=get_case_expected(name,run,refroot)
        m,k,n,za=(meta[x] for x in ("m","k","n","za"))
        need(gold==want,name+" canonical result differs from independent INT64 oracle")
        need((d/"published.i32le").read_bytes()==want,name+" published output differs from oracle")
        tiles=meta.get("tiles",[]); need(len(tiles)==len(GENERATIONS[name]),name+" physical tile count differs")
        parts=[]
        for t,g in zip(tiles,GENERATIONS[name]):
            cmd=words(run/"plane"/f"t{g}.command")
            opcode=1 if meta["op"]=="GEMM" else 2
            need(cmd==[1,g,opcode,t["m"],t["k"],t["n"],za,int(g==6),0],f"gen{g} command does not match planned tile")
            ap=pad_a(a,k,t); bp=pad_b(b,n,t)
            need(hexfile(run/"plane"/f"t{g}.a.mem")==ap,f"gen{g} A DDR image differs")
            need(hexfile(run/"plane"/f"t{g}.b.mem")==bp,f"gen{g} Bpanel-v1 DDR image differs")
            cb=hexfile(run/"plane"/f"t{g}.c.mem"); got=logical_c(cb,t["m"],t["n"])
            aa,bb=tile_inputs(a,b,m,k,n,t); expected=oracle(aa,bb,t["m"],t["k"],t["n"],za)
            need(got==expected,f"gen{g} physical C differs from independent INT64 tile oracle")
            st=words(run/"plane"/f"t{g}.status")
            need(len(st)==17 and st[:4]==[1,g,0,0x3f],f"gen{g} terminal identity/error/proof mismatch")
            need(st[7]==st[8] and st[9]==st[10] and st[11]==st[12],f"gen{g} issue/retire counters differ")
            need(st[13:]==[1,0,1,g],f"gen{g} IRQ/ACK/HWM/generation status mismatch")
            need(st[6]==len(cb) and st[4]+st[5] > 0,f"gen{g} byte accounting invalid")
            parts.append((t,got)); gens.append(g)
        acc=[0]*(m*n)
        for t,blob in parts:
            vals=struct.unpack("<"+"i"*(len(blob)//4),blob)
            for r in range(t["m"]):
                for c in range(t["n"]):
                    logical=(t["m0"]+r)*n+t["n0"]+c
                    acc[logical]+=vals[r*t["n"]+c]
        total+=m*n
        need(all(-(1<<31)<=v<(1<<31) for v in acc),name+" private INT64 reduction overflows INT32")
        reduced=b"".join(struct.pack("<i",v) for v in acc)
        need(reduced==want,name+" physical outputs do not reduce to the exact logical output")
        reports[name]={"shape":[m,k,n,za],"elements":m*n,"generations":list(GENERATIONS[name]),"oracle":"independent Python unbounded integer"}
    need(gens==[1,2,3,4,5,6],"physical generation sequence is not exactly 1..6")
    need(total==12611,"final element count differs from N4 contract")
    return reports,total

def parse_obs(path):
    rows=[]
    for line in Path(path).read_text(encoding="ascii",errors="strict").splitlines():
        if not line.startswith("OBS "): continue
        p=line.split(); need(len(p)==27,"OBS raw record must contain exactly 24 words")
        g,page=int(p[1]),int(p[2]); w=[int(x,16) for x in p[3:]]
        rows.append({"group":g,"page":page,"magic":w[0],"build":w[1],"serial":w[2],"tick":(w[23]<<32)|w[3],"flags":w[4],"epoch":(w[6]<<32)|w[5],"gen":(w[8]<<32)|w[7],"base":w[9],"bytes":w[10],"ar0":w[11],"ar2":w[12],"r0":w[13],"r2":w[14],"aw":w[15],"w":w[16],"b":w[17],"cycles":w[18],"wait":w[19],"hp0q":w[20],"hp2q":w[21],"irq_rises":w[22]})
    return rows

def parse_axi(path):
    events=[]
    for ln,line in enumerate(Path(path).read_text(encoding="ascii",errors="strict").splitlines(),1):
        p=line.split()
        if len(p)<3 or not p[0].isdigit() or not p[1].isdigit(): continue
        cycle,gen=int(p[0]),int(p[1]); ch=p[2]
        if ch not in ("AR0","AR2","R0","R2","AW","W","B"): continue
        try:
            if ch.startswith("AR") or ch=="AW":
                e={"cycle":cycle,"gen":gen,"ch":ch,"addr":int(p[3],16),"id":int(p[4],0),"len":int(p[5],0),"size":int(p[6],0),"burst":int(p[7],0)}
            elif ch.startswith("R"):
                e={"cycle":cycle,"gen":gen,"ch":ch,"data":int(p[3],16),"id":int(p[4],0),"resp":int(p[5],0),"last":int(p[6],0)}
            elif ch=="W":
                # The raw trace includes WID between WDATA and WSTRB.
                e={"cycle":cycle,"gen":gen,"ch":ch,"data":int(p[3],16),"id":int(p[4],0),"strb":int(p[5],16),"last":int(p[6],0)}
            else: e={"cycle":cycle,"gen":gen,"ch":ch,"id":int(p[3],0),"resp":int(p[4],0)}
        except (IndexError,ValueError) as e: raise Fail(f"malformed AXI record line {ln}: {line}") from e
        events.append(e)
    need(events,"AXI raw trace has no recognized handshakes")
    return events

def check_obs_and_axi(run, contract, layout):
    raw=run/"plane"; obs=parse_obs(raw/"wire.log"); axi=parse_axi(raw/"axi.log")
    need(len(obs)==26,"OBS1 record count must be 26 (two boot + four per generation)")
    need([o["serial"] for o in obs]==list(range(1,27)),"OBS1 serial is not contiguous from 1 through 26")
    need(all(o["magic"]==0x33414e4e and o["build"]==BUILD_ID for o in obs),"OBS1 identity/build mismatch")
    boot=obs[:2]
    need(all(o["group"]==0 and o["flags"]==1 and o["epoch"]==0 and o["gen"]==0 and o["base"]==0 and o["bytes"]==0 for o in boot),"boot page state is not cold neutral")
    need(boot[1]["tick"]>boot[0]["tick"],"boot observation clock did not advance")
    jobs=[]
    for g in range(1,7):
        rows=obs[2+(g-1)*4:2+g*4]
        need([o["group"] for o in rows]==[g]*4,"OBS1 pages are not grouped by physical generation")
        need([o["flags"] for o in rows]==[0x0b,0x0b,0x13,0x03],f"gen{g} OBS1 phase sequence mismatch")
        need(all(rows[i]["tick"]>rows[i-1]["tick"] for i in range(1,4)),f"gen{g} OBS1 tick did not strictly advance")
        need(all(o["magic"]==0x33414e4e and o["build"]==BUILD_ID and o["epoch"]==rows[0]["epoch"] and o["gen"]==g for o in rows),f"gen{g} OBS1 key mismatch")
        need(all(o["base"]==rows[0]["base"] and o["bytes"]==rows[0]["bytes"] for o in rows),f"gen{g} OBS1 C range changed")
        for field in ("ar0","ar2","r0","r2","aw","w","b"):
            need(len({o[field] for o in rows})==1,f"gen{g} OBS1 {field} changed across phases")
        need(all(o["irq_rises"]==rows[0]["irq_rises"] for o in rows[:2]),f"gen{g} IRQ rose before op9 proof pair")
        need(rows[2]["irq_rises"]==rows[0]["irq_rises"]+1 and rows[3]["irq_rises"]==rows[2]["irq_rises"],f"gen{g} IRQ edge/count lifecycle mismatch")
        need(all(o["hp0q"]==0 and o["hp2q"]==0 for o in rows),f"gen{g} AFI queue did not return empty")
        ev=[e for e in axi if e["gen"]==g]
        counts={ch:sum(e["ch"]==ch for e in ev) for ch in ("AR0","AR2","R0","R2","AW","W","B")}
        want={"AR0":rows[0]["ar0"],"AR2":rows[0]["ar2"],"R0":rows[0]["r0"],"R2":rows[0]["r2"],"AW":rows[0]["aw"],"W":rows[0]["w"],"B":rows[0]["b"]}
        need(counts==want,f"gen{g} OBS1 counters differ from raw AXI handshake rows: {counts} != {want}")
        jobs.append({"generation":g,"obs_pages":rows,"axi_count":counts,"axi_events":ev})
    need(len([e for e in axi if e["gen"]==0])==0,"unexpected unowned AXI traffic at generation zero")
    return jobs,obs,axi

def file_record_hash(files, key, run):
    rec=files.get(key)
    if isinstance(rec,str):
        expected=rec
        p=run/"plane"/key
    elif isinstance(rec,dict):
        rp=Path(rec.get("path","")); p=rp if rp.is_absolute() else run/rp; expected=rec.get("sha256")
    else: raise Hold("final result.json lacks hash record for "+key)
    if not p.is_file(): raise Hold("hash-bound raw file missing: "+key)
    if not expected: raise Hold("final result.json lacks SHA-256 for "+key)
    need(sha(p)==expected.lower(),key+" raw file hash mismatch")
    return p

def check_final(root, run, contract_path, refroot):
    need(contract_path.is_file(),"N4 platform contract missing")
    need(sha(contract_path)==CONTRACT_SHA,"N4 platform contract hash changed")
    c=read_json(contract_path)
    need(c.get("id")=="NNA-J4-N4-COLD1" and c.get("base_commit")==BASE_COMMIT and c.get("candidate_build_id")=="0x4a340301","platform contract identity mismatch")
    need(c.get("schema_sha256")==SCHEMA_SHA and c.get("E1_sha256")==E1_SHA,"frozen contract identity mismatch")
    need(c.get("hardware",{}).get("bit_sha256")=="23b50a304f5cd9cda123835861116c7b81b42b001cf5f6a6e49e8d25c14f68cb" and c.get("hardware",{}).get("xsa_sha256")=="9c43f833df09479e5e5335d68fba99220a40f73fef2fd2ddad6e006b740815e6","N3 bit/XSA pair mismatch")
    need(sha(ROOT/"contracts/mai_v2_j13/schema.json")==SCHEMA_SHA and sha(ROOT/"contracts/mai_v2_j13/manifest.json")==MANIFEST_SHA,"local frozen schema bundle mismatch")
    e1=ROOT/"reports/J1/20261214-j13-errata/MAI-v2-J1.3-E1.md"
    need(e1.is_file() and sha(e1)==E1_SHA,"local E1 digest mismatch")
    r=read_json(run/"result.json")
    need(r.get("final") is True,"result.json is not marked as a completed immutable final snapshot")
    need(r.get("hardware_executed") is False and r.get("deployable") is False,"offline run scope is misrepresented")
    need(r.get("contract_sha256")==CONTRACT_SHA,"result.json is not bound to N4 contract")
    need(r.get("status")=="PASS_N4_COLD1_XSIM_ONLY" and r.get("elements")==12611 and r.get("logical")==5 and r.get("physical")==6 and r.get("ack_count")==6,"final run scope/count mismatch")
    need(r.get("simulation_fallbacks")==0 and r.get("final_e1") is True,"final run reports simulation fallback or missing E1 closure")
    need(r.get("build_id")=="0x4a340301" and r.get("epoch")==1 and r.get("revoke_writes")==1,"final run identity/lifecycle mismatch")
    files=r.get("files")
    if not isinstance(files,dict): raise Hold("result.json lacks hash-bound files map")
    wire=file_record_hash(files,"wire.log",run)
    axi=file_record_hash(files,"axi.log",run)
    worker=file_record_hash(files,"worker.log",run)
    xsim=file_record_hash(files,"xsim-console.log",run)
    file_record_hash(files,"inputs.json",run)
    file_record_hash(files,"e1.closed",run)
    peer=r.get("peer",{})
    expected_c = ("328939de6e8c175fe6259984e91e0adcc944035dce3d4c4f73d264616b7021c0"
                  if run.name == "n4-normal-05" else
                  "5c558ef6361f3574ffdcf397ae2a4dac6c9a14bb1529ce33ff876a72192ce67d")
    for fname,digest in (("bee_board.c",expected_c),("bee_board.h","280ba274209c46e1c3844d9da5a1158aba080278cabd5340366d93f7de1e8fce"),("bee_board_private.h","81174ec7da6c936e17a163d2d803d09e2983a844c2213153103b5d5f145cb004")):
        need(peer.get(fname)==digest,"Bee private peer source digest mismatch: "+fname)
        need(sha(run/"plane/board"/fname)==digest,"run-compiled Bee private peer differs: "+fname)
    return c,r,files,wire,axi,worker,xsim

def burst_list(addr, length):
    out=[]
    while length:
        count=min(length,4096-(addr&4095),128)
        need(count>0 and count%8==0,"DMA fragment is not 64-bit aligned")
        out.append((addr,0,count//8-1,3,1))
        addr+=count; length-=count
    return out

def check_axi_memory_and_ranges(run, layout):
    pool=int(layout["pool_base"]); pool_bytes=int(layout["pool_bytes"]); a_base=int(layout["a_base"]); b_base=int(layout["b_base"]); c_base=int(layout["c_base"])
    need((pool,pool_bytes)==(0x18000000,0x00400000),"reserved test DDR pool differs from final bound pool")
    need((a_base,b_base,c_base)==(0x18010000,0x18030fc0,0x180b0000),"DMA A/B/C base addresses differ from reviewed final allocation")
    all_events=parse_axi(run/"plane/axi.log"); summary=[]; root=run/"cases"; gen=0
    for name in ORDER:
        meta=read_json(root/name/"case.json"); m,k,n,za=(meta[x] for x in ("m","k","n","za")); a=(root/name/"A.bin").read_bytes(); b=(root/name/"B.bin").read_bytes()
        for tile in meta["tiles"]:
            gen+=1; ev=[e for e in all_events if e["gen"]==gen]
            ap=pad_a(a,k,tile); bp=pad_b(b,n,tile); cbytes=tile["m"]*((4*tile["n"]+7)&~7)
            spans=[("A",a_base,len(ap)),("B",b_base,len(bp)),("C",c_base,cbytes)]
            end=pool+pool_bytes
            for role,base,size in spans: need(pool<=base and base+size<=end,f"gen{gen} {role} range escapes reserved DDR pool")
            for i in range(len(spans)):
                for j in range(i+1,len(spans)):
                    _,x,xn=spans[i]; _,y,yn=spans[j]
                    need(x+xn<=y or y+yn<=x,f"gen{gen} DMA ranges alias/overlap")
            exp={"AR0":[],"AR2":[]}
            exp["AR0"].extend(burst_list(a_base,len(ap)))
            for off in range(0,len(bp),512):
                lane="AR2" if (off//512)%2==0 else "AR0"
                exp[lane].extend(burst_list(b_base+off,min(512,len(bp)-off)))
            for lane in ("AR0","AR2"):
                actual=[(e["addr"],e["id"],e["len"],e["size"],e["burst"]) for e in ev if e["ch"]==lane]
                need(collections.Counter(actual)==collections.Counter(exp[lane]),f"gen{gen} {lane} raw addresses/bursts do not match A/B layout")
            memory=((a_base,ap),(b_base,bp))
            for lane in ("AR0","AR2"):
                ars=sorted((e for e in ev if e["ch"]==lane),key=lambda x:x["cycle"])
                rs=sorted((e for e in ev if e["ch"]==("R0" if lane=="AR0" else "R2")),key=lambda x:x["cycle"])
                at=0
                for ar in ars:
                    beats=ar["len"]+1
                    chunk=rs[at:at+beats]; need(len(chunk)==beats,f"gen{gen} {lane} returned beat count is short")
                    for bi,r in enumerate(chunk):
                        need(r["id"]==ar["id"]==0 and r["resp"]==0 and r["last"]==int(bi==beats-1),f"gen{gen} {lane} R ID/RESP/LAST mismatch")
                        need(r["cycle"]>=ar["cycle"],f"gen{gen} {lane} R precedes its request")
                        addr=ar["addr"]+bi*8; want=None
                        for mb,blob in memory:
                            if mb<=addr and addr+8<=mb+len(blob): want=blob[addr-mb:addr-mb+8]; break
                        need(want is not None,f"gen{gen} {lane} read address is outside declared A/B buffers")
                        got=r["data"].to_bytes(8,"little")
                        need(got==want,f"gen{gen} {lane} RDATA differs from packed DDR byte image at 0x{addr:08x}")
                    at+=beats
                need(at==len(rs),f"gen{gen} {lane} has unmatched extra R beats")
            padded_c=hexfile(run/"plane"/f"t{gen}.c.mem")
            c_stride=(4*tile["n"]+7)&~7
            expected_words=[]
            # PD-03 emits output panels; adaptation maps each panel/row fragment
            # into its row-major C address. A partial final panel gets a complete
            # 64-bit beat with zero in the unused high half.
            for panel in range((tile["n"]+15)//16):
                col0=panel*16
                panel_cols=min(16,tile["n"]-col0)
                panel_bytes=(panel_cols*4+7)&~7
                for row in range(tile["m"]):
                    row_off=row*c_stride+col0*4
                    for off in range(0,panel_bytes,8):
                        expected_words.append((c_base+row_off+off,
                            int.from_bytes(padded_c[row_off+off:row_off+off+8],"little")))
            aws=sorted((e for e in ev if e["ch"]=="AW"),key=lambda x:x["cycle"])
            ws=sorted((e for e in ev if e["ch"]=="W"),key=lambda x:x["cycle"])
            bs=sorted((e for e in ev if e["ch"]=="B"),key=lambda x:x["cycle"])
            need(len(aws)==len(ws)==len(bs)==len(expected_words),f"gen{gen} HP0 write handshake count differs from padded C")
            for i,(aw,w,bresp,(expected_addr,value)) in enumerate(zip(aws,ws,bs,expected_words)):
                need((aw["addr"],aw["id"],aw["len"],aw["size"],aw["burst"])==(expected_addr,0,0,3,1),f"gen{gen} HP0 AW range/profile mismatch at beat {i}")
                need(w["data"]==value and w["id"]==0 and w["strb"]==0xff and w["last"]==1,f"gen{gen} HP0 W data/ID/strobe/last mismatch at beat {i}")
                need(bresp["id"]==0 and bresp["resp"]==0 and bresp["cycle"]>=max(aw["cycle"],w["cycle"]),f"gen{gen} PS7-to-PL B response mismatch at beat {i}")
            need(not any(e["ch"] not in ("AR0","AR2","R0","R2","AW","W","B") for e in ev),f"gen{gen} unexpected AXI class")
            summary.append({"generation":gen,"ranges":{"A":[f"0x{a_base:08x}",len(ap)],"B":[f"0x{b_base:08x}",len(bp)],"C":[f"0x{c_base:08x}",cbytes]},"raw_handshakes":{ch:sum(e["ch"]==ch for e in ev) for ch in ("AR0","AR2","R0","R2","AW","W","B")},"B_direction":"PS7-to-PL response; BID=0 BRESP=OKAY"})
    need(gen==6,"AXI report did not cover six physical generations")
    return {"pool":[f"0x{pool:08x}",pool_bytes],"generations":summary,"checks":"independent address/burst/beat/data/response reconstruction"}

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--run-root",type=Path,required=True); ap.add_argument("--contract",type=Path,default=ROOT/"reports/J4/20261215-normal/platform-contract.json"); ap.add_argument("--reference-root",type=Path,default=ROOT.parent/"NNA-J4-N3"); ap.add_argument("--out",type=Path,default=ROOT/"build/n4-verify/final-independent.json"); ns=ap.parse_args()
    root=ROOT.resolve(); run=ns.run_root.resolve(); out=ns.out.resolve(); checks=[]; status="PASS_N4_NORMAL_XSIM_ONLY"; detail=None
    try:
        need(run.is_relative_to((root/"build/j2-verify").resolve()),"run root must stay under build/j2-verify")
        if not run.name.startswith("n4-normal-"): raise Hold("run name is not an N4 normal-run identity")
        rcontract,meta,files,wire,axi,worker,xsim=check_final(root,run,ns.contract.resolve(),ns.reference_root.resolve())
        cases,total=check_math(run,ns.reference_root.resolve()); checks.append({"id":"T-N4-MATH-01","status":"PASS","elements":total,"cases":cases})
        sim=meta.get("simulated_ddr",{}); pool=meta.get("dma_pool",[])
        if len(pool)!=2: raise Hold("final result.json lacks reserved DMA pool base/size")
        layout={"pool_base":int(pool[0]),"pool_bytes":int(pool[1]),"a_base":int(sim["A"],16),"b_base":int(sim["B"],16),"c_base":int(sim["C"],16)}
        jobs,obs,axi_events=check_obs_and_axi(run,rcontract,layout); checks.append({"id":"T-N4-OBS-AXI-01","status":"PASS","pages":len(obs),"generations":jobs})
        axi_report=check_axi_memory_and_ranges(run,layout)
        checks.append({"id":"T-N4-AXI-DMA-01","status":"PASS","report":axi_report})
        driver_log=worker.read_text(encoding="utf-8",errors="replace")
        sim_log=xsim.read_text(encoding="utf-8",errors="replace")
        wire_lines=wire.read_text(encoding="ascii",errors="strict").splitlines()
        need(driver_log.count("N2_MATRIX_PASS logical=5 physical=6 generations=1..6 same_lease=1 op8=1 correct_ACKs=6 final_close=1 fallback=0")==1,"trusted host invocation summary missing or duplicated")
        need("$finish called" in sim_log,"XSim did not finish orderly")
        m=re.search(r"N2_WIRE_SV_OK requests=(\d+) submits=6 starts=6 irqs=6 acks=6",sim_log)
        need(m is not None and int(m.group(1))==meta.get("requests"),"RTL request/terminal transaction counts mismatch")
        need(len(re.findall(r"^N2_DDR tile=\d+ epoch=\d+ gen=[1-6] ",sim_log,re.M))==6,"per-generation RTL DDR closure records missing")
        need(len(re.findall(r"^handoff gen=[1-6] bytes=\d+ confirmed=1$",driver_log,re.M))==6,"worker did not confirm E1 handoff once per physical tile")
        closed=run/"plane/e1.closed"
        if not closed.is_file(): raise Hold("E1 closed lifecycle receipt missing")
        need(closed.read_bytes()==b"X","E1 closed sentinel contents differ")
        e1line=next((i for i,l in enumerate(wire_lines) if l=="N4_E1_CLOSED worker_exit=0 confirmations=6"),None)
        if e1line is None: raise Hold("raw wire trace lacks E1 closure record")
        tx=[]
        for i,line in enumerate(wire_lines):
            m=re.match(r"^TX (\d+) (\d+) (\d+) ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8})$",line)
            if m: tx.append((int(m.group(1)),int(m.group(2)),int(m.group(3)),int(m.group(4),16),int(m.group(5),16),int(m.group(6),16),i))
        rev=[x for x in tx if x[2]==13]; need(len(rev)==1,"must see exactly one raw code=13 revoke write")
        seen=(rev[0][5]>>31)&1; need(rev[0][3]==(0xaf000000|(seen<<23)),"revoke command value differs from bound formula")
        need(e1line<rev[0][6],"E1 closure must precede the revoke transaction")
        seq=rev[0][0]; after=[x for x in tx if x[0]>seq]
        need([x[2] for x in after]==[12,12,9],"post-revoke sequence must be exactly two code=12 samples then one code=9 END")
        reads=after[:2]; end=after[2]; hi=[x[5] for x in reads]
        status_mask=0xffe00000; expected=((seen<<31)|(1<<30)|(1<<29)|(1<<23)|(1<<22)|(1<<21))
        need(hi[0]==hi[1] and (hi[0]&status_mask)==expected,"terminal GPIO state is not stable online/isolate/cause=1/failed/neutral/no VIS/no IRQ")
        need(meta.get("revoke_word")==f"{rev[0][3]:08x}" and meta.get("stop_hi")==f"{hi[0]:08x}","result summary differs from raw revoke state")
        need(re.search(r"N4_STOP word=([0-9a-f]{8}) echo=([0-9a-f]{8}) release=6 cause=1",sim_log) is not None,"RTL stop record missing or release/cause differs")
        need(all(e["gen"] in range(1,7) for e in axi_events),"AXI trace includes unexpected generation")
        checks.append({"id":"T-N4-STOP-01","status":"PASS","revoke_tx":seq,"end_tx":end[0],"terminal_gpio_hi":f"0x{hi[0]:08x}","checked_status_high11":f"0x{hi[0]&status_mask:08x}"})
        runner = "scripts/verification/run_mai_n4_joint.py" if run.name == "n4-normal-05" else "scripts/verification/run_mai_n4_peer.py"
        source_files=[runner,"scripts/verification/run_mai_n3_peer.py","pl/tb/integration/mai_n4_peer_transport.h","pl/rtl/integration/navigator_mai_j3.sv","pl/rtl/integration/mai_n3_plane.sv"]
        source_hashes={p:sha(root/p) for p in source_files if (root/p).is_file()}
        generated={p:sha(run/p) for p in ("plane/joint_host.c","plane/link.sv","plane/axi.log","plane/wire.log","plane/worker.log","plane/xsim-console.log","result.json") if (run/p).is_file()}
    except Hold as e:
        status="HOLD"; detail=str(e)
    except Fail as e:
        status="FAIL"; detail=str(e)
    except Exception as e:
        status="HOLD"; detail=f"checker could not consume final packet: {type(e).__name__}: {e}"
        source_hashes={}; generated={}
    report={"task":"NNA-J4-N4 independent verification","status":status,"scope":"offline XSim only; no physical board execution","base_commit":BASE_COMMIT,"contract_sha256":CONTRACT_SHA,"criteria_sha256":sha(ROOT/"tests/mai_j4_n4/criteria.md"),"checker_sha256":sha(ROOT/"tests/mai_j4_n4/independent_n4_normal.py"),"run_root":str(run),"run_result_sha256":sha(run/"result.json") if (run/"result.json").is_file() else None,"runner":runner if "runner" in locals() else None,"checks":checks,"detail":detail,"limits":["does not prove physical DDR/CPU point-of-coherency, real GIC/cache behavior, measured 100 MHz clock, GP0 bounded response, HP2 reset containment (#27), or board execution"],"source_hashes":source_hashes if "source_hashes" in locals() else {},"run_file_hashes":generated if "generated" in locals() else {},"files":{}}
    if run.is_dir():
        for rel in ("result.json","inputs.json","plane/wire.log","plane/worker.log","plane/xsim-console.log","plane/axi.log","plane/e1.closed"):
            p=run/rel
            if p.is_file(): report["files"][str(p.relative_to(root))]=sha(p)
    out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
    print(json.dumps({"status":status,"detail":detail,"out":str(out)},sort_keys=True))
    return 0 if status=="PASS_N4_NORMAL_XSIM_ONLY" else (2 if status=="HOLD" else 1)

if __name__=="__main__": raise SystemExit(main())
