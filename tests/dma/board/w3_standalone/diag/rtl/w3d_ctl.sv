// W3D1 diagnostic only. EMIO carries a single tagged request and a frozen response.
// Native PS GPIO is separate from the local AXI Lite bus. No GP0 transaction.
module w3d_ctl #(
    parameter integer REF_WINDOW=5000000, // 100 ms at the board oscillator
    parameter integer LIMIT=8000000
) (
    input logic clk,rstn,refclk, input logic [31:0] request, output logic [31:0] reply,
    input logic irq, input logic [2:0] idle,fault,
    input logic [31:0] beats0,beats2,beatsw,bursts0,bursts2,burstsw,cmds0,cmds2,cmdsw,
    output logic active,clear,ffn3,halt,
    output logic [31:0] s_axi_awaddr,s_axi_wdata,s_axi_araddr,
    output logic s_axi_awvalid,s_axi_wvalid,s_axi_bready,s_axi_arvalid,s_axi_rready,
    input logic s_axi_awready,s_axi_wready,s_axi_bvalid,s_axi_arready,s_axi_rvalid,
    input logic [1:0] s_axi_bresp,s_axi_rresp,input logic [31:0] s_axi_rdata
);
    // U18 belongs to a distinct clock domain. Only one toggle crosses to FCLK0.
    logic [23:0] ref_ctr=0;
    logic ref_mark=0;
    always_ff @(posedge refclk) begin
        if(ref_ctr==REF_WINDOW-1) begin ref_ctr<=0;ref_mark<=~ref_mark;end
        else ref_ctr<=ref_ctr+1;
    end
    (* ASYNC_REG="TRUE",SHREG_EXTRACT="NO" *) logic [2:0] mark_sync=0;
    (* ASYNC_REG="TRUE",SHREG_EXTRACT="NO" *) logic [31:0] req_meta=0,req_sync=0;
    logic [31:0] req_a,req_b;
    logic prior_mark,got_mark;
    logic [31:0] ticks,prev_ticks,period,windows;
    logic [24:0] ref_watch;
    logic clock_ok;
    always_ff @(posedge clk) begin
        req_meta<=request;req_sync<=req_meta;req_a<=req_sync;req_b<=req_a;
        mark_sync<={mark_sync[1:0],ref_mark};
    end
    always_ff @(posedge clk) begin
        if(!rstn) begin
            ticks<=0;prev_ticks<=0;period<=0;windows<=0;got_mark<=0;prior_mark<=0;
            ref_watch<=0;clock_ok<=0;
        end else begin
            ticks<=ticks+1;
            prior_mark<=mark_sync[2];
            if(prior_mark!=mark_sync[2]) begin
                ref_watch<=0;prev_ticks<=ticks;got_mark<=1;
                if(got_mark) begin
                    period<=ticks-prev_ticks; windows<=windows+1;
                    clock_ok<=((ticks-prev_ticks)>=2*REF_WINDOW-REF_WINDOW/100 &&
                               (ticks-prev_ticks)<=2*REF_WINDOW+REF_WINDOW/100);
                end
            end else if(ref_watch>=3*REF_WINDOW) clock_ok<=0;
            else ref_watch<=ref_watch+1;
        end
    end
    logic [7:0] seq_q,op;
    logic [15:0] upper;
    logic [3:0] matched;
    logic [6:0] verified;
    logic [3:0] pos;
    logic [2:0] phase; // 0 FFN3 setup, 1 FFN3 started, 2 OUT setup, 3 OUT started, 4 finished
    logic [31:0] elapsed;
    logic timing;
    logic [7:0] reason;
    logic [7:0] bus_timer;
    logic [2:0] state;
    localparam logic [2:0] WAIT_CMD=0,DECODE=1,READ_ADDR=2,READ_DATA=3,WRITE_DATA=4,WRITE_RESP=5;
    wire [7:0] next_seq=seq_q==8'hff ? 8'd1 : seq_q+8'd1;
    wire frame_ok=req_b[31:24]==next_seq && req_b[23:16]==~req_b[31:24] &&
        req_b[15:8]==~req_b[7:0] && req_a==req_b && req_sync==req_b;
    wire idle_all=&idle;
    wire ready_diag=clock_ok && windows>=3 && idle_all && !irq && !halt && (&matched);
    wire [31:0] diag_status={8'd0,verified,1'b0,matched,pos,1'b0,phase,halt,clock_ok,idle_all,irq};
    // Keep write data and the command address registered until their own handshake.
    function automatic [31:0] expected(input logic [2:0] n,input logic first);
        case(n)
            0: expected=first?2:1;
            1: expected=first?1:2;
            2: expected=0;
            3: expected=first?32'h08401000:32'h08801000;
            4: expected=first?32'h08501000:32'h08901000;
            5: expected=first?32'h08601000:32'h08a01000;
            6: expected=first?1:114;
            default: expected=0;
        endcase
    endfunction
    function automatic [31:0] idword(input logic [1:0] n);
        case(n)
            0:idword=32'h4d4a5631;1:idword=32'hf6060003;
            2:idword=32'hf6064301;3:idword=1;
        endcase
    endfunction
    task automatic respond(input logic [31:0] v);
        begin
            reply<={seq_q,op,v[15:0]};upper<=v[31:16];state<=WAIT_CMD;
        end
    endtask
    task automatic deny(input logic [7:0] why);
        begin
            if(!halt) reason<=why;
            halt<=1;reply<={seq_q,8'hfe,8'h00,why};state<=WAIT_CMD;
        end
    endtask
    task automatic write_reg(input logic [7:0] off,input logic [31:0] v);
        begin
            s_axi_awaddr<={24'h43c400,off};s_axi_wdata<=v;
            s_axi_awvalid<=1;s_axi_wvalid<=1;
            state<=WRITE_DATA;
        end
    endtask
    always_ff @(posedge clk) begin
        if(!rstn) begin
            seq_q<=0;op<=0;upper<=0;reply<=0;state<=WAIT_CMD;matched<=0;verified<=0;pos<=0;
            phase<=0;ffn3<=1;active<=0;clear<=0;halt<=0;reason<=0;
            elapsed<=0;timing<=0;bus_timer<=0;
            s_axi_awaddr<=0;s_axi_araddr<=0;s_axi_wdata<=0;
            s_axi_awvalid<=0;s_axi_wvalid<=0;s_axi_arvalid<=0;s_axi_rready<=0;s_axi_bready<=0;
        end else begin
            clear<=0;
            if(timing && !halt) begin
                // BVALID sampled one edge after the engine commits START.
                if(irq) timing<=0;
                else elapsed<=elapsed+1;
            end
            if(state==WAIT_CMD || state==DECODE) bus_timer<=0;
            else if(bus_timer!=8'hff) bus_timer<=bus_timer+1;
            case(state)
            WAIT_CMD: if(frame_ok) begin
                seq_q<=req_b[31:24];op<=req_b[7:0];state<=DECODE;
            end
            DECODE: begin
                if(op==8'h7f) respond({16'b0,upper});
                else if(op==8'h20) respond(32'h57443331);
                else if(op==8'h21) respond(diag_status);
                else if(op==8'h22) respond(ticks);
                else if(op==8'h23) respond(period);
                else if(op==8'h24) respond(windows);
                else if(op==8'h25) respond(elapsed);
                else if(op==8'h26) respond(beats0);
                else if(op==8'h27) respond(beats2);
                else if(op==8'h28) respond(beatsw);
                else if(op==8'h29) respond(bursts0);
                else if(op==8'h2a) respond(bursts2);
                else if(op==8'h2b) respond(burstsw);
                else if(op==8'h2c) respond(cmds0);
                else if(op==8'h2d) respond(cmds2);
                else if(op==8'h2e) respond(cmdsw);
                else if(op==8'h2f) respond({16'd0,reason,2'b0,fault,idle});
                else if(halt || (|fault)) deny(8'hb0);
                else if(op<=24 && op!=4) begin
                    s_axi_araddr<={24'h43c400,op[5:0],2'b00};s_axi_arvalid<=1;state<=READ_ADDR;
                end else if(op>=8'h40 && op<=8'h46 && op[2:0]==pos && ready_diag &&
                            (phase==0 || phase==2)) begin
                    write_reg(8'h1c+{3'b0,op[2:0],2'b0},expected(op[2:0],ffn3));
                end else if(op==8'h51 && pos==7 && (&verified) && ready_diag && (phase==0 || phase==2)) begin
                    clear<=1;active<=1;write_reg(8'h10,1);
                end else if(op==8'h52 && active && idle_all && irq && !timing &&
                            (phase==1 || phase==3)) begin
                    write_reg(8'h10,4);
                end else deny(8'hb1);
            end
            READ_ADDR: if(s_axi_arready) begin s_axi_arvalid<=0;s_axi_rready<=1;state<=READ_DATA;end
            READ_DATA: if(s_axi_rvalid) begin
                s_axi_rready<=0;
                if(s_axi_rresp!=0) deny(8'hb2);
                else begin
                    if(op<4) matched[op[1:0]]<=s_axi_rdata==idword(op[1:0]);
                    if(op>=7 && op<=13 && pos==7 && !active)
                        verified[op-7]<=s_axi_rdata==expected(op-7,ffn3);
                    respond(s_axi_rdata);
                end
            end
            WRITE_DATA: begin
                if(s_axi_awready) s_axi_awvalid<=0;
                if(s_axi_wready) s_axi_wvalid<=0;
                if((!s_axi_awvalid || s_axi_awready) && (!s_axi_wvalid || s_axi_wready)) begin
                    s_axi_bready<=1;state<=WRITE_RESP;
                end
            end
            WRITE_RESP: if(s_axi_bvalid) begin
                s_axi_bready<=0;
                if(s_axi_bresp!=0) deny(8'hb3);
                else begin
                    if(op==8'h51) begin
                        timing<=1;elapsed<=1;phase<=phase+1;
                    end else if(op==8'h52) begin
                        active<=0;phase<=phase+1;ffn3<=0;pos<=0;verified<=0;matched<=0;
                    end else pos<=pos+1;
                    respond(32'hacce0000|op);
                end
            end
            default: deny(8'hbf);
            endcase
            if(!halt) begin
                if(|fault) begin reason<={5'b10000,fault};halt<=1;end
                else if(bus_timer==8'hfe) begin reason<=8'h91;halt<=1;end
                else if(timing && elapsed>=LIMIT) begin reason<=8'h92;halt<=1;end
                else if(active && !clock_ok) begin reason<=8'h93;halt<=1;end
            end
        end
    end
endmodule
