# W3 standalone matrix independent criteria (frozen before prototype execution)

Task snapshot: P7-003, requested base `3fda6fb`; frozen matrix spec v0.1 is `docs/spec/implementation/NAVIGATOR_W3_MATRIX_STANDALONE.md`. Scope is host-only independent verification of the real `matrix.c` through its production API and an independent platform substitute. No board, serial, JTAG, XSDB, hw_server, SD/Flash, ASR or CPU baseline is in scope.

## Oracle and binding

The numeric oracle is independently recomputed from the checked-in fixed `.a.u8` and `.b.i8` bytes using signed INT8 weights, unsigned activations, the specified `Za`, INT64 accumulation and checked little-endian INT32 output. The verifier does not call DUT packing or result-generation code. It independently rebuilds Bpanel using `((n//16)*K+k)*16+n%16`, compares every byte, then compares every one of 6,144 output words. `reports/P7-003/20261212-w3-asr/reference.json` and all eight fixed inputs are hash-bound. The expected DMA command counts and byte counts are frozen from the matrix spec, not inferred from DUT output.

Before a DUT run, record the spec, criteria, verifier, platform substitute, `matrix.h`, `matrix.c`, compiler/runtime, reference manifest and all input hashes. Preserve exact command, stdout, stderr, exit status, and resulting ordered event trace in a unique `build/w3-matrix/verify/<run_id>/` directory. A test double may model MMIO/clock/identity/IRQ and fault events only; it must not calculate or inject C results. Computed C must come from the production candidate `matrix.c`.

## Cases and gates

| ID | Case | Pass condition |
|---|---|---|
| G0 | Frozen inputs | All input sizes and SHA-256 values match `reference.json`; independent INT64 oracle and Bpanel exactly match the fixed C and Bpanel bytes. Every output is checked; overflow beyond signed INT32 fails. |
| T1-gate | Platform admission | Production entry rejects wrong board identity, wrong/missing measured clock, absent exclusivity, unproven GP0 bound, unsafe reset evidence, malformed ELF/guard span, or any mismatch before first MMIO write / DMA submission. No platform substitute can make a missing evidence field pass. |
| T2 | FFN3 positive | The real candidate API runs FFN3 M=32,N=192,K=640,Za=1; accepts only exact W3 ID/build/config/ABI and exact descriptor; ordered MMIO trace has one START, one terminal check, one ACK/EOI; compares every C byte against the independent fixed oracle and checks all guards. The host platform injects C bytes only from source-bound XSim output and uses XSim `W3_COUNT` values; it does not calculate the product. |
| T2 | OUT positive | Same host API replay for OUT M=32,N=192,K=2432,Za=114. Expected counts are 150 read commands / 384 write commands, 544768 read bytes / 24576 write bytes, 58368 vector handshakes, pending=0, pinned against XSim logs. |
| T3-identity | Identity | Independently alter ID, BUILD, CONFIG, ABI and mixed W0/W3 tuples; reject before any write, START, DMA, or output visibility. |
| T3-descriptor | Descriptor / stream | Alter node, generation, Za, address, length, STS tag/KEEP/LAST, short/extra stream, command or byte counts, pending counters, ACK residue, IRQ source/arrival, and bus response. Any mismatch fails closed, no output publication or C acquire. |
| T3-lifecycle | Fault / timing | Inject wrong clock/identity at admission and post-wait/post-ACK, reset evidence loss, timeout, timebase stall, early/late/duplicate IRQ, failed ACK, MMIO fault, and delayed response. Failure locks session offline; no retry, second START, automatic abort/ACK, release or reuse. |
| T4-input | Input tamper | Flip one A byte, B byte, Bpanel byte, golden C word, or any expected input hash; the independent preflight/reference gate rejects it. DUT output must never be treated as oracle. |
| T4-guard | Guard tamper | Corrupt each boundary guard (before/after A, Bpanel, C), report range overlap, wrong alignment, arithmetic wrap or unexpected C prefill; reject and keep publication invalid. |
| T5-isolation | Post-fault isolation | After every injected runtime failure, assert exactly zero retries/STARTs, zero C publication, zero successful retirement, no memory reuse, and unchanged rollback/package files. |

## Result labels

`PASS` requires executing the production implementation for the case and all required assertions. `FAIL` is any unsafe accept, order violation, incorrect counter, unexpected write/START, retry, C read/publication after invalidation, guard damage, or numeric mismatch. `BLOCKED` means the actual API/source/tool is absent or a required independent witness is not represented; include exact missing symbol/file and do not replace it with a test-only duplicate. `NOT RUN` means no execution. HOST evidence is never RTL or BOARD evidence.

The host platform is only a software callback substitute. It cannot prove physical HP0/HP2 source routing, GP0 bounded completion, GIC delivery, measured clock, AXI STS tag/KEEP/LAST, DDR writes, or late IRQ arrival after the process returns. The XSim control design does not inject malformed STS frames; those cases remain `BLOCKED` here and require a separate RTL fault test. `late_irq` in this host suite means IRQ absent through the bounded timeout, with no retry/ACK/release; it does not claim delivery of a post-return physical late IRQ. OUT is replayed with the same XSim output while the production contract still requires a separate cold-boot authorization; this is API logic evidence only.

G0 passes against the pinned fixture snapshot. T2 API replay and covered T3–T5 callback injections can be reported PASS only as HOST evidence. The board-only/RTL-only items above remain BLOCKED or NOT RUN. No board-related claim is made by this verifier.
