# MAI J2 fenced-top independent verification criteria

## Snapshot and scope

This is an independent simulation plan for `mai_j2_fenced_top` at the assigned NNA-J2-Guard snapshot. It uses the frozen MAI v2/J1.3+E1 generated vectors from `tests/mai_j2/prepare.py`; it is not evidence of platform DMA coherency or board operation. The existing DDR BFM remains the bus observer and byte-level oracle. This plan is written before modifying the fenced testbench.

## Pass/fail rules

1. **Fence admission:** after reset the wrapper is offline (`online=0`) and not fault-isolated (`isolated=0`); access is still locked until admission. `fence_valid` low must be sampled before a new rising edge. A fence is accepted only with nonzero epoch, both HP links up, `arm_proven=1`, no `platform_trip`, and all HP/GP0 channels idle. Once admitted, `online` remains set until reset; a later sticky `isolated=1` may coexist with `online=1` and takes precedence for access. `isolated` clears only on reset followed by a new fence. Mismatched/zero/repeated fence attempts do not online the wrapper.
2. **Offline protection:** MMIO reads/writes before online return `SLVERR`; no HP request, successful IRQ, or visibility request is allowed.
3. **Compute compatibility:** after a valid fence and the existing descriptor ARM protocol, all generated physical tiles from the prepared MAI J2 package execute through the original DDR BFM. Compare every output byte with the prepared INT32 golden, protect the prefix/suffix guards, require each expected HP0/HP2 byte and burst and each output AW/W/B retirement, and require no outstanding bus response when visibility is requested.
4. **Visibility evidence:** the testbench independently accounts for the complete successful memory transaction before permitting the visibility witness. It checks the request tag and holds a wrong-tag acknowledgement high; this must not complete. After observing acknowledgement low, a fresh correctly tagged rising edge is supplied. Only then may terminal success/IRQ become visible. An incomplete/failed physical transfer must never receive this witness or publish success.
5. **Terminal/retirement:** success terminal epoch/generation, success proof mask, issued==retired counters, byte counts, sticky terminal under stale ACK, matching ACK retirement, and READY re-entry must all match the prepared generation. Existing HP0, HP2, and output-response error injections must produce immutable tagged failure and no successful visibility handshake.
6. **Cross-K seam:** consume both generated seam fragments separately, retain the first fragment in TB-private signed 64-bit state, and compare the combined result against `seam_final.mem` (including the independently fixed columns 0/15/16). No intermediate fragment is treated as a final output. Separately replay the first fragment, model owner cancellation after its successful terminal retirement, explicitly discard only the private TB copy, and do not submit the tail or emit a logical result. This checks harness sequencing only; PL ACK is terminal retirement, not a UAPI DISCARD.
7. **Accounting:** print per-generation shape/op/tag, observed HP0/HP2 AR bursts and R beats, HP0 AW/W/B handshakes, retired bytes, wait/cycle counts, and fence/isolation state. A single explicit PASS marker is required; timeout, mismatch, missing marker, or unexpected extra marker is failure.

## Required directed matrix

Run all cases and physical tiles emitted by the frozen `prepare.py` package. At minimum the report must show M=1 GEMV, a non-aligned M=17 GEMM case, panel P2 and P1 coverage, and the two-fragment K seam. The full prepared package is preferred and is the acceptance target for the assigned TB. Each case must use a distinct monotonically increasing generation above the active fence floor.

## Faults and boundaries

The named standalone Icarus fault-boundary bench owned by another verifier covers cold/offline MMIO, invalid/stale fence, ARM loss, HP link loss, platform trip, GP0 bounded response, held VALID, reset/isolation and sticky-cause behavior. This XSim BFM additionally injects HP0 RRESP, HP2 RRESP and HP0 BRESP errors, including an HP2 response fault on the final seam fragment after an independent successful first-fragment retirement; it must leave C unchanged, keep visibility low, and produce the matching immutable failure terminal. A failure before memory visibility must stop publication; asynchronous reset/late IRQ containment remains a distinct fence-boundary check and is not inferred from successful vector traffic.

## Evidence classification

* XSim/DDR BFM: arithmetic, AXI protocol/byte coverage, error response propagation, tag/ACK sequencing and visibility gating under this model.
* Icarus boundary bench: fence and GP0/host-loss containment checks under that simulation model.
* Not covered here: physical PS GP0 upper bound, DDR/cache visibility, HP reset-domain isolation, board timing/frequency, real IRQ routing, synthesis/implementation or board behavior.

## Execution record template

The invoking runner must record snapshot commit, input/vector SHA-256, source SHA-256, exact command, tool/version, exit code, log path, terminal marker count, per-tile lines and result. Preserve complete simulator output in the selected `build/j2-verify/<name>` directory.
