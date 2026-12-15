# N3 independent verification

## Binding

- Verification worktree: `D:/Github_Project/NNA-J4-N3`, detached HEAD `6df0d1bd071f91e78c3b97c27b5f0234eefeca17`. The checkout has uncommitted N3 implementation files; the normal-run identity is bound by its `plane/inputs.json` source digests, including observer `548e8966…`, plane `e408a614…`, platform `bfe47b8b…`, and contract SHA-256 `b48d7b83e01b8fde89bce52484bea50e0e8e1f6135bad4859890d103a48b2e96`.
- Frozen MAI J1.3+E1 schema SHA-256 `6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e`. Candidate build ID `0x4a340301` remains `HOLD`, `deployable=false`, and not user-accepted.
- Canonical N2 baseline commit: `514ffa3d3efc90121ead6d4def7b9abe111d1fcc`; the shared source checkout used for reading canonical data is its descendant `6df0d1bd071f91e78c3b97c27b5f0234eefeca17`.

## Acceptance states

| Area | State | Evidence |
|---|---|---|
| Existing N2 single-session baseline (five logical jobs, six physical generations) | PASS, XSim only | `n2-base-independent.json`; raw data under `build/j2-verify/n3-n2-base/plane/` |
| N3 normal matrix plus observer query path | PASS, XSim only | `n3-normal03-independent-matrix-v2.json`, `n3-observer-independent.json`; raw inputs/result and XSim logs under `build/j2-verify/n3-normal03/` |
| Observer fixed-phase queue-page hold, nonzero values and recapture | PASS, focused XSim | `observer-hold03/result.json`, `observer-hold03/xsim.log` |
| Physical board, production Linux provider, real DDR visibility/AFI queues, GP0 bounded response, physical clock, GIC, HP2 reset containment (#27) | NOT RUN / NOT PROVEN | Out of scope; no hardware interaction |

The independent INT64 oracle checked all 12,611 elements across FFN3 (32×640×192), OUT (32×2432×192), M17 (17×33×17), GEMV (1×9×17), and the K=2433 seam split 2432+1. The checker independently rebuilt padded A/B/C images, compared each physical tile output, reduced the seam privately, checked dual-HP retirement/byte accounting, matched six generations and ACKs, confirmed six handoffs, and found zero CPU fallback.

The N3 run contains 3,227 wire operations and 19 observer snapshots / 1,843 page reads. Each snapshot was independently decoded as 24 little-endian 32-bit words. The checker validated build/magic, serial, nonce/index/stage echoes, 96-byte held-page contents, phase flags, epoch/generation, C span, AXI counts against XSim monitor traces, IRQ rise count and the return to normal traffic. Normal-path queue words were all zero, so that run did not demonstrate dynamic nonzero queue values.

The focused page test held fixed READY+DDRCLOSED status while capturing `(HP0,HP2)=(0x1234567,0x056789a)`, mutated live inputs throughout the 96-byte read, recaptured `(0x1abcde,0x765432)`, and confirmed the page remained stable for repeated reads. It also checked the new snapshot sequence and zero for out-of-range byte 96. This is a direct observer-module test; platform GPIO framing is covered by the normal joint run.

## Reproduction commands

Run from `D:/Github_Project/NNA-J4-N3`. Before each command set `TMP` and `TEMP` to `D:/Github_Project/NNA-J4-N3/build/n3-temp`.

```powershell
D:/Python/python.exe -I -B tests/mai_j4_n3/review_normal.py --run-root D:/Github_Project/NNA-J4-N3/build/j2-verify/n3-n2-base --output D:/Github_Project/NNA-J4-N3/build/n3-verify/n2-base-independent.json
D:/Python/python.exe -I -B tests/mai_j4_n3/review_normal.py --run-root D:/Github_Project/NNA-J4-N3/build/j2-verify/n3-normal03 --output D:/Github_Project/NNA-J4-N3/build/n3-verify/n3-normal03-independent-matrix-v2.json
D:/Python/python.exe -I -B tests/mai_j4_n3/review_n3_observer.py --run-root D:/Github_Project/NNA-J4-N3/build/j2-verify/n3-normal03
D:/Python/python.exe -I -B tests/mai_j4_n3/run_observer_hold.py --run observer-hold03
```

Raw N3 run identities: `inputs.json` SHA-256 `898d31a640d2ff9243314dce6401f48db041767c2ca63af164e4f07a60e7f5c7`; `result.json` SHA-256 `a4b6ae59d5216a17a8724dec9d14571fc55220ba0f4950dd2b30009013bd3448`; `plane/wire.log` SHA-256 `11f660eb7947a19d1ad55c00ea258d0e0cdca1900655b472021a9ac41b801958`; `plane/xsim-console.log` SHA-256 `c3267e31560bfc9966faaf973541542f7703c783a7a7e98a09b37eda4596fb5c`.

An initial hold-test elaboration failed because the testbench declared a timescale while the RTL did not. The failure is retained in `observer-hold01/xelab.log`; the rerun set explicit XSim `--timescale 1ns/1ps --override_timeunit --override_timeprecision` and passed in `observer-hold03`. No implementation file was modified for this testbench correction.
