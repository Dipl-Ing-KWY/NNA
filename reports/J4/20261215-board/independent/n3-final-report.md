# N3 independent verification — final candidate snapshot

Date: 2026-12-15 (Europe/Berlin)

## Bound inputs

- NNA worktree base: `6df0d1bd071f91e78c3b97c27b5f0234eefeca17` (detached; working tree has parallel N3 changes, not committed by verifier).
- Frozen MAI v2 J1.3+E1 schema: `6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e`.
- Final observer peer C source: `328939de6e8c175fe6259984e91e0adcc944035dce3d4c4f73d264616b7021c0`; headers `280ba274209c46e1c3844d9da5a1158aba080278cabd5340366d93f7de1e8fce` and `81174ec7da6c936e17a163d2d803d09e2983a844c2213153103b5d5f145cb004`. `frames06` and `edge04` local copies match the check receipts. The `frames05`→`frames06` C diff is limited to upfront null callback / output-flags checks in `bee3_legacy_arm` and `bee3_legacy_op9`.
- Hardware pair manifest `reports/J4/20261215-board/hardware.json`: SHA-256 `e77ad017bd9c029008dc0d138aa3bb0f68fadc48072927b3b4bc5a3f1033dd55`.

## Independent results

- `frames06`: raw host format replay 126/126; reader 38/38; logs match receipt hashes. No external grants, physical DDR, Linux/GIC/cache, or hardware execution.
- `edge04`: normal GPIO transition replay 84/84 with the unmodified final peer (`review_only=false`). Captured op8/op9 phase changes include op8 `00310000 → 80300000 → c0310000` and op9 `d0330000 → 50320000 → 40330000 → 48330000`; final adapter waits through these normal intermediate states. Earlier peer `74297233…` rejected ordinary intermediate states (49/84); the review-only proposed edge adaptation passed 84/84. The final Bee source passed 84/84 and also adds upfront callback validation.
- `n3-normal06`: independent Python unbounded-INT64 oracle and raw transaction checks passed for all five frozen cases and 6 physical generations: FFN3 (32×640×192), OUT (32×2432×192), ragged M=17, GEMV M=1, and K=2433 split 2432+1. All 12,611 INT32 values matched; six matching ACKs, no fallback, one shared epoch/generation sequence. Raw normal trace independently has 7,312 requests, 4,085 direct GPIO reads (TX code 12), 19 observer snapshots, and 14 per-edge groups × 12 samples. This is XSim only.
- Hardware package pair integrity: final bit SHA-256 `23b50a304f5cd9cda123835861116c7b81b42b001cf5f6a6e49e8d25c14f68cb`; XSA SHA-256 `9c43f833df09479e5e5335d68fba99220a40f73fef2fd2ddad6e006b740815e6`. The final bit equals the routed export; the XSA ZIP contains that same bit and its `j3_ps.hwh` matches the bound HWH digest. The pre-refinement/root bit SHA is `989c2ad01d6d79f98e639b6c7a26399bab69b05f581f111ccf2974660cfe842e`, so it is distinct from the final routed bit. Vivado log and RTL both bind guard `G0_SYNC_GUARD=1`, `STAGED_W0=1`, build ID `0x4a340301` (decimal `1244922625`).
- Eight PS AFI queue outputs are present in XSA HWH at their expected widths and named nets: HP0/HP2 each RACOUNT 3, RCOUNT 8, WACOUNT 6, WCOUNT 8 bits. Top RTL connects those eight PS outputs into the two 25-bit concatenations; named buses enter the N3 plane/platform and read-only observer. This is source/HWH connectivity evidence; this review did not independently trace every queue net through the routed DCP.
- Routed timing receipt: WNS +0.193 ns, WHS +0.036 ns at the configured 100 MHz design target. Utilization: 17,486/53,200 LUTs; 12,811/106,400 registers; 64/140 BRAM tiles; 196/220 DSPs. DRC warning counts remain DPIP-1=6, DPOP-1=2, DPOP-2=195. This does not establish physical clock frequency.

## Disposition and limits

**HOLD.** The offline artifacts and simulations bind and pass their scoped checks, but the manifest remains `authorized=false`, `deployable=false`, and `board_tested=false`. No board was accessed. Still unproven: physical GP0 request/response bounds; real DDR write retirement and CPU point-of-coherency visibility; GIC/cache lifecycle; HP2 reset containment (#27); physical clock measurement; Linux/boot pairing; and routed-DCP queue-pin endpoint tracing. No result here is evidence of board execution.

## Reproduction

Run from `D:\Github_Project\NNA-J4-N3` with `TMP` and `TEMP` pointed at `build\n3-temp`:

```powershell
python tests/mai_j4_n3/independent_n3_final_audit.py --frames frames06 --edges edge04 --normal n3-normal06 --out build/n3-verify/n3-final-hardware-independent.json
python tests/mai_j4_n3/review_normal.py --run-root build/j2-verify/n3-normal06 --output build/n3-verify/n3-normal06-independent-matrix.json
```

Evidence hashes:

- Checker: `8333E033B8819492E049726BA0B9966E98E0C2FE3FCAE37B49EEE9330B2D0559`
- Final pair/edge/frame summary JSON: `DCDDACD26F29A6A91EA7743A5982C6F3B0CBA80C432836EEB33D4B2359564F25`
- Independent INT64 matrix JSON: `040D1E8048C0855C0EF0D690AF225CE8855ECC999D1F38352E86846CE0CE0C3D`
- `n3-normal06/result.json`: `898FE000B94EA5FF315120A26E717E02066B5E7C6E224B109377658DAF8F680F`
- `n3-normal06/plane/wire.log`: `D2BABEAD3A6F4CCDB1CD509D6C1236E81023FECEAA22AA305DD55BF3F5DFC3EA`
- `n3-normal06/plane/xsim-console.log`: `E9F48646D9BEC48ECAD4680E4EA880F7A15D63F714614DA5E691D4C16E97D2B4`
