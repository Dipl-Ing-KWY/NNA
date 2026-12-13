// Offline simulator transactor. One line requests one reference period (or
// deliberately holds the reference low). No hierarchy access or force.
`timescale 1ns/1ps
module tb_w3_chain;
  reg clk_ref=0, por_n=1, arm=0, precheck_ok=0, host_toggle=0, req_toggle=0;
  reg [7:0] epoch=0, event_epoch=0;
  reg [3:0] event_code=0;
  reg cpu_ok_async=0, link_ok=0, blocked=0, both_held=0, masters_held=0, empty=0;
  reg [7:0] feedback_epoch=0;
  reg sampled_ack;
  wire qualified;
  wire safe_ack_async=link_ok && qualified;
  wire release_cpu, isolate_req, ack_toggle, complete, contained, unknown;
  wire [2:0] stage;
  wire [3:0] reason;
  w3_aon_guard dut (.*);
  w3_hold_feedback qualifier (.*);
  integer rc, run_ref, count, phase;
  initial begin
    count=0;
    $display("BRIDGE 2");
    $fflush();
    forever begin
      rc=$fscanf(32'h8000_0000,"%d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d",
        run_ref, por_n, arm, epoch, precheck_ok, host_toggle, req_toggle,
        event_epoch, event_code, cpu_ok_async, link_ok, blocked, both_held, masters_held, empty, feedback_epoch);
      if (rc != 16) $finish;
      phase=2+(count%5);
      #(phase);
      sampled_ack=safe_ack_async;
      if (run_ref!=0) clk_ref=1;
      #2;
      $display("Q %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d",
        count,release_cpu,isolate_req,ack_toggle,stage,reason,complete,contained,unknown,sampled_ack,qualified);
      $fflush();
      #(8-phase);
      clk_ref=0;
      count=count+1;
    end
  end
endmodule
