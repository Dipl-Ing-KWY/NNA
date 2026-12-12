// Fixed OUT/FFN3 private C transport. QUEUE_C keeps the legacy cycle contract
// by default and optionally overlaps collection with one-outstanding row writes.
module matrix_private_c_writer #(
    parameter bit QUEUE_C = 1'b0
) (
    input logic clk,rstn,start,cancel,ack,input_done,input_fault,
    input logic [63:0] generation,
    input logic [31:0] c_base,
    input logic result_valid, output logic result_ready,
    input logic [31:0] result_tag,result_value,
    input logic [15:0] result_row,result_col,
    output logic cmd_valid,input logic cmd_ready,output logic [71:0] cmd,
    output logic wr_valid,input logic wr_ready,output logic [63:0] wr_data,
    output logic wr_last,output logic [7:0] wr_keep,
    input logic sts_valid,sts_keep,sts_last,input logic [7:0] sts,
    output logic sts_ready,done,offline
);
    generate if (QUEUE_C) begin : g_queue
        matrix_private_c_writer_queued impl(.*);
    end else begin : g_legacy
        matrix_private_c_writer_legacy impl(.*);
    end endgenerate
endmodule

module matrix_private_c_writer_legacy(
    input logic clk,rstn,start,cancel,ack,input_done,input_fault,
    input logic [63:0] generation,
    input logic [31:0] c_base,
    input logic result_valid, output logic result_ready,
    input logic [31:0] result_tag,result_value,
    input logic [15:0] result_row,result_col,
    output logic cmd_valid,input logic cmd_ready,output logic [71:0] cmd,
    output logic wr_valid,input logic wr_ready,output logic [63:0] wr_data,
    output logic wr_last,output logic [7:0] wr_keep,
    input logic sts_valid,sts_keep,sts_last,input logic [7:0] sts,
    output logic sts_ready,done,offline);
    typedef enum logic [2:0] {IDLE,COLLECT,COMMAND,DATA,STATUS,JOIN_INPUT,COMPLETE} state_t;
    state_t state;
    logic [63:0] owner;
    logic [31:0] base_q,row_buf[16];
    logic [4:0] tile;
    logic [3:0] row_idx,col_idx,beat,end_beat;
    logic [31:0] addr;
    wire [31:0] row_addr=base_q+((tile[0]*16+row_idx)*192+tile[4:1]*16)*4;
    wire [12:0] page_left=13'd4096-{1'b0,row_addr[11:0]};
    wire abort_job=cancel || input_fault || generation!=owner;
    assign result_ready=state==COLLECT && !offline && !abort_job;
    assign cmd_valid=state==COMMAND;
    assign cmd={4'd0,4'h6,addr,9'h081,16'd0,(end_beat-beat+4'd1),3'd0};
    assign wr_valid=state==DATA;
    assign wr_last=beat==end_beat;
    assign wr_keep=8'hff;
    assign wr_data={row_buf[{beat[2:0],1'b1}],row_buf[{beat[2:0],1'b0}]};
    assign sts_ready=state==STATUS;
    assign done=state==COMPLETE && !offline && !abort_job;
    always_ff @(posedge clk) begin
        if(!rstn) begin state<=IDLE;offline<=0;owner<=0; end
        else if(offline || (state!=IDLE && abort_job)) begin
            offline<=1;
            if ((cmd_valid && cmd_ready) || (wr_valid && wr_ready) ||
                (!cmd_valid && !wr_valid)) state<=IDLE;
        end else case(state)
            IDLE: if(start) begin
                if(cancel || input_fault || c_base[2:0]!=0 || c_base>32'hffffa000)
                    offline<=1;
                else begin owner<=generation;base_q<=c_base;tile<=0;row_idx<=0;col_idx<=0;state<=COLLECT;end
            end
            COLLECT: if(result_valid && result_ready) begin
                if(result_tag!=tile || result_row!=row_idx || result_col!=col_idx) offline<=1;
                else begin
                    row_buf[col_idx]<=result_value;col_idx<=col_idx+1'b1;
                    if(col_idx==15) begin
                        addr<=row_addr;beat<=0;
                        end_beat<=page_left<64 ? (page_left>>3)-1 : 7;
                        state<=COMMAND;
                    end
                end
            end
            COMMAND: if(cmd_ready) state<=DATA;
            DATA: if(wr_ready) begin
                if(wr_last) state<=STATUS;
                else beat<=beat+1'b1;
            end
            STATUS: if(sts_valid) begin
                if(!sts_keep || !sts_last || sts!=8'h86) offline<=1;
                else if(end_beat!=7) begin
                    beat<=end_beat+1'b1;addr<=row_addr+((32'd1+end_beat)<<3);
                    end_beat<=7;state<=COMMAND;
                end else begin
                    row_idx<=row_idx+1'b1;
                    if(row_idx==15) tile<=tile+1'b1;
                    state<=row_idx==15 && tile==23 ? JOIN_INPUT : COLLECT;
                end
            end
            JOIN_INPUT: if(input_done) state<=COMPLETE;
            COMPLETE: if(ack) state<=IDLE;
            default: offline<=1;
        endcase
    end
endmodule

module matrix_private_c_writer_queued(
    input logic clk,rstn,start,cancel,ack,input_done,input_fault,
    input logic [63:0] generation,
    input logic [31:0] c_base,
    input logic result_valid, output logic result_ready,
    input logic [31:0] result_tag,result_value,
    input logic [15:0] result_row,result_col,
    output logic cmd_valid,input logic cmd_ready,output logic [71:0] cmd,
    output logic wr_valid,input logic wr_ready,output logic [63:0] wr_data,
    output logic wr_last,output logic [7:0] wr_keep,
    input logic sts_valid,sts_keep,sts_last,input logic [7:0] sts,
    output logic sts_ready,done,offline
);
    typedef enum logic [2:0] {IDLE,W_IDLE,W_COMMAND,W_DATA,W_STATUS,W_COMPLETE,W_ABORT} state_t;
    state_t state;
    logic [63:0] owner;
    logic [31:0] base_q;
    logic [31:0] row_mem[0:1][0:15];
    logic [4:0] row_tile[0:1];
    logic [3:0] row_number[0:1];
    logic head_q,tail_q;
    logic [1:0] count_q;
    logic [4:0] expected_tile_q;
    logic [3:0] expected_row_q,expected_col_q;
    logic all_results_q,input_done_q;
    logic [31:0] addr_q;
    logic [3:0] beat_q,end_beat_q;

    wire abort_job=cancel || input_fault || generation!=owner;
    wire [31:0] write_row_addr=base_q+
        ((row_tile[head_q][0]*16+row_number[head_q])*192+row_tile[head_q][4:1]*16)*4;
    wire [12:0] page_left=13'd4096-{1'b0,write_row_addr[11:0]};
    wire status_fire=state==W_STATUS && sts_valid;
    wire status_good=status_fire && sts_keep && sts_last && sts==8'h86;
    wire row_pop=status_good && end_beat_q==7;
    wire scalar_fire=result_valid && result_ready;
    wire row_push=scalar_fire && result_col==15 &&
        result_tag==expected_tile_q && result_row==expected_row_q &&
        result_col==expected_col_q;
    wire bad_scalar=scalar_fire &&
        (result_tag!=expected_tile_q || result_row!=expected_row_q ||
         result_col!=expected_col_q);
    wire can_collect=(count_q<2) || row_pop;

    assign result_ready=(state!=IDLE && state!=W_COMPLETE && state!=W_ABORT) &&
        !offline && !abort_job && !all_results_q && can_collect;
    assign cmd_valid=state==W_COMMAND;
    assign cmd={4'd0,4'h6,addr_q,9'h081,16'd0,(end_beat_q-beat_q+4'd1),3'd0};
    assign wr_valid=state==W_DATA;
    assign wr_last=beat_q==end_beat_q;
    assign wr_keep=8'hff;
    assign wr_data={row_mem[head_q][{beat_q[2:0],1'b1}],row_mem[head_q][{beat_q[2:0],1'b0}]};
    assign sts_ready=state==W_STATUS;
    assign done=state==W_COMPLETE && !offline && !abort_job;

    always_ff @(posedge clk) begin
        if(!rstn) begin
            state<=IDLE;offline<=0;owner<=0;base_q<=0;head_q<=0;tail_q<=0;count_q<=0;
            expected_tile_q<=0;expected_row_q<=0;expected_col_q<=0;
            all_results_q<=0;input_done_q<=0;addr_q<=0;beat_q<=0;end_beat_q<=0;
            row_tile[0]<=0;row_tile[1]<=0;row_number[0]<=0;row_number[1]<=0;
        end else if(ack && state==W_COMPLETE && !offline && !cancel &&
                    !input_fault && generation==owner) begin
            state<=IDLE;offline<=0;owner<=0;head_q<=0;tail_q<=0;count_q<=0;
            expected_tile_q<=0;expected_row_q<=0;expected_col_q<=0;
            all_results_q<=0;input_done_q<=0;
        end else begin
            if(input_done && state!=IDLE) input_done_q<=1;
            if(row_push) begin
                row_tile[tail_q]<=expected_tile_q;
                row_number[tail_q]<=expected_row_q;
                expected_col_q<=0;
                if(expected_row_q==15) begin
                    expected_row_q<=0;
                    if(expected_tile_q==23) all_results_q<=1;
                    else begin expected_tile_q<=expected_tile_q+1'b1;expected_row_q<=0;end
                end else expected_row_q<=expected_row_q+1'b1;
            end else if(scalar_fire && !bad_scalar) begin
                expected_col_q<=expected_col_q+1'b1;
            end
            if(scalar_fire && !bad_scalar)
                row_mem[tail_q][result_col[3:0]]<=result_value;

            case({row_push,row_pop})
                2'b10: count_q<=count_q+1'b1;
                2'b01: count_q<=count_q-1'b1;
                default: count_q<=count_q;
            endcase
            if(row_push) tail_q<=~tail_q;
            if(row_pop) head_q<=~head_q;

            if(bad_scalar || offline || (state!=IDLE && abort_job)) begin
                offline<=1;
                if(state==W_COMMAND) begin
                    if(cmd_ready) state<=W_ABORT;
                end else if(state==W_DATA) begin
                    if(wr_ready) state<=W_ABORT;
                end else if(state==W_STATUS) begin
                    if(sts_valid) state<=W_ABORT;
                end else state<=W_ABORT;
            end else case(state)
                IDLE: if(start) begin
                    if(cancel || input_fault || c_base[2:0]!=0 || c_base>32'hffffa000 || generation==0)
                        offline<=1;
                    else begin
                        owner<=generation;base_q<=c_base;head_q<=0;tail_q<=0;count_q<=0;
                        expected_tile_q<=0;expected_row_q<=0;expected_col_q<=0;
                        all_results_q<=0;input_done_q<=0;state<=W_IDLE;
                    end
                end
                W_IDLE: if(count_q!=0) begin
                    addr_q<=write_row_addr;beat_q<=0;
                    end_beat_q<=page_left<64 ? (page_left>>3)-1 : 7;
                    state<=W_COMMAND;
                end else if(all_results_q && input_done_q) state<=W_COMPLETE;
                W_COMMAND: if(cmd_ready) state<=W_DATA;
                W_DATA: if(wr_ready) begin
                    if(wr_last) state<=W_STATUS;
                    else beat_q<=beat_q+1'b1;
                end
                W_STATUS: if(sts_valid) begin
                    if(!sts_keep || !sts_last || sts!=8'h86) begin offline<=1;state<=W_ABORT;end
                    else if(end_beat_q!=7) begin
                        beat_q<=end_beat_q+1'b1;addr_q<=write_row_addr+((32'd1+end_beat_q)<<3);
                        end_beat_q<=7;state<=W_COMMAND;
                    end else state<=W_IDLE;
                end
                W_COMPLETE: begin end
                W_ABORT: begin end
                default: begin offline<=1;state<=W_ABORT;end
            endcase
        end
    end
endmodule
