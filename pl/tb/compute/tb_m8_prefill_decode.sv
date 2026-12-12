`timescale 1ns/1ps
`ifdef PD_OPT_ON
`define PD_ENABLE_VALUE 1
`else
`define PD_ENABLE_VALUE 0
`endif
`ifdef PD_GEMV_ON
`define PD_DECODE_VALUE 1
`else
`define PD_DECODE_VALUE 0
`endif
module tb_m8_prefill_decode;
    localparam integer MAX_INPUT_BEATS = 68096;
    localparam integer MAX_OUTPUT_BEATS = 3072;
    localparam bit ENABLE_PD = `PD_ENABLE_VALUE;
    localparam bit DECODE_IMPL = `PD_DECODE_VALUE;
    `ifdef PD_OVERLAP
    localparam bit ENABLE_PD2 = 1'b1;
    `else
    localparam bit ENABLE_PD2 = 1'b0;
    `endif
    logic clk = 1'b0;
    always #5 clk = ~clk;

    logic rstn = 1'b0, ack = 1'b0;
    logic cmd_valid = 1'b0;
    wire cmd_ready;
    logic [1:0] cmd_mode = '0;
    logic [5:0] cmd_m = '0;
    logic [7:0] cmd_n = '0;
    logic [11:0] cmd_k = '0;
    logic [7:0] cmd_za = '0;
    logic s_valid = 1'b0;
    wire s_ready;
    logic [63:0] s_data = '0;
    logic s_last = 1'b0;
    wire m_valid;
    logic m_ready = 1'b0;
    wire [63:0] m_data;
    wire [7:0] m_keep;
    wire m_last;
    wire busy, done, error, irq;

    m8_prefill_decode_top #(.ENABLE_PD(ENABLE_PD), .DECODE_IMPL(DECODE_IMPL), .ENABLE_PD2(ENABLE_PD2)) dut (.*);

    logic [63:0] input_words [0:MAX_INPUT_BEATS-1];
    integer cycle_count = 0;
    integer exp_fd = 0;
    integer input_count = 0;
    integer input_a_count = 0, input_b_count = 0;
    integer tile_accept_count = 0;
    integer prefetch_mac = 0, c_full_cycles = 0, max_pairs = 0, pairs_live = 0;
    integer queued_stall = 0;
    integer input_stall_count = 0, input_a_stall_count = 0, input_b_stall_count = 0;
    integer output_stall_count = 0;
    integer output_count = 0;
    integer cmd_cycle = -1, first_a_cycle = -1, last_a_cycle = -1;
    integer first_b_cycle = -1, last_b_cycle = -1;
    integer first_c_cycle = -1, last_c_cycle = -1, done_cycle = -1;
    integer error_cycle = -1;
    integer last_ack_cycle = -1;
    integer last_mode = -1;
    integer cmd_reject_count = 0;
    integer run_pace = 0;
    integer fault_mode = 0;
    integer pace_start_cycle = 0;
    logic [31:0] pace_lfsr = 32'h1ace0001;
    logic run_active = 1'b0;
    integer a_beats = 0;
    integer total_beats = 0;
    integer expected_outputs = 0;
    integer watchdog = 0;
    logic stalled_out_q = 1'b0;
    logic [72:0] stalled_payload_q = '0;
    integer exp_rc;
    reg [63:0] exp_data;
    reg [7:0] exp_keep;
    integer exp_last;
    integer pfd, case_count;
    integer m_arg, n_arg, k_arg, za_arg, mode_arg, pace_arg, expect_error_arg, busy_probe_arg, pace_seed_arg;
    string label_arg, input_path_arg, output_path_arg;
    reg [255:0] ignored;

    always @(negedge clk) begin
        if (!rstn || !run_active) m_ready = 1'b0;
        else if (run_pace == 1 || run_pace == 5) m_ready = (((cycle_count-pace_start_cycle) % 17) >= 4);
        else if (run_pace == 2) m_ready = (pace_lfsr[1:0] != 2'b00);
        else if (run_pace == 3) m_ready = 1'b0;
        else if (run_pace == 6) m_ready = (((cycle_count-pace_start_cycle) % 4) == 0);
        else m_ready = 1'b1;
    end

    always @(posedge clk) begin
        if (!rstn) begin
            cycle_count = 0;
            stalled_out_q = 1'b0;
            pace_lfsr <= 32'h1ace0001;
        end else begin
            cycle_count = cycle_count + 1;
            if (dut.tile_req_valid && dut.tile_req_ready) tile_accept_count = tile_accept_count + 1;
            if (run_active && run_pace == 2)
                pace_lfsr <= {pace_lfsr[30:0], pace_lfsr[31] ^ pace_lfsr[21] ^ pace_lfsr[1] ^ pace_lfsr[0]};
            if (cmd_valid && cmd_ready) begin
                cmd_cycle = cycle_count;
                prefetch_mac = 0; c_full_cycles = 0; max_pairs = 0; queued_stall = 0;
            end
            if (ENABLE_PD2 && dut.overlap && busy) begin
                if (dut.input_fire && dut.receive_b && dut.rx_panel_q > dut.panel_q &&
                    dut.mac_valid && dut.mac_ready) prefetch_mac = prefetch_mac + 1;
                if (dut.queue_full) c_full_cycles = c_full_cycles + 1;
                if (!dut.queue_empty && !m_ready) queued_stall = queued_stall + 1;
                if (dut.single_row) begin
                    pairs_live = (dut.pair_wr_q - dut.pair_rd_q) & 127;
                    if (pairs_live > 64) $fatal(1, "PD_DECODE_RING_OVERFLOW");
                    if (pairs_live > max_pairs) max_pairs = pairs_live;
                end else if (dut.receive_b && dut.input_fire && dut.rx_panel_q > dut.panel_q + 1)
                    $fatal(1, "PD_BANK_OVERWRITE");
            end
            if (cmd_valid && !cmd_ready) cmd_reject_count = cmd_reject_count + 1;
            if (busy && cmd_ready) $fatal(1, "PD_CMD_READY_WHILE_BUSY cycle=%0d", cycle_count);
            if (s_valid && s_ready) begin
                input_count = input_count + 1;
                if (input_count <= a_beats) begin
                    input_a_count = input_a_count + 1;
                    if (first_a_cycle < 0) first_a_cycle = cycle_count;
                    last_a_cycle = cycle_count;
                end else begin
                    input_b_count = input_b_count + 1;
                    if (first_b_cycle < 0) first_b_cycle = cycle_count;
                    last_b_cycle = cycle_count;
                end
            end
            if (s_valid && !s_ready) begin
                input_stall_count = input_stall_count + 1;
                if (input_count < a_beats) input_a_stall_count = input_a_stall_count + 1;
                else input_b_stall_count = input_b_stall_count + 1;
            end
            // A malformed frame invalidates its entire local transaction (PD-01 §3).
            if (stalled_out_q && !(ENABLE_PD2 && error && fault_mode == 3) && (!m_valid || {m_data,m_keep,m_last} !== stalled_payload_q))
                $fatal(1, "PD_STABILITY_FAIL cycle=%0d", cycle_count);
            stalled_out_q = m_valid && !m_ready;
            if (stalled_out_q) begin
                stalled_payload_q = {m_data,m_keep,m_last};
                output_stall_count = output_stall_count + 1;
            end
            if (m_valid && m_ready) begin
                if (first_c_cycle < 0) first_c_cycle = cycle_count;
                last_c_cycle = cycle_count;
                if (exp_fd != 0) begin
                    exp_rc = $fscanf(exp_fd, "%h %h %d\n", exp_data, exp_keep, exp_last);
                    if (exp_rc != 3) $fatal(1, "PD_OUTPUT_EXTRA index=%0d", output_count);
                    if (m_data !== exp_data || m_keep !== exp_keep || m_last !== exp_last[0])
                        $fatal(1, "PD_OUTPUT_MISMATCH index=%0d got=%016h/%02h/%0d exp=%016h/%02h/%0d",
                            output_count, m_data, m_keep, m_last, exp_data, exp_keep, exp_last);
                end
                output_count = output_count + 1;
            end
            if (done && done_cycle < 0) done_cycle = cycle_count;
            if (error && error_cycle < 0) error_cycle = cycle_count;
            if (ack && (done || error)) last_ack_cycle = cycle_count;
            if (done && error) $fatal(1, "PD_TERMINAL_NOT_MUTUALLY_EXCLUSIVE");
            if (dut.bad_input && dut.mac_valid) $fatal(1, "PD_BAD_INPUT_MAC_NOT_SUPPRESSED");
        end
    end

    function automatic integer allow_input(input integer pace, input integer cyc);
        begin
            case (pace)
                0, 5, 6: allow_input = 1;
                1, 4: allow_input = (((cyc-pace_start_cycle) % 13) < 9);
                2: allow_input = pace_lfsr[0] || pace_lfsr[3];
                default: allow_input = 1;
            endcase
        end
    endfunction

    task automatic fail(input string why);
        begin
            $display("PD_FAIL case=%0s reason=%0s", label_arg, why);
            $fatal(1, "%0s", why);
        end
    endtask

    task automatic send_word(input integer index);
        integer offered, wait_cycles;
        begin
            offered = 0;
            wait_cycles = 0;
            while (!offered) begin
                if (wait_cycles >= 500000) fail("input handshake watchdog expired");
                @(negedge clk);
                wait_cycles = wait_cycles + 1;
                if (!s_valid && allow_input(run_pace, cycle_count)) begin
                    s_valid = 1'b1;
                    s_data = input_words[index];
                    s_last = (index == total_beats-1) && (fault_mode != 3);
                    if (fault_mode == 2 && index == 0) s_last = 1'b1;
                    if (fault_mode == 4 && index == a_beats+2) s_last = 1'b1;
                end
                if (s_valid && s_ready) begin
                    @(posedge clk);
                    #1;
                    s_valid = 1'b0;
                    s_last = 1'b0;
                    offered = 1;
                end
            end
        end
    endtask

    task automatic reset_and_recover;
        begin
            @(negedge clk);
            $display("PD_RESET_PRE case=%0s busy=%0d done=%0d error=%0d irq=%0d m_valid=%0d s_ready=%0d", label_arg,
                     busy, done, error, irq, m_valid, s_ready);
            rstn = 1'b0; s_valid = 1'b0; s_last = 1'b0; ack = 1'b0; cmd_valid = 1'b0;
            #1;
            $display("PD_RESET_ASSERTED case=%0s busy=%0d done=%0d error=%0d irq=%0d cmd_ready=%0d m_valid=%0d s_ready=%0d", label_arg,
                     busy, done, error, irq, cmd_ready, m_valid, s_ready);
            if (busy || done || error || irq || cmd_ready || m_valid || s_ready)
                fail("reset did not immediately suppress handshakes and notifications");
            @(posedge clk); #1;
            $display("PD_RESET_FIRST_SAMPLE case=%0s busy=%0d done=%0d error=%0d irq=%0d cmd_ready=%0d m_valid=%0d s_ready=%0d", label_arg,
                     busy, done, error, irq, cmd_ready, m_valid, s_ready);
            if (busy || done || error || irq || cmd_ready || m_valid || s_ready)
                fail("reset did not suppress state, handshakes, and notifications on first sampled edge");
            @(posedge clk); #1;
            if (busy || done || error || irq || cmd_ready || m_valid || s_ready)
                fail("reset did not clear local state and notifications");
            last_ack_cycle = -1; last_mode = -1;
            @(negedge clk); rstn = 1'b1;
            repeat (2) @(posedge clk);
            #1;
            if (!cmd_ready || busy || done || error || irq) fail("reset recovery did not return idle");
        end
    endtask

    task automatic run_case(
        input string case_label, input integer m_in, n_in, k_in, za_in, mode_in, pace_in, expect_error_in, busy_probe_in,
        input logic [31:0] pace_seed_in,
        input string input_path, output_path
    );
        integer idx, cycles_start, exp_extra, guard, ack_to_e0, mode_switch;
        integer fault_terminal_cycle, fault_ack_cycle;
        integer rc;
        begin
            label_arg = case_label;
            m_arg = m_in; n_arg = n_in; k_arg = k_in; za_arg = za_in;
            mode_arg = mode_in; pace_arg = pace_in; expect_error_arg = expect_error_in;
            run_pace = pace_in;
            pace_seed_arg = pace_seed_in;
            pace_lfsr = (pace_seed_in == 0) ? 32'h1ace0001 : pace_seed_in;
            fault_mode = expect_error_in >= 2 ? expect_error_in : 0;
            pace_start_cycle = cycle_count;
            run_active = 1'b1;
            if (!cmd_ready) fail("not idle before command");
            a_beats = m_in * ((k_in + 7) / 8);
            total_beats = a_beats + 2 * ((n_in + 15) / 16) * k_in;
            expected_outputs = m_in * ((n_in + 1) / 2);
            input_count = 0; input_a_count = 0; input_b_count = 0;
            tile_accept_count = 0;
            input_stall_count = 0; output_stall_count = 0; output_count = 0;
            input_a_stall_count = 0; input_b_stall_count = 0;
            cmd_cycle = -1; first_a_cycle = -1; last_a_cycle = -1;
            first_b_cycle = -1; last_b_cycle = -1; first_c_cycle = -1; last_c_cycle = -1;
            done_cycle = -1; error_cycle = -1; cmd_reject_count = 0; stalled_out_q = 1'b0;
            if (total_beats > MAX_INPUT_BEATS) fail("input exceeds testbench capacity");
            if (expect_error_in == 0 || busy_probe_in == 7) begin
                $readmemh(input_path, input_words, 0, total_beats-1);
                if (expect_error_in == 0) begin
                    exp_fd = $fopen(output_path, "r");
                    if (exp_fd == 0) fail("cannot open expected result stream");
                end
            end else if (expect_error_in >= 2) begin
                $readmemh(input_path, input_words, 0, total_beats-1);
                exp_fd = 0;
            end
            @(negedge clk);
            cmd_mode = mode_in[1:0]; cmd_m = m_in[5:0]; cmd_n = n_in[7:0]; cmd_k = k_in[11:0]; cmd_za = za_in[7:0];
            cmd_valid = 1'b1;
            guard = 0;
            while (!(cmd_valid && cmd_ready)) begin
                if (guard >= 500000) fail("command ready watchdog expired");
                @(negedge clk);
                guard = guard + 1;
            end
            @(posedge clk);
            #1;
            cmd_valid = 1'b0;
            // Deliberately perturb descriptor pins after E0; latched values must govern the job.
            cmd_mode = ~mode_in[1:0]; cmd_m = ~m_in[5:0]; cmd_n = ~n_in[7:0]; cmd_k = ~k_in[11:0]; cmd_za = ~za_in[7:0];
            if (expect_error_in == 0 && busy_probe_in == 1) begin
                @(negedge clk); cmd_valid = 1'b1;
                @(posedge clk); #1;
                if (cmd_ready) fail("busy command was not rejected");
                cmd_valid = 1'b0;
            end
            if (expect_error_in == 0 || expect_error_in >= 2) begin
                for (idx = 0; idx < total_beats; idx = idx + 1) begin
                    if (busy_probe_in == 5 && idx >= 1) break;
                    if (busy_probe_in == 6 && idx >= a_beats+1) break;
                    if (!error) begin
                        if (busy_probe_in == 8 && idx == 0) ack = 1'b1;
                        send_word(idx);
                        if (busy_probe_in == 8 && idx == 0) ack = 1'b0;
                    end
                end
            end
            if (busy_probe_in == 7) begin
                // Let the OS consume the entire A/B panel and accept the tile before injecting fault.
                for (idx = 0; idx < total_beats; idx = idx + 1) send_word(idx);
                guard = 0;
                while (tile_accept_count == 0 && guard < 1000) begin
                    @(negedge clk); guard = guard + 1;
                end
                if (tile_accept_count == 0 || !busy || done || error) fail("fault injection did not reach active OS after tile acceptance");
                guard = 0;
                while (!(dut.os_engine.mac_valid && dut.os_engine.mac_ready) && guard < 500000) begin
                    @(negedge clk); guard = guard + 1;
                end
                if (!(dut.os_engine.mac_valid && dut.os_engine.mac_ready)) fail("OS MAC fault injection trigger watchdog expired");
                force dut.os_engine.mac_q = 16'hffff;
                @(posedge clk); #1; release dut.os_engine.mac_q;
                if (!dut.os_engine.fault) fail("illegal MAC index did not set internal OS sticky fault");
                guard = 0;
                while (!error && guard < 16) begin @(posedge clk); #1; guard = guard + 1; end
                fault_terminal_cycle = cycle_count;
                if (!error || done || output_count != 0 || m_valid) fail("OS fault did not enter clean error terminal");
                if (cmd_ready || !irq) fail("OS error terminal READY/IRQ mismatch");
                // After observing ERROR at posedge #1, drive ACK at the next negedge for the first legal sample edge.
                @(negedge clk); ack = 1'b1;
                @(posedge clk); #1; fault_ack_cycle = cycle_count; ack = 1'b0;
                if (fault_ack_cycle - fault_terminal_cycle != 1)
                    fail("OS terminal-to-ACK sample interval was not one edge");
                if (!cmd_ready || busy || done || error || irq || dut.os_engine.fault || dut.os_engine.commit_pipe !== '0)
                    fail("first-edge ACK did not clear OS sticky fault and commit pipe");
                run_active = 1'b0;
                last_mode = mode_in;
                $display("PD_FAULT_PASS case=%0s tile_accept_count=%0d terminal_cycle=%0d ack_cycle=%0d terminal_to_ack=%0d retry_next_edge=1", case_label, tile_accept_count, fault_terminal_cycle, fault_ack_cycle, fault_ack_cycle-fault_terminal_cycle);
            end
            s_valid = 1'b0;
            guard = 0;
            if (busy_probe_in == 4) begin
                while (!(m_valid && !m_ready) && guard < 500000) begin
                    @(negedge clk); guard = guard + 1;
                end
                if (!(m_valid && !m_ready)) fail("output-stall reset trigger watchdog expired");
                repeat (2) @(negedge clk);
            end else if (busy_probe_in == 2 || busy_probe_in == 3 || busy_probe_in == 0 ||
                         busy_probe_in == 1 || busy_probe_in == 8 || expect_error_in != 0) begin
                if (busy_probe_in != 7)
                    while (!done && !error && guard < 500000) begin
                        @(negedge clk); guard = guard + 1;
                    end
            end
            if (busy_probe_in == 7) begin
                // Fault case already sampled and acknowledged above.
            end else if (busy_probe_in == 2 || busy_probe_in == 3 || busy_probe_in == 4 ||
                         busy_probe_in == 5 || busy_probe_in == 6) begin
                if (busy_probe_in == 2 && (!done || error)) fail("expected success terminal before reset injection");
                if (busy_probe_in == 3 && (!error || done)) fail("expected error before reset injection");
                if ((busy_probe_in == 4 || busy_probe_in == 5 || busy_probe_in == 6) && (done || error))
                    fail("unexpected terminal before active reset injection");
                if ((busy_probe_in == 2 || busy_probe_in == 3) && (cmd_ready || !irq))
                    fail("terminal READY/IRQ contract mismatch before reset");
                reset_and_recover();
                run_active = 1'b0;
                if (exp_fd != 0) begin $fclose(exp_fd); exp_fd = 0; end
                $display("PD_RESET_PASS case=%0s reset_kind=%0d A_fire=%0d B_fire=%0d", case_label, busy_probe_in,
                         input_a_count, input_b_count);
                last_mode = mode_in;
            end else if (busy_probe_in == 7) begin
                // Complete.
            end else begin
                if (busy_probe_in != 7) begin @(posedge clk); #1; end
                run_active = 1'b0;
                if (expect_error_in != 0) begin
                    if (!error || done) fail("expected error terminal");
                    if (ENABLE_PD && !DECODE_IMPL && dut.os_engine.commit_pipe !== '0)
                        fail("OS commit pipeline not empty in error terminal");
                    if (output_count != 0 || m_valid) fail("error terminal leaked output");
                    if (expect_error_in == 1 && output_count != 0) fail("invalid command produced output");
                end else begin
                    if (!done || error) fail("missing successful terminal");
                    if (output_count != expected_outputs) fail("wrong output beat count");
                    if (input_count != total_beats || input_a_count != a_beats || input_b_count != total_beats-a_beats)
                        fail("wrong input beat counts");
                    if (cmd_reject_count != (busy_probe_in == 1 ? 1 : 0)) fail("busy command rejection count mismatch");
                    exp_extra = $fscanf(exp_fd, "%h %h %d\n", exp_data, exp_keep, exp_last);
                    if (exp_extra != -1) fail("expected stream has extra beat");
                end
                if (cmd_ready) fail("cmd_ready asserted in terminal state before ACK");
                if (exp_fd != 0) begin $fclose(exp_fd); exp_fd = 0; end
                ack_to_e0 = last_ack_cycle < 0 ? -1 : cmd_cycle-last_ack_cycle;
                mode_switch = last_mode >= 0 && last_mode != mode_in;
                $display("PD_METRIC case=%0s enable=%0d decode_impl=%0d mode=%0d M=%0d N=%0d K=%0d ZA=%0d pace=%0d pace_seed=%08h A_fire=%0d B_fire=%0d C_fire=%0d A_stall=%0d B_stall=%0d C_stall=%0d E0=%0d first_A=%0d last_A=%0d first_B=%0d last_B=%0d first_C=%0d last_C=%0d DONE=%0d ERROR=%0d cmd_to_first_C=%0d cmd_to_last_C=%0d cmd_to_done=%0d ACK_PREV=%0d ACK_TO_E0=%0d PREV_MODE=%0d MODE_SWITCH=%0d",
                    case_label, ENABLE_PD, DECODE_IMPL, mode_in, m_in, n_in, k_in, za_in, pace_in, pace_seed_in,
                    input_a_count, input_b_count, output_count, input_a_stall_count, input_b_stall_count, output_stall_count,
                    cmd_cycle, first_a_cycle, last_a_cycle, first_b_cycle, last_b_cycle, first_c_cycle, last_c_cycle, done_cycle, error_cycle,
                    first_c_cycle-cmd_cycle, last_c_cycle-cmd_cycle, done_cycle-cmd_cycle,
                    last_ack_cycle, ack_to_e0, last_mode, mode_switch);
                if (ENABLE_PD2 && mode_in > 0) begin
                    $display("PD_OVERLAP_METRIC case=%0s prefetch_mac=%0d c_full=%0d max_pairs=%0d queued_stall=%0d",
                             case_label, prefetch_mac, c_full_cycles, max_pairs, queued_stall);
                    if (expect_error_in == 0) begin
                        if (done_cycle <= last_c_cycle || m_valid || !dut.queue_empty)
                            fail("completion did not wait for final C handshake");
                        if (mode_in == 2 && n_in == 192 && k_in >= 640 && pace_in == 0 &&
                            (first_b_cycle != last_a_cycle + 1 || last_b_cycle - first_b_cycle + 1 != input_b_count))
                            fail("gap in continuous decode weights");
                        if (mode_in == 1 && m_in == 32 && n_in == 192 && k_in >= 640 && prefetch_mac == 0)
                            fail("no next-panel prefetch during MAC");
                        if (pace_in == 6 && m_in == 32 && c_full_cycles == 0)
                            fail("C backpressure test never filled the FIFO");
                    end
                    if (case_label == "late_bad_last_queued_c" && queued_stall == 0)
                        fail("malformed frame did not overlap stalled C");
                end
                if (ack) fail("ACK unexpectedly high");
                @(negedge clk); ack = 1'b1;
                @(posedge clk); #1; ack = 1'b0;
                last_mode = mode_in;
                if (!cmd_ready || busy || done || error || irq) fail("ACK did not return to idle");
            end
            $display("PD_CASE_PASS case=%0s", case_label);
            fault_mode = 0;
        end
    endtask

    initial begin : test_sequence
        integer row_rc;
        #2 rstn = 1'b0;
        repeat (4) @(negedge clk);
        rstn = 1'b1;
        repeat (2) @(posedge clk);
        #1;
        if (!cmd_ready) $fatal(1, "PD_RESET_DID_NOT_REACH_IDLE ready=%b busy=%b done=%b error=%b", cmd_ready, busy, done, error);
        pfd = $fopen("cases.txt", "r");
        if (pfd == 0) $fatal(1, "PD_CASE_FILE_MISSING cases.txt");
        row_rc = $fscanf(pfd, "%d\n", case_count);
        if (row_rc != 1 || case_count < 1) $fatal(1, "PD_CASE_FILE_BAD_HEADER");
        repeat (case_count) begin
            row_rc = $fscanf(pfd, "%s %d %d %d %d %d %d %d %d %d %s %s\n",
                label_arg, m_arg, n_arg, k_arg, za_arg, mode_arg, pace_arg, expect_error_arg, busy_probe_arg, pace_seed_arg,
                input_path_arg, output_path_arg);
            if (row_rc != 12) $fatal(1, "PD_CASE_FILE_BAD_ROW rc=%0d", row_rc);
            run_case(label_arg, m_arg, n_arg, k_arg, za_arg, mode_arg, pace_arg, expect_error_arg, busy_probe_arg, pace_seed_arg[31:0],
                     input_path_arg, output_path_arg);
        end
        $fclose(pfd);
        $display("PD_ALL_CASES_PASS count=%0d enable=%0d decode_impl=%0d", case_count, ENABLE_PD, DECODE_IMPL);
        $finish;
    end
endmodule
