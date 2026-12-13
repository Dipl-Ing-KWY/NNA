# Independent verification criteria — PSGAP v0.1

## Snapshot and execution boundary

Bind all evidence to the exact ARM ELF SHA-256, ELF32 little-endian layout, entry `0x09400000`, RX base `0x09400000`, RW base `0x09420000`, and report base `0x09440000`. The report/GIC magic is `0x35514749`. Keep the prior PS modes selector at report words 448–450, with values FULL=0, LIGHT=1, FAST=2 and complement `~mode`. The entry must reject malformed selectors before protocol traffic and recheck the selected mode at exit.

Run the real ELF unchanged in the independent Unicorn harness, using explicit MMIO/PL/GIC/DDR/GT models and fixed canonical inputs. Record the ELF hash and fixture hashes for every run. Model output must be labeled simulation. Do not treat cycle-skipping or modeled peripheral behavior as board evidence.

## Compatibility and request ordering

Validate the nine-pair order FULL/LIGHT/FAST, LIGHT/FAST/FULL, FAST/FULL/LIGHT. Within each pair, the existing FFN3 job precedes OUT. Preserve the existing per-job logical operation and 32-bit frame counts: FULL 73 operations/146 frames, LIGHT 64/128, FAST 50/100. Validate operation values, tags, tag complements, operation complements, stable duplicate reads, high/low response halves, descriptors, and ACK ordering against an independent trace parser.

Before descriptor programming or START, the first identity and READY/bridge/phase preflight must complete successfully. Inject bad identity, non-READY state, bridge error, and phase error. Each must preserve the first failing stage, terminate safely, issue no descriptor writes and no START, and never continue to the next job or mode. On valid input, verify the first descriptor write and START occur only after the entire read-only preflight.

Retain all existing FULL/LIGHT/FAST numerical and report checks: FULL scans and final exact golden data, LIGHT sampled data plus full FFN3 check before OUT and final golden data, FAST zero in-job scan claims plus full FFN3 and group-tail golden checks. Inject data corruption in sampled and unsampled LIGHT addresses, FFN3 and OUT results, and output guards. Check fail-stop location, ACK/EOI behavior, and absence of an unauthorized later START. FAST split-port throughput fields must remain absent/unknown; do not infer them from FULL or LIGHT.

## EMIO frame separation and GT boundaries

For every operation, prove the EMIO write-zero plus DSB, read-zero, valid tagged command, and two-half response behavior. Validate there is no frame overlap and that replies remain stable across the duplicate read. Track actual frame-to-frame GT deltas from the guest execution trace.

- During `job_active`, every consecutive frame must have a GT delta of at least 700 ticks. The reported `r72` minimum job-active delta must equal the observed minimum and `r73` must equal 700.
- Outside a job, preserve the 350000-tick minimum. The initial four calibration frames and `w3_gap` measurement path retain their original longer interval and are not relaxed by the optimization.
- `r423` must equal the minimum over all timed frames, `r424` must equal the original measured-frame count, and `r461` must equal the minimum non-job timed-frame delta. Verify `r462` and `r463` against independently counted short and long intervals; do not trust guest counters without recounting the trace.
- Verify elapsed-frame count and timing reports separately for in-job, non-job, and calibration phases. A lower frame gap is not accepted unless the command/reply protocol and safety ordering remain exact.

The software model must not infer the PL completion or IRQ time from the final EMIO frame gap. `g_wait` is a polling loop; after START, model GT advancement independently up to a scheduled PL completion/IRQ at the cycle window supported by the RTL and report (about 0.34 ms for FFN3 and 0.94 ms for OUT at the nominal profile). Exercise the IRQ both at the START boundary and later while the guest is polling in `g_wait`. State the assumed PS and GT clocks and their calibration ratio in the harness output. A Unicorn virtual time or host runtime is not board performance evidence.

## Counters, overlap, IRQ, and error handling

`r64` accumulates measured GT intervals including actual compare-block gaps. `r65` is the overlapping scan duration. For FULL mode, retain `scan_chunk` and the synchronous `scan_finish` supplement; zero overlapped words is valid if the non-overlapped supplement and exact golden check still complete. Independently count read addresses and compare them with scan totals; do not require a nonzero overlap count.

Check `r458=0x47415031`, `r459=700`, `r460=350000`, the per-job minimum in `r72`, and all existing mode/report counters. Verify both jobs receive one IRQ63, one IAR read with the expected token, one EOI, no spurious IRQ, successful GIC restoration, and that both injected IRQ timings (at START and while waiting for return) reach the real guest vector/ISR. Inject invalid/late IRQ, GT stop or regression, HP/status/phase errors, ACK timeout, malformed frame, and bad data. Errors must stop before any forbidden later START/ACK and retain first-error evidence.

## Metrics and evidence

For each mode/job, derive `r44..r57`, `r46..r57`, and `r48..r57` elapsed cycles using wrap-safe differences. Convert with the GT ratio and same-run measured clock calibration. Report PL cycles separately from PS/GT time. Compare per-mode medians across the three repetitions for both jobs, their interval sum, FFN3-start through OUT-return window including the intervening check, and the complete GT group window. Include observed clock and GT ranges, trace/report hashes, IRQ/EOI counts, golden output hashes, and independently recomputed INT32 results.

Do not modify implementation or run any hardware path. Keep all verifier code, criteria, and generated evidence inside this `verify/` directory. Final output must identify the exact ELF and explicitly separate passed checks from model limitations and unverified physical behavior.
