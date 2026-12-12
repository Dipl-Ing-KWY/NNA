#!/usr/bin/env python3
"""Run the existing W0 raw-loader regression into the PD-01 evidence area."""
from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
import sys


def load_legacy(root: Path):
    source = root / "scripts/verification/run_matrix_raw_loader.py"
    spec = importlib.util.spec_from_file_location("pd01_legacy_matrix_loader", source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load legacy runner: {source}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--out", type=Path, default=root / "build/pd01/verify/w0-baseline")
    args, remainder = parser.parse_known_args()
    out = args.out.resolve()
    allowed = (root / "build/pd01/verify").resolve()
    if allowed not in out.parents:
        parser.error("--out must be below build/pd01/verify")
    legacy = load_legacy(root)
    legacy.OUT = out
    sys.argv = [sys.argv[0], *remainder]
    legacy.main()


if __name__ == "__main__":
    main()
