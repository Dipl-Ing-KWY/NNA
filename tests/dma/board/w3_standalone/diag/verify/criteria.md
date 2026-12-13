# W3D synchronous HP bridge independent criteria

Frozen before examining `w3d_hp.sv`, from `build/w3d/contract.txt` and parent clarification (legacy bitfields in `matrix_w0_panel_read.sv:34`, `matrix_private_c_writer.sv:149`).

## Independent command oracle

`cmd[71:64]`: read `8'h05`, write `8'h06`; `cmd[63:32]`: byte address; `cmd[31:23]`: exactly `9'h081`; `cmd[22:0]`: byte count. Read accepts only nonzero, 8-byte-aligned address, byte count divisible by 8, byte count <=4096, and a half-open range contained in one 4 KiB page. Write accepts exactly 64 bytes at 64-byte-aligned address. Rejected commands must not issue AXI requests or successful status. Read bursts use 64-bit data and 1..16 beats, never cross 4 KiB; stream payload count equals command bytes, with `rd_last` only on the command's final beat. Write collects exactly 8 beats before issuing AW/W; `wr_keep==8'hff`, `wr_last` only on beat 8, and success requires B response and ID 0.

## Observable acceptance criteria

- AXI and stream payload/sideband stay stable while VALID && !READY.
- Responses are accepted only for ID 0 and OKAY; RLAST is checked against each burst boundary. RRESP/ID/RLAST failures become sticky faults and never successful `8'h85`/`8'h86`.
- Read data is neither lost, duplicated, reordered, nor prematurely marked last under randomized RVALID/RREADY/stream READY stalls.
- Halt while a request/response is in flight blocks new work but does not withdraw an asserted VALID or abandon already-issued AXI obligations; in-flight response is drained safely.
- Sticky fault survives one-cycle `clear`; clear only clears counters. Two jobs may change `ffn3` only after idle, and each new job starts with explicit counter clear.
- Reset is synchronous active-low per contract. No async reset behavior is assumed.

## Planned directed matrix

Legal reads: 8 B at page end, 4096 B, and multiple burst lengths. Illegal reads: zero, 7/9 B, unaligned address, 4097 B, cross-page, wrong opcode/flags. Legal writes: one aligned 64 B block. Illegal writes: wrong opcode/flags, unaligned address, 0/8/128 B. Fault injection: RRESP, RID, RLAST, BID, BRESP, malformed KEEP/LAST, and halt with accepted AR or AW/W outstanding. Backpressure is seeded pseudo-random and reproducible. Every case has a bounded watchdog.

Run only after `w3d_hp.sv` appears. The testbench must not depend on internal DUT state; all assertions use module ports and AXI handshakes.
