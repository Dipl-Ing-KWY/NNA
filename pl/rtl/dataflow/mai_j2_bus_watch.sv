`default_nettype none
// Independent of W0 status: observe the actual HP address, data and response
// channels. Each lane permits one read burst, ID 0, with no interleaving.
// Use beat indices, not the command generator's byte/count state.
module mai_j2_read_watch #(parameter bit SECOND = 1'b0) (
    input wire clk, rstn, start, active,
    input wire [31:0] a_base, b_base, a_bytes, b_bytes,
    input wire [5:0] arid, rid,
    input wire [31:0] araddr,
    input wire [3:0] arlen,
    input wire [2:0] arsize,
    input wire [1:0] arburst, rresp,
    input wire arvalid, arready, rvalid, rready, rlast,
    output logic [31:0] bursts, beats,
    output wire bad, complete
);
    logic [31:0] a_next, b_next;
    logic [4:0] debt;
    wire reading_a = a_next < (a_bytes >> 3);
    wire more_b = b_next < (b_bytes >> 3);
    wire [31:0] addr = reading_a ? a_base + (a_next << 3) : b_base + (b_next << 3);
    wire [31:0] remaining = reading_a ? (a_bytes >> 3) - a_next : (b_bytes >> 3) - b_next;
    // Cap each limit at AXI3's 16 beats independently before taking
    // the minimum. The next AR can follow only after at least one R.
    wire [4:0] page = &addr[11:7] ? 5'd16 - {1'b0,addr[6:3]} : 5'd16;
    wire [4:0] stripe = !reading_a && &b_next[5:4] ?
                        5'd16 - {1'b0,b_next[3:0]} : 5'd16;
    wire [4:0] cap = |remaining[31:4] ? 5'd16 : {1'b0,remaining[3:0]};
    wire [4:0] room = page < stripe ? page : stripe;
    logic [4:0] count;
    logic [31:0] expected_addr;
    logic have_range, end_stripe;
    always_ff @(posedge clk) begin
        have_range <= rstn && !start && (reading_a || more_b);
        expected_addr <= addr;
        count <= cap < room ? cap : room;
        end_stripe <= !reading_a && (&b_next[5:4]) && stripe <= page && stripe <= cap;
    end
    wire [31:0] step = {27'd0, count};
    wire unexpected_ar = arvalid && (!active || debt != 0 || !have_range ||
                          arid != 0 || arsize != 3 || arburst != 1 || araddr != expected_addr ||
                          {1'b0, arlen} + 5'd1 != count);
    // Inspect even unaccepted/unsolicited responses. They cannot carry over
    // into the next generation or win a race against a visibility witness.
    wire unexpected_r = rvalid && (!active || debt == 0 || rid != 0 ||
                        rresp != 0 || rlast != (debt == 1));
    assign bad = unexpected_ar || unexpected_r;
    assign complete = !reading_a && !more_b && !arvalid && !rvalid && debt == 0;
    always_ff @(posedge clk) begin
        if (!rstn || start) begin
            a_next <= SECOND && rstn ? a_bytes >> 3 : 32'd0;
            b_next <= SECOND ? 32'd0 : 32'd64;
            debt <= 0;
            bursts <= 0;
            beats <= 0;
        end else if (active) begin
            if (arvalid && arready) begin
                bursts <= bursts + 1'b1;
                debt <= {1'b0, arlen} + 5'd1;
                if (reading_a) a_next <= a_next + step;
                else b_next <= b_next + step + (end_stripe ? 32'd64 : 32'd0);
            end
            if (rvalid && rready) begin
                beats <= beats + 1'b1;
                if (debt != 0) debt <= debt - 1'b1;
            end
        end
    end
endmodule

// Track the three write handshakes independently. The AXI3 responder may
// legally acknowledge WLAST before the address is accepted.
module mai_j2_write_watch (
    input wire clk, rstn, start, active,
    input wire [31:0] c_base, c_bytes,
    input wire [5:0] m, awid, wid, bid,
    input wire [7:0] n, wstrb,
    input wire [31:0] awaddr,
    input wire [3:0] awlen,
    input wire [2:0] awsize,
    input wire [1:0] awburst, bresp,
    input wire awvalid, awready, wvalid, wready, wlast, bvalid, bready,
    output logic [31:0] addresses, words, replies,
    output wire bad, complete
);
    logic [5:0] row;
    logic [6:0] panel;
    logic [2:0] pair_in_panel;
    wire [31:0] pairs = ({24'd0, n} + 1'b1) >> 1;
    wire [31:0] pair_number = {25'd0, panel} + {29'd0, pair_in_panel};
    // Independent row base, indexed in beats. Advance only with AW.
    logic [31:0] row_start;
    wire [31:0] expected = row_start + (pair_number << 3);
    wire [31:0] total = c_bytes >> 3;
    // At most one command. Neither a second W nor an AW of the next
    // command may slip through a missing address, data beat or response.
    wire bad_addr = awvalid && (!active || addresses >= total || addresses > words ||
                    addresses > replies || awid != 0 || awlen != 0 || awsize != 3 ||
                    awburst != 1 || awaddr != expected);
    wire bad_word = wvalid && (!active || words >= total || words > addresses ||
                    words != replies || wid != 0 || wstrb != 8'hff || !wlast);
    wire bad_reply = bvalid && (!active || replies >= words || bid != 0 || bresp != 0);
    assign bad = bad_addr || bad_word || bad_reply;
    assign complete = addresses == total && words == total && replies == total &&
                      !awvalid && !wvalid && !bvalid;
    always_ff @(posedge clk) begin
        if (!rstn || start) begin
            row <= 0;
            row_start <= c_base;
            panel <= 0;
            pair_in_panel <= 0;
            addresses <= 0;
            words <= 0;
            replies <= 0;
        end else if (active) begin
            if (awvalid && awready) begin
                addresses <= addresses + 1'b1;
                if (pair_in_panel == 7 || pair_number + 1'b1 == pairs) begin
                    pair_in_panel <= 0;
                    if (row + 1'b1 == m) begin
                        row <= 0;
                        row_start <= c_base;
                        panel <= panel + 7'd8;
                    end else begin
                        row <= row + 1'b1;
                        row_start <= row_start + (pairs << 3);
                    end
                end else pair_in_panel <= pair_in_panel + 1'b1;
            end
            if (wvalid && wready) words <= words + 1'b1;
            if (bvalid && bready) replies <= replies + 1'b1;
        end
    end
endmodule
`default_nettype wire
