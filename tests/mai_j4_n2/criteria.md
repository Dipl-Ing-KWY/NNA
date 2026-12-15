# N2 independent matrix-path criteria

## Frozen inputs and scope

- Input checkout baseline is `514ffa3d3efc90121ead6d4def7b9abe111d1fcc`; later local commits are acceptable only if this baseline is an ancestor and each run binds the exact source snapshot.
- The platform contract is `reports/J4/20261215-platform/hardware-contract.json`, SHA-256 `5dbfb7445087f05d02e9da8c99cbb8b560b7c26dab49b2476ec00f56aff77188`.
- MAI v2 2.0.0-j1.3+E1 schema SHA-256 `6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e`; N1 paired manifest SHA-256 `4dd0eb1857c96a82d1fb2485815d2421cc4704ee2c98108a52b4c982bd3830c8`. N1 is an input identity/bitstream reference, not N2 hardware proof.
- One normal-only N2 offline run must execute ordered logical cases `ffn3`, `out`, `m17`, `one_mv`, `seam`, occupying six physical generations in one session. Expected per-case physical generation counts are 1, 1, 1, 1, 2. The seam must be K=2433 split as 2432+1, with final logical result equal to its one-piece INT32 Golden.
- No fault injection, long soak, recovery, auto retry, CPU substitution, XSim/Vivado relaunch by this checker, physical device, board, JTAG, UART, VM, service, network or deployment.

## Independent numerical and transport checks

For every logical case, independently hash A/B/C inputs and compute `C[m,n] = sum_k (int(A[m,k])-Za)*int(B[k,n])` using unbounded integers. Check signed INT32 bounds and byte-exact little-endian output. Do not use implementation-reported checksums as the oracle.

For each generation, check exact physical descriptor and command identity, dimensions, operation, Za, generation, final K/N flags, and zero fault. Independently construct A beat padding, Bpanel-v1 (16 columns, zero-padded tail), and C row padding; compare actual DDR-side images. For the seam, verify the first generation covers K=0..2431, the second covers K=2432 only, and the sum of slice results equals the independent full-K Golden.

Require exactly one N1 BUILD_ID `0x4a340101` observation in the run's source/bridge path and the N2 ID selected by the candidate top as specified by the frozen run binding. Require external proof and admission before any submitted work; no matrix MMIO writes before identity/capability discovery is complete. Per generation, verify one op9 tagged to the exact epoch/generation and only after compute plus both HP read retirements, HP0 output writes, DDR line-end accounting and independent visibility witness. Verify immutable success terminal (error 0, proof `0x3f`, matching epoch/generation/HWM, all issue/retire equal), IRQ then exactly one correctly keyed ACK, T/IRQ clear and READY, followed by E1 CONSUMED/CONFIRM_HANDOFF before rebind or next generation.

Check dual HP traffic and byte/command accounting against a separately recomputed expected transfer plan, including absolute 4 KiB command boundaries, 8-byte beats, 512-byte global B stripe parity and odd-N high-half padding. Ensure no command splits or reorders the global B parity. Check every logical result is consumed/published only after all of its generations confirm; no intermediate seam slice or fallback result is exposed. Verify fallback_count=0 and no alternate CPU result masks the candidate path.

## Required boundary in the report

This is an offline XSim path with simulated PS, DDR, IRQ, cache/visibility and file/host transport. It can check the RTL’s represented transactions and ordering. It cannot prove the external production provider, actual Linux ownership, PS GIC/cache behavior, real DDR visibility, GP0 end-to-end bounds, physical clock measurement, HP2 independent reset containment (#27), or board execution. A successful XSim result must not claim any of those.

Any missing raw input, source mismatch, unexpected command/generation, result mismatch, stale/duplicate ACK, missing DDR witness, missing HP path, nonzero fallback, unconfirmed handoff, fault injection, or unexplained transfer count is HOLD. Preserve raw logs and per-generation records. Do not infer proof from `result.json` booleans alone.
