`default_nettype none
// PD emits panel -> row (both M tiles in order) -> column pair.
// Convert to a padded row-major C allocation, without a transpose RAM.
module mai_j2_writer (
    input wire clk, rstn, start, running, allow_new,
    input wire [5:0] m, input wire [7:0] n,
    input wire [31:0] c_base, c_bytes,
    input wire m_valid, m_last, output wire m_ready,
    input wire [63:0] m_data, input wire [7:0] m_keep,
    output wire [5:0] awid, output logic [31:0] awaddr,
    output wire [3:0] awlen, output wire [2:0] awsize,
    output wire [1:0] awburst, output logic awvalid, input wire awready,
    output wire [5:0] wid, output logic [63:0] wdata,
    output wire [7:0] wstrb, output wire wlast,
    output logic wvalid, input wire wready,
    input wire [5:0] bid, input wire [1:0] bresp,
    input wire bvalid, output wire bready,
    output wire fault, closed, counts_ok,
    output logic [31:0] transferred, issued, retired
);
    import mai_v2_pkg::*;
    logic [5:0] row;
    logic [7:0] col;
    logic exhausted, pending, b_seen;
    logic [31:0] aw_count;
    wire [31:0] row_bytes = (({24'd0, n} + 32'd1) >> 1) << 3;
    // Advance a byte cursor in the panel-major output stream. C remains
    // row-major in memory. Issued and accepted addresses cannot drift
    // during AW/W stalls, including a B before the address.
    logic [31:0] offset;
    logic [32:0] addr;
    wire [31:0] next_panel = {22'b0,col[7:4],6'b0} + 32'd64;
    wire [31:0] row_step = row_bytes - {26'b0,col[3:0],2'b0};
    wire [7:0] first_col = {col[7:4], 4'd0};
    wire odd_end = col + 8'd1 == n;
    wire row_end = col[3:0] == 4'd14 || col + 8'd2 >= n;
    wire final_row = row + 6'd1 == m;
    wire final_pair = final_row && col + 8'd2 >= n;
    wire bad_pair = exhausted || col >= n || row >= m || addr[32] ||
                    offset + MAI_BEAT_BYTES > c_bytes || |addr[2:0] ||
                    m_keep != (odd_end ? 8'h0f : 8'hff) || m_last != final_pair;

    // AW and W are independent. Never withdraw either after exposure,
    // including the cycle where the peer lane fails and in quarantine.
    assign awid = 6'd0;
    assign awlen = 4'd0;
    assign awsize = 3'd3;
    assign awburst = 2'b01;
    assign wid = 6'd0;
    assign wstrb = 8'hff;
    assign wlast = 1'b1;
    // AXI3 can return B after WLAST while AW is still stalled. Consume
    // that response once. The command remains live until AW also retires.
    assign bready = pending && !wvalid && !b_seen;
    wire bad_b = bvalid && (!bready || bid != 0 || bresp != 0);
    wire accept_b = bvalid && bready && !bad_b;
    wire finish_write = pending && (!awvalid || awready) && (b_seen || accept_b);
    assign fault = running && (bad_b || (m_valid && bad_pair));
    // An internal beat can be discarded on the first failure edge. No
    // external AW/W or counter credit is created unless allow_new holds.
    // Avoid feeding the entire fault cone into the compute array's READY.
    assign m_ready = running && !pending && !exhausted;
    assign closed = exhausted && !pending && !awvalid && !wvalid && !bvalid && !m_valid;
    assign counts_ok = (issued == retired) && (issued == aw_count) &&
                       (issued == (c_bytes >> 3)) && (transferred == c_bytes);

    always_ff @(posedge clk) begin
        if (!rstn || start) begin
            offset <= 0;
            addr <= {1'b0,c_base};
            row <= '0;
            col <= '0;
            exhausted <= 1'b0;
            pending <= 1'b0;
            b_seen <= 1'b0;
            awaddr <= '0;
            awvalid <= 1'b0;
            wdata <= '0;
            wvalid <= 1'b0;
            issued <= '0;
            retired <= '0;
            transferred <= '0;
            aw_count <= '0;
        end else begin
            if (m_valid && m_ready && allow_new) begin
                issued <= issued + 1'b1;
                pending <= 1'b1;
                awvalid <= 1'b1;
                wvalid <= 1'b1;
                awaddr <= addr[31:0];
                wdata <= odd_end ? {32'd0, m_data[31:0]} : m_data;
                if (final_pair) exhausted <= 1'b1;
                else if (row_end) begin
                    row <= final_row ? 6'd0 : row + 6'd1;
                    col <= final_row ? first_col + 8'd16 : first_col;
                end else col <= col + 8'd2;
                if (row_end && final_row) begin
                    offset <= next_panel;
                    addr <= {1'b0,c_base} + next_panel;
                end else begin
                    offset <= offset + (row_end ? row_step : 32'd8);
                    addr <= addr + (row_end ? row_step : 32'd8);
                end
            end
            if (awvalid && awready) begin
                awvalid <= 1'b0;
                if (running) aw_count <= aw_count + 1'b1;
            end
            if (wvalid && wready) begin
                wvalid <= 1'b0;
                if (running) transferred <= transferred + MAI_BEAT_BYTES;
            end
            if (accept_b) b_seen <= 1'b1;
            if (finish_write) begin
                pending <= 1'b0;
                b_seen <= 1'b0;
                if (running) retired <= retired + 1'b1;
            end
        end
    end
endmodule
`default_nettype wire
