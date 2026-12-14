# J2 independent end-to-end RTL verification criteria

Scope: `tb_mai_j2` drives the frozen J1.3/J2 register contract through AXI-Lite and connects both HP masters to one byte-addressed simulated DDR. `prepare.py` independently validates the locked schema/package/Golden bytes, recomputes integer reference results, and materializes disposable vectors only under `--out`. No generator, DUT model, driver, hardware, or VM is imported or invoked.

## Snapshot and preparation

- Root command: `D:/Python/python.exe -I -B tests/mai_j2/prepare.py --out D:/Github_Project/NNA-J2/build/j2-verify/<name>`.
- Require J1.3 schema version, baseline, status/deployable marker, schema SHA and manifest file hashes. Parse `generated/mai_v2_pkg.sv` independently and compare register/constant values against schema before emitting TB inputs.
- Frozen Golden inputs and physical packed tiles are read-only sources. Independently calculate `sum((u8(A)-Za)*s8(B))` with wide integers, check all signed little-endian outputs, padding and tile byte layouts. Do not copy candidate C output without recalculation.
- XSim compile and simulation run with current directory equal to `--out`; all `readmemh` inputs and result dumps stay below `build/j2-verify`.

## DUT and bus protocol

- Instantiate `mai_j2_top dut (.*)` with `clk`, synchronous active-low `rstn`, `arm_proven`, `irq`, the complete AXI-Lite slave channels, `vis_req/vis_epoch/vis_gen`, `vis_ack/vis_ack_epoch/vis_ack_gen`, HP0/HP2 AXI3 read masters and HP0 AXI3 write master.
- AXI-Lite master uses the exact channel contract of `pl/rtl/control/axil_frontend.sv`, offsets from schema, independent AW and W handshakes, stable B/R while stalled, correct OKAY/SLVERR, and explicit reads of identity, limits, state, RC, terminal and counters.
- Each 64-bit AXI3 read uses ID 0, INCR, size 3, at most 16 beats, never crosses a 4 KiB boundary, and returns little-endian bytes from the same DDR array. Inject R/B response and payload/status faults without violating AXI valid stability.
- HP0 supplies A and global B byte stripes beginning at 512 then every 1024 bytes; HP2 supplies B stripes beginning at 0 then every 1024 bytes. Both map the same Bpanel-v1 allocation. W0 panel CMD/STS counters count 72-bit panel-read commands/successful statuses, not AXI bursts.
- HP0 writes use ID 0, INCR, 64-bit, full 8-byte strobes, page-safe bursts. Check every accepted AW and W beat, write bytes into the same DDR model, delay B responses, and count `WR_ISSUED` on local C command acceptance and `WR_RETIRED` only on successful B.
- Terminal/IRQ is not success. TB first checks terminal identity, exact output bytes, all expected panel and writer command/status pairs retired, and no open AXI response. It verifies `vis_req` is absent before retirement. Once all DMA retires, `vis_req` must remain high and `vis_epoch/gen` stable while `vis_ack` is withheld or mislabeled; `T_VALID` and IRQ remain low. Only the matching epoch/generation visibility acknowledgement may complete successfully. DDR bytes and all channel responses are checked before the TB supplies this external visibility witness.

## Minimum end-to-end cases and evidence

- `min`, `one_mm`, `one_mv`, all M-edge Goldens `m02/m15/m16/m17/m31/m32`, both physical `seam` K slices, `p2`, and `p1`; use one physical descriptor per selected Golden tile and accumulate seam slices in independent signed i64 testbench reference. Include distinct generations and epochs, backpressure, a late B response, and two consecutive jobs.
- Compare every final compact INT32 byte and every physical C row/padding byte against independently prepared expectations; check the frozen Golden hashes and that unused high halves/row tails are zero.
- Check identity/schema digest/BUILD_ID (simulation-only `0x4a320001`), ARM/SUBMIT/terminal/ACK state, IRQ level, `vis_req`, epoch/generation and counters.
- Negative tests include wrong visibility label, premature visibility acknowledgement, wrong terminal ACK, illegal shape/length/overlap/flags, HP0 read status/data error, HP2 read status/data error, and HP0 write B error. Errors isolate/quarantine the job, do not publish output, and do not silently retry or reuse the same generation. The three injected lane-fault cases run after explicit simulated device resets with monotonically increasing epochs and the prior high-water mark supplied as ARM floor; this checks controller reset handling under the test assumption and does not claim that persistent anti-replay state survives a hardware reset.
- Emit one `MAI_J2_CASE <id> ...` line per physical success, explicit `MAI_J2_FAULT` lines for RD0/RD2/WRITE, one `MAI_J2_SEAM` line for i64 cross-K reduction, and a final `MAI_J2_PASS` only after all required checks complete.
- In addition to this initial criteria, the independent TB checks per-lane exact byte and panel-command totals, exact stripe/page/burst addresses with nonzero B page offset, unique in-range aligned C AWs with poison guards, terminal hash/capability/tag state, and seam physical-result accumulation. These are additive checks; they do not reduce prior criteria. Any timeout/fatal mismatch must `$fatal` and must not print the final pass marker.

## Limits

This is a deterministic RTL simulation against a behavioral DDR response model. It does not establish physical DDR behavior, real HP routing, clock frequency, cache visibility, IRQ controller behavior, silicon timing, synthesis, board safety, Linux ABI implementation, or end-to-end ASR readiness.
