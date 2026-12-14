"""J1.3 candidate Golden extension; J1.2 builder and bytes remain untouched."""

from __future__ import annotations

import hashlib
import json
import re
import struct
from pathlib import Path
from typing import Any

import mai_golden

_I32_MIN = -(1 << 31)
_I32_MAX = (1 << 31) - 1
_I64_MIN = -(1 << 63)
_I64_MAX = (1 << 63) - 1


def _integer(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"{label} must be an integer in [{minimum},{maximum}]")
    return value


def _checked_i64(value: int, label: str) -> int:
    if not _I64_MIN <= value <= _I64_MAX:
        raise ValueError(f"{label} exceeds signed INT64")
    return value


def _seam_inputs(case: dict[str, Any], seam: dict[str, Any]) -> tuple[bytes, bytes]:
    expected = {"id": "seam", "pattern": "seam", "op": "GEMV", "m": 1,
                "k": 2433, "n": 17, "za": 131}
    for key, value in expected.items():
        if case.get(key) != value:
            raise ValueError(f"seam case.{key} must be {value!r}")
    if set(seam) != {"a", "b_runs", "b_points"}:
        raise ValueError("golden.seam must contain exactly a, b_runs, and b_points")

    k, n = case["k"], case["n"]
    a = bytearray(k)
    b = [0] * (k * n)
    a_overrides = seam["a"]
    if not isinstance(a_overrides, dict):
        raise ValueError("golden.seam.a must be an index-to-u8 object")
    for raw_q, raw_value in a_overrides.items():
        if not isinstance(raw_q, str) or not re.fullmatch(r"0|[1-9][0-9]*", raw_q):
            raise ValueError("golden.seam.a keys must be canonical decimal indices")
        q = _integer(int(raw_q), "golden.seam.a index", 0, k - 1)
        a[q] = _integer(raw_value, f"golden.seam.a[{raw_q}]", 0, 255)

    assigned: set[int] = set()
    runs = seam["b_runs"]
    if not isinstance(runs, list):
        raise ValueError("golden.seam.b_runs must be an array")
    for i, run in enumerate(runs):
        if not isinstance(run, list) or len(run) != 4:
            raise ValueError(f"golden.seam.b_runs[{i}] must be [lo,hi,col,value]")
        lo = _integer(run[0], f"b_runs[{i}].lo", 0, k)
        hi = _integer(run[1], f"b_runs[{i}].hi", 0, k)
        col = _integer(run[2], f"b_runs[{i}].col", 0, n - 1)
        value = _integer(run[3], f"b_runs[{i}].value", -128, 127)
        if lo >= hi:
            raise ValueError(f"golden.seam.b_runs[{i}] must have lo < hi")
        for q in range(lo, hi):
            offset = q * n + col
            if offset in assigned:
                raise ValueError(f"overlapping seam B assignments at K={q}, N={col}")
            assigned.add(offset)
            b[offset] = value

    points = seam["b_points"]
    if not isinstance(points, list):
        raise ValueError("golden.seam.b_points must be an array")
    for i, point in enumerate(points):
        if not isinstance(point, list) or len(point) != 3:
            raise ValueError(f"golden.seam.b_points[{i}] must be [k,n,value]")
        q = _integer(point[0], f"b_points[{i}].k", 0, k - 1)
        col = _integer(point[1], f"b_points[{i}].n", 0, n - 1)
        value = _integer(point[2], f"b_points[{i}].value", -128, 127)
        offset = q * n + col
        if offset in assigned:
            raise ValueError(f"overlapping seam B assignments at K={q}, N={col}")
        assigned.add(offset)
        b[offset] = value

    return bytes(a), bytes(value & 0xFF for value in b)


def _build_seam(case: dict[str, Any], seam: dict[str, Any], constants: dict[str, Any]) -> tuple[dict[str, bytes], dict[str, Any]]:
    a, b_raw = _seam_inputs(case, seam)
    k, n, za = case["k"], case["n"], case["za"]
    block = constants["MAX_K"]
    panel_cols = constants["PANEL_COLS"]
    beat = constants["BEAT_BYTES"]
    if (block, panel_cols, beat) != (2432, 16, 8):
        raise ValueError("seam requires MAX_K=2432, PANEL_COLS=16, BEAT_BYTES=8")
    b_signed = [v if v < 128 else v - 256 for v in b_raw]
    result: dict[str, bytes] = {"golden/seam/a.u8": a, "golden/seam/b.i8": b_raw}
    tiles: list[dict[str, Any]] = []
    totals = [0] * n
    tile_num = 0

    for k0 in range(0, k, block):
        tk = min(block, k - k0)
        partial = [0] * n
        for q in range(k0, k0 + tk):
            av = a[q] - za
            for col in range(n):
                partial[col] = _checked_i64(
                    partial[col] + av * b_signed[q * n + col],
                    f"seam partial K={q}, N={col}")
        if any(value < _I32_MIN or value > _I32_MAX for value in partial):
            raise ValueError("seam physical K partial cannot be represented as i32")
        for col, value in enumerate(partial):
            totals[col] = _checked_i64(totals[col] + value, f"seam total N={col}")

        tag = f"t{tile_num:03d}"
        tile_path = f"golden/seam/{tag}"
        tiles.append({"path": tile_path, "m0": 0, "k0": k0, "n0": 0,
                      "m": 1, "k": tk, "n": n, "op": case["op"]})

        a_stride = ((tk + beat - 1) // beat) * beat
        atile = bytearray(a_stride)
        atile[:tk] = a[k0:k0 + tk]
        result[tile_path + "/a.bin"] = bytes(atile)

        panel_count = (n + panel_cols - 1) // panel_cols
        btile = bytearray(panel_count * tk * panel_cols)
        for col in range(n):
            panel, lane = divmod(col, panel_cols)
            for qq in range(tk):
                src = (k0 + qq) * n + col
                dst = (panel * tk + qq) * panel_cols + lane
                btile[dst] = b_raw[src]
        result[tile_path + "/b.bin"] = bytes(btile)

        c_stride = ((4 * n + beat - 1) // beat) * beat
        ctile = bytearray(c_stride)
        for col, value in enumerate(partial):
            struct.pack_into("<i", ctile, col * 4, value)
        result[tile_path + "/c.bin"] = bytes(ctile)
        tile_num += 1

    if any(value < _I32_MIN or value > _I32_MAX for value in totals):
        raise ValueError("seam final C is outside signed INT32")
    canonical_c = b"".join(struct.pack("<i", value) for value in totals)
    result["golden/seam/c.i32le"] = canonical_c
    case_index = dict(case)
    case_index.update({"result": "OK", "tiles": tiles})
    return result, case_index


def build(schema: dict[str, Any], root: Path, digest: str) -> dict[str, bytes]:
    """Return J1.2 goldens plus the schema-driven J1.3 seam candidate in memory."""
    if not isinstance(schema, dict):
        raise ValueError("schema must be an object")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        raise ValueError("digest must be a 64-digit schema SHA-256")
    if not isinstance(root, Path):
        root = Path(root)
    golden = schema.get("golden")
    if not isinstance(golden, dict) or not isinstance(golden.get("cases"), list):
        raise ValueError("schema.golden.cases must be an array")
    seam_cases = [case for case in golden["cases"] if isinstance(case, dict) and case.get("id") == "seam"]
    if len(seam_cases) != 1 or golden["cases"][-1] is not seam_cases[0]:
        raise ValueError("golden.cases must contain exactly one final seam case")
    seam = golden.get("seam")
    if not isinstance(seam, dict):
        raise ValueError("schema.golden.seam must be an object")

    legacy_schema = dict(schema)
    legacy_golden = dict(golden)
    legacy_golden["cases"] = [case for case in golden["cases"] if case is not seam_cases[0]]
    legacy_schema["golden"] = legacy_golden
    legacy = mai_golden.build(legacy_schema, root, digest)

    index = json.loads(legacy["golden/index.json"].decode("utf-8"))
    for case in index["cases"]:
        for tile in case["tiles"]:
            tile["op"] = case["op"]
    constants = schema.get("constants")
    if not isinstance(constants, dict):
        raise ValueError("schema.constants must be an object")
    seam_files, seam_case = _build_seam(seam_cases[0], seam, constants)
    index["cases"].append(seam_case)
    legacy.update(seam_files)
    legacy["golden/index.json"] = mai_golden._json_bytes(index)
    return legacy
