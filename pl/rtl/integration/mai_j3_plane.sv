`default_nettype none
// Board-facing logic below the PS7 IP boundary. No simulation bypasses.
module mai_j3_plane #(parameter bit G0_SYNC_GUARD = 1'b0, parameter bit NORMAL_N1 = 1'b0) (
    input wire [63:0] gpio_o, gpio_t,
    output wire [63:0] gpio_i,
    input wire clk, rstn,
    output wire irq,
    output wire vis_req,
    output wire [63:0] vis_epoch, vis_gen,
    output wire online, isolated,
    output wire [7:0] isolate_cause,
    output wire [31:0] vis_base, vis_bytes,
    output wire [31:0] obs_ar0, obs_ar2, obs_r0, obs_r2, obs_aw, obs_w, obs_b,
    output wire [31:0] obs_cycles, obs_wait,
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
    wire fence_valid, platform_trip, hp0_up, hp2_up, arm_proven, vis_ack;
    wire [63:0] fence_epoch, fence_floor, vis_ack_epoch, vis_ack_gen;

    mai_j3_platform #(.G0_SYNC_GUARD(G0_SYNC_GUARD | NORMAL_N1)) platform (.*);
    // Convert physical addresses to window-relative offsets. XOR of the
    // complete address preserves every wrong high bit for SLVERR rejection.
    mai_j2_fenced_top #(.STAGED_W0(1'b1), .GUARDED_BUILD_ID(NORMAL_N1 ? 32'h4a340101 : (G0_SYNC_GUARD ? 32'h4a340001 : 32'h4a330003))) accelerator (
        .s_axi_awaddr(s_axi_awaddr ^ 32'h43c00000),
        .s_axi_araddr(s_axi_araddr ^ 32'h43c00000), .*
    );
endmodule
`default_nettype wire
