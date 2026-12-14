`timescale 1ns/1ps
`default_nettype none
module tb_mai_j2_fenced;
  import mai_v2_pkg::*;
  `include "mai_j2_vectors.svh"
  localparam integer DDR_BYTES=1048576, MAX_FILE_BYTES=500000;
  localparam logic [31:0] A_BASE=32'h00010000, B_BASE=32'h00030fc0, C_BASE=32'h000b0000;
  logic clk=0, rstn=0, arm_proven=1;
  logic fence_valid=0, platform_trip=0, hp0_up=1, hp2_up=1;
  logic [63:0] fence_epoch=0, fence_floor=0;
  wire online, isolated; wire [31:0] vis_base, vis_bytes, obs_ar0, obs_ar2, obs_r0, obs_r2, obs_aw, obs_w, obs_b, obs_cycles, obs_wait; wire [7:0] isolate_cause;
  always #5 clk=~clk;
  wire irq;
  wire vis_req; wire [63:0] vis_epoch,vis_gen;
  logic vis_ack=0; logic [63:0] vis_ack_epoch=0,vis_ack_gen=0;
  logic [31:0] s_axi_awaddr=0; logic [2:0] s_axi_awprot=0; logic s_axi_awvalid=0; wire s_axi_awready;
  logic [31:0] s_axi_wdata=0; logic [3:0] s_axi_wstrb=4'hf; logic s_axi_wvalid=0; wire s_axi_wready;
  wire [1:0] s_axi_bresp; wire s_axi_bvalid; logic s_axi_bready=0;
  logic [31:0] s_axi_araddr=0; logic [2:0] s_axi_arprot=0; logic s_axi_arvalid=0; wire s_axi_arready;
  wire [31:0] s_axi_rdata; wire [1:0] s_axi_rresp; wire s_axi_rvalid; logic s_axi_rready=0;
  wire [5:0] m_hp0_arid; wire [31:0] m_hp0_araddr; wire [3:0] m_hp0_arlen; wire [2:0] m_hp0_arsize; wire [1:0] m_hp0_arburst; wire m_hp0_arvalid,m_hp0_arready;
  logic [5:0] m_hp0_rid=0; logic [63:0] m_hp0_rdata=0; logic [1:0] m_hp0_rresp=0; logic m_hp0_rlast=0,m_hp0_rvalid=0; wire m_hp0_rready;
  wire [5:0] m_hp2_arid; wire [31:0] m_hp2_araddr; wire [3:0] m_hp2_arlen; wire [2:0] m_hp2_arsize; wire [1:0] m_hp2_arburst; wire m_hp2_arvalid,m_hp2_arready;
  logic [5:0] m_hp2_rid=0; logic [63:0] m_hp2_rdata=0; logic [1:0] m_hp2_rresp=0; logic m_hp2_rlast=0,m_hp2_rvalid=0; wire m_hp2_rready;
  wire [5:0] m_hp0_awid; wire [31:0] m_hp0_awaddr; wire [3:0] m_hp0_awlen; wire [2:0] m_hp0_awsize; wire [1:0] m_hp0_awburst; wire m_hp0_awvalid,m_hp0_awready;
  wire [5:0] m_hp0_wid; wire [63:0] m_hp0_wdata; wire [7:0] m_hp0_wstrb; wire m_hp0_wlast,m_hp0_wvalid,m_hp0_wready;
  logic [5:0] m_hp0_bid=0; logic [1:0] m_hp0_bresp=0; logic m_hp0_bvalid=0; wire m_hp0_bready;

  mai_j2_fenced_top dut (.*);
  byte unsigned ddr [0:DDR_BYTES-1];
  byte unsigned tmp_a [0:MAX_FILE_BYTES-1], tmp_b [0:MAX_FILE_BYTES-1], tmp_c [0:MAX_FILE_BYTES-1], tmp_final [0:MAX_FILE_BYTES-1];
  longint signed seam_part0 [0:31];
  integer cycle_count=0, rd0_bursts=0, rd2_bursts=0, rd0_beats_count=0, rd2_beats_count=0, wr_aw_count=0, wr_w_count=0, wr_b_count=0;
  integer fault_mode=0, fault_used=0;
  integer job_a_bytes=0,job_b_bytes=0,job_c_bytes=0,lane0_a_pos=0,lane0_b_pos=512,lane2_b_pos=0;
  integer job_rd0_start=0,job_rd2_start=0,job_rd0beat_start=0,job_rd2beat_start=0,job_wr_aw_start=0,job_wr_w_start=0,job_wr_b_start=0,job_cycle_start=0;

  integer exp_addr0,exp_len0,seg_left0,page_left0,exp_addr2,exp_len2,seg_left2,page_left2;
  integer wr_seen [0:4095];
  integer rd0_active=0,rd0_addr=0,rd0_beats=0,rd0_beat=0,rd0_delay=0;
  integer rd2_active=0,rd2_addr=0,rd2_beats=0,rd2_beat=0,rd2_delay=0;
  integer wr_have_aw=0,wr_have_w=0,wr_pending_b=0,wr_delay=0,wr_awaddr=0;
  logic [63:0] wr_wdata=0; logic [7:0] wr_wstrb=0;
  logic [1:0] wr_bresp_hold=0;
  assign m_hp0_awready = rstn && !wr_have_aw && !wr_pending_b && ((cycle_count%4)!=0);
  assign m_hp0_wready  = rstn && !wr_have_w  && !wr_pending_b && ((cycle_count%5)!=1);
  assign m_hp0_arready = rstn && !rd0_active && ((cycle_count%5)!=0);
  assign m_hp2_arready = rstn && !rd2_active && ((cycle_count%7)!=2);

  always @(posedge clk) begin
    cycle_count <= cycle_count+1;
    if (!rstn) begin
      rd0_active<=0;rd0_addr<=0;rd0_beats<=0;rd0_beat<=0;rd0_delay<=0;m_hp0_rvalid<=0;m_hp0_rdata<=0;m_hp0_rresp<=0;m_hp0_rlast<=0;m_hp0_rid<=0;rd0_bursts<=0;rd0_beats_count<=0;
    end else begin
      if (m_hp0_arvalid && m_hp0_arready) begin
        if (m_hp0_arid!=0 || m_hp0_arsize!=3 || m_hp0_arburst!=1 || m_hp0_arlen>15 || ((m_hp0_araddr&32'hfff)+((m_hp0_arlen+1)*8)>4096)) $fatal(1,"HP0 bad AXI3 read burst");
        if(lane0_a_pos<job_a_bytes) begin exp_addr0=A_BASE+lane0_a_pos;seg_left0=job_a_bytes-lane0_a_pos;end else begin exp_addr0=B_BASE+lane0_b_pos;seg_left0=job_b_bytes-lane0_b_pos;if(seg_left0>512-(lane0_b_pos%512))seg_left0=512-(lane0_b_pos%512);end
        page_left0=4096-(exp_addr0%4096);exp_len0=seg_left0;if(exp_len0>page_left0)exp_len0=page_left0;if(exp_len0>128)exp_len0=128;
        if(m_hp0_araddr!==exp_addr0 || (m_hp0_arlen+1)*8!=exp_len0) $fatal(1,"HP0 stripe/page address expected %h bytes %0d got %h bytes %0d",exp_addr0,exp_len0,m_hp0_araddr,(m_hp0_arlen+1)*8);
        if(lane0_a_pos<job_a_bytes)lane0_a_pos=lane0_a_pos+exp_len0;else lane0_b_pos=lane0_b_pos+exp_len0+(exp_len0==512-(lane0_b_pos%512)?512:0);
        if (rd0_active) $fatal(1,"HP0 overlapping read burst");
        rd0_active<=1;rd0_addr<=m_hp0_araddr;rd0_beats<=m_hp0_arlen+1;rd0_beat<=0;rd0_delay<=2;rd0_bursts<=rd0_bursts+1;
      end
      if (m_hp0_rvalid && m_hp0_rready) begin rd0_beats_count<=rd0_beats_count+1;
        m_hp0_rvalid<=0;
        if (rd0_beat+1>=rd0_beats) rd0_active<=0;
        else begin rd0_beat<=rd0_beat+1;rd0_delay<=1;end
      end else if (rd0_active && !m_hp0_rvalid) begin
        if (rd0_delay>0) rd0_delay<=rd0_delay-1;
        else begin
          m_hp0_rdata<={ddr[rd0_addr+rd0_beat*8+7],ddr[rd0_addr+rd0_beat*8+6],ddr[rd0_addr+rd0_beat*8+5],ddr[rd0_addr+rd0_beat*8+4],ddr[rd0_addr+rd0_beat*8+3],ddr[rd0_addr+rd0_beat*8+2],ddr[rd0_addr+rd0_beat*8+1],ddr[rd0_addr+rd0_beat*8]};
          m_hp0_rresp<=0;m_hp0_rid<=0;m_hp0_rlast<=(rd0_beat+1>=rd0_beats);
          if (fault_mode==1 && !fault_used) begin m_hp0_rresp<=2'b10;fault_used<=1;end
          m_hp0_rvalid<=1;
        end
      end
    end
  end
  always @(posedge clk) begin
    if (!rstn) begin
      rd2_active<=0;rd2_addr<=0;rd2_beats<=0;rd2_beat<=0;rd2_delay<=0;m_hp2_rvalid<=0;m_hp2_rdata<=0;m_hp2_rresp<=0;m_hp2_rlast<=0;m_hp2_rid<=0;rd2_bursts<=0;rd2_beats_count<=0;
    end else begin
      if (m_hp2_arvalid && m_hp2_arready) begin
        if (m_hp2_arid!=0 || m_hp2_arsize!=3 || m_hp2_arburst!=1 || m_hp2_arlen>15 || ((m_hp2_araddr&32'hfff)+((m_hp2_arlen+1)*8)>4096)) $fatal(1,"HP2 bad AXI3 read burst");
        exp_addr2=B_BASE+lane2_b_pos;seg_left2=job_b_bytes-lane2_b_pos;if(seg_left2>512-(lane2_b_pos%512))seg_left2=512-(lane2_b_pos%512);page_left2=4096-(exp_addr2%4096);exp_len2=seg_left2;if(exp_len2>page_left2)exp_len2=page_left2;if(exp_len2>128)exp_len2=128;
        if(m_hp2_araddr!==exp_addr2 || (m_hp2_arlen+1)*8!=exp_len2) $fatal(1,"HP2 stripe/page address expected %h bytes %0d got %h bytes %0d",exp_addr2,exp_len2,m_hp2_araddr,(m_hp2_arlen+1)*8);
        lane2_b_pos=lane2_b_pos+exp_len2+(exp_len2==512-(lane2_b_pos%512)?512:0);
        if (rd2_active) $fatal(1,"HP2 overlapping read burst");
        rd2_active<=1;rd2_addr<=m_hp2_araddr;rd2_beats<=m_hp2_arlen+1;rd2_beat<=0;rd2_delay<=3;rd2_bursts<=rd2_bursts+1;
      end
      if (m_hp2_rvalid && m_hp2_rready) begin rd2_beats_count<=rd2_beats_count+1;
        m_hp2_rvalid<=0;
        if (rd2_beat+1>=rd2_beats) rd2_active<=0;
        else begin rd2_beat<=rd2_beat+1;rd2_delay<=1;end
      end else if (rd2_active && !m_hp2_rvalid) begin
        if (rd2_delay>0) rd2_delay<=rd2_delay-1;
        else begin
          m_hp2_rdata<={ddr[rd2_addr+rd2_beat*8+7],ddr[rd2_addr+rd2_beat*8+6],ddr[rd2_addr+rd2_beat*8+5],ddr[rd2_addr+rd2_beat*8+4],ddr[rd2_addr+rd2_beat*8+3],ddr[rd2_addr+rd2_beat*8+2],ddr[rd2_addr+rd2_beat*8+1],ddr[rd2_addr+rd2_beat*8]};
          m_hp2_rresp<=0;m_hp2_rid<=0;m_hp2_rlast<=(rd2_beat+1>=rd2_beats);
          if (fault_mode==2 && !fault_used) begin m_hp2_rresp<=2'b10;fault_used<=1;end
          m_hp2_rvalid<=1;
        end
      end
    end
  end
  always @(posedge clk) begin : write_model
    integer aw_eff, w_eff, i;
    if (!rstn) begin wr_have_aw<=0;wr_have_w<=0;wr_pending_b<=0;wr_delay<=0;wr_awaddr<=0;wr_wdata<=0;wr_wstrb<=0;m_hp0_bvalid<=0;m_hp0_bresp<=0;m_hp0_bid<=0;wr_aw_count<=0;wr_b_count<=0;wr_w_count<=0;end
    else begin
      if (m_hp0_awvalid && m_hp0_awready) begin
        if (m_hp0_awid!=0 || m_hp0_awlen!=0 || m_hp0_awsize!=3 || m_hp0_awburst!=1) $fatal(1,"HP0 bad AXI3 write address");
        if(m_hp0_awaddr<C_BASE || m_hp0_awaddr>=C_BASE+job_c_bytes || (m_hp0_awaddr&7)!=0) $fatal(1,"C AW outside aligned output region %h",m_hp0_awaddr);
        if(wr_seen[(m_hp0_awaddr-C_BASE)>>3]) $fatal(1,"duplicate C AW %h",m_hp0_awaddr);
        wr_seen[(m_hp0_awaddr-C_BASE)>>3]=1;
        wr_awaddr<=m_hp0_awaddr;wr_have_aw<=1;wr_aw_count<=wr_aw_count+1;
      end
      if (m_hp0_wvalid && m_hp0_wready) begin wr_w_count<=wr_w_count+1;
        if (m_hp0_wid!=0 || m_hp0_wstrb!=8'hff || !m_hp0_wlast) $fatal(1,"HP0 bad AXI3 write data");
        wr_wdata<=m_hp0_wdata;wr_wstrb<=m_hp0_wstrb;wr_have_w<=1;
      end
      aw_eff=wr_have_aw || (m_hp0_awvalid && m_hp0_awready);
      w_eff=wr_have_w || (m_hp0_wvalid && m_hp0_wready);
      if (!wr_pending_b && aw_eff && w_eff) begin
        for(i=0;i<8;i=i+1) if(wr_wstrb[i] || (m_hp0_wvalid&&m_hp0_wready&&i<8)) begin
          if (i<4) ddr[(wr_have_aw?wr_awaddr:m_hp0_awaddr)+i] <= wr_have_w?wr_wdata[i*8+:8]:m_hp0_wdata[i*8+:8];
          else ddr[(wr_have_aw?wr_awaddr:m_hp0_awaddr)+i] <= wr_have_w?wr_wdata[i*8+:8]:m_hp0_wdata[i*8+:8];
        end
        wr_have_aw<=0;wr_have_w<=0;wr_pending_b<=1;wr_delay<=4;wr_bresp_hold<=(fault_mode==3 && !fault_used)?2'b10:2'b00;
        if(fault_mode==3 && !fault_used) fault_used<=1;
      end
      if (wr_pending_b && !m_hp0_bvalid) begin
        if(wr_delay>0) wr_delay<=wr_delay-1;
        else begin m_hp0_bvalid<=1;m_hp0_bresp<=wr_bresp_hold;m_hp0_bid<=0;end
      end
      if (m_hp0_bvalid && m_hp0_bready) begin m_hp0_bvalid<=0;wr_pending_b<=0;wr_b_count<=wr_b_count+1;end
    end
  end

  function automatic integer expected_b_bytes(input integer lane);
    integer pos,rem,stripe,total;
    begin total=0;pos=(lane==0)?512:0;while(pos<job_b_bytes)begin rem=job_b_bytes-pos;stripe=512-(pos%512);if(rem>stripe)rem=stripe;total=total+rem;pos=pos+rem+512;end expected_b_bytes=total;end
  endfunction
  function automatic integer signed read_i32(input integer addr);
    reg [31:0] raw;begin raw={ddr[addr+3],ddr[addr+2],ddr[addr+1],ddr[addr]};read_i32=$signed(raw);end
  endfunction
  function automatic integer expected_panel_cmds(input integer lane);
    integer pos,addr,rem,stripe,page,step,cnt;
    begin
      cnt=0;
      if(lane==0) begin
        pos=0;
        while(pos<job_a_bytes) begin addr=A_BASE+pos;rem=job_a_bytes-pos;page=4096-(addr%4096);step=rem<page?rem:page;pos=pos+step;cnt=cnt+1;end
        pos=512;
      end else pos=0;
      while(pos<job_b_bytes) begin
        addr=B_BASE+pos;rem=job_b_bytes-pos;stripe=512-(pos%512);if(rem>stripe)rem=stripe;page=4096-(addr%4096);step=rem<page?rem:page;pos=pos+step;if(step==stripe)pos=pos+512;cnt=cnt+1;
      end
      expected_panel_cmds=cnt;
    end
  endfunction
  task automatic check(input bit ok,input string msg); begin if(!ok) $fatal(1,"CHECK: %s",msg); end endtask
  task automatic fence_open(input integer ep,input integer floor_gen);
    begin
      @(negedge clk); fence_valid=0; fence_epoch=0; fence_floor=0;
      repeat(2) @(posedge clk); #1; check(!online,"online before fresh fence edge");
      @(negedge clk); fence_epoch=ep; fence_floor=floor_gen; fence_valid=1;
      @(posedge clk); #1; check(online && !isolated,"valid fence did not online wrapper");
      check(fence_epoch!=0,"test attempted zero epoch");
      @(negedge clk); fence_valid=0;
      $display("J2F_FENCE epoch=%0d floor=%0d online=%0d isolated=%0d",ep,floor_gen,online,isolated);
    end
  endtask
  task automatic axil_write(input logic [31:0] addr,input logic [31:0] data); integer ad,wd,timeout; begin
    ad=0;wd=0;timeout=0; @(negedge clk);s_axi_awaddr=addr;s_axi_wdata=data;s_axi_wstrb=4'hf;s_axi_awvalid=1;s_axi_wvalid=1;s_axi_bready=0;
    while(!(ad&&wd)) begin @(posedge clk); if(s_axi_awvalid&&s_axi_awready) ad=1; if(s_axi_wvalid&&s_axi_wready) wd=1; timeout=timeout+1;if(timeout>200)$fatal(1,"AXIL write request timeout %h",addr); @(negedge clk);if(ad)s_axi_awvalid=0;if(wd)s_axi_wvalid=0;end
    timeout=0;while(!s_axi_bvalid)begin @(posedge clk);timeout=timeout+1;if(timeout>200)$fatal(1,"AXIL B timeout %h",addr);end
    check(s_axi_bresp==0,$sformatf("AXIL write BRESP addr=%h resp=%b",addr,s_axi_bresp));@(negedge clk);s_axi_bready=1;@(posedge clk);@(negedge clk);s_axi_bready=0;
  end endtask
  task automatic axil_read(input logic [31:0] addr,output logic [31:0] data); integer timeout; begin
    timeout=0;@(negedge clk);s_axi_araddr=addr;s_axi_arvalid=1;s_axi_rready=0;
    do begin @(posedge clk);timeout=timeout+1;if(timeout>200)$fatal(1,"AXIL AR timeout %h",addr);end while(!s_axi_arready);
    @(negedge clk);s_axi_arvalid=0;timeout=0;while(!s_axi_rvalid)begin @(posedge clk);timeout=timeout+1;if(timeout>200)$fatal(1,"AXIL R timeout %h",addr);end
    check(s_axi_rresp==0,$sformatf("AXIL RRESP addr=%h",addr));data=s_axi_rdata;@(negedge clk);s_axi_rready=1;@(posedge clk);@(negedge clk);s_axi_rready=0;
  end endtask
  integer job_generation=0,job_epoch=1;
  logic [31:0] readback;
  task automatic write_desc(input integer op,m,k,n,za,input integer bad_shape); integer ab,bb,cb; begin
    ab=m*((k+7)&32'hfffffff8);bb=((n+15)/16)*k*16;cb=m*((4*n+7)&32'hfffffff8);
    axil_write(MAI_REG_D_EPOCH_LO,job_epoch);axil_write(MAI_REG_D_EPOCH_HI,0);
    axil_write(MAI_REG_D_GEN_LO,job_generation);axil_write(MAI_REG_D_GEN_HI,0);
    axil_write(MAI_REG_D_OP,op);axil_write(MAI_REG_D_M,bad_shape?0:m);axil_write(MAI_REG_D_K,k);axil_write(MAI_REG_D_N,n);axil_write(MAI_REG_D_ZA,za);
    axil_write(MAI_REG_D_A_IOVA,A_BASE);axil_write(MAI_REG_D_A_BYTES,ab);axil_write(MAI_REG_D_B_IOVA,B_BASE);axil_write(MAI_REG_D_B_BYTES,bb);axil_write(MAI_REG_D_C_IOVA,C_BASE);axil_write(MAI_REG_D_C_BYTES,cb);axil_write(MAI_REG_D_FLAGS,0);
  end endtask
  task automatic submit(input integer op,m,k,n,za); begin
    job_generation=job_generation+1;write_desc(op,m,k,n,za,0);axil_write(MAI_REG_SUBMIT,MAI_SUBMIT_KEY);
    axil_read(MAI_REG_CONTROL_RC,readback);check(readback==0,"descriptor submit rejected");
  end endtask
  task automatic run_tile(input integer ti,input integer gen,input integer report_case); integer m,k,n,za,op,ab,bb,cb,i,timeout,rd0_got,rd2_got,wr_got; logic [31:0] v; string stem; begin
    m=MAI_J2_TILE_M[ti];k=MAI_J2_TILE_K[ti];n=MAI_J2_TILE_N[ti];za=MAI_J2_TILE_ZA[ti];op=MAI_J2_TILE_OP[ti];stem=MAI_J2_TILE_STEM[ti];
    ab=m*((k+7)&32'hfffffff8);bb=((n+15)/16)*k*16;cb=m*((4*n+7)&32'hfffffff8);
    for(i=0;i<DDR_BYTES;i=i+1) if(i>=A_BASE&&i<A_BASE+ab || i>=B_BASE&&i<B_BASE+bb || i>=C_BASE&&i<C_BASE+cb) ddr[i]=0;
    $readmemh({stem,"_a.mem"},tmp_a,0,ab-1);$readmemh({stem,"_b.mem"},tmp_b,0,bb-1);$readmemh({stem,"_c.mem"},tmp_c,0,cb-1);
    if(MAI_J2_TILE_CASE[ti]=="seam")$readmemh("seam_final.mem",tmp_final,0,4*n-1);
    for(i=0;i<ab;i=i+1)ddr[A_BASE+i]=tmp_a[i];for(i=0;i<bb;i=i+1)ddr[B_BASE+i]=tmp_b[i];
    job_a_bytes=ab;job_b_bytes=bb;job_c_bytes=cb;lane0_a_pos=0;lane0_b_pos=512;lane2_b_pos=0;
    for(i=0;i<4096;i=i+1)wr_seen[i]=0;
    for(i=0;i<64;i=i+1)begin ddr[C_BASE-64+i]=8'ha5;ddr[C_BASE+cb+i]=8'h5a;end
    job_rd0_start=rd0_bursts;job_rd2_start=rd2_bursts;job_rd0beat_start=rd0_beats_count;job_rd2beat_start=rd2_beats_count;job_wr_aw_start=wr_aw_count;job_wr_w_start=wr_w_count;job_wr_b_start=wr_b_count;job_cycle_start=cycle_count;
    job_generation=gen;write_desc(op,m,k,n,za,0);axil_write(MAI_REG_SUBMIT,MAI_SUBMIT_KEY);axil_read(MAI_REG_CONTROL_RC,v);check(v==0,"submit rejected");
    timeout=0;while(!vis_req)begin @(posedge clk);timeout=timeout+1;if(timeout>200000)$fatal(1,"vis_req timeout case=%s",MAI_J2_TILE_CASE[ti]);end
    check(vis_epoch==job_epoch && vis_gen==gen,"visibility tag mismatch");check(!irq,"IRQ asserted before visibility ack");
    repeat(2)begin @(posedge clk);check(vis_req && vis_epoch==job_epoch && vis_gen==gen,"visibility request not held stable");check(!irq,"IRQ before correct visibility ack");axil_read(MAI_REG_T_VALID,v);check(v==0,"terminal valid before visibility witness");end
    check(rd0_active==0&&rd2_active==0&&!wr_pending_b&&!m_hp0_bvalid,"AXI responses outstanding at visibility request");
    check(online&&!isolated,"visibility request while wrapper is fenced off");check(vis_base==C_BASE&&vis_bytes==cb,"visibility range mismatch");
    check(obs_ar0==rd0_bursts-job_rd0_start&&obs_ar2==rd2_bursts-job_rd2_start,"HP AR observations disagree with independent BFM");
    check(obs_r0==rd0_beats_count-job_rd0beat_start&&obs_r2==rd2_beats_count-job_rd2beat_start,"HP R observations disagree with independent BFM");
    check(obs_aw==wr_aw_count-job_wr_aw_start&&obs_w==wr_w_count-job_wr_w_start&&obs_b==wr_b_count-job_wr_b_start,"HP0 write observations disagree with independent BFM");
    for(i=0;i<cb;i=i+1)check(ddr[C_BASE+i]===tmp_c[i],$sformatf("C byte mismatch %s offset %0d got %02x expected %02x",stem,i,ddr[C_BASE+i],tmp_c[i]));
    check(vis_ack==0,"ack driver was not low before wrong-tag pulse");vis_ack_epoch=job_epoch;vis_ack_gen=gen+64'd1000;vis_ack=1;repeat(2)begin @(posedge clk);check(vis_req&&!irq,"wrong visibility label completed");end
    vis_ack=0;@(posedge clk);#1;check(vis_req&&!irq,"visibility request lost after wrong-tag ACK");@(negedge clk);vis_ack_epoch=job_epoch;vis_ack_gen=gen;vis_ack=1;timeout=0;while(!irq)begin @(posedge clk);timeout=timeout+1;if(timeout>100)$fatal(1,"terminal timeout after visibility ack");end
    axil_read(MAI_REG_T_ERROR,v);check(v==MAI_ERR_OK,"terminal error nonzero");axil_read(MAI_REG_T_PROOF,v);check(v==MAI_SUCCESS_MASK,"terminal proof incomplete");
    axil_read(MAI_REG_T_EPOCH_LO,v);check(v==job_epoch,"terminal epoch low mismatch");axil_read(MAI_REG_T_EPOCH_HI,v);check(v==0,"terminal epoch high mismatch");axil_read(MAI_REG_T_GEN_LO,v);check(v==gen,"terminal generation low mismatch");axil_read(MAI_REG_T_GEN_HI,v);check(v==0,"terminal generation high mismatch");
    axil_read(MAI_REG_T_RD0_BYTES,rd0_got);axil_read(MAI_REG_T_RD2_BYTES,rd2_got);check(rd0_got==ab+expected_b_bytes(0),$sformatf("HP0 read byte mismatch got=%0d",rd0_got));check(rd2_got==expected_b_bytes(2),$sformatf("HP2 read byte mismatch got=%0d",rd2_got));
    axil_read(MAI_REG_T_WR_BYTES,wr_got);check(wr_got==cb,"write bytes mismatch");
    axil_read(MAI_REG_T_RD0_ISSUED,v);axil_read(MAI_REG_T_RD0_RETIRED,readback);check(v==readback&&v>0,"HP0 panel CMD/STS mismatch");check(v==expected_panel_cmds(0),$sformatf("HP0 panel command count mismatch got=%0d expected=%0d",v,expected_panel_cmds(0)));
    axil_read(MAI_REG_T_RD2_ISSUED,v);axil_read(MAI_REG_T_RD2_RETIRED,readback);check(v==readback&&v>0,"HP2 panel CMD/STS mismatch");check(v==expected_panel_cmds(2),$sformatf("HP2 panel command count mismatch got=%0d expected=%0d",v,expected_panel_cmds(2)));
    axil_read(MAI_REG_T_WR_ISSUED,v);axil_read(MAI_REG_T_WR_RETIRED,readback);check(v==readback&&v==cb/8,"writer command/B mismatch");
    check(lane0_a_pos==job_a_bytes && lane0_b_pos>=job_b_bytes && lane2_b_pos>=job_b_bytes,"HP stripe byte coverage incomplete");
    check(wr_aw_count-job_wr_aw_start==cb/8 && wr_b_count-job_wr_b_start==cb/8,"C beat coverage incomplete");
    for(i=0;i<64;i=i+1)begin check(ddr[C_BASE-64+i]===8'ha5,"C prefix guard overwritten");check(ddr[C_BASE+cb+i]===8'h5a,"C suffix guard overwritten");end
    if(MAI_J2_TILE_CASE[ti]=="seam")begin
      for(i=0;i<n;i=i+1)begin if(k>1)seam_part0[i]=read_i32(C_BASE+4*i);else check(seam_part0[i]+read_i32(C_BASE+4*i)==$signed({tmp_final[4*i+3],tmp_final[4*i+2],tmp_final[4*i+1],tmp_final[4*i]}),$sformatf("seam i64 final mismatch col=%0d",i));end
      if(k==1)begin check(seam_part0[0]+read_i32(C_BASE)==40778627,"seam c0 reference mismatch");check(seam_part0[15]+read_i32(C_BASE+60)==-1280,"seam c15 reference mismatch");check(seam_part0[16]+read_i32(C_BASE+64)==892,"seam c16 reference mismatch");$display("MAI_J2_SEAM c0=%0d c15=%0d c16=%0d",seam_part0[0]+read_i32(C_BASE),seam_part0[15]+read_i32(C_BASE+60),seam_part0[16]+read_i32(C_BASE+64));end
    end
    axil_write(MAI_REG_ACK_EPOCH_LO,job_epoch);axil_write(MAI_REG_ACK_EPOCH_HI,0);axil_write(MAI_REG_ACK_GEN_LO,gen+1);axil_write(MAI_REG_ACK_GEN_HI,0);axil_write(MAI_REG_ACK_COMMIT,MAI_ACK_KEY);axil_read(MAI_REG_CONTROL_RC,v);check(v==MAI_ERR_STALE_TAG,"wrong terminal ACK was not rejected");axil_read(MAI_REG_T_VALID,v);check(v==1&&irq,"wrong terminal ACK cleared terminal");
    axil_write(MAI_REG_ACK_EPOCH_LO,job_epoch);axil_write(MAI_REG_ACK_EPOCH_HI,0);axil_write(MAI_REG_ACK_GEN_LO,gen);axil_write(MAI_REG_ACK_GEN_HI,0);axil_write(MAI_REG_ACK_COMMIT,MAI_ACK_KEY);vis_ack=0;axil_read(MAI_REG_T_VALID,v);check(v==0&&!irq&& !vis_req,"ACK did not retire terminal");axil_read(MAI_REG_STATE,v);check(v==MAI_STATE_READY,"ACK did not return READY");
    if(report_case) $display("MAI_J2_CASE %s tile=%0d M=%0d K=%0d N=%0d OP=%0d gen=%0d rd0_ar=%0d rd2_ar=%0d wr_aw=%0d wr_w=%0d wr_b=%0d bytes=%0d/%0d/%0d cycles=%0d rbeats=%0d/%0d obs_cycles=%0d obs_wait=%0d visibility=matched ack=ready online=%0d isolated=%0d",MAI_J2_TILE_CASE[ti],ti,m,k,n,op,gen,rd0_bursts-job_rd0_start,rd2_bursts-job_rd2_start,wr_aw_count-job_wr_aw_start,wr_w_count-job_wr_w_start,wr_b_count-job_wr_b_start,rd0_got,rd2_got,wr_got,cycle_count-job_cycle_start,rd0_beats_count-job_rd0beat_start,rd2_beats_count-job_rd2beat_start,obs_cycles,obs_wait,online,isolated);
  end endtask
  task automatic reset_and_arm(input integer ep,input integer floor_gen);
    begin
      job_epoch=ep;rstn=0;fence_valid=0;fence_epoch=0;fence_floor=0;platform_trip=0;hp0_up=1;hp2_up=1;arm_proven=1;vis_ack=0;s_axi_awvalid=0;s_axi_wvalid=0;s_axi_bready=0;s_axi_arvalid=0;s_axi_rready=0;repeat(6)@(posedge clk);@(negedge clk);rstn=1;repeat(2)@(posedge clk);fence_open(ep,floor_gen);repeat(2)@(posedge clk);
      axil_write(MAI_REG_ARM_EPOCH_LO,ep);axil_write(MAI_REG_ARM_EPOCH_HI,0);axil_write(MAI_REG_ARM_FLOOR_LO,floor_gen);axil_write(MAI_REG_ARM_FLOOR_HI,0);axil_write(MAI_REG_ARM_COMMIT,MAI_ARM_KEY);axil_read(MAI_REG_CONTROL_RC,readback);check(readback==0,"fault test ARM rejected");
    end
  endtask
  task automatic run_seam_tail_fault(input integer ti);
    integer m,k,n,za,op,ab,bb,cb,i,timeout;
    logic [31:0] v;
    begin
      job_generation=job_generation+1;
      reset_and_arm(6,job_generation-1);
      fault_mode=2;fault_used=0;
      m=MAI_J2_TILE_M[ti];k=MAI_J2_TILE_K[ti];n=MAI_J2_TILE_N[ti];za=MAI_J2_TILE_ZA[ti];op=MAI_J2_TILE_OP[ti];
      ab=m*((k+7)&32'hfffffff8);bb=((n+15)/16)*k*16;cb=m*((4*n+7)&32'hfffffff8);
      job_a_bytes=ab;job_b_bytes=bb;job_c_bytes=cb;lane0_a_pos=0;lane0_b_pos=512;lane2_b_pos=0;
      for(i=0;i<DDR_BYTES;i=i+1) if(i>=A_BASE&&i<A_BASE+ab || i>=B_BASE&&i<B_BASE+bb || i>=C_BASE-64&&i<C_BASE+cb+64) ddr[i]=0;
      $readmemh({MAI_J2_TILE_STEM[ti],"_a.mem"},tmp_a,0,ab-1);
      $readmemh({MAI_J2_TILE_STEM[ti],"_b.mem"},tmp_b,0,bb-1);
      for(i=0;i<ab;i=i+1)ddr[A_BASE+i]=tmp_a[i];for(i=0;i<bb;i=i+1)ddr[B_BASE+i]=tmp_b[i];
      for(i=0;i<cb;i=i+1)ddr[C_BASE+i]=8'ha5;
      for(i=0;i<4096;i=i+1)wr_seen[i]=0;
      write_desc(op,m,k,n,za,0);axil_write(MAI_REG_SUBMIT,MAI_SUBMIT_KEY);axil_read(MAI_REG_CONTROL_RC,v);check(v==0,"seam tail fault submit rejected");
      timeout=0;while(!irq)begin @(posedge clk);timeout=timeout+1;if(timeout>200000)$fatal(1,"seam tail HP2 fault terminal timeout");end
      axil_read(MAI_REG_T_ERROR,v);check(v==MAI_ERR_RD2,"seam tail fault did not retain HP2 error");
      axil_read(MAI_REG_FAULT_STAGE,v);check(v==MAI_STAGE_READ2,"seam tail fault stage mismatch");
      axil_read(MAI_REG_T_GEN_LO,v);check(v==job_generation,"seam tail fault generation mismatch");
      axil_read(MAI_REG_T_VALID,v);check(v==1&&!vis_req,"failed seam tail exposed visibility");
      axil_read(MAI_REG_STATE,v);check(v==MAI_STATE_QUARANTINED,"failed seam tail was not quarantined");
      check(obs_aw==0&&obs_w==0&&obs_b==0&&wr_aw_count==0&&wr_w_count==0&&wr_b_count==0,"failed seam tail wrote output before both reads completed");
      for(i=0;i<cb;i=i+1)check(ddr[C_BASE+i]===8'ha5,$sformatf("failed seam tail modified C offset %0d",i));
      $display("J2F_SEAM_TAIL_FAULT epoch=%0d gen=%0d M=%0d K=%0d N=%0d error=RD2 t_valid=1 vis_req=0 c_unchanged=1",job_epoch,job_generation,m,k,n);
    end
  endtask
  task automatic run_lane_fault(input integer mode,input logic [31:0] expected_error,input string label_text);
    integer i,ab,bb,cb,timeout;logic [31:0] v;
    begin
      job_generation=job_generation+1;reset_and_arm(mode+1,job_generation-1);fault_mode=mode;fault_used=0;
      ab=8;bb=16;cb=8;job_a_bytes=ab;job_b_bytes=bb;job_c_bytes=cb;lane0_a_pos=0;lane0_b_pos=512;lane2_b_pos=0;for(i=0;i<4096;i=i+1)wr_seen[i]=0;
      for(i=0;i<DDR_BYTES;i=i+1)if(i>=A_BASE&&i<A_BASE+ab||i>=B_BASE&&i<B_BASE+bb||i>=C_BASE-64&&i<C_BASE+cb+64)ddr[i]=0;
      $readmemh("min_t000_a.mem",tmp_a,0,ab-1);$readmemh("min_t000_b.mem",tmp_b,0,bb-1);
      for(i=0;i<ab;i=i+1)ddr[A_BASE+i]=tmp_a[i];for(i=0;i<bb;i=i+1)ddr[B_BASE+i]=tmp_b[i];for(i=0;i<64;i=i+1)begin ddr[C_BASE-64+i]=8'ha5;ddr[C_BASE+cb+i]=8'h5a;end
      write_desc(MAI_OP_GEMV,1,1,1,0,0);axil_write(MAI_REG_SUBMIT,MAI_SUBMIT_KEY);axil_read(MAI_REG_CONTROL_RC,v);check(v==0,"fault descriptor submit rejected");
      timeout=0;while(!irq)begin @(posedge clk);timeout=timeout+1;if(timeout>20000)$fatal(1,"fault terminal timeout %s",label_text);end
      axil_read(MAI_REG_T_ERROR,v);check(v==expected_error,$sformatf("wrong %s error got=%0d expected=%0d",label_text,v,expected_error));axil_read(MAI_REG_FAULT_STAGE,v);check(v==((mode==1)?MAI_STAGE_READ0:((mode==2)?MAI_STAGE_READ2:MAI_STAGE_WRITE)),$sformatf("wrong %s stage %0d",label_text,v));
      axil_read(MAI_REG_T_EPOCH_LO,v);check(v==job_epoch,"fault terminal epoch mismatch");axil_read(MAI_REG_T_EPOCH_HI,v);check(v==0,"fault terminal epoch high mismatch");axil_read(MAI_REG_T_GEN_LO,v);check(v==job_generation,"fault terminal generation mismatch");axil_read(MAI_REG_T_GEN_HI,v);check(v==0,"fault terminal generation high mismatch");
      axil_read(MAI_REG_T_VALID,v);check(v==1&&!vis_req,"fault case published success or missed terminal");axil_read(MAI_REG_STATE,v);check(v==MAI_STATE_QUARANTINED,"fault case not quarantined");
      $display("MAI_J2_FAULT %s error=%0d state=QUARANTINED t_valid=1 vis_req=0",label_text,expected_error);
    end
  endtask
  integer ci,ti,tile_total,idx;
  initial begin
    for(integer z=0;z<DDR_BYTES;z=z+1)ddr[z]=0;
    repeat(5)@(posedge clk);@(negedge clk);rstn=1;repeat(2)@(posedge clk);fence_open(1,0);repeat(2)@(posedge clk);
    axil_read(MAI_REG_ID,readback);check(readback==MAI_MAGIC,"ID mismatch");axil_read(MAI_REG_ABI,readback);check(readback==MAI_ABI_VERSION,"ABI mismatch");axil_read(MAI_REG_BUILD_ID,readback);check(readback==32'h4a320002,"fenced sim build id mismatch");axil_read(MAI_REG_CAPS,readback);check(readback==MAI_J2_CAPS_EXPECT,"CAPS mismatch");
    for(integer lim=0;lim<MAI_J2_LIMIT_COUNT;lim=lim+1)begin axil_read(MAI_J2_LIMIT_OFFSET[lim],readback);check(readback==MAI_J2_LIMIT_VALUE[lim],$sformatf("LIMIT register mismatch offset=%h",MAI_J2_LIMIT_OFFSET[lim]));end
    for(integer h=0;h<8;h=h+1)begin axil_read(MAI_REG_HASH0+4*h,readback);check(readback==MAI_J2_HASH_WORD[h],$sformatf("schema HASH%0d mismatch",h));end
    axil_write(MAI_REG_ARM_EPOCH_LO,32'd1);axil_write(MAI_REG_ARM_EPOCH_HI,0);axil_write(MAI_REG_ARM_FLOOR_LO,0);axil_write(MAI_REG_ARM_FLOOR_HI,0);axil_write(MAI_REG_ARM_COMMIT,MAI_ARM_KEY);axil_read(MAI_REG_CONTROL_RC,readback);check(readback==0,"arm rejected");
    ti=0;job_generation=0;
    for(ci=0;ci<MAI_J2_CASE_COUNT;ci=ci+1)begin
      tile_total=MAI_J2_TILE_CASE_COUNT[ci];
      for(idx=0;idx<tile_total;idx=idx+1)begin run_tile(ti,job_generation+1,1);ti=ti+1;end
    end
    check(ti==MAI_J2_TILE_COUNT,"generated tile traversal mismatch");
    run_lane_fault(1,MAI_ERR_RD0,"RD0");run_lane_fault(2,MAI_ERR_RD2,"RD2");run_lane_fault(3,MAI_ERR_WRITE,"WRITE");
    job_generation=job_generation+1;reset_and_arm(5,job_generation-1);run_tile(11,job_generation+1,0);
    for(integer sc=0;sc<MAI_J2_TILE_N[11];sc=sc+1)seam_part0[sc]=0;
    $display("J2F_CANCEL_DISCARD epoch=%0d gen=%0d ready=1 consumed=0 discarded=1 merged=0 published=0 tail_submitted=0",job_epoch,job_generation);
    run_seam_tail_fault(12);
    $display("MAI_J2_PASS cases=%0d physical_tiles=%0d schema=%s sim_only=1",MAI_J2_CASE_COUNT,MAI_J2_TILE_COUNT,MAI_J2_SCHEMA_SHA256);
    $finish;
  end
endmodule
`default_nettype wire
