# P4-001 / PD-01 independent verification criteria v0.1

Status: frozen before inspecting the PD-01 RTL. This file records expected behavior, data identity, and test selection independently from the implementation. It is not a PASS report.

## Snapshot and authorities

- Code baseline: `4759826ce45eed69122ed3d3dec9eb1292aab926` (`develop`, isolated `D:\Github_Project\NNA-PD`).
- Frozen behavior authority: `docs/spec/implementation/M8_PREFILL_DECODE_V01.md`, SHA-256 `bfc6f6a4caa739d16a559f43fb9c55924a0eb3dea78cb703aa6f792d71640d39`.
- Inputs: `reports/P7-001/20261201-u2-t5-byte-02/{p1,p2}.{a,b}.bin`, respective `za.txt`, `oracle/golden.bin`; shapes/layout from `configs/model_preparation/matrix_job_v1_candidate.json`.
- Independent oracle: `scripts/verification/run_m8_prefill_decode_oracle.py`, SHA-256 `f5ff70e60eff0beb91e6870c6e54f3517f5d7d5e18a9790db23c9732ba94ebfa`; Python 3.11.5 / NumPy 1.24.3.
- The oracle computes `INT64 sum_k((uint8(A)-Za)*int8(B))`, checks signed INT32 range, and emits little-endian panel-major values. No DUT output or RTL helper is imported. Both complete matrices matched the archived independent Golden byte-for-byte before new RTL inspection.

## Fixed real workload checks

| Node | Mode/shapes | Za | Independent output identity |
|---|---|---:|---|
| OUT/p1 | mode0 M32; mode1 M32 and M16; mode2 M1 | 114 | M32 6,144 values, panel-major SHA-256 `394070a7485c727f6b007d8bd5ceb6f909238a8f0a91e9e4e9598694eb8b1fa0`; first row M1 192 values SHA-256 `ee538c7425f0a100c9c3a0084bc486538f874f5584d3ab66bb279ee601a51a43` |
| FFN3/p2 | mode0 M32; mode1 M32 and M16; mode2 M1 | 1 | M32 6,144 values, panel-major SHA-256 `6ccc88901a5d4afb8de36620fc48a6ba33b644c0532cda0392a3babd6a8888ce`; first row M1 192 values SHA-256 `862d7ccaee61826d75b080c2376c49472e28bb32252c1384008023c4dfa7e86d` |

Expected input hashes: p1 A `7a6034fa5fb4f3fdf197a23fff9330764efcaa7582feb28678ad8d7a44a9f558`, B `82f9dd274b298967f2bac24a44be2e8e792a11b43cf518ffec872bc75208f646`; p2 A `0bf74a4774196a8363057e8e89e73da4f7582cf82a2aa1ebf35b906b993c8a0c`, B `3666fad16d5093df478272dabbde67d0745824bea90d5e17b090327bc1c8b8e3`. Full archived Golden hash is `ccee74d3d9602aa19ad8ab93e8d9a5aae26aa00b1383a71a09da26738a6db487`.

These are raw INT32 projection outputs before later quantization. No saturation or requantization is expected. For M16/M1, A is the first 16/1 rows of the fixed A; B and Za are unchanged. Expected values are computed from the same independent INT64 expression.

## Behavioral acceptance

1. **V1 numeric/reuse:** `ENABLE_PD=0,DECODE_IMPL=0` accepts mode0 only and matches the pre-PD OS results. With `ENABLE_PD=1`, both implementations match mode0; mode1 is checked for M32/M16; mode2 M1 is checked for shared (`DECODE_IMPL=0`) and independent (`DECODE_IMPL=1`) GEMV. Compare every valid INT32 coordinate and output `keep/last/count`, requiring exactly `M*ceil(N/2)` result beats.
2. **V2 tails/random:** cover M `{1,2,16,17,32}`, N `{1,7,8,9,15,16,17,192}`, K `{1,7,8,9,640,2432}` with a representative Cartesian subset spanning all edge classes, plus fixed seed `0x5EED0001` random vectors/pacing. Include non-zero invalid tail bytes, Za `{0,255}`, A `{0,255}`, B `{-128,-1,0,127}`, positive/negative extrema and cancellation. Every item must be output once, in prescribed order, with specified keep/last and no invalid-column leakage.
3. **V3 protocol/recovery:** vary A/B valid gaps including split 64-bit halves, apply bounded output stalls at first/middle/last words, and assert all output payload/sidebands stay stable under stall. Check busy command rejection; command-field snapshot while active; ACK-gated mode changes; distinct consecutive Za; reset during A intake, B intake/compute, and stalled output; legal subsequent transaction. Invalid/disabled mode and dimensions plus early/missing `s_last` must produce one error terminal, no leaked result, and recover after ACK/reset as specified.
4. **V4 performance/implementation:** for matched fixtures and no-stall pacing record E0, first/last C fire, DONE, ACK and next E0; A/B/C fire counts and first/last edge, stalls, cycle count, effective MAC/cycle, GMAC/s at 100 MHz estimate, mode switch gap, output bytes, and per-variant tool/resource/timing evidence. Also run a deterministic paced case. No local simulation count is described as DDR/board performance.
5. **Legacy W0 regression:** run the existing `run_matrix_raw_loader.py` path with `--sim xsim --private-c --mmio` (or its documented equivalent) on the baseline snapshot; record command/log, result and unchanged source identity separately from local PD tests.

## Execution binding

Every result record must bind spec hash above, baseline commit, post-change snapshot hash, each RTL/TB/runner SHA-256, fixture hashes, simulator/compiler version, exact command, and PRNG seed/pacing. Tests may begin only after confirming the PD RTL hash. The current report status is `CRITERIA_FROZEN / DUT_NOT_YET_BOUND`; any criterion change gets a new version and reason, never an edit to a result after seeing a failure.

Evidence outputs are confined to `build/pd01/verify*` and `reports/P4-001/20261212-pd01-verify/`.
