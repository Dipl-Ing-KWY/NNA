# N4 independent verification criteria (pre-execution review)

## Snapshot and authority

Criteria revision 1.2 binds the newly published N4 contract and corrects the expected total to 12,611 outputs. The earlier preliminary 31,969 value was a transcription error from unrelated review evidence; it is superseded before raw-run review.

- Source baseline: detached `NNA-J4-N4` HEAD `0e5c8d1ed408dca5bd8daef3f840629c0c084afc` (N3 `0e5c8d1`); verify final source identity immediately before reading/execution. Bind all changed/untracked source and run-input hashes. Do not treat reports already present at baseline as proof until reproduced and bound to the exact final snapshot.
- Frozen MAI: `2.0.0-j1.3+E1`; schema `6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e`; manifest `cad54c7c6846bb4b4d61e3232734ee6c09dad45e8572e0fd4390528c4147f016`; E1 `c779346e362e149c01820a992337eef5ee2df62cf8bcb2b446de3d890d64b62d`. Verify local bytes against these before consuming.
- Reuse candidate is N3 build `0x4a340301`, bit `23b50a304f5cd9cda123835861116c7b81b42b001cf5f6a6e49e8d25c14f68cb`, XSA `9c43f833df09479e5e5335d68fba99220a40f73fef2fd2ddad6e006b740815e6`. N4 contract SHA-256 `e73b78dc29f7b921203891a9f0057a96ed22333fbfa57b2a444e1c2f9becf802`. Reuse is acceptable only if N4 platform contract binds the same exact artifacts and on-device resources.
- Bee N3 `build/n3/seal-01/FINAL.json` is `HOLD`, `authorized=false`, `deployable=false`, `hardware_executed=false`, `user_accepted=false`; preserve all of these limitations. N3 independent report is prior evidence only, not N4 proof.
- Bind the exact `reports/J4/20261215-normal/platform-contract.json` (or report missing as HOLD), schema, bit/XSA/DT/driver, implementation snapshot, harness, Bee private peer source, all logs and test inputs. Snapshot identity before and after each run must match.

## Frozen arithmetic and independent oracle

For each logical case, independently parse tight U8 A, signed S8 B, `Za`, and little-endian S32 C. Compute with Python unbounded integers `sum_k((int(A)-Za)*int(B))`; require each final result in signed INT32 range and compare every output element, not merely summary hashes or implementation PASS fields. Recompute Bpanel-v1 packing (16 columns, zero tail), A/C 8-byte row padding, K split semantics, transaction counts and output ordering independently. No FP32 oracle, RTL-derived oracle, CPU fallback, or expected values copied from the DUT trace.

The single normal session includes the five logical cases and six physical generations; expected total is 12,611 final INT32 elements per N4 contract: FFN3 32×640×192, OUT 32×2432×192, ragged 17-row GEMM, one-row GEMV, and split-K `K=2433` (`2432+1`). Verify exact matrix bytes and all 12,611 INT32 outputs across the six generation deliveries; require no CPU/host fallback and no unexpected submission.

## Per-generation physical normal-path evidence

For all six generations require one actual trusted-worker → Bee private EMIO `328939de…` → Linux driver path through the user's joint entry point, one ARM, unique same-session nonzero epoch and monotonically increasing generation, and independently linked submitted descriptor/input/output identities.

Capture two boot OBS1 clock pages under flags=0x01, starting at serial 1 with observed advancing tick; independently bind tick pages to the PS reference interval before op8. For each of six jobs, require four pages in order: two consecutive same-key/range/count, `flags=0x0b` pages before op9; one `flags=0x13` IRQ page; one `flags=0x03` ACKed page. Serial is monotonic across all pages: exactly 26 page records (2 boot + 4×6 jobs). Check dynamic read/write observations against raw AXI transactions; never accept an expected constant, empty queue, delay, unrelated read, fixed VIS, OBS1, or host-injected proof as DDR evidence. Verify HP0 and HP2 address views refer to the same intended exclusive DDR allocation with no aliases/overlap; HP2 is read-only. Exclude OCM, cache aliases, and prior/stale transactions.

For op9 derive completion from the bound HP0 write response and the ordering guarantee of AMD UG585, *Performance Optimization Summary*: PL drives AW/W toward PS7 HP0; PS7 returns BVALID/BRESP/BID to PL, and a later transaction issued after that response is ordered after the responded write at the DDR/OCM slave. Require the BVALID && BREADY handshake with BID=0 and BRESP=OKAY. Do not describe the B direction as PL-to-PS7 or use DDRI AWCACHE as proof. Also require both HP read paths, exact range/beat/byte counters, no outstanding traffic/errors, and correct per-generation reset/count semantics. Do not read output C before the qualifying retirement evidence.

Then independently verify terminal status, real IRQ causality, key-matched MMIO ACK and cleared status; cache DMA_FROM_DEVICE sync/barrier and a post-sync CPU read matching the INT64 oracle. VIS/OBS must not synthesize IRQ or replace cache sync. Validate E1 `CONSUME` plus idempotent `CONFIRM_HANDOFF` for every physical generation including the final slice; no advance/rebind/reuse before the same-key confirmation record and lock release. Lost-reply scenarios are out of this normal-only acceptance, but source must not silently bypass E1 semantics.

## Single-session lifecycle and stop

Require exactly one authorized full cold boot, one host invocation, one active session, one ARM and one job in flight, shared epoch/generation progression, no retries, hot reset reentry, auto-recovery or fallback. Workload order and source identity must be clear in raw logs.

At end of all six jobs, require trusted worker exit code 0, E1 per-tile `CONSUME` and `CONFIRM_HANDOFF` records, and `e1.closed` created before revoke. Stop intake, drain all acknowledged work and verify zero outstanding DMA/read references/IRQ debt before retaining direction, clock and both GPIO banks. Perform exactly one code=13 revoke with value `0xaf000000 | (seen << 23)`, then only two code=12 state samples and a code=9 END marker. Final machine-observed state must be `online=1`, `isolated=1`, `cause=1` (exact cause code), `failed=1`, neutral=1, `VIS=0`, `IRQ=0`; reject any re-entry. State must be causally sourced from the run, not asserted by the testbench driver or summary.

## Static artifact and protocol checks

Review N3 source/hardware/route evidence and N4's machine platform contract for exact board/build identity, bit/XSA and DT pairing, platform mappings, HP0 write direction, HP2 read-only direction, one exclusive non-aliased DDR pool, real retirement observations, real interrupt route, generation/epoch rules, bounded startup/stop and rollback. Ensure `0x4a340301` is not inferred solely from constants and same bit/XSA contents really match. Compare N4 contract to Bee N3 HOLD conditions and report which risks remain explicitly HOLD.

## Result classes

- **PASS (offline N4 normal-XSim scope):** exact paired snapshot, frozen contract inputs, raw host/EMIO/RTL traces independently parsed, all numerical and per-generation criteria above pass.
- **FAIL:** any contradiction, wrong value/state, stale or mismatched identity, extra/retried/unowned work, fallback, unproven output exposure, or unsafe release/reentry.
- **HOLD:** required artifacts, raw evidence, unique contract, actual peer/route/ownership proof or snapshot identity absent; logs/mock booleans alone cannot close a criterion.
- **NOT TESTED:** physical board boot, actual DDR/PoC visibility, physical 100 MHz clock, GIC/cache behavior on target, GP0 bounded response, HP2 physical reset containment (#27), deployment permission, ASR and production reliability. XSim must never be reported as board PASS.

## Evidence and executable checker

Store only independent criteria/checker plus immutable input digests and raw run output in `tests/mai_j4_n4/` and `build/n4-verify/`; summary should list exact commands, exit codes, hashes, per-criterion status and evidence paths. The implementation runner is `scripts/verification/run_mai_n4_joint.py`; its outputs are untrusted evidence inputs. A PASS requires an independently implemented parser/oracle, not a call to the implementation's comparison logic.
