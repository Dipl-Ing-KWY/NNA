# Independent verification criteria — PSMODES

## Snapshot and input boundary

Bind every run to the exact ELF bytes, ELF SHA-256, symbol/layout evidence, and SHA-256 of `build/w3d/live02/observation` inputs. Require ARM ELF32 little-endian, entry `0x09300000`, PS modes report at `0x09340000`, RW/audit in the specified `0x09320000..0x09340000` region, non-overlapping PT_LOADs, and report size 2048 bytes. The mode harness executes the actual ELF unchanged in Unicorn with modeled PS, GT, GIC, PL/GPIO, and DDR. No hardware/services/JTAG/UART/Git/network operations.

The host input is the initially all-zero report with `[448]=0x4d4f4445`, `[449]=mode`, `[450]=~mode`; modes are FULL=0, LIGHT=1, FAST=2. Check exact guest acceptance and rejection of malformed magic, mode, and complement before any PL START. Invalid prefill is expected to terminate with report magic `0x34514749`, state 4, rc `0x804`, stage and guest-stage 0, without GIC/EMIO writes, audit records, or DDR poison writes. The bad-mode-value case uses mode 3 with a matching complement, isolating range validation. The program must validate these fields both at entry and before successful completion.

## Shared behavior and FULL mode

All modes retain the fixed data/layout, identity, READY, GT, IRQ/GIC, descriptor, HP, error, and teardown contract. FULL equals PSBATCH and preserves two jobs, FFN3 then OUT; each job must follow the exact 73 logical operation / 146 frame sequence, one START and ACK, no retry. Independently validate command tag/complements, full 32-bit replies, audit entries, IRQ vector/ISR/IAR/EOI, guard/data bytes and failures. FULL `r[451:454]=[0,3,0]`, `[454:458]=[0,0,0,0]`; per job `r[2]=r[43]=6144`, `r[12]=6144`, scan totals `r[60],r[61],r[69],r[70]` match existing FULL values, `r[62],r[63],r[65]` are populated per FULL, `r[66]=0x42415433`, `r[71]=0`.

## LIGHT mode

Before GIC setup and outside each job's r44/r57 timing window, poison both output-C buffers with their full inverted reference data, then fully verify both jobs and all guards in inverted state. At job 0 r57, before OUT starts, fully verify FFN3 C has become golden; a mismatch must inhibit OUT. After job 1 r57, retain the full tail verification.

Within each job's two existing scan windows, independently observe and check exactly 108 sample/guard words: for each A/B/C payload, 32 evenly distributed indexes `floor(i*(word_count-1)/31)` for `i=0..31`, plus the first and last word of each of six guard regions (12 guard words total). Initial scan expects inverted C and unchanged A/B; completion scan expects golden C and unchanged A/B. LIGHT telemetry is exactly ops 14..19,21 and 37..40 plus the common operations. Per-job full op_count=64, frame_count=128. `r[451:454]=[3,3,1]`; `r[454:456]` records GT immediately before/after each extra full verification; `r[456:458]` records GT before/after both prefill poison operations; FULL-only full poison counters are zero, `r[12]=32`, scan totals `r[60],r[61],r[69],r[70]=108`, and FULL-only overlap fields `r[62],r[63],r[65]` are zero. `r[64]` retains all timed inter-frame gaps, `r[66]=0x42415433`, `r[71]=1`.

## FAST mode

No numerical comparison is performed in the mode-specific scan path. Require exact per-job logical sequence `[32,0,1,2,3,47,33]`, `[64..70]`, `[7..13]`, complete READY `[5,6,18,19,24,47]`, `[33,35,81]`, `[33,5,6,24,47]`, `[16,17,18,19,37]`, `[33,47,82]`, complete READY and final `[33]`; exactly 50 operations and 100 frames. A corrupted FFN3 result must fail the mandatory full check before OUT (one START and ACK); a corrupted OUT result must fail the mandatory post-pair full check (two STARTs and ACKs). `r[451:454]=[3,3,1]`, `r[2]=r[12]=r[43]=0`, `r[60],r[61],r[69],r[70]=0`, `r[62],r[63],r[65]=0`, `r[64]` retains timed gaps, `r[66]=0x42415433`, `r[71]=2`.

## Failure scenarios and fail-stop rules

At minimum validate each normal mode; invalid mode/magic/complement; sampled-cell faults that hit the LIGHT sample set; sampled-cell faults in A/B/C and guards; a C-buffer corruption outside the LIGHT sample set that is caught by the mandatory post-r57 full check before OUT; FAST bad output behavior and explicit absence of numerical checking; identity/READY/HP2 errors; early, invalid, withheld, and dirty-GIC IRQ cases; stopped/non-progressing GT; and stuck ACK. Each negative case retains the first failure, reports a failed terminal state, performs no retry, sends no forbidden later START/ACK, and reaches the modeled guest terminal stop within the bounded instruction/poll limit. Host timeout is not target safe-stop proof. Record mode, instruction count, protocol op/frame count, START/ACK/IRQ/EOI counts, first error stage, terminal observation, and artifact paths.

Check mode-specific report counters, operation count, frame count, telemetry presence/zero fields, prefill poison timestamps and ordering, sample addresses/values and guard cells from independent model events, not just guest report claims. Verify sampled comparisons happen in the two allowed in-job scan windows and extra complete LIGHT checks happen outside the specified timestamps. For FULL mode preserve PSBATCH independent criteria and golden byte checks. Verify FAST's data scan/read comparison count remains zero while protocol and IRQ checks remain active.

## Required artifacts and limitations

Write `criteria.md`, `run_harness.py`, `run_suite.py`, `suite.json`, and `report.md` under `verify/`. For each passing mode save `results/<elfsha>/{normal,light,fast}/{report.bin,audit.bin,run.json}`. Bind suite rows and run artifacts to the exact ELF and all reference/input hashes.

Unicorn evidence validates guest control flow only against this ELF, the fixed files, and explicit software models. It does not prove Zynq register behavior, IRQ latency, real clocks, DDR/HP traffic, coherency, physical safe stop, or board operation.
