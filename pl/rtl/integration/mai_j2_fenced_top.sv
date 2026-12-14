`default_nettype none
// Common-clock offline boundary. No asynchronous reset/isolation circuit,
// external visibility provider or Linux-visible sideband is implied here.
module mai_j2_fenced_top #(
    parameter bit STAGED_W0 = 1'b0,
    parameter logic [31:0] GUARDED_BUILD_ID = 32'h4a320002
) (
    input wire fence_valid, platform_trip, hp0_up, hp2_up,
    input wire [63:0] fence_epoch, fence_floor,
    output logic online, isolated,
    output logic [7:0] isolate_cause,
    output wire [31:0] vis_base, vis_bytes,
    output wire [31:0] obs_ar0, obs_ar2, obs_r0, obs_r2, obs_aw, obs_w, obs_b,
    output logic [31:0] obs_cycles, obs_wait,

    input wire clk, rstn, arm_proven,
    output wire irq,
    output wire vis_req, output wire [63:0] vis_epoch, vis_gen,
    input wire vis_ack, input wire [63:0] vis_ack_epoch, vis_ack_gen,

    input  wire  [31:0]  s_axi_awaddr,
    input  wire  [2:0]   s_axi_awprot,
    input  wire          s_axi_awvalid,
    output wire          s_axi_awready,
    input  wire  [31:0]  s_axi_wdata,
    input  wire  [3:0]   s_axi_wstrb,
    input  wire          s_axi_wvalid,
    output wire          s_axi_wready,
    output wire  [1:0]   s_axi_bresp,
    output wire          s_axi_bvalid,
    input  wire          s_axi_bready,
    input  wire  [31:0]  s_axi_araddr,
    input  wire  [2:0]   s_axi_arprot,
    input  wire          s_axi_arvalid,
    output wire          s_axi_arready,
    output wire  [31:0]  s_axi_rdata,
    output wire  [1:0]   s_axi_rresp,
    output wire          s_axi_rvalid,
    input  wire          s_axi_rready,

    output wire [5:0] m_hp0_arid, output wire [31:0] m_hp0_araddr,
    output wire [3:0] m_hp0_arlen, output wire [2:0] m_hp0_arsize,
    output wire [1:0] m_hp0_arburst, output wire m_hp0_arvalid,
    input wire m_hp0_arready, input wire [5:0] m_hp0_rid,
    input wire [63:0] m_hp0_rdata, input wire [1:0] m_hp0_rresp,
    input wire m_hp0_rlast, m_hp0_rvalid, output wire m_hp0_rready,
    output wire [5:0] m_hp2_arid, output wire [31:0] m_hp2_araddr,
    output wire [3:0] m_hp2_arlen, output wire [2:0] m_hp2_arsize,
    output wire [1:0] m_hp2_arburst, output wire m_hp2_arvalid,
    input wire m_hp2_arready, input wire [5:0] m_hp2_rid,
    input wire [63:0] m_hp2_rdata, input wire [1:0] m_hp2_rresp,
    input wire m_hp2_rlast, m_hp2_rvalid, output wire m_hp2_rready,
    output wire [5:0] m_hp0_awid, output wire [31:0] m_hp0_awaddr,
    output wire [3:0] m_hp0_awlen, output wire [2:0] m_hp0_awsize,
    output wire [1:0] m_hp0_awburst, output wire m_hp0_awvalid,
    input wire m_hp0_awready, output wire [5:0] m_hp0_wid,
    output wire [63:0] m_hp0_wdata, output wire [7:0] m_hp0_wstrb,
    output wire m_hp0_wlast, m_hp0_wvalid, input wire m_hp0_wready,
    input wire [5:0] m_hp0_bid, input wire [1:0] m_hp0_bresp,
    input wire m_hp0_bvalid, output wire m_hp0_bready
);
    import mai_v2_pkg::*;
    wire [511:0] d;
    wire start, ack, terminal, failed, core_req;
    wire [31:0] a_base = d[32*MAI_DW_A_IOVA+:32];
    wire [31:0] b_base = d[32*MAI_DW_B_IOVA+:32];
    wire [31:0] a_bytes = d[32*MAI_DW_A_BYTES+:32];
    wire [31:0] b_bytes = d[32*MAI_DW_B_BYTES+:32];
    assign vis_base = d[32*MAI_DW_C_IOVA+:32];
    assign vis_bytes = d[32*MAI_DW_C_BYTES+:32];
    wire [5:0] rows = d[32*MAI_DW_M+:6];
    wire [7:0] cols = d[32*MAI_DW_N+:8];

    logic active, witness_low, fence_low;
    logic [63:0] epoch_q, floor_q;
    wire bad0, bad2, bad_write, read0_done, read2_done, write_done;
    mai_j2_read_watch #(.SECOND(1'b0)) read0 (
        .clk(clk), .rstn(rstn), .start(start), .active(active),
        .a_base(a_base), .b_base(b_base), .a_bytes(a_bytes), .b_bytes(b_bytes),
        .arid(m_hp0_arid), .araddr(m_hp0_araddr), .arlen(m_hp0_arlen),
        .arsize(m_hp0_arsize), .arburst(m_hp0_arburst),
        .arvalid(m_hp0_arvalid), .arready(m_hp0_arready),
        .rid(m_hp0_rid), .rresp(m_hp0_rresp), .rlast(m_hp0_rlast),
        .rvalid(m_hp0_rvalid), .rready(m_hp0_rready),
        .bursts(obs_ar0), .beats(obs_r0), .bad(bad0), .complete(read0_done)
    );
    mai_j2_read_watch #(.SECOND(1'b1)) read2 (
        .clk(clk), .rstn(rstn), .start(start), .active(active),
        .a_base(a_base), .b_base(b_base), .a_bytes(a_bytes), .b_bytes(b_bytes),
        .arid(m_hp2_arid), .araddr(m_hp2_araddr), .arlen(m_hp2_arlen),
        .arsize(m_hp2_arsize), .arburst(m_hp2_arburst),
        .arvalid(m_hp2_arvalid), .arready(m_hp2_arready),
        .rid(m_hp2_rid), .rresp(m_hp2_rresp), .rlast(m_hp2_rlast),
        .rvalid(m_hp2_rvalid), .rready(m_hp2_rready),
        .bursts(obs_ar2), .beats(obs_r2), .bad(bad2), .complete(read2_done)
    );
    mai_j2_write_watch write0 (
        .clk(clk), .rstn(rstn), .start(start), .active(active),
        .c_base(vis_base), .c_bytes(vis_bytes), .m(rows), .n(cols),
        .awid(m_hp0_awid), .awaddr(m_hp0_awaddr), .awlen(m_hp0_awlen),
        .awsize(m_hp0_awsize), .awburst(m_hp0_awburst),
        .awvalid(m_hp0_awvalid), .awready(m_hp0_awready),
        .wid(m_hp0_wid), .wstrb(m_hp0_wstrb), .wlast(m_hp0_wlast),
        .wvalid(m_hp0_wvalid), .wready(m_hp0_wready),
        .bid(m_hp0_bid), .bresp(m_hp0_bresp),
        .bvalid(m_hp0_bvalid), .bready(m_hp0_bready),
        .addresses(obs_aw), .words(obs_w), .replies(obs_b),
        .bad(bad_write), .complete(write_done)
    );
    wire closed = active && read0_done && read2_done && write_done &&
                  obs_r0 + obs_r2 == ((a_bytes + b_bytes) >> 3);

    // One serialized GP0 owner. Track accepted halves through the possible
    // gap before BVALID. A stalled response stays on the bus across trip.
    logic got_aw, got_w;
    logic [3:0] stall;
    wire have_aw = got_aw || (s_axi_awvalid && s_axi_awready);
    wire have_w = got_w || (s_axi_wvalid && s_axi_wready);
    wire blocked = (have_aw != have_w) || (s_axi_rvalid && !s_axi_rready) ||
                   (s_axi_bvalid && !s_axi_bready);
    wire gp_quiet = !(got_aw || got_w || s_axi_arvalid || s_axi_awvalid ||
                      s_axi_wvalid || s_axi_rvalid || s_axi_bvalid);
    wire hp_quiet = !(m_hp0_arvalid || m_hp2_arvalid || m_hp0_awvalid || m_hp0_wvalid ||
                      m_hp0_rvalid || m_hp2_rvalid || m_hp0_bvalid);
    always_ff @(posedge clk) begin
        if (!rstn) begin
            got_aw <= 0;
            got_w <= 0;
            stall <= 0;
        end else begin
            got_aw <= have_aw && !(s_axi_bvalid && s_axi_bready);
            got_w <= have_w && !(s_axi_bvalid && s_axi_bready);
            if (!blocked) stall <= 0;
            else if (!(&stall)) stall <= stall + 1'b1;
        end
    end

    // Priority is for the independent platform latch only. The physical
    // terminal uses the original frozen first-error codes and ordering.
    wire [7:0] trip = platform_trip                 ? 8'd1 :
                      online && !hp2_up             ? 8'd2 :
                      online && !hp0_up             ? 8'd3 :
                      online && !arm_proven         ? 8'd4 :
                      blocked && (&stall)           ? 8'd5 :
                      bad0                          ? 8'd6 :
                      bad2                          ? 8'd7 :
                      bad_write                     ? 8'd8 :
                      core_req && !closed          ? 8'd9 : 8'd0;
    wire stop = isolated || (trip != 0);
    // Refresh requires a low sample *during* this request. A wrong high
    // consumes the edge, including when its key changes while still high.
    assign vis_req = core_req && closed && online && !stop;
    wire accept = vis_req && witness_low && vis_ack &&
                  vis_ack_epoch == vis_epoch && vis_ack_gen == vis_gen;
    always_ff @(posedge clk) begin
        if (!rstn) begin
            online <= 0;
            isolated <= 0;
            isolate_cause <= 0;
            epoch_q <= 0;
            floor_q <= 0;
            fence_low <= 0;
            witness_low <= 0;
            active <= 0;
            obs_cycles <= 0;
            obs_wait <= 0;
        end else begin
            fence_low <= !fence_valid;
            witness_low <= vis_req && !vis_ack;
            if (!online && !stop && fence_low && fence_valid && fence_epoch != 0 &&
                hp0_up && hp2_up && arm_proven && gp_quiet && hp_quiet) begin
                online <= 1;
                epoch_q <= fence_epoch;
                floor_q <= fence_floor;
            end
            if (!isolated && (trip != 0 || failed)) begin
                isolated <= 1;
                isolate_cause <= trip != 0 ? trip : 8'd10;
            end
            if (start) begin
                active <= !stop;
                obs_cycles <= 0;
                obs_wait <= 0;
            end else if (active) begin
                if (!(&obs_cycles)) obs_cycles <= obs_cycles + 1'b1;
                if (vis_req && !(&obs_wait)) obs_wait <= obs_wait + 1'b1;
                if (terminal || stop) active <= 0;
            end
        end
    end

    mai_j2_engine #(.GUARDED(1'b1), .STAGED_W0(STAGED_W0), .GUARDED_BUILD_ID(GUARDED_BUILD_ID)) engine (
        .guard_online(online), .guard_stop(stop),
        .guard_epoch(epoch_q), .guard_floor(floor_q),
        .mon_start(start), .mon_ack(ack), .mon_term(terminal),
        .mon_failed(failed), .mon_d(d),
        .vis_req(core_req), .vis_ack(accept), .*
    );
endmodule
`default_nettype wire
