`timescale 1ns/1ps
module tb_platform_r02;
  reg clk=0; always #5 clk=~clk;
  reg rstn=0;
  reg [63:0] gpio_o=0, gpio_t=64'hffff_ffff_ffff_ffff;
  wire [63:0] gpio_i;
  reg online=0, isolated=0, irq=0, vis_req=0;
  reg [7:0] isolate_cause=0;
  reg [63:0] vis_epoch=0, vis_gen=0;
  wire arm_proven,hp0_up,hp2_up,platform_trip,fence_valid,vis_ack;
  wire [63:0] fence_epoch,fence_floor,vis_ack_epoch,vis_ack_gen;
  mai_j3_platform dut (.*);

  localparam [31:0] AUTH=32'hAE00_0000;
  integer failures=0;
  integer fence_pulses=0, vis_pulses=0;
  reg toggle=0;
  reg [63:0] e,f,g;

  // Model only acceptance of the output pulse by the isolated RTL harness.
  // It is not evidence that the hardware/software consumer can make this handoff.
  always @(posedge clk) begin
    #1;
    if (rstn && fence_valid) begin fence_pulses=fence_pulses+1; online=1; end
    if (rstn && vis_ack) vis_pulses=vis_pulses+1;
  end

  task fail(input [8*100-1:0] s); begin $display("J3_PLATFORM_R02_FAIL %0s",s); failures=failures+1; end endtask
  task ck(input cond,input [8*100-1:0] s); begin if(cond!==1'b1) fail(s); end endtask
  task wait_ticks(input integer n); integer j; begin for(j=0;j<n;j=j+1) begin @(posedge clk); #1; end end endtask

  task reset_dut;
    begin
      rstn=0; gpio_o=0; gpio_t=64'hffff_ffff_ffff_ffff;
      online=0; isolated=0; irq=0; vis_req=0; isolate_cause=0; vis_epoch=0; vis_gen=0;
      wait_ticks(4); rstn=1; wait_ticks(4); toggle=0;
      ck(platform_trip==0 && !arm_proven && !hp0_up && !hp2_up,"reset_disarmed_neutral");
      ck(!fence_valid && !vis_ack,"reset_clears_pulses");
    end
  endtask

  task observe_neutral;
    begin gpio_o=0; gpio_t=64'hffff_ffff_0000_0000; online=0; isolated=0; wait_ticks(5);
      ck(!platform_trip,"offline_neutral_observed_before_first_frame"); end
  endtask

  // r02 setup/echo/strobe protocol: echo opcode and payload under old toggle,
  // then change only O[23]. Every sender payload remains stable through ACK.
  task send_word(input [3:0] op,input [15:0] data);
    integer n; reg [31:0] setup;
    begin
      setup=AUTH | ({8'b0,toggle,op,3'b000,data});
      gpio_t[31:0]=0; gpio_o[31:0]=setup;
      n=0;
      while (!(gpio_i[63]===toggle && gpio_i[48]===1'b1 && gpio_i[52:49]===op && gpio_i[47:32]===data) && n<32)
        begin @(posedge clk); #1; n=n+1; end
      if (n>=32) fail("setup_echo_timeout");
      gpio_o[23]=~toggle; toggle=~toggle;
      n=0;
      while (gpio_i[63]!==toggle && n<32) begin @(posedge clk); #1; n=n+1; end
      if (n>=32) fail("toggle_ack_timeout");
      wait_ticks(1);
    end
  endtask

  task send_word_reject(input [3:0] op,input [15:0] data);
    integer n; reg old_toggle; reg [31:0] setup;
    begin
      old_toggle=toggle;
      setup=AUTH | ({8'b0,old_toggle,op,3'b000,data});
      gpio_t[31:0]=0; gpio_o[31:0]=setup;
      n=0;
      while (!(gpio_i[63]===old_toggle && gpio_i[48]===1'b1 && gpio_i[52:49]===op && gpio_i[47:32]===data) && n<32)
        begin @(posedge clk); #1; n=n+1; end
      if (n>=32) fail("reject_setup_echo_timeout");
      gpio_o[23]=~old_toggle;
      wait_ticks(12);
      ck(platform_trip && gpio_i[63]===old_toggle && !fence_valid && !vis_ack,
         "invalid_prepared_frame_trips_without_advancing_seen");
    end
  endtask

  task send_pair(input [63:0] lo,input [63:0] hi);
    begin
      send_word(0,lo[15:0]); send_word(1,lo[31:16]); send_word(2,lo[47:32]); send_word(3,lo[63:48]);
      send_word(4,hi[15:0]); send_word(5,hi[31:16]); send_word(6,hi[47:32]); send_word(7,hi[63:48]);
    end
  endtask

  task happy_path;
    integer before_vis;
    begin
      reset_dut(); observe_neutral();
      e=64'h1122_3344_5566_7788; f=64'h8877_6655_4433_2211; g=64'h0123_4567_89ab_cdef;
      send_pair(e,f); send_word(8,0); wait_ticks(2);
      ck(fence_pulses==1,"one_fence_pulse");
      ck(fence_epoch==e && fence_floor==f,"fence_payload_exact_little_endian");
      ck(arm_proven && hp0_up && hp2_up && !platform_trip,"fence_authorizes_selected_hp_and_arm");
      vis_req=1; vis_epoch=e; vis_gen=g; wait_ticks(3);
      before_vis=vis_pulses;
      send_pair(e,g); send_word(9,0); wait_ticks(2);
      ck(vis_pulses==before_vis+1,"one_tagged_visibility_pulse");
      ck(vis_ack_epoch==e && vis_ack_gen==g,"visibility_tag_matches_request");
      wait_ticks(20);
      ck(vis_pulses==before_vis+1 && !platform_trip,"static_strobe_does_not_repeat");
      online=0; wait_ticks(4);
      ck(platform_trip,"online_loss_after_admission_latches_fail_closed");
      $display("J3_PLATFORM_R02_CASE happy fence=PASS vis=PASS static=PASS offline_trip=PASS");
    end
  endtask

  task bad_key;
    begin
      reset_dut(); observe_neutral(); send_word(0,16'h3344);
      gpio_o[31:28]=4'hB; wait_ticks(12);
      ck(platform_trip && !vis_ack,"wrong_key_during_partial_bundle_rejected");
      wait_ticks(12); ck(platform_trip,"wrong_key_failure_sticky");
      reset_dut(); ck(!platform_trip,"full_reset_clears_trip");
      $display("J3_PLATFORM_R02_CASE wrong_key=PASS reset=PASS");
    end
  endtask

  task wrong_order;
    begin
      reset_dut(); observe_neutral(); send_word_reject(1,16'h2211);
      ck(platform_trip && !fence_valid,"out_of_order_prepared_word_rejected");
      $display("J3_PLATFORM_R02_CASE wrong_order=PASS");
    end
  endtask

  task no_vis_request;
    begin
      reset_dut(); observe_neutral(); e=64'h1111; g=64'h2222;
      send_pair(e,g); send_word_reject(9,0); wait_ticks(3);
      ck(platform_trip && !vis_ack,"op9_without_online_vis_request_rejected");
      $display("J3_PLATFORM_R02_CASE no_vis_request=PASS");
    end
  endtask

  task no_setup_toggle;
    integer n;
    begin
      reset_dut(); observe_neutral();
      // Deliberately change payload and toggle in one update; no prepared echo.
      gpio_o[31:0]=AUTH | ({8'b0,1'b1,4'd0,3'b000,16'h7788});
      n=0; while(gpio_i[63]!==1'b1 && n<20) begin @(posedge clk); #1; n=n+1; end
      ck(platform_trip && gpio_i[63]!==1'b1 && !fence_valid,
         "same_frame_payload_toggle_without_setup_never_acknowledged");
      $display("J3_PLATFORM_R02_CASE no_setup_toggle=PASS");
    end
  endtask

  task setup_then_mutate;
    integer n;
    begin
      reset_dut(); observe_neutral();
      gpio_o[31:0]=AUTH | ({8'b0,toggle,4'd0,3'b000,16'h0102});
      n=0; while(!(gpio_i[48]===1'b1 && gpio_i[52:49]===0 && gpio_i[47:32]===16'h0102) && n<24)
        begin @(posedge clk); #1; n=n+1; end
      ck(n<24,"prepared_echo_before_mutation");
      // Change payload and strobe together after prepared. This is not a legal commit.
      gpio_o[23]=1'b1; gpio_o[15:0]=16'h0304;
      wait_ticks(16);
      ck(platform_trip && gpio_i[63]===1'b0 && !fence_valid,
         "payload_changed_with_strobe_is_rejected_without_ack");
      $display("J3_PLATFORM_R02_CASE mutate_with_strobe=PASS");
    end
  endtask

  task output_direction_loss;
    begin
      reset_dut(); observe_neutral(); send_word(0,16'h5566);
      gpio_t[0]=1; wait_ticks(12);
      ck(platform_trip && !fence_valid,"direction_loss_mid_bundle_trips");
      $display("J3_PLATFORM_R02_CASE direction_loss=PASS");
    end
  endtask

  task isolation_trip;
    begin
      reset_dut(); observe_neutral(); isolated=1; isolate_cause=8'h2a; wait_ticks(4);
      ck(platform_trip,"isolation_input_trips");
      $display("J3_PLATFORM_R02_CASE isolation=PASS");
    end
  endtask

  initial begin
    #1000000; $fatal(1,"J3_PLATFORM_R02_TIMEOUT");
  end
  initial begin
    happy_path(); bad_key(); wrong_order(); no_vis_request(); no_setup_toggle();
    setup_then_mutate(); output_direction_loss(); isolation_trip();
    if(failures!=0) $fatal(1,"J3_PLATFORM_R02_FAIL count=%0d",failures);
    $display("J3_PLATFORM_R02_PASS cases=8 deployable=0"); $finish;
  end
endmodule
