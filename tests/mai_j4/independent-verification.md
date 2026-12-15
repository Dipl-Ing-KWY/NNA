# J4 G0 independent Icarus verification

Status: directed offline verification completed for the locked RTL candidate. This is evidence for the G0 RTL guards only; it is not J4 gate acceptance or a hardware release.

## Bound inputs

- Baseline checkout: detached `0e123bc340ee57b7cd3509a3cc8d45f20f333497`.
- Frozen spec: `docs/j4/G0_SPEC.md`, SHA-256 `d3d8fa1f31792787db4d475ba6559a5651b8fd9e32d114e7ef86619add2bdd03`.
- Platform RTL candidate: `mai_j3_platform.sv` SHA-256 `7dc0f5a50803967f3acc402f955f78fecbeaad2d49b5763acb9b654edd1ef7ce`.
- Plane RTL candidate: `mai_j3_plane.sv` SHA-256 `013bc31c9267f56d0fca640bcc84a3dacfe1d797192eee77269dc17875d8f003`.
- Icarus/vvp 12.0 devel. All stimulus uses public GPIO, AXI-Lite, and AXI signals. No `force`, hierarchical state reads, Vivado, XSim, hardware, service, or network access.

## Independent expected behavior and result

Both comparisons compile the same testbench against the real `mai_j3_plane`, which instantiates `mai_j3_platform` and the real `mai_j2_fenced_top`. Guard off uses BUILD_ID `0x4a330003`; guard on uses simulation-only `0x4a340001`.

| Check | Guard off | Guard on |
|---|---|---|
| op8 commit with O authorization removed before the producer edge, so `sync` observes revoke with the registered `fence_valid`; real receiver consumes next edge | Receiver admits (`online=1`), then isolates | Receiver rejects (`online=0`, isolated) |
| Same op8 edge timing with invalid GPIO T direction | Receiver admits, then isolates | Receiver rejects and isolates |
| First word prepared, then header/T authorization withdrawn and restored before commit | After a stable restored window, public echo shows it can prepare again; same payload then advances `seen`. This is recorded as r03 restaging behavior, not called a stale replay defect. | Sticky failure, no `seen` advance, no fence admission |
| Fresh common reset and legal complete op8 sequence after failure | Admission succeeds | Admission succeeds |
| Completed M=1 GEMV followed by op9 header revoke at producer/consumer boundary; same stimulus | Receiver accepts visibility, success T/IRQ/proof appear; subsequent revoke does not overwrite that accepted T/IRQ | Receiver isolates, drops `vis_req`, leaves `T_VALID=0` and IRQ low; restoring authorization does not retry or publish |
| Same op9 stimulus with invalid GPIO T direction | Same successful terminal, later isolation | Same fail-closed pending/unpublished result |
| Public HP0 read ARVALID presented while READY is held low, then header/T revoke | VALID and payload remain stable | VALID and payload remain stable; guarded build isolates |

The op9 candidate stops with a pending, unpublished operation (`T_VALID=0`, no IRQ). I did not treat isolation, idle, or that status as DMA retirement or safe buffer release. The output bytes had been written by the test BFM before the visibility request; no software publication is implied.

## Commands and raw evidence

From `D:/Github_Project/NNA-J4-G0`:

```powershell
python -B tests/mai_j4/run_g0_consumer.py
python -B tests/mai_j4/run_g0_op9.py
```

`run_g0_consumer.py` final paired run is `build/j4-verify/g0-consumer/run-20261215T002125Z/`; manifest SHA-256 `3c0425c984a33bfcba380f38cfb1d505826624ff22b40d60a7d7621a8e25e6ec`. The four `guard{0,1}-{header,direction}.compile.log` and `.run.log` files preserve exact compiler/simulator output and commands. All four final run exits are 0.

`run_g0_op9.py` final paired run is `build/j4-verify/g0-op9/run-20261215T001748Z/`; manifest SHA-256 `5efa676f5b4f5d9dcb1cdc47c27ff38fac516b0c5eb08a33f8ab354774f7f636`. It uses the canonical frozen `min` fixture (M=1, K=1, N=1, GEMV), with its copied fixture hashes recorded in the manifest. The same four guard/revocation variants all compile and run with exit 0. Logs record the successful M1 GEMV path and the guarded pending/unpublished result.

Earlier failed bench attempts remain in their timestamped run directories; they were not overwritten or counted as passing evidence. The final manifests bind the exact RTL source hashes used for each run.

## Not established

- No op9 “error terminal” is expected or asserted for the guarded run: it stays BUSY/pending with no success T. A trusted retirement/recovery mechanism is outside this G0 RTL simulation and remains a hold condition.
- The pre-presented test covers HP0 AR only. HP2 AR, HP0 AW/W, and response-channel VALID retention were not independently exercised here.
- The late-revocation test verifies the baseline terminal remains readable after that same run already accepted success; it does not inject a new late pulse over a separately pre-existing terminal.
- Physical EMIO skew, metastability, clocks stopping, asynchronous reset, PS queues, AXI interconnect stalls, DDR visibility, GIC/cache behavior, real DCP timing/CDC and board behavior remain unverified. Guard-on identity is simulation-only and is not paired or deployable.
