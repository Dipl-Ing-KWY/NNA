# N1 independent verification criteria

Input checkout must be detached at `874fde9ce660b23e0d4c4a342b2052b0a1e986ff`. N1 is a normal-build mode, distinct from both G0 simulation-only ID `0x4a340001` and J3 r03 ID `0x4a330003`. This verifier establishes source/constant binding before consuming the main agent's later simulator and Vivado records.

Bound N1 input spec: `docs/j4/N1_SPEC.md` SHA-256 `55b9074cd311ebab1407eade75706afc2b2e7659b339c4d789ae70ef055cd66a`. Interface candidate: `reports/J4/20261215-normal/interface.json` SHA-256 `5284cd4c024fd9c99f103a8c9b9fbc1afa618d6aac6f6f116f69750b83aadfad`.

## Independent expected behavior

- The board top `navigator_mai_j3` must instantiate the plane with `.NORMAL_N1(1'b1)` directly, not via a selectable build option. N1 must force `G0_SYNC_GUARD=1` into the platform.
- The plane defaults remain `G0_SYNC_GUARD=0` and `NORMAL_N1=0` for legacy/diagnostic elaborations. Its ID selection must be: N1 `0x4a340101`; G0 `0x4a340001`; legacy r03 `0x4a330003`. ID selects identity only; it is not acceptance, allowlisting, or deployability.
- No schema, E1, MAI register, GPIO, IRQ, bus, build input, or timing relaxation is allowed in this N1 source check. The frozen J1.3+E1 bytes and G0 spec hash must match their recorded digests.
- The unchanged BD must retain FCLK0 100 MHz and the build Tcl must retain the 10 ns clock constraint. This source check cannot prove the generated clock, routed WNS/WHS, physical timing, or board frequency.
- The interface record must remain `deployable=false`, production allowlist empty, device disabled, no DMA pool, no bit/XSA/hash populated, candidate ID N1, and retain the G0/r03 IDs as distinct identifiers.
- Later normal worker evidence must come from the same N1 top/source snapshot. For FFN3 and OUT separately, verify pinned workload hashes, independent INT32 elementwise results, all 234 bound source/golden inputs (or the main runner's exact declared count), dual HP byte/cycle accounting, complete DMA retirement, visibility witness, terminal T, IRQ and ACK order. Any source/hash mismatch, stale IRQ, missing proof, or unsupported resource/timing/DCR evidence is HOLD.
- The r03 XSA/bit (`0x4a330003`) and G0 artifacts (`0x4a340001`) cannot substitute for N1. N1 bit and XSA must be from the same newly built snapshot; bit embedded in XSA must match. No N1 hardware or deployment is authorized by this verification.

## Scope and evidence

Run the local source binding checker first. After the main agent provides completed artifacts, independently inspect its two normal worker run directories and physical package without launching Vivado, services, hardware, JTAG, VM, or network. Record exact paths, SHA-256 values, raw logs, commands and per-check status in `build/n1-verify/`. Never infer runtime results from constants or source text. This verifier is not final acceptance.
