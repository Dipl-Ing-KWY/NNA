#!/usr/bin/env python3
"""Archive the bound offline run. No FSBL, G4 executable, or field runner."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time
import zipfile

sys.dont_write_bytecode = True
from audit_w3_guard_fsbl import ROOT, WORK, check, digest, dump, sha
from run_w3_ps_guard import BASE, PIN, SPEC, VERIFY, TRACE, HERE, read, manifest

REPORT = ROOT / "reports/P7-003/20261213-w3-ps-guard"


def git(*args, **kwargs):
    return subprocess.run(["git", *args], cwd=ROOT, timeout=60, stdout=subprocess.PIPE,
                          check=True, **kwargs).stdout


def source_patch(head, tmp):
    patch = git("diff", "--binary", "--no-ext-diff", "--no-renames", BASE, head, "--")
    env = dict(os.environ, GIT_INDEX_FILE=str(tmp / "private.index"), GIT_OPTIONAL_LOCKS="0")
    git("read-tree", BASE, env=env)
    git("apply", "--cached", "--binary", "--whitespace=error", "-", input=patch, env=env)
    tree = git("rev-parse", head+"^{tree}").strip()
    check(git("write-tree", env=env).strip() == tree, "patch round trip")
    return patch, tree.decode()


def sums(files):
    return "".join(f"{sha(data)}  {key}\n" for key, data in sorted(files.items())).encode()


def archive():
    receipt = read(REPORT/"receipt.json")
    check(receipt["sources"] == manifest() and receipt["six_gates"] == "HOLD"
          and receipt["result"] == "OFFLINE_CHECKS_COMPLETE" and not receipt["deployable"]
          and not receipt["board_tested"], "binding or scope")
    check(not git("status", "--porcelain", "--untracked-files=normal").strip(), "requires clean snapshot")
    head = git("rev-parse", "HEAD").decode().strip()
    check(git("rev-parse", "HEAD^").decode().strip() == BASE, "expected one local delta from 910dc8b")
    run = WORK / receipt["log"]
    check((run/"receipt.json").read_bytes() == (REPORT/"receipt.json").read_bytes(), "changed receipt")
    files = {}
    for key, value in receipt["outputs"].items():
        group, name = key.split("/", 1)
        path = (WORK / receipt["directories"][group] / name).resolve()
        check(path.is_relative_to(WORK.resolve()) and digest(path) == value, key)
        if path.suffix in (".json", ".txt") or key == "guard/guard.elf":
            files["raw/"+key] = path.read_bytes()
    for f in sorted(run.glob("*.json")):
        files["commands/"+f.name] = f.read_bytes()
    for f in sorted(REPORT.iterdir()):
        if f.suffix in (".md", ".json"):
            files["report/"+f.name] = f.read_bytes()
    files["contract/"+SPEC.name] = SPEC.read_bytes()
    files["contract/guard_criteria.md"] = (ROOT / "tests/dma/board/w3_standalone/verify/guard_criteria.md").read_bytes()
    files["README.txt"] = ("OFFLINE ONLY. DO NOT LOAD. HOLD ALL SIX GATES.\n"
                           "Read report/checklist.md first. No JTAG, powered test, or retrial is authorized.\n"
                           "Baseline "+BASE+"\nCommit "+head+"\n").encode()
    check([k for k in files if k.endswith(".elf")] == ["raw/guard/guard.elf"] and
          sha(files["raw/guard/guard.elf"]) == PIN, "guard archive")
    check(not any(k.endswith((".bit", ".bin", ".tcl", ".xsa", ".o", ".py", ".cmd")) for k in files), "unexpected")
    files["SHA256SUMS"] = sums(files)
    tmp = WORK / f"archive-{time.time_ns()}"
    tmp.mkdir()
    patch, tree = source_patch(head, tmp)
    label = "W3-GUARD-"+head[:7]
    bundle = tmp / (label+"-OFFLINE.zip")
    with zipfile.ZipFile(bundle, "x", compression=zipfile.ZIP_DEFLATED) as z:
        for name, buf in sorted(files.items()):
            item = zipfile.ZipInfo(name, (2026, 12, 13, 0, 0, 0))
            z.writestr(item, buf, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(bundle) as z:
        check(z.testzip() is None and sorted(z.namelist()) == sorted(files), "archive entries")
        for key in files:
            check(z.read(key) == files[key], key)
        for key in ("raw/guard/guard.elf", "raw/model/scenarios.json"):
            (tmp/Path(key).name).write_bytes(z.read(key))
    verification = []
    for script, key, report_key in ((VERIFY, "guard-check.json", "guard"), (TRACE, "trace-check.json", "model"),
                                    (HERE/"replay_w3_guard_boundaries.py", "boundaries.json", "guard")):
        cmd = [sys.executable, "-B", str(script.relative_to(ROOT)), str(tmp.relative_to(ROOT))]
        p = subprocess.run(cmd, cwd=ROOT, env=dict(os.environ, TMP=str(tmp), TEMP=str(tmp), PYTHONUTF8="1"),
                           timeout=180, capture_output=True)
        check(p.returncode == 0, p.stdout[-512:]+p.stderr[-512:])
        result = read(tmp/key)
        original = json.loads(files["raw/"+report_key+"/"+key])
        if "input" in result:
            result["input"].pop("path", None)
            original["input"].pop("path", None)
        check(result == original, "archive replay "+key)
        verification.append(dict(argv=cmd, rc=p.returncode, result_sha256=digest(tmp/key),
                                 stdout=p.stdout.decode(), stderr=p.stderr.decode()))
    out = ROOT/"artifacts/local"/label
    out.mkdir(exist_ok=False)
    (out / bundle.name).write_bytes(bundle.read_bytes())
    (out / (label+".patch")).write_bytes(patch)
    (out / "checklist.md").write_bytes((REPORT/"checklist.md").read_bytes())
    dump(out/"archive-check.json", dict(head=head, base=BASE, verified_tree=tree, patch_round_trip=True,
         archive_sha256=digest(bundle), entries=len(files), guard_sha256=PIN, deployable=False,
         six_gates="HOLD", checks=verification))
    (out/"SHA256SUMS").write_bytes(sums({f.name: f.read_bytes() for f in out.iterdir()}))
    print("OFFLINE_ARCHIVE_ONLY", out, "archive", digest(bundle), "patch", sha(patch), "tree", tree)


if __name__ == "__main__":
    check(len(sys.argv) == 1, "no field or loading options")
    archive()
