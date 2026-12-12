// Dual HP0/HP2 projection input. Port zero is HP0; port one is HP2.
module matrix_w3_projection_input #(
    parameter bit OVERLAP_A = 1'b0
) (
    input logic clk,rstn,start,cancel,ack,ffn3,input logic [31:0] a_base,b_base,
    input logic [63:0] generation,input logic [7:0] za,
    output logic [1:0] cmd_valid,input logic [1:0] cmd_ready,output logic [143:0] cmd,
    input logic [1:0] rd_valid,input logic [1:0] rd_last,input logic [15:0] rd_keep,
    input logic [127:0] rd_data,output logic [1:0] rd_ready,
    input logic [1:0] sts_valid,input logic [1:0] sts_last,input logic [1:0] sts_keep,
    input logic [15:0] sts,output logic [1:0] sts_ready,
    output logic vec_valid,input logic vec_ready,output logic [127:0] avec,bvec,
    output logic [11:0] vec_k,output logic m_tile,output logic [3:0] panel,
    output logic [63:0] active_generation,output logic [7:0] active_za,
    input logic tile_retire,output logic done,offline
);
    typedef enum logic [3:0] {
        F_IDLE,F_A_REQ,F_A_WAIT,F_A_B0_REQ,F_A_B0_WAIT,
        F_B_REQ,F_B_WAIT,F_READY,F_STOP
    } fill_state_t;
    typedef enum logic [2:0] {C_IDLE,C_WAIT,C_FEED,C_RETIRE,C_COMPLETE,C_STOP} compute_state_t;
    fill_state_t fill_state;
    compute_state_t compute_state;

    wire [1:0] req_valid,req_ready,committed,read_fault;
    wire [1:0] reader_cmd_valid,reader_rd_ready,reader_sts_ready;
    wire [143:0] reader_cmd;
    wire [1:0] payload_valid,payload_ready;
    wire [127:0] payload;
    wire [1:0] reject_now;
    logic [1:0] req_sent_q,commit_seen_q;
    logic [31:0] a_addr_q,b_addr_q;
    logic [11:0] depth,issued;
    logic [13:0] a_words_q;
    logic [4:0] a_row_q;
    logic [8:0] a_word_q;
    logic [11:0] low_words_q,high_words_q;
    logic [12:0] full_words_q;
    logic [1:0] pair_phase_q;
    logic [63:0] pair_first_q[0:1];
    logic [11:0] pair_count_q[0:1];
    logic [3:0] fill_panel_q;
    logic [3:0] bank_panel[0:1];
    logic bank_valid[0:1];
    logic active_bank_q,valid_q;
    logic [1023:0] rows;
    logic [10:0] bank0_front_wr_addr,bank0_back_wr_addr;
    logic [10:0] bank1_front_wr_addr,bank1_back_wr_addr;
    logic [127:0] bank0_front_wr_data,bank0_back_wr_data;
    logic [127:0] bank1_front_wr_data,bank1_back_wr_data;
    logic bank0_front_wr_en,bank0_back_wr_en;
    logic bank1_front_wr_en,bank1_back_wr_en;
    logic bank0_front_rd_en,bank0_back_rd_en;
    logic bank1_front_rd_en,bank1_back_rd_en;
    wire [127:0] bank0_front_rd_data,bank0_back_rd_data;
    wire [127:0] bank1_front_rd_data,bank1_back_rd_data;
    logic read_bank_q,read_back_q;

    wire [31:0] a_bytes={15'd0,depth,5'b0};
    wire [31:0] panel_bytes={16'd0,depth,4'b0};
    wire [31:0] half_bytes={17'd0,depth,3'b0};
    wire [9:0] stride={1'b0,depth[11:3]};
    wire [9:0] a_write_word=a_word_q+(a_row_q[4] ? stride : 10'd0);
    wire [9:0] a_read_word={1'b0,issued[11:3]}+(m_tile ? stride : 10'd0);
    wire [32:0] a_end={1'b0,a_base}+(ffn3 ? 33'd20480 : 33'd77824);
    wire [32:0] b_end={1'b0,b_base}+(ffn3 ? 33'd122880 : 33'd466944);

    wire reject_edge=|reject_now;
    wire reader_isolation=cancel || reject_edge || (|read_fault);
    wire [1:0] reader_cancel;
    assign reader_cancel[0]=cancel || reject_now[1] || read_fault[1];
    assign reader_cancel[1]=cancel || reject_now[0] || read_fault[0];
    wire [1:0] req_mask=(fill_state==F_A_REQ) ? 2'b01 :
                        ((fill_state==F_A_B0_REQ || fill_state==F_B_REQ) ? 2'b11 : 2'b00);
    assign req_valid=req_mask & ~req_sent_q & {2{!reader_isolation}};

    wire a_transaction=(fill_state==F_A_REQ || fill_state==F_A_WAIT ||
                        fill_state==F_A_B0_REQ || fill_state==F_A_B0_WAIT);
    wire b0_full_transaction=OVERLAP_A &&
                        (fill_state==F_A_B0_REQ || fill_state==F_A_B0_WAIT);
    wire [31:0] request_base0=a_transaction ? a_addr_q : b_addr_q;
    wire [31:0] request_base1=b0_full_transaction ? b_addr_q : b_addr_q+half_bytes;
    wire [31:0] request_bytes0=a_transaction ? a_bytes : half_bytes;
    wire [31:0] request_bytes1=b0_full_transaction ? panel_bytes : half_bytes;

    assign cmd_valid=reader_cmd_valid;
    assign cmd=reader_cmd;
    assign sts_ready=reader_sts_ready;
    assign rd_ready=reader_rd_ready;

    for(genvar p=0;p<2;p++) begin: readers
        matrix_w0_panel_read #(.PREDECODE_LAST(1'b1)) reader(
            .clk(clk),.rstn(rstn),.cancel(reader_cancel[p]),
            .req_valid(req_valid[p]),.base_addr(p==0 ? request_base0 : request_base1),
            .byte_count(p==0 ? request_bytes0 : request_bytes1),
            .req_ready(req_ready[p]),.committed(committed[p]),.offline(read_fault[p]),
            .cmd_valid(reader_cmd_valid[p]),.cmd_ready(cmd_ready[p]),.cmd(reader_cmd[p*72+:72]),
            .rd_valid(rd_valid[p]),.rd_last(rd_last[p]),.rd_keep(rd_keep[p*8+:8]),
            .rd_data(rd_data[p*64+:64]),.rd_ready(reader_rd_ready[p]),
            .sts_valid(sts_valid[p]),.sts_last(sts_last[p]),.sts_keep(sts_keep[p]),
            .sts(sts[p*8+:8]),.sts_ready(reader_sts_ready[p]),
            .payload_valid(payload_valid[p]),.payload_ready(payload_ready[p]),
            .payload(payload[p*64+:64]),.reject_now(reject_now[p]));
    end

    wire a_load=payload_valid[0] && payload_ready[0] && a_transaction && !reader_isolation;
    wire b_low_load=payload_valid[0] && payload_ready[0] &&
                    fill_state==F_B_WAIT && !reader_isolation;
    wire b_high_load=payload_valid[1] && payload_ready[1] &&
                    fill_state==F_B_WAIT && !reader_isolation;
    wire b0_load=payload_valid[1] && payload_ready[1] &&
                 fill_state==F_A_B0_WAIT && !reader_isolation;
    wire b_low_pair_write=b_low_load && pair_phase_q[0];
    wire b_high_pair_write=b_high_load && pair_phase_q[1];
    wire b0_pair_write=b0_load && pair_phase_q[1];
    wire [10:0] half_depth=depth[11:1];
    // Back-half addresses are sampled only for K/2 <= index < K.
    wire [11:0] back_read_index=issued-{1'b0,half_depth};
    wire [11:0] back_write_index=pair_count_q[1]-{1'b0,half_depth};
    wire issue=compute_state==C_FEED && issued<depth &&
               (!valid_q || vec_ready) && !reader_isolation;
    wire b0_pair_to_back=pair_count_q[1]>=half_depth;
    wire start_event=fill_state==F_IDLE && start;
    wire clear_b_counts=start_event ||
        (fill_state==F_A_WAIT && committed[0]) ||
        (fill_state==F_READY && fill_panel_q<12 && !bank_valid[fill_panel_q[0]]);
    assign payload_ready[0]=!reader_isolation &&
        ((a_transaction && a_words_q<{2'b0,depth,2'b00}) ||
         (fill_state==F_B_WAIT && low_words_q<depth));
    assign payload_ready[1]=!reader_isolation &&
        ((fill_state==F_B_WAIT && high_words_q<depth) ||
         (fill_state==F_A_B0_WAIT && full_words_q<{1'b0,depth,1'b0}));

    // Each physical K half is a single 128-bit, one-write/one-read RAM.
    // HP0's B stream fills the front half and HP2's stream fills the back
    // half in P0. During P1's full B0 read, consecutive vectors are split
    // across the same two physical halves.
    always_comb begin
        bank0_front_wr_en=1'b0; bank0_back_wr_en=1'b0;
        bank1_front_wr_en=1'b0; bank1_back_wr_en=1'b0;
        bank0_front_wr_addr=11'd0; bank0_back_wr_addr=11'd0;
        bank1_front_wr_addr=11'd0; bank1_back_wr_addr=11'd0;
        bank0_front_wr_data=128'd0; bank0_back_wr_data=128'd0;
        bank1_front_wr_data=128'd0; bank1_back_wr_data=128'd0;
        if(b_low_pair_write) begin
            if(fill_panel_q[0]) begin
                bank1_front_wr_en=1'b1;
                bank1_front_wr_addr=pair_count_q[0][10:0];
                bank1_front_wr_data={payload[63:0],pair_first_q[0]};
            end else begin
                bank0_front_wr_en=1'b1;
                bank0_front_wr_addr=pair_count_q[0][10:0];
                bank0_front_wr_data={payload[63:0],pair_first_q[0]};
            end
        end
        if(b_high_pair_write) begin
            if(fill_panel_q[0]) begin
                bank1_back_wr_en=1'b1;
                bank1_back_wr_addr=pair_count_q[1][10:0];
                bank1_back_wr_data={payload[127:64],pair_first_q[1]};
            end else begin
                bank0_back_wr_en=1'b1;
                bank0_back_wr_addr=pair_count_q[1][10:0];
                bank0_back_wr_data={payload[127:64],pair_first_q[1]};
            end
        end
        if(b0_pair_write) begin
            if(b0_pair_to_back) begin
                bank0_back_wr_en=1'b1;
                bank0_back_wr_addr=back_write_index[10:0];
                bank0_back_wr_data={payload[127:64],pair_first_q[1]};
            end else begin
                bank0_front_wr_en=1'b1;
                bank0_front_wr_addr=pair_count_q[1][10:0];
                bank0_front_wr_data={payload[127:64],pair_first_q[1]};
            end
        end
    end

    assign bank0_front_rd_en=issue && !active_bank_q && issued<half_depth;
    assign bank0_back_rd_en =issue && !active_bank_q && issued>=half_depth;
    assign bank1_front_rd_en=issue &&  active_bank_q && issued<half_depth;
    assign bank1_back_rd_en =issue &&  active_bank_q && issued>=half_depth;
    matrix_w3_projection_k_half bank0_front(
        .clk(clk),.wr_en(bank0_front_wr_en),.wr_addr(bank0_front_wr_addr),
        .wr_data(bank0_front_wr_data),.rd_en(bank0_front_rd_en),
        .rd_addr(issued[10:0]),.rd_data(bank0_front_rd_data));
    matrix_w3_projection_k_half bank0_back(
        .clk(clk),.wr_en(bank0_back_wr_en),.wr_addr(bank0_back_wr_addr),
        .wr_data(bank0_back_wr_data),.rd_en(bank0_back_rd_en),
        .rd_addr(back_read_index[10:0]),.rd_data(bank0_back_rd_data));
    matrix_w3_projection_k_half bank1_front(
        .clk(clk),.wr_en(bank1_front_wr_en),.wr_addr(bank1_front_wr_addr),
        .wr_data(bank1_front_wr_data),.rd_en(bank1_front_rd_en),
        .rd_addr(issued[10:0]),.rd_data(bank1_front_rd_data));
    matrix_w3_projection_k_half bank1_back(
        .clk(clk),.wr_en(bank1_back_wr_en),.wr_addr(bank1_back_wr_addr),
        .wr_data(bank1_back_wr_data),.rd_en(bank1_back_rd_en),
        .rd_addr(back_read_index[10:0]),.rd_data(bank1_back_rd_data));
    always_ff @(posedge clk) begin
        if(!rstn) begin read_bank_q<=0;read_back_q<=0;end
        else if(issue) begin
            read_bank_q<=active_bank_q;
            read_back_q<=issued>=half_depth;
        end
    end
    always_comb begin
        if(read_bank_q)
            bvec=read_back_q ? bank1_back_rd_data : bank1_front_rd_data;
        else
            bvec=read_back_q ? bank0_back_rd_data : bank0_front_rd_data;
    end

    assign vec_valid=compute_state==C_FEED && valid_q && !reader_isolation;
    assign done=compute_state==C_COMPLETE && !reader_isolation;
    assign offline=fill_state==F_STOP || compute_state==C_STOP ||
                   (|read_fault) || reject_edge;

    m7_a_panel_cache #(.PANEL_WORDS(608)) cache(
        .clk(clk),.wr_en(a_load),.wr_row(a_row_q[3:0]),.wr_addr(a_write_word),
        .wr_data(payload[63:0]),.rd_en(issue),.rd_addr(a_read_word),.rd_rows(rows));
    for(genvar i=0;i<16;i++)
        assign avec[i*8+:8]=rows[i*64+vec_k[2:0]*8+:8];

    always_ff @(posedge clk) begin
        if(!rstn) begin
            a_words_q<=0;a_row_q<=0;a_word_q<=0;
            low_words_q<=0;high_words_q<=0;full_words_q<=0;
            pair_phase_q<=0;pair_count_q[0]<=0;pair_count_q[1]<=0;
        end else begin
            if(start_event) begin a_words_q<=0;a_row_q<=0;a_word_q<=0;end
            if(clear_b_counts) begin
                low_words_q<=0;high_words_q<=0;full_words_q<=0;
                pair_phase_q<=0;pair_count_q[0]<=0;pair_count_q[1]<=0;
            end
        if(a_load) begin
            if(a_word_q+1'b1==stride) begin a_row_q<=a_row_q+1'b1;a_word_q<=0;end
            else a_word_q<=a_word_q+1'b1;
            a_words_q<=a_words_q+1'b1;
        end
        if(b_low_load) begin
            // Pair adjacent 64-bit beats across page boundaries without resetting phase.
            if(!pair_phase_q[0]) begin
                pair_first_q[0]<=payload[63:0];pair_phase_q[0]<=1'b1;
            end else begin
                pair_count_q[0]<=pair_count_q[0]+1'b1;pair_phase_q[0]<=1'b0;
            end
            low_words_q<=low_words_q+1'b1;
        end
        if(b_high_load) begin
            if(!pair_phase_q[1]) begin
                pair_first_q[1]<=payload[127:64];pair_phase_q[1]<=1'b1;
            end else begin
                pair_count_q[1]<=pair_count_q[1]+1'b1;pair_phase_q[1]<=1'b0;
            end
            high_words_q<=high_words_q+1'b1;
        end
        if(b0_load) begin
            if(!pair_phase_q[1]) begin
                pair_first_q[1]<=payload[127:64];pair_phase_q[1]<=1'b1;
            end else begin
                pair_count_q[1]<=pair_count_q[1]+1'b1;pair_phase_q[1]<=1'b0;
            end
            full_words_q<=full_words_q+1'b1;
        end
        end
    end

    always_ff @(posedge clk) begin
        if(!rstn) begin
            fill_state<=F_IDLE;compute_state<=C_IDLE;valid_q<=0;
            bank_valid[0]<=0;bank_valid[1]<=0;
            req_sent_q<=0;commit_seen_q<=0;
        end else if(reader_isolation &&
                    (fill_state!=F_IDLE || compute_state!=C_IDLE)) begin
            fill_state<=F_STOP;compute_state<=C_STOP;valid_q<=0;
        end else begin
            case(fill_state)
                F_IDLE: if(start) begin
                    active_generation<=generation;active_za<=za;depth<=ffn3 ? 12'd640 : 12'd2432;
                    a_addr_q<=a_base;b_addr_q<=b_base;panel<=0;fill_panel_q<=0;m_tile<=0;
                    bank_valid[0]<=0;bank_valid[1]<=0;req_sent_q<=0;commit_seen_q<=0;
                    if(generation==0 || (a_base[2:0]|b_base[2:0])!=0 ||
                       a_end>33'h100000000 || b_end>33'h100000000 ||
                       !(a_end<={1'b0,b_base} || b_end<={1'b0,a_base})) begin
                        fill_state<=F_STOP;compute_state<=C_STOP;
                    end else begin
                        fill_state<=OVERLAP_A ? F_A_B0_REQ : F_A_REQ;
                        compute_state<=C_WAIT;
                    end
                end
                F_A_REQ: begin
                    if(req_valid[0] && req_ready[0]) fill_state<=F_A_WAIT;
                    req_sent_q[0]<=req_sent_q[0] || (req_valid[0] && req_ready[0]);
                end
                F_A_WAIT: if(committed[0]) begin
                    if(a_words_q!=({2'b0,depth,2'b00})) begin
                        fill_state<=F_STOP;compute_state<=C_STOP;
                    end else begin
                        req_sent_q<=0;commit_seen_q<=0;
                        fill_state<=F_B_REQ;
                    end
                end
                F_A_B0_REQ: begin
                    req_sent_q<=req_sent_q | (req_valid & req_ready);
                    if((req_sent_q | (req_valid & req_ready))==2'b11) begin
                        commit_seen_q<=0;fill_state<=F_A_B0_WAIT;
                    end
                end
                F_A_B0_WAIT: begin
                    commit_seen_q<=commit_seen_q | committed;
                    if(&(commit_seen_q | committed)) begin
                        if(a_words_q!={2'b0,depth,2'b00} || full_words_q!={1'b0,depth,1'b0} ||
                           pair_phase_q[1] || pair_count_q[1]!=depth) begin
                            fill_state<=F_STOP;compute_state<=C_STOP;
                        end else begin
                            bank_panel[0]<=0;bank_valid[0]<=1;
                            b_addr_q<=b_addr_q+panel_bytes;
                            fill_panel_q<=1;commit_seen_q<=0;req_sent_q<=0;
                            fill_state<=F_READY;
                        end
                    end
                end
                F_B_REQ: begin
                    req_sent_q<=req_sent_q | (req_valid & req_ready);
                    if((req_sent_q | (req_valid & req_ready))==2'b11) begin
                        commit_seen_q<=0;fill_state<=F_B_WAIT;
                    end
                end
                F_B_WAIT: begin
                    commit_seen_q<=commit_seen_q | committed;
                    if(&(commit_seen_q | committed)) begin
                        if(low_words_q!=depth || high_words_q!=depth ||
                           pair_phase_q!=0 || pair_count_q[0]!={1'b0,depth[11:1]} ||
                           pair_count_q[1]!={1'b0,depth[11:1]}) begin
                            fill_state<=F_STOP;compute_state<=C_STOP;
                        end else begin
                            bank_panel[fill_panel_q[0]]<=fill_panel_q;
                            bank_valid[fill_panel_q[0]]<=1;
                            b_addr_q<=b_addr_q+panel_bytes;
                            fill_panel_q<=fill_panel_q+1'b1;
                            commit_seen_q<=0;req_sent_q<=0;fill_state<=F_READY;
                        end
                    end
                end
                F_READY: if(fill_panel_q<12 && !bank_valid[fill_panel_q[0]]) begin
                    req_sent_q<=0;commit_seen_q<=0;
                    fill_state<=F_B_REQ;
                end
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
                    fill_state<=F_IDLE;compute_state<=C_IDLE;panel<=0;m_tile<=0;
                    fill_panel_q<=0;bank_valid[0]<=0;bank_valid[1]<=0;
                end
                default: ;
            endcase
        end
    end
endmodule

// Inferred synchronous 128-bit simple dual-port RAM: one independent write
// address and one registered read address, with no reset on the memory.
module matrix_w3_projection_k_half (
    input logic clk,
    input logic wr_en,
    input logic [10:0] wr_addr,
    input logic [127:0] wr_data,
    input logic rd_en,
    input logic [10:0] rd_addr,
    output logic [127:0] rd_data
);
    (* ram_style="block" *) logic [127:0] mem [0:1215];
    always_ff @(posedge clk) begin
        if(wr_en) mem[wr_addr]<=wr_data;
        if(rd_en) rd_data<=mem[rd_addr];
    end
endmodule
