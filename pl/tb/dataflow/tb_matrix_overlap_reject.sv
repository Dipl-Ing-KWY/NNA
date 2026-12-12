`timescale 1ns/1ps
// Control-only fault injection at the real projection boundary. M8's result
// producer is emulated to place a complete row on the exact rejecting edge.
module tb_matrix_overlap_reject;
    bit clk, rstn, start, cancel, ack, ffn3=1;
    bit [31:0] a_base=32'h100000, b_base=32'h200000, c_base=32'h400000;
    bit [63:0] generation=1;
    bit [7:0] za=1;
    wire cmd_valid, rd_ready, sts_ready, vec_valid, m_tile, input_done, input_offline;
    wire [71:0] cmd, c_cmd;
    wire [127:0] avec,bvec;
    wire [11:0] vec_k;
    wire [3:0] panel;
    wire [63:0] active_generation,wr_data;
    wire [7:0] active_za,wr_keep;
    wire result_ready,c_cmd_valid,wr_valid,wr_last,c_sts_ready,done,offline;
    bit cmd_ready,rd_valid,rd_last,sts_valid,sts_last=1,sts_keep=1,vec_ready;
    bit [7:0] rd_keep=255,sts=8'h85;
    bit [63:0] rd_data;
    bit [31:0] result_tag,result_value;
    bit result_valid,c_cmd_ready,wr_ready,c_sts_valid,c_sts_keep=1,c_sts_last=1;
    bit [15:0] result_row,result_col;
    bit [7:0] c_sts=8'h86;
    matrix_w0_projection #(.PREFETCH_B(1), .QUEUE_C(1)) dut(.tile_retire(1'b0),.*);
    always #5 clk=!clk;
    initial begin #400000; $fatal(1,"cross-fault timeout"); end
    task automatic step;
        @(posedge clk); #1;
    endtask
    task automatic read_chunk;
        integer bytes;
        while(!cmd_valid) step();
        bytes=cmd[22:0];
        cmd_ready=1; step(); cmd_ready=0;
        rd_valid=1;
        for(integer i=0;i<bytes;i+=8) begin
            rd_last=(i+8==bytes); rd_data=i; #1;
            if(!rd_ready) $fatal(1,"blocked before injection");
            step();
        end
        rd_valid=0; rd_last=0; #1;
    endtask
    task automatic setup_overlap;
        rstn=0; start=0; cmd_ready=0; c_cmd_ready=0; wr_ready=0;
        rd_valid=0; rd_last=0; sts_valid=0; sts=8'h85; result_valid=0;
        c_sts_valid=0; c_sts=8'h86; vec_ready=0;
        step(); rstn=1; start=1; step(); start=0;
        // A takes five commands, B0 takes three including its 2048-byte tail.
        repeat(8) begin
            read_chunk(); sts_valid=1; step(); sts_valid=0;
        end
        while(!cmd_valid) step();
        if(cmd[63:32]!=32'h202800 || cmd[22:0]!=2048) $fatal(1,"expected B1");
        read_chunk();
        if (!vec_valid || !sts_ready || rd_ready || offline) $fatal(1,"no prefetch overlap %b", {vec_valid,sts_ready,rd_ready,offline});
        result_valid=1;
        for(integer j=0;j<16;j++) begin
            result_col=j; result_value=j; #1;
            if(!result_ready) $fatal(1,"first row rejected");
            step();
        end
        result_valid=0;
        if(c_cmd_valid || !vec_valid) $fatal(1,"wrong fault alignment");
    endtask
    task automatic ensure_quiet;
        repeat (4) begin
            if (!offline || done || cmd_valid || c_cmd_valid || wr_valid || vec_valid || result_ready)
                $fatal(1,"transaction opened after fault");
            step();
        end
    endtask
    logic [71:0] held;
    initial begin
        setup_overlap();
        sts_valid=1; sts=8'h05; vec_ready=1; #1;
        if(!input_offline || vec_valid || result_ready || !sts_ready) $fatal(1,"late read rejection");
        step(); sts_valid=0; ensure_quiet();
        $display("PD02_PASS read_error_inhibits_new_write_and_vector");

        setup_overlap(); step(); held=c_cmd;
        if(!c_cmd_valid) $fatal(1,"missing offered write");
        rd_valid=1; rd_last=1; // extra R beat after exact BTT, before STS
        step(); rd_valid=0;
        repeat(3) begin
            if(!offline || !c_cmd_valid || c_cmd!==held) $fatal(1,"write offer changed");
            step();
        end
        c_cmd_ready=1; step(); ensure_quiet();
        $display("PD02_PASS bad_read_frame_preserves_old_write");

        for(integer prior=0; prior<2; prior++) begin
            setup_overlap(); step(); c_cmd_ready=1; step(); c_cmd_ready=0;
            wr_ready=1; repeat(8) step(); wr_ready=0;
            if(!c_sts_ready || !sts_ready) $fatal(1,"dual status not pending");
            sts_valid=1;
            if(prior) begin
                step(); sts_valid=0; held=cmd;
                if(!cmd_valid) $fatal(1,"missing offered read");
            end
            c_sts_valid=1; c_sts=8'h06; step(); c_sts_valid=0; sts_valid=0;
            if(prior) begin
                repeat(3) begin
                    if(!offline || !cmd_valid || cmd!==held) $fatal(1,"read offer changed");
                    step();
                end
                cmd_ready=1; step();
            end
            ensure_quiet();
        end
        $display("PD02_PASS write_error_inhibits_new_read_and_preserves_old_read");
        $display("PD02_REJECT_PASS");
        $finish;
    end
endmodule
