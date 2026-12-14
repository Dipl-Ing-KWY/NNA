module tb_w0_prepare #(parameter bit PREP = 1'b0);
  logic clk=0; always #5 clk=~clk;
  logic rstn=0,cancel=0,req_valid=0; logic [31:0] base_addr=0,byte_count=0;
  wire req_ready,committed,offline,cmd_valid,sts_ready,payload_valid,rd_ready,reject_now;
  logic cmd_ready=0,rd_valid=0,rd_last=0; logic [7:0] rd_keep=8'hff; logic [63:0] rd_data=64'h0123456789abcdef;
  logic payload_ready=1,sts_valid=0,sts_last=1,sts_keep=1; logic [7:0] sts=8'h85;
  wire [71:0] cmd; wire [63:0] payload;
  matrix_w0_panel_read #(.PREPARE_SIZE(PREP)) dut(.*);
  integer cycles, cmds;
  task tick; begin @(posedge clk); #1; end endtask
  task fail(input [8*160-1:0] msg); begin $display("FAIL PREP=%0d %0s",PREP,msg); $fatal(1); end endtask
  task wait_req_ready; integer t; begin t=0; while(!req_ready && t<20) begin tick(); t=t+1; end if(!req_ready) fail("req_ready timeout"); end endtask
  task submit(input [31:0] a,input [31:0] n); begin
    wait_req_ready(); @(negedge clk); base_addr=a;byte_count=n;req_valid=1; tick(); @(negedge clk);req_valid=0;
  end endtask
  task accept_cmd(input [31:0] addr,input [12:0] size,input integer min_hold); reg [71:0] snap;integer t; begin
    t=0;while(!cmd_valid && t<20)begin tick();t=t+1;end if(!cmd_valid)fail("command timeout");
    snap=cmd; if(cmd[63:32]!==addr || cmd[12:0]!==size)fail("command addr/size mismatch");
    t=0; repeat(min_hold) begin tick();if(!cmd_valid || cmd!==snap)fail("CMD changed under backpressure");t=t+1;end
    @(negedge clk);cmd_ready=1;tick();@(negedge clk);cmd_ready=0;cmds=cmds+1;
  end endtask
  task beat_and_status(input bit last); begin
    @(negedge clk);rd_valid=1;rd_last=last;sts_valid=1;tick();
    @(negedge clk);rd_valid=0;sts_valid=0;rd_last=0;
  end endtask
  task wait_commit;integer t;begin t=0;while(!committed && t<30)begin tick();t=t+1;end if(!committed)fail("commit timeout");tick();end endtask
  initial begin
    cmds=0;repeat(2)tick();rstn=1;tick();
    // Minimum legal 8-byte command.
    submit(32'h00001000,8); if(PREP)begin if(cmd_valid)fail("PREP mode skipped prepare state");tick();end
    accept_cmd(32'h00001000,13'd8,2);beat_and_status(1);wait_commit();
    // 16-byte request beginning at page offset 0xff8 must split 8+8.
    submit(32'h00001ff8,16);
    if(PREP)begin if(cmd_valid)fail("PREP missing at first page chunk");tick();end
    accept_cmd(32'h00001ff8,13'd8,3);beat_and_status(1);
    if(PREP)begin if(cmd_valid)fail("PREP missing between chunks");tick();end
    accept_cmd(32'h00002000,13'd8,1);beat_and_status(1);wait_commit();
    if(cmds!=3)fail("wrong accepted CMD count");
    // Cancel in PREP must suppress CMD. Reset isolates this standalone request.
    @(negedge clk);rstn=0;tick();@(negedge clk);rstn=1;tick();
    if(PREP)begin
      submit(32'h00003000,16);if(cmd_valid)fail("PREP should precede command");
      cancel=1;tick();@(negedge clk);cancel=0;tick();
      if(cmd_valid || !offline)fail("cancel in PREP emitted CMD or missed offline");
    end
    // Cancel after CMD is presented while held cannot retract the command.
    @(negedge clk);rstn=0;tick();@(negedge clk);rstn=1;tick();
    submit(32'h00004000,8);if(PREP)tick();
    while(!cmd_valid)tick();
    @(negedge clk);cancel=1;tick(); if(!cmd_valid)fail("cancel retracted held CMD");
    @(negedge clk);cmd_ready=1;tick();@(negedge clk);cmd_ready=0;cancel=0;
    if(!offline || cmd_valid)fail("post-issue cancel did not stop safely");
    // Reset must clear sticky stop/offline and restore request readiness.
    @(negedge clk);rstn=0;tick();@(negedge clk);rstn=1;tick();if(!req_ready || offline)fail("reset did not recover IDLE");
    $display("PASS PREP=%0d cmds=%0d min8=1 split_4k=8+8 cmd_hold=1 cancel_prep=%0d cancel_after_present=1 reset=1",PREP,cmds,PREP);
    $finish;
  end
endmodule
