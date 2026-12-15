#!/usr/bin/env python3
"""Run a small positive XSim check of observer page capture and hold."""
import argparse,hashlib,json,os,shutil,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--run",default="observer-hold02"); run=ap.parse_args().run
    if "/" in run or "\\" in run or run in (".","..") or not run.startswith("observer-hold"):
        raise RuntimeError("--run must be a fresh observer-hold* basename")
    out=ROOT/"build/n3-verify"/run
    if out.exists(): raise RuntimeError(f"refusing to overwrite {out}")
    out.mkdir(parents=True)
    tools={x:shutil.which(x) for x in ("xvlog","xelab","xsim")}
    if not all(tools.values()): raise RuntimeError("Vivado XSim commands unavailable")
    env=os.environ.copy(); env["TMP"]=str(ROOT/"build/n3-temp"); env["TEMP"]=env["TMP"]
    rtl=ROOT/"pl/rtl/integration/mai_n3_observer.sv"; tb=Path(__file__).with_name("tb_observer_hold.sv")
    commands=[([tools["xvlog"],"--sv",str(rtl),str(tb)],"xvlog.log"),
              ([tools["xelab"],"--timescale","1ns/1ps","--override_timeunit","--override_timeprecision","tb_mai_n3_observer_hold","-s","observer_hold"],"xelab.log"),
              ([tools["xsim"],"observer_hold","--runall","--onerror","quit"],"xsim.log")]
    executed=[]
    for cmd,name in commands:
        p=subprocess.run(cmd,cwd=out,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
        (out/name).write_text(p.stdout,encoding="utf-8",newline="\n")
        executed.append({"argv":list(map(str,cmd)),"returncode":p.returncode,"log":name})
        if p.returncode: raise RuntimeError(f"{name} returned {p.returncode}; see {out/name}")
    text=(out/"xsim.log").read_text(encoding="utf-8")
    if "N3_OBSERVER_HOLD_PASS captures=2 page_bytes=96" not in text or "$finish called" not in text:
        raise RuntimeError(f"positive hold marker missing; see {out/'xsim.log'}")
    report={"status":"PASS_N3_OBSERVER_PAGE_HOLD_XSIM","scope":"RTL page snapshot hold with two distinct 25-bit HP queue pairs; live inputs mutate during reads","sources":{"rtl_sha256":sha(rtl),"tb_sha256":sha(tb)},"commands":executed,"logs":{n:sha(out/n) for _,n in commands},"limitations":["direct observer module test; platform GPIO page handshake and legacy op9 reversion are checked separately in normal N3 joint run","simulated queue inputs do not prove PS7 AFI or physical HP queue measurement"]}
    (out/"result.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
    print(report["status"]); print(out); return 0
if __name__=="__main__":
    try: raise SystemExit(main())
    except Exception as e: print("N3_OBSERVER_HOLD_FAIL: "+str(e),file=sys.stderr); raise SystemExit(1)
