# P4-001 / PD-01 independent verification criteria v0.5

Status: frozen before the final snapshot runs. This supersedes `criteria_v0.4.md` by adding matched paced mode0 FFN3 M1/M16 cases, immediate OS sticky-fault ACK, and the precise mid-GEMV framing fault requested by the integration reviewer. Earlier versions remain history.

## Snapshot and oracle

- Code baseline `4759826ce45eed69122ed3d3dec9eb1292aab926`; frozen behavior spec `docs/spec/implementation/M8_PREFILL_DECODE_V01.md`, SHA-256 `bfc6f6a4caa739d16a559f43fb9c55924a0eb3dea78cb703aa6f792d71640d39`, commit `8f3cd913a60c449793d0167c8a8b8286977e2303`.
- Final RTL target is set by the run manifest, not by this criteria file; each invocation records exact top/GEMV/TB/runner SHA before compilation and verifies post-run identity. Any source change invalidates that run.
- Independent oracle is NumPy INT64 `sum_k((uint8(A)-Za)*int8(B))`, checked for exact signed INT32. Full OUT/FFN3 M32 results match archived Golden in legacy `[M tile][N panel][row][column]`; a second serializer emits the new `[N panel][M tile][row][column]` order.

## Numeric and workload coverage

- OUT `(32,192,2432), Za=114`; FFN3 `(32,192,640), Za=1`.
- Generic default mode0 both projections M `{1,16,32}`; all three static configs mode0 M32 both projections.
- All configs run real FFN3 mode0 M1 and M16 with deterministic pacing, and optimized configs run both real projections mode1 M16/M32 and mode2 M1.
- Shared OS and GEMV each run real FFN3 mode2 M1 no-stall and paced identically. For every paced case, relative case cycle starts at 0, `s_valid=1` when `(cycle%13)<9`, `m_ready=1` when `(cycle%17)>=4`; source payload stays stable until handshake.
- Compare full data, keep, last, output beat count and input beat count. No saturation or requantization; signed INT32 accumulator contract.
- Synthetic mode2 M1/N17/K2432, Za=255 uses A=0, B columns constant −128/+127/−1/0 plus exact −1/+1 and +127/−127 cancellation columns, formed in int16 before narrowing to int8. Tail invalid bytes use nonzero sentinels. Seeded random boundaries cover M `{1,2,16,17,32}`, N `{1,7,8,9,15,16,17,192}`, K `{1,7,8,9,640,2432}` and both Za extremes.

## Protocol and recovery

- First A at E0+1 without a probe; busy command rejection is a separate case. ACK coincident with first A while busy must be ignored. Terminal ready is low; success/error are mutually exclusive and IRQ equals their OR.
- On a forced local `compute_fault`, require sticky ERROR/IRQ, then assert ACK on the first rising edge on which ERROR is already visible. ACK must clear error/IRQ and return IDLE.
- Malformed `s_last`: GEMV M1/N1/K1 misses final high-half marker; plus M1/N1/K2 receives k0 low+high, then receives k1 low with `s_last=1`. Shared OS uses the same k0/k1 sequence. Each must terminate once with ERROR, consume no post-error input/output, accept ACK, and pass a correct successor transaction.
- Reset success/error terminal, first A intake, GEMV B after first half, and a valid output blocked by `m_ready=0`. Before the first sampled reset edge, observe IRQ and handshake state; after reset is sampled all local notifications/output-valid clear, and after release a new transaction succeeds. This says nothing about external DMA stop safety.
- Core cases vary mode across ACKs. Record ACK edge, next E0, ACK-to-E0 interval, previous/current mode and mode-switch flag. Reset and fault cases have explicit phase counts.

## Evidence and limits

Record for each shape/mode/config: E0, first/last C, DONE/ERROR, ACK, next E0, A/B/C fires, A/B/output stalls, cycle totals, MAC/cycle and 100 MHz estimated GMAC/s. Preserve full `xvlog`, `xelab`, `xsim` logs and input/expected stream files. Keep local M8 cycles, analytical DDR traffic and board results separate; no board/PS/VM/image/DMA/deployment status is inferred here.
