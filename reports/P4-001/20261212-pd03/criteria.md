# PD-03 W3 Independent Verification Criteria

Status: criteria draft frozen before examining/using the W3 implementation under test. Scope is RTL simulation of `navigator_matrix_w0_engine` through MMIO, M8, and private C. No synthesis, implementation, board, PS, image, VM, or remote operations.

## Snapshot and ownership

- Repository: `D:\Github_Project\NNA-PD`.
- Initial repository HEAD observed: `37e64198efb3ac7c55e886c535e4de64e131a4d5`; working tree already contains concurrent RTL edits. This is not treated as an immutable verification snapshot.
- The verifier writes only this criteria, `pl/tb/dataflow/tb_matrix_w3_engine.sv`, `scripts/verification/run_matrix_w3_engine.py`, and fresh `build/pd03/w3-*` outputs.
- Before each compile, record SHA-256 of every source and fixture. Require source hashes unchanged from pre-compile snapshot through simulation completion. Results bind to those hashes and the exact command.
- Single-port run may use the currently available W0 parameterized engine. Dual-port runs require parent’s stable RTL notification and a frozen source snapshot.

## Frozen external contract

The DUT is `navigator_matrix_w0_engine`, with original ports preserved and static `DUAL_HP=0`, `OVERLAP_A=0` defaults. W0 compute/write settings are `PREFETCH_B=1`, `QUEUE_C=1`. For dual builds the MM2S read interface is a packed `{HP2,HP0}` pair with two independent command/ready, read-data/ready/last/keep, and status/ready lanes. Each read lane responds in order; each command is split at 4 KiB; read success status is `8'h85`. C AXI-Lite and C mover remain single-port and unchanged; C write success status is `8'h86`.

Configurations:

| Label | DUAL_HP | OVERLAP_A | Expected scheduling |
|---|---:|---:|---|
| single | 0 | 0 | Legacy single HP0 reader, full A then B panels |
| P0 | 1 | 0 | A entirely HP0, then each B panel’s first K×8-byte half HP0 and second half HP2 |
| P1 | 1 | 1 | A on HP0 concurrent with full B panel 0 on HP2; panels 1–11 each use the P0 half split |

## Workloads and independent golden

Use the existing pinned W0 FFN3 and OUT projection vectors/reference from the existing matrix-job baseline generator. Execute the full MMIO job for both nodes; compare every one of 6,144 signed INT32 C values per projection bit-exactly in private C. Require all output addresses exactly once, no holes, no duplicates, and no writes outside the descriptor span.

- OUT: K=2432, A=77,824 bytes, B=466,944 bytes (12 panels × 38,912 bytes), C=24,576 bytes.
- FFN3: K=640, A=20,480 bytes, B=122,880 bytes (12 panels × 10,240 bytes), C=24,576 bytes.

Golden values are loaded from generated little-endian `p1.c.i32le` / `p2.c.i32le`; the source fixture/generator hashes and per-file hashes are recorded. The scoreboard derives expected signed-int32 values from these independent host references, not from observed DUT vectors.

## Transport and protocol checks

For each accepted read command, check nonzero byte count, 8-byte beat alignment, legal command encoding, descriptor range, and `address[11:0] + byte_count <= 4096`. The command’s byte span must be served exactly once; observed data order must match the pinned A/B byte stream for that address. Require all lane-local read status records to be successful, last, and kept, with one status per accepted command. Check no unsolicited data or status, no command loss, no duplicate address coverage, and no cross-lane response mix-up.

Apply the agreed deterministic response model: command accepted then first data beat on the next sampling edge; data beats contiguous by default; final data beat followed by its successful status one cycle later. C write data uses a repeating ready pattern with one blocked cycle in seven; each non-final write status follows after two cycles and final C status is delayed 32 cycles. Keep command/data stable under backpressure. Record whether the data model’s exact edge convention was achieved in the TB log.

For C, require legal nonzero aligned commands within the 24,576-byte span; every accepted byte lane maps once to expected C; exactly 24,576 bytes, no missing/duplicate locations, all command statuses successful, and final completion/IRQ does not precede the delayed final status. Preserve actual MMIO register programming, status, DONE, counters, and IRQ checks.

## Schedule and concurrency checks

Record cycle numbers using a single monotonically increasing TB counter. `job_start_cycle` is the accepted MMIO START write; `first_read_cmd`, `last_read_status`, `first_c_cmd`, `first_c_data`, `last_c_data`, `last_c_status`, `input_done`, `done`, and `irq` each mean the cycle on which the corresponding handshake/event is sampled. Do not equate input completion with job completion.

- P0: all A range reads finish before any B-range command; each B panel is split into contiguous first and second byte halves with correct ownership (HP0/HP2); record paired beats and lane skew.
- P1: HP0 A and HP2 complete B0 must exhibit at least one same-cycle accepted data-beat pair; panel 1 begins only after the required B0 completion contract; subsequent B halves follow P0 routing.
- Every stream remains ordered on its lane. Report accepted command count, data beat count/bytes, statuses, 4 KiB split count, and simultaneous lane read beats per lane.
- C check concurrency: count same-cycle C input acceptance with a write from the previous row outstanding (the exact observable row/command conditions will be logged separately). Do not infer this from aggregate cycle overlap alone.

## PASS/FAIL and limits

A run is PASS only if compile/simulation returns success, source stability check passes, all transport/protocol checks pass, all private C words match Golden exactly, MMIO counters/status/DONE/IRQ agree, and the schedule properties required by that configuration are observed. Any timeout, X/Z on a checked signal, unexpected command/status, mismatch, missing intended overlap, or mutated source is FAIL. A missing stable dual RTL snapshot is NOT RUN, not PASS.

This test is a simulation check of a behavioral read/write responder and the RTL datapath. It is not evidence of physical HP bandwidth, DDR timing, Vivado timing/resource fit, board operation, or deployability. Any unimplemented check is recorded explicitly as NOT RUN.