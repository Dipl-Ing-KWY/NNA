#!/usr/bin/env python3
"""Offline only. Exercise a fresh candidate and a copy of the archived stepwise entry."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

sys.dont_write_bytecode = True
from replay_w3_ps_batch import CONTRACT, ORIGINAL, ROOT, WORK, digest, require, trial
from stage_w3_ps_batch import FROZEN, PINNED, stage

HERE = Path(__file__).resolve().parent
BASE = "0bf72cb5120864da3ce4008f3faec5ecc65b79f9"
SCOPE = ROOT / "docs/spec/implementation/NAVIGATOR_W3_PS_SCOPE.md"
SCOPE_SUM = "8eded7978c32607fb7c0c4aa9ba368e9a603eb28ee10fe8d0f11db0b88333979"
FROZEN_ZIP = FROZEN.parents[1] / "W3-MATRIX-0bf72cb.zip"
HISTORY = Path("D:/Github_Project/ASR_Accelerator/reports/P4-006/20261126-board-campaign/raw/vector-generate.log")
FROZEN_SUM = "c7acb720ff84cb95d67773f17de98daec4809f1ff43791afc79403009879d519"
SPEC_SUM = "d75b445e6daed7e4e22d1b827e601147b18b1b706499d0329a099d61ba6cb0b3"
OLD_SCRIPT = "310fddf75b28caa4085830d9ee45fe80c169732ac49be102888346af57dd7a64"
ROLLBACK = {
    "BOOT.BIN": "098eb883b51a82c3353b0214c771bc4fb2b2bd6bd0ab44ae3607d5449d0c9649",
    "boot.scr": "4c7ed60cad10872084bf727b2c9ab0eca9eab992635cf3abf67dfe7ed9cc7807",
    "image.ub": "d1a9094765992820d0eaff97ee9a446d337c3c1fe6087db4beb567abffbeb43b",
}


def save(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, sort_keys=True)
        f.write("\n")


def frozen_evidence(log):
    require(digest(SCOPE) == SCOPE_SUM and digest(CONTRACT) == SPEC_SUM and digest(FROZEN_ZIP) == FROZEN_SUM,
            "check archived package / reviewed specification")
    trace = json.loads((ORIGINAL / "traceability.json").read_bytes())
    for name, value in trace["tools"].items():
        require(digest(name) == value, "tool identity " + name)
    for name, value in ROLLBACK.items():
        require(digest(ROOT / "build/w3-asr/sd-w3/rollback" / name) == value,
                "historical rollback copy drift " + name)
    ref = ORIGINAL / "reference.json"
    require(digest(ref) == trace["evidence"][ref.name], "W3 reference digest")
    require(digest(log) == "269c2a16cb6146ad86b62b3a2fd87816c0eb6b355aa18f3095d96b696ea28fa6",
            "P4-006 archive digest")
    prior = {item["name"].upper(): item["aggregate_sha256"]
             for item in json.loads(log.read_bytes())["blocks"]}
    reference = json.loads(ref.read_bytes())["golden"]
    jobs = {}
    for task in ("FFN3", "OUT"):
        job = reference[task]
        name = task + ".c.i32le"
        c = FROZEN.parent / "golden" / name
        d = ROOT / "build/w3-asr/inputs/golden" / name
        require(c.stat().st_size == 4*job["outputs"] == 24576 and
                prior[task] == job["sha256"]["c.i32le"] == digest(c) == digest(d), name)
        jobs[task] = dict(M=job["M"], K=job["K"], N=job["N"], entries=job["outputs"],
                          bytes=c.stat().st_size, p4_006=prior[task], w3_reference=digest(d),
                          archived_c_i32le=digest(c))
    return dict(scope="arithmetic_reference_only", historical_timing_reused=False,
                historical_dma_reused=False, ran_job=False, jobs=jobs,
                vector_generate_log_sha256=digest(log), w3_reference_sha256=digest(ref),
                tools=trace["tools"], historical_rollback_files=ROLLBACK, live_sd_checked=False,
                archive_sha256=digest(FROZEN_ZIP), archive_entry_sha256=OLD_SCRIPT)


def run(script, folder):
    subprocess.run([sys.executable, "-B", str(HERE / script), str(folder)], check=True,
                   cwd=ROOT, timeout=360)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--historical-log", type=Path, default=HISTORY)
    parser.add_argument("--from-package", type=Path, help="copy the verified PS-only directory from this local package")
    parser.add_argument("--identity-package", type=Path, help="copy the matching restricted field kit")
    args = parser.parse_args()
    require(bool(args.from_package) == bool(args.identity_package), "specify both kits or neither")
    require(__debug__, "tests require Python without optimization")
    sources = [CONTRACT, SCOPE, ROOT / "tests/dma/board/w3_standalone/verify/batch_criteria.md",
               ROOT / "tests/dma/board/w3_standalone/platform.c",
               ROOT / "tests/dma/board/test_w0_ps_entry_transition.py",
               ROOT / "scripts/build/build_w3_matrix.py", ORIGINAL / "traceability.json",
               ORIGINAL / "arm-check.json", ORIGINAL / "build.json", ORIGINAL / "tcl-check.json"]
    sources += [HERE / name for name in (
        "stage_w3_ps_batch.py", "test_w3_ps_batch.py", "replay_w3_ps_batch.py",
        "run_w3_ps_batch.py", "replay_w3_ps_identity.py", "check_w3_ps_limits.py", "w3_matrix_ps_batch.tcl.in", "test_w3_matrix_ps.py",
        "check_w3_matrix_arm.py", "w0_ps_entry_transition.tcl",
        "w0_cold_pl_witness.tcl", "w0_smp_staged_launch.tcl")]
    hashes = {p.relative_to(ROOT).as_posix(): digest(p) for p in sources}
    metadata = frozen_evidence(args.historical_log)
    suffix = str(time.time_ns())
    root = WORK / ("batch-run-" + suffix)
    old = WORK / ("batch-archive-" + suffix)
    stage(root)
    expected = {**PINNED, "observe.tcl": digest(root / "PS-only/observe.tcl")}
    field_digest = digest(root / "identity/PS-only/observe.tcl")
    if args.from_package:
        packed = args.from_package.resolve()
        require(packed.is_relative_to((ROOT / "artifacts/local").resolve()), "only trusted local releases")
        incoming = packed / "PS-only"
        require({p.name: digest(p) for p in incoming.iterdir()} == expected, "package PS mismatch")
        root = WORK / ("batch-package-" + suffix)
        field = args.identity_package.resolve()
        require(field.is_relative_to((ROOT / "artifacts/local").resolve()), "only trusted local releases")
        require({p.name: digest(p) for p in (field / "PS-only").iterdir()} ==
                {"observe.tcl": field_digest}, "field entry mismatch")
        for source, folder in [(packed, root), (field, root / "identity")]:
            shutil.copytree(source / "PS-only", folder / "PS-only")
            shutil.copyfile(source / "entry.sha256", folder / "entry.sha256")
    print("HOST_ONLY", root, flush=True)
    require(digest(FROZEN / "observe.tcl") == OLD_SCRIPT, "archived entry")
    shutil.copytree(FROZEN, old / "PS-only")
    run("test_w3_matrix_ps.py", old)
    run("test_w3_matrix_ps.py", root)
    run("replay_w3_ps_identity.py", root)
    run("check_w3_ps_limits.py", root)
    run("test_w3_ps_batch.py", root)
    run("replay_w3_ps_batch.py", root)
    archived = json.loads((old / "tcl-check.json").read_bytes())
    compat = json.loads((root / "tcl-check.json").read_bytes())
    require(len(archived["cases"]) == 27 and
            archived == json.loads((ORIGINAL / "tcl-check.json").read_bytes()) and
            compat["cases"] == archived["cases"] and compat["script"] == expected["observe.tcl"],
            "archived or compatible CLI behavior changed")
    batch = json.loads((root / "batch-check.json").read_bytes())
    require(batch["binding"]["entry_sha256"] == expected["observe.tcl"] and
            batch["binding"]["spec_sha256"] == SPEC_SUM and not batch["board_tested"], "binding")
    loop = json.loads((root / "loop-check.json").read_bytes())
    require(loop["ps"] == expected and not loop["board_tested"], "loop binding")
    earlier = [trial(old / "PS-only", old / "trial", r["case"], legacy=True)
               for r in loop["records"]]
    for a, b in zip(earlier, loop["records"], strict=True):
        require((a["rc"], a["report_sha256"]) == (b["rc"], b["report_sha256"]) and
                (a["connection_count"], b["connection_count"]) == (6, 1), "stepwise ARM comparison")
    require(all(digest(ROOT / p) == value for p, value in hashes.items()), "mid-run change")
    require({p.name: digest(p) for p in (root / "PS-only").iterdir()} == expected, "entry drift")
    save(root / "reference-check.json", metadata)
    save(root / "archived-check.json", archived)
    save(root / "archived-loop.json", earlier)
    receipt = dict(baseline=BASE, identity_entry=field_digest, sources=hashes, ps=expected, python=sys.executable,
                   python_sha256=digest(sys.executable), python_version=sys.version,
                   scope="HOST_ONLY", board_tested=False, deployable=False, measured_hz=None,
                   board_authorized=False, real_dma=False, pl_programmed=False, matrix_jobs=0,
                   original_copy=old.relative_to(ROOT).as_posix(), independent_cases=len(batch["cases"]),
                   evidence={name: digest(root / name) for name in (
                       "limits-check.json", "identity-check.json", "batch-check.json", "archived-check.json", "archived-loop.json", "tcl-check.json",
                       "loop-check.json", "reference-check.json")})
    save(root / "binding.json", receipt)
    print("HOST_PS_BATCH_OK", root, receipt["independent_cases"], "legacy=27+27", "ARM=3+3")


if __name__ == "__main__":
    main()
