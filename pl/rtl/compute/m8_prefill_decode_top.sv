`default_nettype none
module m8_prefill_decode_top #(
    parameter bit ENABLE_PD = 1'b0,
    parameter bit DECODE_IMPL = 1'b0,
    parameter bit ENABLE_PD2 = 1'b0,
    parameter bit WIDE_B = 1'b0
) (
    input wire logic clk, rstn, input wire logic ack,
    input wire logic cmd_valid, output logic cmd_ready,
    input wire logic [1:0] cmd_mode, input wire logic [5:0] cmd_m,
    input wire logic [7:0] cmd_n, input wire logic [11:0] cmd_k,
    input wire logic [7:0] cmd_za,
    input wire logic s_valid, output logic s_ready,
    input wire logic [64*(1+WIDE_B)-1:0] s_data, input wire logic s_last,
    output logic m_valid, input wire logic m_ready,
    output logic [63:0] m_data, output logic [7:0] m_keep, output logic m_last,
    output logic busy, done, error, irq
);
    localparam integer MAX_K = 2432;
    localparam integer A_WORDS = 304;
    typedef enum logic [3:0] {IDLE, LOAD_A, LOAD_B, RUN_START, RUN_FEED,
        STREAM_B, RUN_WAIT, GEMV_WAIT, TERMINAL, ERROR_STATE} phase_t;
    phase_t phase;
    logic [5:0] m_q, a_row_q;
    logic [7:0] n_q, za_q, panel_q;
    logic [11:0] k_q, b_k_q, issue_k_q, feed_k_q, stream_k_q;
    logic [7:0] last_panel_q;
    logic [11:0] last_k_q;
    logic [8:0] a_word_q;
    logic [1:0] mode_q;
    logic tile_q, b_half_q, feed_pending_q, stream_pending_q;
    logic [63:0] stream_b_q, b_pair0_q, b_pair1_q, b0_rd_q, b1_rd_q;
    logic stream_half_q;
    logic [7:0] gemv_a_q;
    localparam bit HAS_OVERLAP = ENABLE_PD2 && ENABLE_PD && !DECODE_IMPL;
    // The widened input is only used for a complete B vector. A and
    // all original formats still occupy the low 64 bits.
    localparam bit DIRECT_PAIR = HAS_OVERLAP && WIDE_B;
    wire [127:0] input_pair = s_data;
    wire pair_complete = DIRECT_PAIR || b_half_q;
    localparam integer B_WORDS = HAS_OVERLAP ? 2*MAX_K : MAX_K;
    logic [63:0] b0_q [0:B_WORDS-1], b1_q [0:B_WORDS-1];
    logic [7:0] rx_panel_q;
    logic [6:0] pair_wr_q, pair_rd_q;
    logic [12:0] b_wr_addr;
    logic overlap, single_row, receive_b, pair_stored, pair_arriving;
    logic forward_q, queue_full, queue_empty, queue_push, queue_pop;
    logic [4:0] c_wr_q, c_rd_q;
    logic [72:0] c_queue [0:15];
    logic final_tile, take_pack;
    logic a_rd_en, a_wr_en, b_rd_en;
    logic [8:0] a_rd_addr, a_wr_addr;
    logic [3:0] a_wr_row;
    logic [12:0] b_rd_addr;
    logic [1023:0] a_rd_low, a_rd_high;
    logic tile_req_valid, tile_req_ready, mac_valid, mac_ready;
    logic [127:0] mac_a, mac_b;
    logic result_valid, result_ready;
    logic [15:0] result_row, result_col;
    logic signed [31:0] result_value;
    logic slice_rsp_valid, slice_rsp_ready, compute_fault;
    logic gemv_in_valid, gemv_out_valid, gemv_done, gemv_clear;
    logic [7:0] gemv_out_col, gemv_out_keep;
    logic [63:0] gemv_out_data;
    logic gemv_panel_done_q;
    logic [7:0] panel_n;
    logic [5:0] tile_m;
    logic [7:0] live_col, tile_n;
    logic [7:0] panel_count;
    logic [5:0] tile_count;
    logic [15:0] a_words_per_row;
    logic input_fire, stream_os, gemv_active, os_active;
    logic stream_mac_active;
    logic bad_input, os_fault_live, out_fire;
    logic [31:0] pack_lo_q;
    logic [63:0] out_data_64_q;
    logic [7:0] out_keep_q;
    logic out_valid_q, out_last_q, pack_half_q;
    logic scalar_valid, scalar_ready, scalar_last, scalar_row_end, scalar_flush;
    logic [7:0] scalar_col;
    logic signed [31:0] scalar_value;
    logic output_slot;

    assign busy = rstn && phase != IDLE && phase != TERMINAL && phase != ERROR_STATE;
    assign done = rstn && phase == TERMINAL;
    assign error = rstn && phase == ERROR_STATE;
    assign irq = rstn && (phase == TERMINAL || phase == ERROR_STATE);
    assign cmd_ready = rstn && phase == IDLE;
    assign overlap = HAS_OVERLAP && (mode_q == 1 || mode_q == 2);
    assign single_row = overlap && mode_q == 2;

    // The existing pack register is the fall-through path. Once stalled,
    // a complete beat (including keep/last) moves to the independent queue.
    assign queue_empty = !overlap || c_wr_q == c_rd_q;
    assign queue_full = overlap && (c_wr_q - c_rd_q == 5'd16);
    assign m_valid = (out_valid_q || !queue_empty) && rstn && phase != ERROR_STATE;
    assign {m_last,m_keep,m_data} = queue_empty ?
        {out_last_q,out_keep_q,out_data_64_q} : c_queue[c_rd_q[3:0]];
    assign take_pack = overlap ? !queue_full : m_ready;
    assign queue_pop = !queue_empty && m_valid && m_ready;
    assign queue_push = overlap && out_valid_q && take_pack && (!queue_empty || !m_ready);
    always_ff @(posedge clk) begin
        if (!rstn || phase == IDLE || bad_input || os_fault_live) begin
            c_rd_q <= '0;
            c_wr_q <= '0;
        end else begin
            if (queue_pop) c_rd_q <= c_rd_q + 1'b1;
            if (queue_push) begin
                c_queue[c_wr_q[3:0]] <= {out_last_q,out_keep_q,out_data_64_q};
                c_wr_q <= c_wr_q + 1'b1;
            end
        end
    end
    assign panel_count = (n_q + 8'd15) >> 4;
    assign tile_count = (m_q + 6'd15) >> 4;
    assign a_words_per_row = (k_q + 12'd7) >> 3;
    assign panel_n = (n_q - {panel_q[3:0],4'b0} >= 16) ? 8'd16 : (n_q - {panel_q[3:0],4'b0});
    assign tile_m = tile_q ? m_q - 6'd16 : ((m_q > 16) ? 6'd16 : m_q);
    assign tile_n = panel_n;
    assign live_col = {panel_q[3:0],4'b0} + result_col[7:0];
    assign stream_os = !overlap && ENABLE_PD && (mode_q == 1 || (mode_q == 2 && !DECODE_IMPL)) && !tile_q;
    assign gemv_active = ENABLE_PD && mode_q == 2 && DECODE_IMPL;
    assign os_active = !gemv_active;
    assign stream_mac_active = rstn && stream_os && stream_pending_q &&
                               (phase == STREAM_B || phase == RUN_WAIT);
    assign input_fire = s_valid && s_ready;
    // In v0.2 RX can run through DRAIN/OUTPUT and into the following panel.
    // For GEMV, read/write pointers include one wrap bit and count full pairs.
    assign receive_b = overlap && (phase == RUN_START || phase == RUN_FEED || phase == RUN_WAIT);
    assign bad_input = input_fire &&
        ((phase == LOAD_A && s_last) ||
         (receive_b && (s_last != (rx_panel_q == last_panel_q && b_k_q == last_k_q && pair_complete))) ||
         ((phase == LOAD_B || phase == STREAM_B) &&
          (s_last != (panel_q == last_panel_q && b_k_q == last_k_q && b_half_q))));
    assign os_fault_live = rstn && compute_fault && os_active &&
        (phase == RUN_START || phase == RUN_FEED || phase == STREAM_B || phase == RUN_WAIT);
    assign out_fire = out_valid_q && m_ready && rstn;
    assign a_wr_en = phase == LOAD_A && input_fire && !bad_input;
    assign a_wr_row = a_row_q[3:0];
    assign a_wr_addr = a_word_q;
    assign a_rd_addr = phase == STREAM_B ? b_k_q[11:3] : issue_k_q[11:3];

    m7_a_panel_cache #(.M_ROWS(16), .PANEL_WORDS(A_WORDS)) a_low (
        .clk(clk), .wr_en(a_wr_en && !a_row_q[4]), .wr_row(a_wr_row), .wr_addr(a_wr_addr), .wr_data(s_data[63:0]),
        .rd_en(a_rd_en && !tile_q), .rd_addr(a_rd_addr), .rd_rows(a_rd_low));
    m7_a_panel_cache #(.M_ROWS(16), .PANEL_WORDS(A_WORDS)) a_high (
        .clk(clk), .wr_en(a_wr_en && a_row_q[4]), .wr_row(a_wr_row), .wr_addr(a_wr_addr), .wr_data(s_data[63:0]),
        .rd_en(a_rd_en && tile_q), .rd_addr(a_rd_addr), .rd_rows(a_rd_high));
    // Two alternating panel regions for prefill. The decode ring reuses
    // the same storage and can run ahead across any number of short panels.
    assign b_wr_addr = single_row ? {7'd0,pair_wr_q[5:0]} :
        ({1'b0,b_k_q} + ((overlap && rx_panel_q[0]) ? 13'd2432 : 13'd0));
    assign b_rd_addr = single_row ? {7'd0,pair_rd_q[5:0]} :
        ({1'b0,issue_k_q} + ((overlap && panel_q[0]) ? 13'd2432 : 13'd0));
    assign pair_stored = single_row ? pair_wr_q != pair_rd_q :
        (rx_panel_q > panel_q || (rx_panel_q == panel_q && b_k_q > issue_k_q));
    assign pair_arriving = receive_b && input_fire && pair_complete && !bad_input &&
        !pair_stored && (single_row || (rx_panel_q == panel_q && b_k_q == issue_k_q));
    always_ff @(posedge clk) begin
        if (b_rd_en && !pair_arriving) begin
            b0_rd_q <= b0_q[b_rd_addr];
            b1_rd_q <= b1_q[b_rd_addr];
        end
    end

    assign tile_req_valid = phase == RUN_START && os_active;
    assign mac_valid = rstn && !bad_input && os_active &&
                       ((phase == RUN_FEED && feed_pending_q) || stream_mac_active);
    always_comb begin
        mac_a = '0;
        mac_b = '0;
        for (integer r=0; r<16; r=r+1) begin
            if (stream_mac_active)
                mac_a[r*8 +: 8] = tile_q ? a_rd_high[r*64+stream_k_q[2:0]*8 +: 8] : a_rd_low[r*64+stream_k_q[2:0]*8 +: 8];
            else
                mac_a[r*8 +: 8] = tile_q ? a_rd_high[r*64+feed_k_q[2:0]*8 +: 8] : a_rd_low[r*64+feed_k_q[2:0]*8 +: 8];
        end
        if (stream_mac_active || (overlap && forward_q)) mac_b = {b_pair1_q,b_pair0_q};
        else mac_b = {b1_rd_q,b0_rd_q};
    end
    assign a_rd_en = phase == RUN_FEED ?
        ((!feed_pending_q || (mac_valid && mac_ready)) && issue_k_q < k_q &&
         (!overlap || pair_stored || pair_arriving)) :
        (phase == STREAM_B && input_fire && !bad_input && (gemv_active ? !b_half_q : b_half_q));
    assign b_rd_en = phase == RUN_FEED && a_rd_en;

    compute_engine_top #(.M_ROWS(16), .N_COLS(16), .MAX_SLICE_K(4096), .MAX_TOTAL_K(4096),
        .ACC_WIDTH(32), .DSP_MAPPING("yes"), .DSP_ROWS(12), .MAC_PIPELINE(1'b0),
        .BROADCAST_OPERANDS(1'b0), .WEIGHT_MODE(0)) os_engine (
        .clk_compute(clk), .rst_compute(!rstn || phase == TERMINAL || phase == ERROR_STATE),
        .cancel(phase == ERROR_STATE || bad_input),
        .tile_req_valid(tile_req_valid), .tile_req_ready(tile_req_ready), .tile_req_tag({23'd0,panel_q,tile_q}),
        .tile_req_slice_id(16'd0), .tile_req_first_k(1'b1), .tile_req_last_k(1'b1),
        .tile_req_m_valid({10'd0,tile_m}), .tile_req_n_valid({8'd0,tile_n}), .tile_req_k_valid({4'd0,k_q}),
        .tile_req_k0(32'd0), .tile_req_batch(32'd0), .tile_req_m0(tile_q ? 32'd16 : 32'd0),
        .tile_req_n0({20'd0,panel_q,4'b0}), .tile_req_arith_cfg(32'd0),
        .tile_req_a_signed(1'b0), .tile_req_b_signed(1'b1), .tile_req_za(za_q), .tile_req_zb(8'd0),
        .mac_valid(mac_valid), .mac_ready(mac_ready), .mac_tag({23'd0,panel_q,tile_q}), .mac_slice_id(16'd0),
        .mac_q({4'd0,(stream_mac_active ? stream_k_q : feed_k_q)}), .mac_a(mac_a), .mac_b(mac_b),
        .result_valid(result_valid), .result_ready(result_ready), .result_tag(),
        .result_row(result_row), .result_col(result_col), .result_value(result_value), .result_last(),
        .slice_rsp_valid(slice_rsp_valid), .slice_rsp_ready(slice_rsp_ready), .slice_rsp_tag(),
        .slice_rsp_slice_id(), .slice_rsp_last_k(), .fault(compute_fault), .quiescent(),
        .accepted_count(), .committed_count());

    assign gemv_clear = (phase == RUN_START && gemv_active) || phase == TERMINAL ||
                        phase == ERROR_STATE || bad_input;
    assign gemv_in_valid = rstn && !bad_input && gemv_active && stream_pending_q &&
                            (phase == STREAM_B || phase == GEMV_WAIT);
    m8_pd_gemv gemv (
        .clk(clk), .rstn(rstn), .clear(gemv_clear), .in_valid(gemv_in_valid), .in_half(stream_half_q),
        .in_a(stream_half_q ? gemv_a_q : a_rd_low[stream_k_q[2:0]*8 +: 8]),
        .in_b(stream_b_q), .za(za_q), .n_valid(panel_n[4:0]),
        .finish(phase == GEMV_WAIT && !stream_pending_q), .out_valid(gemv_out_valid), .out_ready(output_slot),
        .out_col(gemv_out_col), .out_data(gemv_out_data), .out_keep(gemv_out_keep), .done(gemv_done));

    assign scalar_valid = rstn && !bad_input && !gemv_active && result_valid;
    assign scalar_col = live_col;
    assign scalar_value = result_value;
    assign scalar_row_end = result_col + 1'b1 >= tile_n;
    assign scalar_last = result_row + 1'b1 >= tile_m && result_col + 1'b1 >= tile_n &&
         tile_q + 1'b1 >= tile_count && panel_q + 1'b1 >= panel_count;
    assign scalar_flush = scalar_row_end && !scalar_col[0];
    assign output_slot = !out_valid_q || take_pack;
    assign scalar_ready = (scalar_col[0] || scalar_flush) ? output_slot : 1'b1;
    assign result_ready = scalar_ready && !bad_input;
    assign final_tile = tile_q + 1'b1 >= tile_count && panel_q == last_panel_q;
    assign slice_rsp_ready = !bad_input && !pack_half_q &&
        ((overlap && !final_tile) ? output_slot : (!out_valid_q && queue_empty));

    always_comb begin
        s_ready = 1'b0;
        case (phase)
            LOAD_A, LOAD_B: s_ready = rstn;
            // Low-half capture may overlap the previous vector's final consume;
            // high-half capture waits until the single pending vector retires.
            // This keeps ready independent of M8 mac_ready and its cancel path.
            STREAM_B: s_ready = rstn && (gemv_active || !stream_pending_q || !b_half_q);
            RUN_START, RUN_FEED, RUN_WAIT: if (overlap) begin
                s_ready = rstn && rx_panel_q < panel_count &&
                    (single_row ? (pair_wr_q - pair_rd_q < 7'd64) :
                     (rx_panel_q <= panel_q + 8'd1));
            end
            default: s_ready = 1'b0;
        endcase
    end

    always_ff @(posedge clk) begin
        if (!rstn) begin
            rx_panel_q <= '0; pair_wr_q <= '0; pair_rd_q <= '0; forward_q <= 1'b0;
            phase <= IDLE; m_q <= '0; n_q <= '0; k_q <= '0; za_q <= '0; mode_q <= '0;
            a_row_q <= '0; a_word_q <= '0; panel_q <= '0; b_k_q <= '0; b_half_q <= 1'b0;
            last_panel_q <= '0; last_k_q <= '0;
            tile_q <= 1'b0; issue_k_q <= '0; feed_k_q <= '0; stream_k_q <= '0; feed_pending_q <= 1'b0;
            stream_pending_q <= 1'b0; stream_b_q <= '0; stream_half_q <= 1'b0; gemv_a_q <= '0;
            b_pair0_q <= '0; b_pair1_q <= '0; out_valid_q <= 1'b0; out_data_64_q <= '0;
            out_keep_q <= '0; out_last_q <= 1'b0; pack_half_q <= 1'b0; pack_lo_q <= '0;
            gemv_panel_done_q <= 1'b0;
        end else begin
            if (out_valid_q && take_pack) out_valid_q <= 1'b0;
            if (gemv_active && gemv_out_valid && output_slot && !bad_input) begin
                out_valid_q <= 1'b1;
                out_data_64_q <= gemv_out_data;
                out_keep_q <= gemv_out_keep;
                out_last_q <= panel_q + 1'b1 >= panel_count && gemv_out_col + 2 >= panel_n;
            end else if (scalar_valid && scalar_ready) begin
                if (!pack_half_q && !scalar_row_end) begin
                    pack_lo_q <= scalar_value; pack_half_q <= 1'b1;
                end else begin
                    out_valid_q <= 1'b1; out_last_q <= scalar_last;
                    if (pack_half_q) begin out_data_64_q <= {scalar_value,pack_lo_q}; out_keep_q <= 8'hff; end
                    else begin out_data_64_q <= {32'd0,scalar_value}; out_keep_q <= 8'h0f; end
                    pack_half_q <= 1'b0;
                end
            end
            // Never infer a read-during-write value: when issuing the
            // just-completed pair, forward both halves alongside the A read.
            if (receive_b && input_fire && !bad_input) begin
                b_half_q <= !pair_complete;
                if (DIRECT_PAIR || !b_half_q) begin
                    stream_b_q <= s_data[63:0];
                    b0_q[b_wr_addr] <= s_data[63:0];
                end
                if (pair_complete) begin
                    b1_q[b_wr_addr] <= DIRECT_PAIR ? input_pair[127:64] : s_data[63:0];
                    if (single_row) pair_wr_q <= pair_wr_q + 1'b1;
                    if (b_k_q == last_k_q) begin
                        b_k_q <= '0;
                        rx_panel_q <= rx_panel_q + 1'b1;
                    end else b_k_q <= b_k_q + 1'b1;
                end
            end
            if (overlap && b_rd_en) begin
                if (single_row) pair_rd_q <= pair_rd_q + 1'b1;
                forward_q <= pair_arriving;
                if (pair_arriving) begin
                    b_pair0_q <= DIRECT_PAIR ? input_pair[63:0] : stream_b_q;
                    b_pair1_q <= DIRECT_PAIR ? input_pair[127:64] : s_data[63:0];
                end
            end
            if (phase == STREAM_B && input_fire && !bad_input) begin
                if (b_half_q) begin
                    // The low half stays in stream_b_q until the matching high
                    // half is accepted; this preserves an older pending pair.
                    if (stream_os) begin
                        b_pair0_q <= stream_b_q;
                        b_pair1_q <= s_data[63:0];
                    end
                    stream_pending_q <= 1'b1;
                    stream_b_q <= s_data[63:0]; stream_half_q <= 1'b1;
                    stream_k_q <= b_k_q;
                    if (gemv_active) gemv_a_q <= a_rd_low[b_k_q[2:0]*8 +: 8];
                end else begin
                    stream_b_q <= s_data[63:0]; stream_half_q <= 1'b0;
                    if (gemv_active) begin stream_pending_q <= 1'b1; stream_k_q <= b_k_q; end
                end
                if ((mode_q == 1 && m_q > 16)) begin
                    if (!b_half_q) b0_q[b_wr_addr] <= s_data[63:0];
                    else b1_q[b_wr_addr] <= s_data[63:0];
                end
            end
            if (mac_valid && mac_ready) begin
                if (stream_os) begin
                    if (!(input_fire && b_half_q)) stream_pending_q <= 1'b0;
                end
                else begin feed_pending_q <= 1'b0; feed_k_q <= feed_k_q + 1'b1; end
            end
            if (phase == RUN_FEED && a_rd_en) begin issue_k_q <= issue_k_q + 1'b1; feed_pending_q <= 1'b1; end
            case (phase)
                IDLE: if (cmd_valid && cmd_ready) begin
                    if (cmd_m == 0 || cmd_m > 32 || cmd_n == 0 || cmd_n > 192 || cmd_k == 0 || cmd_k > MAX_K ||
                        cmd_mode == 3 || (!ENABLE_PD && cmd_mode != 0) ||
                        (cmd_mode == 1 && (!ENABLE_PD || cmd_m < 2)) ||
                        (cmd_mode == 2 && (!ENABLE_PD || cmd_m != 1))) phase <= ERROR_STATE;
                    else begin
                        rx_panel_q <= '0; pair_wr_q <= '0; pair_rd_q <= '0; forward_q <= 1'b0;
                        m_q <= cmd_m; n_q <= cmd_n; k_q <= cmd_k; za_q <= cmd_za; mode_q <= cmd_mode;
                        last_panel_q <= (cmd_n - 1'b1) >> 4;
                        last_k_q <= cmd_k - 1'b1;
                        a_row_q <= '0; a_word_q <= '0; panel_q <= '0; b_k_q <= '0; b_half_q <= 1'b0;
                        tile_q <= 1'b0; phase <= LOAD_A;
                    end
                end
                LOAD_A: if (input_fire && !bad_input) begin
                    if (a_row_q + 1 >= m_q && a_word_q + 1 >= a_words_per_row) begin
                        a_row_q <= '0; a_word_q <= '0;
                        if (overlap || gemv_active) phase <= RUN_START;
                        else if (stream_os) phase <= RUN_START;
                        else phase <= LOAD_B;
                    end else if (a_word_q + 1 >= a_words_per_row) begin
                        a_word_q <= '0; a_row_q <= a_row_q + 1'b1;
                    end else a_word_q <= a_word_q + 1'b1;
                end
                LOAD_B: if (input_fire && !bad_input) begin
                    if (!b_half_q) begin b0_q[b_wr_addr] <= s_data[63:0]; b_half_q <= 1'b1; end
                    else begin
                        b1_q[b_wr_addr] <= s_data[63:0]; b_half_q <= 1'b0;
                        if (b_k_q + 1 >= k_q) begin
                            b_k_q <= '0;
                            phase <= RUN_START; tile_q <= 1'b0;
                        end else b_k_q <= b_k_q + 1'b1;
                    end
                end
                RUN_START: if (os_active && tile_req_valid && tile_req_ready) begin
                    issue_k_q <= '0; feed_k_q <= '0; feed_pending_q <= 1'b0;
                    if (stream_os) begin b_k_q <= '0; b_half_q <= 1'b0; stream_pending_q <= 1'b0; phase <= STREAM_B; end
                    else phase <= RUN_FEED;
                end else if (gemv_active) begin
                    b_k_q <= '0; b_half_q <= 1'b0; stream_pending_q <= 1'b0; gemv_panel_done_q <= 1'b0; phase <= STREAM_B;
                end
                STREAM_B: if (input_fire && !bad_input) begin
                    if (!b_half_q) b_half_q <= 1'b1;
                    else begin
                        b_half_q <= 1'b0;
                        if (b_k_q + 1 >= k_q) begin
                            b_k_q <= '0;
                            phase <= gemv_active ? GEMV_WAIT : RUN_WAIT;
                        end else b_k_q <= b_k_q + 1'b1;
                    end
                end
                RUN_FEED: begin
                    if (issue_k_q >= k_q && !feed_pending_q && !mac_valid) phase <= RUN_WAIT;
                end
                RUN_WAIT: if (slice_rsp_valid && slice_rsp_ready) begin
                    if (!tile_q && tile_count > 1) begin tile_q <= 1'b1; phase <= RUN_START; end
                    else if (panel_q + 1 < panel_count) begin
                        panel_q <= panel_q + 1'b1; tile_q <= 1'b0;
                        if (!overlap) begin b_k_q <= '0; b_half_q <= 1'b0; end
                        if (mode_q == 0) phase <= LOAD_B; else phase <= RUN_START;
                    end else if (!out_valid_q && !pack_half_q) phase <= TERMINAL;
                end
                GEMV_WAIT: begin
                    if (gemv_done) gemv_panel_done_q <= 1'b1;
                    if ((gemv_done || gemv_panel_done_q) && (!out_valid_q || out_fire)) begin
                        if (panel_q + 1 < panel_count) begin panel_q <= panel_q + 1'b1; b_k_q <= '0; b_half_q <= 1'b0; phase <= RUN_START; end
                        else if (!pack_half_q && (!out_valid_q || out_fire)) phase <= TERMINAL;
                    end
                end
                TERMINAL, ERROR_STATE: if (ack) begin phase <= IDLE; out_valid_q <= 1'b0; pack_half_q <= 1'b0; end
                default: phase <= ERROR_STATE;
            endcase
            if (gemv_active && gemv_in_valid && !input_fire) stream_pending_q <= 1'b0;
            if (bad_input || os_fault_live) begin
                phase <= ERROR_STATE;
                rx_panel_q <= '0; pair_wr_q <= '0; pair_rd_q <= '0; forward_q <= 1'b0;
                feed_pending_q <= 1'b0;
                stream_pending_q <= 1'b0;
                b_half_q <= 1'b0;
                out_valid_q <= 1'b0;
                pack_half_q <= 1'b0;
                out_last_q <= 1'b0;
                gemv_panel_done_q <= 1'b0;
            end
        end
    end
endmodule
`default_nettype wire
