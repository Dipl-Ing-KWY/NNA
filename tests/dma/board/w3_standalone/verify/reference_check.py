#!/usr/bin/env python3
"""Independent fixed-input/panel/INT64 oracle check for W3 matrix fixtures."""
from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
GOLDEN = ROOT / "build/w3-asr/inputs/golden"
MANIFEST = ROOT / "reports/P7-003/20261212-w3-asr/reference.json"
MANIFEST_SHA256 = "bb074cf8ca7dbb46b04aada927b1cb8b80edf3fa38902ce0c57622d2ed98e7a2"
SHAPES = {"FFN3": (32, 192, 640, 1), "OUT": (32, 192, 2432, 114)}
PHYSICAL = {
    "FFN3": {"a": (0x08401000, 20480), "bpanel": (0x08501000, 122880),
             "c": (0x08601000, 24576), "read_commands": 52,
             "write_commands": 384, "read_bytes": 143360,
             "write_bytes": 24576, "vector_handshakes": 15360},
    "OUT": {"a": (0x08801000, 77824), "bpanel": (0x08901000, 466944),
            "c": (0x08A01000, 24576), "read_commands": 150,
            "write_commands": 384, "read_bytes": 544768,
            "write_bytes": 24576, "vector_handshakes": 58368},
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def signed_i8(data: bytes) -> list[int]:
    return [v if v < 128 else v - 256 for v in data]


def fail(message: str) -> None:
    raise SystemExit(f"FAIL: {message}")


def check(name: str, expected_meta: dict) -> dict:
    m, n, k, za = SHAPES[name]
    layout = PHYSICAL[name]
    spans = sorted((layout[role][0], layout[role][0] + layout[role][1], role)
                   for role in ("a", "bpanel", "c"))
    for base, end, role in spans:
        if base % 4096 or end <= base or end > 0x100000000:
            fail(f"{name}.{role}: invalid spec-pinned physical span {base:#x}..{end:#x}")
    for previous, current in zip(spans, spans[1:]):
        if previous[1] > current[0]:
            fail(f"{name}: physical spans overlap: {previous[2]} and {current[2]}")
    files = {suffix: (GOLDEN / f"{name}.{suffix}").read_bytes()
             for suffix in ("a.u8", "b.i8", "bpanel.i8", "c.i32le")}
    expected_sizes = {"a.u8": m * k, "b.i8": k * n,
                      "bpanel.i8": k * n, "c.i32le": m * n * 4}
    for suffix, data in files.items():
        if len(data) != expected_sizes[suffix]:
            fail(f"{name}.{suffix}: size {len(data)} != {expected_sizes[suffix]}")
        actual_hash = sha256(data)
        if actual_hash != expected_meta["sha256"][suffix]:
            fail(f"{name}.{suffix}: SHA-256 mismatch {actual_hash}")

    a, b = files["a.u8"], signed_i8(files["b.i8"])
    panel = bytearray(k * n)
    for nb in range(n // 16):
        for kk in range(k):
            for lane in range(16):
                panel[(nb * k + kk) * 16 + lane] = files["b.i8"][kk * n + nb * 16 + lane]
    if bytes(panel) != files["bpanel.i8"]:
        fail(f"{name}: Bpanel differs from independent B[k,n] repack")

    golden_words = struct.unpack("<" + "i" * (m * n), files["c.i32le"])
    checked = 0
    for row in range(m):
        arow = a[row * k:(row + 1) * k]
        for col in range(n):
            acc = sum((av - za) * b[kk * n + col] for kk, av in enumerate(arow))
            if not -(1 << 31) <= acc < (1 << 31):
                fail(f"{name}[{row},{col}]: INT32 overflow: {acc}")
            idx = row * n + col
            if acc != golden_words[idx]:
                fail(f"{name}[{row},{col}]: oracle {acc} != fixture {golden_words[idx]}")
            checked += 1
    if checked != expected_meta["outputs"]:
        fail(f"{name}: output count {checked} != manifest {expected_meta['outputs']}")
    return {"status": "PASS", "outputs_checked": checked,
            "input_bytes": expected_sizes["a.u8"] + expected_sizes["b.i8"],
            "physical": {"a": {"base": f"0x{layout['a'][0]:08x}", "bytes": layout['a'][1]},
                         "bpanel": {"base": f"0x{layout['bpanel'][0]:08x}", "bytes": layout['bpanel'][1]},
                         "c": {"base": f"0x{layout['c'][0]:08x}", "bytes": layout['c'][1]}},
            "expected_read_commands": layout["read_commands"],
            "expected_write_commands": layout["write_commands"],
            "expected_read_bytes": layout["read_bytes"],
            "expected_write_bytes": layout["write_bytes"],
            "expected_vector_handshakes": layout["vector_handshakes"],
            "files": {suffix: {"bytes": len(data), "sha256": sha256(data)}
                      for suffix, data in files.items()}}


def main() -> int:
    manifest_bytes = MANIFEST.read_bytes()
    actual_manifest_hash = sha256(manifest_bytes)
    if actual_manifest_hash != MANIFEST_SHA256:
        fail(f"reference.json SHA-256 {actual_manifest_hash} != pinned {MANIFEST_SHA256}")
    manifest = json.loads(manifest_bytes)
    results = {name: check(name, manifest["golden"][name]) for name in SHAPES}
    report = {"classification": "HOST_REFERENCE_ONLY", "manifest_sha256": actual_manifest_hash,
              "results": results,
              "dut_executed": False,
              "note": "This checks fixture provenance/arithmetic only; it does not execute matrix.c."}
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
