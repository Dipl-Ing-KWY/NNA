#!/usr/bin/env python3
"""Replay the J2 offline PL slice against the frozen J1.3 + E1 package."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile


ROOT = Path(__file__).resolve().parents[2]
ALLOWED = (ROOT / "build/j2-verify").resolve()
FREEZE = "reports/J2/20261214-pd03-rtl/freeze.json"
FREEZE_SHA = "0542037e0d9d646430a1a43d67ab56b9bcb89c02828c779852f1b93b6d53b671"
CONTRACT = ROOT / "contracts/mai_v2_j13"
ERRATA = ROOT / "reports/J1/20261214-j13-errata"
PREPARE = "tests/mai_j2/prepare.py"
RTL = [
    "contracts/mai_v2_j13/generated/mai_v2_pkg.sv",
    "pl/rtl/control/mai_j2_mmio.sv",
    "pl/rtl/dataflow/m7_a_panel_cache.sv",
    "pl/rtl/compute/systolic_array.sv",
    "pl/rtl/compute/compute_engine_top.sv",
    "pl/rtl/compute/m8_pd_gemv.sv",
    "pl/rtl/compute/m8_prefill_decode_top.sv",
    "pl/rtl/control/matrix_w0_panel_read.sv",
    "pl/rtl/integration/m8_pd_hp_top.sv",
    "pl/rtl/dataflow/mai_j2_mm2s.sv",
    "pl/rtl/dataflow/mai_j2_writer.sv",
    "pl/rtl/integration/mai_j2_top.sv",
]
TB = "pl/tb/integration/tb_mai_j2.sv"
GUARD = "pl/tb/integration/tb_mai_j2_guard.sv"
TRACK = [*RTL, TB, GUARD, PREPARE, "tests/mai_j2/criteria.md", "scripts/verification/run_mai_j2.py",
         "docs/spec/implementation/MAI_V2_J2_RTL.md", FREEZE]
TRACK += [f"reports/P7-001/20261201-u2-t5-byte-02/{case}.{role}.bin"
          for case in ("p1", "p2") for role in ("a", "b")]


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                    encoding="utf-8", newline="\n")


def verify_inputs():
    require(sha(ROOT / FREEZE) == FREEZE_SHA, "approval record changed")
    record = json.loads((ROOT / FREEZE).read_bytes())
    for name, digest in record["files"].items():
        require(sha(ROOT / name) == digest, f"frozen input mismatch: {name}")
    binding = json.loads((ERRATA / "binding.json").read_bytes())
    manifest = json.loads((CONTRACT / "manifest.json").read_bytes())
    schema = json.loads((CONTRACT / "schema.json").read_bytes())
    require(all(x["deployable"] is False for x in (schema, manifest, binding, record)),
            "unexpected deployment flag")
    require(manifest["version"] == schema["version"] == binding["applies_to"],
            "version mismatch")
    for name, digest in binding["review_files_sha256"].items():
        require(sha(ERRATA / name) == digest, f"E1 review mismatch: {name}")
    archive = ROOT / binding["zip_path"]
    for field, path in (("schema", CONTRACT / "schema.json"),
                        ("manifest", CONTRACT / "manifest.json"),
                        ("zip", archive), ("errata", ERRATA / "MAI-v2-J1.3-E1.md")):
        require(binding[field + "_sha256"] == sha(path), f"E1 binding mismatch: {field}")
    expected = dict(manifest["files"], **{"manifest.json": binding["manifest_sha256"]})
    require(expected["schema.json"] == manifest["schema_sha256"] == binding["schema_sha256"],
            "schema digest disagreement")
    with zipfile.ZipFile(archive) as locked:
        require(sorted(locked.namelist()) == sorted(expected), "archive member mismatch")
        for name, digest in expected.items():
            local = (CONTRACT / name).read_bytes()
            require(hashlib.sha256(local).hexdigest() == digest and locked.read(name) == local,
                    f"frozen member mismatch: {name}")
    return {"package_members": len(expected), "version": schema["version"],
            "files": record["files"], "source_commit": record["source_commit"],
            "deployable": False}


def prepare_descriptors(folder):
    """Use only the frozen full-length physical controls as RTL stimuli."""
    protocol = json.loads((CONTRACT / "golden/protocol.json").read_bytes())
    schema = json.loads((CONTRACT / "schema.json").read_bytes())
    constants = schema["constants"]
    rows = [f"{protocol['epoch']:016x} {protocol['previous_generation']:016x}"]
    expected = []
    skipped = []
    for case in protocol["controls"]:
        if case["kind"] != "descriptor":
            continue
        physical = (CONTRACT / case["path"]).read_bytes()
        if len(physical) != constants["DESC_BYTES"]:
            skipped.append(case["id"])
            continue
        rc = constants["ERR_" + case["expected"]]
        rows.append(f"{case['id']} {rc:08x} {physical[::-1].hex()}")
        expected.append(f"GUARD_DESCRIPTOR {case['id']} rc={rc}")
    require(skipped == ["descriptor_short"], "unexpected descriptor parser cases")
    (folder / "guard_descriptors.mem").write_text("\n".join(rows) + "\n", encoding="ascii", newline="\n")
    return expected


# Coverage policy for the first physical slice. Shapes, operations, tile
# boundaries, reference bytes and expected control codes come from J1.3.
CASES = ("min", "one_mm", "one_mv", "m02", "m15", "m16", "m17", "m31", "m32", "p2", "p1", "seam")
GUARDS = (
    "no_proof_half_write_concurrent_read stalled_responses=stable",
    "pd_core_fault_on_rlast no_new_ar=1 held_ar=1 rd2_bytes=128",
    "bad_rid lane=0", "early_rlast lane=2", "bad_bid no_ack_or_submit=1",
    "b_after_w_before_aw no_early_retire=1", "simultaneous_read_errors priority=RD0 bytes=8+8",
    "held_ar post_fault_bytes_excluded=1", "held_aw=1 held_w=0 immutable=1",
    "held_aw=0 held_w=1 immutable=1", "held_aw=1 held_w=1 immutable=1",
    "common_reset_pending_b disarmed=1", "stale_ack_and_half_write blocked=1",
)


def verify_guard(probes, controls):
    guard = [line.strip() for line in probes.splitlines() if line.startswith("GUARD_CASE ")]
    observed = [line.strip() for line in probes.splitlines() if line.startswith("GUARD_DESCRIPTOR ")]
    tail = [line for line in probes.splitlines() if line.startswith("MAI_J2_GUARD_PASS")]
    require(observed == controls and guard == ["GUARD_CASE " + name for name in GUARDS] and
            tail == [f"MAI_J2_GUARD_PASS cases={len(GUARDS)} descriptors={len(controls)}"] and
            "$finish called" in probes and not re.search(r"(?im)^\s*(?:fatal:|error:)", probes),
            "incomplete transport guards")
    return guard, observed


def verify_trace(trace):
    index = json.loads((CONTRACT / "golden/index.json").read_bytes())
    constants = json.loads((CONTRACT / "schema.json").read_bytes())["constants"]
    cases = {case["id"]: case for case in index["cases"]}
    expected = [(cid, tile) for cid in CASES for tile in cases[cid]["tiles"]]
    rows = [line.strip() for line in trace.splitlines() if line.startswith("MAI_J2_")]
    positives = [line.split() for line in rows if line.startswith("MAI_J2_CASE ")]
    faults = [line.split()[1] for line in rows if line.startswith("MAI_J2_FAULT ")]
    final = (f"MAI_J2_PASS cases={len(CASES)} physical_tiles={len(expected)} "
             f"schema={index['schema_sha256']} sim_only=1")
    require(rows and rows[-1] == final and sum(x.startswith("MAI_J2_PASS") for x in rows) == 1 and
            len(positives) == len(expected) and "$finish called" in trace and
            not re.search(r"(?im)^\s*(?:fatal:|error:|MAI_J2_FAIL)", trace),
            f"incomplete or failed RTL run\n{trace[-1600:]}")
    require(sorted(faults) == ["RD0", "RD2", "WRITE"], f"incomplete fault coverage: {faults}")
    for fault in faults:
        code = constants["ERR_" + fault]
        require(f"MAI_J2_FAULT {fault} error={code} state=QUARANTINED t_valid=1 vis_req=0" in rows,
                f"incorrect isolation record for {fault}")
    seam = [line for line in rows if line.startswith("MAI_J2_SEAM ")]
    raw = (CONTRACT / "golden/seam/c.i32le").read_bytes()
    points = [int.from_bytes(raw[4*n:4*n+4], "little", signed=True) for n in (0, 15, 16)]
    require(seam == [f"MAI_J2_SEAM c0={points[0]} c15={points[1]} c16={points[2]}"],
            "missing or wrong seam result")
    last_gen = 0
    for i, ((cid, tile), fields) in enumerate(zip(expected, positives)):
        values = dict(item.split("=", 1) for item in fields[2:])
        require(len(values) == len(fields) - 2 and fields[1] == cid, f"wrong case {i}: {fields}")
        m, k, n = (tile[key] for key in ("m", "k", "n"))
        a, b, c = ((CONTRACT / tile["path"] / (role + ".bin")).stat().st_size for role in "abc")
        hp2 = sum(min(512, b - offset) for offset in range(0, b, 1024))
        required = dict(tile=i, M=m, K=k, N=n, OP=constants["OP_" + tile["op"]],
                        wr_aw=c // constants["BEAT_BYTES"], wr_b=c // constants["BEAT_BYTES"],
                        bytes=f"{a + b - hp2}/{hp2}/{c}", visibility="matched", ack="ready")
        require(all(values.get(key) == str(v) for key, v in required.items()),
                f"tile {i} expected {required}, observed {values}")
        require(last_gen < int(values["gen"]) < 1 << 64 and
                all(int(values[x]) > 0 for x in ("cycles", "rd0_ar", "rd2_ar")),
                f"missing transaction evidence for tile {i}")
        last_gen = int(values["gen"])
    return rows


def snapshot(guard_only):
    return {name: sha(ROOT / name) for name in TRACK if not guard_only or name != TB}


def vectors(folder):
    return {path.name: sha(path) for ext in ("*.mem", "*.svh") for path in folder.glob(ext)}


def invoke(name, argv, cwd, folder, timeout):
    log = folder / (name + "-console.log")
    with log.open("xb") as stream:
        result = subprocess.run(argv, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT,
                                timeout=timeout, check=False)
    output = log.read_text(encoding="utf-8", errors="replace")
    require(result.returncode == 0, f"{name} exited {result.returncode} in {folder}\n{output[-1900:]}")
    print("OK", name, flush=True)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--pins-only", action="store_true", help="check the joint inputs without a simulator")
    mode.add_argument("--out", type=Path, help="new run directory under build/j2-verify")
    parser.add_argument("--guard-only", action="store_true", help="run only the directed transport probes with --out")
    args = parser.parse_args()
    if args.guard_only and not args.out:
        parser.error("--guard-only requires --out")
    pins = verify_inputs()
    print("MAI_J2_PINS_OK", pins["version"], "E1", pins["package_members"], "members", flush=True)
    if args.pins_only:
        for name, digest in pins["files"].items():
            print(digest, name)
        return
    folder = args.out.resolve()
    if (ALLOWED not in folder.parents or ROOT not in ALLOWED.parents or folder.exists() or
            not re.fullmatch(r"[a-zA-Z0-9_./-]+", folder.relative_to(ALLOWED).as_posix())):
        parser.error("choose a new path under build/j2-verify")
    before = snapshot(args.guard_only)
    folder.mkdir(parents=True)
    required = ("iverilog", "vvp") + (() if args.guard_only else ("xvlog", "xelab", "xsim"))
    tools = {name: shutil.which(name) for name in required}
    require(all(tools.values()), f"missing simulation tools: {tools}")
    sources = [str(ROOT / name) for name in RTL]
    commands = {
        "prepare": [sys.executable, "-I", "-B", str(ROOT / PREPARE), "--out", str(folder)],
        "iverilog": [tools["iverilog"], "-g2012", "-Wall", "-s", "tb_mai_j2_guard",
                     "-o", "guard.vvp", *sources, str(ROOT / GUARD)],
        "vvp": [tools["vvp"], "-n", "guard.vvp"],
    }
    if not args.guard_only:
        commands.update({
            "xvlog": [tools["xvlog"], "--sv", "--include", str(folder), *sources, str(ROOT / TB)],
            "xelab": [tools["xelab"], "--mt", "2", "--timescale", "1ns/1ps",
                      "--override_timeunit", "--override_timeprecision", "tb_mai_j2", "-s", "mai_j2"],
            "xsim": [tools["xsim"], "mai_j2", "--runall", "--onerror", "quit"],
        })
    run = dict(pins=pins, commands=commands, source_sha256=before, deployable=False,
               simulator="iverilog" if args.guard_only else "iverilog+xsim",
               scope="directed offline probes" if args.guard_only else "offline probes and shared DDR scoreboard")
    save(folder / "inputs.json", run)
    oracle = invoke("prepare", commands["prepare"], ROOT, folder, 300)
    require([x.split()[1] for x in oracle.splitlines() if x.startswith("PREP_CASE ")] == list(CASES)
            and "PREP_PASS " in oracle, "missing independent preparation markers")
    controls = prepare_descriptors(folder)
    prepared = vectors(folder)
    require("mai_j2_vectors.svh" in prepared and len(prepared) > 1, "missing TB input files")
    save(folder / "vectors.json", prepared)
    invoke("iverilog", commands["iverilog"], folder, folder, 120)
    probes = invoke("vvp", commands["vvp"], folder, folder, 120)
    guard, observed = verify_guard(probes, controls)
    rows = []
    if not args.guard_only:
        for name in ("xvlog", "xelab", "xsim"):
            invoke(name, commands[name], folder, folder, 2400 if name == "xsim" else 300)
        trace = (folder / "xsim.log").read_text(encoding="utf-8", errors="replace")
        rows = verify_trace(trace)
    require(snapshot(args.guard_only) == before and verify_inputs() == pins and vectors(folder) == prepared,
            "source, package or test vector changed during execution")
    logs = {p.name: sha(p) for p in sorted(folder.glob("*-console.log"))}
    if not args.guard_only:
        logs["xsim.log"] = sha(folder / "xsim.log")
    run.update(status="PASS", source_stable=True, log_sha256=logs, guards=guard,
               descriptors=observed,
               vectors_sha256=sha(folder / "vectors.json"), trace=rows,
               prepare=[x for x in oracle.splitlines() if x.startswith("PREP_CASE ")])
    save(folder / "result.json", run)
    for row in guard + rows:
        print(row)
    print("Evidence", folder / "result.json")


if __name__ == "__main__":
    main()
