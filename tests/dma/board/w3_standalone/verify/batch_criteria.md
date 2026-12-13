# W3 PS batch independent verification criteria

## Binding

This verification is bound to baseline `0bf72cb5120864da3ce4008f3faec5ecc65b79f9`, frozen spec `docs/spec/implementation/NAVIGATOR_W3_PS_BATCH.md` SHA-256 `d75b445e6daed7e4e22d1b827e601147b18b1b706499d0329a099d61ba6cb0b3`, the stage script, generated `PS-only/observe.tcl`, and the Tcl model/test hashes recorded in `batch-check.json`. Results are host-only Tcl-model evidence; they do not prove board behavior or make the package deployable.

Also bind the v0.2 field boundary in `docs/spec/implementation/NAVIGATOR_W3_PS_SCOPE.md` and the separate static identity entry plus its `entry.sha256` sidecar. A fresh package contains two distinct candidates: `PS-only/observe.tcl` for the six-gate offline model, and `identity/PS-only/observe.tcl` for the identity-only model. Their custody paths and mode tokens remain mutually exclusive. The identity sidecar must contain exactly the generated entry's lowercase SHA-256 and one LF; wrong or missing sidecars are rejected before connection.

## Positive path

From a fresh stage directory, invoke the actual three-argument `observe.tcl` entry with `--batch-ps --owner-approved-single-session-ps-only-cold-jtag-no-sd` and one valid lowercase, nonzero 32-hex session. Model the Tcl debugger primitives locally; do not invoke XSDB, hw_server, a board, or another physical interface. Require all six ordered gates (`--cold`, `--fsbl-exit`, `--hold-cpu1`, `--tail`, `--stage`, `--observe`), exactly one connection, one disconnect, zero PL configuration/GP0/IRQ/DMA actions, and no retry/reconnect.

Check gate budgets are not refreshed after a prior gate, each gate keeps the 120-second and total 720-second limits, breakpoint wait is at most 8 seconds, and each single-step is at most 3000 ms. Verify the three image segments use only the specified addresses and byte counts, each is written in chunks no larger than 32 KiB and fully read back immediately, then all three are fully read back again before execution. The only allowed handoff is the fixed observe image entry and stop point. Check the report is 464 bytes and accepted only with fixed hashes, no exception/device callback, and `preflight_denied=1`; `measured_hz` remains TBD.

Require `w3-ps-custody/0.started` before connecting; append-only flushed `batch.jsonl` records identify the session, image hashes, gate transitions, first error, disconnect and final status. A successful `batch.complete` is created exclusively after six passed gates and successful disconnect. No `N.done` is produced. Check fresh-directory ownership, no overwrite/resume/replay, and mutual exclusion with the legacy stepwise entry.

## Static identity-only entry

Invoke the actual static candidate with `--identify-ps --owner-approved-identity-only-cold-jtag-no-sd <session>`. Require one connection and one disconnect, only the safe-access query, unique target selection, EOS query, and exactly one AP0 read of one word from `0xf800025c`. Require `identify.complete` after successful disconnect; reject missing/incorrect sidecar, wrong consent or mode, wrong JTAG/CPU cable, forced memory access, configured EOS, incorrect boot latch, malformed AP0 response, timeout/late response, and disconnect failure. Confirm there are no writes, CPU execution or stop controls, `batch.complete`, `N.done`, or PS report.

The host run binds the complete 464-byte PS report model to SHA-256 `c0c5c544ee9ece9b72962caf604e8e6f8b3a40b7b2d22e5e5f0c14494299d18f`; each of the 116 report words is independently flipped in a negative scenario. The receipt contains per-case outcomes, command counts, gate stop locations, generated entry and sidecar hashes, and the final pass receipt. Cases are Tcl-model-only.

## Negative and fault paths

Exercise each gate's explicit refusal and command failure, plus deadline expiry at connect, a read, a write, a pass-log return, and the final observe command. Independently corrupt both transfer readback passes and every report word, including raw clock/reset state and reserved words. Inject PCFG_DONE initially high/sticky and at the first eligible sample, transient nonzero LOCKSTA which later recovers, CPU reset and boot/clock/translation errors, unsafe target/cable and report status. Verify first-error latching, nonzero exit, cleanup disconnect once, no target commands after the first error, and preservation of the first error if disconnect also fails.

The host model statically checks the 120-second and 720-second budgets and the `-timeout 8` / `-timeout 3000` arguments. It does not wait for or prove those physical durations. It also does not exercise a live JTAG disconnect, physical ownership, or a hardware timeout's ability to halt a command in flight; mark those `NOT_RUN` in the receipt. Physical timeout behavior and the 8/3/720-second response require a separate host replay or an authorized physical run.

Check two full passes over all 27 image blocks (immediate readback and pre-execution readback), plus all segment boundary/padding bytes. Corrupt each pass independently and require refusal before handoff. Reject malformed/extra/missing arguments, all-zero or uppercase session IDs, wrong order, repeated gates, replay, second connection, invalid image digests, unexpected debugger output/exit, absent report, incorrect report bytes/hash/status, and invalid log state. Confirm old six-step entry compatibility and lock exclusion, but do not modify or weaken the old harness.

## Outcome rules

Every assertion records expected and observed behavior, including the exact generated-entry invocation and relevant Tcl command transcript. A mismatch fails the corresponding criterion; an unimplemented criterion is `NOT_RUN`, never inferred. Preserve the generated package and raw model output in the new batch directory/log directory. The receipt must name all covered and unrun criteria, include SHA-256 binding, set `board_tested=false`, `deployable=false`, and not claim hardware timing, board ownership, DMA, or successful physical observation.
