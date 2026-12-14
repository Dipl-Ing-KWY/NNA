// Single outstanding sealed read range; upstream supplies a validated DMA base.
module matrix_w0_panel_read #(
    parameter bit PREDECODE_LAST = 1'b0,
    parameter bit PREPARE_SIZE = 1'b0
) (
    input logic clk,rstn,cancel,req_valid, input logic [31:0] base_addr, byte_count,
    output logic req_ready, committed, offline,
    output logic cmd_valid, input logic cmd_ready, output logic [71:0] cmd,
    input logic rd_valid,rd_last, input logic [7:0] rd_keep, input logic [63:0] rd_data,
    output logic rd_ready, input logic sts_valid,sts_last,sts_keep,input logic [7:0] sts,
    output logic sts_ready, payload_valid,input logic payload_ready,output logic [63:0] payload,
    output logic reject_now
);
    typedef enum logic [2:0] {IDLE,CMD,DATA,COMMIT,STOP,PREP} state_t;
    state_t state;
    logic [31:0] addr,remaining;
    logic [12:0] received;
    logic status_seen;
    // W3 feeds a high-fanout array enable through reject_now. Capture the
    // completed command's length and predecode the expected LAST before DATA.
    // These registers are dead in the default reader.
    logic [9:0] beats_left;
    logic [12:0] accepted_bytes;
    logic last_q, empty_q;
    wire [12:0] room=13'd4096-{1'b0,addr[11:0]};
    // Optional registered command boundary. Both acceptance accounting
    // and the emitted command use the same 4 KiB-limited byte count.
    wire [12:0] next_size=remaining<room ? remaining[12:0] : room;
    logic [12:0] prepared_size;
    wire [12:0] size=PREPARE_SIZE ? prepared_size : next_size;
    wire [31:0] chunk_bytes={19'b0,(PREDECODE_LAST ? accepted_bytes : size)};
    wire empty=PREDECODE_LAST ? empty_q : (received==size);
    wire excess=PREDECODE_LAST ? empty_q : (received>=size);
    wire expected_last=PREDECODE_LAST ? last_q : (received+8==size);
    wire legal=byte_count!=0 && (base_addr[2:0]|byte_count[2:0])==0 &&
               {1'b0,base_addr}+{1'b0,byte_count}<=33'h100000000;
    assign req_ready=state==IDLE && !cancel;
    assign cmd_valid=state==CMD;
    assign cmd={8'h05,addr,8'h40,1'b1,10'b0,size};
    assign sts_ready=state==DATA;
    wire bad_status=sts_valid && (status_seen || sts!=8'h85 || !sts_keep || !sts_last);
    wire bad_frame=rd_valid && (excess || rd_keep!=8'hff || rd_last!=expected_last);
    // Independent of cancel/ready. Suppress new concurrent work at the
    // rejecting edge without changing acceptance of this beat.
    assign reject_now=state==DATA && (bad_status || bad_frame);
    assign payload_valid=state==DATA && !cancel && !offline && rd_valid && !bad_frame && !bad_status;
    assign payload=rd_data;
    assign rd_ready=state==DATA && !offline && !cancel && !excess && payload_ready;
    wire beat=payload_valid && payload_ready;
    assign committed=state==COMMIT && !cancel;
    always_ff @(posedge clk) begin
        if(!rstn) begin state<=IDLE;offline<=0; end
        else begin
            if(cancel && state!=IDLE) offline<=1;
            case(state)
            IDLE: if(req_valid && req_ready) begin
                addr<=base_addr; remaining<=byte_count;
                if(legal) begin
                    if(PREPARE_SIZE) state<=PREP;
                    else state<=CMD;
                end
                else begin state<=STOP;offline<=1;end
            end
            PREP: begin
                prepared_size<=next_size;
                if(cancel || offline) state<=STOP;
                else state<=CMD;
            end
            CMD: if(cmd_ready) begin
                received<=0;status_seen<=0;
                if(PREDECODE_LAST) begin
                    accepted_bytes<=size;
                    beats_left<=size[12:3];
                    last_q<=size==13'd8;
                    empty_q<=1'b0;
                end
                state<=offline || cancel ? STOP : DATA;
            end
            DATA: if(cancel || bad_status || bad_frame) begin state<=STOP;offline<=1;end
            else begin
                if(beat) begin
                    if(PREDECODE_LAST) begin
                        beats_left<=beats_left-1'b1;
                        last_q<=beats_left==10'd2;
                        empty_q<=last_q;
                    end else received<=received+8;
                end
                if(sts_valid) status_seen<=1;
                if((empty || (beat && expected_last)) && (status_seen || sts_valid)) begin
                    addr<=addr+chunk_bytes;remaining<=remaining-chunk_bytes;
                    if(remaining==chunk_bytes) state<=COMMIT;
                    else if(PREPARE_SIZE) state<=PREP;
                    else state<=CMD;
                end
            end
            COMMIT: state<=cancel ? STOP : IDLE;
            default: state<=STOP;
            endcase
        end
    end
endmodule
