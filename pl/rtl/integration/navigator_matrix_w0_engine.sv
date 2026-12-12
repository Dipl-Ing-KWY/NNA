// Experimental compute island in the joint FCLK0 domain.
module navigator_matrix_w0_engine #(
    parameter bit PREFETCH_B = 1'b0,
    parameter bit QUEUE_C = 1'b0,
    parameter bit DUAL_HP = 1'b0,
    parameter bit OVERLAP_A = 1'b0,
    parameter bit W3_BOARD = 1'b0
) (
    input logic clk,rstn,mover_fault, output logic irq,
    input wire logic [31:0] s_axi_awaddr,
    input wire logic [2:0]  s_axi_awprot,
    input wire logic        s_axi_awvalid,
    output logic        s_axi_awready,
    input wire logic [31:0] s_axi_wdata,
    input wire logic [3:0]  s_axi_wstrb,
    input wire logic        s_axi_wvalid,
    output logic        s_axi_wready,
    output logic [1:0]  s_axi_bresp,
    output logic        s_axi_bvalid,
    input wire logic        s_axi_bready,
    input wire logic [31:0] s_axi_araddr,
    input wire logic [2:0]  s_axi_arprot,
    input wire logic        s_axi_arvalid,
    output logic        s_axi_arready,
    output logic [31:0] s_axi_rdata,
    output logic [1:0]  s_axi_rresp,
    output logic        s_axi_rvalid,
    input wire logic        s_axi_rready,
    // One lane by default. In the W3 build each read field packs {HP2,HP0}.
    output logic [DUAL_HP:0] cmd_valid,input logic [DUAL_HP:0] cmd_ready,
    output logic [72*(1+DUAL_HP)-1:0] cmd,
    input logic [DUAL_HP:0] rd_valid,rd_last,
    input logic [8*(1+DUAL_HP)-1:0] rd_keep,
    input logic [64*(1+DUAL_HP)-1:0] rd_data,
    output logic [DUAL_HP:0] rd_ready,
    input logic [DUAL_HP:0] sts_valid,sts_last,sts_keep,
    input logic [8*(1+DUAL_HP)-1:0] sts,
    output logic [DUAL_HP:0] sts_ready,
    output logic c_cmd_valid,input logic c_cmd_ready,output logic [71:0] c_cmd,
    output logic wr_valid,input logic wr_ready,output logic [63:0] wr_data,
    output logic wr_last,output logic [7:0] wr_keep,
    input logic c_sts_valid,c_sts_keep,c_sts_last,input logic [7:0] c_sts,output logic c_sts_ready
);
    wire ffn3,cancel,vec_valid,vec_ready,m_tile,tile_retire,result_valid,result_ready,compute_fault;
    wire [127:0] avec,bvec;
    wire [11:0] vec_k;
    wire [3:0] panel;
    wire [7:0] active_za;
    wire [31:0] result_tag,result_value;
    wire [31:0] tag={27'd0,panel,m_tile};
    wire [15:0] result_row,result_col;
    matrix_w0_mmio #(.PREFETCH_B(PREFETCH_B),.QUEUE_C(QUEUE_C),
        .DUAL_HP(DUAL_HP),.OVERLAP_A(OVERLAP_A),.W3_BOARD(W3_BOARD)) control(
        .m8_fault(compute_fault || mover_fault),.active_generation(),
        .input_done(),.input_offline(),.done(),.offline(),.*);
    compute_engine_top #(.M_ROWS(16),.N_COLS(16),.MAX_SLICE_K(4096),.MAX_TOTAL_K(4096),
        .DSP_MAPPING("yes"),.DSP_ROWS(12)) m8(
        .clk_compute(clk),.rst_compute(!rstn),.cancel(cancel),
        .tile_req_valid(vec_valid && vec_k==0),.tile_req_ready(),.tile_req_tag(tag),
        .tile_req_slice_id(16'd0),.tile_req_first_k(1'b1),.tile_req_last_k(1'b1),
        .tile_req_m_valid(16'd16),.tile_req_n_valid(16'd16),.tile_req_k_valid(ffn3?16'd640:16'd2432),
        .tile_req_k0(32'd0),.tile_req_batch(32'd0),.tile_req_m0({27'd0,m_tile,4'b0}),
        .tile_req_n0({24'd0,panel,4'b0}),.tile_req_arith_cfg(32'd0),
        .tile_req_a_signed(1'b0),.tile_req_b_signed(1'b1),.tile_req_za(active_za),.tile_req_zb(8'd0),
        .mac_valid(vec_valid),.mac_ready(vec_ready),.mac_tag(tag),
        .mac_slice_id(16'd0),.mac_q({4'd0,vec_k}),.mac_a(avec),.mac_b(bvec),
        .result_valid(result_valid),.result_ready(result_ready),.result_tag(result_tag),
        .result_row(result_row),.result_col(result_col),.result_value(result_value),.result_last(),
        .slice_rsp_valid(tile_retire),.slice_rsp_ready(1'b1),.slice_rsp_tag(),.slice_rsp_slice_id(),
        .slice_rsp_last_k(),.fault(compute_fault),.quiescent(),.accepted_count(),.committed_count());
endmodule
