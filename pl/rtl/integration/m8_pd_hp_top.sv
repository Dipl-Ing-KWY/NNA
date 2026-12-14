`default_nettype none
// Local variable-shape PD experiment. The read ports are DataMover stream
// boundaries, not independent DDR memories. HP0 occupies the low lane.
// Each 512-byte stripe is contiguous in the existing Bpanel-v1 allocation.
module m8_pd_hp_top #(
    parameter bit DUAL_HP = 1'b0,
    parameter bit OVERLAP_A = 1'b0,
    // J2 must block new external offers on the PD detection edge.
    parameter bit EARLY_FAULT = 1'b0,
    // Requires stable descriptor inputs one full cycle before cmd_valid.
    // The J2/J3 owner holds the sealed job through the terminal.
    parameter bit STAGED_LENGTHS = 1'b0,
    parameter bit STAGED_W0 = 1'b0
) (
    input wire clk, rstn, ack, cmd_valid,
    output wire cmd_ready,
    input wire [1:0] cmd_mode, input wire [5:0] cmd_m,
    input wire [7:0] cmd_n, cmd_za, input wire [11:0] cmd_k,
    input wire [31:0] a_base, b_base,
    output wire [1:0] read_cmd_valid, input wire [1:0] read_cmd_ready,
    output wire [143:0] read_cmd,
    input wire [1:0] rd_valid, rd_last, output wire [1:0] rd_ready,
    input wire [15:0] rd_keep, input wire [127:0] rd_data,
    input wire [1:0] sts_valid, sts_last, sts_keep, output wire [1:0] sts_ready,
    input wire [15:0] sts,
    output wire m_valid, input wire m_ready, output wire [63:0] m_data,
    output wire [7:0] m_keep, output wire m_last, busy, done, error, irq
);
    wire [31:0] a_size_d = (({20'd0,cmd_k}+7) >> 3) * cmd_m * 8;
    wire [31:0] b_size_d = (({24'd0,cmd_n}+15) >> 4) * cmd_k * 16;
    logic [31:0] a_size_q, b_size_q;
    always_ff @(posedge clk) begin
        a_size_q <= a_size_d;
        b_size_q <= b_size_d;
    end
    wire [31:0] a_size = STAGED_LENGTHS ? a_size_q : a_size_d;
    wire [31:0] b_size = STAGED_LENGTHS ? b_size_q : b_size_d;
    wire [32:0] a_end = {1'b0,a_base} + a_size;
    wire [32:0] b_end = {1'b0,b_base} + b_size;
    wire legal = ((cmd_mode==2 && cmd_m==1) || (cmd_mode==1 && cmd_m>=2 && cmd_m<=32)) &&
        cmd_n>=1 && cmd_n<=192 && cmd_k>=1 && cmd_k<=2432 &&
        (a_base[2:0] | b_base[2:0])==0 && a_end<=33'h100000000 && b_end<=33'h100000000 &&
        (a_end<=b_base || b_end<=a_base);

    logic active, isolated, invalid, a_done;
    logic [31:0] base_a, base_b, bytes_a, bytes_b;
    logic [31:0] offset [0:1];
    logic [15:0] b_index; // count pairs in wide mode, 64-bit words otherwise
    wire [1:0] accepted_range, reject_now, lane_fault, pay_valid, pay_ready;
    wire [63:0] pay [0:1];
    wire [1:0] have_pair;
    wire [127:0] head [0:1];
    wire core_ready, core_done, core_error, core_valid, stream_ready;
    wire fail_now = |reject_now || |lane_fault || core_error;
    wire run = active && !isolated && !fail_now;
    wire read_complete = a_done && offset[0]>=bytes_b && (!DUAL_HP || offset[1]>=bytes_b);
    assign cmd_ready = rstn && !active && !isolated && !invalid && core_ready;
    wire launch = cmd_valid && cmd_ready;
    assign done = rstn && run && core_done && read_complete;
    assign error = rstn && (isolated || invalid || (EARLY_FAULT && active && fail_now));
    assign irq = done || error;
    assign busy = rstn && active && !done && !error;
    // A read rejection cancels the job at the sampling edge. A previously
    // offered private result still has its handshake on that edge. Only
    // registered isolation may withdraw it while the sink is stalled.
    wire result_live = rstn && active && !isolated;
    assign m_valid = core_valid && result_live;

    // Stripe 0 is on HP2 so the first vector can be fetched in parallel with A.
    // The pair counter is global across panels, including non-multiple-of-32 K.
    wire select_hp2 = !b_index[5];
    wire b_valid = DUAL_HP ? have_pair[select_hp2] : pay_valid[0];
    wire [127:0] b_pair = select_hp2 ? head[1] : head[0];
    wire [127:0] stream_data = (a_done && DUAL_HP) ? b_pair : {64'd0,pay[0]};
    wire stream_valid = run && (a_done ? b_valid : pay_valid[0]);
    wire b_fire = stream_valid && stream_ready && a_done;
    wire [31:0] b_units = DUAL_HP ? bytes_b >> 4 : bytes_b >> 3;
    wire stream_last = a_done && ({16'd0,b_index}+1 == b_units);

    m8_prefill_decode_top #(.ENABLE_PD(1'b1), .DECODE_IMPL(1'b0),
        .ENABLE_PD2(1'b1), .WIDE_B(DUAL_HP)) core (
        .clk(clk), .rstn(rstn && !isolated), .ack(ack && done),
        .cmd_valid(launch && legal), .cmd_ready(core_ready), .cmd_mode(cmd_mode),
        .cmd_m(cmd_m), .cmd_n(cmd_n), .cmd_k(cmd_k), .cmd_za(cmd_za),
        .s_valid(stream_valid), .s_ready(stream_ready),
        .s_data(stream_data[64*(1+DUAL_HP)-1:0]), .s_last(stream_last),
        .m_valid(core_valid), .m_ready(m_ready && result_live), .m_data(m_data), .m_keep(m_keep),
        .m_last(m_last), .busy(), .done(core_done), .error(core_error), .irq());

    always_ff @(posedge clk) begin
        if (!rstn) begin
            active<=0; isolated<=0; invalid<=0; a_done<=0; b_index<=0;
            base_a<=0; base_b<=0; bytes_a<=0; bytes_b<=0;
        end else if (active && fail_now) begin
            isolated<=1; active<=0;
        end else if (launch) begin
            if (!legal) invalid<=1;
            else begin
                active<=1; a_done<=0; b_index<=0;
                base_a<=a_base; base_b<=b_base; bytes_a<=a_size; bytes_b<=b_size;
            end
        end else if (ack && (done || invalid)) begin
            active<=0; invalid<=0;
        end else if (run) begin
            if (accepted_range[0] && !a_done) a_done<=1;
            if (b_fire) b_index<=b_index+1'b1;
        end
    end

    for (genvar l=0; l<2; l=l+1) begin : lane
        wire reading_a = (l==0) && !a_done;
        wire want_b = offset[l]<bytes_b && (a_done || (l==1 && OVERLAP_A));
        wire [31:0] remaining = bytes_b-offset[l];
        wire [31:0] extent = reading_a ? bytes_a :
            ((DUAL_HP && remaining>512) ? 32'd512 : remaining);
        wire eligible = active && (l==0 || DUAL_HP) && (reading_a || want_b);
        // reject_now is independent of ready. Cut off the peer on the
        // rejecting edge. The rejecting reader handles its own bad frame.
        wire cancel_lane = isolated || core_error || (|lane_fault) || reject_now[1-l];
        matrix_w0_panel_read #(.PREDECODE_LAST(EARLY_FAULT), .PREPARE_SIZE(STAGED_W0)) reader (
            .clk(clk), .rstn(rstn), .cancel(cancel_lane),
            .req_valid(eligible), .req_ready(),
            .base_addr(reading_a ? base_a : base_b+offset[l]), .byte_count(extent),
            .committed(accepted_range[l]), .offline(lane_fault[l]), .reject_now(reject_now[l]),
            .cmd_valid(read_cmd_valid[l]), .cmd_ready(read_cmd_ready[l]), .cmd(read_cmd[72*l+:72]),
            .rd_valid(rd_valid[l]), .rd_last(rd_last[l]), .rd_keep(rd_keep[8*l+:8]),
            .rd_data(rd_data[64*l+:64]), .rd_ready(rd_ready[l]),
            .sts_valid(sts_valid[l]), .sts_last(sts_last[l]), .sts_keep(sts_keep[l]),
            .sts(sts[8*l+:8]), .sts_ready(sts_ready[l]),
            .payload_valid(pay_valid[l]), .payload_ready(pay_ready[l]), .payload(pay[l]));

        always_ff @(posedge clk) begin
            if (!rstn || launch) offset[l] <= (DUAL_HP && l==0) ? 32'd512 : 32'd0;
            else if (accepted_range[l] && !reading_a)
                offset[l] <= DUAL_HP ? offset[l]+1024 : bytes_b;
        end
        if (DUAL_HP) begin : reorder
            // One 64-pair FIFO per lane. A 4 KiB command split can fall
            // between halves. Only a payload handshake advances the assembler.
            logic [127:0] mem [0:63];
            logic [6:0] wr, rd;
            logic [63:0] low;
            logic half;
            wire full = (wr-rd)==7'd64;
            assign have_pair[l] = wr!=rd;
            assign head[l] = mem[rd[5:0]];
            assign pay_ready[l] = reading_a ? stream_ready : !full;
            always_ff @(posedge clk) begin
                if (!rstn || launch || isolated) begin
                    wr<=0; rd<=0; half<=0;
                end else begin
                    if (!reading_a && pay_valid[l] && pay_ready[l]) begin
                        half<=!half;
                        if (!half) low<=pay[l];
                        else begin
                            mem[wr[5:0]]<={pay[l],low};
                            wr<=wr+1'b1;
                        end
                    end
                    if (b_fire && select_hp2==l) rd<=rd+1'b1;
                end
            end
        end else begin : streaming
            assign have_pair[l] = 1'b0;
            assign head[l] = '0;
            assign pay_ready[l] = (l==0) && stream_ready;
        end
    end
endmodule
`default_nettype wire
