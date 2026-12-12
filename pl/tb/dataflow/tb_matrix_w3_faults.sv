`timescale 1ns/1ps
// Real MMIO + dual reader + private C. Deliberately drive a synthetic M8
// result row to probe read/write launch races without relying on workload timing.
module tb_matrix_w3_faults;
    bit clk,rstn,m8_fault;
    wire ffn3,cancel,vec_valid,m_tile,input_done,input_offline,done,offline;
    bit [63:0] generation=1;
    bit [31:0] a_base=32'h100ff8,b_base=32'h200fe8,C_BASE=32'h400000;
    bit [7:0] za=1;
    wire [1:0] cmd_valid,rd_ready,sts_ready;
    wire [143:0] cmd;
    wire [127:0] avec,bvec;
    wire [11:0] vec_k;
    wire [3:0] panel;
    wire [63:0] active_generation,wr_data;
    wire [7:0] active_za,wr_keep;
    wire result_ready,c_cmd_valid,wr_valid,wr_last,c_sts_ready;
    wire [71:0] c_cmd;
    bit [1:0] cmd_ready,rd_valid,rd_last,sts_valid,sts_last=3,sts_keep=3;
    bit [15:0] rd_keep,sts;
    bit [127:0] rd_data;
    bit [31:0] result_tag,result_value;
    bit result_valid,c_cmd_ready,wr_ready,c_sts_valid,c_sts_keep=1,c_sts_last=1;
    bit [15:0] result_row,result_col;
    bit [7:0] c_sts=8'h86;
    logic [71:0] hold_cmd;
    `include "matrix_mmio_driver.svh"
    matrix_w0_mmio #(.PREFETCH_B(1),.QUEUE_C(1),.DUAL_HP(1),.OVERLAP_A(1)) dut(
        .tile_retire(1'b0),.vec_ready(1'b0),.*);
    always #5 clk=!clk;
    initial #100000 $fatal(1,"W3 fault watchdog");
    task step;
        @(posedge clk); #1;
    endtask
    task prepare;
        rstn=0; cmd_ready=0; rd_valid=0; rd_last=0; rd_keep='1;
        sts_valid=0; sts=16'h8585; result_valid=0; c_cmd_ready=0;
        wr_ready=0; c_sts_valid=0; c_sts=8'h86;
        repeat(3) step(); rstn=1; step();
        program_job(2); mm_write(16,1);
        while(cmd_valid!=3) step();
        if(cmd[22:0]!=8 || cmd[94:72]!=24) $fatal(1,"wrong first pages");
    endtask
    task issue;
        cmd_ready=3; step(); cmd_ready=0;
        if(rd_ready!==3 || sts_ready!==3) $fatal(1,"read lanes not independent");
    endtask
    task pages;
        rd_valid=3;rd_last=1;step();
        rd_valid=2;rd_last=0;step();
        rd_last=2;step();rd_valid=0;rd_last=0;
    endtask
    task row;
        result_valid=1;
        for(integer i=0;i<16;i++) begin
            result_col=i; result_value=i+7; #1;
            if(!result_ready) $fatal(1,"row blocked");
            step();
        end
        result_valid=0;
    endtask
    task failed(input integer code);
        while(!irq) step();
        if(done || !offline) $fatal(1,"bad job published");
        mm_expect(20,3); mm_expect(24,code);
        mm_write(16,4);mm_expect(20,3);mm_write(16,1,2);
    endtask
    initial begin
        prepare(); issue();
        sts_valid=3;step();sts_valid=0;
        mm_expect(56,2);mm_expect(72,2);
        rd_valid=3; rd_last=1;step(); rd_valid=0;rd_last=0;
        step(); mm_expect(64,16); mm_expect(72,1);
        rd_valid=2;step();rd_last=2;step();rd_valid=0;rd_last=0;
        step(); mm_expect(64,32); mm_expect(72,0);
        if(cmd_valid!==3) $fatal(1,"both next pages missing");
        cmd_ready=3;step();cmd_ready=0;
        mm_expect(56,4);mm_expect(72,2);
        mm_write(16,2);failed(4);
        $display("W3_GUARD_PASS early_status_pending_and_dual_count_abort");

        prepare(); cmd_ready=2;step();cmd_ready=0;hold_cmd=cmd[71:0];
        sts_valid=2;sts=16'h0585;step();sts_valid=0;
        repeat(4) begin
            if(!cmd_valid[0] || cmd[71:0]!==hold_cmd) $fatal(1,"stalled peer CMD withdrawn");
            step();
        end
        cmd_ready=1;step();cmd_ready=0;
        if(cmd_valid) $fatal(1,"launched after fault");
        failed(2); $display("W3_GUARD_PASS hp2_error_preserves_hp0_command");

        prepare();issue(); pages(); row();
        sts_valid=3;sts=16'h8505;step();sts_valid=0;
        if(c_cmd_valid || cmd_valid || vec_valid) $fatal(1,"new work on read error");
        failed(2); $display("W3_GUARD_PASS hp0_error_suppresses_write_and_peer");

        prepare();issue();pages();row();step();
        c_cmd_ready=1;step();c_cmd_ready=0;wr_ready=1;
        repeat(8) step();
        wr_ready=0;
        if(!c_sts_ready) $fatal(1,"write status missing");
        c_sts_valid=1;c_sts=8'h06;sts_valid=3;step();c_sts_valid=0;sts_valid=0;
        if(cmd_valid || c_cmd_valid) $fatal(1,"issued on write failure");
        failed(2);$display("W3_GUARD_PASS failed_write_blocks_both_reads");

        prepare();issue();
        rd_valid=3;rd_last=1;rd_keep=16'hfeff;step();rd_valid=0;
        failed(3); $display("W3_GUARD_PASS bad_hp2_keep");
        $display("W3_GUARDS_PASS");
        $finish;
    end
endmodule
