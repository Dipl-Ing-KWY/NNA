#!/usr/bin/env python3
"""Read sealed inputs and reapply both Bee patches to disposable private Git indexes."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess as sp
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
A = ROOT.parent / "NNA-J4-N2/artifacts/local/J4/N2/6df0d1b"
B = ROOT.parent / "Bienenstock-J4-N2"
S = B / "build/n2/seal-02"
PEER = ROOT.parent / "Bienenstock-J4-N3/reports/J4/20261215-board"
R = ROOT / "reports/J4/20261215-board"
PINS = {
    A / "NNA-N2-6df0d1b-review.zip": "f07cf4b0ef7fde7aca8b55b59c80bf5b58493537cfe28ac910f79fe47648967b",
    A / "NNA-N2-6df0d1b.patch": "b4dbc0f53664241a8c2dccd74e4f45af8be108634f4e64c584758f4b387149a1",
    S / "FINAL.json": "a86d8aae9294b0dee4ddc07d9013a20e4e377b633450ec6a3d43b13326792731",
    R / "platform-contract.json": "b48d7b83e01b8fde89bce52484bea50e0e8e1f6135bad4859890d103a48b2e96",
    ROOT / "contracts/mai_v2_j13/schema.json": "6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e",
    ROOT / "reports/J1/20261214-j13-errata/MAI-v2-J1.3-E1.md":
        "c779346e362e149c01820a992337eef5ee2df62cf8bcb2b446de3d890d64b62d",
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def archive(path, index):
    with zipfile.ZipFile(path) as z:
        h = json.loads(z.read(index))
        names = z.namelist()
        check(not h["deployable"] and len(names) == len(set(names)) and
              set(names) == set(h["sha256"]) | {index}, "unindexed member")
        for p, sha in h["sha256"].items():
            check(sha256(z.read(p)).hexdigest() == sha, p)
        return h


def trees(receipt):
    # No writes to the other team's gitdir, primary index or working tree.
    index = B / ".git/index"
    before = digest(index)
    results = {}
    scratch = ROOT / "build/n3-intake"
    scratch.mkdir(parents=True, exist_ok=True)
    check(scratch.resolve() == scratch and ROOT.drive == "D:", "private D: directory")
    for patch, base in (("J4-N2.patch", receipt["input_tree"]), ("J4-N2-from-develop.patch", receipt["head"])):
        tmp = Path(tempfile.mkdtemp(dir=scratch, prefix="objects-"))
        obj = tmp / "objects"
        obj.mkdir()
        env = dict(os.environ, GIT_OBJECT_DIRECTORY=str(obj), GIT_INDEX_FILE=str(tmp / "index"),
                   GIT_ALTERNATE_OBJECT_DIRECTORIES=str(B / ".git/objects"), GIT_OPTIONAL_LOCKS="0")

        def git(*args):
            return sp.check_output(["git", "--git-dir", str(B / ".git"), "--work-tree", str(tmp),
                                    *args], env=env, cwd=tmp, text=True).strip()

        git("read-tree", base)
        git("apply", "--cached", "--whitespace=nowarn", str(S / patch))
        result = git("write-tree")
        check(result == receipt["tree"], "restored tree mismatch")
        results[patch] = {"from": base, "to": result, "sha256": digest(S / patch)}
    check(digest(index) == before, "primary index changed")
    return results


def main():
    for path, want in PINS.items():
        check(digest(path) == want, str(path))
    contract = json.loads((R / "platform-contract.json").read_bytes())
    original = archive(A / "NNA-N2-6df0d1b-review.zip", "index.json")
    check(original["head"] == contract["base_commit"], "N2 commit mismatch")
    bee = json.loads((S / "FINAL.json").read_bytes())
    for name, stats in bee["artifacts"].items():
        check(digest(B / name) == stats["sha256"] and (B / name).stat().st_size == stats["bytes"], name)
    b = archive(S / "N2-source-evidence.zip", "EVIDENCE.json")
    receipt = json.loads((S / "patch-receipt.json").read_bytes())
    check(b["source_tree"] == bee["source_tree"] == contract["n2"]["bee_tree"] == receipt["tree"],
          "source tree mismatch")
    peer = json.loads((PEER / "linux-dependencies.json").read_bytes())
    check(peer["contract"]["sha256"] == digest(R / "platform-contract.json") and
          peer["contract"]["parent"] == contract["n2"] and peer["state"] == "HOLD" and
          peer["contract"]["candidate_build_id"] == contract["candidate_build_id"] and
          peer["intake_sha256"] == digest(PEER / "intake.json"), "peer input mismatch")
    report = dict(pins={path.name: sha for path, sha in PINS.items()}, peer=digest(PEER / "linux-dependencies.json"),
                  bee_members=len(b["sha256"]), nna_members=len(original["sha256"]),
                  bee_artifacts=len(bee["artifacts"]), patches=trees(receipt),
                  status="HOLD", hardware_executed=False, deployable=False, user_accepted=False)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
