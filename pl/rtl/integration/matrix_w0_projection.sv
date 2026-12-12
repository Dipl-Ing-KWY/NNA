// Experimental fixed projection transport around the existing M8 vector/result ports.
module matrix_w0_projection #(
    parameter bit PREFETCH_B = 1'b0,
    parameter bit QUEUE_C = 1'b0,
    parameter bit DUAL_HP = 1'b0,
    parameter bit OVERLAP_A = 1'b0
) (
    input logic clk,rstn,start,cancel,ack,ffn3,input logic [31:0] a_base,b_base,
    input logic [63:0] generation,input logic [7:0] za,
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
    output logic vec_valid,input logic vec_ready,output logic [127:0] avec,bvec,
    output logic [11:0] vec_k,output logic m_tile,output logic [3:0] panel,
    output logic [63:0] active_generation,output logic [7:0] active_za,
    input logic tile_retire,output logic input_done,input_offline,
    input logic [31:0] c_base,result_tag,result_value,
    input logic result_valid,output logic result_ready,input logic [15:0] result_row,result_col,
    output logic c_cmd_valid,input logic c_cmd_ready,output logic [71:0] c_cmd,
    output logic wr_valid,input logic wr_ready,output logic [63:0] wr_data,
    output logic wr_last,output logic [7:0] wr_keep,
    input logic c_sts_valid,c_sts_keep,c_sts_last,input logic [7:0] c_sts,
    output logic c_sts_ready,done,offline
);
    wire writer_offline;
    // Do not open a new read range on the edge a private write fails.
    // Previously offered commands retain their existing handshake contract.
    wire write_reject=(PREFETCH_B || QUEUE_C || DUAL_HP) && c_sts_valid && c_sts_ready &&
                      (!c_sts_keep || !c_sts_last || c_sts!=8'h86);
    assign offline=input_offline || writer_offline;
    matrix_w0_projection_input #(.PREFETCH_B(PREFETCH_B),.EARLY_FAULT(PREFETCH_B || QUEUE_C || DUAL_HP),
        .DUAL_HP(DUAL_HP),.OVERLAP_A(OVERLAP_A)) input_path(.done(input_done),.offline(input_offline),
        .start(start && !offline),.ack(ack && done),.cancel(cancel || writer_offline || write_reject),.*);
    matrix_private_c_writer #(.QUEUE_C(QUEUE_C)) writer(.input_fault(input_offline),.offline(writer_offline),
        .cmd(c_cmd),.cmd_valid(c_cmd_valid),.cmd_ready(c_cmd_ready),
        .sts_valid(c_sts_valid),.sts_keep(c_sts_keep),.sts_last(c_sts_last),
        .sts(c_sts),.sts_ready(c_sts_ready),.*);
endmodule
