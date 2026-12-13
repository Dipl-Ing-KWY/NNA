// Diagnostic W3 engine and native PS7 ports. The same module runs in the DDR testbench.
module w3d_core #(parameter integer REF_WINDOW=5000000) (
    input wire clk,rstn,refclk, input wire [31:0] request,
    output wire [31:0] reply,output wire irq,
    output wire [31:0] h0_araddr,
    output wire [3:0] h0_arlen,
    input wire h0_arready,
    output wire h0_arvalid,
    output wire [31:0] h0_awaddr,
    input wire h0_awready,
    output wire h0_awvalid,
    input wire [5:0] h0_bid,
    output wire h0_bready,
    input wire [1:0] h0_bresp,
    input wire h0_bvalid,
    input wire [63:0] h0_rdata,
    input wire [5:0] h0_rid,
    input wire h0_rlast,
    output wire h0_rready,
    input wire [1:0] h0_rresp,
    input wire h0_rvalid,
    output wire [63:0] h0_wdata,
    output wire h0_wlast,
    input wire h0_wready,
    output wire h0_wvalid,
    output wire [31:0] h2_araddr,
    output wire [3:0] h2_arlen,
    input wire h2_arready,
    output wire h2_arvalid,
    input wire [63:0] h2_rdata,
    input wire [5:0] h2_rid,
    input wire h2_rlast,
    output wire h2_rready,
    input wire [1:0] h2_rresp,
    input wire h2_rvalid
);
    wire active,clear,ffn3,halt;
    wire [2:0] fault,idle;
    wire [31:0] beats0,beats2,beatsw,bursts0,bursts2,burstsw,cmds0,cmds2,cmdsw;
    wire [31:0] s_axi_awaddr,s_axi_wdata,s_axi_araddr,s_axi_rdata;
    wire s_axi_awvalid,s_axi_wvalid,s_axi_bready,s_axi_arvalid,s_axi_rready;
    wire s_axi_awready,s_axi_wready,s_axi_bvalid,s_axi_arready,s_axi_rvalid;
    wire [1:0] s_axi_bresp,s_axi_rresp;
    wire [1:0] cmd_valid,cmd_ready,rd_valid,rd_last,rd_ready,sts_valid,sts_ready;
    wire [143:0] cmd;
    wire [127:0] rd_data;
    wire [15:0] sts;
    wire c_cmd_valid,c_cmd_ready,wr_valid,wr_ready,wr_last,c_sts_valid,c_sts_ready;
    wire [71:0] c_cmd;
    wire [63:0] wr_data;
    wire [7:0] wr_keep,c_sts;
    w3d_ctl #(.REF_WINDOW(REF_WINDOW)) ctl(.*);
    navigator_matrix_w0_engine #(.PREFETCH_B(1),.QUEUE_C(1),.DUAL_HP(1),
        .OVERLAP_A(1),.W3_BOARD(1)) dut(
        .mover_fault(halt || (|fault)), .rd_keep(16'hffff),.sts_last(2'b11),
        .sts_keep(2'b11),.c_sts_last(1'b1),.c_sts_keep(1'b1),
        .s_axi_awprot(3'b0),.s_axi_arprot(3'b0),.s_axi_wstrb(4'hf),.*);
    w3d_read #(.LANE(0)) read_hp0(
        .cmd(cmd[0+:72]),.cmd_valid(cmd_valid[0]),.cmd_ready(cmd_ready[0]),
        .rd_data(rd_data[0+:64]),.rd_valid(rd_valid[0]),.rd_last(rd_last[0]),.rd_ready(rd_ready[0]),
        .sts(sts[0+:8]),.sts_valid(sts_valid[0]),.sts_ready(sts_ready[0]),
        .idle(idle[0]),.fault(fault[0]),.beats(beats0),.bursts(bursts0),.commands(cmds0),
        .araddr(h0_araddr),
        .arlen(h0_arlen),
        .arvalid(h0_arvalid),
        .arready(h0_arready),
        .rdata(h0_rdata),
        .rvalid(h0_rvalid),
        .rlast(h0_rlast),
        .rresp(h0_rresp),
        .rid(h0_rid),
        .rready(h0_rready),.*);
    w3d_read #(.LANE(1)) read_hp2(
        .cmd(cmd[72+:72]),.cmd_valid(cmd_valid[1]),.cmd_ready(cmd_ready[1]),
        .rd_data(rd_data[64+:64]),.rd_valid(rd_valid[1]),.rd_last(rd_last[1]),.rd_ready(rd_ready[1]),
        .sts(sts[8+:8]),.sts_valid(sts_valid[1]),.sts_ready(sts_ready[1]),
        .idle(idle[1]),.fault(fault[1]),.beats(beats2),.bursts(bursts2),.commands(cmds2),
        .araddr(h2_araddr),
        .arlen(h2_arlen),
        .arvalid(h2_arvalid),
        .arready(h2_arready),
        .rdata(h2_rdata),
        .rvalid(h2_rvalid),
        .rlast(h2_rlast),
        .rresp(h2_rresp),
        .rid(h2_rid),
        .rready(h2_rready),.*);
    w3d_write write_hp0(
        .cmd(c_cmd),.cmd_valid(c_cmd_valid),.cmd_ready(c_cmd_ready),
        .sts(c_sts),.sts_valid(c_sts_valid),.sts_ready(c_sts_ready),
        .idle(idle[2]),.fault(fault[2]),.beats(beatsw),.bursts(burstsw),.commands(cmdsw),
        .awaddr(h0_awaddr),
        .awvalid(h0_awvalid),
        .awready(h0_awready),
        .wdata(h0_wdata),
        .wvalid(h0_wvalid),
        .wlast(h0_wlast),
        .wready(h0_wready),
        .bvalid(h0_bvalid),
        .bid(h0_bid),
        .bresp(h0_bresp),
        .bready(h0_bready),.*);
endmodule
