// Independent experimental AXI-Lite slave. Decode the full GP address; no high-address aliases.
module matrix_w0_mmio #(
    parameter bit PREFETCH_B = 1'b0,
    parameter bit QUEUE_C = 1'b0
) (
    input logic clk,rstn, input logic m8_fault, output logic irq,
    output logic ffn3, output logic cancel,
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
    output logic cmd_valid,input logic cmd_ready,output logic [71:0] cmd,
    input logic rd_valid,rd_last,input logic [7:0] rd_keep,input logic [63:0] rd_data,
    output logic rd_ready,input logic sts_valid,sts_last,sts_keep,input logic [7:0] sts,
    output logic sts_ready,vec_valid,input logic vec_ready,output logic [127:0] avec,bvec,
    output logic [11:0] vec_k,output logic m_tile,output logic [3:0] panel,
    output logic [63:0] active_generation,output logic [7:0] active_za,
    input logic tile_retire,output logic input_done,input_offline,
    input logic [31:0] result_tag,result_value,
    input logic result_valid,output logic result_ready,input logic [15:0] result_row,result_col,
    output logic c_cmd_valid,input logic c_cmd_ready,output logic [71:0] c_cmd,
    output logic wr_valid,input logic wr_ready,output logic [63:0] wr_data,
    output logic wr_last,output logic [7:0] wr_keep,
    input logic c_sts_valid,c_sts_keep,c_sts_last,input logic [7:0] c_sts,
    output logic c_sts_ready,done,offline
);
    localparam logic [1:0] READY=0,BUSY=1,COMPLETE=2,ISOLATED=3;
    logic [1:0] state;
    logic [2:0] error_code;
    logic [31:0] node,za_word,a_base,b_base,c_base;
    logic [63:0] generation,last_gen;
    wire [7:0] za=za_word[7:0];
    assign ffn3=node==2;
    wire [32:0] a_end={1'b0,a_base}+(ffn3 ? 33'd20480 : 33'd77824);
    wire [32:0] b_end={1'b0,b_base}+(ffn3 ? 33'd122880 : 33'd466944);
    wire [32:0] c_end={1'b0,c_base}+33'd24576;
    wire descriptor_ok=(node==1 || node==2) && generation>last_gen && za_word<=255 &&
        (a_base[2:0]|b_base[2:0]|c_base[2:0])==0 &&
        a_end<=33'h100000000 && b_end<=33'h100000000 && c_end<=33'h100000000 &&
        (a_end<=b_base || b_end<=a_base) && (a_end<=c_base || c_end<=a_base) &&
        (b_end<=c_base || c_end<=b_base);
    wire wr_commit,rd_capture;
    wire [31:0] aw_latched,ar_sample,reg_wdata;
    wire [31:0] wr_addr=aw_latched-32'h43c40000;
    wire [31:0] rd_addr=ar_sample-32'h43c40000;
    wire [3:0] wr_strb;
    logic [31:0] reg_rdata;
    logic [1:0] rd_resp;
    wire ctrl=wr_addr==16 && wr_strb==15;
    wire shadow_write=state==READY && wr_strb==15 && wr_addr>=28 &&
                      wr_addr<=52 && wr_addr[1:0]==0;
    wire attempt=wr_commit && ctrl && reg_wdata==1 && state==READY;
    wire start=attempt && descriptor_ok;
    wire abort_req=wr_commit && ctrl && reg_wdata==2 && state==BUSY;
    wire ack=wr_commit && ctrl && reg_wdata==4 && state==COMPLETE;
    wire clear_irq=wr_commit && ctrl && reg_wdata==4 && state==ISOLATED;
    wire [1:0] wr_resp=(shadow_write || start || abort_req || ack || clear_irq) ? 0 : 2;
    axil_frontend bus(.wr_addr(aw_latched),.rd_addr(ar_sample),.wr_data(reg_wdata),.rd_data(reg_rdata),.clk_compute(clk),.rst_compute(!rstn),.*);

    wire rd_status=sts_valid && sts_ready;
    wire wr_status=c_sts_valid && c_sts_ready;
    wire bad_status=(rd_status && (!sts_last || !sts_keep || sts!=8'h85)) ||
                    (wr_status && (!c_sts_last || !c_sts_keep || c_sts!=8'h86));
    assign cancel=abort_req || m8_fault || state==ISOLATED || (state==BUSY && error_code!=0);
    matrix_w0_projection #(.PREFETCH_B(PREFETCH_B),.QUEUE_C(QUEUE_C)) path(.*);

    logic [31:0] count[10];
    // Capture the accepted beat before the 32-bit saturating accumulator.
    logic [3:0] rd_step,wr_step;
    logic flushing,snapshot_ready;
    wire sampling=state==BUSY && !flushing && !snapshot_ready;
    wire rd_issue=cmd_valid && cmd_ready,wr_issue=c_cmd_valid && c_cmd_ready;
    function automatic [31:0] advance(input [31:0] v,input [3:0] step);
        logic [32:0] sum;
        sum={1'b0,v}+step;
        advance=sum[32] ? 32'hffffffff : sum[31:0];
    endfunction
    always_comb begin
        reg_rdata=0;rd_resp=0;
        case(rd_addr)
        0: reg_rdata=32'h4d4a5631;
        4: reg_rdata=32'hf6060002;
        8: reg_rdata=32'hf6064001;
        12: reg_rdata=1;
        20: reg_rdata=state;
        24: reg_rdata=error_code;
        28: reg_rdata=node;
        32: reg_rdata=generation[31:0];
        36: reg_rdata=generation[63:32];
        40: reg_rdata=a_base;
        44: reg_rdata=b_base;
        48: reg_rdata=c_base;
        52: reg_rdata=za_word;
        96: reg_rdata={16'h0001,15'b0,irq};
        default: if(rd_addr>=56 && rd_addr<=92 && rd_addr[1:0]==0)
            reg_rdata=count[(rd_addr-56)>>2];
            else rd_resp=2;
        endcase
    end
    always_ff @(posedge clk) begin
        if(!rstn) begin
            state<=READY;irq<=0;error_code<=0;last_gen<=0;
            rd_step<=0;wr_step<=0;flushing<=0;snapshot_ready<=0;
            node<=0;generation<=0;a_base<=0;b_base<=0;c_base<=0;za_word<=0;
            for(integer i=0;i<10;i++) count[i]<=0;
        end else begin
            if(wr_commit && shadow_write) case(wr_addr)
                28: node<=reg_wdata;
                32: generation[31:0]<=reg_wdata;
                36: generation[63:32]<=reg_wdata;
                40: a_base<=reg_wdata;
                44: b_base<=reg_wdata;
                48: c_base<=reg_wdata;
                52: za_word<=reg_wdata;
                default: ;
            endcase
            if(attempt) begin
                if(descriptor_ok) begin
                    state<=BUSY;last_gen<=generation;
                    for(integer i=0;i<10;i++) count[i]<=0;
                end else begin state<=ISOLATED;irq<=1;error_code<=1;end
            end else if(state==BUSY) begin
                if(sampling) begin
                    count[0]<=advance(count[0],rd_issue);count[1]<=advance(count[1],wr_issue);
                    if(rd_issue!=rd_status) count[4]<=rd_issue;
                    if(wr_issue!=wr_status) count[5]<=wr_issue;
                    count[6]<=advance(count[6],vec_valid && vec_ready);
                    count[7]<=advance(count[7],1);
                    count[8]<=advance(count[8],rd_valid && !rd_ready);
                    count[9]<=advance(count[9],wr_valid && !wr_ready);
                    rd_step<=rd_valid && rd_ready ? 4'($countones(rd_keep)) : 0;
                    wr_step<=wr_valid && wr_ready ? 4'($countones(wr_keep)) : 0;
                end else begin
                    rd_step<=0;wr_step<=0;
                end
                count[2]<=advance(count[2],rd_step);
                count[3]<=advance(count[3],wr_step);
                if(!error_code && (abort_req || bad_status || offline || m8_fault)) begin
                    error_code<=abort_req ? 4 : bad_status ? 2 : 3;
                    if(sampling) flushing<=1;
                end
                if(sampling && done) flushing<=1;
                if(flushing) begin
                    flushing<=0;snapshot_ready<=1;
                end
                if(snapshot_ready) begin
                    snapshot_ready<=0;irq<=1;
                    if(!error_code && !abort_req && !bad_status && !offline && !m8_fault &&
                       active_generation==last_gen && count[2]==(ffn3 ? 143360 : 544768) &&
                       count[3]==24576 && count[4]==0 && count[5]==0) state<=COMPLETE;
                    else begin
                        state<=ISOLATED;
                        if(!error_code && !abort_req && !bad_status && !offline && !m8_fault) error_code<=3;
                    end
                end
            end else if(ack) begin state<=READY;irq<=0;end
            else if(clear_irq) irq<=0;
        end
    end
endmodule
