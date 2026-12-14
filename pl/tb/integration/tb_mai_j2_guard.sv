`timescale 1ns/1ps
`default_nettype none
// Additional transport fault probes. Drive the public pins except for
// the explicit core-error injection in core_boundary. The main
// independent DDR scoreboard is in tb_mai_j2, not in this directed test.
module tb_mai_j2_guard;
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
    mai_j2_top dut (.*);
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
            while (!s_axi_bvalid) tick();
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
            while (!s_axi_rvalid) tick();
            if (s_axi_rresp !== 0 || s_axi_rdata !== expected)
                $fatal(1,"tag=%0d addr=%h read=%h want=%h",tag,addr,s_axi_rdata,expected);
            tick();
        end
    endtask
    task automatic reset_fabric;
        begin
            rstn = 0;
            arm_proven = 1;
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
            check(MAI_REG_STATE, MAI_STATE_DISARMED);
            check(MAI_REG_T_VALID, 0);
        end
    endtask
    // Exercise every complete frozen physical descriptor. The 63-byte
    // negative parser fixture cannot be represented by 16 full words.
    // Accepted cases deliberately stall both ARs until common test reset.
    task automatic admission;
        integer f, rc, count, accepted, j;
        reg [63:0] epoch, floor;
        reg [511:0] desc;
        reg [31:0] expected;
        reg [8*56-1:0] label_id;
        begin
            f = $fopen("guard_descriptors.mem","r");
            if (!f) $fatal(1,"descriptor table missing");
            rc = $fscanf(f,"%h %h",epoch,floor);
            if (rc != 2) $fatal(1,"descriptor context missing");
            count = 0;
            accepted = 0;
            while (!$feof(f)) begin
                rc = $fscanf(f,"%s %h %h",label_id,expected,desc);
                if (rc == 3) begin
                    count = count + 1;
                    reset_fabric();
                    wr(MAI_REG_ARM_EPOCH_LO,epoch[31:0]);
                    wr(MAI_REG_ARM_EPOCH_HI,epoch[63:32]);
                    wr(MAI_REG_ARM_FLOOR_LO,floor[31:0]);
                    wr(MAI_REG_ARM_FLOOR_HI,floor[63:32]);
                    wr(MAI_REG_ARM_COMMIT,MAI_ARM_KEY);
                    check(MAI_REG_STATE,MAI_STATE_READY);
                    for (j=0; j<MAI_DESC_BYTES/MAI_WORD_BYTES; j=j+1)
                        wr(MAI_REG_D_EPOCH_LO + j*MAI_WORD_BYTES,desc[32*j+:32]);
                    check(MAI_REG_DIRTY,32'hffff);
                    wr(MAI_REG_SUBMIT,MAI_SUBMIT_KEY);
                    check(MAI_REG_CONTROL_RC,expected);
                    check(MAI_REG_DIRTY,0);
                    if (expected == MAI_ERR_OK) begin
                        accepted = accepted + 1;
                        check(MAI_REG_STATE,MAI_STATE_BUSY);
                        check(MAI_REG_HWM_LO,desc[32*MAI_DW_GEN_LO+:32]);
                        check(MAI_REG_HWM_HI,desc[32*MAI_DW_GEN_HI+:32]);
                        if ({m_hp0_arvalid,m_hp2_arvalid} !== 2'b11 ||
                            m_hp0_araddr !== desc[32*MAI_DW_A_IOVA+:32] ||
                            m_hp2_araddr !== desc[32*MAI_DW_B_IOVA+:32])
                            $fatal(1,"accepted descriptor did not issue expected AR");
                    end else begin
                        check(MAI_REG_STATE,MAI_STATE_READY);
                        check(MAI_REG_HWM_LO,floor[31:0]);
                        check(MAI_REG_HWM_HI,floor[63:32]);
                        if ({irq,vis_req,m_hp0_arvalid,m_hp2_arvalid,m_hp0_awvalid,m_hp0_wvalid} !== 6'd0)
                            $fatal(1,"rejected descriptor caused a side effect");
                    end
                    $display("GUARD_DESCRIPTOR %0s rc=%0d",label_id,expected);
                end else if (!$feof(f)) $fatal(1,"malformed descriptor fixture");
            end
            $fclose(f);
            if (count != 18 || accepted != 4) $fatal(1,"descriptor suite incomplete");
        end
    endtask

    task automatic invalid_write(input logic [31:0] addr, input logic [3:0] strobe);
        begin
            wr(MAI_REG_ARM_EPOCH_LO,1);
            check(MAI_REG_DIRTY,32'h0001_0000);
            s_axi_awaddr = addr; s_axi_wstrb = strobe;
            s_axi_wdata = MAI_ARM_KEY;
            s_axi_awvalid = 1; s_axi_wvalid = 1;
            while (!(s_axi_awready && s_axi_wready)) tick();
            tick();
            s_axi_awvalid = 0; s_axi_wvalid = 0; s_axi_wstrb = 4'hf;
            while (!s_axi_bvalid) tick();
            if (s_axi_bresp !== 2'b10) $fatal(1,"expected SLVERR on write addr=%h",addr);
            tick();
            check(MAI_REG_DIRTY,0);
            check(MAI_REG_STATE,MAI_STATE_DISARMED);
        end
    endtask
    task automatic invalid_read(input logic [31:0] addr);
        begin
            wr(MAI_REG_ARM_EPOCH_LO,1);
            check(MAI_REG_DIRTY,32'h0001_0000);
            s_axi_araddr = addr; s_axi_arvalid = 1;
            while (!s_axi_arready) tick();
            tick();
            s_axi_arvalid = 0;
            while (!s_axi_rvalid) tick();
            if (s_axi_rresp !== 2'b10) $fatal(1,"expected SLVERR on read addr=%h",addr);
            tick();
            check(MAI_REG_DIRTY,0);
            check(MAI_REG_STATE,MAI_STATE_DISARMED);
        end
    endtask

    task automatic arbiter;
        begin
            reset_fabric();
            invalid_write(MAI_REG_ID,4'hf);
            invalid_write(MAI_REG_ARM_EPOCH_HI,4'h7);
            invalid_write(MAI_REG_ARM_COMMIT + 1,4'hf);
            invalid_write(MAI_WINDOW_BYTES + MAI_REG_ARM_COMMIT,4'hf);
            invalid_read(MAI_REG_SUBMIT);
            invalid_read(MAI_REG_ID + 1);
            invalid_read(MAI_WINDOW_BYTES + MAI_REG_ID);
            arm_proven = 0;
            wr(MAI_REG_ARM_EPOCH_LO,1); wr(MAI_REG_ARM_EPOCH_HI,0);
            wr(MAI_REG_ARM_FLOOR_LO,0); wr(MAI_REG_ARM_FLOOR_HI,0);
            wr(MAI_REG_ARM_COMMIT,MAI_ARM_KEY);
            check(MAI_REG_CONTROL_RC,MAI_ERR_NO_PROOF);
            check(MAI_REG_STATE,MAI_STATE_DISARMED);
            arm_proven = 1;
            // Accept AW, then hold concurrent W and AR. Stall each
            // response for several cycles before allowing it to retire.
            s_axi_awaddr = MAI_REG_ARM_EPOCH_LO;
            s_axi_awvalid = 1;
            s_axi_bready = 0;
            s_axi_rready = 0;
            while (!s_axi_awready) tick();
            tick();
            s_axi_awvalid = 0;
            s_axi_wdata = 1; s_axi_wvalid = 1;
            s_axi_araddr = MAI_REG_DIRTY; s_axi_arvalid = 1;
            while (!s_axi_wready) tick();
            tick();
            s_axi_wvalid = 0;
            while (!s_axi_bvalid) tick();
            repeat (4) begin
                if ({s_axi_bvalid,s_axi_bresp,s_axi_arready} !== 4'b1000)
                    $fatal(1,"write/read serialization");
                tick();
            end
            s_axi_bready = 1;
            while (!s_axi_arready) tick();
            tick();
            s_axi_arvalid = 0;
            while (!s_axi_rvalid) tick();
            repeat (4) begin
                if ({s_axi_rvalid,s_axi_rresp,s_axi_rdata} !== {1'b1,2'b00,32'd65536})
                    $fatal(1,"stalled read response unstable");
                tick();
            end
            s_axi_rready = 1;
            tick();
            wr(MAI_REG_ARM_COMMIT,MAI_ARM_KEY);
            check(MAI_REG_CONTROL_RC,MAI_ERR_PARTIAL);
            check(MAI_REG_DIRTY,0);
            $display("GUARD_CASE no_proof_half_write_concurrent_read stalled_responses=stable");
        end
    endtask

    task automatic launch;
        begin
            tag = tag + 1;
            reset_fabric();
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
    task automatic held_write(input logic hold_aw, hold_w);
        begin
            wait_write();
            // An unowed HP2 response is a protocol violation. It stays
            // asserted to the common fabric reset, including quarantine.
            m_hp2_rvalid = 1;
            m_hp0_awready = !hold_aw;
            m_hp0_wready = !hold_w;
            tick();
            m_hp0_awready = 0; m_hp0_wready = 0;
            quarantined(MAI_ERR_RD2,MAI_STAGE_READ2);
            check(MAI_REG_T_WR_BYTES,hold_w ? 0 : 8);
            if ({m_hp0_awvalid,m_hp0_wvalid} !== {hold_aw,hold_w} ||
                m_hp0_awaddr !== C || m_hp0_wdata !== c_word)
                $fatal(1,"first fault withdrew pending AW or W");
            m_hp0_awready = 1; m_hp0_wready = 1;
            tick();
            finish_b();
            check(MAI_REG_T_WR_ISSUED,1); check(MAI_REG_T_WR_RETIRED,0);
            check(MAI_REG_T_WR_BYTES,hold_w ? 0 : 8);
            quarantined(MAI_ERR_RD2,MAI_STAGE_READ2);
            $display("GUARD_CASE held_aw=%b held_w=%b immutable=1",hold_aw,hold_w);
        end
    endtask

    // Fault injection at the PD / integration boundary, not a naturally
    // induced compute fault. HP0 has an already offered AR, HP2 finishes
    // the first 128 B of a longer command on the PD fault edge.
    task automatic core_boundary;
        integer i, j;
        reg [7:0] packed_b [0:287];
        begin
            tag = tag + 1;
            reset_fabric();
            $readmemh("one_mv_t000_b.mem",packed_b);
            wr(MAI_REG_ARM_EPOCH_LO,tag); wr(MAI_REG_ARM_EPOCH_HI,1);
            wr(MAI_REG_ARM_FLOOR_LO,tag-1); wr(MAI_REG_ARM_FLOOR_HI,2);
            wr(MAI_REG_ARM_COMMIT,MAI_ARM_KEY);
            wr(MAI_REG_D_EPOCH_LO,tag); wr(MAI_REG_D_EPOCH_HI,1);
            wr(MAI_REG_D_GEN_LO,tag); wr(MAI_REG_D_GEN_HI,2);
            wr(MAI_REG_D_OP,MAI_OP_GEMV);
            wr(MAI_REG_D_M,1); wr(MAI_REG_D_K,9); wr(MAI_REG_D_N,17);
            wr(MAI_REG_D_ZA,113);
            wr(MAI_REG_D_A_IOVA,A); wr(MAI_REG_D_A_BYTES,16);
            wr(MAI_REG_D_B_IOVA,B); wr(MAI_REG_D_B_BYTES,288);
            wr(MAI_REG_D_C_IOVA,C); wr(MAI_REG_D_C_BYTES,72);
            wr(MAI_REG_D_FLAGS,0); wr(MAI_REG_SUBMIT,MAI_SUBMIT_KEY);
            while (!(m_hp0_arvalid && m_hp2_arvalid)) tick();
            if (m_hp2_arlen !== 4'd15 || m_hp2_araddr !== B) $fatal(1,"wrong fault precondition");
            m_hp2_arready = 1;
            tick();
            m_hp2_arready = 0;
            for (i=0; i<16; i=i+1) begin
                if (i == 15) begin
                    // Drain the skid register before cancellation removes
                    // the private sink's ready. RLAST must still transfer.
                    m_hp2_rvalid = 0;
                    tick();
                end
                for (j=0; j<8; j=j+1) m_hp2_rdata[8*j+:8] = packed_b[i*8+j];
                m_hp2_rvalid = 1;
                m_hp2_rlast = i == 15;
                if (i == 15) force dut.engine.pd.core_error = 1'b1;
                @(posedge clk);
                if (m_hp2_rready !== 1'b1) $fatal(1,"read did not handshake on PD error edge");
                tick();
            end
            release dut.engine.pd.core_error;
            if (m_hp2_arvalid) $fatal(1,"new AR after PD first fault");
            if (!m_hp0_arvalid || m_hp0_araddr !== A) $fatal(1,"old AR withdrawn on PD fault");
            // Unowed response one edge later must not take first-fault priority.
            m_hp2_rresp = 2'b10;
            tick();
            quarantined(MAI_ERR_CORE,MAI_STAGE_COMPUTE);
            check(MAI_REG_T_RD2_BYTES,128);
            check(MAI_REG_T_RD2_RETIRED,0);
            if (m_hp2_arvalid || !m_hp0_arvalid) $fatal(1,"offer set changed in quarantine");
            $display("GUARD_CASE pd_core_fault_on_rlast no_new_ar=1 held_ar=1 rd2_bytes=128");
        end
    endtask

    task automatic malformed_responses;
        begin
            launch();
            m_hp0_arready = 1;
            tick();
            m_hp0_rvalid = 1; m_hp0_rid = 6'd1;
            tick();
            m_hp0_rvalid = 0;
            quarantined(MAI_ERR_RD0,MAI_STAGE_READ0);
            check(MAI_REG_T_RD0_RETIRED,0);
            $display("GUARD_CASE bad_rid lane=0");
            launch();
            m_hp2_arready = 1;
            tick();
            m_hp2_rvalid = 1; m_hp2_rlast = 1;
            tick();
            m_hp2_rvalid = 0;
            quarantined(MAI_ERR_RD2,MAI_STAGE_READ2);
            check(MAI_REG_T_RD2_RETIRED,0);
            $display("GUARD_CASE early_rlast lane=2");
            wait_write();
            m_hp0_awready = 1; m_hp0_wready = 1;
            tick();
            m_hp0_bid = 6'd1;
            finish_b();
            quarantined(MAI_ERR_WRITE,MAI_STAGE_WRITE);
            check(MAI_REG_T_WR_RETIRED,0);
            wr(MAI_REG_ACK_COMMIT,MAI_ACK_KEY);
            check(MAI_REG_CONTROL_RC,MAI_ERR_BUSY);
            wr(MAI_REG_SUBMIT,MAI_SUBMIT_KEY);
            check(MAI_REG_CONTROL_RC,MAI_ERR_BUSY);
            quarantined(MAI_ERR_WRITE,MAI_STAGE_WRITE);
            $display("GUARD_CASE bad_bid no_ack_or_submit=1");
        end
    endtask
    task automatic early_b;
        begin
            // If another port faults after an early good B, the first-fault
            // bank must still show zero retirements until AW handshakes.
            wait_write();
            m_hp0_wready = 1;
            tick();
            finish_b();
            m_hp2_rvalid = 1;
            tick();
            quarantined(MAI_ERR_RD2,MAI_STAGE_READ2);
            check(MAI_REG_T_WR_ISSUED,1);
            check(MAI_REG_T_WR_BYTES,8);
            check(MAI_REG_T_WR_RETIRED,0);
            if (!m_hp0_awvalid || m_hp0_awaddr !== C) $fatal(1,"early B lost pending AW");
            m_hp0_awready = 1;
            tick();
            check(MAI_REG_T_WR_RETIRED,0);

            wait_write();
            m_hp0_wready = 1;
            tick();
            finish_b();
            repeat (8) tick();
            if (irq || vis_req || !m_hp0_awvalid || m_hp0_awaddr !== C || m_hp0_bready)
                $fatal(1,"early B did not preserve the pending address");
            check(MAI_REG_T_VALID,0);
            m_hp0_awready = 1;
            tick();
            while (!vis_req) tick();
            vis_ack_epoch = vis_epoch; vis_ack_gen = vis_gen; vis_ack = 1;
            tick();
            vis_ack = 0;
            while (!irq) tick();
            check(MAI_REG_STATE,MAI_STATE_COMPLETE);
            check(MAI_REG_T_WR_ISSUED,1); check(MAI_REG_T_WR_RETIRED,1);
            $display("GUARD_CASE b_after_w_before_aw no_early_retire=1");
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
        arbiter();
        admission();
        core_boundary();
        malformed_responses();
        early_b();
        launch();
        first_reads(0,1,1);
        quarantined(MAI_ERR_RD0,MAI_STAGE_READ0);
        check(MAI_REG_T_RD0_BYTES,8); check(MAI_REG_T_RD2_BYTES,8);
        $display("GUARD_CASE simultaneous_read_errors priority=RD0 bytes=8+8");
        launch();
        first_reads(1,0,1);
        quarantined(MAI_ERR_RD2,MAI_STAGE_READ2);
        if (!m_hp0_arvalid || m_hp0_araddr !== A) $fatal(1,"held AR was lost");
        m_hp0_arready = 1;
        tick();
        m_hp0_rvalid = 1;
        if (!m_hp0_rready) $fatal(1,"held AR not drained");
        tick();
        m_hp0_rvalid = 0;
        check(MAI_REG_T_RD0_BYTES,0); check(MAI_REG_T_RD0_RETIRED,0);
        $display("GUARD_CASE held_ar post_fault_bytes_excluded=1");
        held_write(1,0);
        held_write(0,1);
        held_write(1,1);

        wait_write();
        m_hp0_awready = 1; m_hp0_wready = 1;
        tick();
        repeat (20) tick();
        if (irq || vis_req || !m_hp0_bready) $fatal(1,"premature terminal before reset");
        reset_fabric();
        $display("GUARD_CASE common_reset_pending_b disarmed=1");

        wait_write();
        vis_ack = 1;
        vis_ack_epoch = {32'd1,tag};
        vis_ack_gen = {32'd2,tag};
        m_hp0_awready = 1; m_hp0_wready = 1;
        tick();
        finish_b();
        while (!vis_req) tick();
        repeat (8) tick();
        check(MAI_REG_T_VALID,0);
        if (!vis_req || irq) $fatal(1,"accepted a stale assertion");
        vis_ack = 0;
        tick();
        // Submit only AW before terminal, then W after terminal. The
        // response must be SLVERR, and the successful bank must survive.
        s_axi_awaddr = MAI_REG_ACK_GEN_LO; s_axi_awvalid = 1;
        while (!s_axi_awready) tick();
        tick();
        s_axi_awvalid = 0;
        vis_ack = 1;
        tick();
        vis_ack = 0;
        if (irq) $fatal(1,"IRQ must follow the terminal latch");
        s_axi_wdata = tag; s_axi_wvalid = 1;
        while (!s_axi_wready) tick();
        tick();
        s_axi_wvalid = 0;
        while (!s_axi_bvalid) tick();
        if (s_axi_bresp !== 2'b10) $fatal(1,"terminal did not fence the half-write");
        tick();
        check(MAI_REG_STATE,MAI_STATE_COMPLETE);
        check(MAI_REG_T_PROOF,MAI_SUCCESS_MASK);
        check(MAI_REG_DIRTY,0);
        if (!irq) $fatal(1,"missing terminal IRQ");
        $display("GUARD_CASE stale_ack_and_half_write blocked=1");
        $display("MAI_J2_GUARD_PASS cases=13 descriptors=18");
        $finish;
    end
endmodule
`default_nettype wire
