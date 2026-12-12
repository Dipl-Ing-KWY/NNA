"""Offline consistency checks for W3 captures. Never authorizes a board operation."""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import struct
import uuid

BOOT = "dcb10cbfc5fa4381d521ef0056bb858cc4cf0d1e6ce1be7344855636693a0e5d"
OLD = "c6ecfdcf-cf54-44a2-ae31-02fc3a22644f"
WORDS = {0: 0x4d4a5631, 4: 0xf6060003, 8: 0xf6064301, 12: 1, 20: 0, 24: 0,
         0x48: 0, 0x4c: 0, 0x60: 0x10000}
GOLD = {"FFN3": (2, 76800, 66560, "7a43e98330d44143f1725f88043c0c5b6a7670f2d8865105b8aefef1bf81ddcb"),
        "OUT": (1, 291840, 252928, "8c57825ce509ba9c142662fcc1e82ecfa6342996702629a348ff5a9cd71aaab6")}
EXPECTED = "transcript=重点呢想谈三个问题首先呢就是这一轮全球金融动荡的表现\ndecode_calls=8\nPASS sherpa file\n"


def need(ok, what):
    if not ok:
        raise ValueError(what)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(p):
    return p.read_text(encoding="utf-8").strip()


def boot_id(p):
    value = read(p / "boot_id")
    need(str(uuid.UUID(value)) == value and value != OLD and uuid.UUID(value).int, "invalid or stale boot ID")
    return value


def clock(text):
    def fields(prefix):
        lines = [s.split(prefix, 1)[1] for s in text.splitlines() if prefix in s]
        need(len(lines) == 1, "one clock record required")
        pairs = [s.split("=", 1) for s in lines[0].split()]
        values = dict(pairs)
        need(len(values) == len(pairs) and values["status"] == "PASS", "observer failed or duplicated fields")
        return values
    ccf = fields("ASR_STOCK_CCF ")
    regs = fields("ASR_STOCK_FCLK0_REGS ")
    need(ccf["provider"] and ccf["parent"] and ccf["clock"] and ccf["index"] == "15" and
         ccf["rate_hz"] == "99999999" and ccf["enabled"] == "1", "CCF")
    ctrl, gate, pll, mode, lock = [int(regs[k], 0) for k in ("fclk0_ctrl", "fclk0_gate",
                                                          "iopll_ctrl", "boot_mode", "pll_status")]
    need(all(0 <= n < 2**32 for n in (ctrl, gate, pll, mode, lock)) and
         ctrl & 0x03f03f30 == 0x00300600 and not gate & 1 and (pll >> 12) & 127 == 54 and
         not pll & 0x13 and not (pll & 8 and mode & 16) and lock & 4 and
         regs["ps_hz"] == "33333333" and regs["nominal_hz"] == "99999999", "SLCR")
    return 99999999


def identity(text):
    values = {}
    for line in text.splitlines():
        need(re.fullmatch(r"0x[0-9a-fA-F]{8} +0x[0-9a-fA-F]{8}", line), "MMIO line")
        address, data = [int(x, 16) for x in line.split()]
        offset = address - 0x43c40000
        need(offset in WORDS and offset not in values, "MMIO word not allowed or duplicate")
        values[offset] = data
    need(values == WORDS, "wrong or incomplete cold identity / status / pending")


def cold(p):
    bid = boot_id(p)
    need(read(p / "complete") == bid, "incomplete observation or stale completion")
    need(read(p / "release") == "6.12.40-xilinx-g31626ef92ff1" and read(p / "online") == "0-1", "Linux")
    need(read(p / "affinity").splitlines() == [f"cpu={i} samples=4096 mismatches=0" for i in [0, 1]], "SMP")
    dt = (p / "effective.dtb").read_bytes()
    need(len(dt) >= 40 and struct.unpack_from(">II", dt) == (0xd00dfeed, len(dt)), "FDT header/size")
    result = {"boot_id": bid, "fdt_sha256": digest(dt), "metadata_only": True, "clock_nominal_hz": None,
              "measured_hz": None, "identity_matched": False}
    if not (p / "capture.json").exists():
        return result
    meta = json.loads((p / "capture.json").read_bytes())
    need(meta["boot_id"] == bid and meta["effective_fdt_sha256"] == digest(dt)
         and meta["boot_sha256"] == BOOT and meta["source"] == "MMC0"
         and meta["fit_sha256"] == "d1a9094765992820d0eaff97ee9a446d337c3c1fe6087db4beb567abffbeb43b",
         "image selection or boot binding")
    for f in ("clock.log", "frequency.log", "registers.txt", "boot.log"):
        data = (p / f).read_bytes()
        need(data.strip() and digest(data) == meta["sha256"][f], f)
    result["clock_nominal_hz"] = clock(read(p / "clock.log"))
    hz, uncertainty = meta["measured_hz"], meta["uncertainty_hz"]
    need(type(hz) is int and type(uncertainty) is int and 0 < uncertainty < hz and
         isinstance(meta["independent_timebase"], str) and meta["independent_timebase"].strip() and
         abs(hz - 100000000) <= uncertainty, "review independent timebase or observed frequency")
    identity(read(p / "registers.txt"))
    result.update(measured_hz=hz, uncertainty_hz=uncertainty, identity_matched=True, metadata_only=False)
    return result


def compare(node, observed, gold):
    data = gold.read_bytes()
    need(digest(data) == GOLD[node][3] and len(data) == len(observed) == 24576, "golden identity / size")
    for i, (actual, expected) in enumerate(zip(struct.iter_unpack("<i", observed), struct.iter_unpack("<i", data))):
        need(actual == expected, f"{node} mismatch row={i//192} col={i%192} actual={actual[0]} expected={expected[0]}")
    return {"node": node, "words": 6144, "sha256": digest(data), "port_rates_MB_s": None}


def job(p, node, golden):
    result = compare(node, (p / (node + ".c.i32le")).read_bytes(), golden / (node + ".c.i32le"))
    idx, r0, r2, _ = GOLD[node]
    if not (p / "telemetry.json").exists():
        return result
    t = json.loads((p / "telemetry.json").read_bytes())
    need(t["boot_id"] == boot_id(p) and t["node"] == idx and t["c_sha256"] == result["sha256"] and
         type(t["generation"]) is int and 0 < t["generation"] < 2**64 and
         t["generation"] == t["completed_generation"], "job binding")
    need([t[n] for n in ("status", "error", "rd_pending", "wr_pending", "rd_bytes", "wr_bytes",
                          "irq_source", "irq_source_after_ack")] == [2, 0, 0, 0, r0+r2, 24576, 65537, 65536]
         and all(t[k] is True for k in ("irq_quiesced", "cpu_acquired", "guards_intact", "sts_verified"))
         and t["timed_out"] is False, "terminal / status / ownership")
    events = [t[k] for k in ("start_ns", "irq_ns", "ack_ns", "cpu_visible_ns")]
    need(all(type(v) is int for v in events) and 0 <= events[0] < events[1] <= events[2] <= events[3],
         "timestamp order")
    elapsed = events[1] - events[0]
    result.update(start_to_irq_ns=elapsed, irq_to_ack_ns=events[2]-events[1], ack_to_cpu_ns=events[3]-events[2],
                  aggregate_job_read_MB_s=1000*(r0+r2)/elapsed)
    if "handshakes" in t:
        h = t["handshakes"]
        raw = (p / "handshakes.log").read_bytes()
        need(raw.strip() and digest(raw) == h["sha256"] and h["window"] == "START_to_IRQ" and
             [h[x] for x in ("hp0_read_bytes", "hp2_read_bytes", "hp0_write_bytes")] == [r0, r2, 24576]
             and all(type(h[x]) is int and h[x] >= 0 for x in ("hp0_stall_cycles", "hp2_stall_cycles")),
             "independent HP capture")
        result["port_rates_MB_s"] = {k: 1000*h[k]/elapsed for k in ("hp0_read_bytes", "hp2_read_bytes",
                                                                    "hp0_write_bytes")}
    return result


def pair(p):
    result = {"boot_id": boot_id(p)}
    for side in ("CPU", "W3"):
        need(read(p / f"{side}.exit") == "0" and (p / f"{side}.stdout").read_bytes() == EXPECTED.encode(),
             "transcript / exit / Decode count")
        err = read(p / f"{side}.stderr").splitlines()
        need(err.count(f"ASR_ORT_CONFIG intra_op_threads=2 fixed_backend={int(side=='W3')}") == 1
             and not any("HOST_" in line or "ASR_W0_" in line for line in err), "backend selection")
        need([s for s in err if s.startswith("ASR_W3_FFN3")] ==
             (["ASR_W3_FFN3 b_loads=1 jobs=8 irq_retired=8 c_bytes=196608"] if side == "W3" else []),
             "hardware counters")
        times = [read(p / f"{side}.{k}") for k in ("start", "end")]
        need(all(re.fullmatch(r"\d+\.\d{2}", v) for v in times), "uptime resolution")
        start, end = [Decimal(x) for x in times]
        need(start < end and (side == "CPU" or prev <= start), "window order")
        prev = end
        result[side+"_process_ms"] = int(1000*(end-start))
    trace = [s for s in err if s.startswith("ASR_MATRIX_CUSTOM_OP_PROFILE ")]
    if trace or p.name == "trace":
        need(len(trace) == 8 and len([s for s in err if s.startswith("ASR_MATRIX_B_INIT_PROFILE ") and
                                     "installs=1 bytes=122880 " in s]) == 1, "tracing")
        rows = [dict(x.split("=", 1) for x in s.split()[1:]) for s in trace]
        need([int(r["generation"]) for r in rows] == list(range(1, 9)) and
             all((r["a_bytes"], r["private_c_copy_bytes"], r["ort_c_copy_bytes"]) ==
                 ("20480", "24576", "24576") for r in rows), "profile generations / bytes")
        result["phase_totals_ns"] = {k: sum(int(r[k]) for r in rows) for k in (
            "stage_a_copy_sync_ns", "descriptor_ns", "submit_to_terminal_ns", "terminal_validate_ns",
            "private_c_read_ns", "submit_to_c_readable_ns", "ort_c_copy_ns", "total_ns")}
    else:
        result["single_pair_ratio"] = result["CPU_process_ms"] / result["W3_process_ms"]
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("kind", choices=("cold", "FFN3", "OUT", "pair"))
    cli.add_argument("capture", type=Path)
    cli.add_argument("--golden", type=Path, default=Path("ram/golden"))
    args = cli.parse_args()
    summary = (cold(args.capture) if args.kind == "cold" else pair(args.capture) if args.kind == "pair"
               else job(args.capture, args.kind, args.golden))
    print(json.dumps({"scope": "provided files only, source provenance and approvals require independent review",
                      "authorizes_hardware": False, "result": summary}, indent=2))
