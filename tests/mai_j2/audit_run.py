"""Read-only replay of J2 run evidence and negative tests of the result gate."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/verification"))
import run_mai_j2 as run


def load(path):
    return json.loads(path.read_bytes())


def check_log(folder):
    result = load(folder / "result.json")
    run.require(result["status"] == "PASS" and result["deployable"] is False
                and result["source_stable"] is True, "run is not a bound offline result")
    run.require(result["pins"] == run.verify_inputs(), "frozen inputs differ")
    run.require(result["source_sha256"] == run.snapshot(False), "RTL, TB or CLI snapshot changed")
    run.require(run.sha(folder / "vectors.json") == result["vectors_sha256"]
                and load(folder / "vectors.json") == run.vectors(folder), "test vectors changed")
    expected = {"prepare-console.log", "iverilog-console.log", "vvp-console.log",
                "xvlog-console.log", "xelab-console.log", "xsim-console.log", "xsim.log"}
    run.require(set(result["log_sha256"]) == expected, "missing raw log")
    for name in sorted(expected):
        run.require(run.sha(folder / name) == result["log_sha256"][name], f"log changed: {name}")
    probes = (folder / "vvp-console.log").read_text(encoding="utf-8")
    trace = (folder / "xsim.log").read_text(encoding="utf-8")
    controls = load(run.CONTRACT / "golden/protocol.json")["controls"]
    codes = load(run.CONTRACT / "schema.json")["constants"]
    rows = [f"GUARD_DESCRIPTOR {x['id']} rc={codes['ERR_' + x['expected']]}" for x in controls
            if x["kind"] == "descriptor" and (run.CONTRACT / x["path"]).stat().st_size == codes["DESC_BYTES"]]
    guards, observed = run.verify_guard(probes, rows)
    run.require(guards == result["guards"] and observed == result["descriptors"]
                and run.verify_trace(trace) == result["trace"], "results differ from transcript")
    run.require(len(rows) == 18, "physical control population mismatch")
    for line in result["trace"]:
        if line.startswith("MAI_J2_CASE "):
            run.require(" ack=ready" in line, "unconfirmed terminal acknowledgement")
    print("BOUND", folder.relative_to(ROOT).as_posix(), run.sha(folder / "result.json"))
    return result, probes, trace


def reject(label, checker, *args):
    try:
        checker(*args)
    except RuntimeError:
        print("REJECTED", label)
        return
    raise RuntimeError(f"false pass on {label}")


def mutations(result, probes, trace):
    pos = [line for line in result["trace"] if line.startswith("MAI_J2_CASE ")]
    fault = next(line for line in result["trace"] if line.startswith("MAI_J2_FAULT "))
    seam = next(line for line in result["trace"] if line.startswith("MAI_J2_SEAM "))
    rows, guards = result["descriptors"], result["guards"]
    # Mutations exist only in memory. All are applied to a real, passing trace.
    for label, bad in [
        ("missing_tile", trace.replace(pos[-1], "")),
        ("repeated_tile", trace.replace(pos[1], pos[0])),
        ("wrong_lane_bytes", re.sub(r"bytes=\d+/\d+/", "bytes=0/0/", trace, count=1)),
        ("wrong_generation", trace.replace(pos[1], re.sub(r"gen=\d+", "gen=1", pos[1]))),
        ("missing_fault", trace.replace(fault, "")),
        ("rounded_seam", trace.replace(seam, seam.replace("40778627", "40778628"))),
        ("missing_finish", trace.replace("$finish called", "")),
        ("repeated_terminal", trace + "\n" + result["trace"][-1]),
        ("late_fatal", trace + "\nFatal: post-terminal check"),
    ]:
        reject(label, run.verify_trace, bad)
    reject("duplicate_probe", run.verify_guard, probes.replace(guards[0], guards[1]), rows)
    reject("missing_descriptor", run.verify_guard, probes.replace(rows[0], ""), rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    args = parser.parse_args()
    paths = [folder.resolve() for folder in args.folders]
    run.require(len(set(paths)) == len(paths) and all(run.ALLOWED in folder.parents for folder in paths),
                "provide distinct run directories under build/j2-verify")
    result, probes, trace = check_log(paths[0])
    for folder in paths[1:]:
        other, _, _ = check_log(folder)
        for key in ("pins", "source_sha256", "vectors_sha256", "guards", "descriptors", "trace", "prepare"):
            run.require(result[key] == other[key], f"runs disagree on {key}")
    mutations(result, probes, trace)
    canonical = json.dumps(result["source_sha256"], separators=(",", ":"), sort_keys=True).encode("utf-8")
    print("MATCH source_map_sha256=" + hashlib.sha256(canonical).hexdigest())
    print(f"MAI_J2_AUDIT_PASS runs={len(paths)} rejected=11")


if __name__ == "__main__":
    main()
