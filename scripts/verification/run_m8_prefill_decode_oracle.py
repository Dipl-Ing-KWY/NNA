#!/usr/bin/env python3
"""Independent INT64 oracle for P4-001 PD-01 real M8 matrix fixtures.

This script intentionally has no RTL, DUT-emission, or implementation imports.
It computes a logical row-major C using INT64, then serializes coordinates in
both the legacy Golden order and the PD-01 output order.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "reports/P7-001/20261201-u2-t5-byte-02"
GOLDEN = FIXTURE / "oracle/golden.bin"
CASES = {
    "OUT": {"file": "p1", "m": 32, "n": 192, "k": 2432, "za": 114, "golden_panel_start": 0},
    "FFN3": {"file": "p2", "m": 32, "n": 192, "k": 640, "za": 1, "golden_panel_start": 24},
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def calculate(name: str) -> dict:
    case = CASES[name]
    tag, m, n, k, za = case["file"], case["m"], case["n"], case["k"], case["za"]
    a_bytes = (FIXTURE / f"{tag}.a.bin").read_bytes()
    b_bytes = (FIXTURE / f"{tag}.b.bin").read_bytes()
    a_u8 = np.frombuffer(a_bytes, dtype=np.uint8).reshape(m, k)
    b_s8 = np.frombuffer(b_bytes, dtype=np.int8).reshape(k, n)
    # Explicit widening before subtraction/multiply; no int32 intermediate.
    a_centered = a_u8.astype(np.int64) - np.int64(za)
    b_i64 = b_s8.astype(np.int64)
    c_i64 = a_centered @ b_i64
    if np.any(c_i64 < -(1 << 31)) or np.any(c_i64 > (1 << 31) - 1):
        raise AssertionError(f"{name}: expected mathematical result exceeds signed INT32")

    # Legacy real-work golden: [M tile][N panel][row][column].
    legacy_tile_bytes: list[bytes] = []
    for m0 in range(0, m, 16):
        for n0 in range(0, n, 16):
            legacy_tile_bytes.append(c_i64[m0:m0 + 16, n0:n0 + 16].astype("<i4").tobytes())
    expected_legacy_order = b"".join(legacy_tile_bytes)
    # PD stream: [N panel][M tile][row][column]. Coordinate selection is
    # independent of either serializer and proves the same C tensor is used.
    pd_tile_bytes: list[bytes] = []
    for n0 in range(0, n, 16):
        for m0 in range(0, m, 16):
            pd_tile_bytes.append(c_i64[m0:m0 + 16, n0:n0 + 16].astype("<i4").tobytes())
    expected_pd_order = b"".join(pd_tile_bytes)
    golden_all = np.frombuffer(GOLDEN.read_bytes(), dtype="<i4").reshape(48, 256)
    start = case["golden_panel_start"]
    archived = golden_all[start:start + len(legacy_tile_bytes)].tobytes()
    if expected_legacy_order != archived:
        mismatch = next((i for i, (x, y) in enumerate(zip(expected_legacy_order, archived)) if x != y), None)
        raise AssertionError(f"{name}: independent INT64 legacy tile stream differs from archived golden at byte {mismatch}")

    first_row = c_i64[:1, :]
    first_16_rows = c_i64[:16, :]
    pd_m16_tiles: list[bytes] = []
    for n0 in range(0, n, 16):
        pd_m16_tiles.append(first_16_rows[:, n0:n0 + 16].astype("<i4").tobytes())
    return {
        "node": name,
        "shape": {"m": m, "n": n, "k": k},
        "za_u8": za,
        "a_sha256": sha256(a_bytes),
        "b_sha256": sha256(b_bytes),
        "expected_int32_le_legacy_mtile_npanel_sha256": sha256(expected_legacy_order),
        "expected_int32_le_pd_npanel_mtile_sha256": sha256(expected_pd_order),
        "expected_int32_le_pd_m16_npanel_sha256": sha256(b"".join(pd_m16_tiles)),
        "archived_golden_legacy_mtile_npanel_sha256": sha256(archived),
        "archive_match": True,
        "full_output_values": int(c_i64.size),
        "m16_output_values": int(first_16_rows.size),
        "first_row_m1_values": int(first_row.size),
        "m16_int32_le_sha256": sha256(first_16_rows.astype("<i4").tobytes()),
        "first_row_m1_int32_le_sha256": sha256(first_row.astype("<i4").tobytes()),
        "first_row_m1_expected": [int(x) for x in first_row[0]],
        "min": int(c_i64.min()),
        "max": int(c_i64.max()),
        "int32_overflow_count": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "build/pd01/verify/reference.json")
    args = parser.parse_args()
    results = [calculate(n) for n in CASES]
    report = {
        "oracle": "numpy-int64-m8-pd01-v0.2",
        "python_numpy": {"python": __import__("sys").version.split()[0], "numpy": np.__version__},
        "arithmetic": "INT64 sum_k((uint8(A)-Za) * int8(B)); exact signed INT32 result; no saturation expected",
        "fixture_root": "reports/P7-001/20261201-u2-t5-byte-02",
        "golden_sha256": sha256(GOLDEN.read_bytes()),
        "cases": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(args.out), "oracle_sha256": sha256(Path(__file__).read_bytes()),
                      "results": [{k: v for k, v in c.items() if k != "first_row_m1_expected"} for c in results]}, indent=2))


if __name__ == "__main__":
    main()
