#!/usr/bin/env python3
"""Verify the frozen worktree, then write two separate local ZIPs and a checked source diff."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time
import zipfile

sys.dont_write_bytecode = True
from check_w3_ps_batch import FIELD, OFFLINE, NAMES, SLIM, check, manifest, sha, verify
from run_w3_ps_batch import BASE, HERE, ROOT, WORK, CONTRACT, SCOPE, digest, save

REPORT = ROOT / "reports/P7-003/20261213-w3-ps-batch"
CRITERIA = ROOT / "tests/dma/board/w3_standalone/verify/batch_criteria.md"


def git(*args, **kw):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, stdout=subprocess.PIPE, **kw).stdout


def source_diff(head):
    delta = git("diff", "--binary", "--no-ext-diff", "--no-renames", BASE, head, "--")
    idx = WORK / f"ps-batch-{time.time_ns()}.index"
    env = dict(os.environ, GIT_INDEX_FILE=str(idx), GIT_OPTIONAL_LOCKS="0")
    git("read-tree", BASE, env=env)
    git("apply", "--cached", "--binary", "--whitespace=error", "-", input=delta, env=env)
    tree = git("rev-parse", head+"^{tree}").strip()
    check(git("write-tree", env=env).strip() == tree, "source diff failed round trip")
    return delta, tree.decode()


def make_files(run, slim):
    source = run / "identity" if slim else run
    files = {}
    for name in sorted(SLIM if slim else NAMES):
        if name == "SHA256SUMS":
            continue
        if name.startswith("PS-only/") or name == "entry.sha256":
            p = source / name
        elif name == "check.py":
            p = HERE / "check_w3_ps_batch.py"
        elif name == "README.md":
            p = REPORT / "board-guide.md"
        elif name.endswith(CONTRACT.name):
            p = CONTRACT
        elif name.endswith(SCOPE.name):
            p = SCOPE
        elif name.endswith(CRITERIA.name):
            p = CRITERIA
        else:
            p = REPORT / Path(name).name
        files[name] = p.read_bytes()
    files["SHA256SUMS"] = manifest(files)
    check(verify(files) == (FIELD if slim else OFFLINE), "wrong audience")
    return files


def negatives(files):
    cases = {}
    for mode in ("remove", "modify", "extra", "old receipt", "rehashed script",
                 "rehashed image", "rehashed scope", "wrong sidecar", "log loss"):
        bad = files.copy()
        if mode == "remove":
            bad.pop("PS-only/observe.tcl")
        elif mode == "modify":
            bad["README.md"] += b"x"
        elif mode == "extra":
            bad["unexpected.bit"] = b""
        elif mode == "old receipt":
            bad["w3-ps-custody/0.started"] = b""
        elif mode == "rehashed script":
            bad["PS-only/observe.tcl"] += b"\n"
            bad["entry.sha256"] = (sha(bad["PS-only/observe.tcl"]) + "\n").encode()
        elif mode == "rehashed image":
            if "PS-only/FFN3-0.bin" not in bad:
                continue
            bad["PS-only/FFN3-0.bin"] = b""
        elif mode == "rehashed scope":
            meta = json.loads(bad["evidence/binding.json"])
            meta["board_authorized"] = True
            bad["evidence/binding.json"] = json.dumps(meta).encode()
        elif mode == "wrong sidecar":
            bad["entry.sha256"] = b"0"*64 + b"\n"
        elif mode == "log loss":
            bad["evidence/identity-check.json"] = b"{}"
        if mode != "modify":
            bad["SHA256SUMS"] = manifest(bad)
        try:
            verify(bad)
        except ValueError as exc:
            cases[mode] = str(exc)
        else:
            raise ValueError("checker accepted " + mode)
    return cases


def publish(dest, label, sha7, files):
    output = dest / label
    output.mkdir()
    archive = dest / f"{label}-{sha7}.zip"
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as z:
        for name, blob in sorted(files.items()):
            path = output / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(blob)
            info = zipfile.ZipInfo(label + "/" + name, date_time=(2026, 12, 13, 0, 0, 0))
            z.writestr(info, blob, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(archive) as z:
        check(z.testzip() is None and z.namelist() == [label+"/"+n for n in sorted(files)], "ZIP integrity")
        blobs = {k: z.read(label + "/" + k) for k in files}
        check(blobs == files and verify(blobs), "ZIP byte comparison")
    subprocess.run(["D:/Python/python.exe", "-I", "-B", str(output / "check.py")],
                   cwd=output, check=True, timeout=30)
    return dict(archive=archive.name, files=len(files), bytes=archive.stat().st_size,
                zip_sha256=digest(archive), script=sha(files["PS-only/observe.tcl"]),
                manifest=sha(files["SHA256SUMS"]), checker=sha(files["check.py"]),
                refused=negatives(files))


def main():
    directory = Path(sys.argv[1]).resolve()
    check(directory.parent == WORK.resolve() and directory.name.startswith("batch-run-"), "isolated run")
    check(not git("status", "--porcelain").strip(), "commit the verified local snapshot before sealing")
    head = git("rev-parse", "HEAD").decode().strip()
    git("merge-base", "--is-ancestor", BASE, head)
    binding = json.loads((REPORT / "binding.json").read_bytes())
    for name, expected in binding["sources"].items():
        check(digest(ROOT / name) == expected, "source drift " + name)
    for name in [*binding["evidence"], "binding.json"]:
        check(digest(directory / name) == digest(REPORT / name), "evidence drift " + name)
    patch, tree = source_diff(head)
    short = head[:7]
    kits = {"W3-IDENTITY": make_files(directory, True), "W3-PS-BATCH": make_files(directory, False)}
    dest = ROOT / "artifacts/local" / ("W3-PS-" + short)
    dest.mkdir()
    artifact = dest / ("0bf72cb.." + short + ".patch")
    artifact.write_bytes(patch)
    result = dict(base=BASE, head=head, tree=tree, source_patch=artifact.name, patch_sha256=sha(patch),
                  patch_roundtrip=True, board_tested=False, authorization="NONE", real_dma=False,
                  kits={k: publish(dest, k, short, v) for k, v in kits.items()})
    save(dest / "receipts.json", result)
    print(dest, json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
