# P4-001 / PD-01 independent verification criteria v0.3

Status: frozen before inspecting PD-01 RTL. This supersedes `criteria_v0.2.md` only by adding matched coverage requested by the integration owner. v0.2 remains in the report as history; use this version for DUT binding.

## Snapshot and authorities

- Code baseline: `4759826ce45eed69122ed3d3dec9eb1292aab926` (`develop`, isolated `D:\Github_Project\NNA-PD`).
- Frozen behavior authority: `docs/spec/implementation/M8_PREFILL_DECODE_V01.md`, SHA-256 `bfc6f6a4caa739d16a559f43fb9c55924a0eb3dea78cb703aa6f792d71640d39`; spec commit `8f3cd913a60c449793d0167c8a8b8286977e2303`.
- Fixtures: `reports/P7-001/20261201-u2-t5-byte-02/{p1,p2}.{a,b}.bin`, respective `za.txt`, `oracle/golden.bin`; shapes/layout from `configs/model_preparation/matrix_job_v1_candidate.json`.
- Independent oracle: `scripts/verification/run_m8_prefill_decode_oracle.py`, SHA-256 `32320220a5e19efcc879bb10fd366a21eead95850b8a5abaeb7cd73ac817e98b`; Python 3.11.5 / NumPy 1.24.3.
- Arithmetic is `INT64 sum_k((uint8(A)-Za)*int8(B))`, with exact signed INT32 range check and no DUT-derived input or code.
- Old archived Golden order is `[M tile][N panel][row][column]`. New M8 PD output order is `[N panel][M tile][row][column]`. The oracle starts with a logical row-major C tensor and independently serializes both orders. It matched both complete M32 matrices against all archived Golden bytes in the old order before inspecting PD RTL.

## Fixed real workload checks

| Node | Mode/shapes | Za | Independent output identity |
|---|---|---:|---|
| OUT/p1 | mode0 M32; mode1 M32 and M16; mode2 M1 | 114 | Legacy M32 Golden SHA `394070a7485c727f6b007d8bd5ceb6f909238a8f0a91e9e4e9598694eb8b1fa0`; PD M32 order SHA `f6dd92c4f66a89efc4c121d24e39ddfd7d64f40cef4130fc2201961df9743d29`; M16 order SHA `52a97096f34a0e3869d736e507b02fef926b57ca9b886eedf1935926cad5e368`; M1 row SHA `ee538c7425f0a100c9c3a0084bc486538f874f5584d3ab66bb279ee601a51a43` |
| FFN3/p2 | mode0 M32; mode1 M32 and M16; mode2 M1 | 1 | Legacy M32 Golden SHA `6ccc88901a5d4afb8de36620fc48a6ba33b644c0532cda0392a3babd6a8888ce`; PD M32 order SHA `76649105c1f9631dd61cd57bad961b8ee26fb02b4c1736d4d32b225a75507dff`; M16 order SHA `d24b2ad3abdd7dd3514bf87fd61f0ab08a16f279842ca344768a76e3bb985e81`; M1 row SHA `862d7ccaee61826d75b080c2376c49472e28bb32252c1384008023c4dfa7e86d` |

Expected input hashes: p1 A `7a6034fa5fb4f3fdf197a23fff9330764efcaa7582feb28678ad8d7a44a9f558`, B `82f9dd274b298967f2bac24a44be2e8e792a11b43cf518ffec872bc75208f646`; p2 A `0bf74a4774196a8363057e8e89e73da4f7582cf82a2aa1ebf35b906b993c8a0c`, B `3666fad16d5093df478272dabbde67d0745824bea90d5e17b090327bc1c8b8e3`. Full archived Golden hash is `ccee74d3d9602aa19ad8ab93e8d9a5aae26aa00b1383a71a09da26738a6db487`.

For M16/M1, A is the first 16/1 rows of each fixed A; B and Za are unchanged. Expected values are computed from the same independent INT64 expression. M32/M16/M1 cover complete FFN3 and OUT projection, half rows, and decode-shaped row respectively; M1 is not represented as a captured autoregressive token.

## Required tests

1. **Mode0 and legacy numeric:** both OUT and FFN3 run `ENABLE_PD=0,DECODE_IMPL=0,cmd_mode=0` for M `{1,16,32}`. With `ENABLE_PD=1`, both implementations run mode0 at M32 for each real projection as a same-snapshot comparison. Every valid output coordinate and `keep/last/count` must match the independent oracle; expected output count is `M*ceil(N/2)`.
2. **Prefill and decode:** both `ENABLE_PD=1` implementations run mode1 M32 and M16 on both real projections. Mode2 M1 runs on both projections for shared OS and independent GEMV; compare all output values and edge metadata.
3. **Decode pacing match:** replay real FFN3 M1 in both decode implementations under identical deterministic pacing in addition to the no-stall case. Freeze input gate as `s_valid=1` when `(cycle % 13) < 9` (otherwise zero), and output gate as `m_ready=0` when `(cycle % 17) < 4` (otherwise one); use the same starting cycle 0. Keep data stable while blocked. Record cycles, all fire/stall counts, first/last output and done. This is a local-port stress case, not a model token trace or DDR estimate.
4. **V2 tails/random:** cover M `{1,2,16,17,32}`, N `{1,7,8,9,15,16,17,192}`, K `{1,7,8,9,640,2432}` with a representative Cartesian subset spanning all edge classes, plus fixed seed `0x5EED0001` random vectors/pacing. Include non-zero invalid tail bytes, Za `{0,255}`, A `{0,255}`, B `{-128,-1,0,127}`, positive/negative extrema and cancellation. Every item must be output once, in prescribed coordinate order, with specified keep/last and no invalid-column leakage.
5. **V3 protocol/recovery:** vary A/B valid gaps including split 64-bit halves, apply bounded output stalls at first/middle/last words, and assert all output payload/sidebands stay stable under stall. Check busy command rejection; command-field snapshot while active; ACK-gated mode changes; distinct consecutive Za; reset during A intake, B intake/compute, and stalled output; legal subsequent transaction. Invalid/disabled mode and dimensions plus early/missing `s_last` must produce one error terminal, no leaked result, and recover after ACK/reset as specified.
6. **V4 performance/implementation:** for matched fixtures and no-stall pacing record E0, first/last C fire, DONE, ACK and next E0; A/B/C fire counts and first/last edge, stalls, cycle count, effective MAC/cycle, GMAC/s at 100 MHz estimate, mode switch gap, output bytes, and per-variant tool/resource/timing evidence. Also report the paired FFN3 decode pacing case. No local simulation count is described as DDR/board performance.
7. **Legacy W0 regression:** run existing `scripts/verification/run_matrix_raw_loader.py` with `--sim xsim --private-c --mmio` (or equivalent wrapper) on this baseline snapshot; record command/log/result and unchanged source identity separately from local PD tests.

## Binding rule

Every result record binds spec hash, baseline commit, post-change snapshot hash, RTL/TB/runner SHA-256, fixture hashes, simulator/compiler version, exact command, and PRNG seed/pacing. Tests may begin only with the confirmed PD RTL hash. Any criterion revision gets a new version and reason. Evidence outputs are confined to `build/pd01/verify*` and `reports/P4-001/20261212-pd01-verify/`.
