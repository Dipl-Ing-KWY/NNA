// Imported in a build-only copy of J2 pin helpers. No forced DUT state.
    task automatic send_bundle(input logic [3:0] op,input logic [63:0] epoch, number);
        logic [127:0] v;
        begin
            v={number,epoch};
            for(integer j=0;j<8;j=j+1) send_word(j[3:0],v[16*j+:16]);
            send_word(op,0);
        end
    endtask
    task automatic admit;
        begin
            repeat(10) tick();
            if(gpio_i[53]!==1 || isolated!==0 || online!==0) $fatal(1,"neutral");
            send_bundle(8,fence_epoch,fence_floor);
            repeat(4) tick();
            if(online!==1 || isolated!==0) $fatal(1,"admission");
            check(MAI_REG_BUILD_ID,GUARD ? 32'h4a340001 : 32'h4a330003);
        end
    endtask
    task automatic lost_hp2;
        begin
            gpio_o[26]=0;
            repeat(10) tick();
            gpio_o[26]=1;
            repeat(8) tick();
            if({isolated,isolate_cause,online,vis_req,irq}!=={1'b1,8'd1,3'b100})
                $fatal(1,"revoked HP2 token must isolate");
        end
    endtask
    task automatic frozen;
        begin
            repeat(16) begin
                tick();
                if({isolated,isolate_cause,vis_req,irq}!=={1'b1,8'd1,2'b00})
                    $fatal(1,"isolation or first cause lost");
            end
            check(MAI_REG_T_VALID,0);
            check(MAI_REG_STATE,MAI_STATE_BUSY);
        end
    endtask
    // Each scenario starts from a separate simulated cold fixture. No warm
    // recovery from lost clocks, no reuse of a quarantined physical buffer.
    task automatic gaps;
        begin
            launch();
            m_hp0_arready=1; m_hp2_arready=1; tick();
            m_hp0_arready=0; m_hp2_arready=0;
            m_hp0_rvalid=1; m_hp2_rvalid=1;
            if({m_hp0_rready,m_hp2_rready}!==2'b11) $fatal(1,"first return");
            tick();
            m_hp0_rvalid=0; m_hp2_rvalid=0;
            repeat(256) begin
                tick();
                if({vis_req,irq,isolated,m_hp0_awvalid,m_hp0_wvalid}!==5'b0 ||
                   obs_r0!==1 || obs_r2!==1 || obs_ar2!==1) $fatal(1,"last HP2 beat missing");
            end
            check(MAI_REG_T_VALID,0); check(MAI_REG_STATE,MAI_STATE_BUSY);
            lost_hp2();
            m_hp2_rdata=b_hi; m_hp2_rlast=1; m_hp2_rvalid=1;
            while(!m_hp2_rready) tick();
            tick(); m_hp2_rvalid=0;
            frozen();
            if(obs_r2!==1 || obs_aw!==0 || obs_w!==0 || obs_b!==0) $fatal(1,"late R recounted");
            $display("G0_GAP HP2_RLAST wait=256 observed_r2=1 late_pin_handshake=1 T=0 busy=1 isolated=1");

            wait_write();
            m_hp0_awready=1; m_hp0_wready=1; tick();
            repeat(256) begin
                tick();
                if({vis_req,irq,isolated,m_hp0_bready}!==4'b0001 ||
                   obs_aw!==1 || obs_w!==1 || obs_b!==0) $fatal(1,"HP0 B missing");
            end
            check(MAI_REG_T_VALID,0); check(MAI_REG_STATE,MAI_STATE_BUSY);
            lost_hp2(); finish_b(); frozen();
            if(obs_b!==0) $fatal(1,"late B recounted");
            $display("G0_GAP HP0_B wait=256 observed_b=0 late_pin_handshake=1 T=0 busy=1 isolated=1");

            wait_write();
            m_hp0_awready=1; m_hp0_wready=1; tick(); finish_b();
            while(!vis_req) tick();
            repeat(256) begin
                tick();
                if({vis_req,irq,isolated}!==3'b100 || obs_aw!==1 || obs_w!==1 ||
                   obs_b!==1 || obs_r0!==1 || obs_r2!==2) $fatal(1,"invented visibility");
            end
            check(MAI_REG_T_VALID,0); check(MAI_REG_STATE,MAI_STATE_BUSY);
            if({vis_epoch,vis_gen,vis_base,vis_bytes}!=={fence_epoch,fence_floor+64'd1,C,32'd8})
                $fatal(1,"wrong visibility key");
            lost_hp2(); frozen();
            $display("G0_GAP WITNESS wait=256 local_complete=1 visible=0 T=0 busy=1 isolated=1");
            $display("G0_GAPS_OBSERVED guard=%0d gate=HOLD",GUARD);
        end
    endtask
