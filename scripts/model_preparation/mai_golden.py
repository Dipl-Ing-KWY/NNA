"""Deterministic arithmetic and physical-tile MAI v2 golden bundle builder.

This module intentionally has no RTL or filesystem-writing dependency. The caller
owns transactionality and writes the returned relative-path/byte mapping.
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
from pathlib import Path
from typing import Any


_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")
_I32_MIN = -(1 << 31)
_I32_MAX = (1 << 31) - 1
_U8_MAX = 255
_I8_MIN = -128
_I8_MAX = 127


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _required_int(value: Any, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{label} must be an integer >= {minimum}")
    return value


def _align(value: int, alignment: int) -> int:
    return ((value + alignment - 1) // alignment) * alignment


def _load_fixture(root: Path, pattern: str, fixture_spec: dict[str, Any]) -> tuple[bytes, bytes, int, int]:
    base = Path("reports/P7-001/20261201-u2-t5-byte-02")
    a_path = root / base / f"{pattern}.a.bin"
    b_path = root / base / f"{pattern}.b.bin"
    a = a_path.read_bytes()
    b = b_path.read_bytes()
    for key, blob in (("a_sha256", a), ("b_sha256", b)):
        expected = fixture_spec.get(key)
        if not isinstance(expected, str) or _sha256(blob) != expected.lower():
            raise ValueError(f"{pattern} fixture {key} mismatch")
    if len(a) % 32 or len(b) % (192 * 1):
        raise ValueError(f"{pattern} fixture has invalid matrix byte length")
    k_a = len(a) // 32
    k_b = len(b) // 192
    if k_a != k_b or k_a <= 0:
        raise ValueError(f"{pattern} fixture A/B K dimensions disagree")
    return a, b, k_a, 192


def _validate_constants(constants: dict[str, Any]) -> dict[str, int]:
    required = ("MAX_M", "MAX_K", "MAX_N", "BEAT_BYTES", "PANEL_COLS", "OP_GEMM", "OP_GEMV")
    values = {key: _required_int(constants.get(key), f"constants.{key}", minimum=1) for key in required}
    if values["BEAT_BYTES"] != 8 or values["PANEL_COLS"] != 16:
        raise ValueError("MAI v2 golden requires BEAT_BYTES=8 and PANEL_COLS=16")
    if values["MAX_M"] != 32 or values["MAX_K"] != 2432 or values["MAX_N"] != 192:
        raise ValueError("schema constants do not match the supported MAI v2 limits")
    if values["OP_GEMM"] == values["OP_GEMV"]:
        raise ValueError("OP_GEMM and OP_GEMV must differ")
    return values


def build(schema: dict[str, Any], root: Path, digest: str) -> dict[str, bytes]:
    """Build all arithmetic and tiled goldens in memory.

    Returned keys are POSIX relative paths rooted at ``golden/``. ``digest`` is
    the caller-computed SHA-256 identity of the canonical schema bytes.
    """
    if not isinstance(schema, dict):
        raise ValueError("schema must be an object")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        raise ValueError("digest must be a 64-digit schema SHA-256")
    if not isinstance(root, Path):
        root = Path(root)
    constants = schema.get("constants")
    if not isinstance(constants, dict):
        raise ValueError("schema.constants must be an object")
    cst = _validate_constants(constants)
    golden = schema.get("golden")
    if not isinstance(golden, dict) or not isinstance(golden.get("cases"), list):
        raise ValueError("schema.golden.cases must be an array")
    fixtures = golden.get("fixtures", {})
    if not isinstance(fixtures, dict):
        raise ValueError("schema.golden.fixtures must be an object")

    result: dict[str, bytes] = {}
    index_cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    for case_number, src in enumerate(golden["cases"]):
        if not isinstance(src, dict):
            raise ValueError(f"golden.cases[{case_number}] must be an object")
        case = dict(src)
        case_id = case.get("id")
        if not isinstance(case_id, str) or not _ID_RE.fullmatch(case_id) or case_id in (".", ".."):
            raise ValueError(f"golden.cases[{case_number}].id is invalid")
        if case_id in seen:
            raise ValueError(f"duplicate golden case id: {case_id}")
        seen.add(case_id)
        op = case.get("op")
        if op not in ("GEMM", "GEMV"):
            raise ValueError(f"{case_id}.op must be GEMM or GEMV")
        m = _required_int(case.get("m"), f"{case_id}.m", minimum=1)
        k = _required_int(case.get("k"), f"{case_id}.k", minimum=1)
        n = _required_int(case.get("n"), f"{case_id}.n", minimum=1)
        za = _required_int(case.get("za"), f"{case_id}.za")
        if za > _U8_MAX:
            raise ValueError(f"{case_id}.za must be in [0,255]")
        if op == "GEMV" and m != 1:
            raise ValueError(f"{case_id}: GEMV requires M=1")
        if op == "GEMM" and cst["OP_GEMM"] == cst["OP_GEMV"]:
            raise ValueError("operation constants are invalid")
        pattern = case.get("pattern")

        if pattern in ("p1", "p2"):
            fspec = fixtures.get(pattern)
            if not isinstance(fspec, dict):
                raise ValueError(f"golden.fixtures.{pattern} is required")
            full_a, full_b, fixture_k, fixture_n = _load_fixture(root, pattern, fspec)
            if (m, k, n) != (32, fixture_k, fixture_n):
                raise ValueError(f"{case_id}: {pattern} fixture cases must use M=32,K={fixture_k},N=192")
            a = full_a
            b_raw = full_b
        elif pattern == "mix":
            a = bytes((73 * r + 29 * q + 11) & 0xFF for r in range(m) for q in range(k))
            b_raw = bytes((151 * q + 47 * col + 128) & 0xFF for q in range(k) for col in range(n))
        elif pattern == "positive":
            if za != 255:
                raise ValueError(f"{case_id}: positive pattern requires Za=255")
            a = bytes([0]) * (m * k)
            b_raw = bytes([0x80]) * (k * n)
        elif pattern == "negative":
            if za != 0:
                raise ValueError(f"{case_id}: negative pattern requires Za=0")
            a = bytes([255]) * (m * k)
            b_raw = bytes([0x80]) * (k * n)
        elif pattern == "cancel":
            if k != 70528:
                raise ValueError(f"{case_id}: cancel pattern requires schema K=70528")
            if za != 255:
                raise ValueError(f"{case_id}: cancel pattern requires Za=255")
            a = bytes([0]) * (m * k)
            b_raw = bytes((0x80 if q < 68096 else 0x7F) for q in range(k) for _ in range(n))
        else:
            raise ValueError(f"{case_id}.pattern is unsupported")

        if len(a) != m * k or len(b_raw) != k * n:
            raise ValueError(f"{case_id}: generated input dimensions do not match M/K/N")
        b_signed = [v if v < 128 else v - 256 for v in b_raw]
        case_prefix = f"golden/{case_id}/"
        result[case_prefix + "a.u8"] = a
        result[case_prefix + "b.i8"] = b_raw

        # Exact wide-integer oracle; Python integers intentionally avoid early overflow.
        totals = [[0] * n for _ in range(m)]
        tiles: list[dict[str, Any]] = []
        tile_num = 0
        for m0 in range(0, m, cst["MAX_M"]):
            tm = min(cst["MAX_M"], m - m0)
            for n0 in range(0, n, cst["MAX_N"]):
                tn = min(cst["MAX_N"], n - n0)
                for k0 in range(0, k, cst["MAX_K"]):
                    tk = min(cst["MAX_K"], k - k0)
                    partial = [[0] * tn for _ in range(tm)]
                    for rr in range(tm):
                        abase = (m0 + rr) * k + k0
                        for qq in range(tk):
                            av = a[abase + qq] - za
                            bbase = (k0 + qq) * n + n0
                            for cc in range(tn):
                                partial[rr][cc] += av * b_signed[bbase + cc]
                    # By the architectural bounds a single MAX_K partial fits int32.
                    if any(v < _I32_MIN or v > _I32_MAX for row in partial for v in row):
                        raise ValueError(f"{case_id}: physical K partial cannot be represented as i32")
                    for rr in range(tm):
                        for cc in range(tn):
                            totals[m0 + rr][n0 + cc] += partial[rr][cc]

                    tag = f"t{tile_num:03d}"
                    tile_path = case_prefix + tag
                    tiles.append({"path": tile_path, "m0": m0, "k0": k0, "n0": n0, "m": tm, "k": tk, "n": tn})

                    # A is row-major with 8-byte K stride and zero tail fill.
                    a_stride = _align(tk, cst["BEAT_BYTES"])
                    atile = bytearray(tm * a_stride)
                    for rr in range(tm):
                        start = (m0 + rr) * k + k0
                        atile[rr * a_stride:rr * a_stride + tk] = a[start:start + tk]
                    result[tile_path + "/a.bin"] = bytes(atile)

                    # Bpanel-v1: panel-major, then K, then lane; tail lanes are zero.
                    panel_count = (tn + cst["PANEL_COLS"] - 1) // cst["PANEL_COLS"]
                    btile = bytearray(panel_count * tk * cst["PANEL_COLS"])
                    for local_col in range(tn):
                        panel, lane = divmod(local_col, cst["PANEL_COLS"])
                        for qq in range(tk):
                            src_index = (k0 + qq) * n + n0 + local_col
                            dst_index = (panel * tk + qq) * cst["PANEL_COLS"] + lane
                            btile[dst_index] = b_raw[src_index]
                    result[tile_path + "/b.bin"] = bytes(btile)

                    # C holds this tile's K partial, row-major with aligned byte stride.
                    c_stride = _align(4 * tn, cst["BEAT_BYTES"])
                    ctile = bytearray(tm * c_stride)
                    for rr in range(tm):
                        for cc in range(tn):
                            struct.pack_into("<i", ctile, rr * c_stride + cc * 4, partial[rr][cc])
                    result[tile_path + "/c.bin"] = bytes(ctile)
                    tile_num += 1

        overflow = any(v < _I32_MIN or v > _I32_MAX for row in totals for v in row)
        case_result = "OVERFLOW" if overflow else "OK"
        canonical_c: bytes | None = None
        if not overflow:
            cout = bytearray(m * n * 4)
            for rr in range(m):
                for cc in range(n):
                    struct.pack_into("<i", cout, (rr * n + cc) * 4, totals[rr][cc])
            canonical_c = bytes(cout)
            result[case_prefix + "c.i32le"] = canonical_c
        if pattern in ("p1", "p2"):
            expected_c = fixtures[pattern].get("c_sha256")
            if not isinstance(expected_c, str) or canonical_c is None or _sha256(canonical_c) != expected_c.lower():
                raise ValueError(f"{case_id}: {pattern} fixture c_sha256 mismatch")
        case.update({"result": case_result, "tiles": tiles})
        index_cases.append(case)

    result["golden/index.json"] = _json_bytes({"schema_sha256": digest.lower(), "cases": index_cases})
    return result

