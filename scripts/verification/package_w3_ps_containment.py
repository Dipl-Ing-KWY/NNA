#!/usr/bin/env python3
"""Text-only C6 evidence, source delta and an isolated patch round trip."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time
import zipfile

sys.dont_write_bytecode = True
from audit_w3_guard_fsbl import ROOT, check, digest, dump, sha
from run_w3_ps_containment import WORK, BASE, CONTRACT, FEEDBACK, RULES, IMAGE, read, manifest, verify

REPORT = ROOT / "reports/P7-003/20261213-w3-ps-containment"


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
    check(git("rev-parse", "HEAD^").decode().strip() == BASE, "expected one local delta from f29672b")
    for key, value in receipt["sources"].items():
        check(sha(git("show", head+":"+key)) == value, "source differs from commit "+key)
    run = WORK / receipt["log"]
    check((run/"receipt.json").read_bytes() == (REPORT/"receipt.json").read_bytes(), "changed receipt")
    files = {}
    for key, value in receipt["outputs"].items():
        group, name = key.split("/", 1)
        path = (WORK / receipt["directories"][group] / name).resolve()
        check(path.is_relative_to(WORK.resolve()) and digest(path) == value, key)
        if path.suffix in (".json", ".txt", ".log") and group != "repeat":
            files["raw/"+key] = path.read_bytes()
    for f in sorted(REPORT.iterdir()):
        if f.suffix in (".md", ".json"):
            files["report/"+f.name] = f.read_bytes()
    files["contract/"+CONTRACT.name] = CONTRACT.read_bytes()
    files["contract/"+FEEDBACK.name] = FEEDBACK.read_bytes()
    files["contract/"+RULES.name] = RULES.read_bytes()
    files["README.txt"] = ("OFFLINE ONLY. DO NOT LOAD. HOLD ALL SIX GATES.\n"
                           "Read report/checklist.md first. No JTAG, powered test, or retrial is authorized.\n"
                           "Baseline "+BASE+"\nCommit "+head+"\n").encode()
    for key, value in files.items():
        check(Path(key).suffix in (".md", ".txt", ".json", ".log") and b"\x00" not in value, "binary "+key)
        value.decode("utf-8")
    files["SHA256SUMS"] = sums(files)
    tmp = WORK / f"archive-{time.time_ns()}"
    tmp.mkdir()
    patch, tree = source_patch(head, tmp)
    label = "W3-CONTAIN-"+head[:7]
    bundle = tmp / (label+"-OFFLINE.zip")
    with zipfile.ZipFile(bundle, "x", compression=zipfile.ZIP_DEFLATED) as z:
        for name, buf in sorted(files.items()):
            item = zipfile.ZipInfo(name, (2026, 12, 13, 0, 0, 0))
            z.writestr(item, buf, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(bundle) as z:
        check(z.testzip() is None and sorted(z.namelist()) == sorted(files), "archive entries")
        for key in files:
            check(z.read(key) == files[key], key)
        for key in files:
            if key.startswith(("raw/boot/", "raw/run/")) and key.endswith(".json"):
                f = (tmp/key).resolve()
                check(f.is_relative_to(tmp.resolve()), "archive path")
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(z.read(key))
    verification = verify(tmp/"raw/boot", tmp/"raw/run")
    check(verification == read(tmp/"raw/run/checks.json"), "archived semantic check")
    check(verification == read(REPORT/"checks.json") and read(REPORT/"aon-check.json") ==
          json.loads(files["raw/aon/aon-check.json"]), "tracked summaries")
    out = ROOT/"artifacts/local"/label
    out.mkdir(exist_ok=False)
    (out / bundle.name).write_bytes(bundle.read_bytes())
    (out / (label+".patch")).write_bytes(patch)
    (out / "checklist.md").write_bytes((REPORT/"checklist.md").read_bytes())
    dump(out/"archive-check.json", dict(head=head, base=BASE, verified_tree=tree, patch_round_trip=True,
         archive_sha256=digest(bundle), entries=len(files), model_hash_only=IMAGE, included_images=0, deployable=False,
         six_gates="HOLD", replayed=verification["counts"], mutations_rejected=len(verification["rejected"])))
    (out/"SHA256SUMS").write_bytes(sums({f.name: f.read_bytes() for f in out.iterdir()}))
    print("OFFLINE_ARCHIVE_ONLY", out, "archive", digest(bundle), "patch", sha(patch), "tree", tree)


if __name__ == "__main__":
    check(len(sys.argv) == 1, "no field or loading options")
    archive()
