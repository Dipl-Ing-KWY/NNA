// Simulation-only adapter instrumentation. The driver owns the transaction
// and its T, HWM and ACK checks. These timestamps are relative to start,
// and the per-channel stalls can overlap each other and arithmetic.
  integer ts0, first_ar, last_r, first_aw, last_b, pd_end, proof_req, irq_seen, ack_seen;
  integer ar0_wait, ar2_wait, r0_wait, r2_wait, aw_wait, w_wait, b_wait;
  always @(posedge clk) begin
    if (!rstn || dut.start) begin
      ts0 <= cycle_count;
      first_ar <= -1; last_r <= -1; first_aw <= -1; last_b <= -1;
      pd_end <= -1; proof_req <= -1; irq_seen <= -1; ack_seen <= -1;
      ar0_wait <= 0; ar2_wait <= 0; r0_wait <= 0; r2_wait <= 0;
      aw_wait <= 0; w_wait <= 0; b_wait <= 0;
    end else begin
      if (first_ar < 0 && ((m_hp0_arvalid && m_hp0_arready) || (m_hp2_arvalid && m_hp2_arready)))
        first_ar <= cycle_count-ts0;
      if ((m_hp0_rvalid && m_hp0_rready) || (m_hp2_rvalid && m_hp2_rready)) last_r <= cycle_count-ts0;
      if (m_hp0_awvalid && m_hp0_awready && first_aw < 0) first_aw <= cycle_count-ts0;
      if (m_hp0_bvalid && m_hp0_bready) last_b <= cycle_count-ts0;
      if (dut.engine.pd_done && pd_end < 0) pd_end <= cycle_count-ts0;
      if (vis_req && proof_req < 0) proof_req <= cycle_count-ts0;
      if (irq && irq_seen < 0) irq_seen <= cycle_count-ts0;
      if (dut.ack && ack_seen < 0) ack_seen <= cycle_count-ts0;
      if (m_hp0_arvalid && !m_hp0_arready) ar0_wait <= ar0_wait+1;
      if (m_hp2_arvalid && !m_hp2_arready) ar2_wait <= ar2_wait+1;
      if (m_hp0_rvalid && !m_hp0_rready) r0_wait <= r0_wait+1;
      if (m_hp2_rvalid && !m_hp2_rready) r2_wait <= r2_wait+1;
      if (m_hp0_awvalid && !m_hp0_awready) aw_wait <= aw_wait+1;
      if (m_hp0_wvalid && !m_hp0_wready) w_wait <= w_wait+1;
      if (m_hp0_bvalid && !m_hp0_bready) b_wait <= b_wait+1;
    end
  end
  task automatic audit_tile(input integer gen, fail);
    begin
      check(online && isolated == (fail != 0), "platform admission/isolation mismatch");
      if (fail)
        check(isolate_cause==7 && irq && proof_req<0 && ack_seen<0, "HP2 failure not contained");
      else begin
        check(!irq && !isolated && proof_req>last_r && proof_req>last_b &&
              pd_end>=0 && proof_req>pd_end && irq_seen>proof_req && ack_seen>irq_seen,
              "early visibility, IRQ or handoff");
        check(obs_r0==job_a_bytes/8+expected_b_bytes(0)/8 && obs_r2==expected_b_bytes(2)/8 &&
              obs_aw==job_c_bytes/8 && obs_w==obs_aw && obs_b==obs_aw, "wire retirement mismatch");
      end
      $display("J2_LINK gen=%0d start=%0d ar=%0d r=%0d aw=%0d b=%0d pd=%0d vis=%0d irq=%0d ack=%0d end=%0d ticks=%0d wait_vis=%0d",gen,ts0-job_cycle_start,first_ar,last_r,first_aw,last_b,pd_end,proof_req,irq_seen,ack_seen,cycle_count-ts0,obs_cycles,obs_wait);
      $display("J2_WIRE gen=%0d ar0=%0d ar2=%0d r0=%0d r2=%0d aw=%0d w=%0d b=%0d blocked_ar0=%0d blocked_ar2=%0d blocked_r0=%0d blocked_r2=%0d blocked_aw=%0d blocked_w=%0d blocked_b=%0d cause=%0d",gen,obs_ar0,obs_ar2,obs_r0,obs_r2,obs_aw,obs_w,obs_b,ar0_wait,ar2_wait,r0_wait,r2_wait,aw_wait,w_wait,b_wait,isolate_cause);
    end
  endtask
