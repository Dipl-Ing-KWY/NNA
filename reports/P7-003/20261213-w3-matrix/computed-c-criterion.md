# Computed-C criterion interpretation

Run: `20261213-014804-host` (77 HOST cases; this note supplements, and does not change, `summary.json`).

## Frozen criterion

The frozen verifier criterion says: “Computed C must come from the production candidate `matrix.c`.” Taken literally as requiring `matrix.c` itself to calculate the matrix product, this criterion is **not met**: the candidate C file is a submission/retirement controller and contains no matrix multiply. Its positive path validates C memory returned after the START event.

## Evidence used for the API replay

The two C payloads supplied to the host platform callbacks were loaded verbatim from the source-bound XSim full-run outputs. `run_host.py` verifies each output SHA-256 against both `reference.json` and the XSim `result.json`, checks `W3_RESULT all_match=1`, checks all raw `W3_COUNT` lines, and confirms those count vectors against the host shim contract. The shim performs no arithmetic. `matrix.c` performs the real API flow and compares every C byte against the independent fixed oracle.

Therefore this run is **XSim-produced C replay through the production C controller with a host platform substitute**. It is not evidence that `matrix.c` computes C, and it is not board execution or a physical MMIO/AXI replay. The XSim simulation is the source of the computed result; the C controller is the result consumer and verifier. Raw stream-status fault cases and physical HP/clock/GP0/GIC behavior remain outside this run.

## Bound files
- `tests\dma\board\w3_standalone\matrix.c` SHA-256 `e56c0cedf570c1d24ea55b0f37507b00f59e5c62b5d0ab570ef9a1b0927f44c8`
- `tests\dma\board\w3_standalone\matrix.h` SHA-256 `866ee422ed2dd6b57caac9d869ebe207ccd327a9c1dcb4e9eb1e6f9807eabf6b`
- `tests\dma\board\w3_standalone\verify\host_platform.c` SHA-256 `8db57cc63cb8ac6bb58cb32d280997e109a216685dc93eaf43e96ecdf1b35f73`
- `tests\dma\board\w3_standalone\verify\run_host.py` SHA-256 `2aa8aed82d5151f576516808571bf9bb7279acd0a043245643ed831253f36355`
- `build\w3-matrix\xsim-1797121654191842000\FFN3-full.i32le` SHA-256 `7a43e98330d44143f1725f88043c0c5b6a7670f2d8865105b8aefef1bf81ddcb`
- `build\w3-matrix\xsim-1797121654191842000\OUT-full.i32le` SHA-256 `8c57825ce509ba9c142662fcc1e82ecfa6342996702629a348ff5a9cd71aaab6`
