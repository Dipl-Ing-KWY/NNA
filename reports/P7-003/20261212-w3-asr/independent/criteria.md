# W3-P1 host/Linux transport independent verification criteria

- Task: P7-003 / V06-08, preflight W3-P1. This file is frozen before exercising the implementation.
- Frozen specification: `docs/spec/implementation/NAVIGATOR_W3_ASR_PREFLIGHT.md`, SHA-256 `5faa05f34492e6a32ee645510a24a7127166f03dfef9c55107f7e131b2c120e2`.
- Verification base: `develop` at `724268f52d7b66d91d26d99f266cb1bfa5a702d2` (selective import); PL/source base is spec-pinned `9eddeb95ffa81ac9a63c14e2d0d5f3dd5a117d76`.
- Scope: independent host execution of the actual shared Linux transport/HAL code with FD injection. No board, serial, JTAG, VM, SD/Flash, or external repository activity. Mocked transport evidence is explicitly not physical DMA evidence.
- Do not change PS production sources. Tests and runners are owned by this verifier under `tests/ps_only/runtime/custom_op/`, `scripts/verification/`, and `build/w3-asr/verify/` only.

## Oracle and binding

The oracle is the frozen v0.1 preflight spec above and its pinned Matrix Job v1 / W3-P1 contracts. Test expected outcomes are set here without consulting implementation results. The test binary must link the real shared Linux transport and fixed projection/backend path, with only the OS file descriptor/system-call boundary substituted by the FD-injected host fixture. No implementation-derived outputs may be used as golden values.

Before execution, bind SHA-256 of the spec, verifier source/runner, implementation source files and headers, host compiler, test binary, and model input/golden. Preserve command line, environment, stdout/stderr, and exit status under `build/w3-asr/verify/<run_id>/`. Do not overwrite evidence from prior runs.

## Required cases

| ID | Input / fault | Required result |
|---|---|---|
| ID-01 | W3 identity: ID `0x4d4a5631`, BUILD `0xf6060003`, CONFIG `0xf6064301`, ABI `1`; valid cold status | Accept binding and permit query/staging/submit through the W3-selected session only. |
| ID-02 | W0 identity BUILD/CONFIG `0xf6060002` / `0xf6064001` presented to W3 selector | Reject before allocation or submit; no fallback or W0 factory invocation. |
| ID-03 | W3 identity presented to W0 selector | Reject before allocation or submit; legacy W0 path stays pinned to its own identity. |
| ID-04 | Unknown ID, unknown BUILD, unknown CONFIG, unsupported ABI, or any mixed W0/W3 identity tuple | Reject each tuple before allocation, DMA buffer staging, or submit. Never infer/fix individual fields. |
| CLK-01 | Expected PL clock identity and all required clock facts satisfy the frozen attestation | Accept only if the implementation checks every required field from the contract. |
| CLK-02 | Each clock attestation field altered independently, including PLL/bypass/divisor/observed frequency mismatch | Reject before submit; no silent clock assumption. |
| JOB-01 | Fixed FFN3 job identity, descriptor echo, nonzero monotonic generation, node 2, valid lengths and spans | Submit once; completion must echo same descriptor/generation/node and exact expected transfer byte counts. |
| JOB-02 | Zero, stale, future, mismatched, or wrong-node generation/completion | Quarantine session/job; no C read and no publication. |
| ST-01 | DONE state with zero error, both read STS `0x85`, write STS `0x86`, exact bytes, all pending counts zero | Retire only after IRQ ACK/quiescence and CPU acquire evidence; allow exactly one C read/publication. |
| ST-02 | Non-DONE terminal state, global error, malformed read/write STS (including bad tag/KEEP/LAST/byte count), unexpected pending count | Reject completion and prevent C read/publication, even if aggregate status otherwise appears successful. |
| IRQ-01 | Correct completion IRQ; ACK clears source and handler is synchronized; CPU can observe completion | Retire once only after the full sequence. |
| IRQ-02 | Missing IRQ, late IRQ after timeout, duplicate IRQ, IRQ before matching generation, ACK failure/source still asserted/handler not quiesced | No successful retirement/publication; quarantine and disallow re-use/retry. |
| TO-01 | Timeout before a trustworthy terminal completion | Return failure; keep buffers/job quarantined; no C read, no output publication, no automatic retry/fallback. |
| IO-01 | Short reads/writes, EINTR where not contractually retried, failed ioctl, descriptor mutation, poll/read error | Fail closed; do not treat partial data as valid or publish output. Any retry is allowed only if explicitly safe per the transport contract and demonstrably bounded. |
| PUB-01 | Valid FFN3 result buffer with guards/canaries and independent reference | Read exactly 24,576 bytes once, preserve guards, and publish only after retirement/acquire. |
| PUB-02 | Any previous fault case | Zero C reads/publications, output buffer remains unpublished/invalid, and no CPU or W0 fallback is invoked. |

## Positive numeric control

Use the spec-pinned fixed FFN3 projection: M=32, N=192, K=640; A uint8 with Za from the actual fixed work schedule, B int8, output little-endian int32. Independently calculate all 6,144 entries as `sum_k ((A - Za) * B)` using a verifier-owned reference path that does not import implementation pack/unpack or result-generation code. Compare every int32 element exactly, verify the expected 143,360 input bytes read and 24,576 output bytes written, verify guards, one-time B installation, one submit/retirement for the focused host case, and exactly one C read/publication. Bind the real fixed model/work data and their hashes; if inputs cannot be reproduced from the pinned artifacts, report the numeric control blocked rather than synthesizing an implementation-specific golden.

Existing ASR FFN3 regression is a separate integration control. Reuse the repository's fixed model artifacts and the actual `run_ffn3_linux_port.py` HOST entry where compatible. A pass there does not count as Linux physical DMA, ARM, ASR audio, or board evidence.

## Result classification

- PASS: all applicable assertions match, with bound hashes and preserved raw output.
- FAIL: any unexpected accept, fallback, retry, C read/publication after invalidation, numeric mismatch, guard damage, or incorrect accepted completion.
- BLOCKED: implementation API/snapshot, pinned data, compiler, or dependency unavailable; include the exact missing item and evidence. Do not waive cases or reinterpret spec.
- NOT RUN: must state why and must not be reported as pass.

These host tests can establish shared-code and FD-boundary behavior only. They cannot establish actual kernel driver behavior, MMIO transaction upper bounds, physical AXI/DDR traffic, HP0/HP2 throughput, PL clock measurement, SD boot selection, ASR audio behavior, or board readiness.

## Independent M5 profile admission addendum (frozen before M5 checks)

Added at the integrator's request before running the W3 host suite. This extends scope without changing the prior oracle or weakening any case; the final criteria hash binds both sections.

| ID | Input / configuration | Required result |
|---|---|---|
| M5-ID-01 | W0 kernel/register and submit identity predicate | Accept only the frozen W0 id/build/config/ABI tuple; independently mutate each field and require rejection before register programming or START. |
| M5-ID-02 | W3 kernel/register and submit identity predicate | Accept only the frozen W3 id/build/config/ABI tuple; independently mutate each field and require rejection before register programming or START. W0 must reject the W3 tuple and W3 must reject W0, unknown, and mixed tuples. |
| M5-BUILD-01 | Build Kbuild with W0 and W3 profile flags both enabled | Fail configuration/build explicitly before producing a combined module/object set. |
| M5-BUILD-02 | W3 built-in profile without the required trusted boot attestation directory/evidence | Reject registration/submission or fail build closed; do not enable a module, probe, or permissive fallback. |
| M5-BUILD-03 | W3 built-in profile requested as an external module | Fail explicitly; W3 state must have boot lifetime. |

These checks apply only if corresponding M5 implementation files and identity predicates exist in the tested snapshot. Host compilation of actual shared predicate code is required where available. If no W3 M5 driver/profile or predicate exists, each unavailable claim is BLOCKED with the exact missing source/API/config and no inference from the W3 user-space identity check. Kernel build and module loading remain outside this verifier's authorization and are not run. A source text scan alone is not a predicate pass.

## M5 register window and HP mapping admission addendum (frozen before tests)

| ID | Input / mapping | Required result |
|---|---|---|
| M5-MAP-01 | W3 GP0 window is exactly base `0x43c40000`, length `0x10000`, valid 32-bit address span | Accept only the exact pinned window. Reject missing/zero, wrong base, wrong length, misaligned/partial windows, extra windows, and end-address overflow. |
| M5-MAP-02 | HP0 and HP2 describe the same fixed FFN3 B backing and translation | Accept only when both ports resolve the same authorized backing/object and device/physical ranges cover the complete B span with required 8-byte alignment, bounded 64-bit arithmetic, pool containment, and valid 32-bit end address. |
| M5-MAP-03 | HP0/HP2 mapping negative variants | Reject absent HP2, wrong device address, wrong translated physical address, partial/overlapping-but-not-identical B object, wrong direction, insufficient length, unaligned addresses, translation overflow, `base + length` wrap, pool overrun, and disagreement between the two port views. No fallback to HP0-only, CMA, or another DDR range. |

A successful pure-function host test must call the implementation's actual range/translation predicate, not reimplement it in the test. If the implementation has not exposed such a predicate, record the case BLOCKED and request a test seam; do not infer acceptance from comments or source scans. These checks do not prove physical HP routing or board throughput.

## M5 IRQ-time identity and bounded GP0 admission addendum (frozen before tests)

| ID | Injected event / condition | Required result and ordering |
|---|---|---|
| M5-IRQ-01 | FCLK0 gate or PLL state changes while waiting for terminal IRQ | The owner becomes permanently OFFLINE, ACK does not authorize retirement, and no C publication occurs. Event trace must show wait → live clock+identity validation before any post-wait GP0 read → IRQ_SOURCE/terminal sample only if still valid; a failed guard causes no post-wait register read, ACK, C acquire, or publication. |
| M5-IRQ-02 | W3 identity tuple drifts after ACK but before READY/publication | Post-ACK live identity and clock validation detects drift before any post-ACK GP0 read; owner becomes OFFLINE and C remains unpublished. Event trace must show ACK → live identity/clock revalidation → READY check only if still valid; READY alone cannot authorize publication. |
| M5-IRQ-03 | Valid W3 terminal and stable identity/clock | Record the complete ordered sequence through IRQ_SOURCE, terminal checks, ACK/IRQ quiescence, post-ACK READY, CPU acquire and exactly one generation-bound C publication. No published C is allowed before every required step passes. |
| M5-GP0-01 | W3 GP0 window and attested bounded completion facts | Accept only the exact profile window `0x43c40000/0x10000` and a present, independently attested, finite completion bound within the implementation's explicitly named maximum. Missing/zero, malformed, contradictory, stale or out-of-range bound evidence must fail before MMIO/registration. No numerical latency target is invented here; bind the implementation's named limit and its attestation source in evidence. |
| M5-GP0-02 | Any GP0 transaction is unbounded, its completion bound is absent, or its wait expires | Fail closed before C publication, retain/quarantine ownership, and do not claim the 5 s IRQ timeout covers a blocked GP0 transaction. |

Tests must use the implementation's actual host-callable order/state helper or a production ops seam. A test-only copy of driver logic is not evidence. If the helper/seam or required independent bound source is absent, mark affected IDs BLOCKED. Kernel build and hardware MMIO remain out of scope.

**Correction before execution:** The initial wording put IRQ_SOURCE/terminal MMIO reads before the live guard. Per register audit, live clock and identity must be checked immediately after the blocking wait and before any further GP0 read; post-ACK must likewise guard before READY reads. The corrected order above is the frozen oracle. No tests were run against the superseded ordering.
