#!/usr/bin/env python3
"""Independent read-only review of legacy N2 and N3 normal XSim records."""
from __future__ import annotations
import argparse, hashlib, json, re, struct, sys, subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
N2_BASE="514ffa3d3efc90121ead6d4def7b9abe111d1fcc"
SCHEMA="6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e"
ORDER=("ffn3","out","m17","one_mv","seam")
GENS={"ffn3":(1,),"out":(2,),"m17":(3,),"one_mv":(4,),"seam":(5,6)}

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def load(p): return json.loads(Path(p).read_bytes())
def require(ok,msg):
    if not ok: raise ValueError(msg)
def oracle(a,b,m,k,n,za):
    require(len(a)==m*k and len(b)==k*n,"logical input lengths differ from shape")
    out=bytearray()
    for r in range(m):
        for c in range(n):
            v=sum((a[r*k+i]-za)*int.from_bytes(b[(i*n+c):(i*n+c+1)],"little",signed=True) for i in range(k))
            require(-(1<<31)<=v<(1<<31),"INT32 range overflow")
            out.extend(struct.pack("<i",v))
    return bytes(out)
def a_panel(a,shape,tile):
    m,k,n,za=(shape[x] for x in ("m","k","n","za")); m0,k0,n0,tm,tk,tn=(tile[x] for x in ("m0","k0","n0","m","k","n"))
    out=bytearray(); stride=(tk+7)&~7
    for r in range(tm):
        row=a[(m0+r)*k+k0:(m0+r)*k+k0+tk]; out.extend(row); out.extend(bytes(stride-len(row)))
    return bytes(out)
def b_panel(b,shape,tile):
    m,k,n,za=(shape[x] for x in ("m","k","n","za")); m0,k0,n0,tm,tk,tn=(tile[x] for x in ("m0","k0","n0","m","k","n"))
    out=bytearray()
    for base in range(0,(tn+15)//16*16,16):
        for kk in range(tk):
            for jj in range(16):
                col=n0+base+jj; out.append(b[(k0+kk)*n+col] if col<n else 0)
    return bytes(out)
def c_logical(c,m,n):
    stride=(4*n+7)&~7
    require(len(c)==m*stride,"C padded row length mismatch")
    return b"".join(c[r*stride:r*stride+4*n] for r in range(m))
def hpsplit(length):
    out=[0,0]; p=0
    while p<length:
        q=min(length-p,512-(p%512)); out[1-((p//512)&1)]+=q; p+=q
    return out
def readhex(path): return bytes.fromhex(Path(path).read_text(encoding="ascii"))
def canonical(label,source,link):
    if label in ("ffn3","out"):
        d=link/"build/link/handoff"/("ffn3" if label=="ffn3" else "")
        expected="d602a20ed00eb196cb34288202508879ed63a520e863d32d73a9cddaf600651d" if label=="ffn3" else "531bea6b6bad94203a4ea22f0fdbf2e6ce6517aaec45696c1fa9448e79e57224"
        require(sha(d/"case.json")==expected,label+" handoff case hash mismatch")
        return tuple((d/name).read_bytes() for name in ("A.bin","B.bin","C.bin"))
    d=source/"contracts/mai_v2_j13/golden"/label
    return tuple((d/name).read_bytes() for name in ("a.u8","b.i8","c.i32le"))

def check_n2(run,source,link):
    inp=load(run/"inputs.json"); res=load(run/"result.json")
    raw=run/"plane" if (run/"plane").is_dir() else run
    joint=raw!=run
    expected_status=("PASS_N3_JOINT_XSIM_ONLY" if run.name.startswith("n3-normal") else "PASS_N2_JOINT_XSIM_ONLY") if joint else "PASS"
    require(res.get("status")==expected_status and res.get("hardware_executed") is False and res.get("deployable") is False,"run result scope/status mismatch")
    require(inp.get("sequence")==["fence_open once","ffn3","out","m17","one_mv","seam K=2432+1"],"not the specified N2 five-case sequence")
    require(list(inp.get("cases",{}))==list(ORDER),"N2 logical case order mismatch")
    index=source/"contracts/mai_v2_j13/golden/index.json"; require(sha(index)=="c39e19f24e45189651ae1ea38b9b0ad691950b9385b37eda12fa89301a4ed072","canonical Golden index changed")
    all_gen=[]; case_reports={}
    for label in ORDER:
        d=run/"cases"/label; s=load(d/"case.json"); m,k,n,za=(s[x] for x in ("m","k","n","za")); a=(d/"A.bin").read_bytes(); b=(d/"B.bin").read_bytes(); gold=(d/"C.bin").read_bytes()
        ca,cb,cc=canonical(label,source,link); require((a,b,gold)==(ca,cb,cc),label+" run inputs differ from frozen canonical inputs")
        require(oracle(a,b,m,k,n,za)==gold,label+" independent INT64 oracle disagrees with canonical C")
        require((d/"published.i32le").read_bytes()==gold,label+" publication differs elementwise from oracle")
        require([len(s.get("tiles",[])),len(GENS[label])]==[len(GENS[label]),len(GENS[label])],label+" tile count mismatch")
        partial=[]
        for i,(tile,g) in enumerate(zip(s["tiles"],GENS[label])):
            command=[int(x) for x in (raw/f"t{g}.command").read_text(encoding="ascii").split()]
            expect=[1,g,1 if s["op"]=="GEMM" else 2,tile["m"],tile["k"],tile["n"],za,int(g==6),0]
            require(command==expect,f"{label}/gen{g} command differs from descriptor")
            ap=a_panel(a,s,tile); bp=b_panel(b,s,tile); cm=readhex(raw/f"t{g}.c.mem")
            require(readhex(raw/f"t{g}.a.mem")==ap and readhex(raw/f"t{g}.b.mem")==bp,f"{label}/gen{g} packed DDR A/B differs")
            st=[int(x) for x in (raw/f"t{g}.status").read_text(encoding="ascii").split()]
            require(len(st)==17 and st[:4]==[1,g,0,0x3f] and st[13:]==[1,0,1,g],f"{label}/gen{g} status/IRQ/HWM/identity mismatch")
            require(st[7]==st[8] and st[9]==st[10] and st[11]==st[12],f"{label}/gen{g} issue/retire mismatch")
            hp=hpsplit(len(bp)); require(st[4:7]==[len(ap)+hp[0],hp[1],len(cm)],f"{label}/gen{g} HP/DMA byte accounting mismatch")
            logical_part=c_logical(cm,tile["m"],tile["n"])
            part_a=bytearray();
            for rr in range(tile["m"]): part_a.extend(a[(tile["m0"]+rr)*k+tile["k0"]:(tile["m0"]+rr)*k+tile["k0"]+tile["k"]])
            part_b=bytearray()
            for kk in range(tile["k"]): part_b.extend(b[(tile["k0"]+kk)*n+tile["n0"]:(tile["k0"]+kk)*n+tile["n0"]+tile["n"]])
            require(logical_part==oracle(bytes(part_a),bytes(part_b),tile["m"],tile["k"],tile["n"],za),f"{label}/gen{g} physical partial output differs from independent oracle")
            partial.append((tile,logical_part)); all_gen.append(g)
        if len(partial)==1: reconstructed=partial[0][1]
        else:
            vals=[0]*(m*n)
            for ti,(tile,blob) in enumerate(partial):
                require(tile["k"]==[2432,1][ti],"seam K split is not 2432+1")
                for j,v in enumerate(struct.unpack("<"+"i"*(m*n),blob)): vals[j]+=v
            reconstructed=b"".join(struct.pack("<i",v) for v in vals)
        require(reconstructed==gold,label+" physical result(s) do not reduce to the independent logical result")
        case_reports[label]={"shape":[m,k,n,za],"elements":m*n,"oracle":"INT64 exact","generations":list(GENS[label])}
    require(all_gen==[1,2,3,4,5,6],"physical generation sequence is not exactly 1..6")
    xpath=raw/("xsim-console.log" if joint else "xsim.log")
    xlog=xpath.read_text(encoding="utf-8",errors="replace")
    dpath=raw/("worker.log" if joint else "driver.log")
    dlog=dpath.read_text(encoding="utf-8",errors="replace")
    require("N2_MATRIX_PASS logical=5 physical=6 generations=1..6 same_lease=1 op8=1 correct_ACKs=6 final_close=1 fallback=0" in dlog,"worker summary missing expected run")
    require("$finish called" in xlog,"XSim did not finish orderly")
    if joint:
        require("submits=6 starts=6 irqs=6 acks=6" in xlog and "N2_WIRE_SV_OK" in xlog,"wire/XSim terminal event counts mismatch")
        require(len(re.findall(r"^N2_DDR tile=(\d+) epoch=1 gen=(\d+).* committed=",xlog,re.M))==6,"XSim DDR closure records missing")
        wire=(raw/"wire.log").read_text(encoding="ascii",errors="replace")
        tx=[(int(a),int(g),int(code),int(addr,16),int(data,16),int(reply,16)) for a,g,code,addr,data,reply in re.findall(r"^TX (\d+) (\d+) (\d+) ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8}) ([0-9a-fA-F]{8})$",wire,re.M)]
        acks=[r for r in tx if r[2]==2 and r[3]==0xB4 and r[4]==0x41434B32]
        req=re.search(r"N2_WIRE_SV_OK requests=(\d+) submits=6 starts=6 irqs=6 acks=6",xlog)
        require(req is not None and len(tx)==int(req.group(1)) and res.get("requests")==len(tx) and
                [(r[1],r[4]) for r in acks]==[(i,0x41434B32) for i in range(1,7)],"raw C wire trace lacks six uniquely keyed ACK writes or its exact request count")
        wr=[list(map(int,l.split()[1:])) for l in wire.splitlines() if l.startswith("WIRE ")]
        require(len(wr)==6 and [r[:3] for r in wr]==[[i,1,i] for i in range(1,7)],"wire consume/handoff identity mismatch")
        for i,row in enumerate(wr,1):
            term=[int(x) for x in (raw/f"t{i}.status").read_text(encoding="ascii").split()]
            require(row[3:6]==term[4:7] and row[-3:-1]==term[11:13] and row[-1]==63,"wire receipt does not match retired status")
        idr=re.findall(r"^N1_IDENTITY pre_write=1 .*?build_id=([0-9a-fA-F]+)\s+negative_reads=(\d+)$",dlog,re.M)
        require(not idr or idr==[("4a340101","0")],"worker identity receipt mismatch")
    else:
        require(xlog.count("N2_ACK_COUNT total=6 generations=1..6")==1 and xlog.count("BEE2_RTL_COMPLETE tiles=6")==1,"XSim orderly completion/ACK count missing")
        ack=re.findall(r"^N2_ACK_COMMIT generation=(\d+) count=(\d+)$",xlog,re.M); require(ack==[(str(i),str(i)) for i in range(1,7)],"ACKs not one-per-matching-generation")
        idr=re.findall(r"^N1_IDENTITY pre_write=1 .*?build_id=([0-9a-fA-F]+)\s+negative_reads=(\d+)$",xlog,re.M); require(idr==[("4a340101","0")],"N1 identity check not unique and pre-write")
        em=re.findall(r"^J3_EMIO op=(\d+) ep=(\d+) gen=(\d+)$",xlog,re.M); require(em==[("8","1","0")]+[("9","1",str(i)) for i in range(1,7)],"op8/op9 order mismatch")
    links=[{k:int(v) for k,v in re.findall(r"(\w+)=(\d+)",line)} for line in xlog.splitlines() if line.startswith("J2_LINK ")]
    wires=[{k:int(v) for k,v in re.findall(r"(\w+)=(\d+)",line)} for line in xlog.splitlines() if line.startswith("J2_WIRE ")]
    require(len(links)==len(wires)==6 and [r["gen"] for r in links]==list(range(1,7)) and [r["gen"] for r in wires]==list(range(1,7)),"per-generation link/wire records missing")
    for r in links: require(r["ar"]<r["r"]<r["vis"]<r["irq"]<r["ack"]<r["end"] and r["aw"]<r["b"]<r["vis"],f"generation {r['gen']} ordering invalid")
    for r in wires: require(all(r[k]>0 for k in ("ar0","ar2","r0","r2","aw","w","b")),f"generation {r['gen']} lacks one HP transaction class")
    status="PASS_N3_INDEPENDENT_XSIM_MATRIX" if run.name.startswith("n3-normal") else "PASS_N2_INDEPENDENT_XSIM"
    return {"status":status,"run":str(run),"raw_dir":str(raw),"inputs_sha256":sha(run/"inputs.json"),"result_sha256":sha(run/"result.json"),"cases":case_reports,"generations":all_gen,"ack_count":6,"fallback":0,"limits":["simulated PS, DDR, IRQ, cache and file transport only","does not prove Linux provider, physical visibility, GP0 bounds, physical clock, HP2 reset containment (#27), or board execution"]}

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--run-root",type=Path,required=True); ap.add_argument("--source-root",type=Path,default=ROOT.parent/"NNA-J4-N2"); ap.add_argument("--link-root",type=Path,default=ROOT.parent/"Bienenstock-J2-Link"); ap.add_argument("--output",type=Path,default=ROOT/"build/n3-verify/n2-independent.json"); ns=ap.parse_args()
    source=ns.source_root.resolve(); run=ns.run_root.resolve(); out=ns.output.resolve();
    require(run.is_dir(),"run root missing"); require(out.is_relative_to((ROOT/"build/n3-verify").resolve()),"output must remain in build/n3-verify")
    n2_head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=source,text=True).strip()
    require(subprocess.run(["git","merge-base","--is-ancestor",N2_BASE,n2_head],cwd=source,check=False).returncode==0,
            "source checkout does not descend from frozen N2 baseline")
    require(sha(source/"contracts/mai_v2_j13/schema.json")==SCHEMA,"J1.3 schema digest mismatch")
    report=check_n2(run,source,ns.link_root.resolve()); out.parent.mkdir(parents=True,exist_ok=True)
    report["n2_frozen_base_commit"]=N2_BASE; report["canonical_checkout_commit"]=n2_head
    encoded=(json.dumps(report,indent=2,sort_keys=True)+"\n")
    if out.exists(): require(out.read_text(encoding="utf-8")==encoded,"refusing to overwrite differing prior report")
    else: out.write_text(encoded,encoding="utf-8",newline="\n")
    print(report["status"]); print(out); return 0
if __name__=="__main__":
    try: raise SystemExit(main())
    except Exception as e: print("N3_INDEPENDENT_REVIEW_FAIL: "+str(e),file=sys.stderr); raise SystemExit(1)
