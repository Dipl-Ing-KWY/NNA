# N1 normal sequence independent criteria

This supplements `criteria.md`; it does not replace the two separate `n1-link01` runs. It is read-only review of a later normal-only sequence bench and must not invoke a simulator itself.

## Expected sequence

1. One epoch and one lease are established. Exactly one successful op8 opens that lease before either descriptor is submitted.
2. The same worker/transport session executes FFN3 at generation 1, then OUT at generation 2. Both are GEMM, with frozen shapes/zero points and exact J2-Link A/B inputs.
3. Before generation 2 is submitted, generation 1 must have passed compute, both HP retirements, visibility witness, terminal T/IRQ, a correctly tagged ACK, and the trusted worker's explicit handoff confirmation. The first result must have been copied to private storage. A failed/missing confirmation blocks the second request.
4. No second op8, epoch change, reset, auto-retry, fallback, cancellation, or fault injection occurs between requests. The op9 proof tags are `(epoch,gen=1)` then `(same epoch,gen=2)`.
5. Each logical C is independently recomputed from frozen UINT8 A, signed INT8 B, Za using Python unbounded integers, checked for signed INT32 range, and compared byte-for-byte against little-endian result and frozen C. No intermediate tile or partial result is published.
6. For both jobs, status must show successful proof, nonzero HP0 and HP2 read counts, nonzero HP0 write count, all issued transactions retired, visibility before IRQ, correctly tagged ACK after IRQ, and a clean next-job admission only after handoff confirmation.

## Review boundary

The sequence bench is offline XSim with simulated PS/DDR/attestation and a host worker. It cannot prove Linux DMA ownership, physical DDR/CPU visibility, GIC behavior, cache maintenance, 100 MHz on silicon, board reset, or deployment. It does not add fault-injection coverage. Record worker/source/input hashes, generated bench hash, commands, raw logs, complete traces, and independent reference hashes. Mismatch or missing order evidence is HOLD.
