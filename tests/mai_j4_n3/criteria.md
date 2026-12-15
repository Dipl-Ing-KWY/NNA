# N3 independent verification criteria (pre-execution)

## Snapshot and inputs

- N3 input is the detached worktree at base `6df0d1bd071f91e78c3b97c27b5f0234eefeca17`. Every N3 report must bind the actual HEAD and relevant source digests immediately before execution.
- J1.3+E1 schema is immutable at SHA-256 `6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e`.
- The current N2 baseline is `D:/Github_Project/NNA-J4-N2`, commit `514ffa3d3efc90121ead6d4def7b9abe111d1fcc`; N1 paired manifest SHA-256 is `4dd0eb1857c96a82d1fb2485815d2421cc4704ee2c98108a52b4c982bd3830c8`.
- N3 platform contract is expected at `reports/J4/20261215-board/platform-contract.json`, build ID `0x4a340301`, with `mai_n3_plane.hp0_queues` and `.hp2_queues` read-only 25-bit observations. Its final digest and exact fields must be recorded before N3 result review; absence/mismatch is HOLD.

## Independent numerical and protocol oracle

For each logical case, parse tight U8 A, signed S8 B, and little-endian S32 C independently. Recompute `sum_k((int(A)-Za)*int(B))` with Python unbounded integers, range-check signed INT32, and compare every output element byte-for-byte. Implementation checksums and `PASS` booleans are receipts only.

The legacy N2 comparison is one normal-only session with five logical cases and six physical generations: FFN3, OUT, M=17 ragged GEMM, M=1 GEMV, and M=1 K=2433 seam split exactly 2432+1. Recompute Bpanel-v1 packing (16 columns, zero tail), A 8-byte row padding, C 8-byte row padding, issue/retire counts, both HP byte counts, complete status identity, one op9/IRQ/ACK/handoff per generation, strict visibility→IRQ→ACK→end ordering, and final private INT64 seam reduction. Require no fallback. This validates only the simulated N2 path.

The N3 normal run must use the exact same frozen cases, descriptor semantics, outputs, and retirement/IRQ/ACK/handoff rules. Additionally check per job that HP0/HP2 queue observations are exposed as read-only 25-bit values, stable over the documented read/hold protocol, correspond to the N3 contract, and return to the original page/protocol path after the observation selection is released. Dynamic queue values must be independently derived from raw simulated transactions; do not infer them from expected constants or a runner summary. No N3 result is reviewable until its raw snapshot format and address/register mapping are supplied.

## Disposition and limits

Missing raw data, source drift, any byte mismatch, unexpected generation/ACK, incomplete retire/visibility evidence, queue-value mismatch, writable/aliased observation, or changed frozen schema is FAIL/HOLD. Report separate states for N2 legacy XSim, N3 normal XSim, small positive queue-page handshake/hold/revert test, and physical board evidence. XSim does not prove actual DDR/CPU visibility, GP0 bounds, production Linux ownership, physical clock, GIC, HP reset containment (#27), or board execution. No board, device, service, network or VM operation is in scope.
