`timescale 1ns/1ps
module tb_matrix_raw_loader;
`ifdef MATRIX_PREFETCH_B_ON
    localparam bit TEST_PREFETCH_B = 1'b1;
`else
    localparam bit TEST_PREFETCH_B = 1'b0;
`endif
`ifdef MATRIX_QUEUE_C_ON
    localparam bit TEST_QUEUE_C = 1'b1;
`else
    localparam bit TEST_QUEUE_C = 1'b0;
`endif
    bit clk,rstn,start,cancel,ack,ffn3,allow_mac;
    bit [31:0] a_base=32'h100ff8,b_base=32'h200fe8;
    bit [63:0] generation;
    logic [7:0] za;
    wire req_valid,req_ready,committed,read_fault,payload_valid,payload_ready,is_b;
    wire [31:0] base_addr,byte_count;
    wire [3:0] panel;
    wire [63:0] active_generation,payload;
    wire [7:0] active_za;
    wire vec_valid,m_tile,done,offline;
    wire [127:0] avec,bvec;
    wire [11:0] vec_k;
    wire cmd_valid,rd_ready,sts_ready;
    wire [71:0] cmd;
    integer fd,cycles=0,vectors=0,cmds=0,loaded=0,requests=0,stalls=0;
    logic [63:0] memory_a[0:9727],memory_b[0:58367];
    bit passed;
`ifdef MATRIX_ACTUAL_IP
    wire cmd_ready,rd_valid,rd_last,sts_valid,sts_keep,sts_last;
    wire [63:0] rd_data;
    wire [7:0] rd_keep,sts;
    `include "matrix_projection_axi_read.svh"

`else
    localparam fixture_root="";
    bit cmd_ready=1,sts_valid;
    integer left=0,addr;
    integer read_period=1,rd_cooldown=0,read_wait=0;
    wire rd_valid=left>0 && rd_cooldown==0,rd_last=left==8,sts_keep=1,sts_last=1;
    wire [7:0] rd_keep=8'hff,sts=8'h85;
    wire [63:0] rd_data=addr>=b_base ? memory_b[(addr-b_base)>>3] : memory_a[(addr-a_base)>>3];
    initial begin
        if ($test$plusargs("W0_READ_HALF")) read_period=2;
    end
    always @(posedge clk) begin
        if (!rstn || left==0) rd_cooldown<=0;
        else if (rd_valid && rd_ready) rd_cooldown<=read_period-1;
        else if (rd_cooldown>0) rd_cooldown<=rd_cooldown-1;
        if (rstn && read_period>1 && left>0 && !rd_valid) read_wait<=read_wait+1;
    end
`endif
    wire mac_ready,tile_retire,result_valid,m8_fault;
    wire vec_ready=allow_mac && mac_ready;
    wire [15:0] rr,cc;
    wire [31:0] value,result_tag;
    wire [31:0] tag={27'd0,panel,m_tile};
    logic [31:0] gold[0:6143];
    integer results=0;
`ifdef MATRIX_PRIVATE_C
    `ifdef MATRIX_ACTUAL_IP
        `include "matrix_projection_axi_write.svh"
    `else
        `include "matrix_private_c_transport.svh"
    `endif
`else
    wire c_ready=1;
`endif
`ifdef MATRIX_ACTUAL_IP
    `include "matrix_projection_binding.svh"
`endif
    compute_engine_top #(.M_ROWS(16),.N_COLS(16),.MAX_SLICE_K(4096),.MAX_TOTAL_K(4096),
        .DSP_MAPPING("yes"),.DSP_ROWS(12)) m8(
        .clk_compute(clk),.rst_compute(!rstn),.cancel(
`ifdef MATRIX_MMIO
        mm_cancel
`else
        cancel
`endif
        ),
        .tile_req_valid(vec_valid && vec_k==0),.tile_req_ready(),.tile_req_tag(tag),
        .tile_req_slice_id(16'd0),.tile_req_first_k(1'b1),.tile_req_last_k(1'b1),
        .tile_req_m_valid(16'd16),.tile_req_n_valid(16'd16),.tile_req_k_valid(ffn3?16'd640:16'd2432),
        .tile_req_k0(32'd0),.tile_req_batch(32'd0),.tile_req_m0({27'd0,m_tile,4'b0}),
        .tile_req_n0({24'd0,panel,4'b0}),.tile_req_arith_cfg(32'd0),
        .tile_req_a_signed(1'b0),.tile_req_b_signed(1'b1),.tile_req_za(active_za),.tile_req_zb(8'd0),
        .mac_valid(vec_valid && allow_mac),.mac_ready(mac_ready),.mac_tag(tag),
        .mac_slice_id(16'd0),.mac_q({4'd0,vec_k}),.mac_a(avec),.mac_b(bvec),
        .result_valid(result_valid),.result_ready(c_ready),.result_tag(result_tag),
        .result_row(rr),.result_col(cc),.result_value(value),.result_last(),
        .slice_rsp_valid(tile_retire),.slice_rsp_ready(1'b1),.slice_rsp_tag(),.slice_rsp_slice_id(),
        .slice_rsp_last_k(),.fault(m8_fault),.quiescent(),.accepted_count(),.committed_count());
    always @(posedge clk) if(rstn && generation<=2) begin
        if(m8_fault) $fatal(1,"M8 fault");
        if(result_valid && c_ready) begin
            if(result_tag!==tag || rr!==(results%256)/16 || cc!==results%16 ||
                (^value === 1'bx) ||
                value!==gold[(16*m_tile+rr)*192+16*panel+cc]) $fatal(1,"M8 golden");
            results<=results+1;
        end
    end
`ifdef MATRIX_PRIVATE_C
    `ifdef MATRIX_MMIO
        `define INPUT_PATH full_path.path.input_path
    `else
        `define INPUT_PATH full_path.input_path
    `endif
`else
    matrix_w0_projection_input dut(.*);
    `define INPUT_PATH dut
`endif
    assign req_valid=`INPUT_PATH.req_valid;
    assign base_addr=`INPUT_PATH.base_addr;
    assign byte_count=`INPUT_PATH.byte_count;
    assign req_ready=`INPUT_PATH.req_ready;
    assign is_b=`INPUT_PATH.is_b;
    assign read_fault=`INPUT_PATH.read_fault;
    assign committed=`INPUT_PATH.committed;
    assign payload_valid=`INPUT_PATH.payload_valid;
    always #5 clk=!clk;
    always @(posedge clk) if(rstn) begin
        cycles<=cycles+1;
        if(req_valid && req_ready) begin
            if(active_generation!==generation) $fatal(1,"request generation");
            if(requests==0) begin
                if(is_b || base_addr!==a_base || byte_count!==(ffn3 ? 32'd20480 : 32'd77824))
                    $fatal(1,"A request identity base=%h bytes=%0d",base_addr,byte_count);
            end else begin
                if(requests>12 || !is_b ||
                   base_addr!==(b_base+(requests-1)*(ffn3 ? 32'd10240 : 32'd38912)) ||
                   byte_count!==(ffn3 ? 32'd10240 : 32'd38912))
                    $fatal(1,"B request identity index=%0d base=%h bytes=%0d",requests-1,base_addr,byte_count);
            end
            requests<=requests+1;
        end
        if(cmd_valid && cmd_ready) begin
            if(cmd[22:0]==0 || cmd[22:0]+cmd[43:32]>4096 || cmd[71:64]!=5 ||
               cmd[31:23]!=9'h081) $fatal(1,"CMD");
`ifdef MATRIX_FFN3_HOST_REPLAY
            if(!((cmd[63:32]>=a_base && cmd[63:32]-a_base+cmd[22:0]<=20480) ||
                 (cmd[63:32]>=b_base && cmd[63:32]-b_base+cmd[22:0]<=122880)))
                $fatal(1,"read outside FFN3 descriptor spans");
`endif
            cmds<=cmds+1;
`ifndef MATRIX_ACTUAL_IP
            addr<=cmd[63:32];left<=cmd[22:0];
`endif
        end
        if(rd_valid && rd_ready) begin
            loaded<=loaded+8;
`ifndef MATRIX_ACTUAL_IP
            left<=left-8;addr<=addr+8;
            if(left==8) sts_valid<=1;
`endif
        end
`ifndef MATRIX_ACTUAL_IP
        if(sts_valid && sts_ready) sts_valid<=0;
`endif
        if(vec_valid && vec_ready) begin
            if(active_generation!==generation || active_za!==za) $fatal(1,"stale context");
            if(generation<=2) $fdisplay(fd,"%0d %0d %0d %0d %032h %032h",generation,panel,m_tile,vec_k,avec,bvec);
            vectors<=vectors+1;
        end
        if(vec_valid && !vec_ready) stalls<=stalls+1;
        if(offline && !cancel && generation<=2) $fatal(1,"offline");
    end
`ifdef MATRIX_ACTUAL_IP
    `define MATRIX_FIXTURE(file) {fixture_root,file}
`else
    `define MATRIX_FIXTURE(file) file
`endif
    task run_job(input integer id,k);
        integer t0;
        reg [127:0] saved_a,saved_b;
        @(negedge clk);
        if (id==2) begin
            $readmemh(`MATRIX_FIXTURE("p2.a.hex"),memory_a,0,32*k/8-1);
            $readmemh(`MATRIX_FIXTURE("p2.b.hex"),memory_b,0,192*k/8-1);
            $readmemh(`MATRIX_FIXTURE("p2.c.hex"),gold);
        end else begin
            $readmemh(`MATRIX_FIXTURE("p1.a.hex"),memory_a,0,32*k/8-1);
            $readmemh(`MATRIX_FIXTURE("p1.b.hex"),memory_b,0,192*k/8-1);
            $readmemh(`MATRIX_FIXTURE("p1.c.hex"),gold);
        end
`ifdef MATRIX_FFN3_HOST_REPLAY
        generation={host_descriptor[2],host_descriptor[1]};
        ffn3=host_descriptor[0]==2;
        a_base=host_descriptor[3];b_base=host_descriptor[4];C_BASE=host_descriptor[5];
        za=host_descriptor[6][7:0];
        if(!ffn3 || !((generation==1 && za==1) || (generation==2 && za==2)) ||
           host_descriptor[6]>255) $fatal(1,"HOST FFN3 descriptor");
`elsif MATRIX_PS_BOUNDARY
        drive_admitted(id,id,id==1 ? 114 : 1);
`else
        generation=id;ffn3=id==2;za=id==1 ? 114 : 1;
`endif
        results=0;requests=0;loaded=0;cmds=0;vectors=0;stalls=0;t0=cycles;
`ifndef MATRIX_ACTUAL_IP
        read_wait=0;
`endif
        start=1;allow_mac=1;@(negedge clk);start=0;
`ifdef MATRIX_MMIO
`ifdef MATRIX_FFN3_HOST_REPLAY
        for(integer i=0;i<7;i++) mm_write(28+4*i,host_descriptor[i]);
`else
        program_job(id);
`endif
        mm_write(16,1);mm_write(16,1,2);mm_write(32,99,2);
        mm_expect(20,1);mm_expect(32,generation);
`endif
        for(integer j=0;j<12;j++) for(integer m=0;m<2;m++) begin
            wait(vec_valid); @(negedge clk);
            if(j==1 && m==0) begin
                allow_mac=0;saved_a=avec;saved_b=bvec;repeat(3) @(negedge clk);
                if(!vec_valid || avec!==saved_a || bvec!==saved_b || vec_k!=0) $fatal(1,"stall");
                allow_mac=1;
            end
            wait(vec_valid && vec_k==k-1);@(posedge clk);@(negedge clk);
            wait(tile_retire);@(posedge clk);@(negedge clk);
        end
        wait(done);@(negedge clk);
        if(requests!=13 || loaded!=224*k || vectors!=24*k || stalls<3 || results!=6144) $fatal(1,"counts");
        $display("node=%0d cycles=%0d requests=%0d cmds=%0d bytes=%0d vectors=%0d stalls=%0d M8_results=%0d",
            id,cycles-t0,requests,cmds,loaded,vectors,stalls,results);
`ifndef MATRIX_ACTUAL_IP
        $display("W0_READ_WAIT node=%0d period=%0d cycles=%0d",id,read_period,read_wait);
`endif
`ifdef MATRIX_PRIVATE_C
        wait(job_done);@(negedge clk);
`ifdef MATRIX_PS_BOUNDARY
        check_retirement(active_generation,job_done,c_offline,write_bytes,1);
`endif
`ifdef MATRIX_ACTUAL_IP
        if(!(&seen_beats)) $fatal(1,"not all private C beats were written");
        if(aw_count!=b_count || status_count!=390 || writes!=390 || short_cmds!=12)
            $fatal(1,"final AXI ledger");
        $display("REAL_IP_PRIVATE_C node=%0d AW=%0d B=%0d bytes=%0d statuses=%0d",id,aw_count,b_count,write_bytes,status_count);
`else
        for(integer i=0;i<6144;i++) if(!seen[i] || private_c[i]!==gold[i]) $fatal(1,"private C index %d",i);
        if(writes!=390 || status_count!=390 || short_cmds!=12 || write_bytes!=24576)
            $fatal(1,"private C commands/statuses/bytes");
        if(TEST_QUEUE_C && result_inflight_overlap==0) $fatal(1,"QUEUE_C did not accept results while DMA was in flight");
        if(!TEST_QUEUE_C && result_inflight_overlap!=0) $fatal(1,"legacy C accepted results while DMA was in flight");
        if(TEST_QUEUE_C && nextrow_write_samebeat==0) $fatal(1,"QUEUE_C missed next-row receive during prior-row write");
        if(!TEST_QUEUE_C && nextrow_write_samebeat!=0) $fatal(1,"legacy C accepted a next row during prior-row write");
        $display("W0_OVERLAP node=%0d read_mac=%0d c_overlap=%0d result_inflight=%0d result_write_samebeat=%0d nextrow_write_samebeat=%0d result_stalls=%0d c_statuses=%0d",
            id,activity[6]+activity[7],result_inflight_overlap,result_inflight_overlap,result_write_samebeat,nextrow_write_samebeat,result_stalls,status_count);
`endif
        if(short_cmds==0) $fatal(1,"missing page split");
        $display("private C node=%0d commands=%0d short=%0d bytes=%0d cycles=%0d delayed_final=32",id,writes,short_cmds,write_bytes,cycles-t0);
`endif
`ifdef MATRIX_MMIO
        wait(irq);mm_expect(20,2);mm_expect(24,0);mm_expect(64,224*k);mm_expect(68,24576);
        mm_expect(96,{16'h0001,15'b0,irq});
        mm_expect(72,0);mm_expect(76,0);mm_expect(80,24*k);mm_expect(60,writes);
`ifdef MATRIX_FFN3_HOST_REPLAY
        export_ffn3_terminal();
`else
        mm_write(16,4);
`endif
        mm_expect(20,0);mm_write(16,4,2);
        if(irq) $fatal(1,"duplicate IRQ");
`endif
        ack=1;@(negedge clk);ack=0;
    endtask
`undef MATRIX_FIXTURE
    initial begin
        fd=$fopen("vectors.txt","w"); if(!fd) $fatal(1,"trace open");
        repeat(24) @(negedge clk);rstn=1;
        repeat(24) @(negedge clk);
`ifdef MATRIX_MMIO
        mm_expect(0,32'h4d4a5631);mm_expect(4,32'hf6060002);
        mm_expect(8,32'hf6064001);mm_expect(12,1);mm_write(0,0,2);
        mm_expect(96,{16'h0001,15'b0,irq});mm_write(96,32'hffffffff,2);
        mm_expect(96,{16'h0001,15'b0,irq});
`endif
`ifdef MATRIX_FFN3_HOST_REPLAY
        export_ffn3_identity();
        mm_expect(20,0);mm_expect(24,0);mm_expect(72,0);mm_expect(76,0);
        if(irq!==0) $fatal(1,"IRQ high before submission");
        $readmemh("descriptor.hex",host_descriptor);
        run_job(2,640);
        mm_write(16,1,2);mm_expect(20,3);mm_expect(24,1);
        if(irq!==1 || job_done || cmd_valid || cv || write_bytes!=24576 || writes!=390)
            $fatal(1,"stale generation started a transaction");
        mm_expect(96,{16'h0001,15'b0,irq});
        mm_write(16,4);mm_expect(20,3);
        if(irq!==0) $fatal(1,"stale generation ACK did not deassert IRQ");
        mm_expect(96,{16'h0001,15'b0,irq});
        $display("FFN3 RTL stale generation rejected before any new transfer");
`else
        run_job(1,2432);run_job(2,640);
`ifdef MATRIX_ACTUAL_IP
        if (physical_bytes!=688128 || bursts==0 || outstanding!=0) $fatal(1,"physical read accounting");
`ifdef MATRIX_PRIVATE_C
        requests=0;generation=3;start=1;@(negedge clk);start=0;
        wait(write_bytes==24576 && b_delay>1);@(negedge clk);
        generation=4;@(negedge clk);
        if(!c_offline || job_done) $fatal(1,"generation quarantine");
        wait(b_count==aw_count);repeat(32) @(negedge clk);
        if(!c_offline || job_done || c_cmd_valid || req_valid || writes!=390)
            $fatal(1,"late physical B released job");
        $display("REAL_IP_LATE_B_QUARANTINED bytes=%0d B=%0d",write_bytes,b_count);
`else
        $display("REAL_IP_PROJECTIONS_MATCHED bytes=%0d bursts=%0d outputs=12288",physical_bytes,bursts);
`endif
`else
`ifdef MATRIX_MMIO
        mm_write(16,1,2);mm_expect(20,3);mm_expect(24,1); // replayed generation
        mm_write(16,4);if(irq) $fatal(1,"isolated IRQ");
        mm_write(16,1,2);mm_expect(20,3);
        rstn=0;repeat(4) @(negedge clk);rstn=1;
        generation=3;program_job(2);mm_write(48,a_base);mm_write(16,1,2);
        mm_expect(24,1);if(cmd_valid || cv) $fatal(1,"invalid descriptor issued");
        rstn=0;repeat(4) @(negedge clk);rstn=1;
        requests=0;cmd_ready=0;program_job(2);mm_write(16,1);wait(cmd_valid);
        mm_write(16,2);wait(irq);mm_expect(20,3);mm_expect(24,4);mm_expect(32,3);
        cmd_ready=1;mm_write(16,4);mm_write(16,1,2);repeat(8) @(negedge clk);
        if(irq || job_done || cv) $fatal(1,"late publication");
        rstn=0;repeat(4) @(negedge clk);rstn=1;
        generation=4;requests=0;loaded=0;left=0;program_job(2);mm_write(16,1);
        wait(loaded>=64 && rd_valid && rd_ready);
        mm_write(16,2);wait(irq);mm_expect(20,3);mm_expect(24,4);
        if(loaded<=64) $fatal(1,"missing final read beats");
        mm_expect(64,loaded);repeat(8) @(negedge clk);mm_expect(64,loaded);
        $display("MMIO_LAST_ACCEPTED included bytes=%0d on in-stream ABORT",loaded);
        $display("MMIO_W0 two IRQ/ACK jobs, generation replay, overlapping C and timeout isolated");
`else
`ifdef MATRIX_PRIVATE_C
        // Leave the final response outstanding, then replace the software generation.
`ifdef MATRIX_PS_BOUNDARY
        drive_admitted(2,3,1);
`endif
        requests=0;generation=3;start=1;@(negedge clk);start=0;
        wait(write_bytes==24576 && delay_b>1);@(negedge clk);
        generation=4;repeat(40) @(negedge clk);
        if(!c_offline || job_done || writes!=390) $fatal(1,"stale C retirement");
`ifdef MATRIX_PS_BOUNDARY
        check_retirement(active_generation,job_done,c_offline,write_bytes,0);
`endif
        $display("wrong generation with final response pending: quarantined");
        rstn=0;repeat(4) @(negedge clk);rstn=1;
`endif
        requests=0;generation=3;cmd_ready=0;start=1;@(negedge clk);start=0;
        wait(cmd_valid);@(negedge clk);cancel=1;@(negedge clk);cancel=0;
        if(!offline || !read_fault || !cmd_valid || vec_valid || done) $fatal(1,"cancel");
        cmd_ready=1;repeat(3) @(negedge clk);
        if(cmd_valid || req_valid || committed || payload_valid) $fatal(1,"isolated");
`ifdef MATRIX_PRIVATE_C
        generation=4;repeat(2) @(negedge clk);
        if(!c_offline || job_done || cv || wv) $fatal(1,"cancelled C published");
`endif
        $display("cancel: stalled CMD preserved, no new payload or request");
`endif
`endif
`endif
        passed=1;$fclose(fd);$finish;
    end
    initial #5000000 $fatal(1,"timeout");
endmodule
