`timescale 1ns/1ps
`ifdef MAI_BASELINE
  `define MAI_DUT mai_j2_mmio_baseline
`else
  `define MAI_DUT mai_j2_mmio
`endif
module tb_mmio_shadow;
  import mai_v2_pkg::*;
  reg clk = 1'b0;
  always #5 clk = ~clk;
  reg rstn = 1'b0;
  reg arm_proven = 1'b1;
  reg guard_stop = 1'b0;
  reg guard_online = 1'b1;
  reg [63:0] guard_epoch = 64'd1;
  reg [63:0] guard_floor = 64'd0;
  reg [31:0] awaddr = 0;
  reg [2:0] awprot = 0;
  reg awvalid = 0;
  wire awready;
  reg [31:0] wdata = 0;
  reg [3:0] wstrb = 4'hf;
  reg wvalid = 0;
  wire wready;
  wire [1:0] bresp;
  wire bvalid;
  reg bready = 1;
  reg [31:0] araddr = 0;
  reg [2:0] arprot = 0;
  reg arvalid = 0;
  wire arready;
  wire [31:0] rdata;
  wire [1:0] rresp;
  wire rvalid;
  reg rready = 1;
  wire irq, job_start, job_ack;
  wire [511:0] job_d;
  reg term_valid = 0;
  reg [31:0] term_error = 0, term_stage = 0, term_proof = 0;
  reg [31:0] rd0_bytes = 0, rd2_bytes = 0, wr_bytes = 0;
  reg [31:0] rd0_issued = 0, rd0_retired = 0, rd2_issued = 0, rd2_retired = 0;
  reg [31:0] wr_issued = 0, wr_retired = 0;

  `MAI_DUT dut (
    .clk(clk), .rstn(rstn), .arm_proven(arm_proven), .guard_stop(guard_stop),
    .guard_online(guard_online), .guard_epoch(guard_epoch), .guard_floor(guard_floor),
    .s_axi_awaddr(awaddr), .s_axi_awprot(awprot), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
    .s_axi_wdata(wdata), .s_axi_wstrb(wstrb), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
    .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready),
    .s_axi_araddr(araddr), .s_axi_arprot(arprot), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
    .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
    .irq(irq), .job_start(job_start), .job_ack(job_ack), .job_d(job_d),
    .term_valid(term_valid), .term_error(term_error), .term_stage(term_stage), .term_proof(term_proof),
    .rd0_bytes(rd0_bytes), .rd2_bytes(rd2_bytes), .wr_bytes(wr_bytes),
    .rd0_issued(rd0_issued), .rd0_retired(rd0_retired), .rd2_issued(rd2_issued),
    .rd2_retired(rd2_retired), .wr_issued(wr_issued), .wr_retired(wr_retired)
  );
  `undef MAI_DUT

  integer b_count = 0, r_count = 0, start_count = 0;
  reg [1:0] last_bresp = 2'bxx, last_rresp = 2'bxx;
  reg [31:0] last_rdata = 32'hxxxxxxxx;
  integer failures = 0;
  integer cycle_count = 0;
  always @(posedge clk) begin
    cycle_count <= cycle_count + 1;
    if (bvalid && bready) begin b_count <= b_count + 1; last_bresp <= bresp; end
    if (rvalid && rready) begin r_count <= r_count + 1; last_rresp <= rresp; last_rdata <= rdata; end
    if (job_start) start_count <= start_count + 1;
  end

  task fail(input [8*100-1:0] name);
    begin $display("J3_MMIO_FAIL %0s", name); failures = failures + 1; end
  endtask

  task check(input condition, input [8*100-1:0] name);
    begin if (condition !== 1'b1) fail(name); end
  endtask

  task reset_dut;
    begin
      rstn = 1'b0; awvalid = 0; wvalid = 0; arvalid = 0; bready = 1; rready = 1;
      repeat (4) @(negedge clk);
      rstn = 1'b1;
      repeat (4) @(negedge clk);
    end
  endtask

  task write_reg(input [31:0] address, input [31:0] value);
    integer before_b;
    begin
      before_b = b_count;
      @(negedge clk); awaddr = address; wdata = value; awvalid = 1; wvalid = 1;
      while (awready !== 1'b1 || wready !== 1'b1) @(negedge clk);
      @(posedge clk); #1;
      @(negedge clk); awvalid = 0; wvalid = 0;
      while (b_count == before_b) @(posedge clk);
      #1;
      check(last_bresp == 2'b00, "AXI write response OKAY");
    end
  endtask

  task read_reg(input [31:0] address, output [31:0] value);
    integer before_r;
    begin
      before_r = r_count;
      @(negedge clk); araddr = address; arvalid = 1;
      while (arready !== 1'b1) @(negedge clk);
      @(posedge clk); #1;
      @(negedge clk); arvalid = 0;
      while (r_count == before_r) @(posedge clk);
      #1;
      check(last_rresp == 2'b00, "AXI read response OKAY");
      value = last_rdata;
    end
  endtask

  task arm_ready;
    reg [31:0] rc;
    begin
      reset_dut();
      write_reg(MAI_REG_ARM_EPOCH_LO, 1);
      write_reg(MAI_REG_ARM_EPOCH_HI, 0);
      write_reg(MAI_REG_ARM_FLOOR_LO, 0);
      write_reg(MAI_REG_ARM_FLOOR_HI, 0);
      write_reg(MAI_REG_ARM_COMMIT, MAI_ARM_KEY);
      read_reg(MAI_REG_CONTROL_RC, rc);
      check(rc == MAI_ERR_OK, "arm_ready_RC_OK");
    end
  endtask

  task descriptor(
    input [31:0] m, k, n, epoch, gen,
    input [31:0] a_addr, a_len, b_addr, b_len, c_addr, c_len
  );
    begin
      // Consecutive MMIO writes: no testbench delay is inserted between B
      // response consumption and the next AW/W request.
      write_reg(MAI_REG_D_EPOCH_LO, epoch); write_reg(MAI_REG_D_EPOCH_HI, 0);
      write_reg(MAI_REG_D_GEN_LO, gen); write_reg(MAI_REG_D_GEN_HI, 0);
      write_reg(MAI_REG_D_OP, MAI_OP_GEMM); write_reg(MAI_REG_D_M, m);
      write_reg(MAI_REG_D_K, k); write_reg(MAI_REG_D_N, n); write_reg(MAI_REG_D_ZA, 0);
      write_reg(MAI_REG_D_A_IOVA, a_addr); write_reg(MAI_REG_D_A_BYTES, a_len);
      write_reg(MAI_REG_D_B_IOVA, b_addr); write_reg(MAI_REG_D_B_BYTES, b_len);
      write_reg(MAI_REG_D_C_IOVA, c_addr); write_reg(MAI_REG_D_C_BYTES, c_len);
      write_reg(MAI_REG_D_FLAGS, 0);
    end
  endtask

  task run_case(
    input [8*32-1:0] name, input [31:0] expected_rc,
    input [31:0] m, k, n, epoch, gen,
    input [31:0] a_addr, a_len, b_addr, b_len, c_addr, c_len,
    input integer expected_start
  );
    reg [31:0] rc;
    integer starts_before, cycles_before, submit_cycles;
    begin
      arm_ready();
      descriptor(m,k,n,epoch,gen,a_addr,a_len,b_addr,b_len,c_addr,c_len);
      starts_before = start_count;
      cycles_before = cycle_count;
      write_reg(MAI_REG_SUBMIT, MAI_SUBMIT_KEY);
      submit_cycles = cycle_count - cycles_before;
      read_reg(MAI_REG_CONTROL_RC, rc);
      check(rc == expected_rc, "expected_control_rc");
      check((start_count - starts_before) == expected_start, "job_start_matches_expected_acceptance");
      $display("J3_MMIO_CASE %0s rc=%0d expected=%0d starts=%0d expected_starts=%0d submit_cycles=%0d",
               name, rc, expected_rc, start_count-starts_before, expected_start, submit_cycles);
    end
  endtask

  task run_field_priority;
    reg [31:0] rc;
    integer starts_before;
    begin
      arm_ready();
      descriptor(0,1,1,1,2,32'h1000,8,32'h2000,16,32'h3000,8);
      write_reg(MAI_REG_D_FLAGS, 1);
      starts_before = start_count;
      write_reg(MAI_REG_SUBMIT, MAI_SUBMIT_KEY);
      read_reg(MAI_REG_CONTROL_RC, rc);
      check(rc == MAI_ERR_BAD_FIELD, "bad_field_precedes_shape_and_length");
      check(start_count == starts_before, "bad_field_does_not_start_job");
      $display("J3_MMIO_CASE field_priority rc=%0d expected=%0d starts=0 expected_starts=0 submit_cycles=0",
               rc, MAI_ERR_BAD_FIELD);
    end
  endtask

  initial begin
    #1000000;
    $fatal(1, "J3_MMIO_TIMEOUT");
  end

  initial begin
    // Default valid descriptor is 1x1x1 GEMM: A=8, B=16, C=8 bytes.
    run_case("valid", MAI_ERR_OK, 1,1,1, 1,2, 32'h1000,8, 32'h2000,16, 32'h3000,8, 1);
    run_case("shape", MAI_ERR_BAD_SHAPE, 0,1,1, 1,2, 32'h1000,8, 32'h2000,16, 32'h3000,8, 0);
    run_case("length", MAI_ERR_LENGTH, 1,1,1, 1,2, 32'h1000,16, 32'h2000,16, 32'h3000,8, 0);
    run_case("stale", MAI_ERR_STALE_TAG, 1,1,1, 2,2, 32'h1000,8, 32'h2000,16, 32'h3000,8, 0);
    run_case("align", MAI_ERR_ALIGN, 1,1,1, 1,2, 32'h1001,8, 32'h2000,16, 32'h3000,8, 0);
    run_case("overlap", MAI_ERR_OVERLAP, 1,1,1, 1,2, 32'h1000,8, 32'h1000,16, 32'h3000,8, 0);
    run_case("last_end_2p32", MAI_ERR_OK, 16,1,1, 1,2, 32'hffff_ff80,128, 32'h2000,16, 32'h3000,128, 1);
    run_case("past_end_2p32", MAI_ERR_RANGE, 16,1,1, 1,2, 32'hffff_ffc0,128, 32'h2000,16, 32'h3000,128, 0);
    run_case("high_dimension", MAI_ERR_BAD_SHAPE, 32'h0001_0001,1,1, 1,2,
             32'h1000,8, 32'h2000,16, 32'h3000,8, 0);
    run_case("stale_before_shape", MAI_ERR_STALE_TAG, 0,1,1, 2,2,
             32'h1000,0, 32'h2000,16, 32'h3000,8, 0);
    run_case("shape_before_length", MAI_ERR_BAD_SHAPE, 0,1,1, 1,2,
             32'h1000,8, 32'h2000,16, 32'h3000,8, 0);
    run_case("length_before_align", MAI_ERR_LENGTH, 1,1,1, 1,2,
             32'h1001,16, 32'h2000,16, 32'h3000,8, 0);
    run_case("align_before_overlap", MAI_ERR_ALIGN, 1,1,1, 1,2,
             32'h1001,8, 32'h1001,16, 32'h3000,8, 0);
    run_field_priority();
    if (failures != 0) $fatal(1, "J3_MMIO_FAIL count=%0d", failures);
    $display("J3_MMIO_PASS cases=14");
    $finish;
  end
endmodule
