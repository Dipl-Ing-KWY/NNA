`timescale 1ns/1ps
`default_nettype none
// Pin-level edge cases. MMIO and minimum-tile helpers adapted from the
// guard fixture at 814f00b. No DUT internals or platform APIs are used.
module tb_mai_j2_fence_edges;
    import mai_v2_pkg::*;
    logic clk, rstn, arm_proven;
    wire irq;
    wire vis_req;
    wire [63:0] vis_epoch, vis_gen;
    logic vis_ack;
    logic [63:0] vis_ack_epoch, vis_ack_gen;
    logic [31:0] s_axi_awaddr;
    logic [2:0] s_axi_awprot;
    logic s_axi_awvalid;
    wire s_axi_awready;
    logic [31:0] s_axi_wdata;
    logic [3:0] s_axi_wstrb;
    logic s_axi_wvalid;
    wire s_axi_wready;
    wire [1:0] s_axi_bresp;
    wire s_axi_bvalid;
    logic s_axi_bready;
    logic [31:0] s_axi_araddr;
    logic [2:0] s_axi_arprot;
    logic s_axi_arvalid;
    wire s_axi_arready;
    wire [31:0] s_axi_rdata;
    wire [1:0] s_axi_rresp;
    wire s_axi_rvalid;
    logic s_axi_rready;
    wire [5:0] m_hp0_arid;
    wire [31:0] m_hp0_araddr;
    wire [3:0] m_hp0_arlen;
    wire [2:0] m_hp0_arsize;
    wire [1:0] m_hp0_arburst;
    wire m_hp0_arvalid;
    logic m_hp0_arready;
    logic [5:0] m_hp0_rid;
    logic [63:0] m_hp0_rdata;
    logic [1:0] m_hp0_rresp;
    logic m_hp0_rlast, m_hp0_rvalid;
    wire m_hp0_rready;
    wire [5:0] m_hp2_arid;
    wire [31:0] m_hp2_araddr;
    wire [3:0] m_hp2_arlen;
    wire [2:0] m_hp2_arsize;
    wire [1:0] m_hp2_arburst;
    wire m_hp2_arvalid;
    logic m_hp2_arready;
    logic [5:0] m_hp2_rid;
    logic [63:0] m_hp2_rdata;
    logic [1:0] m_hp2_rresp;
    logic m_hp2_rlast, m_hp2_rvalid;
    wire m_hp2_rready;
    wire [5:0] m_hp0_awid;
    wire [31:0] m_hp0_awaddr;
    wire [3:0] m_hp0_awlen;
    wire [2:0] m_hp0_awsize;
    wire [1:0] m_hp0_awburst;
    wire m_hp0_awvalid;
    logic m_hp0_awready;
    wire [5:0] m_hp0_wid;
    wire [63:0] m_hp0_wdata;
    wire [7:0] m_hp0_wstrb;
    wire m_hp0_wlast, m_hp0_wvalid;
    logic m_hp0_wready;
    logic [5:0] m_hp0_bid;
    logic [1:0] m_hp0_bresp;
    logic m_hp0_bvalid;
    wire m_hp0_bready;
    logic fence_valid, platform_trip, hp0_up, hp2_up;
    logic [63:0] fence_epoch, fence_floor;
    wire online, isolated;
    wire [7:0] isolate_cause;
    wire [31:0] vis_base, vis_bytes, obs_ar0, obs_ar2, obs_r0, obs_r2;
    wire [31:0] obs_aw, obs_w, obs_b, obs_cycles, obs_wait;
    mai_j2_fenced_top dut (.*);
    localparam logic [31:0] A = 32'h0001_0000, B = 32'h0002_0000, C = 32'h0003_0000;
    logic [7:0] a_mem [0:7], b_mem [0:15], c_mem [0:7];
    logic [63:0] a_word, b_lo, b_hi, c_word;
    integer tag;

    initial clk = 1'b0;
    always #5 clk = !clk;
    initial begin
        #1000000;
        $fatal(1, "transport guard timed out, tag=%0d", tag);
    end

    // All tasks enter and leave on a falling edge. Each VALID is held to
    // handshake. The owner never has more than one MMIO access in flight.
    task automatic tick;
        begin @(negedge clk); end
    endtask
    task automatic wr(input logic [31:0] addr, data);
        begin
            s_axi_awaddr = addr;
            s_axi_wdata = data;
            s_axi_awvalid = 1;
            s_axi_wvalid = 1;
            while (!(s_axi_awready && s_axi_wready)) tick();
            tick();
            s_axi_awvalid = 0;
            s_axi_wvalid = 0;
            if (!s_axi_bvalid) tick();
            if (!s_axi_bvalid) $fatal(1,"AW/W to BVALID over 2");
            if (s_axi_bresp !== 0) $fatal(1,"failed write addr=%h",addr);
            tick();
        end
    endtask
    task automatic check(input logic [31:0] addr, expected);
        begin
            s_axi_araddr = addr;
            s_axi_arvalid = 1;
            while (!s_axi_arready) tick();
            tick();
            s_axi_arvalid = 0;
            if (!s_axi_rvalid) $fatal(1,"AR to RVALID over 1");
            if (s_axi_rresp !== 0 || s_axi_rdata !== expected)
                $fatal(1,"tag=%0d addr=%h read=%h want=%h",tag,addr,s_axi_rdata,expected);
            tick();
        end
    endtask
    task automatic cold;
        begin
            rstn = 0;
            arm_proven = 1; hp0_up = 1; hp2_up = 1;
            fence_valid = 0; platform_trip = 0;
            tag = tag + 1;
            fence_epoch = {32'd1,tag};
            fence_floor = {32'd2,tag} - 1'b1;
            s_axi_awvalid = 0; s_axi_wvalid = 0; s_axi_arvalid = 0;
            s_axi_awaddr = 0; s_axi_wdata = 0; s_axi_araddr = 0;
            s_axi_awprot = 0; s_axi_arprot = 0; s_axi_wstrb = 4'hf;
            s_axi_bready = 1; s_axi_rready = 1;
            vis_ack = 0; vis_ack_epoch = 0; vis_ack_gen = 0;
            m_hp0_arready = 0; m_hp2_arready = 0;
            m_hp0_rvalid = 0; m_hp2_rvalid = 0;
            m_hp0_rdata = a_word; m_hp2_rdata = b_lo;
            m_hp0_rlast = 1; m_hp2_rlast = 0;
            m_hp0_rid = 0; m_hp2_rid = 0;
            m_hp0_rresp = 0; m_hp2_rresp = 0;
            m_hp0_awready = 0; m_hp0_wready = 0;
            m_hp0_bid = 0; m_hp0_bresp = 0; m_hp0_bvalid = 0;
            repeat (3) tick();
            rstn = 1;
            tick();
            if ({irq,vis_req,m_hp0_arvalid,m_hp2_arvalid,m_hp0_awvalid,m_hp0_wvalid} !== 6'd0)
                $fatal(1,"reset did not disarm the complete test fabric");
            if (online || isolated) $fatal(1,"cold unlocked");
        end
    endtask
    task automatic admit;
        begin
            fence_valid = 1;
            tick();
            fence_valid = 0;
            if (!online || isolated) $fatal(1,"no valid edge");
            check(MAI_REG_STATE,MAI_STATE_DISARMED);
        end
    endtask
    task automatic denied;
        begin
            s_axi_awaddr = MAI_REG_ARM_EPOCH_LO; s_axi_wdata = tag;
            s_axi_awvalid = 1; s_axi_wvalid = 1;
            while (!(s_axi_awready && s_axi_wready)) tick();
            tick();
            s_axi_awvalid = 0; s_axi_wvalid = 0;
            if (!s_axi_bvalid) tick();
            if (!s_axi_bvalid || s_axi_bresp !== 2) $fatal(1,"not denied");
            tick();
        end
    endtask
    task automatic submit_arm(input logic [63:0] e, f);
        begin
            wr(MAI_REG_ARM_EPOCH_LO,e[31:0]); wr(MAI_REG_ARM_EPOCH_HI,e[63:32]);
            wr(MAI_REG_ARM_FLOOR_LO,f[31:0]); wr(MAI_REG_ARM_FLOOR_HI,f[63:32]);
            wr(MAI_REG_ARM_COMMIT,MAI_ARM_KEY);
        end
    endtask
    task automatic launch;
        begin
            cold();
            admit();
            wr(MAI_REG_ARM_EPOCH_LO,tag); wr(MAI_REG_ARM_EPOCH_HI,1);
            wr(MAI_REG_ARM_FLOOR_LO,tag-1); wr(MAI_REG_ARM_FLOOR_HI,2);
            wr(MAI_REG_ARM_COMMIT,MAI_ARM_KEY);
            check(MAI_REG_STATE,MAI_STATE_READY);
            wr(MAI_REG_D_EPOCH_LO,tag); wr(MAI_REG_D_EPOCH_HI,1);
            wr(MAI_REG_D_GEN_LO,tag); wr(MAI_REG_D_GEN_HI,2);
            wr(MAI_REG_D_OP,MAI_OP_GEMV);
            wr(MAI_REG_D_M,1); wr(MAI_REG_D_K,1); wr(MAI_REG_D_N,1);
            wr(MAI_REG_D_ZA,0);
            wr(MAI_REG_D_A_IOVA,A); wr(MAI_REG_D_A_BYTES,8);
            wr(MAI_REG_D_B_IOVA,B); wr(MAI_REG_D_B_BYTES,16);
            wr(MAI_REG_D_C_IOVA,C); wr(MAI_REG_D_C_BYTES,8);
            wr(MAI_REG_D_FLAGS,0);
            wr(MAI_REG_SUBMIT,MAI_SUBMIT_KEY);
            check(MAI_REG_CONTROL_RC,MAI_ERR_OK);
            while (!(m_hp0_arvalid && m_hp2_arvalid)) tick();
            if ({m_hp0_araddr,m_hp0_arlen,m_hp2_araddr,m_hp2_arlen} !== {A,4'd0,B,4'd1})
                $fatal(1,"min input routing");
        end
    endtask
    task automatic first_reads(input logic hold_ar0, fault0, fault2);
        begin
            m_hp0_arready = !hold_ar0;
            m_hp2_arready = 1;
            tick();
            m_hp0_arready = 0; m_hp2_arready = 0;
            m_hp0_rvalid = !hold_ar0; m_hp2_rvalid = 1;
            m_hp0_rresp = fault0 ? 2'b10 : 2'b00;
            m_hp2_rresp = fault2 ? 2'b10 : 2'b00;
            if ((!hold_ar0 && !m_hp0_rready) || !m_hp2_rready)
                $fatal(1,"first response cannot handshake");
            tick();
            m_hp0_rvalid = 0;
            m_hp2_rlast = 1; m_hp2_rdata = b_hi;
            while (!m_hp2_rready) tick();
            tick();
            m_hp2_rvalid = 0;
        end
    endtask
    task automatic wait_write;
        begin
            launch();
            first_reads(0,0,0);
            while (!(m_hp0_wvalid && m_hp0_awvalid)) tick();
            if ({m_hp0_awaddr,m_hp0_wdata,m_hp0_wstrb,m_hp0_wlast} !== {C,c_word,8'hff,1'b1})
                $fatal(1,"min output differs from frozen bytes");
        end
    endtask
    task automatic quarantined(input logic [31:0] err, stage);
        begin
            while (!irq) tick();
            check(MAI_REG_T_VALID,1); check(MAI_REG_STATE,MAI_STATE_QUARANTINED);
            check(MAI_REG_T_GEN_LO,tag); check(MAI_REG_T_EPOCH_LO,tag);
            check(MAI_REG_T_ERROR,err); check(MAI_REG_FAULT_STAGE,stage);
            check(MAI_REG_T_PROOF,0);
            if (vis_req || !irq) $fatal(1,"failed job left quarantine");
        end
    endtask
    task automatic finish_b;
        begin
            if (!m_hp0_bready) $fatal(1,"missing B obligation");
            m_hp0_bvalid = 1;
            tick();
            m_hp0_bvalid = 0;
        end
    endtask
    task automatic trapped(input logic [7:0] reason);
        begin
            if (isolated !== 1 || isolate_cause !== reason || vis_req !== 0)
                $fatal(1,"cause=%0d expected %0d, tag=%d",isolate_cause,reason,tag);
            hp2_up = 1; hp0_up = 1; platform_trip = 0; arm_proven = 1;
            fence_valid = 1;
            tick();
            fence_valid = 0;
            if (!isolated || isolate_cause !== reason) $fatal(1,"lost first failure");
            denied();
        end
    endtask
    task automatic half(input logic aw_first);
        begin
            s_axi_awaddr = MAI_REG_ARM_EPOCH_LO; s_axi_wdata = tag;
            s_axi_awvalid = aw_first; s_axi_wvalid = !aw_first;
            while (!(s_axi_awready && s_axi_wready)) tick();
            tick();
            s_axi_awvalid = 0; s_axi_wvalid = 0;
        end
    endtask
    task automatic mate(input logic aw_first);
        begin
            s_axi_awvalid = !aw_first; s_axi_wvalid = aw_first;
            if (!(aw_first ? s_axi_wready : s_axi_awready)) $fatal(1,"mate blocked");
            tick();
            s_axi_awvalid = 0; s_axi_wvalid = 0;
            if (!s_axi_bvalid) tick();
            if (!s_axi_bvalid || s_axi_bresp !== 2) $fatal(1,"poison write accepted");
            tick();
        end
    endtask
    task automatic missing_half(input logic aw_first);
        begin
            cold(); admit(); half(aw_first);
            repeat (14) tick();
            if (isolated) $fatal(1,"tripped before 16");
            tick();
            if (!isolated) $fatal(1,"missing 16-cycle trip");
            mate(aw_first); trapped(5); check(MAI_REG_DIRTY,0);
        end
    endtask
    task automatic response_stall(input logic is_read);
        begin
            cold(); admit();
            if (is_read) begin
                s_axi_rready = 0;
                check(MAI_REG_BUILD_ID,32'h4a320002);
            end else begin
                s_axi_bready = 0;
                wr(MAI_REG_ARM_EPOCH_LO,tag);
            end
            repeat (14) tick();
            if (isolated) $fatal(1,"short backpressure trip");
            repeat (3) tick();
            if (!isolated) $fatal(1,"no response deadline");
            if (is_read && {s_axi_rvalid,s_axi_rresp,s_axi_rdata} !== {1'b1,2'b00,32'h4a320002})
                $fatal(1,"changed R");
            if (!is_read && {s_axi_bvalid,s_axi_bresp} !== 3'b100) $fatal(1,"changed B");
            s_axi_rready = 1; s_axi_bready = 1; tick();
            trapped(5);
        end
    endtask
    task automatic request_proof;
        begin
            wait_write();
            vis_ack_epoch = {32'd1,tag}; vis_ack_gen = {32'd2,tag};
            vis_ack = 1;
            m_hp0_wready = 1;
            tick();
            finish_b();
            repeat (4) tick();
            if (obs_b !== 1 || obs_w !== 1 || obs_aw !== 0 || vis_req || irq ||
                isolated || !m_hp0_awvalid) $fatal(1,"early B retired");
            m_hp0_awready = 1; tick();
            while (!vis_req) tick();
            repeat (4) tick();
            if (!vis_req || irq || {vis_base,vis_bytes} !== {C,32'd8} ||
                {vis_epoch,vis_gen} !== {vis_ack_epoch,vis_ack_gen}) $fatal(1,"proof tuple");
        end
    endtask
    initial begin
        tag = 0;
        rstn = 0;
        $readmemh("min_t000_a.mem",a_mem);
        $readmemh("min_t000_b.mem",b_mem);
        $readmemh("min_t000_c.mem",c_mem);
        for (integer i=0; i<8; i=i+1) begin
            a_word[i*8+:8] = a_mem[i];
            b_lo[i*8+:8] = b_mem[i];
            b_hi[i*8+:8] = b_mem[8+i];
            c_word[i*8+:8] = c_mem[i];
        end
        tick();
        cold();
        hp2_up = 0; fence_valid = 1; tick();
        hp2_up = 1; tick();
        if (online) $fatal(1,"held fence");
        fence_valid = 0; tick();
        s_axi_araddr = MAI_REG_BUILD_ID; s_axi_arvalid = 1;
        while (!s_axi_arready) tick();
        tick(); s_axi_arvalid = 0;
        if ({s_axi_rvalid,s_axi_rresp,s_axi_rdata} !== {1'b1,2'b10,32'd0}) $fatal(1,"read leak");
        tick(); denied();
        half(1);
        fence_valid = 1; tick();
        if (online) $fatal(1,"admitted half-write");
        mate(1);
        tick();
        if (online) $fatal(1,"accepted stale fence");
        fence_valid = 0; tick();
        admit(); check(MAI_REG_DIRTY,0);
        check(MAI_REG_BUILD_ID,32'h4a320002);
        $display("EDGE_PASS admission");
        submit_arm(fence_epoch ^ (64'd1<<40),fence_floor);
        check(MAI_REG_CONTROL_RC,MAI_ERR_NO_PROOF);
        submit_arm(fence_epoch,fence_floor ^ (64'd1<<40));
        check(MAI_REG_CONTROL_RC,MAI_ERR_NO_PROOF);
        check(MAI_REG_STATE,MAI_STATE_DISARMED);
        submit_arm(fence_epoch,fence_floor); check(MAI_REG_STATE,MAI_STATE_READY);
        $display("EDGE_PASS authorized_tags");
        missing_half(1); missing_half(0);
        $display("EDGE_PASS missing_aw_w");
        response_stall(0); response_stall(1);
        $display("EDGE_PASS held_b_r");
        launch();
        hp2_up = 0; tick(); trapped(2);
        if (!m_hp0_arvalid || !m_hp2_arvalid || m_hp0_araddr !== A || m_hp2_araddr !== B)
            $fatal(1,"dropped held AR on stop");
        first_reads(0,0,0);
        repeat (12) tick();
        check(MAI_REG_T_VALID,0); check(MAI_REG_STATE,MAI_STATE_BUSY);
        if (irq || m_hp0_awvalid || m_hp0_wvalid) $fatal(1,"committed after stop");
        $display("EDGE_PASS hp2_held_ar");
        wait_write();
        hp0_up = 0; tick(); trapped(3);
        if (!m_hp0_awvalid || !m_hp0_wvalid || m_hp0_awaddr !== C || m_hp0_wdata !== c_word)
            $fatal(1,"withdrew held write");
        m_hp0_awready = 1; m_hp0_wready = 1; tick(); finish_b();
        check(MAI_REG_T_VALID,0);
        $display("EDGE_PASS hp0_held_write");
        wait_write(); m_hp0_awready = 1; m_hp0_wready = 1; tick();
        repeat (30) tick();
        if (vis_req || !m_hp0_bready || irq || isolated || obs_b != 0) $fatal(1,"invented B");
        platform_trip = 1; tick(); trapped(1); finish_b();
        if (irq || !isolated || vis_req || obs_b !== 0) $fatal(1,"late B released or recounted");
        check(MAI_REG_T_VALID,0);
        $display("EDGE_PASS timeout_missing_b");
        request_proof();
        vis_ack = 0; tick();
        vis_ack = 1; vis_ack_gen[63] = 1; tick();
        vis_ack_gen[63] = 0; repeat (6) tick();
        check(MAI_REG_T_VALID,0);
        if (irq || !vis_req || obs_wait < 10) $fatal(1,"stale held proof accepted");
        vis_ack = 0; tick();
        vis_ack = 1; tick(); vis_ack = 0;
        if (irq || vis_req) $fatal(1,"IRQ before T");
        tick();
        if (!irq || isolated || obs_ar0 !== 1 || obs_ar2 !== 1 || obs_aw !== 1 ||
            obs_r0 !== 1 || obs_r2 !== 2 || obs_cycles <= obs_wait) $fatal(1,"closure");
        check(MAI_REG_T_PROOF,MAI_SUCCESS_MASK);
        $display("EDGE_PASS early_b_fresh_ack");
        m_hp2_rvalid = 1; tick(); m_hp2_rvalid = 0;
        trapped(7);
        check(MAI_REG_T_PROOF,MAI_SUCCESS_MASK);
        if (!irq) $fatal(1,"late isolation hid old T");
        $display("EDGE_PASS stray_after_complete");
        request_proof();
        vis_ack = 0; tick();
        arm_proven = 0; vis_ack = 1; tick();
        trapped(4); check(MAI_REG_T_VALID,0);
        if (irq) $fatal(1,"revoked proof accepted");
        $display("EDGE_PASS revoke_wins");
        request_proof();
        vis_ack = 0; tick(); vis_ack = 1; m_hp0_rvalid = 1; tick(); m_hp0_rvalid = 0;
        trapped(6); quarantined(MAI_ERR_RD0,MAI_STAGE_READ0);
        $display("EDGE_PASS response_wins");
        cold(); m_hp0_bvalid = 1; fence_valid = 1; tick();
        m_hp0_bvalid = 0; fence_valid = 0; tick();
        if (online || !isolated || isolate_cause !== 8) $fatal(1,"unowned B not fenced");
        denied();
        cold(); admit(); check(MAI_REG_T_VALID,0);
        $display("EDGE_PASS reset_reentry");
        $display("J2F_EDGES_DONE");
        $finish;
    end
endmodule
`default_nettype wire
