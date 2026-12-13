// W3 diagnostic native AXI3 adapters. Single-clock synchronous reset only.
module w3d_read #(
    parameter integer LANE = 0
) (
    input logic clk,rstn,active,clear,ffn3,halt,
    input logic [71:0] cmd,
    input logic cmd_valid,
    output logic cmd_ready,
    output logic [63:0] rd_data,
    output logic rd_valid,rd_last,
    input logic rd_ready,
    output logic [7:0] sts,
    output logic sts_valid,
    input logic sts_ready,
    output logic [31:0] araddr,
    output logic [3:0] arlen,
    output logic arvalid,
    input logic arready,
    input logic [63:0] rdata,
    input logic rvalid,rlast,
    input logic [1:0] rresp,
    input logic [5:0] rid,
    output logic rready,
    output logic idle,fault,
    output logic [31:0] beats,bursts,commands
);
    localparam logic [2:0] S_IDLE=3'd0, S_AR=3'd1, S_R=3'd2,
                           S_DRAIN=3'd3, S_STS=3'd4;
    logic [2:0] state;
    logic [31:0] addr_q;
    logic [12:0] left_q;
    logic [4:0] burst_left_q;
    logic [31:0] a_base,b_base;
    logic [18:0] a_size,b_size;
    logic [32:0] cmd_end;
    logic legal;
    logic r_bad,expected_last;

    always_comb begin
        if (ffn3) begin a_base=32'h08401000; a_size=19'd20480; b_base=32'h08501000; b_size=19'd122880; end
        else begin a_base=32'h08801000; a_size=19'd77824; b_base=32'h08901000; b_size=19'd466944; end
        cmd_end={1'b0,cmd[63:32]}+{10'd0,cmd[22:0]};
        legal=(cmd[71:64]==8'h05) && (cmd[31:23]==9'h081) &&
              (cmd[22:0]!=0) && (cmd[22:0]<=23'd4096) &&
              (cmd[34:32]==3'b000) && (cmd[2:0]==3'b000) &&
              ({1'b0,cmd[43:32]}+{10'd0,cmd[22:0]}<=33'd4096) &&
              ((cmd[63:32]>=b_base && cmd_end<={1'b0,b_base}+{15'd0,b_size}) ||
               ((LANE==0) && cmd[63:32]>=a_base && cmd_end<={1'b0,a_base}+{15'd0,a_size}));
        cmd_ready=(state==S_IDLE) && active && !halt && !fault && !sts_valid && !rd_valid;
        arvalid=(state==S_AR);
        araddr=addr_q;
        arlen=burst_left_q[3:0]-4'd1;
        rready=(state==S_DRAIN) || ((state==S_R) && (halt || fault || !rd_valid || rd_ready));
        idle=(state==S_IDLE) && !rd_valid && !sts_valid;
        expected_last=(burst_left_q==5'd1);
        r_bad=(rid!=6'd0) || (rresp!=2'b00) || (rlast!=expected_last);
    end

    always_ff @(posedge clk) begin
        if (!rstn) begin
            state<=S_IDLE; addr_q<=0; left_q<=0; burst_left_q<=0;
            rd_data<=0; rd_valid<=0; rd_last<=0; sts<=0; sts_valid<=0;
            fault<=0; beats<=0; bursts<=0; commands<=0;
        end else begin
            if (clear) begin beats<=0; bursts<=0; commands<=0; end
            if (rd_valid && rd_ready) begin rd_valid<=0; rd_last<=0; end
            if (sts_valid && sts_ready) sts_valid<=0;
            case (state)
                S_IDLE: if (cmd_valid && cmd_ready) begin
                    commands<=commands+1;
                    if (!legal) begin fault<=1; sts<=8'he1; state<=S_STS; end
                    else begin
                        addr_q<=cmd[63:32]; left_q<=cmd[22:0];
                        burst_left_q<=((cmd[22:3]>16)?5'd16:cmd[22:3]);
                        state<=S_AR;
                    end
                end
                S_AR: if (arvalid && arready) begin bursts<=bursts+1; state<=S_R; end
                S_R: if (rvalid && rready) begin
                    beats<=beats+1;
                    // A cancelled consumer may hold RD_READY low forever.
                    // Preserve any pending stream word and discard all remaining
                    // responses of this issued burst without creating new VALID.
                    if (halt || fault || r_bad) begin
                        fault<=1;
                        if (rlast) begin sts<=8'he1; state<=S_STS; end
                        else state<=S_DRAIN;
                    end else begin
                        rd_data<=rdata; rd_valid<=1;
                        rd_last<=(left_q==13'd8);
                        addr_q<=addr_q+32'd8; left_q<=left_q-13'd8;
                        if (expected_last) begin
                            if (left_q==13'd8) begin sts<=((fault || halt)?8'he1:8'h85); state<=S_STS; end
                            else begin
                                burst_left_q<=((left_q-13'd8)>13'd128)?5'd16:((left_q-13'd8)>>3);
                                state<=S_AR;
                            end
                        end else burst_left_q<=burst_left_q-5'd1;
                    end
                end
                S_DRAIN: if (rvalid && rready && rlast) begin sts<=8'he1; state<=S_STS; end
                S_STS: begin
                    if (!sts_valid && !rd_valid) sts_valid<=1;
                    else if (sts_valid && sts_ready) begin sts_valid<=0; state<=S_IDLE; end
                end
                default: begin fault<=1; state<=S_DRAIN; end
            endcase
            if (halt && state!=S_IDLE) fault<=1;
        end
    end
endmodule

module w3d_write (
    input logic clk,rstn,active,clear,ffn3,halt,
    input logic [71:0] cmd,
    input logic cmd_valid,
    output logic cmd_ready,
    input logic [63:0] wr_data,
    input logic [7:0] wr_keep,
    input logic wr_valid,wr_last,
    output logic wr_ready,
    output logic [7:0] sts,
    output logic sts_valid,
    input logic sts_ready,
    output logic [31:0] awaddr,
    output logic awvalid,
    input logic awready,
    output logic [63:0] wdata,
    output logic wvalid,wlast,
    input logic wready,
    input logic bvalid,
    input logic [5:0] bid,
    input logic [1:0] bresp,
    output logic bready,
    output logic idle,fault,
    output logic [31:0] beats,bursts,commands
);
    localparam logic [3:0] S_IDLE=4'd0,S_COLLECT=4'd1,S_AW_W=4'd2,
      S_WAIT_AW=4'd3,S_B=4'd4,S_STS=4'd5;
    logic [3:0] state;
    logic [63:0] data_buf[0:7];
    logic [2:0] collect_idx,send_idx;
    logic [31:0] addr_q,c_base;
    logic aw_done_q,w_done_q;
    logic [32:0] cmd_end;
    logic legal;
    wire aw_fire=awvalid && awready;
    wire w_fire=wvalid && wready;
    wire b_fire=bvalid && bready;

    always_comb begin
        c_base=ffn3 ? 32'h08601000 : 32'h08a01000;
        cmd_end={1'b0,cmd[63:32]}+{10'd0,cmd[22:0]};
        legal=(cmd[71:64]==8'h06) && (cmd[31:23]==9'h081) &&
              (cmd[22:0]==23'd64) && (cmd[37:32]==6'b0) &&
              ({1'b0,cmd[43:32]}+33'd64<=33'd4096) &&
              (cmd[63:32]>=c_base) && (cmd_end<={1'b0,c_base}+33'd24576);
        cmd_ready=(state==S_IDLE) && active && !halt && !fault && !sts_valid;
        wr_ready=(state==S_COLLECT);
        awaddr=addr_q; awvalid=((state==S_AW_W) || (state==S_WAIT_AW)) && !aw_done_q;
        wdata=data_buf[send_idx]; wvalid=((state==S_AW_W) || (state==S_WAIT_AW)) && !w_done_q;
        wlast=(send_idx==3'd7);
        bready=(state==S_B);
        idle=(state==S_IDLE) && !sts_valid;
    end

    always_ff @(posedge clk) begin
        if (!rstn) begin
            state<=S_IDLE; collect_idx<=0; send_idx<=0; addr_q<=0;
            aw_done_q<=0; w_done_q<=0; sts<=0; sts_valid<=0; fault<=0;
            beats<=0; bursts<=0; commands<=0;
        end else begin
            if (clear) begin beats<=0; bursts<=0; commands<=0; end
            if (sts_valid && sts_ready) sts_valid<=0;
            case (state)
                S_IDLE: if (cmd_valid && cmd_ready) begin
                    commands<=commands+1;
                    if (!legal) begin fault<=1; sts<=8'he2; sts_valid<=1; state<=S_STS; end
                    else begin addr_q<=cmd[63:32]; collect_idx<=0; state<=S_COLLECT; end
                end
                S_COLLECT: if (wr_valid && wr_ready) begin
                    beats<=beats+1;
                    if ((wr_keep!=8'hff) || (wr_last!=(collect_idx==3'd7))) begin
                        fault<=1; sts<=8'he2; sts_valid<=1; state<=S_STS;
                    end else begin
                        data_buf[collect_idx]<=wr_data;
                        if (collect_idx==3'd7) begin
                            if (halt || fault) begin fault<=1; sts<=8'he2; sts_valid<=1; state<=S_STS; end
                            else begin send_idx<=0; aw_done_q<=0; w_done_q<=0; state<=S_AW_W; end
                        end else collect_idx<=collect_idx+3'd1;
                    end
                end
                S_AW_W: begin
                    if (aw_fire) begin aw_done_q<=1; bursts<=bursts+1; end
                    if (w_fire) begin
                        if (send_idx==3'd7) begin
                            if (aw_done_q || aw_fire) begin w_done_q<=1; state<=S_B; end
                            else begin w_done_q<=1; state<=S_WAIT_AW; end
                        end else send_idx<=send_idx+3'd1;
                    end
                    if (halt) fault<=1;
                end
                S_WAIT_AW: begin
                    // All eight data beats have retired. The delayed address
                    // is the only remaining prerequisite for the B response.
                    if (aw_fire) begin aw_done_q<=1; bursts<=bursts+1; state<=S_B; end
                    if (halt) fault<=1;
                end
                S_B: if (b_fire) begin
                    if (bid!=6'd0 || bresp!=2'b00 || fault || halt) begin
                        fault<=1; sts<=8'he2;
                    end else sts<=8'h86;
                    sts_valid<=1; state<=S_STS;
                end
                S_STS: if (sts_valid && sts_ready) state<=S_IDLE;
                default: begin fault<=1; state<=S_STS; sts<=8'he2; sts_valid<=1; end
            endcase
            if (halt && state==S_COLLECT) fault<=1;
        end
    end
endmodule
