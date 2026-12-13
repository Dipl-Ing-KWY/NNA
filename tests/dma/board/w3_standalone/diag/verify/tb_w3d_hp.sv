`timescale 1ns/1ps
module tb_w3d_hp;
  reg clk=0; always #5 clk=~clk;
  reg rstn=0, active=0, clear=0, ffn3=1, halt=0;
  reg [71:0] rcmd=0, wcmd=0;
  reg rcmd_valid=0, wcmd_valid=0;
  wire rcmd_ready, wcmd_ready;
  wire [63:0] rd_data; wire rd_valid, rd_last; reg rd_ready=0;
  wire [7:0] rsts; wire rsts_valid; reg rsts_ready=0;
  wire [31:0] araddr; wire [3:0] arlen; wire arvalid; reg arready=0;
  reg [63:0] rdata=0; reg rvalid=0, rlast=0; reg [1:0] rresp=0; reg [5:0] rid=0; wire rready;
  wire ridle, rfault; wire [31:0] rbeats,rbursts,rcommands;
  reg [63:0] wr_data=0; reg [7:0] wr_keep=0; reg wr_valid=0,wr_last=0; wire wr_ready;
  wire [7:0] wsts; wire wsts_valid; reg wsts_ready=0;
  wire [31:0] awaddr; wire awvalid; reg awready=0;
  wire [63:0] wdata; wire wvalid,wlast; reg wready=0;
  reg bvalid=0; reg [5:0] bid=0; reg [1:0] bresp=0; wire bready;
  wire widle,wfault; wire [31:0] wbeats,wbursts,wcommands;
  reg [31:0] base_addr; integer expected_words=0, seen_words=0;
  integer seed=32'h4d595df4; integer i,j,n,timeout,burst_beats,got;
  reg [31:0] burst_addr; reg [63:0] expected_data;
  reg [71:0] tmpcmd;
  integer write_seen=0, aw_seen=0;
  reg stall_ar=0;
  reg stall_aw=0, force_rd_stall=0;

  w3d_read #(.LANE(0)) u_r(
    .clk(clk),.rstn(rstn),.active(active),.clear(clear),.ffn3(ffn3),.halt(halt),
    .cmd(rcmd),.cmd_valid(rcmd_valid),.cmd_ready(rcmd_ready),
    .rd_data(rd_data),.rd_valid(rd_valid),.rd_last(rd_last),.rd_ready(rd_ready),
    .sts(rsts),.sts_valid(rsts_valid),.sts_ready(rsts_ready),
    .araddr(araddr),.arlen(arlen),.arvalid(arvalid),.arready(arready),
    .rdata(rdata),.rvalid(rvalid),.rlast(rlast),.rresp(rresp),.rid(rid),.rready(rready),
    .idle(ridle),.fault(rfault),.beats(rbeats),.bursts(rbursts),.commands(rcommands));
  w3d_write u_w(
    .clk(clk),.rstn(rstn),.active(active),.clear(clear),.ffn3(ffn3),.halt(halt),
    .cmd(wcmd),.cmd_valid(wcmd_valid),.cmd_ready(wcmd_ready),
    .wr_data(wr_data),.wr_keep(wr_keep),.wr_valid(wr_valid),.wr_last(wr_last),.wr_ready(wr_ready),
    .sts(wsts),.sts_valid(wsts_valid),.sts_ready(wsts_ready),
    .awaddr(awaddr),.awvalid(awvalid),.awready(awready),
    .wdata(wdata),.wvalid(wvalid),.wlast(wlast),.wready(wready),
    .bvalid(bvalid),.bid(bid),.bresp(bresp),.bready(bready),
    .idle(widle),.fault(wfault),.beats(wbeats),.bursts(wbursts),.commands(wcommands));

  function [71:0] command;
    input [7:0] op; input [31:0] addr; input [22:0] bytes;
    begin command={op,addr,9'h081,bytes}; end
  endfunction
  function [63:0] memword;
    input [31:0] addr;
    begin memword={addr ^ 32'hc001d00d,addr ^ 32'h5a17e123}; end
  endfunction
  task fail(input [8*160-1:0] msg);
    begin $display("FAIL %0s at %0t",msg,$time); $fatal(1); end
  endtask

  // Reproducible pseudo-random backpressure on all sinks and AXI request channels.
  always @(negedge clk) begin
    if (rstn) begin
      seed = (seed << 1) ^ ((seed[31]^seed[21]^seed[1]^seed[0]) ? 32'h04c11db7 : 0);
      rd_ready = force_rd_stall ? 0 : (seed[0] | seed[3]);
      arready = stall_ar ? 0 : (seed[2] | seed[7]);
      awready = stall_aw ? 0 : (seed[4] | seed[9]);
      wready = seed[5] | seed[11];
      rsts_ready = 0;
      wsts_ready = 0;
    end
  end

  // Protocol stability checks, independent of internal DUT implementation.
  reg r_ar_stall=0,r_aw_stall=0,r_w_stall=0,r_out_stall=0;
  reg [31:0] prev_araddr,prev_awaddr; reg [3:0] prev_arlen;
  reg [63:0] prev_wdata,prev_rddata; reg prev_wlast,prev_rdlast;
  always @(posedge clk) if (rstn) begin
    if (r_ar_stall && (!arvalid || araddr!==prev_araddr || arlen!==prev_arlen)) fail("AR changed while stalled");
    if (r_aw_stall && (!awvalid || awaddr!==prev_awaddr)) fail("AW changed while stalled");
    if (r_w_stall && (!wvalid || wdata!==prev_wdata || wlast!==prev_wlast)) fail("W changed while stalled");
    if (r_out_stall && (!rd_valid || rd_data!==prev_rddata || rd_last!==prev_rdlast)) fail("read stream changed while stalled");
    r_ar_stall <= arvalid && !arready; prev_araddr<=araddr; prev_arlen<=arlen;
    r_aw_stall <= awvalid && !awready; prev_awaddr<=awaddr;
    r_w_stall <= wvalid && !wready; prev_wdata<=wdata; prev_wlast<=wlast;
    r_out_stall <= rd_valid && !rd_ready; prev_rddata<=rd_data; prev_rdlast<=rd_last;
  end

  // Read output is checked at actual stream handshakes against an address-derived oracle.
  always @(posedge clk) if (rstn && rd_valid && rd_ready && expected_words>0) begin
    expected_data=memword(base_addr + seen_words*8);
    if (rd_data !== expected_data) begin $display("read mismatch index=%0d base=%08x got=%016x expected=%016x",seen_words,base_addr,rd_data,expected_data); fail("read data lost, duplicated, reordered, or corrupted"); end
    if (rd_last !== (seen_words==expected_words-1)) fail("rd_last must assert only at command final beat");
    seen_words=seen_words+1;
  end

  always @(posedge clk) if (rstn) begin
    if (awvalid && awready) begin
      if (awaddr!==32'h08601000) fail("AW address mismatch");
      aw_seen=aw_seen+1;
    end
    if (wvalid && wready) begin
      if (wdata!==(64'hfeed000000000000+write_seen) || wlast!==(write_seen==7)) fail("write data/last mismatch");
      write_seen=write_seen+1;
    end
  end

  task send_read(input [31:0] addr,input [22:0] bytes,input [1:0] inject_resp,input [5:0] inject_id,input integer bad_rlast);
    integer remaining, beats_this, k, cyc, pre_beats, pre_bursts, pre_commands;
    reg [31:0] a;
    begin
      base_addr=addr; expected_words=bytes/8; seen_words=0;
      pre_beats=rbeats; pre_bursts=rbursts; pre_commands=rcommands;
      rcmd=command(8'h05,addr,bytes); rcmd_valid=1;
      cyc=0; while (!rcmd_ready && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!rcmd_ready) fail("read command not accepted within bound");
      @(negedge clk); rcmd_valid=0;
      if (bytes==0 || bytes>4096 || (addr&7)!=0 || (bytes&7)!=0 || (addr[11:0]+bytes)>4096) begin
        repeat (12) @(posedge clk);
        if (arvalid) fail("illegal read command issued AR");
        if (!rfault) fail("illegal read command did not fault");
        expected_words=0;
      end else begin
        remaining=bytes; a=addr;
        while (remaining>0) begin
          cyc=0;
          do begin @(posedge clk); cyc=cyc+1; end while (!(arvalid && arready) && cyc<100);
          if (!(arvalid && arready)) fail("missing or stalled AR burst");
          beats_this=arlen+1;
          if (beats_this<1 || beats_this>16 || (a[11:0]+beats_this*8)>4096 || araddr!==a) fail("illegal or discontinuous AXI3 burst");
          @(negedge clk);
          for (k=0;k<((bad_rlast!=0)?1:beats_this);k=k+1) begin
            rdata=memword(a+k*8); rlast=(k==beats_this-1) || (bad_rlast!=0 && k==0);
            rresp=(inject_resp!=0 && k==0) ? inject_resp : 0;
            rid=(inject_id!=0 && k==0) ? inject_id : 0;
            rvalid=1;
            cyc=0;
            do begin @(posedge clk); cyc=cyc+1; end while (!(rvalid && rready) && cyc<100);
            if (!(rvalid && rready)) fail("R channel watchdog");
            @(negedge clk); rvalid=0; rlast=0; rresp=0; rid=0;
          end
          if (bad_rlast!=0) remaining=0;
          else begin a=a+beats_this*8; remaining=remaining-beats_this*8; end
        end
        if (inject_resp==0 && inject_id==0 && bad_rlast==0) begin
          cyc=0; while (seen_words<bytes/8 && cyc<10000) begin @(posedge clk); cyc=cyc+1; end
          if (seen_words!=bytes/8) fail("read stream did not drain within bound");
        end
        cyc=0; while (!rsts_valid && cyc<200) begin @(posedge clk); cyc=cyc+1; end
        if (!rsts_valid) fail("read status timeout");
        if ((inject_resp!=0 || inject_id!=0 || bad_rlast!=0) ? (!rfault || rsts==8'h85) : (rfault || rsts!==8'h85)) fail("read status/fault mismatch");
        if (inject_resp==0 && inject_id==0 && bad_rlast==0 && (rbeats-pre_beats!=bytes/8 || rbursts-pre_bursts!=(bytes/128)+(bytes%128!=0) || rcommands-pre_commands!=1)) fail("read beat/burst/command counters mismatch");
        rsts_ready=1; @(posedge clk); @(negedge clk); rsts_ready=0;
        expected_words=0;
      end
    end
  endtask

  task reject_read(input [71:0] badcmd);
    integer cyc;
    begin
      expected_words=0; rcmd=badcmd; rcmd_valid=1;
      cyc=0; while (!rcmd_ready && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!rcmd_ready) fail("malformed read command was not consumed/rejected");
      @(negedge clk); rcmd_valid=0;
      cyc=0; while (!rsts_valid && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (arvalid || !rsts_valid || !rfault || rsts==8'h85) fail("malformed read command issued AXI or succeeded");
    end
  endtask

  task send_write(input [31:0] addr,input [22:0] bytes,input integer malformed);
    integer k,cyc,seen,pre_beats,pre_bursts,pre_commands;
    begin
      write_seen=0; aw_seen=0; stall_aw=0;
      pre_beats=wbeats; pre_bursts=wbursts; pre_commands=wcommands;
      wcmd=command(8'h06,addr,bytes); wcmd_valid=1;
      cyc=0; while (!wcmd_ready && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!wcmd_ready) fail("write command not accepted within bound");
      @(negedge clk); wcmd_valid=0;
      if (bytes!=64 || (addr&63)!=0) begin
        repeat (12) @(posedge clk);
        if (awvalid || !wfault) fail("illegal write command issued AW or failed to fault");
      end else begin
        for (k=0;k<((malformed==1 || malformed==2)?1:8);k=k+1) begin
          wr_data=64'hfeed000000000000+k; wr_keep=(malformed==1 && k==0)?8'h7f:8'hff;
          wr_last=(malformed==2 && k==0)?1:(k==7); wr_valid=1;
          cyc=0; while (!wr_ready && cyc<100) begin @(posedge clk); cyc=cyc+1; end
          if (!wr_ready) fail("write input watchdog");
          @(negedge clk); wr_valid=0;
        end
        cyc=0; while (!awvalid && cyc<200) begin @(posedge clk); cyc=cyc+1; end
        if (malformed==1 || malformed==2) begin
          repeat (12) @(posedge clk);
          if (awvalid || !wfault || wsts==8'h86) fail("malformed write stream issued AW/succeeded");
        end else begin
          cyc=0; while ((write_seen<8 || aw_seen<1) && cyc<200) begin @(posedge clk); cyc=cyc+1; end
          if (write_seen!=8 || aw_seen!=1) fail("write AXI channels timeout");
          @(negedge clk);
          bvalid=1; bid=(malformed==3)?6'h01:0; bresp=(malformed==4)?2'b10:0;
          cyc=0; while (!bready && cyc<100) begin @(posedge clk); cyc=cyc+1; end
          if (!bready) fail("B response not accepted");
          @(negedge clk); bvalid=0;
          cyc=0; while (!wsts_valid && cyc<200) begin @(posedge clk); cyc=cyc+1; end
          if (!wsts_valid || ((malformed>=3) ? (!wfault || wsts==8'h86) : (wfault || wsts!==8'h86))) fail("write status/fault mismatch");
          if (malformed==0 && (wbeats-pre_beats!=8 || wbursts-pre_bursts!=1 || wcommands-pre_commands!=1)) fail("write beat/burst/command counters mismatch");
          wsts_ready=1; @(posedge clk); @(negedge clk); wsts_ready=0;
        end
      end
    end
  endtask

  task reject_write(input [71:0] badcmd);
    integer cyc;
    begin
      wcmd=badcmd; wcmd_valid=1;
      cyc=0; while (!wcmd_ready && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!wcmd_ready) fail("malformed write command was not consumed/rejected");
      @(negedge clk); wcmd_valid=0;
      cyc=0; while (!wsts_valid && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (awvalid || !wsts_valid || !wfault || wsts==8'h86) fail("malformed write command issued AXI or succeeded");
    end
  endtask

  task reset_case;
    begin
      active=0; rstn=0; clear=0; halt=0; rcmd_valid=0; wcmd_valid=0;
      rvalid=0; bvalid=0; wr_valid=0; expected_words=0;
      repeat (3) @(posedge clk); @(negedge clk); rstn=1; active=1; clear=1;
      @(negedge clk); clear=0;
    end
  endtask

  task test_halt_read;
    integer cyc,k;
    reg [31:0] held_addr;
    reg [3:0] held_len;
    begin
      reset_case; expected_words=0; stall_ar=1; force_rd_stall=0;
      rcmd=command(8'h05,32'h08505000,4096); rcmd_valid=1;
      cyc=0; while (!rcmd_ready && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!rcmd_ready) fail("halt test command not accepted");
      @(negedge clk); rcmd_valid=0;
      cyc=0; while (!arvalid && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!arvalid || arready) fail("AR stall setup failed");
      held_addr=araddr; held_len=arlen; halt=1;
      repeat (3) begin @(posedge clk); if (!arvalid || araddr!==held_addr || arlen!==held_len) fail("halt withdrew or changed stalled AR"); end
      @(negedge clk); stall_ar=0;
      cyc=0; while (!(arvalid && arready) && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!(arvalid && arready)) fail("halted accepted AR did not handshake");
      @(negedge clk); force_rd_stall=0;
      for (k=0;k<16;k=k+1) begin
        rdata=memword(held_addr+k*8); rlast=(k==15); rresp=0; rid=0; rvalid=1;
        cyc=0; do begin @(posedge clk); cyc=cyc+1; end while (!(rvalid && rready) && cyc<100);
        if (!(rvalid && rready)) fail("halt in-flight R drain timeout");
        @(negedge clk); rvalid=0; rlast=0;
      end
      repeat (5) @(posedge clk);
      if (arvalid) fail("halt issued a new AR after accepted burst");
      cyc=0; while (!rsts_valid && cyc<200) begin @(posedge clk); cyc=cyc+1; end
      if (!rsts_valid || !rfault || rsts==8'h85) fail("halted read did not end in error status");
      halt=0; stall_ar=0;
    end
  endtask

  task test_halt_stalled_stream;
    integer cyc,k;
    reg [31:0] held_addr;
    reg [63:0] held_data;
    begin
      reset_case; expected_words=0;
      rcmd=command(8'h05,32'h08506000,4096); rcmd_valid=1;
      cyc=0; while (!rcmd_ready && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!rcmd_ready) fail("stalled-stream read command not accepted");
      @(negedge clk); rcmd_valid=0;
      cyc=0; while (!(arvalid && arready) && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!(arvalid && arready)) fail("stalled-stream AR timeout");
      held_addr=araddr; @(negedge clk); force_rd_stall=1;
      rdata=memword(held_addr); rvalid=1; rlast=0; rresp=0; rid=0;
      cyc=0; do begin @(posedge clk); cyc=cyc+1; end while (!(rvalid && rready) && cyc<100);
      if (!(rvalid && rready)) fail("first R beat timeout");
      @(negedge clk); rvalid=0; held_data=rd_data; halt=1;
      repeat (3) @(posedge clk);
      if (!rd_valid || rd_data!==memword(held_addr) || rsts_valid) fail("halt did not preserve stalled output");
      for (k=1;k<16;k=k+1) begin
        rdata=memword(held_addr+k*8); rvalid=1; rlast=(k==15); rresp=0; rid=0;
        cyc=0; do begin @(posedge clk); cyc=cyc+1; end while (!(rvalid && rready) && cyc<100);
        if (!(rvalid && rready)) fail("halted burst drain blocked on stalled stream");
        @(negedge clk); rvalid=0; rlast=0;
      end
      repeat (3) @(posedge clk);
      if (!rd_valid || rd_data!==held_data || rsts_valid) fail("halt generated a new stream beat or retired before consumer resumed");
      @(negedge clk); force_rd_stall=0;
      cyc=0; while (!(rd_valid && rd_ready) && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!(rd_valid && rd_ready)) fail("stalled stream did not resume");
      cyc=0; while (!rsts_valid && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!rsts_valid || !rfault || rsts==8'h85) fail("halted stalled stream did not retire with error");
      halt=0;
    end
  endtask

  task test_delayed_aw(input integer halt_mode);
    integer cyc,k;
    begin
      reset_case; write_seen=0; aw_seen=0; stall_aw=1;
      wcmd=command(8'h06,32'h08601000,64); wcmd_valid=1;
      cyc=0; while (!wcmd_ready && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!wcmd_ready) fail("delayed-AW write command not accepted");
      @(negedge clk); wcmd_valid=0;
      for (k=0;k<8;k=k+1) begin
        wr_data=64'hfeed000000000000+k; wr_keep=8'hff; wr_last=(k==7); wr_valid=1;
        cyc=0; while (!wr_ready && cyc<100) begin @(posedge clk); cyc=cyc+1; end
        if (!wr_ready) fail("delayed-AW input watchdog");
        do begin @(posedge clk); cyc=cyc+1; end while (!(wr_valid && wr_ready) && cyc<100);
        if (!(wr_valid && wr_ready)) fail("delayed-AW input handshake timeout");
        @(negedge clk); wr_valid=0;
      end
      cyc=0; while (write_seen<8 && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      @(negedge clk);
      if (write_seen!=8 || aw_seen!=0 || !awvalid || awready || wvalid) begin
        $display("delayed AW state seenW=%0d seenAW=%0d AWVALID=%b AWREADY=%b WVALID=%b stall_aw=%b",write_seen,aw_seen,awvalid,awready,wvalid,stall_aw);
        fail("W-before-AW did not hold pending AW without duplicate W");
      end
      repeat (3) @(posedge clk);
      if (!awvalid || awready || wvalid) fail("stalled AW/W outputs changed before AW ready");
      if (halt_mode) halt=1;
      @(negedge clk); stall_aw=0;
      cyc=0; do begin @(posedge clk); cyc=cyc+1; end while (!(awvalid && awready) && cyc<100);
      if (!(awvalid && awready)) fail("delayed AW failed to handshake");
      repeat (2) @(posedge clk);
      if (write_seen!=8 || aw_seen!=1 || wvalid) fail("W repeated after delayed AW");
      @(negedge clk); bvalid=1; bid=0; bresp=0;
      cyc=0; while (!bready && cyc<100) begin @(posedge clk); cyc=cyc+1; end
      if (!bready) fail("delayed-AW B response was not accepted");
      @(negedge clk); bvalid=0;
      cyc=0; while (!wsts_valid && cyc<200) begin @(posedge clk); cyc=cyc+1; end
      if (!wsts_valid || (halt_mode ? (!wfault || wsts==8'h86) : (wfault || wsts!==8'h86))) fail("delayed-AW completion/halt status mismatch");
      wsts_ready=1; @(posedge clk); @(negedge clk); wsts_ready=0; halt=0;
    end
  endtask

  initial begin
    expected_words=0;
    repeat (3) @(posedge clk); @(negedge clk); rstn=1; active=1; clear=1;
    @(negedge clk); clear=0;
    // legal page-ending transfer and full 4 KiB command exercise burst boundaries.
    send_read(32'h08405ff8,8,0,0,0);
    send_read(32'h08501000,4096,0,0,0);
    ffn3=0; clear=1; @(negedge clk); clear=0;
    send_read(32'h08801000,8,0,0,0);
    ffn3=1;
    test_halt_read;
    test_halt_stalled_stream;
    // command crossing a 4 KiB boundary must be rejected before AR.
    reset_case;
    send_read(32'h08501ff8,16,0,0,0);
    reset_case; tmpcmd=command(8'h05,32'h08501000,8); tmpcmd[71:64]=8'h06; reject_read(tmpcmd);
    reset_case; tmpcmd=command(8'h05,32'h08501000,8); tmpcmd[23]=~tmpcmd[23]; reject_read(tmpcmd);
    reset_case; reject_read(command(8'h05,32'h08000000,8));
    reset_case; reject_read(command(8'h05,32'h08501000,0));
    reset_case; reject_read(command(8'h05,32'h08501000,7));
    reset_case; reject_read(command(8'h05,32'h08501000,4097));
    reset_case; reject_read(command(8'h05,32'h08501001,8));
    // response and ID failures are sticky faults and must not report success.
    reset_case;
    send_read(32'h08502000,16,2'b10,0,0);
    reset_case;
    send_read(32'h08503000,16,0,6'h01,0);
    reset_case;
    send_read(32'h08504000,16,0,0,1);
    // write success and input framing rejection.
    reset_case;
    send_write(32'h08601000,64,0);
    reset_case;
    send_write(32'h08601000,64,1);
    reset_case;
    send_write(32'h08601000,64,2);
    reset_case;
    send_write(32'h08601000,64,3);
    reset_case;
    send_write(32'h08601000,64,4);
    reset_case;
    send_write(32'h08601000,0,0);
    reset_case;
    send_write(32'h08601000,128,0);
    reset_case;
    send_write(32'h08601008,64,0);
    reset_case; tmpcmd=command(8'h06,32'h08601000,64); tmpcmd[71:64]=8'h05; reject_write(tmpcmd);
    reset_case; tmpcmd=command(8'h06,32'h08601000,64); tmpcmd[23]=~tmpcmd[23]; reject_write(tmpcmd);
    test_delayed_aw(0);
    test_delayed_aw(1);
    $display("PASS W3D independent port-level bridge tests (random seed %08x)",seed);
    $finish;
  end

  initial begin #2000000; $fatal(1,"global watchdog"); end
endmodule
