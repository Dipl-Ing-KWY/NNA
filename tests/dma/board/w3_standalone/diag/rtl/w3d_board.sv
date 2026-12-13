// No external PL output. U18 is the independent 50 MHz reference input.
module w3d_board (
    input wire sys_clk,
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
    wire clk,ps_rstn,irq;
    wire [63:0] gpio_out;
    wire [31:0] request=gpio_out[31:0];
    wire [31:0] reply;
    wire refclk=sys_clk;
    (* ASYNC_REG="TRUE",SHREG_EXTRACT="NO" *) logic [7:0] reset_pipe=0;
    always_ff @(posedge clk) reset_pipe<={reset_pipe[6:0],ps_rstn};
    wire rstn=reset_pipe[7];
    wire [31:0] h0_araddr;
    wire [3:0] h0_arlen;
    wire h0_arready;
    wire h0_arvalid;
    wire [31:0] h0_awaddr;
    wire h0_awready;
    wire h0_awvalid;
    wire [5:0] h0_bid;
    wire h0_bready;
    wire [1:0] h0_bresp;
    wire h0_bvalid;
    wire [63:0] h0_rdata;
    wire [5:0] h0_rid;
    wire h0_rlast;
    wire h0_rready;
    wire [1:0] h0_rresp;
    wire h0_rvalid;
    wire [63:0] h0_wdata;
    wire h0_wlast;
    wire h0_wready;
    wire h0_wvalid;
    wire [31:0] h2_araddr;
    wire [3:0] h2_arlen;
    wire h2_arready;
    wire h2_arvalid;
    wire [63:0] h2_rdata;
    wire [5:0] h2_rid;
    wire h2_rlast;
    wire h2_rready;
    wire [1:0] h2_rresp;
    wire h2_rvalid;
    w3d_core core(.*);
    w3_ps ps(
        .GPIO_I({reply,32'd0}),.GPIO_O(gpio_out),.GPIO_T(),.joint_irq(irq),
        .FCLK_CLK0(clk),.FCLK_RESET0_N(ps_rstn),
        .S_AXI_HP0_araddr(h0_araddr),
        .S_AXI_HP0_arburst(2'd1),
        .S_AXI_HP0_arcache(4'd0),
        .S_AXI_HP0_arid(6'd0),
        .S_AXI_HP0_arlen(h0_arlen),
        .S_AXI_HP0_arlock(2'd0),
        .S_AXI_HP0_arprot(3'd0),
        .S_AXI_HP0_arqos(4'd0),
        .S_AXI_HP0_arready(h0_arready),
        .S_AXI_HP0_arsize(3'd3),
        .S_AXI_HP0_arvalid(h0_arvalid),
        .S_AXI_HP0_awaddr(h0_awaddr),
        .S_AXI_HP0_awburst(2'd1),
        .S_AXI_HP0_awcache(4'd0),
        .S_AXI_HP0_awid(6'd0),
        .S_AXI_HP0_awlen(4'd7),
        .S_AXI_HP0_awlock(2'd0),
        .S_AXI_HP0_awprot(3'd0),
        .S_AXI_HP0_awqos(4'd0),
        .S_AXI_HP0_awready(h0_awready),
        .S_AXI_HP0_awsize(3'd3),
        .S_AXI_HP0_awvalid(h0_awvalid),
        .S_AXI_HP0_bid(h0_bid),
        .S_AXI_HP0_bready(h0_bready),
        .S_AXI_HP0_bresp(h0_bresp),
        .S_AXI_HP0_bvalid(h0_bvalid),
        .S_AXI_HP0_rdata(h0_rdata),
        .S_AXI_HP0_rid(h0_rid),
        .S_AXI_HP0_rlast(h0_rlast),
        .S_AXI_HP0_rready(h0_rready),
        .S_AXI_HP0_rresp(h0_rresp),
        .S_AXI_HP0_rvalid(h0_rvalid),
        .S_AXI_HP0_wdata(h0_wdata),
        .S_AXI_HP0_wid(6'd0),
        .S_AXI_HP0_wlast(h0_wlast),
        .S_AXI_HP0_wready(h0_wready),
        .S_AXI_HP0_wstrb(8'd255),
        .S_AXI_HP0_wvalid(h0_wvalid),
        .S_AXI_HP2_araddr(h2_araddr),
        .S_AXI_HP2_arburst(2'd1),
        .S_AXI_HP2_arcache(4'd0),
        .S_AXI_HP2_arid(6'd0),
        .S_AXI_HP2_arlen(h2_arlen),
        .S_AXI_HP2_arlock(2'd0),
        .S_AXI_HP2_arprot(3'd0),
        .S_AXI_HP2_arqos(4'd0),
        .S_AXI_HP2_arready(h2_arready),
        .S_AXI_HP2_arsize(3'd3),
        .S_AXI_HP2_arvalid(h2_arvalid),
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
        .S_AXI_HP2_rdata(h2_rdata),
        .S_AXI_HP2_rid(h2_rid),
        .S_AXI_HP2_rlast(h2_rlast),
        .S_AXI_HP2_rready(h2_rready),
        .S_AXI_HP2_rresp(h2_rresp),
        .S_AXI_HP2_rvalid(h2_rvalid),
        .S_AXI_HP2_wdata(64'd0),
        .S_AXI_HP2_wid(6'd0),
        .S_AXI_HP2_wlast(1'd0),
        .S_AXI_HP2_wready(),
        .S_AXI_HP2_wstrb(8'd0),
        .S_AXI_HP2_wvalid(1'd0),.*);
endmodule
