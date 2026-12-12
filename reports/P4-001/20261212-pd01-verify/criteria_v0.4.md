# P4-001 / PD-01 independent verification criteria v0.4

Status: frozen before the next DUT run. This supersedes `criteria_v0.3.md` by making Sol High's protocol/recovery directed checks explicit and refining the adversarial signed-byte vector. Prior versions remain immutable history.

## Snapshot, authorities, and oracle

- Code baseline `4759826ce45eed69122ed3d3dec9eb1292aab926`; frozen behavior spec `docs/spec/implementation/M8_PREFILL_DECODE_V01.md`, SHA-256 `bfc6f6a4caa739d16a559f43fb9c55924a0eb3dea78cb703aa6f792d71640d39`, commit `8f3cd913a60c449793d0167c8a8b8286977e2303`.
- Input fixtures are the P7-001 p1/OUT and p2/FFN3 A, B, Za and historical Golden with hashes recorded in v0.3 and `build/pd01/verify/reference.json`.
- Oracle `numpy-int64-m8-pd01-v0.2` is independent of RTL: `INT64 sum_k((uint8(A)-Za)*int8(B))`, checked against signed INT32, with separate old Golden `[M tile][N panel][row][column]` and DUT `[N panel][M tile][row][column]` serializers. Both full real M32 matrices match the archived Golden by coordinate and bytes.
- Versioned inputs/results bind spec, source, TB, runner, simulator, fixture, seed and pacing hashes. A run whose sources change from precompile to postrun is diagnostic only and is `INVALID`, even if the simulator prints all cases passed.

## Numeric and workload coverage

Required real projection samples for both OUT `(M,N,K)=(32,192,2432), Za=114` and FFN3 `(32,192,640), Za=1`:

- Generic default mode0 with M `{1,16,32}`; `ENABLE_PD=1` configurations with mode0 M32.
- Both optimized configurations with mode1 M `{16,32}` and mode2 M1.
- Both decode implementations replay real FFN3 M1 with no stalls and the same deterministic paced input/output schedule: `s_valid` on when `(case_cycle % 13)<9`; `m_ready` on when `(case_cycle % 17)>=4`; case_cycle starts at 0. Keep payload/sidebands stable while blocked.
- Exact every-value compare, result order/keep/last, A/B/C fire counts. No saturation or requantization: signed INT32 accumulation.

Adversarial GEMV adds M1/N17/K2432, Za=255, A=0, columns with constant B values −128, +127, −1 and 0, plus columns with exact two-half cancellation (−1/+1 and +127/−127). Generate B using a wider signed type before narrowing to int8, avoiding `-(-128)` wraparound. Include random seed `0x5EED0001` and M/N/K boundary set from spec §6, non-zero invalid A/B tail bytes, and arbitrary fixed-seed input/output gaps.

## Protocol and recovery checks

- Check first A fire at E0+1 in no-stall runs; busy-command rejection has a separate marked case and its extra beat is excluded from perf comparison. Inputs remain stable on backpressure; outputs hold all 73 bits across stalls.
- `cmd_ready` is low while busy and in success/error terminal; terminal `done/error` is sticky, mutually exclusive, and `irq=done||error`. A single ACK on a later sampled edge returns idle; ACK before terminal has no effect; the next job may change mode and Za.
- Inject invalid mode/dimensions, early `s_last`, and missing final `s_last`. Specifically test GEMV M1/N1/K1 with the final high B half missing `s_last`, ACK its error, then retry with a valid transaction. Also test shared OS missing `s_last`, ACK, and a valid retry. Any returned coordinates before an error are discarded by the harness; there must be no post-error output leakage.
- Reset from success terminal and error terminal: on sampled reset, clear busy/done/error/IRQ/output-valid, hold no handshakes, then return to IDLE and accept the next job. Also interrupt A intake, GEMV B after its first half, and a result held by output backpressure; after release, run a clean new job.
- Reset tests observe local DUT signals only and do not claim external DMA/DDR stop safety.

## V4 metrics and limits

For each exact RTL configuration and shape, collect E0, first/last C fire, DONE/ERROR, ACK, next E0, A/B/C fires, A and B input stalls, output stalls, cycle totals, `M*N*K / cycles`, and 100 MHz estimated GMAC/s. Capture `xvlog`, `xelab`, and `xsim` logs plus complete input/expected streams. Reports distinguish local compute results from analytical DDR traffic and board-level performance.

## Legacy W0 result boundary

The legacy M32 OUT/FFN3 `run_matrix_raw_loader.py --sim xsim --private-c --mmio` regression is separate: it covers W0 transport/MMIO/private-C and does not replace PD mode0 M1/M16/M32 comparisons. No board, PS, VM, image, device, DDR, IRQ, or deployment behavior is inferred from host RTL.
