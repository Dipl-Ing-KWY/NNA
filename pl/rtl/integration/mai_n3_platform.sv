`default_nettype none
// Trusted-platform *transport* only. Nothing here observes DDR visibility,
// isolation beyond PS7, or the Linux IRQ/cache lifecycle. No automatic ACK.
// The sender must retain data until the return toggle has been observed.
module mai_n3_platform #(parameter bit G0_SYNC_GUARD = 1'b0) (
    input wire clk, rstn,
    input wire [24:0] hp0_queues, hp2_queues,
    input wire [63:0] gpio_o, gpio_t,
    output wire [63:0] gpio_i,
    input wire online, isolated, irq, vis_req,
    input wire [7:0] isolate_cause,
    input wire [63:0] vis_epoch, vis_gen,
    input wire [31:0] vis_base, vis_bytes,
    input wire [31:0] obs_ar0, obs_ar2, obs_r0, obs_r2, obs_aw, obs_w, obs_b,
    input wire [31:0] obs_cycles, obs_wait,
    output wire arm_proven, hp0_up, hp2_up, platform_trip,
    output logic fence_valid, vis_ack,
    output wire [63:0] fence_epoch, fence_floor, vis_ack_epoch, vis_ack_gen
);
    (* ASYNC_REG="TRUE", SHREG_EXTRACT="NO" *) logic [31:0] meta, sync;
    (* ASYNC_REG="TRUE", SHREG_EXTRACT="NO" *) logic [63:0] dir_meta, dir_sync;
    logic [31:0] sample;
    logic [63:0] dir_sample;
    logic [3:0] warm;
    logic neutral, seen, failed, admitted;
    logic [3:0] next_word;
    logic [22:0] staged;
    logic prepared;
    logic [127:0] bundle;
    wire steady = (&warm) && sample == sync && dir_sample == dir_sync;
    wire framed = sample[31:28] == 4'ha && dir_sample == 64'hffffffff_00000000;
    wire authorized = framed && sample[27:24] == 4'he;
    wire [3:0] op = sample[22:19];
    wire [15:0] data = sample[15:0];
    wire fire = steady && neutral && authorized && !failed && seen != sample[23];
    wire guard_window = prepared || (next_word != 0) || admitted || online;
    // Use only the second synchronizer stage. In guarded builds this trips
    // before stale sample[] can authorize a pending consumer edge.
    wire guard_revoke = G0_SYNC_GUARD && guard_window &&
                        ((sync[31:24] != 8'hAE) ||
                         (dir_sync != 64'hffffffff_00000000));

    logic [63:0] gpio_i_legacy_q;
    logic query_reply_active_q, query_prev_valid_q;
    logic [8:0] query_prev_key_q;
    logic [31:0] last_sample_q;
    logic last_nonce_q, armed_nonce_q;
    logic nonce_armed_q, page_valid_q;
    logic reply_nonce_q;
    logic [7:0] reply_index_q, reply_byte_q;
    wire [7:0] observer_byte;
    wire query_pattern = sample[31:28] == 4'ha && sample[27:24] == 4'he &&
                         sample[22:16] == 7'h7d && sample[15:9] == 7'b0;
    wire query_ready = steady && neutral && authorized && !failed &&
                       !isolated && !platform_trip && seen == sample[23] &&
                       next_word == 0 && query_pattern;
    wire query_nonce = sample[8];
    wire [7:0] query_index = sample[7:0];
    wire [8:0] query_key = {query_nonce, query_index};
    wire request_changed = steady && sample != last_sample_q;
    wire query_new = query_ready && (!query_prev_valid_q || query_key != query_prev_key_q);
    wire query_capture = query_new && query_index == 0 && nonce_armed_q &&
                         query_nonce == armed_nonce_q && !page_valid_q;
    wire query_valid = query_new &&
        ((query_index == 8'hff && query_nonce != last_nonce_q) ||
         (query_index == 0 && nonce_armed_q && query_nonce == armed_nonce_q) ||
         (query_index < 8'd96 && page_valid_q && query_nonce == armed_nonce_q));

    assign gpio_i = query_reply_active_q ?
                    {gpio_i_legacy_q[63:53], 4'he, reply_nonce_q,
                     reply_index_q, reply_byte_q, 32'b0} : gpio_i_legacy_q;

    mai_n3_observer observer (
        .clk(clk), .rstn(rstn), .capture(query_capture), .read_index(query_index),
        .online(online), .isolated(isolated), .vis_req(vis_req), .irq(irq),
        .isolate_cause(isolate_cause), .vis_epoch(vis_epoch), .vis_gen(vis_gen),
        .vis_base(vis_base), .vis_bytes(vis_bytes), .obs_ar0(obs_ar0),
        .obs_ar2(obs_ar2), .obs_r0(obs_r0), .obs_r2(obs_r2), .obs_aw(obs_aw),
        .obs_w(obs_w), .obs_b(obs_b), .obs_cycles(obs_cycles), .obs_wait(obs_wait),
        .hp0_queues(hp0_queues), .hp2_queues(hp2_queues), .read_byte(observer_byte)
    );

    always_ff @(posedge clk) begin
        if (!rstn) begin
            query_reply_active_q <= 1'b0;
            query_prev_valid_q <= 1'b0;
            query_prev_key_q <= 0;
            last_sample_q <= 0;
            last_nonce_q <= 0;
            armed_nonce_q <= 0;
            nonce_armed_q <= 1'b0;
            page_valid_q <= 1'b0;
            reply_nonce_q <= 0;
            reply_index_q <= 0;
            reply_byte_q <= 0;
        end else begin
            if (steady) last_sample_q <= sample;
            query_prev_valid_q <= query_ready;
            if (query_ready) query_prev_key_q <= query_key;
            if (request_changed || !query_ready) query_reply_active_q <= 1'b0;
            if (query_valid) begin
                query_reply_active_q <= 1'b1;
                reply_nonce_q <= query_nonce;
                reply_index_q <= query_index;
                if (query_index == 8'hff) begin
                    reply_byte_q <= 8'hc3;
                    armed_nonce_q <= query_nonce;
                    nonce_armed_q <= 1'b1;
                    page_valid_q <= 1'b0;
                end else begin
                    reply_byte_q <= observer_byte;
                    if (query_capture) begin
                        last_nonce_q <= query_nonce;
                        nonce_armed_q <= 1'b0;
                        page_valid_q <= 1'b1;
                    end
                end
            end
        end
    end

    assign arm_proven = neutral && framed && sample[27] && !failed;
    assign hp2_up = framed && sample[26];
    assign hp0_up = framed && sample[25];
    assign platform_trip = failed || guard_revoke || ((&warm) && framed && sample[24]) ||
                           ((admitted || online) && !authorized);
    assign fence_epoch = bundle[63:0];
    assign fence_floor = bundle[127:64];
    assign vis_ack_epoch = bundle[63:0];
    assign vis_ack_gen = bundle[127:64];

    // The source holds the payload with the old toggle until it reads
    // back the complete stable echo. Only then may it change the strobe.
    // No bundled-data atomicity is inferred from individual synchronizers.
    always_ff @(posedge clk) begin
        meta <= gpio_o[31:0];
        sync <= meta;
        sample <= sync;
        dir_meta <= gpio_t;
        dir_sync <= dir_meta;
        dir_sample <= dir_sync;
        if (!rstn) warm <= 0;
        else warm <= {warm[2:0],1'b1};
    end

    always_ff @(posedge clk) begin
        if (!rstn) begin
            neutral <= 0;
            seen <= 0;
            staged <= 0;
            prepared <= 0;
            failed <= 0;
            admitted <= 0;
            next_word <= 0;
            bundle <= 0;
            fence_valid <= 0;
            vis_ack <= 0;
            gpio_i_legacy_q <= 0;
        end else begin
            fence_valid <= 0;
            vis_ack <= 0;
            // Do not infer a live grant from a token already on the pins
            // when the PL comes out of reset.
            if (steady && sample == 0 && !admitted && !online && next_word == 0)
                neutral <= 1;
            if (platform_trip || isolated || (admitted && !online && !fence_valid) ||
                (next_word != 0 && !authorized) ||
                (next_word != 0 && online && !vis_req)) failed <= 1;
            if (!authorized || isolated || platform_trip || (steady && query_pattern)) prepared <= 0;
            else if (steady && neutral && !failed && seen == sample[23] && !query_pattern) begin
                staged <= sample[22:0];
                prepared <= sample[18:16] == 0;
            end
            if (fire && !isolated && !platform_trip) begin
                prepared <= 0;
                if (!prepared || staged != sample[22:0] || sample[18:16] != 0 ||
                    (admitted && !online)) failed <= 1;
                else if (op < 8 && op == next_word && (!online || vis_req)) begin
                    seen <= sample[23];
                    bundle[16*op[2:0]+:16] <= data;
                    next_word <= next_word + 1'b1;
                end else if (next_word == 8 && data == 0) begin
                    next_word <= 0;
                    if (op == 8 && !admitted && !online && bundle[63:0] != 0) begin
                        seen <= sample[23];
                        fence_valid <= 1;
                        admitted <= 1;
                    end else if (op == 9 && online && vis_req &&
                                 bundle == {vis_gen,vis_epoch}) begin
                        seen <= sample[23];
                        vis_ack <= 1;
                    end else failed <= 1;
                end else failed <= 1;
            end
            // The return bank reports the captured word, not the live pins.
            // A returned toggle acknowledges transport only. Check status
            // and expected phase separately. A failure is never retried.
            gpio_i_legacy_q <= {seen, online, isolated, vis_req, irq, isolate_cause[3:0],
                               failed, neutral, staged[22:19], prepared, staged[15:0], 32'b0};
        end
    end
endmodule
`default_nettype wire
