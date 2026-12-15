#!/usr/bin/env python3
"""Icarus full fenced-receiver op9 consumer-edge revocation comparison."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_ROOT = ROOT / "build/j4-verify/g0-op9"
DEFAULT_FIXTURE = ROOT / "build/j2-verify/g0-fenced01"
IV = Path("D:/iverilog/bin/iverilog.exe")
VVP = Path("D:/iverilog/bin/vvp.exe")
RTL = [
    "contracts/mai_v2_j13/generated/mai_v2_pkg.sv",
    "pl/rtl/control/mai_j2_mmio.sv",
    "pl/rtl/dataflow/m7_a_panel_cache.sv",
    "pl/rtl/compute/systolic_array.sv",
    "pl/rtl/compute/compute_engine_top.sv",
    "pl/rtl/compute/m8_pd_gemv.sv",
    "pl/rtl/compute/m8_prefill_decode_top.sv",
    "pl/rtl/control/matrix_w0_panel_read.sv",
    "pl/rtl/integration/m8_pd_hp_top.sv",
    "pl/rtl/dataflow/mai_j2_mm2s.sv",
    "pl/rtl/dataflow/mai_j2_writer.sv",
    "pl/rtl/integration/mai_j2_top.sv",
    "pl/rtl/dataflow/mai_j2_bus_watch.sv",
    "pl/rtl/integration/mai_j2_fenced_top.sv",
    "pl/rtl/integration/mai_j3_platform.sv",
    "pl/rtl/integration/mai_j3_plane.sv",
]
TB_SOURCE = ROOT / "pl/tb/integration/tb_mai_j2_fenced.sv"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def transform(source: str) -> str:
    source = source.replace("module tb_mai_j2_fenced;", "module tb_mai_j2_fenced #(parameter integer GUARD=0, REVOKE_DIR=0, TEST_VALID=0);")
    source = source.replace("  integer cycle_count=0,", "  logic hold_first_ar=0;\n  logic [31:0] held_araddr; logic [3:0] held_arlen; logic [5:0] held_arid;\n  integer cycle_count=0,")
    source = source.replace("assign m_hp0_arready = rstn && !rd0_active && ((cycle_count%5)!=0);",
                            "assign m_hp0_arready = rstn && !hold_first_ar && !rd0_active && ((cycle_count%5)!=0);")
    source = source.replace('  `include "mai_j2_vectors.svh"', '')
    source = source.replace("  mai_j2_fenced_top dut (.*);", """  logic [63:0] gpio_o=0, gpio_t=64'hffff_ffff_0000_0000;
  wire [63:0] gpio_i;
  mai_j3_plane #(.G0_SYNC_GUARD(GUARD!=0)) dut (.*);""")
    start = source.index("  task automatic fence_open(")
    end = source.index("  task automatic axil_write(", start)
    transport = r'''  task automatic emio_send(input logic [3:0] op,input logic [15:0] value);
    integer timeout;
    begin
      @(negedge clk); gpio_o[31:0]={8'hae,gpio_o[23],op,3'b000,value};
      timeout=0;
      while(gpio_i[63]!==gpio_o[23] || gpio_i[52:32]!=={op,1'b1,value}) begin
        @(negedge clk); timeout=timeout+1;
        if(timeout>30 || isolated || gpio_i[54]) $fatal(1,"G0_EMIO setup timeout op=%0d",op);
      end
      repeat(2) @(negedge clk);
      gpio_o[23]=~gpio_o[23];
      timeout=0;
      while(gpio_i[63]!==gpio_o[23]) begin
        @(negedge clk); timeout=timeout+1;
        if(timeout>30 || isolated || gpio_i[54]) $fatal(1,"G0_EMIO commit timeout op=%0d",op);
      end
    end
  endtask
  task automatic emio_op9_revoke(input logic [63:0] ep,input logic [63:0] gen);
    logic [127:0] value; integer i; integer timeout;
    begin
      value={gen,ep};
      for(i=0;i<8;i=i+1) emio_send(i[3:0],value[i*16+:16]);
      @(negedge clk); gpio_o[31:0]={8'hae,gpio_o[23],4'd9,3'b000,16'd0};
      timeout=0;
      while(gpio_i[63]!==gpio_o[23] || gpio_i[52:32]!=={4'd9,1'b1,16'd0}) begin
        @(negedge clk); timeout=timeout+1;
        if(timeout>30 || isolated || gpio_i[54]) $fatal(1,"G0_EMIO op9 setup timeout");
      end
      repeat(2) @(negedge clk);
      gpio_o[23]=~gpio_o[23];
      repeat(2) @(posedge clk);
      // Revoke O[31:24] while the commit is in the synchronizer pipeline.
      @(negedge clk);
      if(REVOKE_DIR) gpio_t=64'hffff_ffff_0000_0001;
      else gpio_o[31:24]=8'hAD;
      repeat(8) @(posedge clk);
      $display("G0_EMIO_REVOKE op=9 tag=%0d/%0d online=%0d isolated=%0d irq=%0d",ep,gen,online,isolated,irq);
    end
  endtask
  task automatic emio_proof(input logic [63:0] ep,input logic [63:0] gen,input logic [3:0] op);
    logic [127:0] value; integer i;
    begin
      value={gen,ep};
      for(i=0;i<8;i=i+1) emio_send(i[3:0],value[i*16+:16]);
      emio_send(op,0);
    end
  endtask
  task automatic fence_open(input integer ep,input integer floor_gen);
    begin
      repeat(9) @(negedge clk);
      check(!online && !isolated && gpio_i[53],"boot not neutral before fence");
      emio_proof(ep,floor_gen,8);
      repeat(3) @(negedge clk);
      check(online && !isolated && gpio_i[62],"missing real EMIO admission");
      axil_read(MAI_REG_BUILD_ID,readback); check(readback==(GUARD ? 32'h4a340001 : 32'h4a330003),"source-only BUILD_ID mismatch");
      @(negedge clk);
      $display("G0_FENCE epoch=%0d online=%0d guard=%0d",ep,online,GUARD);
    end
  endtask
'''
    source = source[:start] + transport + source[end:]

    # Replace the direct sideband ACK with real GPIO words. On the guarded
    # run, synchronized revocation is timed between producer pulse and the
    # fenced receiver's consume edge.
    needle = '    check(vis_ack==0,"ack driver was not low before wrong-tag pulse");'
    start = source.index(needle)
    end = source.index('    axil_read(MAI_REG_T_ERROR,v);check(v==MAI_ERR_OK', start)
    block = r'''    rd0_got=obs_ar0; rd2_got=obs_ar2; wr_got=obs_aw;
    emio_op9_revoke(job_epoch,gen);
    if(GUARD==0) begin
      timeout=0;while(!irq)begin @(posedge clk);timeout=timeout+1;if(timeout>100)$fatal(1,"baseline op9 success terminal timeout");end
      axil_read(MAI_REG_T_VALID,v);check(v==1,"baseline revoke did not leave accepted T valid");
      axil_read(MAI_REG_T_ERROR,v);check(v==MAI_ERR_OK,"baseline accepted terminal error changed");
      axil_read(MAI_REG_T_PROOF,v);check(v==MAI_SUCCESS_MASK,"baseline accepted terminal proof missing");
      @(negedge clk);gpio_t=64'hffff_ffff_0000_0000;gpio_o[31:24]=8'hAE;
      repeat(12) @(posedge clk);
      axil_read(MAI_REG_T_VALID,v);check(v==1 && irq,"late revocation overwrote accepted terminal/IRQ");
      axil_read(MAI_REG_T_ERROR,v);check(v==MAI_ERR_OK,"late revocation changed prior terminal error");
      axil_read(MAI_REG_T_PROOF,v);check(v==MAI_SUCCESS_MASK,"late revocation changed prior success proof");
      $display("G0_OP9_BASELINE consumer=accepted despite synchronized revoke online=%0d isolated=%0d irq=%0d",online,isolated,irq);
      $finish;
    end else begin
      timeout=0;while(!isolated && timeout<30)begin @(posedge clk);timeout=timeout+1;end
      check(isolated,"op9 revoke did not isolate real receiver");
      check(!vis_req && !irq,"op9 revoke did not close visibility / prevent success IRQ");
      axil_read(MAI_REG_T_VALID,v);check(v==0,"op9 revoke published a terminal before visibility witness");
      check(obs_ar0==rd0_got && obs_ar2==rd2_got && obs_aw==wr_got,
            "op9 revoke caused additional DMA commands");
      @(negedge clk);gpio_t=64'hffff_ffff_0000_0000;gpio_o[31:24]=8'hAE;
      repeat(12) @(posedge clk);
      check(isolated && !vis_req && !irq,
            "restored grant retried the stale op9 or escaped isolation");
      axil_read(MAI_REG_T_VALID,v);check(v==0,"restored grant published stale visibility");
      check(obs_ar0==rd0_got && obs_ar2==rd2_got && obs_aw==wr_got,
            "restored grant issued additional DMA commands");
      $display("G0_OP9_CANDIDATE consumer=rejected pending_unpublished=1 isolated=%0d vis_req=%0d irq=%0d",isolated,vis_req,irq);
      $finish;
    end
'''
    source = source[:start] + block + source[end:]

    # Independently stall the first public HP0 AR transfer, revoke after
    # VALID is visibly presented, and demand that payload/VALID remain held.
    submit = '    job_generation=gen;write_desc(op,m,k,n,za,0);axil_write(MAI_REG_SUBMIT,MAI_SUBMIT_KEY);axil_read(MAI_REG_CONTROL_RC,v);check(v==0,"submit rejected");'
    source = source.replace(submit, '    job_generation=gen;write_desc(op,m,k,n,za,0);if(TEST_VALID) hold_first_ar=1;axil_write(MAI_REG_SUBMIT,MAI_SUBMIT_KEY);axil_read(MAI_REG_CONTROL_RC,v);check(v==0,"submit rejected");')
    wait_vis = '    timeout=0;while(!vis_req)begin @(posedge clk);timeout=timeout+1;if(timeout>200000)$fatal(1,"vis_req timeout case=%s",MAI_J2_TILE_CASE[ti]);end'
    valid_case = r'''    if(TEST_VALID) begin
      timeout=0;while(!m_hp0_arvalid)begin @(posedge clk);timeout=timeout+1;if(timeout>100)$fatal(1,"stalled HP0 ARVALID timeout");end
      held_araddr=m_hp0_araddr;held_arlen=m_hp0_arlen;held_arid=m_hp0_arid;
      @(negedge clk);
      if(REVOKE_DIR) gpio_t=64'hffff_ffff_0000_0001;
      else gpio_o[31:24]=8'hAD;
      repeat(12) @(posedge clk);
      check(m_hp0_arvalid && m_hp0_araddr==held_araddr && m_hp0_arlen==held_arlen && m_hp0_arid==held_arid,
            "presented HP0 VALID/payload retracted or changed under READY low");
      check(!m_hp0_arready,"stalled AXI READY unexpectedly rose");
      check(!irq,"incomplete DMA raised completion IRQ");
      if(GUARD) check(isolated,"guard did not isolate after HP0 VALID presented");
      $display("G0_VALID guard=%0d revoke=%0d held=1 addr=%08x len=%0d",GUARD,REVOKE_DIR,held_araddr,held_arlen);
      $finish;
    end
'''
    source = source.replace(wait_vis, valid_case + wait_vis)

    # Bind this independent run to the canonical min tile without importing
    # generator-only unpacked string-array syntax unsupported by Icarus.
    source = source.replace(
        "m=MAI_J2_TILE_M[ti];k=MAI_J2_TILE_K[ti];n=MAI_J2_TILE_N[ti];za=MAI_J2_TILE_ZA[ti];op=MAI_J2_TILE_OP[ti];stem=MAI_J2_TILE_STEM[ti];",
        'm=1;k=1;n=1;za=0;op=MAI_OP_GEMV;stem="min_t000";')
    source = source.replace('MAI_J2_TILE_CASE[ti]', '"min"')
    source = source.replace("m=MAI_J2_TILE_M[ti];k=MAI_J2_TILE_K[ti];n=MAI_J2_TILE_N[ti];za=MAI_J2_TILE_ZA[ti];op=MAI_J2_TILE_OP[ti];",
                            "m=1;k=1;n=1;za=0;op=MAI_OP_GEMV;")
    source = source.replace("MAI_J2_TILE_STEM[ti]", '"min_t000"')
    source = source.replace("s_axi_awaddr=addr;", "s_axi_awaddr=32'h43c00000+addr;")
    source = source.replace("s_axi_araddr=addr;", "s_axi_araddr=32'h43c00000+addr;")

    # Run only the canonical first tile (M=1 GEMV). It still executes the real
    # compute, dual HP reads, output write and fenced receiver.
    start = source.rindex("  initial begin")
    end = source.index("endmodule", start)
    source = source[:start] + r'''  initial begin
    for(integer z=0;z<DDR_BYTES;z=z+1) ddr[z]=0;
    repeat(5) @(posedge clk); @(negedge clk); rstn=1;
    fence_open(1,0);
    axil_write(MAI_REG_ARM_EPOCH_LO,32'd1); axil_write(MAI_REG_ARM_EPOCH_HI,0);
    axil_write(MAI_REG_ARM_FLOOR_LO,0); axil_write(MAI_REG_ARM_FLOOR_HI,0);
    axil_write(MAI_REG_ARM_COMMIT,MAI_ARM_KEY); axil_read(MAI_REG_CONTROL_RC,readback);
    check(readback==0,"arm rejected");
    ti=0; job_generation=0; run_tile(0,1,1);
    $display("G0_OP9_PASS guard=%0d build_id=%08x",GUARD,GUARD?32'h4a340001:32'h4a330003);
    $finish;
  end
''' + source[end:]
    source = source.replace("readback==32'h4a320002", "readback==(GUARD ? 32'h4a340001 : 32'h4a330003)")
    return source


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    args = parser.parse_args()
    fixture = args.fixture.resolve()
    if not (fixture / "mai_j2_vectors.svh").is_file() or not (fixture / "min_t000_a.mem").is_file():
        raise RuntimeError(f"missing frozen first-tile fixture in {fixture}")
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    base = OUT_ROOT / datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%SZ")
    out = base
    index = 1
    while out.exists():
        out = base.with_name(base.name + f"-{index:02d}")
        index += 1
    out.mkdir()
    bench = out / "tb_g0_op9.sv"
    bench.write_text(transform(TB_SOURCE.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    for p in fixture.glob("*.mem"):
        shutil.copyfile(p, out / p.name)
    sources = [ROOT / x for x in RTL] + [bench]
    manifest = {
        "baseline_commit": "0e123bc340ee57b7cd3509a3cc8d45f20f333497",
        "spec_sha256": "d3d8fa1f31792787db4d475ba6559a5651b8fd9e32d114e7ef86619add2bdd03",
        "fixture_root": str(fixture),
        "fixture_sha256": {p.name: sha(p) for p in sorted(fixture.glob("*.mem")) if p.name.startswith("min_")},
        "fixture_include_sha256": sha(fixture / "mai_j2_vectors.svh"),
        "rtl_sha256": {x: sha(ROOT / x) for x in RTL},
        "testbench_sha256": sha(bench),
        "tool_version": subprocess.run([str(IV), "-V"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.decode("utf-8", "replace").splitlines()[0],
        "runs": [],
    }
    for mode in ("header", "direction", "valid-header", "valid-direction"):
      test_valid=mode.startswith("valid-")
      rev_dir=mode.endswith("direction")
      for guard in (0, 1):
        suffix=f"guard{guard}-{mode}"
        image=out/f"{suffix}.vvp"; c_log=out/f"{suffix}.compile.log"; r_log=out/f"{suffix}.run.log"
        c_cmd=[str(IV),"-g2012","-Wall","-I",str(out),"-s","tb_mai_j2_fenced",
               f"-Ptb_mai_j2_fenced.GUARD={guard}",f"-Ptb_mai_j2_fenced.REVOKE_DIR={int(rev_dir)}",
               f"-Ptb_mai_j2_fenced.TEST_VALID={int(test_valid)}",
               "-o",str(image),*map(str,sources)]
        with c_log.open("wb") as f: cp=subprocess.run(c_cmd,cwd=ROOT,stdout=f,stderr=subprocess.STDOUT,timeout=120)
        rp=None
        if cp.returncode==0:
            with r_log.open("wb") as f: rp=subprocess.run([str(VVP),"-n",str(image)],cwd=out,stdout=f,stderr=subprocess.STDOUT,timeout=120)
        manifest["runs"].append({"guard":guard,"revocation":mode,"compile_command":c_cmd,"compile_exit":cp.returncode,
                                 "compile_log_sha256":sha(c_log),"run_exit":None if rp is None else rp.returncode,
                                 "run_log_sha256":sha(r_log) if r_log.exists() else None})
        if cp.returncode or rp is None or rp.returncode:
            (out/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8",newline="\n")
            print(out/"manifest.json")
            return 1
    (out/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8",newline="\n")
    print(out/"manifest.json")
    return 0 if all(r["compile_exit"]==0 and r["run_exit"]==0 for r in manifest["runs"]) and len(manifest["runs"])==8 else 1


if __name__ == "__main__":
    raise SystemExit(main())
