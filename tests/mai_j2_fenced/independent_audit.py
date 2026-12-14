"""Independent, read-only audit of the offline NNA/Bee J2 link receipts."""
from __future__ import annotations

import hashlib
import json
import re
import struct
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tests/mai_j2_fenced/independent_audit.py"
BEE = ROOT.parent / "Bienenstock-J2"
LINK = ROOT.parent / "Bienenstock-J2-Link"
OUT = ROOT / "reports/J2/20261214-platform-guard/independent-audit.json"
GOLDEN = ROOT / "contracts/mai_v2_j13/golden"
RECEIPT = Path("build/drivers/rtl-split_all-17lgp5je")
RUNS = {
    "out": ROOT / "build/j2-verify/final-orders/out",
    "ffn3": ROOT / "build/j2-verify/final-orders/ffn3",
    "seam": ROOT / "build/j2-verify/final-orders/seam",
    "split_all": ROOT / "build/j2-verify/final-split/split_all",
    "last_hp2": ROOT / "build/j2-verify/final-split/last_hp2",
}
OLD_RUNS = {
    "out": ROOT / "build/j2-verify/j2g-orders/out",
    "ffn3": ROOT / "build/j2-verify/j2g-orders/ffn3",
    "seam": ROOT / "build/j2-verify/j2g-orders/seam",
    "split_all": ROOT / "build/j2-verify/j2g-split/split_all",
    "last_hp2": ROOT / "build/j2-verify/j2g-split/last_hp2",
}
PINS = {
    BEE / RECEIPT / "evidence.json": "73b286e6fd432ed9fa9e1d4d1154e3564c95a3546cc495dd8192f772acae39a7",
    BEE / RECEIPT / "headers/bee_freeze.h": "dbdc0cfe9ee672ad975be77e1286173147137fc5a94c16c13e918e7dd5d638c8",
    LINK / "docs/j2/link/workload.json": "344f0fd162a0a8b0f6e9db1b4778388ea08d668ab8f146047ba929ebd6a7eca3",
    LINK / "docs/j2/link/HANDOFF.md": "fc92d43e2b0499c7fc16fd672ad4ef340e7e34bf073e212f3a26637b0ac33052",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def need(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def read_i32(path: Path) -> bytes:
    raw = bytes.fromhex(path.read_text(encoding="ascii"))
    return raw


def parse_record(log: str, prefix: str) -> list[dict[str, int]]:
    return [dict((k, int(v)) for k, v in re.findall(r"(\w+)=(-?\d+)", line))
            for line in log.splitlines() if line.startswith(prefix + " ")]


def logical_fixture(label: str, report: dict, workload: dict, golden_index: dict):
    if label in ("out", "ffn3"):
        path = LINK / "build/link/handoff" / ("ffn3" if label == "ffn3" else "")
        data = json.loads((path / "case.json").read_bytes())
        need(sha(path / "case.json") == report["inputs"]["case_or_index_sha256"],
             f"{label}: case receipt drift")
        need(any(sha(path / "case.json") == row["case_sha256"] for row in workload["local_cases"].values()),
             f"{label}: fixture absent from pinned workload")
        files = [path / f"{name}.bin" for name in "ABC"]
        data.update(op="GEMM", tiles=[dict(data, op="GEMM", m0=0, k0=0, n0=0)])
    else:
        name = "split_all" if label == "last_hp2" else label
        need(sha(GOLDEN / "index.json") == report["inputs"]["case_or_index_sha256"],
             f"{label}: golden-index pin drift")
        data = next(item for item in golden_index["cases"] if item["id"] == name)
        path = GOLDEN / name
        files = [path / name for name in ("a.u8", "b.i8", "c.i32le")]
    a, b, expected = (p.read_bytes() for p in files)
    m, k, n, za = (data[key] for key in ("m", "k", "n", "za"))
    need((len(a), len(b), len(expected)) == (m * k, k * n, 4 * m * n),
         f"{label}: logical buffer length mismatch")
    result = bytearray()
    for row in range(m):
        abase = row * k
        for col in range(n):
            value = sum((a[abase + q] - za) * struct.unpack_from("<b", b, q * n + col)[0]
                        for q in range(k))
            need(-(1 << 31) <= value < (1 << 31), f"{label}: INT32 overflow at ({row},{col})")
            result.extend(struct.pack("<i", value))
    need(bytes(result) == expected, f"{label}: independent INT64 oracle disagrees with golden")
    return data, a, b, expected, bytes(result), files


def lane_bytes(length: int, hp0: bool) -> int:
    pos = 512 if hp0 else 0
    total = 0
    while pos < length:
        take = min(length - pos, 512 - pos % 512)
        total += take
        pos += take + 512
    return total


def panel_cmds(a_len: int, b_len: int, hp0: bool) -> int:
    count = 0
    segments: list[tuple[int, int]] = []
    pos = 0
    while pos < a_len:
        addr = 0x10000 + pos
        size = min(a_len - pos, 4096 - addr % 4096, 128)
        segments.append((addr, size))
        pos += size
    pos = 512 if hp0 else 0
    base = 0x30FC0
    while pos < b_len:
        addr = base + pos
        stripe = 512 - pos % 512
        size = min(b_len - pos, stripe, 4096 - addr % 4096, 128)
        segments.append((addr, size))
        pos += size + (512 if size == stripe else 0)
    for _, size in segments:
        count += (size + 127) // 128 if size > 128 else 1
    return count


def physical_bytes(tile: dict, logical_a: bytes, logical_b: bytes, logical_c: bytes) -> tuple[bytes, bytes, bytes]:
    if "path" in tile:
        base = ROOT / "contracts/mai_v2_j13" / tile["path"]
        return tuple((base / name).read_bytes() for name in ("a.bin", "b.bin", "c.bin"))
    m, k, n = (tile[key] for key in ("m", "k", "n"))
    packed_b = b"".join(logical_b[row * n + col:row * n + col + 16]
                        for col in range(0, n, 16) for row in range(k))
    a = b"".join(logical_a[(tile.get("m0", 0) + row) * data_k + tile.get("k0", 0):
                           (tile.get("m0", 0) + row) * data_k + tile.get("k0", 0) + k]
                 for row in range(m))
    c = b"".join(logical_c[((tile.get("m0", 0) + row) * data_n + tile.get("n0", 0)) * 4:
                           ((tile.get("m0", 0) + row) * data_n + tile.get("n0", 0) + n) * 4]
                 for row in range(m))
    return a, packed_b, c


def audit_one(label: str, folder: Path, constants: dict, workload: dict, index: dict) -> dict:
    report = json.loads((folder / "result.json").read_bytes())
    need(report.get("status") == "PASS" and report.get("deployable") is False,
         f"{label}: simulation receipt not PASS/nondeployable")
    data, a, b, golden, oracle, inputs = logical_fixture(label, report, workload, index)
    global data_k, data_n
    data_k, data_n = data["k"], data["n"]
    need(report["inputs"]["logical"] == [data[k] for k in ("m", "k", "n", "za")],
         f"{label}: shape binding mismatch")
    need(report["inputs"]["sha256"] == [sha(p) for p in inputs], f"{label}: logical input hashes mismatch")
    need(report["inputs"]["elements"] == data["m"] * data["n"], f"{label}: element count mismatch")
    should_fail = label == "last_hp2"
    output = (folder / "result.i32le").read_bytes()
    if should_fail:
        need(output == b"unpublished" and report["output_sha256"] == hashlib.sha256(output).hexdigest(),
             "last_hp2: exception leaked a partial logical result")
    else:
        need(output == oracle and report["output_sha256"] == hashlib.sha256(oracle).hexdigest(),
             f"{label}: published bytes differ from independent INT64 oracle")
    worker = report["worker"]
    tile_list = data["tiles"]
    count = len(tile_list)
    good = count - int(should_fail)
    need(worker == dict(issues=count, ready=good, consumed=good, confirmed=good, merged=good,
                        published=int(not should_fail), isolated=int(should_fail),
                        ok=not should_fail, packs=worker["packs"], b_uploads=count,
                        gemv_tiles=sum(t["op"] == "GEMV" for t in tile_list),
                        reason="quarantine" if should_fail else "ok"),
         f"{label}: worker state counts or error isolation mismatch")
    need(report["pins"]["version"] == "2.0.0-j1.3" and report["pins"]["deployable"] is False and
         report["receipt"]["evidence.json"] == PINS[BEE / RECEIPT / "evidence.json"] and
         report["receipt"]["headers/bee_freeze.h"] == PINS[BEE / RECEIPT / "headers/bee_freeze.h"] and
         report["workload"] == PINS[LINK / "docs/j2/link/workload.json"] and
         report["handoff"] == PINS[LINK / "docs/j2/link/HANDOFF.md"],
         f"{label}: cross-repo/J1 pins drift")
    log = (folder / "xsim.log").read_text(encoding="utf-8", errors="replace")
    link = parse_record(log, "J2_LINK")
    wire = parse_record(log, "J2_WIRE")
    bee_rows = parse_record(log, "BEE2_RTL")
    need(len(link) == len(wire) == len(bee_rows) == count and
         log.count(f"BEE2_RTL_COMPLETE tiles={count}") == 1 and "$finish called" in log,
         f"{label}: incomplete XSim generation trace")
    tiles_report = []
    for gen, tile in enumerate(tile_list, 1):
        fail = should_fail and gen == count
        cmd = [int(x) for x in (folder / f"t{gen}.command").read_text().split()]
        want_cmd = [1, gen, constants["OP_" + tile["op"]], tile["m"], tile["k"], tile["n"],
                    data["za"], int(gen == count), int(fail)]
        need(cmd == want_cmd, f"{label} gen {gen}: submitted descriptor differs from the intended tile")
        status = [int(x) for x in (folder / f"t{gen}.status").read_text().split()]
        need(len(status) == 17 and status[0:2] == [1, gen] and status[15:17] == [1, gen],
             f"{label} gen {gen}: terminal or admitted generation identity mismatch")
        ta, tb, tc = physical_bytes(tile, a, b, golden)
        need(bytes.fromhex((folder / f"t{gen}.a.mem").read_text()) == ta and
             bytes.fromhex((folder / f"t{gen}.b.mem").read_text()) == tb,
             f"{label} gen {gen}: physical A/B bytes differ from independent repack")
        if fail:
            need(status[2:4] == [constants["ERR_RD2"], 0] and status[13:15] ==
                 [constants["STATE_QUARANTINED"], 1], f"{label} gen {gen}: wrong terminal fault")
            need(not (folder / f"t{gen}.c.mem").exists(), f"{label} gen {gen}: failed C escaped to worker")
        else:
            need(status[2:4] == [0, constants["SUCCESS_MASK"]] and status[13:15] ==
                 [constants["STATE_READY"], 0], f"{label} gen {gen}: success was not ACKed to READY/IRQ-low")
            need(bytes.fromhex((folder / f"t{gen}.c.mem").read_text()) == tc,
                 f"{label} gen {gen}: physical C differs from frozen per-tile golden")
            need(status[4:7] == [len(ta) + lane_bytes(len(tb), True), lane_bytes(len(tb), False), len(tc)],
                 f"{label} gen {gen}: terminal byte counts incorrect")
            need(status[7] == status[8] and status[9] == status[10] and status[11] == status[12],
                 f"{label} gen {gen}: issued/retired counters disagree")
            w, t = wire[gen - 1], link[gen - 1]
            need((w["r0"], w["r2"], w["aw"], w["w"], w["b"]) ==
                 (status[4] // 8, status[5] // 8,
                  status[11], status[11], status[11]),
                 f"{label} gen {gen}: wire-beat counters disagree with terminal bytes")
            need(w["cause"] == 0 and w["ar0"] == panel_cmds(len(ta), len(tb), True) and
                 w["ar2"] == panel_cmds(0, len(tb), False),
                 f"{label} gen {gen}: physical burst count/cause mismatch")
            need(t["r"] >= 0 and t["b"] >= 0 and t["pd"] >= 0 and
                 t["vis"] > max(t["r"], t["b"], t["pd"]) and
                 t["irq"] > t["vis"] and t["ack"] > t["irq"] and t["end"] >= t["ack"],
                 f"{label} gen {gen}: IRQ/visibility/ACK ordering invalid")
        tiles_report.append({"gen": gen, "command": cmd, "shape": [tile["m"], tile["k"], tile["n"]],
                             "fault": fail, "terminal": status, "wire": wire[gen - 1],
                             "timeline": link[gen - 1]})
    if should_fail:
        t, w, b2 = link[-1], wire[-1], bee_rows[-1]
        need(t["vis"] == -1 and t["ack"] == -1 and t["irq"] > 0 and
             w["cause"] == 7 and w["aw"] == w["w"] == w["b"] == 0 and
             b2["error"] == constants["ERR_RD2"] and b2["state"] == constants["STATE_QUARANTINED"] and
             b2["irq"] == 1, "last_hp2: failed generation was visible, ACKed, or not isolated")
    else:
        need(worker["published"] == 1 and output == golden, f"{label}: publication did not match expected C")
    return {"label": label, "status": "PASS", "logical": [data[k] for k in ("m", "k", "n", "za")],
            "elements": data["m"] * data["n"], "input_sha256": [sha(p) for p in inputs],
            "oracle_sha256": hashlib.sha256(oracle).hexdigest(),
            "published": not should_fail, "worker": worker, "tiles": tiles_report,
            "result_sha256": sha(folder / "result.json"), "xsim_sha256": sha(folder / "xsim.log"),
            "worker_log_sha256": sha(folder / "worker.log"), "driver_log_sha256": sha(folder / "driver.log")}


def main() -> None:
    need(Path(__file__).resolve() == SCRIPT.resolve(), "unexpected audit entry path")
    workload_path = LINK / "docs/j2/link/workload.json"
    handoff_path = LINK / "docs/j2/link/HANDOFF.md"
    for path, digest in PINS.items():
        need(sha(path) == digest, f"cross-repo frozen hash mismatch: {path}")
    workload = json.loads(workload_path.read_bytes())
    golden_index = json.loads((GOLDEN / "index.json").read_bytes())
    schema = json.loads((ROOT / "contracts/mai_v2_j13/schema.json").read_bytes())
    profile = json.loads((ROOT / "reports/J2/20261214-platform-guard/device-profile.json").read_bytes())
    need(profile["deployable"] is False and profile["production_mmio_base"] is None and
         profile["production_irq"] is None and profile["production_compatible"] is None and
         profile["baseline_commit"] ==
         "814f00bfc0c57d6d4f3880d208049ccf66f84bef", "device profile isn't explicitly sim-only")
    constants = schema["constants"]
    for label, folder in (RUNS | OLD_RUNS).items():
        need((folder / "result.json").is_file(), f"missing link receipt {folder}")
    cases = [audit_one(label, folder, constants, workload, golden_index) for label, folder in RUNS.items()]
    old_cases = [audit_one(label, folder, constants, workload, golden_index) for label, folder in OLD_RUNS.items()]
    comparison = []
    for final, old in zip(cases, old_cases):
        need(final["label"] == old["label"] and final["published"] == old["published"] and
             final["oracle_sha256"] == old["oracle_sha256"] and final["worker"] == old["worker"],
             f"{final['label']}: normalized and pre-normalization result changed")
        for ft, ot in zip(final["tiles"], old["tiles"]):
            need(ft["command"] == ot["command"] and ft["terminal"] == ot["terminal"] and
                 {k: v for k, v in ft["wire"].items() if not k.startswith("blocked_")} ==
                 {k: v for k, v in ot["wire"].items() if not k.startswith("blocked_")},
                 f"{final['label']} gen {ft['gen']}: normalized and pre-normalization functional trace changed")
        comparison.append({"label": final["label"], "commands_terminals_and_handshake_totals_equal": True,
                           "backpressure_waits_may_differ": True})
    report = {
        "audit": "independent MAI J2 Bee/NNA link readback",
        "snapshot_base": "814f00bfc0c57d6d4f3880d208049ccf66f84bef",
        "schema_sha256": sha(ROOT / "contracts/mai_v2_j13/schema.json"),
        "schema_version": schema["version"],
        "deployable": False,
        "scope": "offline simulation only; no board, Linux runtime, physical DDR/coherency or 100 MHz evidence",
        "pins": {str(path): digest for path, digest in PINS.items()},
        "device_profile_sha256": sha(ROOT / "reports/J2/20261214-platform-guard/device-profile.json"),
        "handoff_sha256": sha(handoff_path),
        "cases": cases,
        "pre_normalization_comparison": comparison,
        "overall": "PASS_WITH_SCOPE_LIMITS",
    }
    payload = (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if OUT.exists():
        need(OUT.read_bytes() == payload, f"existing audit report differs; refusing overwrite: {OUT}")
    else:
        with OUT.open("xb") as stream:
            stream.write(payload)
    print(json.dumps({"overall": report["overall"], "cases": len(cases),
                      "report": str(OUT), "sha256": sha(OUT)}, indent=2))


if __name__ == "__main__":
    main()
