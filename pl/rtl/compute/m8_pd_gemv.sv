`default_nettype none
// Eight multipliers update one 8-column half-beat per cycle. Products are
// registered before the 32-bit accumulator add to keep the BRAM-to-acc path short.
module m8_pd_gemv (
    input wire logic clk, rstn, clear,
    input wire logic in_valid, input wire logic in_half,
    input wire logic [7:0] in_a, input wire logic [63:0] in_b,
    input wire logic [7:0] za, input wire logic [4:0] n_valid,
    input wire logic finish,
    output logic out_valid, input wire logic out_ready,
    output logic [7:0] out_col, output logic [63:0] out_data,
    output logic [7:0] out_keep, output logic done
);
    logic signed [17:0] product_q [0:7];
    logic signed [31:0] accum [0:15];
    logic [3:0] base_q, out_base_q;
    logic prod_valid_q, drain_q, active_q, finish_seen_q;
    logic [4:0] n_q;
    logic signed [8:0] a_delta;
    logic signed [8:0] b_lane [0:7];
    (* use_dsp = "no" *) logic signed [17:0] product [0:7];
    integer i;

    always_comb begin
        a_delta = $signed({1'b0,in_a}) - $signed({1'b0,za});
        for (integer j=0; j<8; j=j+1) begin
            b_lane[j] = $signed(in_b[j*8 +: 8]);
            product[j] = a_delta * b_lane[j];
        end
    end
    assign out_valid = active_q;
    assign out_col = {3'b0,out_base_q};
    assign out_data = {accum[out_base_q+1'b1],accum[out_base_q]};
    assign out_keep = (out_base_q + 1 >= n_q) ? 8'h0f : 8'hff;

    always_ff @(posedge clk) begin
        done <= 1'b0;
        if (!rstn || clear) begin
            prod_valid_q <= 1'b0;
            drain_q <= 1'b0;
            active_q <= 1'b0;
            finish_seen_q <= 1'b0;
            base_q <= '0;
            out_base_q <= '0;
            n_q <= '0;
            for (i=0; i<16; i=i+1) accum[i] <= '0;
            for (i=0; i<8; i=i+1) product_q[i] <= '0;
        end else begin
            prod_valid_q <= in_valid;
            if (in_valid) begin
                base_q <= in_half ? 4'd8 : 4'd0;
                n_q <= n_valid;
                for (i=0; i<8; i=i+1) product_q[i] <= product[i];
            end
            if (prod_valid_q) begin
                for (i=0; i<8; i=i+1) begin
                    if (base_q + i < n_q)
                        accum[base_q+i] <= accum[base_q+i] + $signed(product_q[i]);
                end
            end
            if (finish && !finish_seen_q) begin drain_q <= 1'b1; finish_seen_q <= 1'b1; end
            if (drain_q && !prod_valid_q) begin
                active_q <= 1'b1;
                out_base_q <= '0;
                drain_q <= 1'b0;
            end else if (active_q && out_ready) begin
                if (out_base_q + 2 >= n_q) begin
                    active_q <= 1'b0;
                    done <= 1'b1;
                end else out_base_q <= out_base_q + 2;
            end
        end
    end
endmodule
`default_nettype wire
