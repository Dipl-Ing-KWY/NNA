`timescale 1ns/1ps
module tb_navigator_w3_hp2;
  logic clk=0, rstn=0;
  always #5 clk=~clk;

  logic req_valid=0, cancel=0, cmd_ready;
  logic [31:0] base_addr=32'h00001fe8, byte_count=4160;
  wire req_ready, committed, offline, cmd_valid;
  wire [71:0] cmd;
  wire rd_ready, sts_ready;
  wire mv_cmd_ready, mv_sts_valid, mv_sts_last;
  wire [7:0] mv_sts_data;
  wire [0:0] mv_sts_keep;
  wire mv_tvalid, mv_tlast;
  wire [7:0] mv_tkeep;
  wire [63:0] mv_tdata;
  wire payload_ready;
  logic sts_valid, sts_last;
  logic [7:0] sts, rd_keep;
  logic [63:0] rd_data;
  logic rd_valid, rd_last;

  matrix_w0_panel_read #(.PREDECODE_LAST(1'b1)) reader(
    .clk,.rstn,.cancel,.req_valid,.base_addr,.byte_count,.req_ready,.committed,.offline,
    .cmd_valid,.cmd_ready,.cmd,.rd_valid,.rd_last,.rd_keep,.rd_data,.rd_ready,
    .sts_valid,.sts_last,.sts_keep(mv_sts_keep[0]),.sts,.sts_ready,
    .payload_ready,.payload_valid(),.payload(),.reject_now()
  );

  wire mover_arready, mover_rvalid, mover_rlast, mover_rready;
  wire [63:0] mover_rdata;
  wire [1:0] mover_rresp;
  wire arvalid, tready;
  wire [31:0] araddr;
  wire [7:0] arlen;
  wire [2:0] arsize;
  wire [1:0] arburst;
  wire [5:0] arid;
  wire [2:0] arprot;
  wire [3:0] arcache, aruser;
  wire mover_err;
  wire mem_arready;
  wire [31:0] mem_araddr;
  wire [3:0] mem_arlen;
  wire [5:0] mem_arid, mem_rid;
  wire [2:0] mem_arsize;
  wire [1:0] mem_arburst;
  wire mem_arvalid, mem_rready;
  logic mem_rvalid=0, mem_rlast=0;
  logic [63:0] mem_rdata=0;
  logic [1:0] mem_rresp=0;
  logic [5:0] response_id=0;
  logic [31:0] mem_addr;
  integer mem_left=0, cycle=0, cmd_count=0, sts_count=0, payload_count=0;
  assign mem_arready=rstn && mem_left==0 && !mem_rvalid;
  assign mem_rid=response_id;
  integer physical_bytes=0, ar_count=0;
  integer r_stall_count=0, stream_stall_count=0;
  integer stall_left=0, stall_window_cycles=0, stall_ar_count=0, stall_r_count=0, stall_r_stall_count=0;
  integer stall_quiet_cycles=0, last_ar_window_cycle=-1, last_r_window_cycle=-1;
  logic stall_window_started=0, stall_window_done=0;
  logic require_rstall=0;
  logic stream_stalled=0, r_stalled=0;
  logic [63:0] held_stream_data, held_rdata;
  logic [7:0] held_stream_keep;
  logic held_stream_last, held_rvalid_last;
  logic [1:0] held_rresp;
  logic [31:0] expected_ar_addr=32'h00001fe8;
  logic [31:0] expected_addr;
  logic [31:0] expected_btt;
  logic [63:0] expected_word;
  logic request_seen=0, commit_seen=0;
  logic error_test=0, slverr_injected=0, mover_err_seen=0, bad_sts_seen=0;
  integer slverr_beats=0;
  logic [7:0] first_sts_data=0;
  logic first_sts_keep=0, first_sts_last=0;
  integer mover_err_first_cycle=-1, offline_first_cycle=-1, bad_sts_first_cycle=-1;

  assign cmd_ready=mv_cmd_ready;
  assign rd_valid=mv_tvalid;
  assign rd_data=mv_tdata;
  assign rd_keep=mv_tkeep;
  assign rd_last=mv_tlast;
  assign sts_valid=mv_sts_valid;
  assign sts=mv_sts_data;
  assign sts_last=mv_sts_last;
  assign payload_ready=(stall_left==0) && cycle[1:0]!=2'b01 && cycle[2:0]!=3'b110;
  assign tready=rd_ready;

`ifdef W3_HP2_WITH_BRIDGE
  wire [31:0] bridge_m_araddr;
  wire [3:0] bridge_m_arlen;
  wire [5:0] bridge_m_arid;
  wire [2:0] bridge_m_arsize;
  wire [1:0] bridge_m_arburst;
  wire bridge_m_arvalid;
  navigator_ps_hp2_axi_0 hp2_axi_bridge(
    .ACLK(clk),.ARESETN(rstn),.S00_ACLK(clk),.S00_ARESETN(rstn),.M00_ACLK(clk),.M00_ARESETN(rstn),
    .S00_AXI_araddr(araddr),.S00_AXI_arburst(arburst),.S00_AXI_arcache(arcache),.S00_AXI_arid(arid),
    .S00_AXI_arlen(arlen),.S00_AXI_arprot(arprot),.S00_AXI_arready(mover_arready),
    .S00_AXI_arsize(arsize),.S00_AXI_aruser(aruser),.S00_AXI_arvalid(arvalid),
    .S00_AXI_rdata(mover_rdata),.S00_AXI_rlast(mover_rlast),.S00_AXI_rready(mover_rready),
    .S00_AXI_rresp(mover_rresp),.S00_AXI_rvalid(mover_rvalid),
    .M00_AXI_araddr(bridge_m_araddr),.M00_AXI_arburst(bridge_m_arburst),.M00_AXI_arcache(),
    .M00_AXI_arid(bridge_m_arid),.M00_AXI_arlen(bridge_m_arlen),.M00_AXI_arlock(),
    .M00_AXI_arprot(),.M00_AXI_arqos(),.M00_AXI_arready(mem_arready),.M00_AXI_arsize(bridge_m_arsize),
    .M00_AXI_arvalid(bridge_m_arvalid),.M00_AXI_rdata(mem_rdata),.M00_AXI_rid(mem_rid),
    .M00_AXI_rlast(mem_rlast),.M00_AXI_rready(mem_rready),.M00_AXI_rresp(mem_rresp),.M00_AXI_rvalid(mem_rvalid)
  );
  assign mem_araddr=bridge_m_araddr;
  assign mem_arlen=bridge_m_arlen;
  assign mem_arid=bridge_m_arid;
  assign mem_arsize=bridge_m_arsize;
  assign mem_arburst=bridge_m_arburst;
  assign mem_arvalid=bridge_m_arvalid;
`else
  assign mover_arready=mem_arready;
  assign mover_rdata=mem_rdata;
  assign mover_rresp=mem_rresp;
  assign mover_rlast=mem_rlast;
  assign mover_rvalid=mem_rvalid;
  assign mem_rready=mover_rready;
  assign mem_araddr=araddr;
  assign mem_arlen=arlen[3:0];
  assign mem_arid=arid;
  assign mem_arsize=arsize;
  assign mem_arburst=arburst;
  assign mem_arvalid=arvalid;
`endif

  navigator_ps_hp2_mover_0 mover(
    .m_axi_mm2s_aclk(clk),.m_axi_mm2s_aresetn(rstn),.mm2s_err(mover_err),
    .m_axis_mm2s_cmdsts_aclk(clk),.m_axis_mm2s_cmdsts_aresetn(rstn),
    .s_axis_mm2s_cmd_tvalid(cmd_valid),.s_axis_mm2s_cmd_tready(mv_cmd_ready),.s_axis_mm2s_cmd_tdata(cmd),
    .m_axis_mm2s_sts_tvalid(mv_sts_valid),.m_axis_mm2s_sts_tready(sts_ready),
    .m_axis_mm2s_sts_tdata(mv_sts_data),.m_axis_mm2s_sts_tkeep(mv_sts_keep),.m_axis_mm2s_sts_tlast(mv_sts_last),
    .m_axi_mm2s_arid(arid),.m_axi_mm2s_araddr(araddr),.m_axi_mm2s_arlen(arlen),.m_axi_mm2s_arsize(arsize),
    .m_axi_mm2s_arburst(arburst),.m_axi_mm2s_arprot(arprot),.m_axi_mm2s_arcache(arcache),.m_axi_mm2s_aruser(aruser),
    .m_axi_mm2s_arvalid(arvalid),.m_axi_mm2s_arready(mover_arready),.m_axi_mm2s_rdata(mover_rdata),.m_axi_mm2s_rresp(mover_rresp),
    .m_axi_mm2s_rlast(mover_rlast),.m_axi_mm2s_rvalid(mover_rvalid),.m_axi_mm2s_rready(mover_rready),
    .m_axis_mm2s_tdata(mv_tdata),.m_axis_mm2s_tkeep(mv_tkeep),.m_axis_mm2s_tlast(mv_tlast),
    .m_axis_mm2s_tvalid(mv_tvalid),.m_axis_mm2s_tready(tready)
  );

  always @(posedge clk) begin
    cycle <= cycle+1;
    if(!rstn) begin
      mem_rvalid<=0; mem_rlast<=0; mem_rresp<=0; mem_rdata<=0; mem_left<=0; mem_addr<=0; response_id<=0;
      cmd_count<=0; sts_count<=0; payload_count<=0; physical_bytes<=0; ar_count<=0; expected_ar_addr<=32'h00001fe8;
      r_stall_count<=0; stream_stall_count<=0;
      stall_left<=0; stall_window_cycles<=0; stall_ar_count<=0; stall_r_count<=0; stall_r_stall_count<=0;
      stall_quiet_cycles<=0; last_ar_window_cycle<=-1; last_r_window_cycle<=-1;
      stall_window_started<=0; stall_window_done<=0; stream_stalled<=0; r_stalled<=0;
      slverr_injected<=0; mover_err_seen<=0; bad_sts_seen<=0; slverr_beats<=0;
      first_sts_data<=0; first_sts_keep<=0; first_sts_last<=0;
      mover_err_first_cycle<=-1; offline_first_cycle<=-1; bad_sts_first_cycle<=-1;
    end else begin
      if(!error_test && mover_err) $fatal(1,"unexpected transient mm2s_err in normal SF case");
      if(mover_err) begin
        mover_err_seen<=1;
        if(mover_err_first_cycle<0) mover_err_first_cycle<=cycle;
      end
      if(offline && offline_first_cycle<0) offline_first_cycle<=cycle;
      if(stream_stalled && (!mv_tvalid || mv_tdata!==held_stream_data || mv_tkeep!==held_stream_keep || mv_tlast!==held_stream_last))
        $fatal(1,"AXIS MM2S payload changed while stalled");
      stream_stalled<=mv_tvalid && !tready;
      if(mv_tvalid && !tready) begin
        held_stream_data<=mv_tdata; held_stream_keep<=mv_tkeep; held_stream_last<=mv_tlast;
      end
      if(r_stalled && (!mem_rvalid || mem_rdata!==held_rdata || mem_rresp!==held_rresp || mem_rlast!==held_rvalid_last))
        $fatal(1,"AXI R payload changed while stalled");
      r_stalled<=mem_rvalid && !mem_rready;
      if(mem_rvalid && !mem_rready) begin held_rdata<=mem_rdata; held_rresp<=mem_rresp; held_rvalid_last<=mem_rlast; end
      if(stall_left>0) begin
        stall_left<=stall_left-1;
        stall_window_cycles<=stall_window_cycles+1;
        if(mem_arvalid && mem_arready) begin
          stall_ar_count<=stall_ar_count+1;
          last_ar_window_cycle<=stall_window_cycles+1;
        end
        if(mem_rvalid && mem_rready) begin
          stall_r_count<=stall_r_count+1;
          last_r_window_cycle<=stall_window_cycles+1;
        end
        if(mem_rvalid && !mem_rready) stall_r_stall_count<=stall_r_stall_count+1;
        if(mem_arready && !mem_arvalid && mem_left==0 && !mem_rvalid)
          stall_quiet_cycles<=stall_quiet_cycles+1;
        else stall_quiet_cycles<=0;
        if(stall_left==1) stall_window_done<=1;
      end
      // Single outstanding AXI memory responder; hold R fields until handshake.
      if(mem_arvalid && mem_arready) begin
        if(mem_arsize!==3 || mem_arburst!==1 || mem_arid!==0 ||
           mem_araddr[2:0]!=0 || mem_araddr[11:0]+((mem_arlen+1)*8)>4096)
          $fatal(1,"illegal HP2 AXI3 AR addr=%h len=%0d id=%0d",mem_araddr,mem_arlen,mem_arid);
        mem_left <= mem_arlen+1; mem_addr<=mem_araddr; response_id<=mem_arid; ar_count<=ar_count+1;
        if(mem_araddr!==expected_ar_addr) $fatal(1,"non-contiguous AR expected=%h got=%h",expected_ar_addr,mem_araddr);
        expected_ar_addr<=expected_ar_addr+(mem_arlen+1)*8;
      end
      if(arvalid && mover_arready) begin
        if(arsize!==3 || arlen>15 || araddr[2:0]!=0 || araddr[11:0]+((arlen+1)*8)>4096)
          $fatal(1,"illegal HP2 AXI4 AR addr=%h len=%0d size=%0d",araddr,arlen,arsize);
      end
      if(!mem_rvalid && mem_left>0 && cycle%4!=0) begin
        mem_rvalid<=1; mem_rdata<={32'hdada0000 ^ mem_addr,32'hbeef0000 ^ mem_addr};
        mem_rlast<=mem_left==1;
        mem_rresp<=(error_test && !slverr_injected) ? 2'b10 : 2'b00;
      end
      if(mem_rvalid && mem_rready) begin
        if(mem_rresp==2'b10) begin slverr_injected<=1; slverr_beats<=slverr_beats+1; end
        mem_rvalid<=0; physical_bytes<=physical_bytes+8; mem_addr<=mem_addr+8;
        mem_left<=mem_left-1;
      end
      if(mem_rvalid && !mem_rready) r_stall_count<=r_stall_count+1;
      if(mv_tvalid && !tready) stream_stall_count<=stream_stall_count+1;
      if(cmd_valid && cmd_ready) begin
        case(cmd_count)
          0: begin expected_addr=32'h1fe8; expected_btt=24; end
          1: begin expected_addr=32'h2000; expected_btt=4096; end
          2: begin expected_addr=32'h3000; expected_btt=40; end
          default: $fatal(1,"extra read command");
        endcase
        if(cmd[71:64]!==8'h05 || cmd[63:32]!==expected_addr || cmd[31:24]!==8'h40 ||
           cmd[23]!==1'b1 || cmd[22:13]!==10'b0 || cmd[12:0]!==expected_btt)
          $fatal(1,"CMD[%0d] mismatch %h",cmd_count,cmd);
        if(cmd_count==1) begin
          stall_window_started<=1;
          stall_left<=2000;
        end
        cmd_count<=cmd_count+1;
      end
      if(mv_tvalid && tready) begin
        expected_word={32'hdada0000 ^ base_addr,32'hbeef0000 ^ base_addr};
        if(mv_tkeep!==8'hff || mv_tdata!==expected_word)
          $fatal(1,"payload mismatch idx=%0d got=%h expected=%h keep=%h",payload_count,mv_tdata,expected_word,mv_tkeep);
        base_addr<=base_addr+8;
        payload_count<=payload_count+1;
      end
      if(mv_sts_valid && sts_ready) begin
        if(sts_count==0) begin
          first_sts_data<=mv_sts_data;
          first_sts_keep<=mv_sts_keep[0];
          first_sts_last<=mv_sts_last;
        end
        if(mv_sts_data!==8'h85 || mv_sts_keep!==1'b1 || !mv_sts_last) begin
          bad_sts_seen<=1;
          if(bad_sts_first_cycle<0) bad_sts_first_cycle<=cycle;
          if(!error_test)
            $fatal(1,"bad STS data=%h keep=%b last=%b",mv_sts_data,mv_sts_keep,mv_sts_last);
        end
        sts_count<=sts_count+1;
      end
      if(committed) begin
        if(commit_seen) $fatal(1,"duplicate commit");
        commit_seen<=1;
      end
      if(cycle>50000) $fatal(1,"timeout cmd=%0d sts=%0d payload=%0d ar=%0d",cmd_count,sts_count,payload_count,ar_count);
    end
  end

  initial begin
    error_test=$test$plusargs("SLVERR");
    require_rstall=$test$plusargs("REQUIRE_RSTALL");
    if(error_test && require_rstall) $fatal(1,"SLVERR and REQUIRE_RSTALL modes are mutually exclusive");
    repeat(8) @(posedge clk); rstn<=1;
    wait(req_ready); @(posedge clk); req_valid<=1;
    @(posedge clk); req_valid<=0; request_seen<=1;
    if(error_test) begin
      wait(mover_err_seen || sts_count>0 || offline);
      repeat(64) @(posedge clk);
      $display("HP2_IP_SLVERR_OBS cmd=%0d sts=%0d sts_data=%02h sts_keep=%0d sts_last=%0d bad_sts=%0d bad_sts_cycle=%0d mover_err=%0d mover_err_cycle=%0d offline=%0d offline_cycle=%0d commit=%0d slverr_beats=%0d payload=%0d",cmd_count,sts_count,first_sts_data,first_sts_keep,first_sts_last,bad_sts_seen,bad_sts_first_cycle,mover_err_seen,mover_err_first_cycle,offline,offline_first_cycle,commit_seen,slverr_beats,payload_count);
      if(!request_seen || !slverr_injected || slverr_beats!=1 || !(mover_err_seen || bad_sts_seen) || !offline || cmd_count!=1 || commit_seen)
        $fatal(1,"SLVERR isolation failed injected=%b beats=%0d err=%b bad_sts=%b offline=%b cmd=%0d commit=%b",slverr_injected,slverr_beats,mover_err_seen,bad_sts_seen,offline,cmd_count,commit_seen);
      $display("HP2_IP_SLVERR_PASS cmd=%0d sts=%0d sts_data=%02h sts_keep=%0d sts_last=%0d bad_sts=%0d mover_err=%0d offline=%0d commit=%0d slverr_beats=%0d",cmd_count,sts_count,first_sts_data,first_sts_keep,first_sts_last,bad_sts_seen,mover_err_seen,offline,commit_seen,slverr_beats);
      $finish;
    end
    wait(commit_seen); wait(stall_window_done); repeat(4) @(posedge clk);
    if(!request_seen || !stall_window_started || stall_window_cycles!=2000 || stall_quiet_cycles<300 ||
       stall_ar_count==0 || stall_ar_count>=32 || stall_r_count==0 || stall_r_count>=512 ||
       offline || mover_err || cmd_count!=3 || sts_count!=3 || payload_count!=520 || physical_bytes!=4160 ||
       ar_count!=34 || (require_rstall && stall_r_stall_count==0) || stream_stall_count==0)
      $fatal(1,"count mismatch cmd=%0d sts=%0d payload=%0d bytes=%0d ar=%0d rstall=%0d tstall=%0d window=%0d war=%0d wr=%0d wstall=%0d offline=%b",cmd_count,sts_count,payload_count,physical_bytes,ar_count,r_stall_count,stream_stall_count,stall_window_cycles,stall_ar_count,stall_r_count,stall_r_stall_count,offline);
    $display("HP2_IP_PASS cmd=%0d sts=%0d payload=%0d bytes=%0d ar=%0d rstall=%0d tstall=%0d window=%0d war=%0d wr=%0d wstall=%0d quiet=%0d last_ar=%0d last_r=%0d cycles=%0d strict_rstall=%0d",cmd_count,sts_count,payload_count,physical_bytes,ar_count,r_stall_count,stream_stall_count,stall_window_cycles,stall_ar_count,stall_r_count,stall_r_stall_count,stall_quiet_cycles,last_ar_window_cycle,last_r_window_cycle,cycle,require_rstall);
    $finish;
  end
endmodule
