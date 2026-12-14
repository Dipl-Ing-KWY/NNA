# MAI v2 independent bundle acceptance criteria

Scope: independently validate the candidate bundle at `contracts/mai_v2/` without importing implementation code. This is a byte-format, schema, generated-constant, fixture, and arithmetic check. It does not establish RTL behavior, DMA retirement, cache coherency, IRQ delivery, memory isolation, timing, synthesis quality, or board readiness.

## Snapshot and invocation

Run from the repository root with the Python standard library only:

```powershell
python -I -B tests/mai_v2/verify.py
python -I -B tests/mai_v2/verify.py --bundle <unpacked-bundle-directory>
python -I -B tests/mai_v2/verify.py --self-test
```

Default input is `contracts/mai_v2/`. A bundle is validated from its directory as received; no generated source or output is imported/executed. Fail closed: malformed/missing/extra required data, mismatch, truncation, or arithmetic error returns nonzero. Record repository commit and bundle/schema/manifest hashes with the run.

## Schema, bytes, and generated constants

- `schema.json` is strict UTF-8 JSON with no BOM; its original LF/UTF-8 bytes are hashed exactly as stored. Its SHA-256 must equal `manifest.json.schema_sha256` and the generated `MAI_SCHEMA_SHA256` values.
- `manifest.json` has `schema_sha256`, `version`, and `files`; `files` maps bundle-relative paths to lowercase SHA-256. It covers schema and every derived non-documentation file, excluding only itself and explanatory documentation. Reject missing entries, unlisted payload files, path traversal, duplicate JSON keys, malformed hashes, or digest mismatches.
- Constants are flat unsigned 32-bit values and include `MAX_M=32`, `MAX_K=2432`, `MAX_N=192`, `BEAT_BYTES=8`, `PANEL_COLS=16`, `OP_GEMM=1`, `OP_GEMV=2`.
- `generated/mai_v2.h` emits every constant as `#define MAI_<NAME> 0x........u` and every register offset as `MAI_REG_<REGISTER_NAME> 0x........u`; `MAI_SCHEMA_SHA256` is the 64-hex-digit string. `generated/mai_v2_pkg.sv` emits equivalent `32'h........` constants and `256'h<schema sha>`; register names are formed from `register.name`. Parse and compare values, reject missing/duplicate/unexpected generated definitions, and reject disagreement between C and SV.
- Register table has unique names/offsets and nonnegative 32-bit offsets. Detailed access semantics remain a schema/design review item, not inferred from offset equality.

## Independent arithmetic and canonical fixtures

Use independent Python integer arithmetic. Source matrices are compact row-major: `a.u8` is M×K bytes, `b.i8` is K×N signed two's-complement bytes, `c.i32le` is M×N signed little-endian 32-bit output for successful cases only. Compute each output as `sum((A[r,k]-Za)*signed(B[k,n]))` with an unbounded accumulator. Za is within [0,255]. GEMM accepts M=1 and computes the same result as GEMV; GEMV requires M=1.

Patterns:

- `mix`: `A[r,k]=(73*r+29*k+11)%256`; raw B byte `(151*k+47*n+128)%256`.
- `p1` and `p2`: exactly 32×192 A and K×192 B row-major. Check generated source bytes, fixture `a_sha256` / `b_sha256` / `c_sha256`, and independently compare A/B bytes against `reports/P7-001/20261201-u2-t5-byte-02/{pattern}.a.bin` and `{pattern}.b.bin` in the repository. Never consume a candidate implementation's expected output as the arithmetic oracle.
- `positive`: A=0, Za=255, B=-128.
- `negative`: A=255, Za=0, B=-128.
- `cancel`: K=70528; A=0, Za=255; B=-128 for k<68096, else +127. Expected one-element total is 2,143,893,120; prefix through k=68095 is 2,222,653,440. It proves an i64 cross-K accumulator can later return into signed i32 range.

Each successful `c.i32le` must exactly equal independently computed compact M×N values and each mathematical final value must fit signed i32. `OVERFLOW` has no final c payload, while each tile partial output remains exact signed i32 as specified. Validate required names, exact byte lengths, signed decoding, source hash fixtures, and reject c payload for overflow cases or missing c output for successful cases.

## Tiling and physical packing

Tile iteration order is m0, then n0, then k0; strides/caps are MAX_M, MAX_N, MAX_K. Every index entry tile path is exactly `golden/<id>/tNNN` in enumeration order and records correct origins and edge dimensions. Require all and only expected tile directories/files.

For every tile:

- `a.bin`: row-major tile A, each physical row stride `align8(k)`, with zero fill in alignment tail.
- `b.bin`: Bpanel-v1 packing `[(n//16)*K+k][n%16]`, no K padding, final panel columns zero-filled. Validate panel-local K/N coordinates against source B; do not assume conventional K-major blocked order.
- `c.bin`: tile's K-partial output, little-endian i32, each physical row stride `align8(4*n)`, zero-filled row tail. Independently calculate using just that K interval.
- Cross-K accumulation is mathematical i64, summed in k tile order; only final sum is checked against i32. A per-tile partial must itself fit signed i32 for representability; otherwise reject absent an explicit schema rule (this schema version has none).

Reject incorrect edge dimensions, ordering, missing tiles, extra tiles, nonzero padding, incorrect layout, wrong signed interpretation, and hash-consistent but arithmetically wrong payloads.

## Protocol and generated field indices

- `golden/protocol.json` binds the same schema hash and exact `schema.traces`, marks the package `simulated_only`, and carries only bounded synthetic epoch/generation/three distinct opaque handles plus a case id. These fields are fixtures, not production identity.
- Every listed control path is exactly `golden/controls/<id>.bin`, is listed in the manifest, has a unique id and `kind` of `user` or `descriptor`, and uses `OK` or a known error name that maps to `ERR_<name>` in schema constants. Reject missing/extra control files.
- Successful user controls are 64 bytes / 16 LE u32 words in schema `user_record.words` order; check ABI/op/shape/Za/flags, distinct nonzero opaque handles, and compact A/C plus packed B lengths. Successful descriptor controls are 64 bytes / 16 LE u32 words in D-register schema order; check nonzero epoch/generation, operation/shape/Za/flags, 64-byte aligned addresses, padded spans, and Bpanel span. Expected-error files are hash and expected-status checked; they are not treated as parser execution evidence.
- Validate `MAI_DW_<name>` and `MAI_UW_<name>` against the schema word positions. Validate `MAI_HASH_LE0..7` as little-endian u32 words of the schema SHA-256, in addition to `MAI_SCHEMA_SHA256`.

## Negative tests and evidence limits

`--self-test` must create disposable malformed copies in a temporary directory and prove verifier rejection for representative manifest/schema digest tamper, missing/extra file, generated C/SV mismatch, malformed/truncated source or tile payload, arithmetic corruption with updated manifest hash, illegal GEMV M, and missing successful output. Temporary test data must not modify the source bundle.

This validator is software-only. Passing means only that the supplied byte bundle satisfies these independent checks. It is not evidence that the hardware implements this contract or that any register, DMA, reset, timeout, interrupt, cache, power, or physical timing behavior is safe or functional.
