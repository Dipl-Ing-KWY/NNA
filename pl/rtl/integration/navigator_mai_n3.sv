`default_nettype none
// Navigator XC7Z020. All PL interfaces share FCLK0. No external PL I/O.
// HP2 is read only. The sideband carries platform attestations, never
// computed here from an AXI B response, a timeout or a software ACK.
module navigator_mai_n3 (
    inout wire [14:0] DDR_addr,
    inout wire [2:0] DDR_ba,
    inout wire DDR_cas_n,
    inout wire DDR_ck_n,
    inout wire DDR_ck_p,
    inout wire DDR_cke,
    inout wire DDR_cs_n,
    inout wire [3:0] DDR_dm,
    inout wire [31:0] DDR_dq,
    inout wire [3:0] DDR_dqs_n,
    inout wire [3:0] DDR_dqs_p,
    inout wire DDR_odt,
    inout wire DDR_ras_n,
    inout wire DDR_reset_n,
    inout wire DDR_we_n,
    inout wire FIXED_IO_ddr_vrn,
    inout wire FIXED_IO_ddr_vrp,
    inout wire [53:0] FIXED_IO_mio,
    inout wire FIXED_IO_ps_clk,
    inout wire FIXED_IO_ps_porb,
    inout wire FIXED_IO_ps_srstb
);
    wire [63:0] gpio_o, gpio_t, gpio_i;

    wire online, isolated;
    wire [7:0] isolate_cause;
    wire [31:0] vis_base, vis_bytes;
    wire [31:0] obs_ar0, obs_ar2, obs_r0, obs_r2, obs_aw, obs_w, obs_b;
    wire [31:0] obs_cycles, obs_wait;
    wire clk, rstn;
    wire irq;
    wire vis_req;
    wire [63:0] vis_epoch, vis_gen;
    wire [31:0]  s_axi_awaddr;
    wire [2:0]   s_axi_awprot;
    wire s_axi_awvalid;
    wire s_axi_awready;
    wire [31:0]  s_axi_wdata;
    wire [3:0]   s_axi_wstrb;
    wire s_axi_wvalid;
    wire s_axi_wready;
    wire [1:0]   s_axi_bresp;
    wire s_axi_bvalid;
    wire s_axi_bready;
    wire [31:0]  s_axi_araddr;
    wire [2:0]   s_axi_arprot;
    wire s_axi_arvalid;
    wire s_axi_arready;
    wire [31:0]  s_axi_rdata;
    wire [1:0]   s_axi_rresp;
    wire s_axi_rvalid;
    wire s_axi_rready;
    wire [5:0] m_hp0_arid;
    wire [31:0] m_hp0_araddr;
    wire [3:0] m_hp0_arlen;
    wire [2:0] m_hp0_arsize;
    wire [1:0] m_hp0_arburst;
    wire m_hp0_arvalid;
    wire m_hp0_arready;
    wire [5:0] m_hp0_rid;
    wire [63:0] m_hp0_rdata;
    wire [1:0] m_hp0_rresp;
    wire m_hp0_rlast, m_hp0_rvalid;
    wire m_hp0_rready;
    wire [5:0] m_hp2_arid;
    wire [31:0] m_hp2_araddr;
    wire [3:0] m_hp2_arlen;
    wire [2:0] m_hp2_arsize;
    wire [1:0] m_hp2_arburst;
    wire m_hp2_arvalid;
    wire m_hp2_arready;
    wire [5:0] m_hp2_rid;
    wire [63:0] m_hp2_rdata;
    wire [1:0] m_hp2_rresp;
    wire m_hp2_rlast, m_hp2_rvalid;
    wire m_hp2_rready;
    wire [5:0] m_hp0_awid;
    wire [31:0] m_hp0_awaddr;
    wire [3:0] m_hp0_awlen;
    wire [2:0] m_hp0_awsize;
    wire [1:0] m_hp0_awburst;
    wire m_hp0_awvalid;
    wire m_hp0_awready;
    wire [5:0] m_hp0_wid;
    wire [63:0] m_hp0_wdata;
    wire [7:0] m_hp0_wstrb;
    wire m_hp0_wlast, m_hp0_wvalid;
    wire m_hp0_wready;
    wire [5:0] m_hp0_bid;
    wire [1:0] m_hp0_bresp;
    wire m_hp0_bvalid;
    wire m_hp0_bready;

    // PS7 AFI status only. No path to arbitration, issue caps or grants.
    wire [2:0] hp0_racount, hp2_racount;
    wire [7:0] hp0_rcount, hp2_rcount, hp0_wcount, hp2_wcount;
    wire [5:0] hp0_wacount, hp2_wacount;
    wire [24:0] hp0_queues = {hp0_wcount,hp0_wacount,hp0_rcount,hp0_racount};
    wire [24:0] hp2_queues = {hp2_wcount,hp2_wacount,hp2_rcount,hp2_racount};

    mai_n3_plane board_plane (.*);

    j3_ps ps (
        .hp0_racount(hp0_racount), .hp0_rcount(hp0_rcount),
        .hp0_wacount(hp0_wacount), .hp0_wcount(hp0_wcount),
        .hp2_racount(hp2_racount), .hp2_rcount(hp2_rcount),
        .hp2_wacount(hp2_wacount), .hp2_wcount(hp2_wcount),
        .FCLK_CLK0(clk), .j3_resetn(rstn), .FCLK_RESET0_N(),
        .GPIO_I(gpio_i), .GPIO_O(gpio_o), .GPIO_T(gpio_t), .joint_irq(irq),
        .M_MAI_awaddr(s_axi_awaddr),
        .M_MAI_awprot(s_axi_awprot),
        .M_MAI_awvalid(s_axi_awvalid),
        .M_MAI_awready(s_axi_awready),
        .M_MAI_wdata(s_axi_wdata),
        .M_MAI_wstrb(s_axi_wstrb),
        .M_MAI_wvalid(s_axi_wvalid),
        .M_MAI_wready(s_axi_wready),
        .M_MAI_bresp(s_axi_bresp),
        .M_MAI_bvalid(s_axi_bvalid),
        .M_MAI_bready(s_axi_bready),
        .M_MAI_araddr(s_axi_araddr),
        .M_MAI_arprot(s_axi_arprot),
        .M_MAI_arvalid(s_axi_arvalid),
        .M_MAI_arready(s_axi_arready),
        .M_MAI_rdata(s_axi_rdata),
        .M_MAI_rresp(s_axi_rresp),
        .M_MAI_rvalid(s_axi_rvalid),
        .M_MAI_rready(s_axi_rready),
        .S_AXI_HP0_arid(m_hp0_arid),
        .S_AXI_HP0_araddr(m_hp0_araddr),
        .S_AXI_HP0_arlen(m_hp0_arlen),
        .S_AXI_HP0_arsize(m_hp0_arsize),
        .S_AXI_HP0_arburst(m_hp0_arburst),
        .S_AXI_HP0_arvalid(m_hp0_arvalid),
        .S_AXI_HP0_arready(m_hp0_arready),
        .S_AXI_HP0_rid(m_hp0_rid),
        .S_AXI_HP0_rdata(m_hp0_rdata),
        .S_AXI_HP0_rresp(m_hp0_rresp),
        .S_AXI_HP0_rlast(m_hp0_rlast),
        .S_AXI_HP0_rvalid(m_hp0_rvalid),
        .S_AXI_HP0_rready(m_hp0_rready),
        .S_AXI_HP2_arid(m_hp2_arid),
        .S_AXI_HP2_araddr(m_hp2_araddr),
        .S_AXI_HP2_arlen(m_hp2_arlen),
        .S_AXI_HP2_arsize(m_hp2_arsize),
        .S_AXI_HP2_arburst(m_hp2_arburst),
        .S_AXI_HP2_arvalid(m_hp2_arvalid),
        .S_AXI_HP2_arready(m_hp2_arready),
        .S_AXI_HP2_rid(m_hp2_rid),
        .S_AXI_HP2_rdata(m_hp2_rdata),
        .S_AXI_HP2_rresp(m_hp2_rresp),
        .S_AXI_HP2_rlast(m_hp2_rlast),
        .S_AXI_HP2_rvalid(m_hp2_rvalid),
        .S_AXI_HP2_rready(m_hp2_rready),
        .S_AXI_HP0_awid(m_hp0_awid),
        .S_AXI_HP0_awaddr(m_hp0_awaddr),
        .S_AXI_HP0_awlen(m_hp0_awlen),
        .S_AXI_HP0_awsize(m_hp0_awsize),
        .S_AXI_HP0_awburst(m_hp0_awburst),
        .S_AXI_HP0_awvalid(m_hp0_awvalid),
        .S_AXI_HP0_awready(m_hp0_awready),
        .S_AXI_HP0_wid(m_hp0_wid),
        .S_AXI_HP0_wdata(m_hp0_wdata),
        .S_AXI_HP0_wstrb(m_hp0_wstrb),
        .S_AXI_HP0_wlast(m_hp0_wlast),
        .S_AXI_HP0_wvalid(m_hp0_wvalid),
        .S_AXI_HP0_wready(m_hp0_wready),
        .S_AXI_HP0_bid(m_hp0_bid),
        .S_AXI_HP0_bresp(m_hp0_bresp),
        .S_AXI_HP0_bvalid(m_hp0_bvalid),
        .S_AXI_HP0_bready(m_hp0_bready),
        .S_AXI_HP0_arlock(2'b00), .S_AXI_HP0_arcache(4'b0),
        .S_AXI_HP0_arprot(3'b0), .S_AXI_HP0_arqos(4'b0),
        .S_AXI_HP0_awlock(2'b00), .S_AXI_HP0_awcache(4'b0),
        .S_AXI_HP0_awprot(3'b0), .S_AXI_HP0_awqos(4'b0),
        .S_AXI_HP2_arlock(2'b00), .S_AXI_HP2_arcache(4'b0),
        .S_AXI_HP2_arprot(3'b0), .S_AXI_HP2_arqos(4'b0),
        .S_AXI_HP2_awaddr(32'd0),
        .S_AXI_HP2_awburst(2'd1),
        .S_AXI_HP2_awcache(4'd0),
        .S_AXI_HP2_awid(6'd0),
        .S_AXI_HP2_awlen(4'd0),
        .S_AXI_HP2_awlock(2'd0),
        .S_AXI_HP2_awprot(3'd0),
        .S_AXI_HP2_awqos(4'd0),
        .S_AXI_HP2_awready(),
        .S_AXI_HP2_awsize(3'd3),
        .S_AXI_HP2_awvalid(1'd0),
        .S_AXI_HP2_bid(),
        .S_AXI_HP2_bready(1'd0),
        .S_AXI_HP2_bresp(),
        .S_AXI_HP2_bvalid(),
        .S_AXI_HP2_wdata(64'd0),
        .S_AXI_HP2_wid(6'd0),
        .S_AXI_HP2_wlast(1'd0),
        .S_AXI_HP2_wready(),
        .S_AXI_HP2_wstrb(8'd0),
        .S_AXI_HP2_wvalid(1'd0), .*
    );
endmodule
`default_nettype wire
