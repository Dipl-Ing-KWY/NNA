#!/usr/bin/env python3
"""Exercise offline publication failure paths with private, synthetic files only."""
from pathlib import Path
import copy
import os
import sys
import tempfile
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / "scripts/verification"))
import pair_mai_j3 as pair


def refused(record):
    try:
        pair.publish_local(record)
    except (OSError, RuntimeError):
        return
    raise AssertionError("publication unexpectedly succeeded")


def need(ok):
    if not ok:
        raise AssertionError("unexpected published state")


def run():
    base = BASE / "build/j3-check"
    need(BASE.drive.upper() == "D:" and base.resolve() == base)
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, prefix="publication-") as tmp:
        root = Path(tmp)
        stage = root/"files"
        stage.mkdir()
        target = root/"reports/paired.json"
        target.parent.mkdir()
        export = root/"build/j3/r03/post/export"
        export.mkdir(parents=True)
        with patch.multiple(pair, ROOT=root, STAGE=stage, OUTPUT=target):
            record = dict(deployable=False, user_accepted=False, production_build_allowlist=[],
                          interface=dict(sha256=pair.IFACE_SHA), hardware_executed=False,
                          boot_image=None, linux_candidate=None, xsa=None, bitstream=None,
                          cross_checked=False, revision="r03", physical_variant="post")
            with (stage/".pairing.lock").open("xb"):
                refused(record)
                need(not target.exists())
            (stage/".pairing.lock").unlink()
            pair.publish_local(record)
            candidate = copy.deepcopy(record)
            for k, ext in (("xsa",".xsa"),("bitstream",".bit")):
                p = export/(pair.hw.TOP+ext)
                p.write_bytes(("fixture only "+ext).encode())
                candidate[k] = pair.ref(p)
                candidate[k]["path"] = "files/"+p.name
            bad = copy.deepcopy(candidate)
            bad["bitstream"]["sha256"] = "0"*64
            refused(bad)
            need(not list(stage.iterdir()) and pair.read(target) == record)
            with patch.object(os, "replace", side_effect=OSError("injected final rename failure")):
                refused(candidate)
            need(not list(stage.iterdir()) and pair.read(target) == record)
            bad = dict(candidate, deployable=True)
            refused(bad)
            need(not list(stage.iterdir()) and pair.read(target) == record)
            pair.publish_local(candidate)
            pair.publish_local(candidate)
            need(len(list(stage.iterdir())) == 2 and pair.read(target) == candidate)
            refused(record)
            refused(dict(candidate,bitstream=None))
            need(pair.read(target) == candidate and len(list(stage.iterdir())) == 2)
            for k in ("xsa", "bitstream"):
                need(candidate[k] == pair.ref(root/candidate[k]["path"]))
    print("J3_PUBLICATION_PASS writer exclusion, hash, rename rollback, reject enable, idempotent, no regression, no half-pair")


if __name__ == "__main__":
    run()
