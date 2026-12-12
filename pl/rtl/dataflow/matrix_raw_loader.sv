// M7 W0 raw loader. PREFETCH_B=0 preserves the original one-bank schedule.
module matrix_raw_loader #(
    parameter bit PREFETCH_B = 1'b0
) (
    input logic clk,rstn,start,cancel,ack,ffn3, input logic [31:0] a_base,b_base,
    input logic [63:0] generation,input logic [7:0] za,
    output logic req_valid,input logic req_ready,output logic [31:0] base_addr,byte_count,
    output logic is_b,output logic [3:0] panel,output logic [63:0] active_generation,
    input logic committed,read_fault,payload_valid,input logic [63:0] payload,
    output logic payload_ready,vec_valid,input logic vec_ready,
    output logic [127:0] avec,bvec,output logic [11:0] vec_k,
    output logic m_tile,output logic [7:0] active_za,
    input logic tile_retire,output logic done,offline
);
    generate if (PREFETCH_B) begin : prefetched
        matrix_raw_loader_prefetch impl(.*);
    end else begin : legacy
        matrix_raw_loader_legacy impl(.*);
    end endgenerate
endmodule

module matrix_raw_loader_legacy(
    input logic clk,rstn,start,cancel,ack,ffn3, input logic [31:0] a_base,b_base,
    input logic [63:0] generation,input logic [7:0] za,
    output logic req_valid,input logic req_ready,output logic [31:0] base_addr,byte_count,
    output logic is_b,output logic [3:0] panel,output logic [63:0] active_generation,
    input logic committed,read_fault,payload_valid,input logic [63:0] payload,
    output logic payload_ready,vec_valid,input logic vec_ready,
    output logic [127:0] avec,bvec,output logic [11:0] vec_k,
    output logic m_tile,output logic [7:0] active_za,
    input logic tile_retire,output logic done,offline
);
    typedef enum logic [2:0] {IDLE,REQUEST,LOAD,FEED,RETIRE,COMPLETE,STOP} state_t;
    state_t state;
    logic [31:0] a_addr,b_addr;
    logic [11:0] depth,issued;
    logic [13:0] words;
    logic [4:0] row_num;
    logic [8:0] row_word;
    logic valid_q;
    logic [1023:0] rows;
    wire [9:0] stride={1'b0,depth[11:3]};
    wire [9:0] write_word=row_word+(row_num[4] ? stride : 0);
    wire [9:0] read_word={1'b0,issued[11:3]}+(m_tile ? stride : 10'd0);
    assign req_valid=state==REQUEST && !cancel && !read_fault;
    assign base_addr=is_b ? b_addr : a_addr;
    assign byte_count=is_b ? {16'd0,depth,4'b0} : {15'd0,depth,5'b0};
    assign payload_ready=state==LOAD && words<byte_count[16:3] && !cancel && !read_fault;
    wire load_beat=payload_valid && payload_ready;
    assign vec_valid=state==FEED && valid_q && !cancel && !read_fault;
    wire issue=state==FEED && issued<depth && (!valid_q || vec_ready) && !cancel && !read_fault;
    m7_a_panel_cache #(.PANEL_WORDS(608)) cache(
        .clk(clk),.wr_en(load_beat&&!is_b),.wr_row(row_num[3:0]),.wr_addr(write_word),
        .wr_data(payload),.rd_en(issue),.rd_addr(read_word),.rd_rows(rows));
    for(genvar i=0;i<16;i++)
        assign avec[i*8+:8]=rows[i*64+vec_k[2:0]*8+:8];
    for(genvar half=0;half<2;half++) begin: weight_bank
        (* ram_style="block" *) logic [63:0] ram[0:2431];
        always_ff @(posedge clk) begin
            if(load_beat && is_b && words[0]==half) ram[words[12:1]]<=payload;
            if(issue) bvec[half*64+:64]<=ram[issued];
        end
    end
    assign done=state==COMPLETE && !cancel && !read_fault;
    assign offline=state==STOP || read_fault;
    wire [32:0] a_end={1'b0,a_base}+(ffn3 ? 20480 : 77824);
    wire [32:0] b_end={1'b0,b_base}+(ffn3 ? 122880 : 466944);
    always_ff @(posedge clk) begin
        if(!rstn) begin state<=IDLE;valid_q<=0; end
        else if(read_fault || (cancel && state!=IDLE)) begin state<=STOP;valid_q<=0; end
        else case(state)
        IDLE: if(start) begin
            active_generation<=generation;active_za<=za;depth<=ffn3 ? 640 : 2432;
            a_addr<=a_base;b_addr<=b_base;panel<=0;is_b<=0;m_tile<=0;
            state<=generation!=0 && !cancel && (a_base[2:0]|b_base[2:0])==0 &&
                   a_end<=33'h100000000 && b_end<=33'h100000000 &&
                   (a_end<={1'b0,b_base} || b_end<={1'b0,a_base}) ? REQUEST : STOP;
        end
        REQUEST: if(req_ready) begin words<=0;row_num<=0;row_word<=0;state<=LOAD;end
        LOAD: begin
            if(load_beat) begin
                words<=words+1'b1;
                if(row_word+1'b1==stride) begin row_num<=row_num+1'b1;row_word<=0;end
                else row_word<=row_word+1'b1;
            end
            if(committed) begin
                if(words!=byte_count[16:3]) state<=STOP;
                else if(is_b) begin issued<=0;valid_q<=0;state<=FEED;end
                else begin is_b<=1;state<=REQUEST;end
            end
        end
        FEED: begin
            if(issue) begin vec_k<=issued;issued<=issued+1'b1;valid_q<=1;end
            else if(vec_valid && vec_ready) begin valid_q<=0;state<=RETIRE;end
        end
        RETIRE: if(tile_retire) begin
            issued<=0;m_tile<=!m_tile;
            if(!m_tile) state<=FEED;
            else if(panel==11) state<=COMPLETE;
            else begin panel<=panel+1'b1;b_addr<=b_addr+byte_count;state<=REQUEST;end
        end
        COMPLETE: if(ack) state<=IDLE;
        default: state<=STOP;
        endcase
    end
endmodule

module matrix_raw_loader_prefetch(
    input logic clk,rstn,start,cancel,ack,ffn3, input logic [31:0] a_base,b_base,
    input logic [63:0] generation,input logic [7:0] za,
    output logic req_valid,input logic req_ready,output logic [31:0] base_addr,byte_count,
    output logic is_b,output logic [3:0] panel,output logic [63:0] active_generation,
    input logic committed,read_fault,payload_valid,input logic [63:0] payload,
    output logic payload_ready,vec_valid,input logic vec_ready,
    output logic [127:0] avec,bvec,output logic [11:0] vec_k,
    output logic m_tile,output logic [7:0] active_za,
    input logic tile_retire,output logic done,offline
);
    typedef enum logic [2:0] {F_IDLE,F_REQUEST,F_LOAD,F_READY,F_STOP} fill_state_t;
    typedef enum logic [2:0] {C_IDLE,C_WAIT,C_FEED,C_RETIRE,C_COMPLETE,C_STOP} compute_state_t;
    fill_state_t fill_state;
    compute_state_t compute_state;
    logic [31:0] a_addr,b_addr_q;
    logic [11:0] depth,issued;
    logic [13:0] words;
    logic [4:0] row_num;
    logic [8:0] row_word;
    logic [3:0] fill_panel;
    logic [3:0] bank_panel[0:1];
    logic bank_valid[0:1];
    logic active_bank_q;
    logic valid_q;
    logic [1023:0] rows;
    (* ram_style="block" *) logic [63:0] b0_low[0:2431];
    (* ram_style="block" *) logic [63:0] b0_high[0:2431];
    (* ram_style="block" *) logic [63:0] b1_low[0:2431];
    (* ram_style="block" *) logic [63:0] b1_high[0:2431];
    wire [9:0] stride={1'b0,depth[11:3]};
    wire [9:0] write_word=row_word+(row_num[4] ? stride : 0);
    wire [9:0] read_word={1'b0,issued[11:3]}+(m_tile ? stride : 10'd0);
    wire [31:0] panel_bytes={16'd0,depth,4'b0};
    wire [11:0] bank_write_addr=words[12:1];
    wire [32:0] a_end={1'b0,a_base}+(ffn3 ? 20480 : 77824);
    wire [32:0] b_end={1'b0,b_base}+(ffn3 ? 122880 : 466944);
    assign req_valid=fill_state==F_REQUEST && !cancel && !read_fault;
    assign base_addr=is_b ? b_addr_q : a_addr;
    assign byte_count=is_b ? panel_bytes : {15'd0,depth,5'b0};
    assign payload_ready=fill_state==F_LOAD && words<byte_count[16:3] && !cancel && !read_fault;
    wire load_beat=payload_valid && payload_ready;
    wire committed_bad=committed && fill_state==F_LOAD && words!=byte_count[16:3];
    assign vec_valid=compute_state==C_FEED && valid_q && !cancel && !read_fault;
    wire issue=compute_state==C_FEED && issued<depth && (!valid_q || vec_ready) && !cancel && !read_fault;
    assign done=compute_state==C_COMPLETE && !cancel && !read_fault;
    assign offline=fill_state==F_STOP || compute_state==C_STOP || read_fault;
    m7_a_panel_cache #(.PANEL_WORDS(608)) cache(
        .clk(clk),.wr_en(load_beat&&!is_b),.wr_row(row_num[3:0]),.wr_addr(write_word),
        .wr_data(payload),.rd_en(issue),.rd_addr(read_word),.rd_rows(rows));
    for(genvar i=0;i<16;i++)
        assign avec[i*8+:8]=rows[i*64+vec_k[2:0]*8+:8];
    always_ff @(posedge clk) begin
        if(load_beat && is_b) begin
            if(fill_panel[0]) begin
                if(!words[0]) b1_low[bank_write_addr]<=payload;
                else b1_high[bank_write_addr]<=payload;
            end else begin
                if(!words[0]) b0_low[bank_write_addr]<=payload;
                else b0_high[bank_write_addr]<=payload;
            end
        end
        if(issue) begin
            if(active_bank_q) begin
                bvec[63:0]<=b1_low[issued];
                bvec[127:64]<=b1_high[issued];
            end else begin
                bvec[63:0]<=b0_low[issued];
                bvec[127:64]<=b0_high[issued];
            end
        end
    end
    always_ff @(posedge clk) begin
        if(!rstn) begin
            fill_state<=F_IDLE;compute_state<=C_IDLE;valid_q<=0;
            bank_valid[0]<=0;bank_valid[1]<=0;
        end else if(read_fault || committed_bad ||
                    (cancel && (fill_state!=F_IDLE || compute_state!=C_IDLE))) begin
            fill_state<=F_STOP;compute_state<=C_STOP;valid_q<=0;
        end else begin
            case(fill_state)
                F_IDLE: if(start) begin
                    active_generation<=generation;active_za<=za;depth<=ffn3 ? 640 : 2432;
                    a_addr<=a_base;b_addr_q<=b_base;panel<=0;fill_panel<=0;is_b<=0;m_tile<=0;
                    bank_valid[0]<=0;bank_valid[1]<=0;words<=0;row_num<=0;row_word<=0;
                    fill_state<=generation!=0 && !cancel && (a_base[2:0]|b_base[2:0])==0 &&
                        a_end<=33'h100000000 && b_end<=33'h100000000 &&
                        (a_end<={1'b0,b_base} || b_end<={1'b0,a_base}) ? F_REQUEST : F_STOP;
                    compute_state<=generation!=0 && !cancel && (a_base[2:0]|b_base[2:0])==0 &&
                        a_end<=33'h100000000 && b_end<=33'h100000000 &&
                        (a_end<={1'b0,b_base} || b_end<={1'b0,a_base}) ? C_WAIT : C_STOP;
                end
                F_REQUEST: if(req_ready) begin words<=0;row_num<=0;row_word<=0;fill_state<=F_LOAD;end
                F_LOAD: begin
                    if(load_beat) begin
                        words<=words+1'b1;
                        if(!is_b && row_word+1'b1==stride) begin row_num<=row_num+1'b1;row_word<=0;end
                        else if(!is_b) row_word<=row_word+1'b1;
                    end
                    if(committed) begin
                        if(words!=byte_count[16:3]) fill_state<=F_STOP;
                        else if(!is_b) begin is_b<=1;fill_panel<=0;fill_state<=F_READY;end
                        else begin
                            bank_panel[fill_panel[0]]<=fill_panel;
                            bank_valid[fill_panel[0]]<=1;
                            b_addr_q<=b_addr_q+panel_bytes;
                            fill_panel<=fill_panel+1'b1;
                            fill_state<=F_READY;
                        end
                    end
                end
                F_READY: if(fill_panel<12 && !bank_valid[fill_panel[0]]) fill_state<=F_REQUEST;
                default: ;
            endcase
            case(compute_state)
                C_IDLE: ;
                C_WAIT: if(bank_valid[0] && bank_panel[0]==panel) begin
                    active_bank_q<=0;issued<=0;valid_q<=0;m_tile<=0;compute_state<=C_FEED;
                end else if(bank_valid[1] && bank_panel[1]==panel) begin
                    active_bank_q<=1;issued<=0;valid_q<=0;m_tile<=0;compute_state<=C_FEED;
                end
                C_FEED: begin
                    if(issue) begin vec_k<=issued;issued<=issued+1'b1;valid_q<=1;end
                    else if(vec_valid && vec_ready) begin valid_q<=0;compute_state<=C_RETIRE;end
                end
                C_RETIRE: if(tile_retire) begin
                    issued<=0;
                    if(!m_tile) begin m_tile<=1;compute_state<=C_FEED;end
                    else begin
                        bank_valid[active_bank_q]<=0;
                        if(panel==11) compute_state<=C_COMPLETE;
                        else begin panel<=panel+1'b1;m_tile<=0;compute_state<=C_WAIT;end
                    end
                end
                C_COMPLETE: if(ack) begin
                    compute_state<=C_IDLE;fill_state<=F_IDLE;is_b<=0;fill_panel<=0;panel<=0;m_tile<=0;
                    bank_valid[0]<=0;bank_valid[1]<=0;
                end
                default: ;
            endcase
        end
    end
endmodule
