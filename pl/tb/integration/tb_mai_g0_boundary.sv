// Gate 0 defensive simulation. Pin-level PS surrogate, generated GP0 and reset IP.
// All activity is local to this testbench. No write request or DMA submission.
`timescale 1ns/1ps
`default_nettype none
module tb_mai_g0_boundary #(parameter bit GUARD = 1'b0);
  import mai_v2_pkg::*;
  logic clk=0, run_clock=1, ext_n=0;
  always #5 if (run_clock) clk = ~clk;
  initial #50000 $fatal(1,"simulation watchdog");
  wire [0:0] prn;
  wire rstn = prn[0];
  j3_ps_ps_reset_0 reset_ip (
    .slowest_sync_clk(clk), .ext_reset_in(ext_n), .aux_reset_in(1'b0),
    .mb_debug_sys_rst(1'b0), .dcm_locked(1'b1), .peripheral_aresetn(prn));

  // AXI3 read-only, one aligned 32-bit beat, ID is preserved by the converter.
  logic [31:0] address=0;
  logic req=0, take=0;
  wire grant, reply, last;
  wire [11:0] rid;
  wire [31:0] data;
  wire [1:0] resp;
  wire [31:0] s_axi_araddr,s_axi_rdata,s_axi_awaddr,s_axi_wdata;
  wire [2:0] s_axi_arprot,s_axi_awprot;
  wire [1:0] s_axi_rresp,s_axi_bresp;
  wire [3:0] s_axi_wstrb;
  wire s_axi_arvalid,s_axi_arready,s_axi_rvalid,s_axi_rready;
  wire s_axi_awvalid,s_axi_awready,s_axi_wvalid,s_axi_wready,s_axi_bvalid,s_axi_bready;
  j3_ps_gp0_to_mai_0 convert (
    .aclk(clk), .aresetn(rstn),
    .s_axi_awid(12'b0),.s_axi_awaddr(32'b0),.s_axi_awlen(4'b0),.s_axi_awsize(3'd2),
    .s_axi_awburst(2'd1),.s_axi_awlock(2'b0),.s_axi_awcache(4'b0),.s_axi_awprot(3'b0),
    .s_axi_awqos(4'b0),.s_axi_awvalid(1'b0),.s_axi_wid(12'b0),.s_axi_wdata(32'b0),
    .s_axi_wstrb(4'b0),.s_axi_wlast(1'b0),.s_axi_wvalid(1'b0),.s_axi_bready(1'b1),
    .s_axi_arid(12'h251),.s_axi_araddr(address),.s_axi_arlen(4'b0),.s_axi_arsize(3'd2),
    .s_axi_arburst(2'd1),.s_axi_arlock(2'b0),.s_axi_arcache(4'b0),.s_axi_arprot(3'b0),
    .s_axi_arqos(4'b0),.s_axi_arvalid(req),.s_axi_arready(grant),.s_axi_rid(rid),
    .s_axi_rdata(data),.s_axi_rresp(resp),.s_axi_rlast(last),.s_axi_rvalid(reply),.s_axi_rready(take),
    .m_axi_awaddr(s_axi_awaddr),.m_axi_awprot(s_axi_awprot),.m_axi_awvalid(s_axi_awvalid),
    .m_axi_awready(s_axi_awready),.m_axi_wdata(s_axi_wdata),.m_axi_wstrb(s_axi_wstrb),
    .m_axi_wvalid(s_axi_wvalid),.m_axi_wready(s_axi_wready),.m_axi_bresp(s_axi_bresp),
    .m_axi_bvalid(s_axi_bvalid),.m_axi_bready(s_axi_bready),.m_axi_araddr(s_axi_araddr),
    .m_axi_arprot(s_axi_arprot),.m_axi_arvalid(s_axi_arvalid),.m_axi_arready(s_axi_arready),
    .m_axi_rdata(s_axi_rdata),.m_axi_rresp(s_axi_rresp),.m_axi_rvalid(s_axi_rvalid),.m_axi_rready(s_axi_rready));

  logic [63:0] gpio_o=0;
  wire [63:0] gpio_t=64'hffffffff_00000000;
  wire [63:0] gpio_i;
  wire online, isolated, irq, vis_req;
  wire [7:0] isolate_cause;
  wire ar0, ar2, aw, w;
  mai_j3_plane #(.G0_SYNC_GUARD(GUARD)) plane (
    .clk, .rstn, .gpio_o, .gpio_i, .gpio_t, .online, .isolated, .isolate_cause, .irq, .vis_req,
    .s_axi_awaddr, .s_axi_awprot, .s_axi_awvalid, .s_axi_awready, .s_axi_wdata, .s_axi_wstrb,
    .s_axi_wvalid, .s_axi_wready, .s_axi_bresp, .s_axi_bvalid, .s_axi_bready,
    .s_axi_araddr, .s_axi_arprot, .s_axi_arvalid, .s_axi_arready,
    .s_axi_rdata, .s_axi_rresp, .s_axi_rvalid, .s_axi_rready,
    .m_hp0_arvalid(ar0),.m_hp2_arvalid(ar2),.m_hp0_awvalid(aw),.m_hp0_wvalid(w),
    .m_hp0_arready(1'b0),.m_hp0_rid(6'b0),.m_hp0_rdata(64'b0),.m_hp0_rresp(2'b0),
    .m_hp0_rlast(1'b0),.m_hp0_rvalid(1'b0),.m_hp2_arready(1'b0),.m_hp2_rid(6'b0),
    .m_hp2_rdata(64'b0),.m_hp2_rresp(2'b0),.m_hp2_rlast(1'b0),.m_hp2_rvalid(1'b0),
    .m_hp0_awready(1'b0),.m_hp0_wready(1'b0),.m_hp0_bid(6'b0),.m_hp0_bresp(2'b0),.m_hp0_bvalid(1'b0));

  integer n_lite=0, n_axi=0;
  always @(posedge clk) if (rstn) begin
    if ({ar0,ar2,aw,w,irq,vis_req} !== 6'd0) $fatal(1,"unexpected side effect");
    if (s_axi_rready && s_axi_rvalid) n_lite <= n_lite+1;
    if (reply && take) n_axi <= n_axi+1;
  end
  task automatic tick(input integer n);
    repeat(n) @(negedge clk);
  endtask
  task automatic send_word(input logic [3:0] op,input logic [15:0] payload);
    integer i;
    begin
      gpio_o[31:0]={8'hae,gpio_o[23],op,3'b000,payload};
      for(i=0;i<32 && (gpio_i[63]!==gpio_o[23] || gpio_i[52:32]!=={op,1'b1,payload});i=i+1) tick(1);
      if(i==32) $fatal(1,"no echo");
      tick(2);
      gpio_o[23]=~gpio_o[23];
      for(i=0;i<32 && gpio_i[63]!==gpio_o[23];i=i+1) tick(1);
      if(i==32 || isolated!==0) $fatal(1,"word refused");
    end
  endtask
  task automatic read_gp(input logic [31:0] off, expected,input logic [1:0] code,input integer hold_cycles);
    integer prev, i;
    begin
      prev=n_axi;
      address=32'h43c00000+off;
      req=1;
      do @(posedge clk); while(grant!==1);
      tick(1);
      req=0;
      while(reply!==1) tick(1);
      for(i=0;i<=hold_cycles;i=i+1) begin
        if({reply,last,rid,resp,data}!=={2'b11,12'h251,code,expected}) $fatal(1,"GP0 response %h %h %h",rid,resp,data);
        if(i<hold_cycles) tick(1);
      end
      $display("G0_GP off=%h data=%h resp=%d hold=%0d lite=%0d upstream=%0d isolated=%b cause=%0d",
               off,data,resp,hold_cycles,n_lite,n_axi,isolated,isolate_cause);
      if(hold_cycles>16 && (n_lite!=prev+1 || n_axi!=prev || isolated!==0))
        $fatal(1,"re-evaluate buffered GP0 behavior");
      take=1;
      tick(1);
      take=0;
      tick(3);
      if(n_lite!=prev+1 || n_axi!=prev+1 || reply!==0 || isolated!==0) $fatal(1,"response count");
    end
  endtask
  integer i, d, pulse;
  initial begin
    tick(48);
    if(rstn!==0) $fatal(1,"reset not held");
    ext_n=1;
    for(d=0;d<100 && rstn!==1;d=d+1) tick(1);
    if(d==100 || d==0) $fatal(1,"reset release");
    $display("G0_RESET cold_release=%0d",d);
    tick(16);
    for(pulse=1;pulse<=4;pulse=pulse+1) begin
      ext_n=0;
      tick(pulse);
      ext_n=1;
      d=0;
      for(i=0;i<96;i=i+1) begin
        tick(1);
        if(rstn!==1) d=d+1;
      end
      $display("G0_FILTER width=%0d low_samples=%0d",pulse,d);
      if(rstn!==1 || ((pulse<4)!=(d==0))) $fatal(1,"filter mismatch");
    end
    read_gp(MAI_REG_ID,0,2'b10,0);
    if(online!==0 || gpio_i[53]!==1) $fatal(1,"cold not neutral");
    for(i=0;i<9;i=i+1) send_word(i[3:0],i==0 ? 16'd1 : 16'd0);
    tick(6);
    if(online!==1 || isolated!==0) $fatal(1,"admission");
    read_gp(MAI_REG_ID,MAI_MAGIC,0,0);
    read_gp(MAI_REG_BUILD_ID,GUARD ? 32'h4a340001 : 32'h4a330003,0,40);
    // No outstanding request. External pulse entirely while FCLK0 is absent.
    run_clock=0;
    #2 ext_n=0;
    #1000;
    if(rstn!==1 || online!==1) $fatal(1,"stopped clock observation");
    ext_n=1;
    #10 run_clock=1;
    tick(64);
    if(rstn!==1 || online!==1 || isolated!==0) $fatal(1,"unexpected stop recovery");
    $display("G0_STOP missed_pulse_ns=1000 online=%b isolated=%b",online,isolated);
    // A held request is sampled only after FCLK0 restarts.
    run_clock=0;
    #2 ext_n=0;
    #1000;
    if(rstn!==1 || online!==1) $fatal(1,"no clock should retain state");
    run_clock=1;
    for(d=0;d<64 && rstn===1;d=d+1) tick(1);
    if(d==0 || d==64 || rstn!==0) $fatal(1,"assertion");
    tick(8);
    if(online!==0) $fatal(1,"common reset");
    $display("G0_STOP held_low_restart_to_assert=%0d online=%b",d,online);
    ext_n=1;
    tick(100);
    if(rstn!==1 || online!==0 || gpio_i[53]!==0) $fatal(1,"old token permitted");
    $display("G0_BOUNDARY_OBSERVED guard=%0d reads=%0d physical_proof=0 gate=HOLD",GUARD,n_axi);
    $finish;
  end
endmodule
module g0_mode0; tb_mai_g0_boundary #(.GUARD(1'b0)) check_ip(); endmodule
module g0_mode1; tb_mai_g0_boundary #(.GUARD(1'b1)) check_ip(); endmodule
`default_nettype wire
