// Single outstanding sealed read range; upstream supplies a validated DMA base.
module matrix_w0_panel_read(
    input logic clk,rstn,cancel,req_valid, input logic [31:0] base_addr, byte_count,
    output logic req_ready, committed, offline,
    output logic cmd_valid, input logic cmd_ready, output logic [71:0] cmd,
    input logic rd_valid,rd_last, input logic [7:0] rd_keep, input logic [63:0] rd_data,
    output logic rd_ready, input logic sts_valid,sts_last,sts_keep,input logic [7:0] sts,
    output logic sts_ready, payload_valid,input logic payload_ready,output logic [63:0] payload,
    output logic reject_now
);
    typedef enum logic [2:0] {IDLE,CMD,DATA,COMMIT,STOP} state_t;
    state_t state;
    logic [31:0] addr,remaining;
    logic [12:0] received;
    logic status_seen;
    wire [12:0] room=13'd4096-{1'b0,addr[11:0]};
    wire [12:0] size=remaining<room ? remaining[12:0] : room;
    wire [31:0] chunk_bytes={19'b0,size};
    wire legal=byte_count!=0 && (base_addr[2:0]|byte_count[2:0])==0 &&
               {1'b0,base_addr}+{1'b0,byte_count}<=33'h100000000;
    assign req_ready=state==IDLE && !cancel;
    assign cmd_valid=state==CMD;
    assign cmd={8'h05,addr,8'h40,1'b1,10'b0,size};
    assign sts_ready=state==DATA;
    wire bad_status=sts_valid && (status_seen || sts!=8'h85 || !sts_keep || !sts_last);
    wire bad_frame=rd_valid && (received>=size || rd_keep!=8'hff || rd_last!=(received+8==size));
    // Independent of cancel/ready. Suppress new concurrent work at the
    // rejecting edge without changing acceptance of this beat.
    assign reject_now=state==DATA && (bad_status || bad_frame);
    assign payload_valid=state==DATA && !cancel && !offline && rd_valid && !bad_frame && !bad_status;
    assign payload=rd_data;
    assign rd_ready=state==DATA && !offline && !cancel && received<size && payload_ready;
    wire beat=payload_valid && payload_ready;
    assign committed=state==COMMIT && !cancel;
    always_ff @(posedge clk) begin
        if(!rstn) begin state<=IDLE;offline<=0; end
        else begin
            if(cancel && state!=IDLE) offline<=1;
            case(state)
            IDLE: if(req_valid && req_ready) begin
                addr<=base_addr; remaining<=byte_count;
                if(legal) state<=CMD;
                else begin state<=STOP;offline<=1;end
            end
            CMD: if(cmd_ready) begin
                received<=0;status_seen<=0;
                state<=offline || cancel ? STOP : DATA;
            end
            DATA: if(cancel || bad_status || bad_frame) begin state<=STOP;offline<=1;end
            else begin
                if(beat) received<=received+8;
                if(sts_valid) status_seen<=1;
                if((received==size || (beat && received+8==size)) && (status_seen || sts_valid)) begin
                    addr<=addr+chunk_bytes;remaining<=remaining-chunk_bytes;
                    state<=remaining==chunk_bytes ? COMMIT : CMD;
                end
            end
            COMMIT: state<=cancel ? STOP : IDLE;
            default: state<=STOP;
            endcase
        end
    end
endmodule
