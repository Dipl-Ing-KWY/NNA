# HP2 generated DataMover directed check

## Snapshot and boundary

- Specification inputs: `docs/spec/implementation/NAVIGATOR_W3_P1.md` and `docs/spec/implementation/M8_DUAL_HP_V03.md`.
- DUT: generated `navigator_ps_hp2_mover_0.vhd` from `build/pd04/r03/project/w0.gen/...`, IP Rev.37; RTL control: `matrix_w0_panel_read.sv`.
- Simulation only. `--with-bridge` adds the generated HP2 AXI4-to-AXI3 protocol converter and BD coupler. No mode verifies physical HP2, DDR, PS7 integration, clock timing, synthesis, or deployability.

## Original strict criterion

Submit one read at `0x00001fe8`, length 4160 bytes. The reader must issue exactly three commands `(0x1fe8,24)`, `(0x2000,4096)`, `(0x3000,40)`, including the full command control and BTT fields. Each AXI burst must be aligned, contiguous, and remain within a 4 KiB page. A deterministic address-derived memory responder must deliver 520 64-bit words. Hold the stream receiver not-ready for 2000 clocks beginning with acceptance of the second, 4096-byte command. Require at least one AXI `RVALID && !RREADY` handshake stall during that window, stable R and AXI-Stream payload fields while stalled, all data in order, successful status for each segment, and normal commit. Require 3 command handshakes, 3 successful status handshakes, 520 stream handshakes, 4160 bytes, no mover error, and completion within 50000 clocks. The runner option `--require-rstall` preserves this strict acceptance check.

## Independent SF=1 flow-control observation

The default case runs the same request and 2000-clock receiver stall at the 4096-byte command, but evaluates generated DataMover flow control without claiming RREADY backpressure. During the window it requires nonzero but fewer than a page's 32 AR bursts and 512 R beats; it records the last AR/R cycles. It then requires a trailing interval of at least 300 clocks with memory ready (`ARREADY=1`), no outstanding R data, and no AR request (`ARVALID=0`). After receiver recovery, all 520 words must retire in address order, with exactly three successful STS and no mover error. AXI-Stream TDATA/TKEEP/TLAST and AXI R payload fields are checked for stability whenever their VALID is stalled. The result explicitly reports the observed RREADY stall count and makes no RREADY-backpressure claim unless that count is nonzero.

## Independent AXI SLVERR isolation case

Run with `--slverr` (mutually exclusive with `--require-rstall`). On the first 64-bit R beat of the first 24-byte command, return exactly one `RRESP=SLVERR` beat and keep the R payload stable to handshake. Record both generated mover `mm2s_err` and the consumed STS byte/keep/last, and require at least one actual error indication (asserted `mm2s_err` or non-success STS) plus reader `offline`; then observe 64 additional clocks with exactly one CMD accepted and no commit. Report separately whether the error is carried by STS, the outer mover error output, or both. The outer engine error line is not present in this unit harness and is outside this check. If this generated IP revision responds differently, record the observed behavior and fail if it lacks an error indication or reader isolation rather than infer an outer-engine result.


## Optional generated AXI bridge

Run with `--with-bridge` to compile the generated `navigator_ps.v` BD simulation, including `navigator_ps_hp2_axi_0` and its `s00_couplers`, plus the generated `navigator_ps_hp2_axi_imp_auto_pc_0.v` and `axi_protocol_converter_v2_1_37` library. The responder attaches to the converter's AXI3 M00 side with 4-bit ARLEN and returns the captured 6-bit ARID. The same flow-control or SLVERR criteria apply unchanged. XSim receives `--timescale 1ns/1ps` without forcing compilation unit or precision overrides, so the generated DataMover, protocol converter, and BD simulation retain their vendor-declared time units. This tests that generated converter/coupler slice and does not stand in for physical PS7 HP2 connectivity.

No coverage, performance, or physical-interface claim is made.
