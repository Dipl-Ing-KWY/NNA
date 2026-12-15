// XSim only. This endpoint observes writes to the simulated DDR array.
// Neither the DDR sink nor its out-of-band closure event exists in the XSA.
  localparam logic [63:0] TEST_EPOCH=64'h0000000100000001, TEST_FLOOR=64'h00000000fffffffd;
  integer staged=0, closed=0, masked=0, released=0, submits=0, irq_edges=0, acks=0;
  integer baseline=0, starts=0, accepted_acks=0, level=0;
  always @(posedge clk) if (rstn) begin
    if (fault_mode!=0 || fault_used!=0 || isolated || gpio_i[54]) $fatal(1,"wire stop");
    if (dut.accelerator.start) starts<=starts+1;
    if (dut.accelerator.ack) accepted_acks<=accepted_acks+1;
    if (irq && !level) begin
      if (closed!=staged || !closed || masked!=released) $fatal(1,"early or duplicate IRQ");
      irq_edges<=irq_edges+1;
    end
    level<=irq;
    if (closed==staged && closed>released &&
        (m_hp0_arvalid || m_hp2_arvalid || m_hp0_awvalid || m_hp0_wvalid))
      $fatal(1,"new request after DDR closure");
  end
  task automatic stage_data(input integer step);
    integer i,fd,ep,tag,op,m,k,n,za,last,fail;
    string stem;
    begin
      check(j3_identity_checked && online && !irq && !vis_req && step==released+1 &&
            staged==released && step<=6,"slot not ready");
      stem=$sformatf("t%0d",step);
      fd=$fopen({stem,".command"},"r");
      check(fd!=0 && $fscanf(fd,"%d %d %d %d %d %d %d %d %d",ep,tag,op,m,k,n,za,last,fail)==9,"command");
      $fclose(fd);
      check(ep==1 && step==tag && !fail && (step==6)==last,"wrong tile or injection");
      job_a_bytes=m*((k+7)&~7);
      job_b_bytes=((n+15)/16)*k*16;
      job_c_bytes=m*((4*n+7)&~7);
      check(job_a_bytes>0 && job_a_bytes<=MAI_MAX_A_BYTES &&
            job_b_bytes>0 && job_b_bytes<=MAI_MAX_B_BYTES &&
            job_c_bytes>0 && job_c_bytes<=MAI_MAX_C_BYTES,"physical limits");
      $readmemh({stem,".a.mem"},tmp_a,0,job_a_bytes-1);
      $readmemh({stem,".b.mem"},tmp_b,0,job_b_bytes-1);
      for(i=0;i<job_a_bytes;i++) ddr[A_BASE+i]=tmp_a[i];
      for(i=0;i<job_b_bytes;i++) ddr[B_BASE+i]=tmp_b[i];
      for(i=0;i<job_c_bytes;i++) ddr[C_BASE+i]=8'hcc;
      for(i=0;i<64;i++) begin ddr[C_BASE-64+i]=8'ha5; ddr[C_BASE+job_c_bytes+i]=8'h5a; end
      for(i=0;i<4096;i++) wr_seen[i]=0;
      lane0_a_pos=0; lane0_b_pos=512; lane2_b_pos=0;
      job_rd0_start=rd0_bursts; job_rd2_start=rd2_bursts;
      job_rd0beat_start=rd0_beats_count; job_rd2beat_start=rd2_beats_count;
      job_wr_aw_start=wr_aw_count; job_wr_w_start=wr_w_count; job_wr_b_start=wr_b_count;
      job_cycle_start=cycle_count; baseline=committed; staged=step;
    end
  endtask
  task automatic ddr_closed(input integer step,bytes);
    integer i,limit;
    begin
      check(submits==step && staged==step && closed+1==step && bytes==job_c_bytes,"unexpected sink request");
      limit=0;
      while (!vis_req && !irq && limit<500000) begin @(negedge clk); limit++; end
      repeat(6) @(negedge clk);
      check(vis_req && !irq && vis_epoch==TEST_EPOCH && vis_gen==TEST_FLOOR+step &&
            vis_base==C_BASE && vis_bytes==bytes && starts==step,"wrong sink tag/region");
      check(!rd0_active && !rd2_active && !m_hp0_rvalid && !m_hp2_rvalid &&
            !wr_have_aw && !wr_have_w && !wr_pending_b && !m_hp0_bvalid,"DMA open at sink");
      check((rd0_beats_count-job_rd0beat_start)*8==job_a_bytes+expected_b_bytes(0) &&
            (rd2_beats_count-job_rd2beat_start)*8==expected_b_bytes(2) &&
            wr_aw_count-job_wr_aw_start==bytes/8 && wr_w_count-job_wr_w_start==bytes/8 &&
            wr_b_count-job_wr_b_start==bytes/8 && committed-baseline==bytes/8,"DDR coverage");
      for(i=0;i<bytes/8;i++) check(wr_seen[i]==1,"missing DDR word");
      check(proof_req>last_b && proof_req>last_r && proof_req>pd_end && pd_end>0,"early sink request");
      closed=step;
      $display("N2_DDR tile=%0d epoch=%0h gen=%0h base=%0h committed=%0d",step,vis_epoch,vis_gen,vis_base,committed-baseline);
    end
  endtask
  task automatic return_data(input integer step);
    integer fd,i;
    begin
      check(step==released+1 && step==acks && accepted_acks==acks && masked==step &&
            !irq && !vis_req && irq_edges==step && !level && online,"IRQ still active");
      audit_tile(step,0);
      for(i=0;i<64;i++)
        check(ddr[C_BASE-64+i]===8'ha5 && ddr[C_BASE+job_c_bytes+i]===8'h5a,"C guard");
      fd=$fopen($sformatf("t%0d.c.mem",step),"w");
      check(fd!=0,"no output file");
      for(i=0;i<job_c_bytes;i++) $fdisplay(fd,"%02x",ddr[C_BASE+i]);
      $fclose(fd);
      released=step;
    end
  endtask
  initial begin : serve_wire
    integer step,fd,polls,code,token,id_reads,ready,got;
    logic [31:0] a,b,reply;
    string name;
    repeat(6) @(negedge clk); rstn=1; repeat(12) @(negedge clk);
    id_reads=0; code=0;
    for(step=1;code!=9;step++) begin
      check(step<=2048,"wire command bound");
      name=$sformatf("q%0d.req",step);
      ready=0; polls=0;
      while(!ready && polls<8192) begin
        repeat(16) @(negedge clk); polls++;
        fd=$fopen("request.ready","r"); check(fd!=0,"missing transport marker");
        check($fseek(fd,step-1,0)==0,"wire marker position");
        got=$fgetc(fd);
        $fclose(fd);
        if(got==33) $fatal(1,"C caller stopped, see wire.log");
        ready=(got==88);
      end
      check(ready,"wire request timeout");
      fd=$fopen(name,"r");
      check(fd!=0,"wire request file");
      check($fscanf(fd,"%d %h %h %d",code,a,b,token)==4 && token==step,"wire sequence");
      $fclose(fd);
      reply=0;
      case(code)
        1: begin
          check(online,"read before admission"); axil_read(a,reply);
          if (!j3_identity_checked) id_reads++;
        end
        2: begin
          check(j3_identity_checked && online,"write before identity");
          if(a==MAI_REG_SUBMIT) begin
            check(submits+1==staged && b==MAI_SUBMIT_KEY,"unexpected submit");
            submits++;
          end
          if(a==MAI_REG_ACK_COMMIT) begin
            check(masked==staged && irq && acks+1==masked && b==MAI_ACK_KEY,"unexpected ACK");
            acks++;
          end
          axil_write(a,b);
        end
        3: begin
          check(!online || (staged==closed && closed>released && vis_req && !irq),"no permission to return frame");
          gpio_o[31:0]=a;
          repeat(12) @(negedge clk);
          reply=gpio_i[63:32]; repeat(2) @(negedge clk);
          check(reply===gpio_i[63:32],"unstable EMIO echo");
        end
        4: begin
          check(!j3_identity_checked && online && id_reads==28 && a==BEE_SIM_BUILD_ID,"identity");
          j3_identity_checked=1;
        end
        5: stage_data(a);
        6: begin ddr_closed(a,b); reply=job_c_bytes; end
        7: begin
          check(closed==a && masked+1==a && irq && irq_edges==a && gpio_i[59],"missing level");
          masked=a; reply=1;
        end
        8: begin return_data(a); reply=job_c_bytes; end
        9: begin
          check(released==6 && submits==6 && starts==6 && irq_edges==6 &&
                accepted_acks==6 && acks==6 && !irq && online,"session totals");
          reply=6;
        end
        10: begin check(step==1 && gpio_i[53] && !online,"neutral"); reply=gpio_i[63:32]; end
        default: $fatal(1,"unknown command");
      endcase
      check(!$isunknown(reply),"unknown wire response");
      fd=$fopen($sformatf("q%0d.rsp",step),"w"); check(fd!=0,"wire response file");
      $fdisplay(fd,"%08h %0d",reply,step);
      $fclose(fd);
    end
    $display("N2_WIRE_SV_OK requests=%0d submits=%0d starts=%0d irqs=%0d acks=%0d",step-1,submits,starts,irq_edges,acks);
    $finish;
  end
endmodule
`default_nettype wire
