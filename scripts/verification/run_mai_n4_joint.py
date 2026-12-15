#!/usr/bin/env python3
"""COLD1: live API caller + private Bee transport + RTL + model DDR, never a target."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import threading
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_mai_n3_peer as peer
import check_mai_n4_route as route

base, b, ROOT = peer.base, peer.b, peer.ROOT
wire, worker, RTL, IO = peer.wire, peer.worker, peer.RTL, peer.IO
need, replace_one, load = peer.need, peer.replace_one, peer.load
HEAD = "pl/tb/integration/mai_n4_peer_transport.h"
BOARD = ROOT.parent / "Bienenstock-J4-N4"
BIND = BOARD / "reports/J4/20261215-normal/n4-contract.json"
ADDR = {"A": "18010000", "B": "18030fc0", "C": "180b0000"}
POOL = (0x18000000, 0x00400000)


def identity(snapshot):
    pins = peer.identity(snapshot)
    need(route.sha(BIND) == route.PIN == b.sha(route.REPORT/"platform-contract.json"), "peer COLD1 profile")
    hw = route.REPORT/"n4-route.json"
    need(load(hw)["contract"] == route.PIN and
         pins["peer_c"]["bee_board.c"] == "328939de6e8c175fe6259984e91e0adcc944035dce3d4c4f73d264616b7021c0",
         "peer/hardware binding")
    pins.update(n4_profile=route.PIN, n4_route=b.sha(hw), n4_header=b.sha(ROOT/HEAD),
                n4_entry=b.sha(Path(__file__)), simulated_ddr=ADDR, candidate_pool=list(POOL))
    return pins


def adapt_host(src):
    # Retain N2's direct key/descriptor/terminal API. Only the two fields present
    # on the PL wire cross the adapter. Model handles remain in the API worker.
    s = peer.adapt_host(src)
    s = replace_one(s, "++serial<=8192", "++serial<=16384")
    s = s[:s.index('#include "mai_n3_peer_transport.h"')] + '#include "mai_n4_peer_transport.h"\n' + s[s.index('static void counts('):]
    s = replace_one(s, "bundle(epoch,floor_gen,8);", "n4_arm(epoch,floor_gen);")
    s = replace_one(s, """observe(1,epoch,key.generation,d.c_iova,d.c_bytes,bytes[0],bytes[1]);
        bundle(epoch,key.generation,9);""", """/* No fabricated lease, device or buffer handles in this transport. */
        const struct bee2_core_key wire_only = {.epoch=epoch, .generation=key.generation};
        n4_op9(&wire_only,&d,bytes[0],bytes[1]);""")
    s = replace_one(s, "        CHECK(!exchange(STAGE,phase,0));",
                    "        n4_set_pool(d.a_iova,d.a_bytes,d.b_iova,d.b_bytes,d.c_iova,d.c_bytes);\n"
                    "        CHECK(!exchange(STAGE,phase,0));")
    # RELEASE exposes the simulated output to the API worker. The worker must
    # then perform E1, final merge and close before the GPIO owner may revoke.
    return s[:s.index("    CHECK(exchange(END,6,0)==6);")] + r"""
    CHECK(page_serial==26 && peer_writes==26*97+7*18);
    ULONGLONG start=GetTickCount64();
    for(;;) {
        FILE *done=fopen("e1.closed","rb");
        if(done) {
            CHECK(fgetc(done)=='X' && fgetc(done)==EOF && !fclose(done));
            break;
        }
        CHECK(GetTickCount64()-start<10000u);
        Sleep(1);
    }
    puts("N4_E1_CLOSED worker_exit=0 confirmations=6");
    u32 revoke=0xaf000000u|(seen<<23), s1, s2;
    (void)exchange(13,revoke,0);
    CHECK(!gpio_sample(NULL,&s1) && !gpio_sample(NULL,&s2));
    CHECK(s1==s2 && (s1&0xffe00000u)==((seen<<31)|0x60e00000u));
    printf("N4_REVOKE stable=1 gpio_hi=%08x seen=%u\n",s1,seen);
    CHECK(exchange(END,6,0)==6);
    printf("N4_PEER pages=%u writes=%u samples=%u revoke_writes=1\n",
           page_serial,peer_writes,peer_reads);
    complete=1;
    puts("N2_WIRE_C_OK");
    return 0;
}
"""


def adapt_sv(sv):
    s = peer.adapt_sv(sv)
    anchor = '  initial begin : serve_wire'
    s = replace_one(s, anchor, """  integer n4_fd, n4_cycle=0;
  initial begin
    n4_fd=$fopen("axi.log","w");
    if (n4_fd==0) $fatal(1,"cannot open handshake trace");
  end
  always @(posedge clk) if (rstn) begin
    n4_cycle<=n4_cycle+1;
    if (m_hp0_arvalid && m_hp0_arready)
      $fdisplay(n4_fd,"%0d %0d AR0 %08h %0d %0d %0d %0d",n4_cycle,staged,m_hp0_araddr,m_hp0_arid,m_hp0_arlen,m_hp0_arsize,m_hp0_arburst);
    if (m_hp2_arvalid && m_hp2_arready)
      $fdisplay(n4_fd,"%0d %0d AR2 %08h %0d %0d %0d %0d",n4_cycle,staged,m_hp2_araddr,m_hp2_arid,m_hp2_arlen,m_hp2_arsize,m_hp2_arburst);
    if (m_hp0_rvalid && m_hp0_rready)
      $fdisplay(n4_fd,"%0d %0d R0 %016h %0d %0d %0d",n4_cycle,staged,m_hp0_rdata,m_hp0_rid,m_hp0_rresp,m_hp0_rlast);
    if (m_hp2_rvalid && m_hp2_rready)
      $fdisplay(n4_fd,"%0d %0d R2 %016h %0d %0d %0d",n4_cycle,staged,m_hp2_rdata,m_hp2_rid,m_hp2_rresp,m_hp2_rlast);
    if (m_hp0_awvalid && m_hp0_awready)
      $fdisplay(n4_fd,"%0d %0d AW %08h %0d %0d %0d %0d",n4_cycle,staged,m_hp0_awaddr,m_hp0_awid,m_hp0_awlen,m_hp0_awsize,m_hp0_awburst);
    if (m_hp0_wvalid && m_hp0_wready)
      $fdisplay(n4_fd,"%0d %0d W %016h %0d %02h %0d",n4_cycle,staged,m_hp0_wdata,m_hp0_wid,m_hp0_wstrb,m_hp0_wlast);
    if (m_hp0_bvalid && m_hp0_bready)
      $fdisplay(n4_fd,"%0d %0d B %0d %0d",n4_cycle,staged,m_hp0_bid,m_hp0_bresp);
  end
""" + anchor)
    s = replace_one(s, '    $finish;', '    $fclose(n4_fd);\n    $finish;')
    s = replace_one(s,"step<=8192","step<=16384")
    s = replace_one(s, "byte unsigned ddr [0:DDR_BYTES-1];",
                    "localparam integer DDR_FIRST=32'h18000000;\n  byte unsigned ddr [DDR_FIRST:DDR_FIRST+DDR_BYTES-1];")
    s = replace_one(s, "  integer baseline=0,", "  integer revoked=0, stop_samples=0;\n  integer baseline=0,")
    s = replace_one(s, 'if (fault_mode!=0 || fault_used!=0 || isolated || gpio_i[54]) $fatal(1,"wire stop");',
                    '''if (fault_mode!=0 || fault_used!=0 || (!revoked && (isolated || gpio_i[54])))
      $fatal(1,"wire stop before clean revoke");
    if (revoked && (irq || vis_req || !online || dut.accelerator.start || dut.accelerator.ack ||
        m_hp0_awvalid || m_hp0_wvalid || m_hp0_bvalid || m_hp0_arvalid || m_hp2_arvalid ||
        m_hp0_rvalid || m_hp2_rvalid || s_axi_arvalid || s_axi_awvalid || s_axi_wvalid ||
        dut.fence_valid || dut.vis_ack)) $fatal(1,"activity after stop");''')
    s = replace_one(s, "      case(code)", '''      if (revoked) check(code==12 || code==9,"new work after revoke");
      case(code)''')
    s = replace_one(s, "        12: begin reply=gpio_i[63:32]; end", """        12: begin
          reply=gpio_i[63:32];
          if (revoked) begin
            check(stop_samples<2 && isolated && isolate_cause==1 && gpio_i[54] &&
                  gpio_i[53] && gpio_i[63]==gpio_o[23] && !irq && !vis_req, "bad legacy stop");
            stop_samples++;
          end
        end
        13: begin
          check(released==6 && closed==6 && submits==6 && starts==6 && irq_edges==6 &&
                accepted_acks==6 && acks==6 && !level && !irq && !vis_req && online &&
                !isolated && !gpio_i[54] && !rd0_active && !rd2_active && !wr_have_aw &&
                !wr_have_w && !wr_pending_b && !m_hp0_arvalid && !m_hp2_arvalid &&
                !m_hp0_awvalid && !m_hp0_wvalid && !m_hp0_bvalid &&
                gpio_t==64'hffffffff00000000 && a=={8'haf,gpio_i[63],23'b0},"unclean revoke");
          revoked=1;
          gpio_o[31:0]=a;
          repeat(18) @(negedge clk);
          reply=gpio_i[63:32];
          check(isolated && isolate_cause==1 && gpio_i[54] && gpio_i[53] &&
                gpio_i[63]==a[23] && online && !irq && !vis_req, "stop did not settle");
          $display("N4_STOP word=%08h echo=%08h release=%0d cause=%0d",a,reply,released,isolate_cause);
        end""")
    return replace_one(s,'        9: begin\n          check(released==6',
                '''        9: begin
          check(revoked==1 && stop_samples==2 && isolated && isolate_cause==1,"stop not confirmed");
          check(released==6''')


def prepare(outer, folder, pins, snapshot):
    args=[sys.executable,"-I","-B",str(ROOT/worker.SELF),"--prepare-only","--out",str(outer)]
    sp.run(args,cwd=ROOT,timeout=140,check=True)
    folder.mkdir()
    (folder/"board").mkdir()
    for f in pins["peer_c"]:
        shutil.copyfile(snapshot/f,folder/"board"/f)
    shutil.copytree(snapshot/"linux",folder/"linux")
    # n2_wire.h already provides the real core key and descriptor types.
    (folder/"mai2_n2").mkdir()
    (folder/"mai2_n2/n2_linux.h").write_text("/* No Linux calls in this transport. */\n",encoding="ascii")
    # Only the testbench's expected keys and synchronization change. The C
    # adapter mints 1..6 on one lease. No high-word key translation is used.
    bench,addr=wire.bench(folder)
    sv=replace_one(bench.read_text(encoding="utf-8"),
                   "TEST_EPOCH=64'h0000000100000001, TEST_FLOOR=64'h00000000fffffffd",
                   "TEST_EPOCH=64'd1, TEST_FLOOR=64'd0")
    for role, addr_hex in addr.items():
        sv=replace_one(sv, role+"_BASE=32'h"+addr_hex, role+"_BASE=32'h"+ADDR[role])
    addr=ADDR
    bench.write_text(adapt_sv(sv),encoding="utf-8",newline="\n")
    src=(ROOT/wire.C).read_text(encoding="utf-8")
    src=replace_one(src,"int main(void)",'#include "mai_n2_joint_io.h"\nint main(void)')
    src=replace_one(src,"epoch=0x100000001ull,floor_gen=0xfffffffdull","epoch=1ull,floor_gen=0ull")
    src=replace_one(src,'        char name[32];','        joint_wait(phase);\n        char name[32];')
    end="        CHECK(exchange(RELEASE,phase,0)==d.c_bytes);"
    src=replace_one(src,end,end+"\n        joint_return(phase,&t);")
    host=folder/"joint_host.c"
    host.write_text(adapt_host(src),encoding="utf-8",newline="\n")
    for p in wire.WFILES:
        target=folder/"source"/p
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(wire.link.read(wire.BEE/p,pins["wire"]["bee"][p]))
    code=folder/"source"/wire.WFILES[0]
    common=ROOT/"contracts/mai_v2_j13/generated"
    arm=Path(sp.check_output([wire.link.CROSS,"-print-sysroot"],text=True).strip())
    stale,=re.findall(r"(?m)^#define\s+ESTALE\s+(\d+)\b",(arm/"usr/include/asm-generic/errno.h").read_text())
    tools={t:shutil.which(t) for t in ("xvlog","xelab","xsim")}
    need(all(tools.values()),"missing XSim")
    cmd={
        "prepare":args,
        "host_build":[wire.link.HOST,"-std=c11","-O2","-Wall","-Wextra","-Werror",
                      "-I",folder,"-I",common,"-I",code.parent,"-I",(ROOT/IO).parent,
                      "-DESTALE="+stale,"-DPAIRED_BUILD_ID="+pins["build_id"],
                      *["-DTEST_"+k+"=0x"+v for k,v in addr.items()],
                      host,code,"-o",folder/"wire.exe"],
        "xvlog":[tools["xvlog"],"--sv",*[ROOT/r for r in RTL],bench],
        "xelab":[tools["xelab"],"--mt","2","--timescale","1ns/1ps",
                 "--override_timeunit","--override_timeprecision","tb_mai_j2_fenced","-s","joint"],
        "xsim":[tools["xsim"],"joint","--runall","--onerror","quit"],
        "worker":[outer/"mai2-n2-matrix.exe",outer/"jobs.txt","6"],
        "host":[folder/"wire.exe"]
    }
    cmd={k:list(map(str,v)) for k,v in cmd.items()}
    for key in ("host_build","xvlog","xelab"):
        b.invoke(key,cmd[key],folder,folder,300)
    meta=load(outer/"inputs.json")
    need("MAI2_DRIVER_CPU_MOCK" not in json.dumps(meta["compile_commands"]) and
         meta["executable_sha256"]==b.sha(outer/"mai2-n2-matrix.exe"), "unexpected worker")
    need(not list(folder.glob("t[0-9].*")) and not list(folder.glob("q*.req")) and
         not list(outer.glob("cases/*/published.i32le")), "stale transport")
    b.save(folder/"inputs.json",dict(sources=pins,commands=cmd,worker_inputs=b.sha(outer/"inputs.json"),
           generated={p.name:b.sha(p) for p in (bench,host,folder/"wire.exe",code)},
           epoch=1,first_gen=1,last_gen=6,preloaded_commands=0,preloaded_returns=0,
           deployable=False,hardware_executed=False))
    return cmd




def wait_e1(worker_proc, folder, failures):
    try:
        need(worker_proc.wait(timeout=405) == 0, "API worker exit")
        log = (folder/"worker.log").read_text("ascii")
        need([int(v) for v in re.findall(r"handoff gen=(\d+) bytes=\d+ confirmed=1", log)] == list(range(1,7))
             and log.count("N2_LOGICAL_END ") == 5 and
             "N2_MATRIX_PASS logical=5 physical=6 generations=1..6 same_lease=1 op8=1 correct_ACKs=6 final_close=1 fallback=0" in log,
             "worker E1/close")
        need(len(list(folder.parent.glob("cases/*/published.i32le"))) == 5, "unpublished")
        flag = folder/"e1.pending"
        with flag.open("xb") as f:
            f.write(b"X")
        flag.rename(folder/"e1.closed")
    except Exception as exc:
        failures.append(str(exc))


def simulate(folder,cmd):
    for i in wire.PHASES:
        (folder/f"t{i}.go").touch(exist_ok=False)
    procs, failures = [], []
    with (folder/"worker.log").open("xb") as a, (folder/"wire.log").open("xb") as c:
        try:
            for k,log,path in [("worker",a,"t1.go"),("host",c,"q1.req")]:
                p=sp.Popen(cmd[k],cwd=folder,stdout=log,stderr=sp.STDOUT)
                procs.append(p)
                base.joint.wait_file(folder/path,p)
            need(not list(folder.glob("t[2-6].command")) and not list(folder.glob("t?.c.mem"))
                 and not list(folder.glob("t?.status")) and not (folder/"e1.closed").exists(),
                 "unexpected work before RTL")
            watch = threading.Thread(target=wait_e1,args=(procs[0],folder,failures),daemon=True)
            watch.start()
            output=b.invoke("xsim",cmd["xsim"],folder,folder,420)
            watch.join(10)
            need(not watch.is_alive() and not failures and procs[1].wait(timeout=10)==0,
                 f"worker, transport or E1 failed {failures}")
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    return output


def audit(folder,s):
    stream=(folder/"wire.log").read_text(encoding="ascii")
    driver=(folder/"worker.log").read_text(encoding="ascii")
    need("N2_WIRE_C_OK" in stream and "$finish called" in s and
         not re.search(r"(?mi)^\s*(fatal|error):", s) and
         driver.count("N2_MATRIX_PASS logical=5 physical=6 generations=1..6 same_lease=1 op8=1 correct_ACKs=6 final_close=1 fallback=0")==1,
         "incomplete session")
    (requests,)=re.findall(r"(?m)^N2_WIRE_SV_OK requests=(\d+) submits=6 starts=6 irqs=6 acks=6$",s)
    need(int(requests)==sum(line.startswith("TX ") for line in stream.splitlines()),"TX count")
    receipt=load(wire.hw.N2/"session-manifest.json")
    rows=[list(map(int,l.split()[1:])) for l in stream.splitlines() if l.startswith("WIRE ")]
    need(len(rows)==6 and [int(x) for x in re.findall(r"handoff gen=(\d+) bytes=\d+ confirmed=1",driver)]==list(wire.PHASES),
         "unconfirmed tile")
    result=[]
    # Only now read comparison data. No previous DDR file was a DUT input.
    for i,row in enumerate(rows,1):
        need(row[:3]==[i,1,i], "generation remapped")
        f=f"t{i}."
        for ext in ("command","a.mem","b.mem","c.mem","status"):
            need(b.sha(folder/(f+ext))==b.sha(wire.BASE/"n2-matrix02"/(f+ext)) or
                 (ext=="status" and (folder/(f+ext)).read_text().split()==
                  (wire.BASE/"n2-matrix02"/(f+ext)).read_text().split()),"transport diff "+f+ext)
        term=list(map(int,(folder/(f+"status")).read_text().split()))
        need(term==[1,i,0,row[-1],*row[3:-1],1,0,1,i],"status did not come from T")
        result.append(dict(epoch=row[1],generation=i,terminal=term,
                           padded_c=hashlib.sha256(bytes.fromhex((folder/(f+"c.mem")).read_text())).hexdigest()))
    published={}
    for job in receipt["jobs"]:
        out=folder.parent/"cases"/job["label"]/"published.i32le"
        need(b.sha(out)==job["result_sha256"],"publication differs from independent result")
        published[job["label"]]=b.sha(out)
    tx = [line.split() for line in stream.splitlines() if line.startswith("TX ")]
    obs = [line.split() for line in stream.splitlines() if line.startswith("OBS ")]
    need([int(line[2]) for line in obs] == [0,0]+[1,1,2,3]*6 and
         all(len(o)==27 and int(o[5],16)==i for i,o in enumerate(obs,1)), "OBS1 order")
    need([int(t[3]) for t in tx[-4:]]==[13,12,12,9] and
         sum(t[3]=="13" for t in tx)==1 and sum(t[3]=="11" for t in tx)==26*97 and
         sum(t[3]=="3" for t in tx)==7*18, "GPIO counts")
    need(tx[-4][4]=="af800000" and tx[-4][-1]==tx[-3][-1]==tx[-2][-1] and
         int(tx[-3][-1],16)&0xffe00000==0xe0e00000 and "N4_STOP" in s and
         stream.index("N4_E1_CLOSED")<stream.index(" 13 af800000")<stream.index("N4_REVOKE"),
         "post-E1 revoke")
    need((folder/"e1.closed").read_bytes()==b"X" and "N4_PEER pages=26 writes=2648 " in stream,
         "incomplete handoff")
    b.save(folder.parent/"result.json",dict(status="PASS_N4_COLD1_XSIM_ONLY",final=True,
           deployable=False,hardware_executed=False,real_fallbacks=None,logical=5,physical=6,elements=12611,
           contract_sha256=route.PIN,build_id="0x4a340301",epoch=1,tags=result,published=published,
           requests=int(requests),snapshots=len(obs),prior_session=base.SESSION,simulated_ddr=ADDR,dma_pool=list(POOL),
           peer=load(folder/"inputs.json")["sources"]["peer_c"],
           gpio_samples=sum(t[3]=="12" for t in tx),legacy_words=63,ack_count=6,
           final_e1=True,revoke_word=tx[-4][4],stop_hi=tx[-3][-1],revoke_writes=1,simulation_fallbacks=0,
           files={p:b.sha(folder/p) for p in ["inputs.json","wire.log","worker.log","xsim-console.log","e1.closed","axi.log"]},
           served_by="N2 public caller, C register API, Bee ARM/op9 helpers, N3 plane RTL and a model DDR sink",
           omitted=["physical PS and DDR","real Linux provider","GIC","ARM cache","board clocks","ASR"]))
    print(f"N4_COLD1_XSIM_ONLY: {requests} exchanges, 6 tiles, 12611 elements, 26 pages, E1 then revoke")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",required=True,type=Path)
    opt=parser.parse_args()
    outer=opt.out.resolve()
    need(outer.parent==wire.BASE.resolve() and re.fullmatch("n4-normal-[a-z0-9-]+",outer.name)
         and not outer.exists() and os.environ.get("N2_STOP_AT_FIRST_TILE") is None,"fresh N4 run required")
    snapshot=ROOT/"build/n3-observer/obs07"
    need(route.verify()==load(route.REPORT/"n4-route.json"),"unbound hardware")
    pins=identity(snapshot)
    folder=outer/"plane"
    cmd=prepare(outer,folder,pins,snapshot)
    need(identity(snapshot)==pins,"source drift")
    output=simulate(folder,cmd)
    need(identity(snapshot)==pins and all(b.sha(folder/"board"/f)==v for f,v in pins["peer_c"].items()),
         "source drift during run")
    audit(folder,output)


if __name__=="__main__":
    main()
