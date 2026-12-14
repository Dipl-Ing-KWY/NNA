`default_nettype none
// Offline, common-clock integration. The production mapping, reset guard,
// coherency witness and interrupt controller remain external obligations.
module mai_j2_engine #(
    parameter bit GUARDED = 1'b0,
    parameter bit STAGED_W0 = 1'b0,
    parameter logic [31:0] GUARDED_BUILD_ID = 32'h4a320002
) (
    input wire clk, rstn, arm_proven,
    input wire guard_stop, guard_online,
    input wire [63:0] guard_epoch, guard_floor,
    output wire mon_start, mon_ack, mon_term, mon_failed,
    output wire [511:0] mon_d,
    output wire irq,
    output logic vis_req, output wire [63:0] vis_epoch, vis_gen,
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
    wire job_start, job_ack;
    wire [511:0] job_d;
    wire [5:0]  m = job_d[32*MAI_DW_M+:6];
    wire [11:0] k = job_d[32*MAI_DW_K+:12];
    wire [7:0]  n = job_d[32*MAI_DW_N+:8];
    wire [7:0] za = job_d[32*MAI_DW_ZA+:8];
    wire [31:0] a_base = job_d[32*MAI_DW_A_IOVA+:32];
    wire [31:0] b_base = job_d[32*MAI_DW_B_IOVA+:32];
    wire [31:0] c_base = job_d[32*MAI_DW_C_IOVA+:32];
    wire [31:0] a_bytes = job_d[32*MAI_DW_A_BYTES+:32];
    wire [31:0] b_bytes = job_d[32*MAI_DW_B_BYTES+:32];
    wire [31:0] c_bytes = job_d[32*MAI_DW_C_BYTES+:32];
    assign vis_epoch = job_d[32*MAI_DW_EPOCH_LO+:64];
    assign vis_gen = job_d[32*MAI_DW_GEN_LO+:64];

    wire [31:0] rd0_bytes, rd2_bytes, wr_bytes, rd0_issued, rd0_retired;
    wire [31:0] rd2_issued, rd2_retired, wr_issued, wr_retired;
    wire [1:0] cmd_valid, cmd_ready, rd_valid, rd_last, rd_ready;
    wire [1:0] sts_valid, sts_last, sts_keep, sts_ready, rd_fault, rd_closed;
    wire [143:0] cmd;
    wire [127:0] rd_data;
    wire [15:0] rd_keep, sts;
    wire [63:0] m_data;
    wire [7:0] m_keep;
    wire m_valid, m_ready, m_last, pd_ready, pd_done, pd_error;
    wire wr_fault, wr_closed, wr_counts_ok;
    logic running, fault_pending, vis_armed;
    logic [31:0] first_error, first_stage;

    // A logical W0 segment can require many AXI bursts. Lane closure
    // includes independent sequence coverage, even for an unused stripe.
    wire read_counts_ok = rd0_issued == rd0_retired && rd2_issued == rd2_retired &&
                          rd0_bytes + rd2_bytes == a_bytes + b_bytes;
    wire local_closed = pd_done && (&rd_closed) && wr_closed;
    wire counts_fault = running && pd_done &&
                        ((!m_valid && wr_issued != (c_bytes >> 3)) ||
                         (local_closed && (!wr_counts_ok || !read_counts_ok)));
    // One cycle for the sealed descriptor's independent PD size checks.
    logic pd_launch;
    always_ff @(posedge clk) begin
        if (!rstn) pd_launch <= 0;
        else pd_launch <= job_start;
    end
    wire core_fault = (running && pd_launch && !pd_ready) || (running && pd_error);
    wire fail_now = (|rd_fault) || core_fault || wr_fault || counts_fault;
    wire allow_new = running && !fail_now && !(GUARDED && guard_stop);
    wire success = allow_new && local_closed && vis_req && vis_armed &&
                   vis_ack && vis_ack_epoch == vis_epoch && vis_ack_gen == vis_gen;
    wire term_valid = fault_pending || success;
    wire [31:0] term_error = fault_pending ? first_error : MAI_ERR_OK;
    wire [31:0] term_stage = fault_pending ? first_stage : MAI_STAGE_NONE;
    wire [31:0] term_proof = success ? MAI_SUCCESS_MASK : 32'd0;

    // Sample the fault terminal one edge after the event. The counters
    // include handshakes at that event, then freeze while AXI may drain.
    always_ff @(posedge clk) begin
        if (!rstn) begin
            running <= 1'b0;
            fault_pending <= 1'b0;
            first_error <= MAI_ERR_OK;
            first_stage <= MAI_STAGE_NONE;
            vis_req <= 1'b0;
            vis_armed <= 1'b0;
        end else begin
            fault_pending <= fail_now;
            if (job_start) running <= 1'b1;
            if (fail_now || success) begin
                running <= 1'b0;
                vis_req <= 1'b0;
                vis_armed <= 1'b0;
            end else if (GUARDED && guard_stop) begin
                // Stop accounting after this edge. Otherwise a legal final
                // beat during drain would be checked against frozen debt.
                running <= 1'b0;
                vis_req <= 1'b0;
                vis_armed <= 1'b0;
            end else if (running && local_closed) begin
                vis_req <= 1'b1;
                // An acknowledgement held high from before the request
                // cannot certify this job. Require a low witness first.
                if (!vis_ack) vis_armed <= 1'b1;
            end
            if (fail_now) begin
                if (rd_fault[0]) begin
                    first_error <= MAI_ERR_RD0;
                    first_stage <= MAI_STAGE_READ0;
                end else if (rd_fault[1]) begin
                    first_error <= MAI_ERR_RD2;
                    first_stage <= MAI_STAGE_READ2;
                end else if (core_fault) begin
                    first_error <= MAI_ERR_CORE;
                    first_stage <= MAI_STAGE_COMPUTE;
                end else if (wr_fault) begin
                    first_error <= MAI_ERR_WRITE;
                    first_stage <= MAI_STAGE_WRITE;
                end else begin
                    first_error <= MAI_ERR_COUNTS;
                    first_stage <= MAI_STAGE_TERMINAL;
                end
            end
        end
    end

    mai_j2_mmio #(.GUARDED(GUARDED), .GUARDED_BUILD_ID(GUARDED_BUILD_ID)) control (
        .clk(clk), .rstn(rstn), .arm_proven(arm_proven),
        .guard_stop(guard_stop), .guard_online(guard_online),
        .guard_epoch(guard_epoch), .guard_floor(guard_floor), .irq(irq),
        .s_axi_awaddr(s_axi_awaddr), .s_axi_awprot(s_axi_awprot),
        .s_axi_awvalid(s_axi_awvalid), .s_axi_awready(s_axi_awready),
        .s_axi_wdata(s_axi_wdata), .s_axi_wstrb(s_axi_wstrb),
        .s_axi_wvalid(s_axi_wvalid), .s_axi_wready(s_axi_wready),
        .s_axi_bresp(s_axi_bresp), .s_axi_bvalid(s_axi_bvalid),
        .s_axi_bready(s_axi_bready), .s_axi_araddr(s_axi_araddr),
        .s_axi_arprot(s_axi_arprot), .s_axi_arvalid(s_axi_arvalid),
        .s_axi_arready(s_axi_arready), .s_axi_rdata(s_axi_rdata),
        .s_axi_rresp(s_axi_rresp), .s_axi_rvalid(s_axi_rvalid),
        .s_axi_rready(s_axi_rready),
        .job_start(job_start), .job_ack(job_ack), .job_d(job_d),
        .term_valid(term_valid), .term_error(term_error), .term_stage(term_stage),
        .term_proof(term_proof), .rd0_bytes(rd0_bytes), .rd2_bytes(rd2_bytes),
        .wr_bytes(wr_bytes), .rd0_issued(rd0_issued), .rd0_retired(rd0_retired),
        .rd2_issued(rd2_issued), .rd2_retired(rd2_retired), .wr_issued(wr_issued),
        .wr_retired(wr_retired)
    );

    m8_pd_hp_top #(.DUAL_HP(1'b1), .OVERLAP_A(1'b1), .EARLY_FAULT(1'b1), .STAGED_LENGTHS(1'b1),
                   .STAGED_W0(STAGED_W0)) pd (
        .clk(clk), .rstn(rstn), .ack(job_ack), .cmd_valid(pd_launch && running), .cmd_ready(pd_ready),
        .cmd_mode(m == 1 ? 2'd2 : 2'd1), .cmd_m(m), .cmd_k(k), .cmd_n(n), .cmd_za(za),
        .a_base(a_base), .b_base(b_base), .read_cmd_valid(cmd_valid),
        .read_cmd_ready(cmd_ready), .read_cmd(cmd),
        .rd_valid(rd_valid), .rd_ready(rd_ready), .rd_last(rd_last),
        .rd_keep(rd_keep), .rd_data(rd_data), .sts_valid(sts_valid),
        .sts_last(sts_last), .sts_keep(sts_keep), .sts_ready(sts_ready),
        .sts(sts), .m_valid(m_valid), .m_ready(m_ready),
        .m_data(m_data), .m_keep(m_keep), .m_last(m_last),
        .busy(), .done(pd_done), .error(pd_error), .irq()
    );

    mai_j2_mm2s #(.HP2(1'b0)) hp0_read (
        .clk(clk), .rstn(rstn), .start(job_start), .running(running), .allow_new(allow_new),
        .a_base(a_base), .a_bytes(a_bytes), .b_base(b_base), .b_bytes(b_bytes),
        .cmd_valid(cmd_valid[0]), .cmd_ready(cmd_ready[0]), .cmd(cmd[0+:72]),
        .rd_valid(rd_valid[0]), .rd_ready(rd_ready[0]), .rd_last(rd_last[0]),
        .rd_data(rd_data[0+:64]), .rd_keep(rd_keep[0+:8]),
        .sts_valid(sts_valid[0]), .sts_ready(sts_ready[0]), .sts_last(sts_last[0]),
        .sts_keep(sts_keep[0]), .sts(sts[0+:8]),
        .fault(rd_fault[0]), .closed(rd_closed[0]), .transferred(rd0_bytes),
        .issued(rd0_issued), .retired(rd0_retired),
        .arid(m_hp0_arid), .araddr(m_hp0_araddr), .arlen(m_hp0_arlen),
        .arsize(m_hp0_arsize), .arburst(m_hp0_arburst), .arvalid(m_hp0_arvalid),
        .arready(m_hp0_arready), .rid(m_hp0_rid), .rdata(m_hp0_rdata),
        .rresp(m_hp0_rresp), .rlast(m_hp0_rlast), .rvalid(m_hp0_rvalid),
        .rready(m_hp0_rready)
    );

    mai_j2_mm2s #(.HP2(1'b1)) hp2_read (
        .clk(clk), .rstn(rstn), .start(job_start), .running(running), .allow_new(allow_new),
        .a_base(a_base), .a_bytes(a_bytes), .b_base(b_base), .b_bytes(b_bytes),
        .cmd_valid(cmd_valid[1]), .cmd_ready(cmd_ready[1]), .cmd(cmd[72+:72]),
        .rd_valid(rd_valid[1]), .rd_ready(rd_ready[1]), .rd_last(rd_last[1]),
        .rd_data(rd_data[64+:64]), .rd_keep(rd_keep[8+:8]),
        .sts_valid(sts_valid[1]), .sts_ready(sts_ready[1]), .sts_last(sts_last[1]),
        .sts_keep(sts_keep[1]), .sts(sts[8+:8]),
        .fault(rd_fault[1]), .closed(rd_closed[1]), .transferred(rd2_bytes),
        .issued(rd2_issued), .retired(rd2_retired),
        .arid(m_hp2_arid), .araddr(m_hp2_araddr), .arlen(m_hp2_arlen),
        .arsize(m_hp2_arsize), .arburst(m_hp2_arburst), .arvalid(m_hp2_arvalid),
        .arready(m_hp2_arready), .rid(m_hp2_rid), .rdata(m_hp2_rdata),
        .rresp(m_hp2_rresp), .rlast(m_hp2_rlast), .rvalid(m_hp2_rvalid),
        .rready(m_hp2_rready)
    );

    assign mon_start = job_start;
    assign mon_ack = job_ack;
    assign mon_term = term_valid;
    assign mon_failed = term_valid && (term_error != MAI_ERR_OK);
    assign mon_d = job_d;

    mai_j2_writer hp0_write (
        .clk(clk), .rstn(rstn), .start(job_start), .running(running), .allow_new(allow_new),
        .m(m), .n(n), .c_base(c_base), .c_bytes(c_bytes),
        .m_valid(m_valid), .m_ready(m_ready), .m_data(m_data), .m_keep(m_keep), .m_last(m_last),
        .fault(wr_fault), .closed(wr_closed), .counts_ok(wr_counts_ok),
        .transferred(wr_bytes), .issued(wr_issued), .retired(wr_retired),
        .awid(m_hp0_awid), .awaddr(m_hp0_awaddr), .awlen(m_hp0_awlen),
        .awsize(m_hp0_awsize), .awburst(m_hp0_awburst), .awvalid(m_hp0_awvalid),
        .awready(m_hp0_awready), .wid(m_hp0_wid), .wdata(m_hp0_wdata),
        .wstrb(m_hp0_wstrb), .wlast(m_hp0_wlast), .wvalid(m_hp0_wvalid),
        .wready(m_hp0_wready), .bid(m_hp0_bid), .bresp(m_hp0_bresp),
        .bvalid(m_hp0_bvalid), .bready(m_hp0_bready)
    );
endmodule

// Compatibility shell: existing callers retain the original port list and
// unguarded behavior. Guarded integrations instantiate mai_j2_engine directly.
module mai_j2_top (
    input wire clk, rstn, arm_proven,
    output wire irq,
    output wire vis_req, output wire [63:0] vis_epoch, vis_gen,
    input wire vis_ack, input wire [63:0] vis_ack_epoch, vis_ack_gen,
    input wire [31:0] s_axi_awaddr, input wire [2:0] s_axi_awprot,
    input wire s_axi_awvalid, output wire s_axi_awready,
    input wire [31:0] s_axi_wdata, input wire [3:0] s_axi_wstrb,
    input wire s_axi_wvalid, output wire s_axi_wready,
    output wire [1:0] s_axi_bresp, output wire s_axi_bvalid, input wire s_axi_bready,
    input wire [31:0] s_axi_araddr, input wire [2:0] s_axi_arprot,
    input wire s_axi_arvalid, output wire s_axi_arready,
    output wire [31:0] s_axi_rdata, output wire [1:0] s_axi_rresp,
    output wire s_axi_rvalid, input wire s_axi_rready,
    output wire [5:0] m_hp0_arid, output wire [31:0] m_hp0_araddr,
    output wire [3:0] m_hp0_arlen, output wire [2:0] m_hp0_arsize,
    output wire [1:0] m_hp0_arburst, output wire m_hp0_arvalid,
    input wire m_hp0_arready, input wire [5:0] m_hp0_rid,
    input wire [63:0] m_hp0_rdata, input wire [1:0] m_hp0_rresp,
    input wire m_hp0_rlast, input wire m_hp0_rvalid, output wire m_hp0_rready,
    output wire [5:0] m_hp2_arid, output wire [31:0] m_hp2_araddr,
    output wire [3:0] m_hp2_arlen, output wire [2:0] m_hp2_arsize,
    output wire [1:0] m_hp2_arburst, output wire m_hp2_arvalid,
    input wire m_hp2_arready, input wire [5:0] m_hp2_rid,
    input wire [63:0] m_hp2_rdata, input wire [1:0] m_hp2_rresp,
    input wire m_hp2_rlast, input wire m_hp2_rvalid, output wire m_hp2_rready,
    output wire [5:0] m_hp0_awid, output wire [31:0] m_hp0_awaddr,
    output wire [3:0] m_hp0_awlen, output wire [2:0] m_hp0_awsize,
    output wire [1:0] m_hp0_awburst, output wire m_hp0_awvalid,
    input wire m_hp0_awready, output wire [5:0] m_hp0_wid,
    output wire [63:0] m_hp0_wdata, output wire [7:0] m_hp0_wstrb,
    output wire m_hp0_wlast, output wire m_hp0_wvalid, input wire m_hp0_wready,
    input wire [5:0] m_hp0_bid, input wire [1:0] m_hp0_bresp,
    input wire m_hp0_bvalid, output wire m_hp0_bready
);
    wire unused_start, unused_ack, unused_term, unused_failed;
    wire [511:0] unused_d;
    mai_j2_engine #(.GUARDED(1'b0)) engine (
        .clk(clk), .rstn(rstn), .arm_proven(arm_proven),
        .guard_stop(1'b0), .guard_online(1'b1), .guard_epoch(64'b0), .guard_floor(64'b0),
        .mon_start(unused_start), .mon_ack(unused_ack), .mon_term(unused_term),
        .mon_failed(unused_failed), .mon_d(unused_d),
        .irq(irq), .vis_req(vis_req), .vis_epoch(vis_epoch), .vis_gen(vis_gen),
        .vis_ack(vis_ack), .vis_ack_epoch(vis_ack_epoch), .vis_ack_gen(vis_ack_gen),
        .s_axi_awaddr(s_axi_awaddr), .s_axi_awprot(s_axi_awprot), .s_axi_awvalid(s_axi_awvalid), .s_axi_awready(s_axi_awready),
        .s_axi_wdata(s_axi_wdata), .s_axi_wstrb(s_axi_wstrb), .s_axi_wvalid(s_axi_wvalid), .s_axi_wready(s_axi_wready),
        .s_axi_bresp(s_axi_bresp), .s_axi_bvalid(s_axi_bvalid), .s_axi_bready(s_axi_bready),
        .s_axi_araddr(s_axi_araddr), .s_axi_arprot(s_axi_arprot), .s_axi_arvalid(s_axi_arvalid), .s_axi_arready(s_axi_arready),
        .s_axi_rdata(s_axi_rdata), .s_axi_rresp(s_axi_rresp), .s_axi_rvalid(s_axi_rvalid), .s_axi_rready(s_axi_rready),
        .m_hp0_arid(m_hp0_arid), .m_hp0_araddr(m_hp0_araddr), .m_hp0_arlen(m_hp0_arlen), .m_hp0_arsize(m_hp0_arsize), .m_hp0_arburst(m_hp0_arburst), .m_hp0_arvalid(m_hp0_arvalid),
        .m_hp0_arready(m_hp0_arready), .m_hp0_rid(m_hp0_rid), .m_hp0_rdata(m_hp0_rdata), .m_hp0_rresp(m_hp0_rresp), .m_hp0_rlast(m_hp0_rlast), .m_hp0_rvalid(m_hp0_rvalid), .m_hp0_rready(m_hp0_rready),
        .m_hp2_arid(m_hp2_arid), .m_hp2_araddr(m_hp2_araddr), .m_hp2_arlen(m_hp2_arlen), .m_hp2_arsize(m_hp2_arsize), .m_hp2_arburst(m_hp2_arburst), .m_hp2_arvalid(m_hp2_arvalid),
        .m_hp2_arready(m_hp2_arready), .m_hp2_rid(m_hp2_rid), .m_hp2_rdata(m_hp2_rdata), .m_hp2_rresp(m_hp2_rresp), .m_hp2_rlast(m_hp2_rlast), .m_hp2_rvalid(m_hp2_rvalid), .m_hp2_rready(m_hp2_rready),
        .m_hp0_awid(m_hp0_awid), .m_hp0_awaddr(m_hp0_awaddr), .m_hp0_awlen(m_hp0_awlen), .m_hp0_awsize(m_hp0_awsize), .m_hp0_awburst(m_hp0_awburst), .m_hp0_awvalid(m_hp0_awvalid), .m_hp0_awready(m_hp0_awready),
        .m_hp0_wid(m_hp0_wid), .m_hp0_wdata(m_hp0_wdata), .m_hp0_wstrb(m_hp0_wstrb), .m_hp0_wlast(m_hp0_wlast), .m_hp0_wvalid(m_hp0_wvalid), .m_hp0_wready(m_hp0_wready),
        .m_hp0_bid(m_hp0_bid), .m_hp0_bresp(m_hp0_bresp), .m_hp0_bvalid(m_hp0_bvalid), .m_hp0_bready(m_hp0_bready)
    );
endmodule
`default_nettype wire
