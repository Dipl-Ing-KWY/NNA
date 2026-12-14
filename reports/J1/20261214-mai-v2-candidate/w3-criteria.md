# V06-06 W3 Board Identity Independent Verification Criteria

Status: frozen before the board identity TB/runner edits and before running against the pending board-parameter RTL. This is simulation-only verification; no board, PS, image, remote, synthesis or implementation operations are included.

## Snapshot and inputs

- Repository: `D:\Github_Project\NNA-PD`, task base commit `27840b84c5abc05e86f1616f97fe3bc1de21c0d3`.
- Frozen behavior source: `docs/spec/implementation/NAVIGATOR_W3_P1.md` v0.4. The independent scoreboard reuses the PD-03 NumPy INT64 generated projections and pinned Golden, without using observed DUT results to construct expected outputs.
- RTL is concurrently being edited by the parent. Record a pre-run SHA-256 for all compiled sources and fixture/golden inputs, verify hashes are unchanged after simulation, and record the precise CLI command and source snapshot per run.
- Write scope: `pl/tb/dataflow/tb_matrix_w3_engine.sv`, `scripts/verification/run_matrix_w3_engine.py`, and fresh outputs below `build/pd03/board04/`.

## Required configurations

Run real MMIO jobs for OUT (M=32,K=2432,N=192) and FFN3 (M=32,K=640,N=192), each checking all 6,144 signed INT32 private-C words bit-exactly, read command/data/status accounting, page split and panel/half ownership, writeback accounting, START→IRQ timing, DONE and IRQ ordering.

| Config | Static parameters | Expected MMIO identity |
|---|---|---|
| single | DUAL_HP=0, OVERLAP_A=0, W3_BOARD=0 | MAGIC `4d4a5631`, BUILD `f6060002`, CONFIG `f6064001`, ABI `00000001` |
| P0 | DUAL_HP=1, OVERLAP_A=0, W3_BOARD=0 | Same legacy identity |
| P1 | DUAL_HP=1, OVERLAP_A=1, W3_BOARD=0 | Same legacy identity |
| board P1 fast | DUAL_HP=1, OVERLAP_A=1, W3_BOARD=1 | MAGIC `4d4a5631`, BUILD `f6060003`, CONFIG `f6064301`, ABI `00000001` |
| board P1 half | Same board P1 parameters plus per-lane every-other-cycle read response | Same board-only identity |

CLI contract: `--board-p1` is accepted only with `--config p1`; it explicitly selects `.W3_BOARD(1'b1)` in the engine instantiation. Without the flag, all existing invocations retain `W3_BOARD=0` and their existing identities. `--half` remains compatible and independent of the board identity option. Invalid `--board-p1` with single/P0 must fail argument validation before creating output or invoking XSim.

## Golden and transport checks

Use `scripts/benchmark/matrix_job_baseline.py` and the existing pinned W3 inputs/golden. Require every C element to match exact INT32, no missing/duplicate C words, all read descriptor bytes covered once, one valid read status per command, valid command encoding and no command crossing 4 KiB, C=390 accepted commands/24,576 bytes/390 success statuses per projection, and MMIO counters/status/DONE/IRQ/ACK behavior per PD-03.

Fast responder returns the first data beat on the edge after command acceptance and then every cycle. Half responder returns each lane's data beat every other cycle and is checked through gap count `gaps = beats - commands` per lane. C backpressure repeats one blocked cycle in seven and delays final write status by 32 cycles. Check P0's no A/B same-cycle overlap and P1's HP0-A/HP2-B0 same-cycle overlap.

## Historical performance equivalence

Use the PD-03 archived reference in `reports/P4-001/20261212-pd03/summary.md` and the bound result files under `build/pd03/w3-*-*-v2/`. Fast expected START-to-IRQ cycles:

| Workload | single | P0 | P1 and board P1 |
|---|---:|---:|---:|
| OUT | 80,022 | 77,579 | 75,133 |
| FFN3 | 26,221 | 25,578 | 24,930 |

Half-speed P1 expected cycles: OUT 84,841; FFN3 27,483. Board-P1 fast and half must match corresponding P1 cycle counts, read/write traffic, lane gaps, same-cycle overlap, Golden, and terminal sequencing exactly. Single/P0/P1 reruns must match the PD-03 archived cycles and Golden counts exactly.

Timing meaning: `start` is the sampled `dut.control.start` edge; `cycles=irq-start`. The log also retains absolute cycle values for first accepted read command, final read status, first C command/data, last C data/status, DONE, IRQ and setup/programming start. Status and DONE are captured before ACK.

## Pass and limits

Each run passes only if compilation and simulation succeed, compiled sources remain hash-stable, identity matches that configuration, all input/C ledgers and Golden values pass, and the timing/performance comparison is exact. Invalid CLI contract is separately tested. If parent RTL is not frozen, execution is NOT RUN. The results are simulation evidence only, not hardware bandwidth, physical timing, resource, deployability, board validation, or release approval.