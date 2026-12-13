#!/usr/bin/env python3
"""Seal the reviewed, offline PS-only matrix packet. Never starts a debugger."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import zipfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "build"))
from build_w3_matrix import ROOT, WORK, BASE, SPEC, REF, GOLD, inputs, sha
from verify_w3_matrix import validate, require

BASELINE = "3fda6fb0b71ff27233eeea06dfbaa5190f19dd84"
REPORT = ROOT / "reports/P7-003/20261213-w3-matrix"


def git(*args, **kwargs):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=60, **kwargs)


def stage_patch(head):
    patch = git("diff", "--no-ext-diff", "--binary", BASELINE, head, "--")
    idx = WORK / f"private-{time.time_ns()}.index"
    env = dict(os.environ, GIT_INDEX_FILE=str(idx), GIT_OPTIONAL_LOCKS="0")
    git("read-tree", BASELINE, env=env)
    git("apply", "--cached", "--binary", "--whitespace=error", "-", env=env, input=patch)
    expected = git("rev-parse", head+"^{tree}").strip()
    require(git("write-tree", env=env).strip() == expected, "patch roundtrip")
    return patch, expected.decode()


def freeze(arm, sim, guard, host, repeat):
    data = {}
    for folder in (arm, sim, host, repeat, guard):
        require((ROOT / "build").resolve() in folder.parents, "unexpected run location")
    require(arm != repeat, "independent rebuild required")
    link = {"build.json": arm, "arm-check.json": arm, "tcl-check.json": arm}
    for name in link:
        require((arm / name).read_bytes() == (repeat / name).read_bytes(), "nonrepeatable " + name)
        data[name] = (arm / name).read_bytes()
    b = json.loads(data["build.json"])
    require(b["inputs"] == inputs(), "stale ARM sources")
    for f in (arm / "PS-only").iterdir():
        require(sha(f) == sha(repeat / "PS-only" / f.name), "PS stage differs")
    for job in ("FFN3", "OUT"):
        require(b["jobs"][job]["sha256"] == sha(arm / f"{job}-ps.elf")
                == sha(repeat / f"{job}-ps.elf"), "nonrepeatable ELF")
    for path, dest in ((sim / "result.json", "rtl.json"), (host / "summary.json", "host.json"),
                       (host / "hashes.json", "host-binding.json"), (guard / "result.json", "guards.json"),
                       (WORK / "handoff.json", "handoff.json"),
                       (host / "computed-c-criterion.md", "computed-c-criterion.md")):
        data[dest] = path.read_bytes()
    data["reference.json"] = (json.dumps(dict(source_sha256=sha(REF), golden=json.loads(
        REF.read_text(encoding="utf-8"))["golden"]), indent=2) + "\n").encode()
    for evidence in (json.loads(data["rtl.json"])["sources"],
                     json.loads(data["guards.json"])["source_sha256"],
                     json.loads(data["host-binding.json"])):
        for path, digest in evidence.items():
            require(sha(ROOT / path) == digest, "stale verification " + path)
    result = json.loads(data["host.json"])
    require(result["status"] == "PASS" and result["board_tested"] is False
            and result["deployable"] is False and
            {i["job"] for i in result["cases"] if i["rc"] == 0} == {"FFN3", "OUT"},
            "HOST results")
    require(sha(guard / "xsim.log") == json.loads(data["guards.json"])["trace_sha256"], "guards")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("arm", "sim", "guard", "host", "repeat"):
        parser.add_argument("--"+key, required=True, type=lambda s: Path(s).resolve())
    args = parser.parse_args()
    require(not git("status", "--porcelain").strip(), "commit the reviewed local snapshot first")
    head = git("rev-parse", "HEAD").decode().strip()
    patch, tree = stage_patch(head)
    files = {"candidate.patch": patch, "check.py": (HERE / "verify_w3_matrix.py").read_bytes(),
             "spec.md": SPEC.read_bytes(), "README.md": (REPORT / "board-guide.md").read_bytes()}
    for name, blob in freeze(**vars(args)).items():
        require((REPORT / name).read_bytes() == blob, "unbound receipt " + name)
        files["evidence/" + name] = blob
    for p in (args.arm / "PS-only").iterdir():
        files["PS-only/" + p.name] = p.read_bytes()
    files["audit/OUT-ps.elf"] = (args.arm / "OUT-ps.elf").read_bytes()
    for name in ("navigator_w3_p1.bit", "w3_100mhz.xsa"):
        files["PL-HOLD/" + name] = (BASE / name).read_bytes()
    for name in ("summary.md", "reproduce.md", "oracle.json", "traceability.json",
                 "legacy.json", "fsbl-flow.json"):
        files["evidence/" + name] = (REPORT / name).read_bytes()
    receipts = json.loads(files["evidence/traceability.json"])
    for name, digest in receipts["evidence"].items():
        require(hashlib.sha256(files["evidence/" + name]).hexdigest() == digest, "stale " + name)
    for name, digest in receipts["sources"].items():
        require(sha(ROOT / name) == digest, "source changed " + name)
    for job in ("FFN3", "OUT"):
        for ext in ("a.u8", "b.i8", "bpanel.i8", "c.i32le"):
            name = job + "." + ext
            files["golden/" + name] = (GOLD / name).read_bytes()
        for pace in ("full", "half"):
            for ext in ("log", "i32le"):
                name = job + "-" + pace + "." + ext
                files["traces/" + name] = (args.sim / name).read_bytes()
    files["traces/guards.log"] = (args.guard / "xsim.log").read_bytes()
    for path in args.host.glob("*.stdout.txt"):
        if path.stat().st_size:
            files["traces/host/" + path.name] = path.read_bytes()
    facts = dict(head=head, base=BASELINE, tree=tree, patch_checked=True, board_tested=False,
                 deployable=False, scope="PS_ONLY_HOLD_PL", authorization="NONE",
                 stages=["--cold", "--fsbl-exit", "--hold-cpu1", "--tail", "--stage", "--observe"])
    files["manifest.json"] = (json.dumps(facts, indent=2) + "\n").encode()
    files["SHA256SUMS"] = "".join(hashlib.sha256(files[n]).hexdigest()+"  "+n+"\n"
                                 for n in sorted(files)).encode()
    validate(None, files)
    for name in ("PS-only/FFN3-0.bin", "PS-only/observe.tcl", "PL-HOLD/navigator_w3_p1.bit"):
        try:
            validate(None, dict(files, **{name: files[name][1:]}))
        except ValueError:
            continue
        raise RuntimeError("accepted altered content " + name)
    folder = ROOT / "artifacts/local" / ("W3-MATRIX-" + head[:7])
    folder.mkdir()
    dest = folder / "W3-MATRIX"
    for name, blob in files.items():
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
    subprocess.run([sys.executable, "-I", "-B", dest / "check.py"], check=True, timeout=60)
    archive = folder / (folder.name + ".zip")
    with zipfile.ZipFile(archive, "x") as z:
        for name in sorted(files):
            info = zipfile.ZipInfo("W3-MATRIX/" + name, date_time=(2026, 12, 13, 0, 0, 0))
            z.writestr(info, files[name], compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(archive) as z:
        require(z.testzip() is None and len(z.namelist()) == len(files), "archive integrity")
        validate(None, {n.removeprefix("W3-MATRIX/"): z.read(n) for n in z.namelist()})
    for f in (archive, dest / "candidate.patch", dest / "SHA256SUMS", dest / "check.py"):
        print(sha(f), f, flush=True)
    (folder / "archive.sha256").write_text(sha(archive)+"  "+archive.name+"\n", encoding="ascii")


if __name__ == "__main__":
    main()
