`default_nettype none
// Trusted-platform *transport* only. Nothing here observes DDR visibility,
// isolation beyond PS7, or the Linux IRQ/cache lifecycle. No automatic ACK.
// The sender must retain data until the return toggle has been observed.
module mai_j3_platform #(parameter bit G0_SYNC_GUARD = 1'b0) (
    input wire clk, rstn,
    input wire [63:0] gpio_o, gpio_t,
    output logic [63:0] gpio_i,
    input wire online, isolated, irq, vis_req,
    input wire [7:0] isolate_cause,
    input wire [63:0] vis_epoch, vis_gen,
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
            gpio_i <= 0;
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
            if (!authorized || isolated || platform_trip) prepared <= 0;
            else if (steady && neutral && !failed && seen == sample[23]) begin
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
            gpio_i <= {seen, online, isolated, vis_req, irq, isolate_cause[3:0],
                       failed, neutral, staged[22:19], prepared, staged[15:0], 32'b0};
        end
    end
endmodule
`default_nettype wire
