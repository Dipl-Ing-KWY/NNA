`default_nettype none
// One W0 command in flight. Validate the entire command against a separate
// role cursor before presenting any address to the external AXI3 port.
module mai_j2_mm2s #(
    parameter bit HP2 = 1'b0
) (
    input  wire clk, rstn, start, running, allow_new,
    input  wire [31:0] a_base, a_bytes, b_base, b_bytes,
    input  wire cmd_valid, output wire cmd_ready, input wire [71:0] cmd,
    output wire rd_valid, rd_last, input wire rd_ready,
    output wire [7:0] rd_keep, output wire [63:0] rd_data,
    output wire sts_valid, sts_last, sts_keep, input wire sts_ready,
    output wire [7:0] sts,
    output wire [5:0] arid, output wire [31:0] araddr,
    output wire [3:0] arlen, output wire [2:0] arsize,
    output wire [1:0] arburst, output wire arvalid, input wire arready,
    input wire [5:0] rid, input wire [63:0] rdata,
    input wire [1:0] rresp, input wire rlast, rvalid, output wire rready,
    output wire fault, closed,
    output logic [31:0] transferred, issued, retired
);
    import mai_v2_pkg::*;
    typedef enum logic [2:0] {IDLE, ADDR, DATA, FLUSH, STATUS, STOP} state_t;
    state_t state;
    logic [31:0] a_pos, b_pos, addr;
    logic [12:0] remaining;
    logic [4:0] burst_left;
    logic buf_valid, buf_last;
    logic [63:0] buf_data;

    wire in_a = !HP2 && a_pos < a_bytes;
    wire at_end = !in_a && b_pos >= b_bytes;
    wire [31:0] expected_addr = in_a ? a_base + a_pos : b_base + b_pos;
    // The global B stripe parity is fixed across all panels. A page
    // boundary can cut a stripe, so only skip the peer on a stripe end.
    wire [31:0] stripe_room = 32'd512 - {23'd0, b_pos[8:0]};
    wire [31:0] b_left = b_bytes - b_pos;
    wire [31:0] extent = in_a ? a_bytes - a_pos :
                         (b_left < stripe_room ? b_left : stripe_room);
    // Prepare the next command in parallel with the current AXI burst.
    // After start or acceptance, block admission until the new independent
    // prediction has reached both registers. Malformed commands never issue.
    logic [31:0] addr_q, extent_q, checked_addr;
    logic [12:0] size;
    logic [1:0] predicted;
    logic ended_q, checked_end;
    wire [12:0] page_q = 13'd4096 - {1'b0,addr_q[11:0]};
    wire [31:0] advance = {19'd0, size};
    wire [71:0] expected_cmd = {8'h05, checked_addr, 8'h40, 1'b1, 10'd0, size};
    wire bad_cmd = state == IDLE && predicted[1] && cmd_valid &&
                   (checked_end || cmd != expected_cmd || !size || |size[2:0]);
    wire bad_r = rvalid && (state != DATA || rid != 0 || rresp != 0 ||
                           rlast != (burst_left == 5'd1));
    assign fault = running && (bad_cmd || bad_r);
    assign cmd_ready = allow_new && state == IDLE && predicted[1];
    assign closed = at_end && state == IDLE && !buf_valid && !cmd_valid && !rvalid;

    assign arid = 6'd0;
    assign araddr = addr;
    assign arlen = remaining >= 13'd128 ? 4'd15 : remaining[6:3] - 4'd1;
    assign arsize = 3'd3;
    assign arburst = 2'b01;
    assign arvalid = state == ADDR;
    // No ready/valid path across the AXI input/output boundary. In
    // quarantine drain only requests which were already offered.
    assign rready = state == DATA && (!buf_valid || rd_ready || !running);
    assign rd_valid = buf_valid;
    assign rd_last = buf_last;
    assign rd_keep = 8'hff;
    assign rd_data = buf_data;
    assign sts_valid = state == STATUS;
    assign sts_last = 1'b1;
    assign sts_keep = 1'b1;
    assign sts = 8'h85;
    wire take_data = rd_valid && rd_ready;
    wire take_r = rvalid && rready;
    wire take_cmd = cmd_valid && cmd_ready;
    wire take_status = sts_valid && sts_ready;

    always_ff @(posedge clk) begin
        if (!rstn || start || take_cmd) predicted <= 0;
        else predicted <= {predicted[0],1'b1};
        addr_q <= expected_addr;
        extent_q <= extent;
        ended_q <= at_end;
        checked_addr <= addr_q;
        checked_end <= ended_q;
        size <= extent_q < {19'd0, page_q} ? extent_q[12:0] : page_q;
    end

    always_ff @(posedge clk) begin
        if (!rstn || start) begin
            state <= IDLE;
            a_pos <= '0;
            b_pos <= HP2 ? 32'd0 : 32'd512;
            addr <= '0;
            remaining <= '0;
            burst_left <= '0;
            buf_valid <= 1'b0;
            buf_last <= 1'b0;
            buf_data <= '0;
            transferred <= '0;
            issued <= '0;
            retired <= '0;
        end else begin
            // Count accepted bus beats, including the first fault edge.
            // Drain after that edge never changes the terminal snapshot.
            if (running && take_r) transferred <= transferred + MAI_BEAT_BYTES;
            if (running && take_cmd) issued <= issued + 1'b1;
            if (running && take_status) retired <= retired + 1'b1;
            if (take_data) buf_valid <= 1'b0;
            case (state)
                IDLE: if (take_cmd) begin
                    addr <= checked_addr;
                    remaining <= size;
                    state <= ADDR;
                    if (in_a) a_pos <= a_pos + advance;
                    else b_pos <= b_pos + advance +
                                  (advance == stripe_room ? 32'd512 : 32'd0);
                end
                ADDR: if (arready) begin
                    burst_left <= {1'b0, arlen} + 5'd1;
                    state <= DATA;
                end
                DATA: if (take_r) begin
                    if (!allow_new) begin
                        if (rlast) state <= STOP;
                    end else begin
                        buf_valid <= 1'b1;
                        buf_data <= rdata;
                        buf_last <= remaining == 13'd8;
                        remaining <= remaining - 13'd8;
                        addr <= addr + MAI_BEAT_BYTES;
                        burst_left <= burst_left - 1'b1;
                        if (rlast) state <= remaining == 13'd8 ? FLUSH : ADDR;
                    end
                end
                FLUSH: if (take_data) state <= allow_new ? STATUS : STOP;
                STATUS: if (take_status) state <= IDLE;
                default: state <= STOP;
            endcase
        end
    end
endmodule
`default_nettype wire
