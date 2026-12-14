# MAI v2 J1.3 independent bundle verifier criteria

Scope: independently validate `contracts/mai_v2_j13/` from a locked J1.3 bundle using the required isolated Python entry point. The verifier must use only the standard library, independently parse schema/generated artifacts and calculate integer golden data, never import generation or implementation code, and never write to the candidate bundle. It is not hardware, RTL, driver, control-state-machine, or Linux evidence.

## Snapshot and invocation

Run from the D: repository root:

```powershell
D:/Python/python.exe -I -B tests/mai_v2_j13/verify.py --bundle contracts/mai_v2_j13
D:/Python/python.exe -I -B tests/mai_v2_j13/verify.py --bundle contracts/mai_v2_j13 --self-test
```

The tested identity is schema version `2.0.0-j1.3`, baseline `79e33d2d05c1956fb5d36f802d020742c3aed700`, exact schema byte SHA-256, and manifest SHA-256. Schema is strict UTF-8/LF with final LF and no BOM/CR; both schema and manifest must state `status=J1_CANDIDATE` and `deployable=false`. Manifest must agree on version and schema digest, hash every payload, reject missing, extra, duplicate, unsafe or malformed paths/hashes, and exclude only its own file and explicitly documented text.

## Compatibility and generated consumers

- J1.2's 16 existing arithmetic cases and 32 controls remain; J1.3 adds exactly one 17th arithmetic case `seam` with `pattern=seam`, `op=GEMV`, M=1, K=2433, N=17, Za=131. Recompute all cases from schema definitions or pinned P7 sources, never trust candidate C output as the oracle.
- Register layout and u32 constants stay byte-identical to J1.2. USER_BYTES, word names/order, encoding, and unchanged descriptor/parser fields remain identical; J1.3 may revise USER lifetime/receipt wording for physical-tile delivery while preserving the 64-byte record layout. Independently validate all C and SV u32 literals, register offsets, DW/UW positions, schema digest, digest LE words, version where emitted, and reject missing/duplicate/unexpected generated definitions.
- `golden/index.json` contains exactly the 17 cases. Every tile entry's standard `op` equals its case logical OP (so all eight `split_all` index tiles are GEMM), with coordinates, dimensions, order, path and edge sizes matching the independent plan. Request-specific OP selections are separately recorded in protocol `requests[].ops`.
- Manifest covers `golden/protocol.json`, all controls and all data. Protocol schema hash/traces remain schema-bound. Its `requests` base fields must match `schema.requests`; each expanded request has an `ops` array listing exactly one physical OP per tile in the defined order. `inherit` repeats the logical case OP. `gemv_tail` selects GEMV for single-row physical tail tiles and GEMM for other physical tiles. Specifically, `split_all` standard/inherit is eight GEMM tiles; its `gemv_tail` request is four GEMV and four GEMM tiles. Do not infer request OP from the case OP alone.

## Integer arithmetic, packaging, overflow, and seam

- Independent wide integer result is `sum((u8(A)-Za)*s8(B))` with signed B interpretation, Za 0..255, and exact i64 cross-K accumulation. GEMV requires M=1; GEMM M=1 retains same result.
- Validate compact A/B inputs, successful compact C i32le outputs, overflow outputs omitted exactly when final logical C overflows signed i32, and per-tile C partials. Do not wrap, saturate, truncate, float-cast, or publish a final C for overflow.
- For every tile independently check m0/n0/k0 order and dimensions; `a.bin` row stride align8(k), zero fill; Bpanel-v1 panel-major K-dense packing with zero-filled incomplete columns; `c.bin` row stride align8(4*n), zero tail; exact signed values and no extra/missing tile files.
- For `split_all` recalculate all 33×193=6,369 logical outputs and confirm its C bytes against its golden. Independently report max absolute output and binary32 round-trip exactness; its expected max absolute value is 575,936 and all outputs are exact in FP32.
- For `seam`, independent slices are K=2432 then K=1. Slice nonzero outputs are C0[0,15,16]=[40,778,625,-1,289,903], C1[0,15,16]=[2,9,-11]. Final nonzero outputs are C[0,15,16]=[40,778,627,-1,280,892], all zeros elsewhere. Compact 17×i32le is 68 bytes, SHA-256 `c9154c969d389810c17aedcba2012c5173b0a490967cb286724e5a4576d221a3`. FP32 round-trip of 40,778,627 is 40,778,628; other seam outputs round-trip exactly. Validate both physical slices' A/Bpanel/C padding, including N=17 tail panel lane fill and C's four padding bytes.

## Controls and self-test

- Require all original 32 control files and protocol declarations with exact paths, expected names, hashes, sizes and successful USER/descriptor word mapping. This is format/fixture validation only; do not claim parser execution or event-state verification.
- `--self-test` copies a verified bundle only into `build/j13-independent/selftest-tmp/`, updates mutation manifests, and proves rejection of: (1) a partial FP32 round-trip set to 40,778,624 while final is 40,778,628, (2) wrong Bpanel lane/packing, and (3) wrong tile OP. Also include missing-output or missing-file rejection. Temporary mutations must never touch the shared candidate.

## Evidence boundaries

Passing verifies only candidate bytes, generated constants, requests/OP planning, integer golden arithmetic and transport packing. Control-event semantics are separately owned. RTL execution, synthesis/timing, Linux driver behavior, DMA retirement, cache/IRQ/reset/isolation, physical timing, board state, and final acceptance remain outside this check.
