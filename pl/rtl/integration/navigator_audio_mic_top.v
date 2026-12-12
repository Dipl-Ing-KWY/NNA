`default_nettype none

module navigator_audio_mic_top #(
    parameter [31:0] AXIL_BASE_ADDR = 32'h0,
    parameter [31:0] FIXTURE_ID = 32'h4d49434d,
    parameter PROJECTION_REPLAY = 0,
    parameter [31:0] M6_FIXTURE_ID = PROJECTION_REPLAY ? 32'hf6000500 : 32'h4d494300,
    parameter PREFETCH_B = 0,
    parameter QUEUE_C = 0
) (
    input wire sys_clk,
    input wire aud_bclk,
    input wire aud_lrc,
    input wire aud_adcdat,
`ifdef NAVIGATOR_PLAYBACK
    output wire aud_dacdat,
`endif
    output wire aud_mclk,
    inout wire aud_scl,
    inout wire aud_sda,
    inout wire [14:0] DDR_addr,
    inout wire [2:0] DDR_ba,
    inout wire DDR_cas_n, DDR_ck_n, DDR_ck_p, DDR_cke, DDR_cs_n,
    inout wire [3:0] DDR_dm,
    inout wire [31:0] DDR_dq,
    inout wire [3:0] DDR_dqs_n, DDR_dqs_p,
    inout wire DDR_odt, DDR_ras_n, DDR_reset_n, DDR_we_n,
    inout wire FIXED_IO_ddr_vrn, FIXED_IO_ddr_vrp,
    inout wire [53:0] FIXED_IO_mio,
    inout wire FIXED_IO_ps_clk, FIXED_IO_ps_porb, FIXED_IO_ps_srstb
);
    wire clk_compute, rst_compute, local_reset, irq;
    wire [31:0] probe_status;
    wire audio_clk, audio_rst;
    wire [31:0] audio_control, audio_status, audio_data;
    wire [3:0] audio_keep;
    wire audio_valid, audio_ready, audio_last;
    wire dac_play, codec_busy, codec_fault, dac_unmuted;
`ifdef NAVIGATOR_PLAYBACK
    localparam ENABLE_PLAYBACK = 1;
    wire [31:0] tx_control, tx_status, tx_data;
    wire [3:0] tx_keep;
    wire tx_valid, tx_ready, tx_last;
`else
    localparam ENABLE_PLAYBACK = 0;
    assign dac_play = 1'b0;
`endif
    wire mclk_locked;
    (* ASYNC_REG = "TRUE" *) reg [1:0] lock_sync = 0;
    (* keep = "true" *) wire adc_bclk_pad;
    wire adc_bclk;

    es8388_smoke_clock mic_master_clock (
        .clk_in1(sys_clk), .clk_out1(aud_mclk), .reset(1'b0), .locked(mclk_locked)
    );
    always @(posedge audio_clk or posedge audio_rst)
        if (audio_rst) lock_sync <= 0;
        else lock_sync <= {lock_sync[0], mclk_locked};
    IBUF adc_clock_pad (.I(aud_bclk), .O(adc_bclk_pad));
    BUFG adc_clock_buffer (.I(adc_bclk_pad), .O(adc_bclk));

    wire [31:0] awaddr, wdata, araddr, rdata;
    wire [2:0] awprot, arprot;
    wire [3:0] wstrb;
    wire [1:0] bresp, rresp;
    wire awvalid, awready, wvalid, wready, bvalid, bready;
    wire arvalid, arready, rvalid, rready;
    wire [63:0] in_data, out_data;
    wire [7:0] in_keep, out_keep;
    wire in_valid, in_ready, in_last, out_valid, out_ready, out_last;

 `ifdef NAVIGATOR_W0_EXPERIMENT
    wire [71:0] read_cmd,write_cmd;
    wire [7:0] read_status,write_status;
    wire rc_valid,rc_ready,wc_valid,wc_ready,rs_valid,rs_ready,ws_valid,ws_ready;
    wire rs_keep,rs_last,ws_keep,ws_last,mm2s_err,s2mm_err;
`ifdef NAVIGATOR_W3_P1
    // Separate read-only MM2S on HP2. The low lane stays on HP0.
    wire [71:0] hp2_cmd;
    wire [63:0] hp2_data;
    wire [7:0] hp2_keep,hp2_sts;
    wire hp2_cv,hp2_cr,hp2_v,hp2_r,hp2_last,hp2_sv,hp2_sr,hp2_sk,hp2_sl,hp2_err;
`endif
`endif
    navigator_ps ps_bd (
        .DDR_addr(DDR_addr), .DDR_ba(DDR_ba), .DDR_cas_n(DDR_cas_n),
        .DDR_ck_n(DDR_ck_n), .DDR_ck_p(DDR_ck_p), .DDR_cke(DDR_cke), .DDR_cs_n(DDR_cs_n),
        .DDR_dm(DDR_dm), .DDR_dq(DDR_dq), .DDR_dqs_n(DDR_dqs_n), .DDR_dqs_p(DDR_dqs_p),
        .DDR_odt(DDR_odt), .DDR_ras_n(DDR_ras_n), .DDR_reset_n(DDR_reset_n), .DDR_we_n(DDR_we_n),
        .FIXED_IO_ddr_vrn(FIXED_IO_ddr_vrn), .FIXED_IO_ddr_vrp(FIXED_IO_ddr_vrp),
        .FIXED_IO_mio(FIXED_IO_mio), .FIXED_IO_ps_clk(FIXED_IO_ps_clk),
        .FIXED_IO_ps_porb(FIXED_IO_ps_porb), .FIXED_IO_ps_srstb(FIXED_IO_ps_srstb),
        .audio_clk(audio_clk), .audio_rst(audio_rst),
        .audio_gpio_control(audio_control), .audio_gpio_status(audio_status),
        .AUDIO_AXIS_tdata(audio_data), .AUDIO_AXIS_tkeep(audio_keep),
        .AUDIO_AXIS_tlast(audio_last), .AUDIO_AXIS_tvalid(audio_valid), .AUDIO_AXIS_tready(audio_ready),
`ifdef NAVIGATOR_PLAYBACK
        .tx_gpio_control(tx_control), .tx_gpio_status(tx_status),
        .PLAYBACK_AXIS_tdata(tx_data), .PLAYBACK_AXIS_tkeep(tx_keep),
        .PLAYBACK_AXIS_tlast(tx_last), .PLAYBACK_AXIS_tvalid(tx_valid), .PLAYBACK_AXIS_tready(tx_ready),
`endif
`ifdef NAVIGATOR_W0_EXPERIMENT
        .RD_CMD_tdata(read_cmd), .RD_CMD_tvalid(rc_valid), .RD_CMD_tready(rc_ready),
        .WR_CMD_tdata(write_cmd), .WR_CMD_tvalid(wc_valid), .WR_CMD_tready(wc_ready),
        .RD_STS_tdata(read_status), .RD_STS_tvalid(rs_valid), .RD_STS_tready(rs_ready), .RD_STS_tkeep(rs_keep), .RD_STS_tlast(rs_last),
        .WR_STS_tdata(write_status), .WR_STS_tvalid(ws_valid), .WR_STS_tready(ws_ready), .WR_STS_tkeep(ws_keep), .WR_STS_tlast(ws_last),
        .mm2s_err(mm2s_err), .s2mm_err(s2mm_err),
`ifdef NAVIGATOR_W3_P1
        .HP2_CMD_tdata(hp2_cmd), .HP2_CMD_tvalid(hp2_cv), .HP2_CMD_tready(hp2_cr),
        .HP2_DATA_tdata(hp2_data), .HP2_DATA_tkeep(hp2_keep), .HP2_DATA_tlast(hp2_last),
        .HP2_DATA_tvalid(hp2_v), .HP2_DATA_tready(hp2_r),
        .HP2_STS_tdata(hp2_sts), .HP2_STS_tvalid(hp2_sv), .HP2_STS_tready(hp2_sr),
        .HP2_STS_tkeep(hp2_sk), .HP2_STS_tlast(hp2_sl), .hp2_err(hp2_err),
`endif
`endif
        .joint_clk(clk_compute), .joint_rst(rst_compute), .joint_gpio_reset(local_reset),
        .joint_gpio_status(probe_status), .joint_irq(irq),
        .M6_AXI_awaddr(awaddr), .M6_AXI_awprot(awprot), .M6_AXI_awvalid(awvalid), .M6_AXI_awready(awready),
        .M6_AXI_wdata(wdata), .M6_AXI_wstrb(wstrb), .M6_AXI_wvalid(wvalid), .M6_AXI_wready(wready),
        .M6_AXI_bresp(bresp), .M6_AXI_bvalid(bvalid), .M6_AXI_bready(bready),
        .M6_AXI_araddr(araddr), .M6_AXI_arprot(arprot), .M6_AXI_arvalid(arvalid), .M6_AXI_arready(arready),
        .M6_AXI_rdata(rdata), .M6_AXI_rresp(rresp), .M6_AXI_rvalid(rvalid), .M6_AXI_rready(rready),
        .M6_IN_AXIS_tdata(in_data), .M6_IN_AXIS_tkeep(in_keep), .M6_IN_AXIS_tlast(in_last),
        .M6_IN_AXIS_tvalid(in_valid), .M6_IN_AXIS_tready(in_ready),
        .M6_OUT_AXIS_tdata(out_data), .M6_OUT_AXIS_tkeep(out_keep), .M6_OUT_AXIS_tlast(out_last),
        .M6_OUT_AXIS_tvalid(out_valid), .M6_OUT_AXIS_tready(out_ready)
    );

 `ifdef NAVIGATOR_W0_EXPERIMENT
    assign probe_status=0;
`ifdef NAVIGATOR_W3_P1
    wire mover_error = mm2s_err || s2mm_err || hp2_err;
    navigator_matrix_w0_engine #(.PREFETCH_B(1'b1), .QUEUE_C(1'b1), .DUAL_HP(1'b1),
        .OVERLAP_A(1'b1), .W3_BOARD(1'b1)) engine(
`else
    wire mover_error = mm2s_err || s2mm_err;
    navigator_matrix_w0_engine #(.PREFETCH_B(PREFETCH_B), .QUEUE_C(QUEUE_C)) engine(
`endif
        .clk(clk_compute),.rstn(!rst_compute),.irq(irq),.mover_fault(mover_error),
        .s_axi_awaddr(awaddr), .s_axi_awprot(awprot), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
        .s_axi_wdata(wdata), .s_axi_wstrb(wstrb), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
        .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready),
        .s_axi_araddr(araddr), .s_axi_arprot(arprot), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
        .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
`ifdef NAVIGATOR_W3_P1
        .cmd({hp2_cmd,read_cmd}),.cmd_valid({hp2_cv,rc_valid}),.cmd_ready({hp2_cr,rc_ready}),
        .sts({hp2_sts,read_status}),.sts_valid({hp2_sv,rs_valid}),.sts_ready({hp2_sr,rs_ready}),
        .sts_keep({hp2_sk,rs_keep}),.sts_last({hp2_sl,rs_last}),
        .rd_data({hp2_data,in_data}),.rd_keep({hp2_keep,in_keep}),.rd_valid({hp2_v,in_valid}),
        .rd_ready({hp2_r,in_ready}),.rd_last({hp2_last,in_last}),
`else
        .cmd(read_cmd),.cmd_valid(rc_valid),.cmd_ready(rc_ready),
        .sts(read_status),.sts_valid(rs_valid),.sts_ready(rs_ready),.sts_keep(rs_keep),.sts_last(rs_last),
        .rd_data(in_data),.rd_keep(in_keep),.rd_valid(in_valid),.rd_ready(in_ready),.rd_last(in_last),
`endif
        .c_cmd(write_cmd),.c_cmd_valid(wc_valid),.c_cmd_ready(wc_ready),
        .c_sts(write_status),.c_sts_valid(ws_valid),.c_sts_ready(ws_ready),.c_sts_keep(ws_keep),.c_sts_last(ws_last),
        .wr_data(out_data),.wr_keep(out_keep),.wr_valid(out_valid),.wr_ready(out_ready),.wr_last(out_last)
    );
`else
    navigator_m6_joint_probe #(.AXIL_BASE_ADDR(AXIL_BASE_ADDR), .FIXTURE_ID(M6_FIXTURE_ID),
                               .PROJECTION_REPLAY(PROJECTION_REPLAY)) fixture (
        .clk_compute(clk_compute), .rst_compute(rst_compute), .local_reset(local_reset),
        .probe_status(probe_status), .irq(irq),
        .s_axi_awaddr(awaddr), .s_axi_awprot(awprot), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
        .s_axi_wdata(wdata), .s_axi_wstrb(wstrb), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
        .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready),
        .s_axi_araddr(araddr), .s_axi_arprot(arprot), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
        .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
        .s_axis_tdata(in_data), .s_axis_tkeep(in_keep), .s_axis_tlast(in_last),
        .s_axis_tvalid(in_valid), .s_axis_tready(in_ready),
        .m_axis_tdata(out_data), .m_axis_tkeep(out_keep), .m_axis_tlast(out_last),
        .m_axis_tvalid(out_valid), .m_axis_tready(out_ready)
    );

`endif
    navigator_audio_mic_source #(.FIXTURE_ID(FIXTURE_ID), .ENABLE_PLAYBACK(ENABLE_PLAYBACK)) mic_source (
        .clk_sample(adc_bclk), .clk_audio(audio_clk),
        .rst_audio(audio_rst || !lock_sync[1]), .mclk_locked(lock_sync[1]),
        .gpio_control(audio_control), .gpio_status(audio_status),
        .aud_lrc(aud_lrc), .aud_adcdat(aud_adcdat), .aud_scl(aud_scl), .aud_sda(aud_sda),
        .m_axis_tdata(audio_data), .m_axis_tkeep(audio_keep), .m_axis_tlast(audio_last),
        .m_axis_tvalid(audio_valid), .m_axis_tready(audio_ready),
        .dac_play(dac_play), .codec_busy(codec_busy), .codec_fault(codec_fault),
        .dac_unmuted(dac_unmuted)
    );
`ifdef NAVIGATOR_PLAYBACK
`ifdef NAVIGATOR_W0_EXPERIMENT
    wire tx_axi_reset;
    navigator_w0_tx_reset tx_reset_distribution (
        .clk(audio_clk),
        .reset_request(audio_rst || !lock_sync[1]),
        .reset_out(tx_axi_reset)
    );
`else
    wire tx_axi_reset = audio_rst || !lock_sync[1];
`endif
    navigator_audio_tx tx (
        .axi_clk(audio_clk), .axi_reset(tx_axi_reset),
        .bclk(adc_bclk), .lrck(aud_lrc), .control(tx_control), .status(tx_status),
        .codec_ready(audio_status[0]), .codec_busy(codec_busy), .codec_fault(codec_fault),
        .dac_unmuted(dac_unmuted), .dac_play(dac_play), .dac_data(aud_dacdat),
        .axis_data(tx_data), .axis_keep(tx_keep), .axis_valid(tx_valid),
        .axis_last(tx_last), .axis_ready(tx_ready)
    );
`endif
endmodule

`default_nettype wire
