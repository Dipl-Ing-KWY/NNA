// Projection input side only. The job owner also waits for private C write retirement.
module matrix_w0_projection_input #(
    parameter bit PREFETCH_B = 1'b0,
    parameter bit EARLY_FAULT = PREFETCH_B
) (
    input logic clk,rstn,start,cancel,ack,ffn3,input logic [31:0] a_base,b_base,
    input logic [63:0] generation,input logic [7:0] za,
    output logic cmd_valid,input logic cmd_ready,output logic [71:0] cmd,
    input logic rd_valid,rd_last,input logic [7:0] rd_keep,input logic [63:0] rd_data,
    output logic rd_ready,input logic sts_valid,sts_last,sts_keep,input logic [7:0] sts,
    output logic sts_ready,vec_valid,input logic vec_ready,output logic [127:0] avec,bvec,
    output logic [11:0] vec_k,output logic m_tile,output logic [3:0] panel,
    output logic [63:0] active_generation,output logic [7:0] active_za,
    input logic tile_retire,output logic done,offline
);
    wire req_valid,req_ready,is_b,committed,read_fault,payload_valid,payload_ready;
    wire [31:0] base_addr,byte_count;
    wire [63:0] payload;
    wire reject_now, loader_offline, loader_valid;
    wire reject_edge=EARLY_FAULT && reject_now;
    assign offline=loader_offline || reject_edge;
    assign vec_valid=loader_valid && !reject_edge;
    matrix_w0_panel_read reader(.offline(read_fault),.*);
    matrix_raw_loader #(.PREFETCH_B(PREFETCH_B)) loader(
        .offline(loader_offline),.vec_valid(loader_valid),.vec_ready(vec_ready && !reject_edge),.*);
endmodule
