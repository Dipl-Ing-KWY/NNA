#!/usr/bin/env python3
"""Independent Icarus comparison for G0 op8 receiver-edge revocation."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_ROOT = ROOT / "build/j4-verify/g0-consumer"
IV = Path("D:/iverilog/bin/iverilog.exe")
VVP = Path("D:/iverilog/bin/vvp.exe")
PLANE = ROOT / "pl/rtl/integration/mai_j3_plane.sv"
PLATFORM = ROOT / "pl/rtl/integration/mai_j3_platform.sv"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def interface_declarations() -> str:
    text = PLANE.read_text(encoding="utf-8")
    header = text.split(");", 1)[0]
    ports = []
    direction = width = None
    for item in header.split(","):
        decl = re.search(r"\b(input|output)\s+(?:wire|logic)\s*(\[[^]]+\])?", item)
        if decl:
            direction, width = decl.group(1), decl.group(2) or ""
        if direction is None:
            continue
        name = re.search(r"(\w+)\s*$", item)
        if name:
            ports.append((direction, width, name.group(1)))
    if len(ports) != 85 or len({p[2] for p in ports}) != 85:
        raise RuntimeError(f"mai_j3_plane public interface changed: parsed {len(ports)} unique ports, expected 85")
    rows = []
    for direction, width, name in ports:
        kind = "reg" if direction == "input" else "wire"
        init = " = 0" if direction == "input" else ""
        rows.append(f"  {kind} {width} {name}{init};" if width else f"  {kind} {name}{init};")
    return "\n".join(rows)


TB_TEMPLATE = r'''`timescale 1ns/1ps
`default_nettype none
module tb_g0_consumer;
  parameter integer GUARD = 0;
  parameter integer REVOKE_DIR = 0;
  @@DECLS@@
  integer errors=0;
  reg toggle=0;
  localparam [31:0] AUTH=32'hAE000000;
  localparam [63:0] OUTPUT_DIR=64'hffff_ffff_0000_0000;
  always #5 clk=~clk;
  mai_j3_plane #(.G0_SYNC_GUARD(GUARD!=0)) dut (.*);

  task check(input integer ok, input [8*100-1:0] msg);
    begin if (!ok) begin $display("G0_FAIL %0s",msg); errors=errors+1; end end
  endtask
  task ticks(input integer n);
    integer i; begin for(i=0;i<n;i=i+1) begin @(posedge clk); #1; end end
  endtask
  function [31:0] frame(input [31:0] auth, input bit tog, input [3:0] op, input [15:0] data);
    frame=auth | {8'b0,tog,op,3'b0,data};
  endfunction
  task reset_case;
    begin
      rstn=0; gpio_o=0; gpio_t=64'hffff_ffff_ffff_ffff;
      s_axi_awaddr=0;s_axi_awprot=0;s_axi_awvalid=0;s_axi_wdata=0;s_axi_wstrb=0;s_axi_wvalid=0;s_axi_bready=0;
      s_axi_araddr=0;s_axi_arprot=0;s_axi_arvalid=0;s_axi_rready=0;
      m_hp0_arready=0;m_hp0_rid=0;m_hp0_rdata=0;m_hp0_rresp=0;m_hp0_rlast=0;m_hp0_rvalid=0;
      m_hp2_arready=0;m_hp2_rid=0;m_hp2_rdata=0;m_hp2_rresp=0;m_hp2_rlast=0;m_hp2_rvalid=0;
      m_hp0_awready=0;m_hp0_wready=0;m_hp0_bid=0;m_hp0_bresp=0;m_hp0_bvalid=0;
      ticks(4); rstn=1; gpio_t=OUTPUT_DIR; ticks(8); toggle=0;
      check(!online && !isolated && !irq,"reset neutral status");
    end
  endtask
  task send_word(input [3:0] op,input [15:0] data);
    integer i; bit next_toggle; begin
      next_toggle=~toggle;
      @(negedge clk); gpio_t=OUTPUT_DIR; gpio_o[31:0]=frame(AUTH,toggle,op,data);
      i=0; while((gpio_i[48]!==1'b1 || gpio_i[52:49]!==op || gpio_i[47:32]!==data) && i<24) begin @(posedge clk); #1; i=i+1; end
      $display("G0_TRACE prep op=%0d toggle=%0d status=%016x",op,toggle,gpio_i);
      check(gpio_i[48]===1'b1,"public prepared echo");
      @(negedge clk); gpio_o[31:0]=frame(AUTH,next_toggle,op,data);
      i=0; while(gpio_i[63]!==next_toggle && i<24) begin @(posedge clk); #1; i=i+1; end
      $display("G0_TRACE seen op=%0d toggle=%0d status=%016x",op,next_toggle,gpio_i);
      check(gpio_i[63]===next_toggle,"public seen toggle"); toggle=next_toggle;
      @(negedge clk); gpio_o[31:0]=frame(AUTH,toggle,op,data); ticks(2);
    end endtask
  task send_epoch;
    begin
      send_word(0,16'h7788);send_word(1,16'h5566);send_word(2,16'h3344);send_word(3,16'h1122);
      send_word(4,16'h2211);send_word(5,16'h4433);send_word(6,16'h6655);send_word(7,16'h8877);
    end
  endtask
  task revoke_at_op8_consumer;
    integer i; bit next_toggle; begin
      next_toggle=~toggle;
      @(negedge clk); gpio_t=OUTPUT_DIR; gpio_o[31:0]=frame(AUTH,toggle,8,0);
      i=0; while((gpio_i[48]!==1'b1 || gpio_i[52:49]!==4'd8 || gpio_i[47:32]!==16'd0) && i<24) begin @(posedge clk); #1; i=i+1; end
      check(gpio_i[48]===1'b1,"op8 prepared before revocation");
      @(negedge clk); gpio_o[31:0]=frame(AUTH,next_toggle,8,0);
      // Let commit reach sync; then revoke so sync changes on the edge that
      // emits fence_valid while sample still contains the prepared commit.
      @(posedge clk); @(posedge clk); #1;
      @(negedge clk);
      if(REVOKE_DIR) gpio_t=OUTPUT_DIR | 64'd1;
      else gpio_o[31:0]=frame(32'h6E000000,next_toggle,8,0);
      repeat(4) @(posedge clk); #1;
      toggle=next_toggle;
      ticks(8);
      if (GUARD==0) begin
        check(online,"legacy receiver consumes op8 pulse despite synchronized revocation");
        $display("G0_BASELINE op8_consumer_edge=ACCEPTED online=%0d isolated=%0d",online,isolated);
      end else begin
        check(!online && isolated,"guard blocks op8 at real fenced receiver edge");
        $display("G0_CANDIDATE op8_consumer_edge=REJECTED online=%0d isolated=%0d",online,isolated);
      end
      check(!irq && obs_ar0==0 && obs_ar2==0 && obs_aw==0,"revocation did not create DMA or IRQ success");
      gpio_t=OUTPUT_DIR; gpio_o[31:0]=frame(AUTH,toggle,8,0); ticks(12);
      if (GUARD!=0) check(!online,"restored authorization does not replay stale op8");
    end endtask
  task legal_op8_after_reset;
    begin
      reset_case(); send_epoch(); send_word(8,0); ticks(6);
      check(online && !isolated,"fresh legal op8 admission after common reset");
      check(!irq && obs_ar0==0 && obs_ar2==0,"admission alone does not claim DMA completion");
      $display("G0_CASE reset_recovery=PASS online=%0d",online);
    end
  endtask
  task prepared_revoke_restore;
    integer i; bit next_toggle;
    begin
      reset_case(); next_toggle=~toggle;
      @(negedge clk); gpio_o[31:0]=frame(AUTH,toggle,0,16'h1234);
      i=0;while((gpio_i[48]!==1'b1 || gpio_i[52:49]!==4'd0 || gpio_i[47:32]!==16'h1234) && i<24) begin @(posedge clk); #1; i=i+1; end
      check(gpio_i[48] && gpio_i[52:49]==0 && gpio_i[47:32]==16'h1234,"first word prepared before revoke");
      @(negedge clk);
      if(REVOKE_DIR) gpio_t=OUTPUT_DIR|64'd1;
      else gpio_o[31:24]=8'h6E;
      ticks(8);
      gpio_t=OUTPUT_DIR;gpio_o[31:0]=frame(AUTH,toggle,0,16'h1234);ticks(8);
      @(negedge clk);gpio_o[31:0]=frame(AUTH,next_toggle,0,16'h1234);
      ticks(12);
      if(GUARD) begin
        check(gpio_i[54] && gpio_i[63]===toggle && !online,"restored authorization accepted a stale prepared first word");
        $display("G0_PREPARED_CANDIDATE revoke=%0d rejected=1 seen=%0d",REVOKE_DIR,gpio_i[63]);
      end else begin
        check(!online,"legacy admitted a fence from a partial first word");
        $display("G0_PREPARED_BASELINE revoke=%0d seen_after_restored_stable_window=%0d failed=%0d prepared=%0d (restaging may occur)",REVOKE_DIR,gpio_i[63],gpio_i[54],gpio_i[48]);
      end
    end
  endtask
  initial begin
    reset_case(); send_epoch(); revoke_at_op8_consumer();
    prepared_revoke_restore(); legal_op8_after_reset();
    if(errors) $fatal(1,"G0_FAIL count=%0d guard=%0d",errors,GUARD);
    $display("G0_PASS guard=%0d build_id=%08x",GUARD,GUARD?32'h4a340001:32'h4a330003);
    $finish;
  end
endmodule
`default_nettype wire
'''


def run(argv: list[str], cwd: Path, log: Path) -> int:
    with log.open("wb") as stream:
        result = subprocess.run(argv, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT, timeout=60)
    return result.returncode


def main() -> int:
    if not IV.is_file() or not VVP.is_file():
        raise RuntimeError("D:/iverilog/bin/iverilog.exe and vvp.exe are required")
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    base = OUT_ROOT / datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%SZ")
    OUT = base
    suffix = 1
    while OUT.exists():
        OUT = base.with_name(base.name + f"-{suffix:02d}")
        suffix += 1
    OUT.mkdir(exist_ok=False)
    bench = OUT / "tb_g0_consumer.sv"
    bench.write_text(TB_TEMPLATE.replace("@@DECLS@@", interface_declarations()), encoding="utf-8", newline="\n")
    sources = [
        ROOT / "contracts/mai_v2_j13/generated/mai_v2_pkg.sv",
        ROOT / "pl/rtl/control/mai_j2_mmio.sv",
        ROOT / "pl/rtl/dataflow/m7_a_panel_cache.sv",
        ROOT / "pl/rtl/compute/systolic_array.sv",
        ROOT / "pl/rtl/compute/compute_engine_top.sv",
        ROOT / "pl/rtl/compute/m8_pd_gemv.sv",
        ROOT / "pl/rtl/compute/m8_prefill_decode_top.sv",
        ROOT / "pl/rtl/control/matrix_w0_panel_read.sv",
        ROOT / "pl/rtl/integration/m8_pd_hp_top.sv",
        ROOT / "pl/rtl/dataflow/mai_j2_mm2s.sv",
        ROOT / "pl/rtl/dataflow/mai_j2_writer.sv",
        ROOT / "pl/rtl/integration/mai_j2_top.sv",
        ROOT / "pl/rtl/dataflow/mai_j2_bus_watch.sv",
        ROOT / "pl/rtl/integration/mai_j2_fenced_top.sv",
        PLATFORM, PLANE, bench,
    ]
    manifest = {
        "baseline_commit": "0e123bc340ee57b7cd3509a3cc8d45f20f333497",
        "spec_sha256": "d3d8fa1f31792787db4d475ba6559a5651b8fd9e32d114e7ef86619add2bdd03",
        "scenario": "real mai_j3_plane -> platform + mai_j2_fenced_top op8 consumption edge revocation",
        "sources": {str(p.relative_to(ROOT)): sha(p) for p in sources},
        "tools": {}, "runs": [],
    }
    for tool, args in (("iverilog", [str(IV), "-V"]), ("vvp", [str(VVP), "-V"])):
        proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10)
        manifest["tools"][tool] = proc.stdout.decode("utf-8", "replace").splitlines()[:3]
    for mode in ("header", "direction"):
      for guard in (0, 1):
        suffix=f"guard{guard}-{mode}"
        image=OUT/f"{suffix}.vvp"; compile_log=OUT/f"{suffix}.compile.log"; run_log=OUT/f"{suffix}.run.log"
        compile_cmd=[str(IV),"-g2012","-Wall","-s","tb_g0_consumer",
                     f"-Ptb_g0_consumer.GUARD={guard}",
                     f"-Ptb_g0_consumer.REVOKE_DIR={int(mode=='direction')}",
                     "-o",str(image),*map(str,sources)]
        rc_compile=run(compile_cmd,ROOT,compile_log)
        rc_run=run([str(VVP),str(image)],ROOT,run_log) if rc_compile==0 else None
        manifest["runs"].append({"guard":guard,"revocation":mode,"compile_command":compile_cmd,
                                 "compile_exit":rc_compile,"compile_log_sha256":sha(compile_log),
                                 "run_command":[str(VVP),str(image)] if rc_compile==0 else None,
                                 "run_exit":rc_run,"run_log_sha256":sha(run_log) if run_log.exists() else None})
        if rc_compile!=0 or rc_run!=0:
            (OUT/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8",newline="\n")
            return 1
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(OUT / "manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
