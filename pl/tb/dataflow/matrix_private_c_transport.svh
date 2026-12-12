// Independent byte-addressed transport scoreboard for the private C allocation.
bit [31:0] C_BASE=32'h401ff8;
`ifdef MATRIX_PS_BOUNDARY
import "DPI-C" function void admit_projection(input int unsigned node,gen,zero_point,
    output int unsigned a,b,c,select_ffn,output longint unsigned rtl_gen,output int unsigned rtl_za);
import "DPI-C" function void check_retirement(input longint unsigned gen,
    input int unsigned done_bit,offline_bit,bytes,success_expected);
task drive_admitted(input int unsigned node,gen,zero_point);
    int unsigned select_ffn,selected_za;
    admit_projection(node,gen,zero_point,a_base,b_base,C_BASE,select_ffn,generation,selected_za);
    ffn3=select_ffn[0];za=selected_za[7:0];
endtask
`endif
wire c_ready,cv,wv,wl,sr,job_done,c_offline;
wire [71:0] cw;
wire [63:0] wd;
wire [7:0] wk;
integer write_addr,remaining,delay_b,writes,short_cmds,write_bytes,status_count,result_inflight_overlap,result_write_samebeat,nextrow_write_samebeat,result_stalls;
bit c_dma_inflight;
logic [31:0] private_c[6144];
bit seen[6144];
bit w0_write_free=0;
initial w0_write_free=$test$plusargs("W0_WRITE_FREE");
wire data_accept=w0_write_free || cycles%7!=0;
 `ifdef MATRIX_MMIO
`include "matrix_mmio_driver.svh"
wire mm_ffn,mm_cancel;
matrix_w0_mmio #(.PREFETCH_B(TEST_PREFETCH_B),.QUEUE_C(TEST_QUEUE_C)) full_path(.ffn3(mm_ffn),.cancel(mm_cancel),
`else
matrix_w0_projection #(.PREFETCH_B(TEST_PREFETCH_B),.QUEUE_C(TEST_QUEUE_C)) full_path(.c_base(C_BASE),
`endif
.input_done(done),.input_offline(offline),
    .result_ready(c_ready),.result_value(value),.result_row(rr),.result_col(cc),
    .c_cmd_valid(cv),.c_cmd_ready(1'b1),.c_cmd(cw),.wr_valid(wv),.wr_ready(data_accept),
    .wr_data(wd),.wr_last(wl),.wr_keep(wk),.c_sts_valid(delay_b==1),
    .c_sts_last(1'b1),.c_sts_keep(1'b1),.c_sts(8'h86),.c_sts_ready(sr),
    .done(job_done),.offline(c_offline),.*);
always @(posedge clk) begin
    if(!rstn || start) begin
        remaining<=0;delay_b<=0;writes<=0;short_cmds<=0;write_bytes<=0;status_count<=0;
        result_inflight_overlap<=0;result_write_samebeat<=0;nextrow_write_samebeat<=0;result_stalls<=0;c_dma_inflight<=0;
        for(integer i=0;i<6144;i++) seen[i]=0;
    end else begin
        if(cv) begin
            if(c_dma_inflight || remaining || delay_b || cw[71:64]!=6 || cw[31:23]!=9'h081 ||
               !cw[22:0] || cw[22:0]>64 || cw[22:0]+cw[43:32]>4096 ||
               cw[63:32]<C_BASE || cw[63:32]-C_BASE+cw[22:0]>24576) $fatal(1,"C command");
            write_addr<=cw[63:32]-C_BASE;remaining<=cw[22:0];writes<=writes+1;c_dma_inflight<=1;
            if(cw[22:0]<64) short_cmds<=short_cmds+1;
        end
        if(wv && data_accept) begin
            if(remaining<8 || wl!=(remaining==8) || wk!=255 || seen[write_addr/4]) $fatal(1,"C data");
            private_c[write_addr/4]<=wd[31:0];private_c[write_addr/4+1]<=wd[63:32];
            seen[write_addr/4]=1;seen[write_addr/4+1]=1;
            write_bytes<=write_bytes+8;remaining<=remaining-8;write_addr<=write_addr+8;
            if(wl) delay_b<=write_bytes==24568 ? 32 : 2;
        end
        if(delay_b>1 || (delay_b==1 && sr)) delay_b<=delay_b-1;
        if(delay_b==1 && sr) begin status_count<=status_count+1;c_dma_inflight<=0;end
        if(result_valid && !c_ready) result_stalls<=result_stalls+1;
        if(result_valid && c_ready && c_dma_inflight) begin
            result_inflight_overlap<=result_inflight_overlap+1;
            if(wv && data_accept) result_write_samebeat<=result_write_samebeat+1;
            if(wv && data_accept && (((result_tag[0]*16)+rr)!=(write_addr/768)))
                nextrow_write_samebeat<=nextrow_write_samebeat+1;
        end
        if(job_done && (delay_b || write_bytes!=24576 || !done)) $fatal(1,"early completion");
    end
end

// Mutually exclusive bins indexed by accepted {read beat, MAC vector, write beat}.
// Window includes each edge after START through the first observed job DONE.
integer activity[8], activity_total, sampled, read_stall, mac_stall, write_stall, status_wait;
integer profile_start;
bit measuring;
wire [2:0] accepted = {rd_valid && rd_ready, vec_valid && vec_ready, wv && data_accept};
always @(posedge clk) begin
    if(!rstn) measuring<=0;
    else if(start) begin
        measuring<=1;
        for(integer i=0;i<8;i++) activity[i]=0;
        sampled=0;read_stall=0;mac_stall=0;write_stall=0;status_wait=0;
    end else if(measuring) begin
        activity[accepted]++;
        sampled++;
        read_stall+=rd_valid && !rd_ready;
        mac_stall+=vec_valid && !vec_ready;
        write_stall+=wv && !data_accept;
        status_wait+=sr && delay_b!=1;
        if(c_offline || cancel) measuring<=0;
        else if(job_done) begin
            measuring<=0;
            activity_total=0;
            for(integer i=0;i<8;i++) activity_total+=activity[i];
            if(activity[4]+activity[5]+activity[6]+activity[7]!=loaded/8 ||
               activity[2]+activity[3]+activity[6]+activity[7]!=vectors ||
               activity[1]+activity[3]+activity[5]+activity[7]!=write_bytes/8 ||
               activity_total!=sampled || sampled!=cycles-profile_start ||
               (!w0_write_free && write_stall==0) || status_wait<31 || mac_stall!=stalls) $fatal(1,"event ledger");
            $display("W0_EVENTS node=%0d sampled=%0d bins_000_to_111=%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d stalls_R_M_W=%0d,%0d,%0d status_wait=%0d",
                ffn3 ? 2 : 1,sampled,activity[0],activity[1],activity[2],activity[3],
                activity[4],activity[5],activity[6],activity[7],read_stall,mac_stall,write_stall,status_wait);
        end
    end
end
always @(posedge clk) if(start) profile_start<=cycles;
