`timescale 1ns/1ps
module tb_matrix_w3_engine;
`ifdef W3_DUAL
    localparam bit DUAL_HP=1'b1;
    localparam integer LANES=2;
`else
    localparam bit DUAL_HP=1'b0;
    localparam integer LANES=1;
`endif
`ifdef W3_P1
    localparam bit OVERLAP_A=1'b1;
`else
    localparam bit OVERLAP_A=1'b0;
`endif
`ifdef W3_BOARD_P1
    localparam bit BOARD_P1=1'b1;
`else
    localparam bit BOARD_P1=1'b0;
`endif
    bit clk=0,rstn=0,mover_fault=0;
    integer cycles=0;
    logic [LANES-1:0] cmd_valid,cmd_ready,rd_valid,rd_last,rd_ready;
    logic [LANES-1:0] sts_valid,sts_last,sts_keep,sts_ready;
    logic [72*LANES-1:0] cmd;
    logic [64*LANES-1:0] rd_data;
    logic [8*LANES-1:0] rd_keep,sts;
    logic c_cmd_valid,wr_valid,wr_last,c_sts_ready;
    logic [71:0] c_cmd;
    logic [63:0] wr_data;
    logic [7:0] wr_keep;
    logic c_cmd_ready,wr_ready,c_sts_valid,c_sts_keep,c_sts_last;
    logic [7:0] c_sts;
    integer node_id,k_active,za_active;
    logic [7:0] za;
    logic [63:0] generation=0;
    logic [31:0] a_base=32'h00100ff8,b_base=32'h00200fe8;
    bit [63:0] memory_a[0:9727];
    bit [63:0] memory_b[0:58367];
    logic [31:0] golden[0:6143];
    bit read_seen[0:544767];
    bit c_seen[0:6143];
    integer lane_addr[0:1],lane_left[0:1],lane_delay[0:1];
    bit lane_active[0:1],lane_status[0:1];
    integer lane_cmds[0:1],lane_beats[0:1],lane_statuses[0:1],lane_bytes[0:1],lane_short[0:1],lane_gaps[0:1];
    integer read_bytes_total=0,read_pairs=0,a_b_simul=0,p1_a_b0_simul=0,a_bytes_seen=0,b0_bytes_seen=0;
    integer c_addr=0,c_left=0,c_delay=0,c_commands=0,c_beats=0,c_statuses=0,c_bytes=0;
    integer c_short=0,c_data_stalls=0,c_overlap=0,c_nextrow_overlap=0;
    bit c_active=0;
    integer first_read_cmd=-1,last_read_status=-1,first_c_cmd=-1,first_c_data=-1,last_c_data=-1,last_c_status=-1;
    integer start_cycle=-1,pre_program_cycle=-1,read_half=0;
    integer input_done_cycle=-1,done_cycle=-1,irq_cycle=-1,start_issue_cycle=-1;
    integer out_idx,read_idx,read_addr_word,expected_bytes,job_start_cycle;
    integer current_read_is_a[0:1],current_read_panel[0:1];
    integer read_a_cmds[0:1],read_b_cmds[0:1];
    integer last_write_row=-1;
    logic [31:0] scratch;
    logic [31:0] C_BASE=32'h00401ff8;
    `include "matrix_mmio_driver.svh"

`ifdef W3_DUAL
`ifdef W3_P1
`ifdef W3_BOARD_P1
    navigator_matrix_w0_engine #(.PREFETCH_B(1'b1),.QUEUE_C(1'b1),.DUAL_HP(1'b1),.OVERLAP_A(1'b1),.W3_BOARD(1'b1)) dut(.*);
`else
    navigator_matrix_w0_engine #(.PREFETCH_B(1'b1),.QUEUE_C(1'b1),.DUAL_HP(1'b1),.OVERLAP_A(1'b1),.W3_BOARD(1'b0)) dut(.*);
`endif
`else
    navigator_matrix_w0_engine #(.PREFETCH_B(1'b1),.QUEUE_C(1'b1),.DUAL_HP(1'b1),.OVERLAP_A(1'b0),.W3_BOARD(1'b0)) dut(.*);
`endif
`else
    navigator_matrix_w0_engine #(.PREFETCH_B(1'b1),.QUEUE_C(1'b1),.DUAL_HP(1'b0),.OVERLAP_A(1'b0),.W3_BOARD(1'b0)) dut(.*);
`endif

    function automatic [63:0] data_at(input integer addr);
        integer ix;
        begin
            if(addr>=a_base && addr<a_base+(node_id==1 ? 77824 : 20480)) begin
                ix=(addr-a_base)>>3; data_at=memory_a[ix];
            end else if(addr>=b_base && addr<b_base+(node_id==1 ? 466944 : 122880)) begin
                ix=(addr-b_base)>>3; data_at=memory_b[ix];
            end else begin data_at=64'hxxxxxxxxxxxxxxxx; end
        end
    endfunction

    always_comb begin
        for(integer i=0;i<LANES;i=i+1) begin
            cmd_ready[i]=!lane_active[i] && !lane_status[i];
            rd_valid[i]=lane_active[i] && lane_delay[i]==0;
            rd_last[i]=rd_valid[i] && lane_left[i]==8;
            rd_keep[8*i +: 8]=8'hff;
            rd_data[64*i +: 64]=data_at(lane_addr[i]);
            sts_valid[i]=lane_status[i];
            sts_last[i]=lane_status[i];
            sts_keep[i]=lane_status[i];
            sts[8*i +: 8]=8'h85;
        end
    end
    assign wr_ready=(cycles%7)!=0;
    assign c_cmd_ready=!c_active && c_delay==0;
    assign c_sts_valid=(c_delay==1);
    assign c_sts_keep=c_sts_valid;
    assign c_sts_last=c_sts_valid;
    assign c_sts=8'h86;

    logic irq_seen_q=0;
    wire both_read_accept;
`ifdef W3_DUAL
    assign both_read_accept=rd_valid[0]&&rd_ready[0]&&rd_valid[1]&&rd_ready[1];
`else
    assign both_read_accept=1'b0;
`endif
    always @(posedge clk) begin
        irq_seen_q<=irq;
        if(rstn && irq && !irq_seen_q) $display("W3_DIAG state=%0d error=%0d counts=%0d,%0d,%0d,%0d,%0d,%0d",dut.control.state,dut.control.error_code,dut.control.count[0],dut.control.count[1],dut.control.count[2],dut.control.count[3],dut.control.count[4],dut.control.count[5]);
    end
`ifdef W3_RAM_MATRIX
    logic [31:0] capture[0:6143];
    always @(posedge clk) if (rstn && wr_valid && wr_ready) begin
        capture[c_addr/4] <= wr_data[31:0];
        capture[c_addr/4+1] <= wr_data[63:32];
    end
`endif
    always #5 clk=~clk;
    always @(posedge clk) begin
        cycles<=cycles+1;
        if(!rstn) begin
            for(integer i=0;i<2;i=i+1) begin
                lane_active[i]<=0;lane_status[i]<=0;lane_addr[i]<=0;lane_left[i]<=0;lane_delay[i]<=0;
                lane_cmds[i]<=0;lane_beats[i]<=0;lane_statuses[i]<=0;lane_bytes[i]<=0;lane_short[i]<=0;lane_gaps[i]<=0;
                read_a_cmds[i]<=0;read_b_cmds[i]<=0;
            end
            read_bytes_total<=0;read_pairs<=0;a_b_simul<=0;p1_a_b0_simul<=0;a_bytes_seen<=0;b0_bytes_seen<=0;
            c_addr<=0;c_left<=0;c_delay<=0;c_active<=0;c_commands<=0;c_beats<=0;c_statuses<=0;c_bytes<=0;c_short<=0;
            c_data_stalls<=0;c_overlap<=0;c_nextrow_overlap<=0;
            first_read_cmd<=-1;last_read_status<=-1;first_c_cmd<=-1;first_c_data<=-1;last_c_data<=-1;last_c_status<=-1;
            input_done_cycle<=-1;done_cycle<=-1;irq_cycle<=-1;start_cycle<=-1;start_issue_cycle<=-1;last_write_row<=-1;
            for(integer i=0;i<544768;i=i+1) read_seen[i]=0;
            for(integer i=0;i<6144;i=i+1) c_seen[i]=0;
        end else begin
            if(dut.control.start && start_cycle<0) start_cycle<=cycles;
            if(irq && irq_cycle<0) irq_cycle<=cycles;
            if(dut.control.path.input_done && input_done_cycle<0) input_done_cycle<=cycles;
            if(dut.control.done && done_cycle<0) done_cycle<=cycles;
            if(both_read_accept) begin
                read_pairs<=read_pairs+1;
                if(current_read_is_a[0] != current_read_is_a[1]) a_b_simul<=a_b_simul+1;
            end
            if(DUAL_HP && OVERLAP_A && both_read_accept) begin
                if((current_read_is_a[0] && current_read_panel[1]==0) ||
                   (current_read_is_a[1] && current_read_panel[0]==0)) p1_a_b0_simul<=p1_a_b0_simul+1;
            end
            for(integer i=0;i<LANES;i=i+1) begin
                if(lane_active[i] && lane_delay[i]>0) lane_gaps[i]<=lane_gaps[i]+1;
                if(cmd_valid[i] && cmd_ready[i]) begin
                    logic [71:0] c;
                    integer addr,bytes,panelbytes,b_offset,is_a;
                    c=cmd[72*i +: 72];addr=c[63:32];bytes=c[22:0];
                    if(bytes==0 || bytes[2:0]!=0 || addr[11:0]+bytes>4096 || c[71:64]!=5 || c[31:23]!=9'h081)
                        $fatal(1,"W3 bad read command lane=%0d cmd=%h",i,c);
                    if(first_read_cmd<0) first_read_cmd<=cycles;
                    if(addr>=a_base && addr+bytes<=a_base+(node_id==1?77824:20480)) is_a=1;
                    else if(addr>=b_base && addr+bytes<=b_base+(node_id==1?466944:122880)) is_a=0;
                    else $fatal(1,"W3 read command outside descriptors lane=%0d addr=%h bytes=%0d",i,addr,bytes);
                    if(!DUAL_HP && i!=0) $fatal(1,"unexpected lane");
                    if(DUAL_HP) begin
                        if(is_a && i!=0) $fatal(1,"A assigned off HP0");
                        if(!is_a) begin
                            panelbytes=(node_id==1?38912:10240);b_offset=addr-b_base;
                            if((b_offset%panelbytes)+bytes>panelbytes) $fatal(1,"B command crossed panel boundary");
                            if(OVERLAP_A && b_offset<panelbytes) begin
                                if(i!=1 || b_offset+bytes>panelbytes) $fatal(1,"B0 not wholly on HP2");
                            end else if((b_offset%panelbytes)<(panelbytes/2)) begin
                                if(i!=0 || (b_offset%panelbytes)+bytes>(panelbytes/2)) $fatal(1,"B first half not HP0");
                            end else if(i!=1 || (b_offset%panelbytes)+bytes>panelbytes) $fatal(1,"B second half not HP2");
                        end
                    end
                    current_read_is_a[i]=is_a;
                    current_read_panel[i]=is_a ? -1 : ((addr-b_base)/(node_id==1?38912:10240));
                    if(is_a) read_a_cmds[i]<=read_a_cmds[i]+1; else read_b_cmds[i]<=read_b_cmds[i]+1;
                    if(!is_a && !OVERLAP_A && DUAL_HP && a_bytes_seen!=(node_id==1?77824:20480)) $fatal(1,"B began before full A completion");
                    if(!is_a && OVERLAP_A && DUAL_HP && ((addr-b_base)/(node_id==1?38912:10240))>0 && b0_bytes_seen!=(node_id==1?38912:10240)) $fatal(1,"panel 1 began before B0 completion");
                    lane_cmds[i]<=lane_cmds[i]+1;
                    lane_addr[i]<=addr;lane_left[i]<=bytes;lane_active[i]<=1;lane_delay[i]<=0;
                    if(bytes<(node_id==1?4096:4096)) lane_short[i]<=lane_short[i]+1;
                end
                if(rd_valid[i] && rd_ready[i]) begin
                    integer idx;
                    idx=lane_addr[i]-a_base;
                    if(lane_addr[i]>=a_base && lane_addr[i]<a_base+(node_id==1?77824:20480)) begin
                        read_idx=idx;
                    end else if(lane_addr[i]>=b_base && lane_addr[i]<b_base+(node_id==1?466944:122880)) begin
                        read_idx=(node_id==1?77824:20480)+(lane_addr[i]-b_base);
                    end else $fatal(1,"W3 read data address outside span");
                    for(integer b=0;b<8;b=b+1) begin
                        if(read_seen[(read_idx+b)>>3]) $fatal(1,"W3 duplicate read word addr=%h",lane_addr[i]);
                    end
                    read_seen[read_idx>>3]=1;
                    lane_beats[i]<=lane_beats[i]+1;lane_bytes[i]<=lane_bytes[i]+8;read_bytes_total=read_bytes_total+8;
                    if(lane_addr[i]>=a_base && lane_addr[i]<a_base+(node_id==1?77824:20480)) a_bytes_seen=a_bytes_seen+8;
                    else if(lane_addr[i]<b_base+(node_id==1?38912:10240)) b0_bytes_seen=b0_bytes_seen+8;
                    lane_addr[i]<=lane_addr[i]+8;lane_left[i]<=lane_left[i]-8;lane_delay[i]<=read_half?1:0;
                    if(lane_left[i]==8) begin lane_active[i]<=0;lane_status[i]<=1;end
                end
                else if(lane_delay[i]>0) lane_delay[i]<=lane_delay[i]-1;
                if(sts_valid[i] && sts_ready[i]) begin
                    lane_status[i]<=0;lane_statuses[i]<=lane_statuses[i]+1;last_read_status<=cycles;
                end
            end
            if(c_cmd_valid && c_cmd_ready) begin
                integer addr,bytes;
                addr=c_cmd[63:32];bytes=c_cmd[22:0];
                if(c_active || c_delay!=0 || bytes==0 || bytes>64 || bytes[2:0]!=0 ||
                   addr[11:0]+bytes>4096 || c_cmd[71:64]!=6 || c_cmd[31:23]!=9'h081 ||
                   addr<C_BASE || addr+bytes>C_BASE+24576) $fatal(1,"W3 C cmd invalid %h",c_cmd);
                c_addr<=addr-C_BASE;c_left<=bytes;c_active<=1;c_commands<=c_commands+1;
                if(first_c_cmd<0) first_c_cmd<=cycles;
                if(bytes<64) c_short<=c_short+1;
            end
            if(wr_valid && wr_ready) begin
                integer ix;
                if(!c_active || c_left<8 || wr_keep!=8'hff || wr_last!=(c_left==8)) $fatal(1,"W3 C data framing");
                ix=c_addr/4;
                if(ix<0 || ix>6142 || c_seen[ix] || c_seen[ix+1]) $fatal(1,"W3 duplicate/outside C byte offset=%0d",c_addr);
                if(wr_data[31:0]!==golden[ix] || wr_data[63:32]!==golden[ix+1])
                    $fatal(1,"W3 C golden mismatch idx=%0d got=%h,%h expected=%h,%h",ix,wr_data[31:0],wr_data[63:32],golden[ix],golden[ix+1]);
                c_seen[ix]=1;c_seen[ix+1]=1;c_addr<=c_addr+8;c_left<=c_left-8;
                c_beats<=c_beats+1;c_bytes<=c_bytes+8;
                if(first_c_data<0) first_c_data<=cycles;last_c_data<=cycles;
                if(dut.control.path.result_valid && dut.control.path.result_ready) begin
                    c_overlap<=c_overlap+1;
                    if(((dut.control.path.result_row + dut.control.path.result_tag[0]*16)/1)!=(c_addr/768)) c_nextrow_overlap<=c_nextrow_overlap+1;
                end
                if(wr_last) c_active<=0;
            end else if(wr_valid && !wr_ready) c_data_stalls<=c_data_stalls+1;
            if(wr_valid && wr_ready && wr_last) c_delay<=(c_bytes==24568)?32:2;
            else if(c_delay>1) c_delay<=c_delay-1;
            else if(c_delay==1 && c_sts_ready) begin
                c_delay<=0;c_statuses<=c_statuses+1;last_c_status<=cycles;
            end
            if(dut.control.done && done_cycle<0) done_cycle<=cycles;
        end
    end

`ifdef W3_RAM_MATRIX
    localparam int EXPECT_WR=384;
`else
    localparam int EXPECT_WR=390;
`endif
    task load_node(input integer id,input integer k);
        string name;
        integer t0;
        begin
            for(integer z=0;z<544768;z=z+1) read_seen[z]=0;
            for(integer z=0;z<6144;z=z+1) c_seen[z]=0;
            for(integer z=0;z<2;z=z+1) begin lane_active[z]=0;lane_status[z]=0;lane_addr[z]=0;lane_left[z]=0;lane_delay[z]=0;lane_cmds[z]=0;lane_beats[z]=0;lane_statuses[z]=0;lane_bytes[z]=0;lane_short[z]=0;lane_gaps[z]=0;read_a_cmds[z]=0;read_b_cmds[z]=0;current_read_is_a[z]=0;current_read_panel[z]=-1;end
            read_bytes_total=0;read_pairs=0;a_b_simul=0;p1_a_b0_simul=0;a_bytes_seen=0;b0_bytes_seen=0;
            c_addr=0;c_left=0;c_delay=0;c_active=0;c_commands=0;c_beats=0;c_statuses=0;c_bytes=0;c_short=0;c_data_stalls=0;c_overlap=0;c_nextrow_overlap=0;
            first_read_cmd=-1;last_read_status=-1;first_c_cmd=-1;first_c_data=-1;last_c_data=-1;last_c_status=-1;input_done_cycle=-1;done_cycle=-1;irq_cycle=-1;start_cycle=-1;start_issue_cycle=-1;pre_program_cycle=cycles;last_write_row=-1;
            node_id=id;k_active=k;za_active=(id==1)?114:1;za=za_active[7:0];generation=id;
`ifdef W3_RAM_MATRIX
            generation=(id==2)?1:2;
            a_base=(id==2)?32'h08401000:32'h08801000;
            b_base=(id==2)?32'h08501000:32'h08901000;
            C_BASE=(id==2)?32'h08601000:32'h08a01000;
`endif
            if(id==1) begin
                $readmemh("p1.a.hex",memory_a,0,9727);$readmemh("p1.b.hex",memory_b,0,58367);$readmemh("p1.c.hex",golden);
            end else begin
                $readmemh("p2.a.hex",memory_a,0,2559);$readmemh("p2.b.hex",memory_b,0,15359);$readmemh("p2.c.hex",golden);
            end
            program_job(id);
            start_issue_cycle=cycles;
`ifdef W3_RAM_MATRIX
            mm_expect(28,id);mm_expect(32,generation);mm_expect(36,0);
            mm_expect(40,a_base);mm_expect(44,b_base);mm_expect(48,C_BASE);mm_expect(52,za);
            start_issue_cycle=cycles;
            mm_write(16,1);
`else
            mm_write(16,1);mm_write(16,1,2);mm_write(32,99,2);
            mm_expect(20,1);mm_expect(32,id);
`endif
            t0=cycles;
            wait(irq);@(negedge clk);
            mm_expect(20,2);mm_expect(24,0);mm_expect(64,(id==1)?544768:143360);mm_expect(68,24576);
            mm_expect(72,0);mm_expect(76,0);mm_expect(80,24*k);mm_expect(60,EXPECT_WR);mm_expect(56,lane_cmds[0]+lane_cmds[1]);
            if(read_bytes_total!=(id==1?544768:143360) || c_bytes!=24576 || c_commands!=EXPECT_WR || c_statuses!=EXPECT_WR || c_beats!=3072)
                $fatal(1,"W3 totals node=%0d reads=%0d C bytes=%0d cmds=%0d sts=%0d beats=%0d",id,read_bytes_total,c_bytes,c_commands,c_statuses,c_beats);
            for(integer q=0;q<6144;q=q+1) if(!c_seen[q]) $fatal(1,"W3 missing C index=%0d",q);
            for(integer q=0;q<(id==1?544768:143360)/8;q=q+1) if(!read_seen[q]) $fatal(1,"W3 missing input word=%0d",q);
            for(integer i=0;i<LANES;i=i+1) begin
                if(lane_cmds[i]!=lane_statuses[i] || lane_bytes[i]!=lane_beats[i]*8)
                    $fatal(1,"W3 lane ledger lane=%0d cmds=%0d sts=%0d bytes=%0d beats=%0d",i,lane_cmds[i],lane_statuses[i],lane_bytes[i],lane_beats[i]);
                if(lane_gaps[i]!=(read_half ? lane_beats[i]-lane_cmds[i] : 0))
                    $fatal(1,"W3 read pacing lane=%0d half=%0d gaps=%0d expected=%0d",i,read_half,lane_gaps[i],read_half ? lane_beats[i]-lane_cmds[i] : 0);
            end
            if(!OVERLAP_A && DUAL_HP && a_b_simul!=0) $fatal(1,"P0 unexpectedly overlapped A/B");
            if(OVERLAP_A && DUAL_HP && p1_a_b0_simul==0) $fatal(1,"P1 lacked HP0 A/HP2 B0 same-cycle data");
`ifdef W3_RAM_MATRIX
            if (lane_cmds[0]!=(id==2?27:80) || lane_cmds[1]!=(id==2?25:70) ||
                lane_bytes[0]!=(id==2?76800:291840) || lane_bytes[1]!=(id==2?66560:252928))
                $fatal(1,"W3 aligned lane ledger");
            mm_expect(96,32'h00010001);
            for (integer j=0;j<10;j=j+1) begin
                logic [31:0] raw;
                mm_read(56+j*4,raw);
                $display("W3_COUNT idx=%0d raw=%0d",j,raw);
            end
            mm_write(16,4);mm_expect(20,0);mm_expect(24,0);mm_expect(96,32'h00010000);
            $writememh("c-observed.hex",capture);
`else
            mm_write(16,4);mm_expect(20,0);mm_write(16,4,2);
`endif
            $display("W3_METRIC node=%0d cfg=%0d overlap_a=%0d pace=%0d cycles=%0d pre_program=%0d start=%0d start_issue=%0d irq=%0d first_read=%0d last_read_sts=%0d first_c_cmd=%0d first_c_data=%0d last_c_data=%0d last_c_sts=%0d done=%0d read_bytes=%0d lane_cmds=%0d,%0d lane_beats=%0d,%0d lane_sts=%0d,%0d lane_short=%0d,%0d lane_gaps=%0d,%0d read_pairs=%0d a_b_simul=%0d p1_a_b0=%0d c_cmds=%0d c_bytes=%0d c_sts=%0d c_stalls=%0d c_overlap=%0d c_nextrow_overlap=%0d",
                id,DUAL_HP,OVERLAP_A,read_half,irq_cycle-start_cycle,pre_program_cycle,start_cycle,start_issue_cycle,irq_cycle,first_read_cmd,last_read_status,first_c_cmd,first_c_data,last_c_data,last_c_status,done_cycle,read_bytes_total,lane_cmds[0],lane_cmds[1],lane_beats[0],lane_beats[1],lane_statuses[0],lane_statuses[1],lane_short[0],lane_short[1],lane_gaps[0],lane_gaps[1],read_pairs,a_b_simul,p1_a_b0_simul,c_commands,c_bytes,c_statuses,c_data_stalls,c_overlap,c_nextrow_overlap);
            $display("W3_RESULT node=%0d checked_int32=6144 all_match=1",id);
        end
    endtask

    initial begin
        if($test$plusargs("W3_READ_HALF")) read_half=1;
        repeat(5) @(negedge clk);rstn=1;repeat(5) @(negedge clk);
        mm_expect(0,32'h4d4a5631);
`ifdef W3_BOARD_P1
        mm_expect(4,32'hf6060003);mm_expect(8,32'hf6064301);mm_expect(12,1);
        $display("W3_IDENTITY board_p1=1 magic=%08x build=%08x config=%08x abi=%0d",32'h4d4a5631,32'hf6060003,32'hf6064301,1);
`else
        mm_expect(4,32'hf6060002);mm_expect(8,32'hf6064001);mm_expect(12,1);
        $display("W3_IDENTITY board_p1=0 magic=%08x build=%08x config=%08x abi=%0d",32'h4d4a5631,32'hf6060002,32'hf6064001,1);
`endif
`ifdef W3_RAM_MATRIX
        if (!BOARD_P1 || !OVERLAP_A || !DUAL_HP) $fatal(1,"RAM requires W3-P1 board identity");
        mm_expect(20,0);mm_expect(24,0);mm_expect(72,0);mm_expect(76,0);mm_expect(96,32'h00010000);
        if ($test$plusargs("W3_RAM_OUT")) load_node(1,2432);
        else load_node(2,640);
        $display("W3_RAM_PASS jobs=1 private_c_words=6144");
`else
        mm_write(0,0,2);mm_expect(96,{16'h0001,15'b0,irq});mm_write(96,32'hffffffff,2);
        load_node(1,2432);load_node(2,640);
        $display("W3_PASS cfg=%0d overlap_a=%0d board_p1=%0d nodes=2 private_c_words=12288",DUAL_HP,OVERLAP_A,BOARD_P1);
`endif
        $finish;
    end
    initial #10000000 $fatal(1,"W3 global watchdog");
endmodule
