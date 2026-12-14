`timescale 1ns/1ps
module tb_writer_fault_edge;
  import mai_v2_pkg::*;
  reg clk=0; always #5 clk=~clk;
  reg rstn=0, start=0, running=0, allow_new=1;
  reg [5:0] m=1; reg [7:0] n=4;
  reg [31:0] c_base=32'h1000, c_bytes=16;
  reg m_valid=0, m_last=0;
  wire m_ready;
  reg [63:0] m_data=0; reg [7:0] m_keep=8'hff;
  wire [5:0] awid; wire [31:0] awaddr; wire [3:0] awlen; wire [2:0] awsize;
  wire [1:0] awburst; wire awvalid; reg awready=0;
  wire [5:0] wid; wire [63:0] wdata; wire [7:0] wstrb; wire wlast; wire wvalid; reg wready=0;
  reg [5:0] bid=0; reg [1:0] bresp=0; reg bvalid=0; wire bready;
  wire fault,closed,counts_ok; wire [31:0] transferred,issued,retired;
  integer failures=0;
  reg [31:0] old_awaddr,old_offset;
  reg [63:0] old_wdata;
  reg [32:0] old_addr;
  reg [5:0] old_row; reg [7:0] old_col;
  reg [31:0] old_issued,old_transferred,old_retired;

  mai_j2_writer dut (.*);
  task ck(input cond,input [8*100-1:0] name);
    begin if(cond!==1'b1) begin $display("J3_WRITER_FAIL %0s",name); failures=failures+1; end end
  endtask
  task ticks(input integer ncycles);
    integer i; begin for(i=0;i<ncycles;i=i+1) begin @(posedge clk); #1; end end
  endtask

  initial begin
    #100000; $fatal(1,"J3_WRITER_TIMEOUT");
  end

  initial begin
    // Reset/start captures C base and clears the output cursor.
    rstn=0; start=0; ticks(3); rstn=1; ticks(2); start=1; @(posedge clk); #1; start=0;
    running=1; allow_new=1;
    m_valid=1; m_last=0; m_keep=8'hff; m_data=64'h0706050403020100;
    #1; ck(m_ready==1,"first_old_beat_ready");
    @(posedge clk); #1; m_valid=0;
    ck(issued==1 && awvalid && wvalid,"old_write_exposed_once");
    old_awaddr=awaddr; old_wdata=wdata; old_offset=dut.offset; old_addr=dut.addr;
    old_row=dut.row; old_col=dut.col;

    // Drop permission on a valid new internal beat while the old external
    // AW/W are stalled. The old channels and address cursor must not change.
    allow_new=0; m_valid=1; m_last=1; m_keep=8'hff; m_data=64'h1716151413121110;
    ticks(3);
    ck(m_ready==0,"pending_old_transaction_blocks_new_core_ready");
    ck(awvalid && wvalid && awaddr==old_awaddr && wdata==old_wdata,
       "old_aw_w_stable_during_failure_stall");
    ck(issued==1 && dut.offset==old_offset && dut.addr==old_addr && dut.row==old_row && dut.col==old_col,
       "no_cursor_or_issue_change_while_old_write_pending");
    ck(fault==0,"well_formed_held_input_is_not_misclassified_as_writer_data_fault");

    // Retire only the already exposed AW/W/B transaction.
    m_valid=0; awready=1; wready=1;
    @(posedge clk); #1; awready=0; wready=0;
    ck(!awvalid && !wvalid && bready,"old_aw_w_retired_and_waiting_for_b");
    bvalid=1; bid=0; bresp=0;
    @(posedge clk); #1; bvalid=0; #1;
    $display("J3_WRITER_DRAIN fault=%0b bad_pair=%0b bad_b=%0b bvalid=%0b bready=%0b b_seen=%0b row=%0d col=%0d off=%0d addr=%h last=%0b keep=%h issued=%0d retired=%0d transferred=%0d aw_count=%0d",
             fault,dut.bad_pair,dut.bad_b,bvalid,bready,dut.b_seen,dut.row,dut.col,dut.offset,dut.addr,m_last,m_keep,issued,retired,transferred,dut.aw_count);
    ck(!fault && issued==1 && retired==1 && transferred==8 && dut.aw_count==1,
       "only_old_transaction_counted_and_retired");

    // Now pending is clear and m_ready is high. This is the exact internal
    // discard edge: running && m_valid && m_ready && !allow_new.
    m_valid=1; m_last=1; m_keep=8'hff; m_data=64'h1716151413121110;
    #1; ck(running && m_valid && m_ready && !allow_new,"fault_edge_condition_reached");
    old_offset=dut.offset; old_addr=dut.addr; old_row=dut.row; old_col=dut.col;
    old_issued=issued; old_transferred=transferred; old_retired=retired;
    old_awaddr=awaddr; old_wdata=wdata;
    @(posedge clk); #1;
    ck(!awvalid && !wvalid && awaddr==old_awaddr && wdata==old_wdata,
       "discard_edge_creates_no_aw_w_or_mutates_held_payload");
    ck(dut.offset==old_offset && dut.addr==old_addr && dut.row==old_row && dut.col==old_col,
       "discard_edge_does_not_advance_cursor");
    ck(issued==old_issued && transferred==old_transferred && retired==old_retired,
       "discard_edge_does_not_change_issue_or_retirement_counters");
    m_valid=0; ticks(3);
    ck(!awvalid && !wvalid && issued==1 && retired==1 && transferred==8,
       "no_post_failure_write_after_old_transaction_drains");
    ck(!closed,"partial_job_never_reports_complete_after_discard");
    if(failures!=0) $fatal(1,"J3_WRITER_FAIL count=%0d",failures);
    $display("J3_WRITER_PASS scenario=old_write_drain_then_internal_discard deployable=0");
    $finish;
  end
endmodule
