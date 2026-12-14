  // Simulation of the PS EMIO bank, not a physical visibility provider.
  logic [63:0] gpio_o=0, gpio_t=64'hffffffff_00000000;
  wire [63:0] gpio_i;
  mai_j3_plane dut (.*);
  bit j3_identity_checked=0;
  always @(posedge clk) begin
    if(!rstn) j3_identity_checked <= 0;
    else if(!j3_identity_checked && (s_axi_awvalid || s_axi_wvalid ||
            m_hp0_arvalid || m_hp2_arvalid || m_hp0_awvalid || m_hp0_wvalid))
      $fatal(1,"J3 access before complete identity");
  end
  task automatic emio_send(input logic [3:0] op,input logic [15:0] value);
    integer timeout;
    begin
      @(negedge clk);
      gpio_o[31:0]={8'hae,gpio_o[23],op,3'b000,value};
      timeout=0;
      while(gpio_i[63]!==gpio_o[23] || gpio_i[52:32]!=={op,1'b1,value}) begin
        @(negedge clk); timeout=timeout+1;
        if(timeout>30 || isolated || gpio_i[54]) $fatal(1,"J3 no setup echo op %d",op);
      end
      repeat(2) @(negedge clk);
      if(gpio_i[52:32]!=={op,1'b1,value}) $fatal(1,"unstable J3 echo");
      gpio_o[23]=~gpio_o[23];
      timeout=0;
      while(gpio_i[63]!==gpio_o[23]) begin
        @(negedge clk); timeout=timeout+1;
        if(timeout>30 || isolated || gpio_i[54]) $fatal(1,"J3 transport refused op %d",op);
      end
    end
  endtask
  task automatic emio_proof(input logic [63:0] ep,gen,input logic [3:0] op);
    logic [127:0] value; integer i;
    begin
      value={gen,ep};
      for(i=0;i<8;i=i+1) begin
        if(irq || (op==9 && !vis_req)) $fatal(1,"premature terminal");
        emio_send(i[3:0],value[i*16+:16]);
      end
      emio_send(op,0);
      $display("J3_EMIO op=%0d ep=%0d gen=%0d",op,ep,gen);
    end
  endtask
  task automatic j3_read_reject(input logic [31:0] addr);
    integer t;
    begin
      @(negedge clk);s_axi_araddr=addr;s_axi_arvalid=1;s_axi_rready=0;t=0;
      do begin @(posedge clk);t=t+1;if(t>16)$fatal(1,"J3 boundary AR timeout");end while(!s_axi_arready);
      @(negedge clk);s_axi_arvalid=0;
      while(!s_axi_rvalid) begin @(negedge clk);t=t+1;if(t>16)$fatal(1,"J3 boundary R timeout");end
      if(s_axi_rresp!==2'b10 || s_axi_rdata!==0) $fatal(1,"J3 aliased read %h",addr);
      s_axi_rready=1;@(posedge clk);@(negedge clk);s_axi_rready=0;
    end
  endtask
  task automatic fence_open(input integer ep,input integer floor_gen);
    begin
      repeat(9) @(negedge clk);
      check(!online && !isolated && gpio_i[53],"boot must be neutral and closed");
      j3_read_reject(32'h43c00000);
      emio_proof(ep,floor_gen,8);
      repeat(3) @(negedge clk);
      check(online && !isolated && gpio_i[62],"missing admission");
      // Only after the simulated independent admission, before *any*
      // MMIO write, inspect the endpoint and every frozen capacity.
      check_reg(MAI_REG_ID,MAI_MAGIC);
      check_reg(MAI_REG_ABI,MAI_ABI_VERSION);
      check_reg(MAI_REG_BUILD_ID,BEE_SIM_BUILD_ID);
      check_reg(MAI_REG_CAPS,MAI_REQUIRED_CAPS);
      check_reg(MAI_REG_HASH0,MAI_HASH_LE0);
      check_reg(MAI_REG_HASH1,MAI_HASH_LE1);
      check_reg(MAI_REG_HASH2,MAI_HASH_LE2);
      check_reg(MAI_REG_HASH3,MAI_HASH_LE3);
      check_reg(MAI_REG_HASH4,MAI_HASH_LE4);
      check_reg(MAI_REG_HASH5,MAI_HASH_LE5);
      check_reg(MAI_REG_HASH6,MAI_HASH_LE6);
      check_reg(MAI_REG_HASH7,MAI_HASH_LE7);
      check_reg(MAI_REG_LIMIT_MAX_M,MAI_MAX_M);
      check_reg(MAI_REG_LIMIT_MAX_K,MAI_MAX_K);
      check_reg(MAI_REG_LIMIT_MAX_N,MAI_MAX_N);
      check_reg(MAI_REG_LIMIT_MAX_ZA,MAI_MAX_ZA);
      check_reg(MAI_REG_LIMIT_MAX_A_BYTES,MAI_MAX_A_BYTES);
      check_reg(MAI_REG_LIMIT_MAX_B_BYTES,MAI_MAX_B_BYTES);
      check_reg(MAI_REG_LIMIT_MAX_C_BYTES,MAI_MAX_C_BYTES);
      check_reg(MAI_REG_LIMIT_BASE_ALIGN,MAI_BASE_ALIGN);
      check_reg(MAI_REG_LIMIT_REGION_ALIGN,MAI_REGION_ALIGN);
      check_reg(MAI_REG_LIMIT_BEAT_BYTES,MAI_BEAT_BYTES);
      check_reg(MAI_REG_LIMIT_PANEL_COLS,MAI_PANEL_COLS);
      check_reg(MAI_REG_LIMIT_MAX_INFLIGHT,MAI_MAX_INFLIGHT);
      check_reg(MAI_REG_LIMIT_ADDR_BITS,MAI_ADDR_BITS);
      check_reg(MAI_REG_LIMIT_DESC_BYTES,MAI_DESC_BYTES);
      check_reg(MAI_REG_LIMIT_CLK_HZ_TARGET,MAI_CLK_HZ_TARGET);
      check_reg(MAI_REG_LIMIT_LAYOUT_BPANEL_V1,MAI_LAYOUT_BPANEL_V1);
      check_reg(MAI_REG_STATE,MAI_STATE_DISARMED);
      check_reg(MAI_REG_DIRTY,0);
      check_reg(MAI_REG_IRQ_LEVEL,0);
      check_reg(MAI_REG_T_VALID,0);
      check(!isolated && !irq && !vis_req,"unexpected pending state");
      @(negedge clk); j3_identity_checked=1;
      $display("J3_IDENTITY pre_write=1 hashes=8 limits=16 disarmed=1");
      // Deliberately invalid reads exist in this isolated BFM only.
      j3_read_reject(32'h00000000);
      j3_read_reject(32'h43c01000);
      j3_read_reject(32'h43c00001);
      $display("J3_WINDOW closed/relative/page/unaligned rejected");
    end
  endtask
