`timescale 1ns/1ps
// PD-02 unit probes complement the fixed MMIO replay. No internal state forcing.
module tb_matrix_overlap_faults;
    bit clk, rstn, start, cancel, ack, input_done, input_fault;
    bit [63:0] generation = 1;
    bit [31:0] c_base = 32'h400000;
    bit result_valid, cmd_ready, wr_ready, sts_valid, sts_keep = 1, sts_last = 1;
    bit [31:0] result_tag, result_value;
    bit [15:0] result_row, result_col;
    bit [7:0] sts = 8'h86;
    wire result_ready, cmd_valid, wr_valid, wr_last, sts_ready, done, offline;
    wire [71:0] cmd;
    wire [63:0] wr_data;
    wire [7:0] wr_keep;
    matrix_private_c_writer #(.QUEUE_C(1)) writer(.*);

    bit begin_read, req_ready, committed, read_fault, payload_valid, vec_ready;
    bit [63:0] payload;
    bit [31:0] b_base;
    wire req_valid, is_b, payload_ready, vec_valid, m_tile, read_done, read_offline;
    wire [31:0] base_addr, byte_count;
    wire [3:0] panel;
    wire [63:0] active_generation;
    wire [127:0] avec,bvec;
    wire [11:0] vec_k;
    wire [7:0] active_za;
    matrix_raw_loader #(.PREFETCH_B(1)) loader(
        .start(begin_read), .ffn3(1'b1), .a_base(32'h100000), .za(8'd1),
        .tile_retire(1'b0), .done(read_done), .offline(read_offline), .*);
    always #5 clk = !clk;
    initial begin #200000; $fatal(1,"overlap timeout"); end
    task automatic step;
        @(posedge clk); #1;
    endtask
    task automatic clear_all;
        rstn=0; start=0; cancel=0; ack=0; input_done=0; input_fault=0;
        result_valid=0; result_tag=0; cmd_ready=0; wr_ready=0; sts_valid=0;
        sts=8'h86; generation=1; begin_read=0; req_ready=0; committed=0;
        read_fault=0; payload_valid=0; vec_ready=0; b_base=32'h200000;
        step(); rstn=1; step();
        if (offline || done || cmd_valid || wr_valid || vec_valid || read_offline)
            $fatal(1,"reset leaked old state");
    endtask
    task automatic collect(input integer r);
        for (integer j=0; j<16; j++) begin
            result_valid=1; result_row=r; result_col=j; result_value=r*16+j; #1;
            if (!result_ready) $fatal(1,"row blocked before two slots filled");
            step();
        end
        result_valid=0;
    endtask
    task automatic pending_command;
        clear_all(); start=1; step(); start=0;
        collect(0); step();
        if (!cmd_valid || cmd[63:32]!=c_base || cmd[22:0]!=64) $fatal(1,"first row");
    endtask
    task automatic send_row(input integer r);
        while (!cmd_valid) step();
        if (cmd[63:32]!=c_base+r*768 || cmd[22:0]!=64) $fatal(1,"row address");
        cmd_ready=1; step(); cmd_ready=0;
        wr_ready=1;
        for (integer j=0; j<8; j++) begin
            if (!wr_valid || wr_data[31:0]!==r*16+j*2 || wr_data[63:32]!==r*16+j*2+1 ||
                wr_last!==(j==7) || wr_keep!==8'hff) $fatal(1,"partial row overwritten");
            step();
        end
        wr_ready=0;
        if (!sts_ready || done) $fatal(1,"missing status barrier");
    endtask
    task automatic check_isolated;
        ack=1; step(); ack=0; step();
        if (!offline || done || cmd_valid || wr_valid || result_ready)
            $fatal(1,"escaped writer isolation");
    endtask

    logic [71:0] held_cmd;
    logic [63:0] held_data;
    initial begin
        // Both buffers filled, no command accepted. A third row must stall.
        pending_command(); held_cmd=cmd; collect(1);
        result_valid=1; result_row=2; result_col=0; result_value=32; #1;
        if (result_ready || !cmd_valid || cmd!==held_cmd) $fatal(1,"queue full");
        send_row(0);
        repeat (4) begin
            if (result_ready || cmd_valid || done) $fatal(1,"popped before status");
            step();
        end
        sts_valid=1; #1;
        if (!result_ready) $fatal(1,"slot not reclaimed on successful status");
        step(); result_valid=0; sts_valid=0;
        send_row(1); sts=8'h06; sts_valid=1; step(); sts_valid=0;
        check_isolated();
        $display("PD02_PASS full_queue_pop_and_bad_status");

        // A bad coordinate must not retract an already offered command/data.
        for (integer data_phase=0; data_phase<=1; data_phase++) begin
            pending_command(); held_cmd=cmd;
            if (data_phase) begin cmd_ready=1; step(); cmd_ready=0; end
            held_data=wr_data;
            result_valid=1; result_row=1; result_col=0; result_tag=1; #1;
            if (!result_ready) $fatal(1,"bad coordinate probe not accepted");
            step(); result_valid=0;
            repeat (3) begin
                if (!offline || done || result_ready) $fatal(1,"bad coordinate not isolated");
                if (data_phase ? (!wr_valid || wr_data!==held_data || wr_last || wr_keep!=255)
                               : (!cmd_valid || cmd!==held_cmd)) $fatal(1,"withdrawn offer");
                step();
            end
            cmd_ready=1; wr_ready=1; step(); check_isolated();
        end
        $display("PD02_PASS bad_coordinate_holds_pending_command_and_data");

        // Generation loss between collecting a complete row and its first offer.
        clear_all(); start=1; step(); start=0; collect(0);
        generation=2; step(); check_isolated();
        $display("PD02_PASS generation_loss_before_issue");

        // Delay sealing the first B panel. The next request must use the
        // originally latched address even if the descriptor pins have changed.
        clear_all(); begin_read=1; step(); begin_read=0; b_base=32'h300000;
        for (integer q=0; q<2; q++) begin
            while (!req_valid) step();
            if (is_b!==q[0] || base_addr!==(q ? 32'h200000 : 32'h100000) ||
                byte_count!==(q ? 10240 : 20480)) $fatal(1,"request identity");
            req_ready=1; step(); req_ready=0; payload_valid=1;
            for (integer i=0; i<(q ? 1280 : 2560); i++) begin
                payload=i; #1;
                if (!payload_ready || vec_valid) $fatal(1,"used incomplete data");
                step();
            end
            payload_valid=0;
            repeat (5) begin
                if (vec_valid || payload_ready || req_valid) $fatal(1,"premature commit");
                step();
            end
            committed=1; step(); committed=0;
        end
        while (!req_valid) step();
        if (base_addr!=32'h202800 || !is_b) $fatal(1,"next B address");
        req_ready=1; step(); req_ready=0;
        while (!vec_valid) step();
        payload_valid=1;
        repeat (8) begin
            payload=64'hfeedface;
            if (vec_k!==0 || !vec_valid || bvec!==128'h00000000000000010000000000000000 ||
                panel!==0 || m_tile || !payload_ready) $fatal(1,"prefetch changed held vector");
            step();
        end
        read_fault=1; step(); read_fault=0; step();
        if (!read_offline || vec_valid || payload_ready || req_valid || read_done)
            $fatal(1,"fault during overlap not isolated");
        $display("PD02_PASS panel_commit_and_read_fault_under_stall");
        // A commit on a truncated range must stop both state machines.
        clear_all(); begin_read=1; step(); begin_read=0;
        req_ready=1; step(); req_ready=0;
        payload_valid=1; step(); payload_valid=0; committed=1; step(); committed=0;
        repeat (3) begin
            if (!read_offline || vec_valid || req_valid || payload_ready || read_done)
                $fatal(1,"truncated range published");
            step();
        end
        $display("PD02_PASS premature_commit_stops_fill_and_compute");
        clear_all();
        $display("PD02_FAULTS_PASS");
        $finish;
    end
endmodule
