`timescale 1ns/1ps
module tb_platform;
  reg clk = 1'b0;
  always #5 clk = ~clk;

  reg rstn = 1'b0;
  reg [63:0] gpio_o = 64'b0;
  reg [63:0] gpio_t = 64'hffff_ffff_ffff_ffff;
  wire [63:0] gpio_i;
  reg online = 1'b0;
  reg isolated = 1'b0;
  reg irq = 1'b0;
  reg vis_req = 1'b0;
  reg [7:0] isolate_cause = 8'b0;
  reg [63:0] vis_epoch = 64'b0;
  reg [63:0] vis_gen = 64'b0;
  wire arm_proven;
  wire hp0_up, hp2_up, platform_trip, fence_valid;
  wire [63:0] fence_epoch, fence_floor, vis_ack_epoch, vis_ack_gen;
  wire vis_ack;

  mai_j3_platform dut (
    .clk(clk), .rstn(rstn), .gpio_o(gpio_o), .gpio_t(gpio_t), .gpio_i(gpio_i),
    .online(online), .isolated(isolated), .irq(irq), .vis_req(vis_req),
    .isolate_cause(isolate_cause), .vis_epoch(vis_epoch), .vis_gen(vis_gen),
    .arm_proven(arm_proven), .hp0_up(hp0_up), .hp2_up(hp2_up),
    .platform_trip(platform_trip), .fence_valid(fence_valid),
    .fence_epoch(fence_epoch), .fence_floor(fence_floor),
    .vis_ack_epoch(vis_ack_epoch), .vis_ack_gen(vis_ack_gen), .vis_ack(vis_ack)
  );

  localparam [31:0] AUTH = 32'hAE00_0000; // key A, continuous authorization, HP2 and HP0 enabled
  integer fails = 0;
  reg toggle = 1'b0;
  reg [63:0] test_epoch, test_floor, test_gen;
  reg saw_fence = 1'b0;
  reg saw_vis = 1'b0;

  // Model only the consumer-side acceptance of the one-cycle fence pulse.
  // This is an RTL testbench handshake, not evidence for a real platform.
  always @(posedge clk) begin
    #1;
    if (rstn && fence_valid) begin saw_fence = 1'b1; online = 1'b1; end
    if (rstn && vis_ack) saw_vis = 1'b1;
  end

  task fail(input [8*100-1:0] message);
    begin $display("J3_PLATFORM_FAIL %0s", message); fails = fails + 1; end
  endtask

  task tick(input integer count);
    integer n;
    begin for (n = 0; n < count; n = n + 1) begin @(posedge clk); #1; end end
  endtask

  task check(input condition, input [8*100-1:0] message);
    begin if (condition !== 1'b1) fail(message); end
  endtask

  task reset_dut;
    begin
      rstn = 1'b0;
      gpio_o = 64'b0;
      gpio_t = 64'hffff_ffff_ffff_ffff;
      online = 1'b0; isolated = 1'b0; irq = 1'b0; vis_req = 1'b0;
      isolate_cause = 8'b0; vis_epoch = 64'b0; vis_gen = 64'b0;
      saw_fence = 1'b0; saw_vis = 1'b0;
      tick(4);
      rstn = 1'b1;
      tick(4);
      check(platform_trip == 0 && arm_proven == 0 && hp0_up == 0 && hp2_up == 0,
            "reset_is_neutral_and_disarmed");
      check(fence_valid == 0 && vis_ack == 0, "reset_clears_fence_and_visibility");
      toggle = 1'b0;
    end
  endtask

  task observe_neutral;
    begin
      // Requirement: after every reset observe PS O=0 before submitting an active frame.
      gpio_o = 64'b0;
      gpio_t = 64'hffff_ffff_0000_0000;
      online = 1'b0;
      isolated = 1'b0;
      tick(4);
      check(platform_trip == 0, "neutral_observation_does_not_trip");
    end
  endtask

  task send_word(input [3:0] op, input [15:0] data);
    integer n;
    reg [31:0] frame;
    begin
      toggle = ~toggle;
      frame = AUTH | ({8'b0, toggle, op, 3'b000, data});
      gpio_t[31:0] = 32'b0;
      gpio_o[31:0] = frame;
      n = 0;
      while (gpio_i[63] !== toggle && n < 24) begin @(posedge clk); #1; n = n + 1; end
      if (gpio_i[63] !== toggle) fail("gpio_toggle_ack_timeout");
      tick(1);
    end
  endtask

  task send_u64x2(input [63:0] lo, input [63:0] hi);
    begin
      send_word(4'd0, lo[15:0]); send_word(4'd1, lo[31:16]);
      send_word(4'd2, lo[47:32]); send_word(4'd3, lo[63:48]);
      send_word(4'd4, hi[15:0]); send_word(4'd5, hi[31:16]);
      send_word(4'd6, hi[47:32]); send_word(4'd7, hi[63:48]);
    end
  endtask

  task active_neutral;
    begin gpio_o[31:0] = AUTH | ({8'b0, toggle, 4'd0, 3'b000, 16'b0}); tick(3); end
  endtask

  task happy_path;
    integer n;
    begin
      reset_dut();
      observe_neutral();
      test_epoch = 64'h1122_3344_5566_7788;
      test_floor = 64'h8877_6655_4433_2211;
      test_gen = 64'h0123_4567_89ab_cdef;
      send_u64x2(test_epoch, test_floor);
      send_word(4'd8, 16'b0);
      tick(3);
      check(platform_trip == 0, "legal_fence_does_not_trip");
      check(saw_fence == 1, "fence_commit_pulses_valid");
      check(fence_epoch == test_epoch && fence_floor == test_floor, "fence_payload_little_endian");
      check(arm_proven == 1 && hp0_up == 1 && hp2_up == 1, "fence_authorizes_exact_platform_signals");
      active_neutral();
      check(platform_trip == 0 && saw_fence == 1,
            "same_toggle_frame_does_not_retrigger_or_clear_fence");

      vis_req = 1'b1;
      vis_epoch = test_epoch;
      vis_gen = test_gen;
      tick(3);
      send_u64x2(test_epoch, test_gen);
      send_word(4'd9, 16'b0);
      tick(3);
      check(platform_trip == 0, "legal_visibility_does_not_trip");
      check(saw_vis == 1 && vis_ack_epoch == test_epoch && vis_ack_gen == test_gen,
            "visibility_ack_is_bound_to_epoch_and_generation");
      active_neutral();
      tick(16);
      check(vis_ack == 0 && saw_vis == 1 && platform_trip == 0,
            "held_static_commit_does_not_repeat_or_trip");

      online = 1'b0;
      tick(4);
      check(platform_trip == 1 && arm_proven == 0,
            "online_loss_after_admission_is_fail_closed");
      $display("J3_PLATFORM_CASE happy_path fence=PASS vis=PASS online_loss=PASS");
    end
  endtask

  task wrong_key_case;
    begin
      reset_dut(); observe_neutral();
      send_word(4'd0, 16'h3344);
      gpio_o[31:28] = 4'hB; // deliberately wrong key during an open bundle
      tick(12);
      check(platform_trip == 1 && saw_fence == 0 && vis_ack == 0,
            "wrong_key_is_sticky_fail_closed");
      tick(12);
      check(platform_trip == 1, "wrong_key_static_level_does_not_retrigger_or_clear");
      reset_dut();
      check(platform_trip == 0, "only_full_reset_clears_trip");
      $display("J3_PLATFORM_CASE wrong_key sticky=PASS reset_recovery=PASS");
    end
  endtask

  task order_error_case;
    begin
      reset_dut(); observe_neutral();
      toggle = 1'b1;
      gpio_o[31:0] = AUTH | ({8'b0, toggle, 4'd1, 3'b000, 16'h3344});
      tick(16);
      check(platform_trip == 1 && fence_valid == 0 && vis_ack == 0,
            "out_of_order_word_is_sticky_fail_closed");
      $display("J3_PLATFORM_CASE order_error sticky=PASS");
    end
  endtask

  task no_vis_request_case;
    begin
      reset_dut(); observe_neutral();
      test_epoch = 64'h0123_4567_89ab_cdef;
      test_gen = 64'hfedc_ba98_7654_3210;
      send_u64x2(test_epoch, test_gen);
      send_word(4'd9, 16'b0);
      tick(4);
      check(platform_trip == 1 && vis_ack == 0,
            "visibility_payload_without_request_is_rejected");
      $display("J3_PLATFORM_CASE no_vis_request sticky=PASS");
    end
  endtask

  task direction_loss_case;
    integer n;
    begin
      reset_dut(); observe_neutral();
      toggle = 1'b1;
      gpio_o[31:0] = AUTH | ({8'b0, toggle, 4'd0, 3'b000, 16'h7788});
      tick(2);
      gpio_t[0] = 1'b1; // PS released a protocol output before toggle acknowledgment.
      tick(14);
      check(platform_trip == 1 && fence_valid == 0 && vis_ack == 0,
            "output_direction_loss_during_frame_is_rejected");
      $display("J3_PLATFORM_CASE direction_loss sticky=PASS");
    end
  endtask

  initial begin
    happy_path();
    wrong_key_case();
    order_error_case();
    no_vis_request_case();
    direction_loss_case();
    if (fails != 0) $fatal(1, "J3_PLATFORM_FAIL count=%0d", fails);
    $display("J3_PLATFORM_PASS cases=5 deployable=0");
    $finish;
  end
endmodule
