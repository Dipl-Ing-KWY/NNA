`default_nettype none
// Read-only snapshot byte source for the N3 GPIO diagnostic query.
// This block has no connection to admission, retirement, or visibility ACK.
module mai_n3_observer (
    input  wire        clk,
    input  wire        rstn,
    input  wire        capture,
    input  wire [7:0]  read_index,
    input  wire        online,
    input  wire        isolated,
    input  wire        vis_req,
    input  wire        irq,
    input  wire [7:0]  isolate_cause,
    input  wire [63:0] vis_epoch,
    input  wire [63:0] vis_gen,
    input  wire [31:0] vis_base,
    input  wire [31:0] vis_bytes,
    input  wire [31:0] obs_ar0,
    input  wire [31:0] obs_ar2,
    input  wire [31:0] obs_r0,
    input  wire [31:0] obs_r2,
    input  wire [31:0] obs_aw,
    input  wire [31:0] obs_w,
    input  wire [31:0] obs_b,
    input  wire [31:0] obs_cycles,
    input  wire [31:0] obs_wait,
    input  wire [24:0] hp0_queues,
    input  wire [24:0] hp2_queues,
    output wire [7:0]  read_byte
);
    logic [63:0] tick_q;
    logic [31:0] snapshot_seq_q;
    logic [31:0] irq_rise_q;
    logic irq_q;
    wire irq_rise_event = irq && !irq_q && !(&irq_rise_q);
    wire [31:0] irq_rise_next = irq_rise_event ? irq_rise_q + 32'd1 : irq_rise_q;
    logic page_valid_q;
    logic [767:0] page_q;
    logic [767:0] capture_page;
    logic [255:0] selected_group;
    wire [7:0] selected_byte;

    wire [31:0] status_word = {16'b0, isolate_cause, 3'b0, irq, vis_req,
                               isolated, online, rstn};
    wire [31:0] hp0_word = {7'b0, hp0_queues};
    wire [31:0] hp2_word = {7'b0, hp2_queues};

    always_comb begin
        capture_page = '0;
        capture_page[32*0 +: 32] = 32'h33414e4e;
        capture_page[32*1 +: 32] = 32'h4a340301;
        capture_page[32*2 +: 32] = snapshot_seq_q + 32'd1;
        capture_page[32*3 +: 32] = tick_q[31:0];
        capture_page[32*4 +: 32] = status_word;
        capture_page[32*5 +: 32] = vis_epoch[31:0];
        capture_page[32*6 +: 32] = vis_epoch[63:32];
        capture_page[32*7 +: 32] = vis_gen[31:0];
        capture_page[32*8 +: 32] = vis_gen[63:32];
        capture_page[32*9 +: 32] = vis_base;
        capture_page[32*10 +: 32] = vis_bytes;
        capture_page[32*11 +: 32] = obs_ar0;
        capture_page[32*12 +: 32] = obs_ar2;
        capture_page[32*13 +: 32] = obs_r0;
        capture_page[32*14 +: 32] = obs_r2;
        capture_page[32*15 +: 32] = obs_aw;
        capture_page[32*16 +: 32] = obs_w;
        capture_page[32*17 +: 32] = obs_b;
        capture_page[32*18 +: 32] = obs_cycles;
        capture_page[32*19 +: 32] = obs_wait;
        capture_page[32*20 +: 32] = hp0_word;
        capture_page[32*21 +: 32] = hp2_word;
        capture_page[32*22 +: 32] = irq_rise_next;
        capture_page[32*23 +: 32] = tick_q[63:32];
    end

    // Three 32-byte groups followed by an 8-way byte selection keep the
    // snapshot read mux hierarchical. Indices 96..254 return zero.
    always_comb begin
        selected_group = '0;
        case (read_index[7:5])
            3'd0: selected_group = page_q[0 +: 256];
            3'd1: selected_group = page_q[256 +: 256];
            3'd2: selected_group = page_q[512 +: 256];
            default: selected_group = '0;
        endcase
    end
    assign selected_byte = selected_group[read_index[4:0]*8 +: 8];
    // The index-zero byte is the captured ASCII signature byte N (0x4e).
    assign read_byte = capture ? 8'h4e :
                       ((page_valid_q && read_index < 8'd96) ? selected_byte : 8'h00);

    always_ff @(posedge clk) begin
        if (!rstn) begin
            tick_q <= 0;
            snapshot_seq_q <= 0;
            irq_rise_q <= 0;
            irq_q <= 0;
            page_valid_q <= 0;
            page_q <= 0;
        end else begin
            tick_q <= tick_q + 1'b1;
            irq_q <= irq;
            irq_rise_q <= irq_rise_next;
            if (capture) begin
                page_q <= capture_page;
                page_valid_q <= 1'b1;
                snapshot_seq_q <= snapshot_seq_q + 1'b1;
            end
        end
    end
endmodule
`default_nettype wire
