`default_nettype none

module mai_j2_mmio #(
    parameter bit GUARDED = 1'b0,
    parameter logic [31:0] GUARDED_BUILD_ID = 32'h4a320002
) (
    input  wire logic    clk,
    input  wire logic    rstn,
    input  wire logic    arm_proven,
    input  wire logic    guard_stop,
    input  wire logic    guard_online,
    input  wire logic [63:0] guard_epoch,
    input  wire logic [63:0] guard_floor,

    input  wire logic [31:0] s_axi_awaddr,
    input  wire logic [2:0]  s_axi_awprot,
    input  wire logic        s_axi_awvalid,
    output logic         s_axi_awready,
    input  wire logic [31:0] s_axi_wdata,
    input  wire logic [3:0]  s_axi_wstrb,
    input  wire logic        s_axi_wvalid,
    output logic         s_axi_wready,
    output logic [1:0]   s_axi_bresp,
    output logic         s_axi_bvalid,
    input  wire logic        s_axi_bready,
    input  wire logic [31:0] s_axi_araddr,
    input  wire logic [2:0]  s_axi_arprot,
    input  wire logic        s_axi_arvalid,
    output logic         s_axi_arready,
    output logic [31:0]  s_axi_rdata,
    output logic [1:0]   s_axi_rresp,
    output logic         s_axi_rvalid,
    input  wire logic        s_axi_rready,

    output logic         irq,
    output logic         job_start,
    output logic         job_ack,
    output logic [511:0] job_d,

    input  wire logic        term_valid,
    input  wire logic [31:0] term_error,
    input  wire logic [31:0] term_stage,
    input  wire logic [31:0] term_proof,
    input  wire logic [31:0] rd0_bytes,
    input  wire logic [31:0] rd2_bytes,
    input  wire logic [31:0] wr_bytes,
    input  wire logic [31:0] rd0_issued,
    input  wire logic [31:0] rd0_retired,
    input  wire logic [31:0] rd2_issued,
    input  wire logic [31:0] rd2_retired,
    input  wire logic [31:0] wr_issued,
    input  wire logic [31:0] wr_retired
);
    import mai_v2_pkg::*;

    localparam logic [1:0] AXI_OKAY  = 2'b00;
    localparam logic [1:0] AXI_SLVERR = 2'b10;
    localparam logic [31:0] LOCAL_BUILD_ID = GUARDED ? GUARDED_BUILD_ID : 32'h4a320001;

    logic aw_full_q, w_full_q;
    logic write_poison_q, read_poison_q;
    typedef enum logic [1:0] {AXI_IDLE, AXI_READ, AXI_WRITE} axi_state_t;
    axi_state_t axi_state_q;
    logic last_read_q;
    logic drop_pair_q;
    logic [31:0] awaddr_q, wdata_q;
    logic [3:0] wstrb_q;
    logic [31:0] arm_shadow [0:3];
    logic [31:0] ack_shadow [0:3];
    logic [31:0] d_shadow [0:15];
    logic [3:0] arm_fresh_q, ack_fresh_q;
    logic [15:0] d_fresh_q;

    logic [31:0] state_q, epoch_lo_q, epoch_hi_q, hwm_lo_q, hwm_hi_q;
    logic [31:0] control_rc_q, fault_stage_q;
    logic [31:0] t_epoch_lo_q, t_epoch_hi_q, t_gen_lo_q, t_gen_hi_q;
    logic [31:0] t_error_q, t_proof_q, t_rd0_bytes_q, t_rd2_bytes_q, t_wr_bytes_q;
    logic [31:0] t_rd0_issued_q, t_rd0_retired_q, t_rd2_issued_q, t_rd2_retired_q;
    logic [31:0] t_wr_issued_q, t_wr_retired_q;
    logic t_valid_q, irq_q, irq_pending_q;

    logic wr_pair_commit;
    logic [2:0] settled;
    logic wr_address_is_arm, wr_address_is_ack, wr_address_is_d;
    logic [3:0] dirty_arm, dirty_ack;
    logic [15:0] dirty_d;

    assign dirty_d = d_fresh_q;
    assign dirty_arm = arm_fresh_q;
    assign dirty_ack = ack_fresh_q;
    assign irq = irq_q;

    // READY is driven only from registered arbitration state. A read/write
    // request never feeds a same-cycle READY path.
    always_comb begin
        s_axi_awready = rstn && (axi_state_q == AXI_WRITE) && !s_axi_bvalid && !aw_full_q;
        s_axi_wready  = rstn && (axi_state_q == AXI_WRITE) && !s_axi_bvalid && !w_full_q;
        s_axi_arready = rstn && (axi_state_q == AXI_READ) && !s_axi_rvalid;
    end
    assign wr_pair_commit = rstn && (axi_state_q == AXI_WRITE) && aw_full_q && w_full_q && !s_axi_bvalid &&
                            (awaddr_q[11:0] != MAI_REG_SUBMIT || (&settled));

    always_comb begin
        wr_address_is_arm = (awaddr_q[11:0] >= MAI_REG_ARM_EPOCH_LO && awaddr_q[11:0] <= MAI_REG_ARM_FLOOR_HI);
        wr_address_is_ack = (awaddr_q[11:0] >= MAI_REG_ACK_EPOCH_LO && awaddr_q[11:0] <= MAI_REG_ACK_GEN_HI);
        wr_address_is_d = (awaddr_q[11:0] >= MAI_REG_D_EPOCH_LO && awaddr_q[11:0] <= MAI_REG_D_FLAGS);
    end

    function automatic logic [31:0] read_register(input logic [31:0] addr);
        begin
            read_register = 32'b0;
            if (addr[31:12] != 20'b0 || addr[1:0] != 2'b00) begin
                read_register = 32'b0;
            end else begin
                case (addr[11:0])
                    MAI_REG_ID: read_register = MAI_MAGIC;
                    MAI_REG_ABI: read_register = MAI_ABI_VERSION;
                    MAI_REG_CAPS: read_register = MAI_REQUIRED_CAPS;
                    MAI_REG_BUILD_ID: read_register = LOCAL_BUILD_ID;
                    MAI_REG_HASH0: read_register = MAI_HASH_LE0;
                    MAI_REG_HASH1: read_register = MAI_HASH_LE1;
                    MAI_REG_HASH2: read_register = MAI_HASH_LE2;
                    MAI_REG_HASH3: read_register = MAI_HASH_LE3;
                    MAI_REG_HASH4: read_register = MAI_HASH_LE4;
                    MAI_REG_HASH5: read_register = MAI_HASH_LE5;
                    MAI_REG_HASH6: read_register = MAI_HASH_LE6;
                    MAI_REG_HASH7: read_register = MAI_HASH_LE7;
                    MAI_REG_LIMIT_MAX_M: read_register = MAI_MAX_M;
                    MAI_REG_LIMIT_MAX_K: read_register = MAI_MAX_K;
                    MAI_REG_LIMIT_MAX_N: read_register = MAI_MAX_N;
                    MAI_REG_LIMIT_MAX_ZA: read_register = MAI_MAX_ZA;
                    MAI_REG_LIMIT_MAX_A_BYTES: read_register = MAI_MAX_A_BYTES;
                    MAI_REG_LIMIT_MAX_B_BYTES: read_register = MAI_MAX_B_BYTES;
                    MAI_REG_LIMIT_MAX_C_BYTES: read_register = MAI_MAX_C_BYTES;
                    MAI_REG_LIMIT_BASE_ALIGN: read_register = MAI_BASE_ALIGN;
                    MAI_REG_LIMIT_REGION_ALIGN: read_register = MAI_REGION_ALIGN;
                    MAI_REG_LIMIT_BEAT_BYTES: read_register = MAI_BEAT_BYTES;
                    MAI_REG_LIMIT_PANEL_COLS: read_register = MAI_PANEL_COLS;
                    MAI_REG_LIMIT_MAX_INFLIGHT: read_register = MAI_MAX_INFLIGHT;
                    MAI_REG_LIMIT_ADDR_BITS: read_register = MAI_ADDR_BITS;
                    MAI_REG_LIMIT_DESC_BYTES: read_register = MAI_DESC_BYTES;
                    MAI_REG_LIMIT_CLK_HZ_TARGET: read_register = MAI_CLK_HZ_TARGET;
                    MAI_REG_LIMIT_LAYOUT_BPANEL_V1: read_register = MAI_LAYOUT_BPANEL_V1;
                    MAI_REG_STATE: read_register = state_q;
                    MAI_REG_IRQ_LEVEL: read_register = {31'b0, irq_q};
                    MAI_REG_EPOCH_LO: read_register = epoch_lo_q;
                    MAI_REG_EPOCH_HI: read_register = epoch_hi_q;
                    MAI_REG_HWM_LO: read_register = hwm_lo_q;
                    MAI_REG_HWM_HI: read_register = hwm_hi_q;
                    MAI_REG_CONTROL_RC: read_register = control_rc_q;
                    MAI_REG_DIRTY: read_register = {8'b0, dirty_ack, dirty_arm, dirty_d};
                    MAI_REG_FAULT_STAGE: read_register = fault_stage_q;
                    MAI_REG_T_EPOCH_LO: read_register = t_epoch_lo_q;
                    MAI_REG_T_EPOCH_HI: read_register = t_epoch_hi_q;
                    MAI_REG_T_GEN_LO: read_register = t_gen_lo_q;
                    MAI_REG_T_GEN_HI: read_register = t_gen_hi_q;
                    MAI_REG_T_ERROR: read_register = t_error_q;
                    MAI_REG_T_PROOF: read_register = t_proof_q;
                    MAI_REG_T_RD0_BYTES: read_register = t_rd0_bytes_q;
                    MAI_REG_T_RD2_BYTES: read_register = t_rd2_bytes_q;
                    MAI_REG_T_WR_BYTES: read_register = t_wr_bytes_q;
                    MAI_REG_T_RD0_ISSUED: read_register = t_rd0_issued_q;
                    MAI_REG_T_RD0_RETIRED: read_register = t_rd0_retired_q;
                    MAI_REG_T_RD2_ISSUED: read_register = t_rd2_issued_q;
                    MAI_REG_T_RD2_RETIRED: read_register = t_rd2_retired_q;
                    MAI_REG_T_WR_ISSUED: read_register = t_wr_issued_q;
                    MAI_REG_T_WR_RETIRED: read_register = t_wr_retired_q;
                    MAI_REG_T_VALID: read_register = {31'b0, t_valid_q};
                    default: read_register = 32'b0;
                endcase
            end
        end
    endfunction

    function automatic logic valid_read_addr(input logic [31:0] addr);
        begin
            valid_read_addr = 1'b0;
            if (addr[31:12] == 20'b0 && addr[1:0] == 2'b00) begin
                case (addr[11:0])
                    MAI_REG_ID, MAI_REG_ABI, MAI_REG_CAPS, MAI_REG_BUILD_ID,
                    MAI_REG_HASH0, MAI_REG_HASH1, MAI_REG_HASH2, MAI_REG_HASH3,
                    MAI_REG_HASH4, MAI_REG_HASH5, MAI_REG_HASH6, MAI_REG_HASH7,
                    MAI_REG_LIMIT_MAX_M, MAI_REG_LIMIT_MAX_K, MAI_REG_LIMIT_MAX_N,
                    MAI_REG_LIMIT_MAX_ZA, MAI_REG_LIMIT_MAX_A_BYTES, MAI_REG_LIMIT_MAX_B_BYTES,
                    MAI_REG_LIMIT_MAX_C_BYTES, MAI_REG_LIMIT_BASE_ALIGN, MAI_REG_LIMIT_REGION_ALIGN,
                    MAI_REG_LIMIT_BEAT_BYTES, MAI_REG_LIMIT_PANEL_COLS, MAI_REG_LIMIT_MAX_INFLIGHT,
                    MAI_REG_LIMIT_ADDR_BITS, MAI_REG_LIMIT_DESC_BYTES, MAI_REG_LIMIT_CLK_HZ_TARGET,
                    MAI_REG_LIMIT_LAYOUT_BPANEL_V1, MAI_REG_STATE, MAI_REG_IRQ_LEVEL,
                    MAI_REG_EPOCH_LO, MAI_REG_EPOCH_HI, MAI_REG_HWM_LO, MAI_REG_HWM_HI,
                    MAI_REG_CONTROL_RC, MAI_REG_DIRTY, MAI_REG_FAULT_STAGE,
                    MAI_REG_T_EPOCH_LO, MAI_REG_T_EPOCH_HI, MAI_REG_T_GEN_LO, MAI_REG_T_GEN_HI,
                    MAI_REG_T_ERROR, MAI_REG_T_PROOF, MAI_REG_T_RD0_BYTES, MAI_REG_T_RD2_BYTES,
                    MAI_REG_T_WR_BYTES, MAI_REG_T_RD0_ISSUED, MAI_REG_T_RD0_RETIRED,
                    MAI_REG_T_RD2_ISSUED, MAI_REG_T_RD2_RETIRED, MAI_REG_T_WR_ISSUED,
                    MAI_REG_T_WR_RETIRED, MAI_REG_T_VALID: valid_read_addr = 1'b1;
                    default: valid_read_addr = 1'b0;
                endcase
            end
        end
    endfunction

    function automatic logic valid_write_addr(input logic [31:0] addr);
        begin
            valid_write_addr = 1'b0;
            if (addr[31:12] == 20'b0 && addr[1:0] == 2'b00) begin
                case (addr[11:0])
                    MAI_REG_ARM_EPOCH_LO, MAI_REG_ARM_EPOCH_HI,
                    MAI_REG_ARM_FLOOR_LO, MAI_REG_ARM_FLOOR_HI,
                    MAI_REG_ARM_COMMIT, MAI_REG_ACK_EPOCH_LO, MAI_REG_ACK_EPOCH_HI,
                    MAI_REG_ACK_GEN_LO, MAI_REG_ACK_GEN_HI, MAI_REG_ACK_COMMIT,
                    MAI_REG_SUBMIT, MAI_REG_D_EPOCH_LO, MAI_REG_D_EPOCH_HI,
                    MAI_REG_D_GEN_LO, MAI_REG_D_GEN_HI, MAI_REG_D_OP, MAI_REG_D_M,
                    MAI_REG_D_K, MAI_REG_D_N, MAI_REG_D_ZA, MAI_REG_D_A_IOVA,
                    MAI_REG_D_A_BYTES, MAI_REG_D_B_IOVA, MAI_REG_D_B_BYTES,
                    MAI_REG_D_C_IOVA, MAI_REG_D_C_BYTES, MAI_REG_D_FLAGS:
                        valid_write_addr = 1'b1;
                    default: valid_write_addr = 1'b0;
                endcase
            end
        end
    endfunction

    function automatic logic [31:0] validate_arm(input logic [31:0] commit_key);
        logic [63:0] requested_epoch, current_epoch;
        begin
            requested_epoch = {arm_shadow[1], arm_shadow[0]};
            current_epoch = {epoch_hi_q, epoch_lo_q};
            if (state_q != MAI_STATE_DISARMED) validate_arm = MAI_ERR_BUSY;
            else if (commit_key != MAI_ARM_KEY) validate_arm = MAI_ERR_BAD_FIELD;
            else if (arm_fresh_q != 4'hf || ack_fresh_q != 0 || d_fresh_q != 0) validate_arm = MAI_ERR_PARTIAL;
            else if (!arm_proven) validate_arm = MAI_ERR_NO_PROOF;
            else if (GUARDED && (requested_epoch != guard_epoch ||
                                 {arm_shadow[3], arm_shadow[2]} != guard_floor))
                validate_arm = MAI_ERR_NO_PROOF;
            else if (requested_epoch == 0 || requested_epoch <= current_epoch) validate_arm = MAI_ERR_STALE_TAG;
            else validate_arm = MAI_ERR_OK;
        end
    endfunction

    function automatic logic [31:0] validate_ack(input logic [31:0] commit_key);
        logic [63:0] req_epoch, req_gen, active_epoch, active_gen;
        begin
            req_epoch = {ack_shadow[1], ack_shadow[0]};
            req_gen = {ack_shadow[3], ack_shadow[2]};
            active_epoch = {job_d[MAI_DW_EPOCH_HI*32 +: 32], job_d[MAI_DW_EPOCH_LO*32 +: 32]};
            active_gen = {job_d[MAI_DW_GEN_HI*32 +: 32], job_d[MAI_DW_GEN_LO*32 +: 32]};
            if (state_q != MAI_STATE_COMPLETE) validate_ack = MAI_ERR_BUSY;
            else if (commit_key != MAI_ACK_KEY) validate_ack = MAI_ERR_BAD_FIELD;
            else if (ack_fresh_q != 4'hf || arm_fresh_q != 0 || d_fresh_q != 0) validate_ack = MAI_ERR_PARTIAL;
            else if (req_epoch != active_epoch || req_gen != active_gen) validate_ack = MAI_ERR_STALE_TAG;
            else validate_ack = MAI_ERR_OK;
        end
    endfunction

    // Pre-validate during the AXI response, arbitration and channel capture.
    // Full-width shape checks take precedence over bounded products.
    // End positions are exclusive 64-byte units, including 2^32 exactly.
    wire [31:0] dm = d_shadow[MAI_DW_M], dk = d_shadow[MAI_DW_K];
    wire [31:0] dn = d_shadow[MAI_DW_N], dop = d_shadow[MAI_DW_OP];
    wire [63:0] dgen = {d_shadow[MAI_DW_GEN_HI], d_shadow[MAI_DW_GEN_LO]};
    wire [63:0] dep = {d_shadow[MAI_DW_EPOCH_HI], d_shadow[MAI_DW_EPOCH_LO]};
    wire [31:0] da = d_shadow[MAI_DW_A_BYTES], db = d_shadow[MAI_DW_B_BYTES];
    wire [31:0] dc = d_shadow[MAI_DW_C_BYTES];
    wire [31:0] aa = d_shadow[MAI_DW_A_IOVA], ab = d_shadow[MAI_DW_B_IOVA];
    wire [31:0] ac = d_shadow[MAI_DW_C_IOVA];
    wire [12:0] kpad = {1'b0,dk[11:0]} + 13'd7;
    wire [8:0] npad = {1'b0,dn[7:0]} + 9'd15;
    wire [8:0] neven = {1'b0,dn[7:0]} + 9'd1;
    logic [19:0] size_a, size_b, size_c;
    logic [26:0] end_a, end_b, end_c;
    logic stale, bad_field, bad_shape, bad_align;
    logic [31:0] prefix_rc, descriptor_rc;
    logic bad_length, misaligned, bad_range, overlap;

    function automatic logic [26:0] last_unit(input logic [31:0] addr, length);
        last_unit = {1'b0,addr[31:6]} + {1'b0,length[31:6]} + (|length[5:0]);
    endfunction

    always_ff @(posedge clk) begin
        // Every shadow/HWM write invalidates all three stages.
        if (!rstn || wr_pair_commit) settled <= 0;
        else settled <= {settled[1:0],1'b1};
        stale <= dep != {epoch_hi_q,epoch_lo_q} || dgen == 0 || dgen <= {hwm_hi_q,hwm_lo_q};
        bad_field <= d_shadow[MAI_DW_FLAGS] != 0 || (dop != MAI_OP_GEMM && dop != MAI_OP_GEMV) ||
                     d_shadow[MAI_DW_ZA] > MAI_MAX_ZA;
        bad_shape <= dm == 0 || dm > MAI_MAX_M || dk == 0 || dk > MAI_MAX_K ||
                     dn == 0 || dn > MAI_MAX_N || (dop == MAI_OP_GEMV && dm != 1);
        size_a <= (dm[5:0] * kpad[12:3]) << 3;
        size_b <= (npad[8:4] * dk[11:0]) << 4;
        size_c <= (dm[5:0] * neven[8:1]) << 3;
        bad_align <= |(aa[5:0] | ab[5:0] | ac[5:0]);
        end_a <= last_unit(aa,da);
        end_b <= last_unit(ab,db);
        end_c <= last_unit(ac,dc);

        prefix_rc <= stale ? MAI_ERR_STALE_TAG : bad_field ? MAI_ERR_BAD_FIELD :
                     bad_shape ? MAI_ERR_BAD_SHAPE : MAI_ERR_OK;
        bad_length <= da != {12'b0,size_a} || db != {12'b0,size_b} || dc != {12'b0,size_c};
        misaligned <= bad_align;
        bad_range <= end_a > 27'h4000000 || end_b > 27'h4000000 || end_c > 27'h4000000;
        overlap <= (aa[31:6] < end_b && ab[31:6] < end_a) ||
                   (aa[31:6] < end_c && ac[31:6] < end_a) ||
                   (ab[31:6] < end_c && ac[31:6] < end_b);

        descriptor_rc <= prefix_rc != MAI_ERR_OK ? prefix_rc :
                         bad_length ? MAI_ERR_LENGTH : misaligned ? MAI_ERR_ALIGN :
                         bad_range ? MAI_ERR_RANGE : overlap ? MAI_ERR_OVERLAP : MAI_ERR_OK;
    end

    function automatic logic [31:0] validate_submit(input logic [31:0] commit_key);
        begin
            if (state_q != MAI_STATE_READY) validate_submit = MAI_ERR_BUSY;
            else if (commit_key != MAI_SUBMIT_KEY) validate_submit = MAI_ERR_BAD_FIELD;
            else if (d_fresh_q != 16'hffff || arm_fresh_q != 0 || ack_fresh_q != 0)
                validate_submit = MAI_ERR_PARTIAL;
            else validate_submit = descriptor_rc;
        end
    endfunction

    always_ff @(posedge clk) begin
        if (!rstn) begin
            aw_full_q <= 1'b0; w_full_q <= 1'b0; write_poison_q <= 1'b0; read_poison_q <= 1'b0;
            axi_state_q <= AXI_IDLE; last_read_q <= 1'b0; drop_pair_q <= 1'b0;
            awaddr_q <= 32'b0; wdata_q <= 32'b0; wstrb_q <= 4'b0;
            s_axi_bvalid <= 1'b0; s_axi_bresp <= AXI_OKAY;
            s_axi_rvalid <= 1'b0; s_axi_rdata <= 32'b0; s_axi_rresp <= AXI_OKAY;
            for (integer i=0; i<4; i=i+1) begin arm_shadow[i] <= 0; ack_shadow[i] <= 0; end
            for (integer j=0; j<16; j=j+1) d_shadow[j] <= 0;
            arm_fresh_q <= 0; ack_fresh_q <= 0; d_fresh_q <= 0;
            state_q <= MAI_STATE_DISARMED;
            epoch_lo_q <= 0; epoch_hi_q <= 0; hwm_lo_q <= 0; hwm_hi_q <= 0;
            control_rc_q <= MAI_ERR_OK; fault_stage_q <= MAI_STAGE_NONE;
            t_epoch_lo_q <= 0; t_epoch_hi_q <= 0; t_gen_lo_q <= 0; t_gen_hi_q <= 0;
            t_error_q <= MAI_ERR_OK; t_proof_q <= 0;
            t_rd0_bytes_q <= 0; t_rd2_bytes_q <= 0; t_wr_bytes_q <= 0;
            t_rd0_issued_q <= 0; t_rd0_retired_q <= 0;
            t_rd2_issued_q <= 0; t_rd2_retired_q <= 0;
            t_wr_issued_q <= 0; t_wr_retired_q <= 0;
            t_valid_q <= 1'b0; irq_q <= 1'b0; irq_pending_q <= 1'b0;
            job_start <= 1'b0; job_ack <= 1'b0; job_d <= 512'b0;
        end else begin
            job_start <= 1'b0;
            job_ack <= 1'b0;
            if (irq_pending_q) begin
                irq_pending_q <= 1'b0;
                if (t_valid_q) irq_q <= 1'b1;
            end
            if (GUARDED && (!guard_online || guard_stop) && axi_state_q == AXI_WRITE &&
                (aw_full_q || w_full_q || (s_axi_awvalid && s_axi_awready) ||
                 (s_axi_wvalid && s_axi_wready)))
                write_poison_q <= 1'b1;

            if (s_axi_bvalid && s_axi_bready) begin
                s_axi_bvalid <= 1'b0;
                axi_state_q <= AXI_IDLE;
                last_read_q <= 1'b0;
            end
            if (s_axi_rvalid && s_axi_rready) begin
                s_axi_rvalid <= 1'b0;
                axi_state_q <= AXI_IDLE;
                last_read_q <= 1'b1;
            end

            // Fair, registered read/write arbitration. A request is selected
            // here and can handshake only in the following cycle.
            if (axi_state_q == AXI_IDLE && !term_valid) begin
                if (s_axi_arvalid && (!(s_axi_awvalid || s_axi_wvalid) || !last_read_q)) begin
                    axi_state_q <= AXI_READ;
                    read_poison_q <= GUARDED && !guard_online;
                end
                else if (s_axi_awvalid || s_axi_wvalid) begin
                    axi_state_q <= AXI_WRITE;
                    write_poison_q <= GUARDED && (!guard_online || guard_stop);
                end
                else if (s_axi_arvalid) begin
                    axi_state_q <= AXI_READ;
                    read_poison_q <= GUARDED && !guard_online;
                end
            end

            if (GUARDED && !guard_online && axi_state_q == AXI_READ && s_axi_arvalid)
                read_poison_q <= 1'b1;
            if (s_axi_arvalid && s_axi_arready) begin
                read_poison_q <= 1'b0;
                s_axi_rvalid <= 1'b1;
                if (GUARDED && (read_poison_q || !guard_online)) begin
                    s_axi_rdata <= 32'b0;
                    s_axi_rresp <= AXI_SLVERR;
                end else if (valid_read_addr(s_axi_araddr)) begin
                    s_axi_rdata <= read_register(s_axi_araddr);
                    s_axi_rresp <= AXI_OKAY;
                end else begin
                    s_axi_rdata <= 32'b0;
                    s_axi_rresp <= AXI_SLVERR;
                    arm_fresh_q <= 0; ack_fresh_q <= 0; d_fresh_q <= 0;
                end
            end

            if (term_valid) begin
                // Terminal wins over a concurrently complete write. Preserve
                // an accepted half until its mate arrives, then return SLVERR.
                if (axi_state_q == AXI_WRITE && !s_axi_bvalid &&
                    (aw_full_q || (s_axi_awvalid && s_axi_awready)) &&
                    (w_full_q || (s_axi_wvalid && s_axi_wready))) begin
                    s_axi_bvalid <= 1'b1;
                    s_axi_bresp <= AXI_SLVERR;
                    aw_full_q <= 1'b0; w_full_q <= 1'b0;
                    drop_pair_q <= 1'b0;
                end else if (axi_state_q == AXI_WRITE && !s_axi_bvalid &&
                             (aw_full_q || w_full_q ||
                              (s_axi_awvalid && s_axi_awready) || (s_axi_wvalid && s_axi_wready))) begin
                    if (s_axi_awvalid && s_axi_awready) begin aw_full_q <= 1'b1; awaddr_q <= s_axi_awaddr; end
                    if (s_axi_wvalid && s_axi_wready) begin w_full_q <= 1'b1; wdata_q <= s_axi_wdata; wstrb_q <= s_axi_wstrb; end
                    drop_pair_q <= 1'b1;
                end else if (axi_state_q == AXI_WRITE && !s_axi_bvalid) begin
                    axi_state_q <= AXI_IDLE;
                end else if (axi_state_q == AXI_READ && !s_axi_rvalid &&
                             !(s_axi_arvalid && s_axi_arready)) begin
                    axi_state_q <= AXI_IDLE;
                end
                arm_fresh_q <= 0; ack_fresh_q <= 0; d_fresh_q <= 0;
                if (state_q == MAI_STATE_BUSY) begin
                    t_epoch_lo_q <= job_d[MAI_DW_EPOCH_LO*32 +: 32];
                    t_epoch_hi_q <= job_d[MAI_DW_EPOCH_HI*32 +: 32];
                    t_gen_lo_q <= job_d[MAI_DW_GEN_LO*32 +: 32];
                    t_gen_hi_q <= job_d[MAI_DW_GEN_HI*32 +: 32];
                    t_proof_q <= term_proof;
                    t_rd0_bytes_q <= rd0_bytes; t_rd2_bytes_q <= rd2_bytes; t_wr_bytes_q <= wr_bytes;
                    t_rd0_issued_q <= rd0_issued; t_rd0_retired_q <= rd0_retired;
                    t_rd2_issued_q <= rd2_issued; t_rd2_retired_q <= rd2_retired;
                    t_wr_issued_q <= wr_issued; t_wr_retired_q <= wr_retired;
                    if (term_error != MAI_ERR_OK) begin
                        t_error_q <= term_error;
                        fault_stage_q <= term_stage;
                        state_q <= MAI_STATE_QUARANTINED;
                    end else if ((term_proof & MAI_SUCCESS_MASK) != MAI_SUCCESS_MASK) begin
                        t_error_q <= MAI_ERR_COUNTS;
                        fault_stage_q <= MAI_STAGE_TERMINAL;
                        state_q <= MAI_STATE_QUARANTINED;
                    end else if (({1'b0,rd0_bytes} + {1'b0,rd2_bytes}) !=
                                     ({1'b0,job_d[MAI_DW_A_BYTES*32 +: 32]} +
                                      {1'b0,job_d[MAI_DW_B_BYTES*32 +: 32]}) ||
                                 wr_bytes != job_d[MAI_DW_C_BYTES*32 +: 32] ||
                                 rd0_issued != rd0_retired || rd2_issued != rd2_retired ||
                                 wr_issued != wr_retired ||
                                 rd0_issued > (job_d[MAI_DW_A_BYTES*32 +: 32] +
                                               job_d[MAI_DW_B_BYTES*32 +: 32]) / MAI_BEAT_BYTES ||
                                 rd2_issued > job_d[MAI_DW_B_BYTES*32 +: 32] / MAI_BEAT_BYTES ||
                                 wr_issued > job_d[MAI_DW_C_BYTES*32 +: 32] / MAI_BEAT_BYTES) begin
                        t_error_q <= MAI_ERR_COUNTS;
                        fault_stage_q <= MAI_STAGE_TERMINAL;
                        state_q <= MAI_STATE_QUARANTINED;
                    end else begin
                        t_error_q <= MAI_ERR_OK;
                        state_q <= MAI_STATE_COMPLETE;
                    end
                    t_valid_q <= 1'b1;
                    irq_pending_q <= 1'b1;
                end
            end else begin
                if (s_axi_awvalid && s_axi_awready) begin aw_full_q <= 1'b1; awaddr_q <= s_axi_awaddr; end
                if (s_axi_wvalid && s_axi_wready) begin w_full_q <= 1'b1; wdata_q <= s_axi_wdata; wstrb_q <= s_axi_wstrb; end

                if (wr_pair_commit) begin
                    aw_full_q <= 1'b0; w_full_q <= 1'b0;
                    s_axi_bvalid <= 1'b1;
                    s_axi_bresp <= AXI_OKAY;
                    if (drop_pair_q || (GUARDED &&
                        (write_poison_q || !guard_online || guard_stop))) begin
                        s_axi_bresp <= AXI_SLVERR;
                        drop_pair_q <= 1'b0;
                        write_poison_q <= 1'b0;
                        arm_fresh_q <= 0; ack_fresh_q <= 0; d_fresh_q <= 0;
                    end else if (wstrb_q != 4'hf || !valid_write_addr(awaddr_q)) begin
                        s_axi_bresp <= AXI_SLVERR;
                        write_poison_q <= 1'b0;
                        arm_fresh_q <= 0; ack_fresh_q <= 0; d_fresh_q <= 0;
                    end else begin
                        write_poison_q <= 1'b0;
                        case (awaddr_q[11:0])
                            MAI_REG_ARM_EPOCH_LO, MAI_REG_ARM_EPOCH_HI,
                            MAI_REG_ARM_FLOOR_LO, MAI_REG_ARM_FLOOR_HI,
                            MAI_REG_D_EPOCH_LO, MAI_REG_D_EPOCH_HI, MAI_REG_D_GEN_LO,
                            MAI_REG_D_GEN_HI, MAI_REG_D_OP, MAI_REG_D_M, MAI_REG_D_K,
                            MAI_REG_D_N, MAI_REG_D_ZA, MAI_REG_D_A_IOVA, MAI_REG_D_A_BYTES,
                            MAI_REG_D_B_IOVA, MAI_REG_D_B_BYTES, MAI_REG_D_C_IOVA,
                            MAI_REG_D_C_BYTES, MAI_REG_D_FLAGS,
                            MAI_REG_ACK_EPOCH_LO, MAI_REG_ACK_EPOCH_HI,
                            MAI_REG_ACK_GEN_LO, MAI_REG_ACK_GEN_HI: begin
                                if ((wr_address_is_arm && state_q != MAI_STATE_DISARMED) ||
                                    (wr_address_is_d && state_q != MAI_STATE_READY) ||
                                    (wr_address_is_ack && state_q != MAI_STATE_COMPLETE) ||
                                    (wr_address_is_arm && (d_fresh_q != 0 || ack_fresh_q != 0)) ||
                                    (wr_address_is_d && (arm_fresh_q != 0 || ack_fresh_q != 0)) ||
                                    (wr_address_is_ack && (arm_fresh_q != 0 || d_fresh_q != 0))) begin
                                    control_rc_q <= MAI_ERR_BUSY;
                                    arm_fresh_q <= 0; ack_fresh_q <= 0; d_fresh_q <= 0;
                                end else if (wr_address_is_arm) begin
                                    case (awaddr_q[11:0])
                                        MAI_REG_ARM_EPOCH_LO: begin arm_shadow[0] <= wdata_q; arm_fresh_q[0] <= 1'b1; end
                                        MAI_REG_ARM_EPOCH_HI: begin arm_shadow[1] <= wdata_q; arm_fresh_q[1] <= 1'b1; end
                                        MAI_REG_ARM_FLOOR_LO: begin arm_shadow[2] <= wdata_q; arm_fresh_q[2] <= 1'b1; end
                                        MAI_REG_ARM_FLOOR_HI: begin arm_shadow[3] <= wdata_q; arm_fresh_q[3] <= 1'b1; end
                                        default: begin end
                                    endcase
                                end else if (wr_address_is_ack) begin
                                    case (awaddr_q[11:0])
                                        MAI_REG_ACK_EPOCH_LO: begin ack_shadow[0] <= wdata_q; ack_fresh_q[0] <= 1'b1; end
                                        MAI_REG_ACK_EPOCH_HI: begin ack_shadow[1] <= wdata_q; ack_fresh_q[1] <= 1'b1; end
                                        MAI_REG_ACK_GEN_LO: begin ack_shadow[2] <= wdata_q; ack_fresh_q[2] <= 1'b1; end
                                        MAI_REG_ACK_GEN_HI: begin ack_shadow[3] <= wdata_q; ack_fresh_q[3] <= 1'b1; end
                                        default: begin end
                                    endcase
                                end else begin
                                    case (awaddr_q[11:0])
                                        MAI_REG_D_EPOCH_LO: begin d_shadow[MAI_DW_EPOCH_LO] <= wdata_q; d_fresh_q[MAI_DW_EPOCH_LO] <= 1'b1; end
                                        MAI_REG_D_EPOCH_HI: begin d_shadow[MAI_DW_EPOCH_HI] <= wdata_q; d_fresh_q[MAI_DW_EPOCH_HI] <= 1'b1; end
                                        MAI_REG_D_GEN_LO: begin d_shadow[MAI_DW_GEN_LO] <= wdata_q; d_fresh_q[MAI_DW_GEN_LO] <= 1'b1; end
                                        MAI_REG_D_GEN_HI: begin d_shadow[MAI_DW_GEN_HI] <= wdata_q; d_fresh_q[MAI_DW_GEN_HI] <= 1'b1; end
                                        MAI_REG_D_OP: begin d_shadow[MAI_DW_OP] <= wdata_q; d_fresh_q[MAI_DW_OP] <= 1'b1; end
                                        MAI_REG_D_M: begin d_shadow[MAI_DW_M] <= wdata_q; d_fresh_q[MAI_DW_M] <= 1'b1; end
                                        MAI_REG_D_K: begin d_shadow[MAI_DW_K] <= wdata_q; d_fresh_q[MAI_DW_K] <= 1'b1; end
                                        MAI_REG_D_N: begin d_shadow[MAI_DW_N] <= wdata_q; d_fresh_q[MAI_DW_N] <= 1'b1; end
                                        MAI_REG_D_ZA: begin d_shadow[MAI_DW_ZA] <= wdata_q; d_fresh_q[MAI_DW_ZA] <= 1'b1; end
                                        MAI_REG_D_A_IOVA: begin d_shadow[MAI_DW_A_IOVA] <= wdata_q; d_fresh_q[MAI_DW_A_IOVA] <= 1'b1; end
                                        MAI_REG_D_A_BYTES: begin d_shadow[MAI_DW_A_BYTES] <= wdata_q; d_fresh_q[MAI_DW_A_BYTES] <= 1'b1; end
                                        MAI_REG_D_B_IOVA: begin d_shadow[MAI_DW_B_IOVA] <= wdata_q; d_fresh_q[MAI_DW_B_IOVA] <= 1'b1; end
                                        MAI_REG_D_B_BYTES: begin d_shadow[MAI_DW_B_BYTES] <= wdata_q; d_fresh_q[MAI_DW_B_BYTES] <= 1'b1; end
                                        MAI_REG_D_C_IOVA: begin d_shadow[MAI_DW_C_IOVA] <= wdata_q; d_fresh_q[MAI_DW_C_IOVA] <= 1'b1; end
                                        MAI_REG_D_C_BYTES: begin d_shadow[MAI_DW_C_BYTES] <= wdata_q; d_fresh_q[MAI_DW_C_BYTES] <= 1'b1; end
                                        MAI_REG_D_FLAGS: begin d_shadow[MAI_DW_FLAGS] <= wdata_q; d_fresh_q[MAI_DW_FLAGS] <= 1'b1; end
                                        default: begin end
                                    endcase
                                end
                            end
                            MAI_REG_ARM_COMMIT: begin
                                control_rc_q <= validate_arm(wdata_q);
                                arm_fresh_q <= 0; ack_fresh_q <= 0; d_fresh_q <= 0;
                                if (validate_arm(wdata_q) == MAI_ERR_OK) begin
                                    epoch_lo_q <= arm_shadow[0]; epoch_hi_q <= arm_shadow[1];
                                    hwm_lo_q <= arm_shadow[2]; hwm_hi_q <= arm_shadow[3];
                                    state_q <= MAI_STATE_READY;
                                end
                            end
                            MAI_REG_SUBMIT: begin
                                control_rc_q <= validate_submit(wdata_q);
                                arm_fresh_q <= 0; ack_fresh_q <= 0; d_fresh_q <= 0;
                                if (validate_submit(wdata_q) == MAI_ERR_OK) begin
                                    for (integer d=0; d<16; d=d+1) job_d[d*32 +: 32] <= d_shadow[d];
                                    hwm_lo_q <= d_shadow[MAI_DW_GEN_LO];
                                    hwm_hi_q <= d_shadow[MAI_DW_GEN_HI];
                                    state_q <= MAI_STATE_BUSY;
                                    job_start <= 1'b1;
                                end
                            end
                            MAI_REG_ACK_COMMIT: begin
                                control_rc_q <= validate_ack(wdata_q);
                                arm_fresh_q <= 0; ack_fresh_q <= 0; d_fresh_q <= 0;
                                if (validate_ack(wdata_q) == MAI_ERR_OK) begin
                                    state_q <= MAI_STATE_READY;
                                    t_valid_q <= 1'b0;
                                    irq_q <= 1'b0;
                                    irq_pending_q <= 1'b0;
                                    job_ack <= 1'b1;
                                end
                            end
                            default: begin
                                s_axi_bresp <= AXI_SLVERR;
                                arm_fresh_q <= 0; ack_fresh_q <= 0; d_fresh_q <= 0;
                            end
                        endcase
                    end
                end
            end
        end
    end

    // AXI protection attributes are intentionally ignored by this MMIO profile.
    wire unused_prot = ^{s_axi_awprot, s_axi_arprot};
endmodule

`default_nettype wire
