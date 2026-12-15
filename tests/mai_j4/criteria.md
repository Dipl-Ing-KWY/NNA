# G0 independent verification criteria (Luna High)

Input snapshot: J3 r03/post commit `0e123bc340ee57b7cd3509a3cc8d45f20f333497`; frozen spec `docs/j4/G0_SPEC.md` SHA-256 `d3d8fa1f31792787db4d475ba6559a5651b8fd9e32d114e7ef86619add2bdd03`. This file is an independent verifier plan, not an implementation specification or acceptance.

## Independent expected behavior

- Compile the same integration testbench against the real `mai_j3_plane` / `mai_j3_platform` and `mai_j2_fenced_top` RTL with `G0_SYNC_GUARD=0` and `=1`. For guard off, expect legacy BUILD_ID `0x4a330003` and unchanged legacy pulse/accept behavior. For guard on, expect simulation-only BUILD_ID `0x4a340001`, and one-shot fail-closed rejection where the synchronized revocation is visible at the consumer edge. Any guard-on success pulse consumed after synchronized revocation is a failure.
- Corrected timing wording: prepare the raw GPIO revocation early enough that the second synchronizer stage updates on the edge that registers producer `fence_valid`/`vis_ack`, while stale `sample` still presents the valid commit. In the following cycle `platform_trip` must inhibit the real receiver; that receiver consumes the registered pulse at the next rising edge. This checks the same consumer boundary without pretending the raw pin can traverse two synchronizer stages after the producer pulse is already present.
- When a transfer is already in progress, change the stable synchronized O header authorization (`O[31:24]`) or T direction; expect no success side effect, no new AXI command, fail-closed sticky state until common reset. Restore authorization and wait: stale prepared payload / old pulse must not be retried.
- Before first data word is prepared, a transition from neutral to valid stable authorization is legal; no false trip.
- After prepared but before toggle/commit, revoke then restore; old word must not be accepted. A changed payload with no valid prepare/echo/toggle sequence must not commit.
- Any already-presented AXI VALID must remain stable until READY or be completed under existing contract; G0 guard must not retract a presented transaction. Check with actual receiver if a directed transaction is reachable without adding access to internal state.
- Reset clears candidate failure and producer pulse state; a fresh neutral observation and full fresh sequence are needed before new admission. Reset is common synchronous RTL reset only; no physical reset inference.
- Existing terminal/IRQ state is not overwritten by a rejected late pulse; error is not mistaken for success. Exercise only if reachable through user-visible interface in this bounded test.

## Test boundary and evidence rules

Use Icarus/vvp only; no Vivado, XSim, services, devices or board. Testbench drives only public pins/buses. No `force`, hierarchical reads/writes, or internal-state peeks. Keep raw stdout/stderr, exact command, tool versions, source digests and case outcomes under `build/j4-verify/<run-id>/`. Record G0 guard-off baseline observations separately from guard-on candidate results. An unexercised criterion is `NOT RUN`, never inferred from neighboring cases. RTL simulation cannot establish CDC MTBF, physical pin skew, board behavior, DDR visibility, PS queues, clock-stop handling or real timing.
