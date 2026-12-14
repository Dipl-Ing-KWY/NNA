"""Bind the retained local runs and build a text-only, payload-free review ZIP."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/verification"))
import run_mai_j2_fenced as sim

SOURCE = "71631c9011c88254c13f431a04c24780215c308d"
REPORT = ROOT / "reports/J2/20261214-platform-guard"
RUNS = ROOT / "build/j2-verify"
TB = sim.TB
ARCHIVE = Path("artifacts/local/MAI-v2-J2-71631c9/J2-71631c9-offline-evidence.zip")
ORDERS = ("out", "ffn3", "seam", "split_all", "last_hp2")
require = sim.require


def digest(b):
    return sha256(b).hexdigest()


def encode(info):
    return (json.dumps(info, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def store(file, data, write):
    path = (ROOT / file).resolve()
    require(path.is_relative_to(ROOT) and path == ROOT / file, "unsafe output")
    if write and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(data)
    require(path.read_bytes() == data, f"retained evidence changed {file}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="create missing receipts only")
    args = parser.parse_args()
    base = sim.base
    pins = base.verify_inputs()
    inputs = sim.snapshot() | {key: base.sha(ROOT / key) for key in
                              ("scripts/verification/run_mai_j2_link.py", "pl/tb/integration/mai_j2_link_trace.svh")}
    original = (ROOT / "build/j2g-tmp/luna-independent-tb.sv").read_bytes()
    normalized = b"\n".join(line.rstrip(b" \t") for line in original.replace(b"\r\n", b"\n").split(b"\n"))
    require(normalized == (ROOT / TB).read_bytes() and
            digest(original) == "f2623f27d47fbe8e97d7ed70b2cb25a4340ce95afe08b49d06de297e108b5ee3",
            "independent TB differs beyond whitespace")
    old_inputs = inputs | {TB: digest(original)}
    checkout_eol = []
    for name in inputs:
        blob = subprocess.check_output(["git", "show", f"{SOURCE}:{name}"], cwd=ROOT)
        raw = (ROOT / name).read_bytes()
        if raw != blob:
            require(name.endswith(".sv") and raw.replace(b"\r\n", b"\n") == blob, f"commit drift {name}")
            checkout_eol.append(name)
    summary = dict(source_commit=SOURCE, pins=pins, deployable=False, on_board=False,
                   checkout_crlf_to_git_lf=sorted(checkout_eol), source_sha256=inputs,
                   independent_tb_sha256=digest(original), results={}, orders={})
    files = {}

    def check(name, old=False):
        folder = RUNS / name
        raw = (folder / "result.json").read_bytes()
        data = json.loads(raw)
        require(data["pins"] == pins and data["status"] == "PASS" and
                data["deployable"] is False, f"incompatible run {name}")
        expected = old_inputs if old else inputs
        required = set(base.TRACK) if name == "compat02" else set(sim.TRACK)
        if "worker" in data:
            required = set(inputs)
        require(data["source_sha256"] == {p: expected[p] for p in required}, f"source drift {name}")
        files[f"{name}/result.json"] = raw
        for log, pin in data["log_sha256"].items():
            require(log.endswith(".log") and Path(log).name == log, "not a raw log")
            content = (folder / log).read_bytes()
            require(digest(content) == pin, f"log mismatch {name}/{log}")
            files[f"{name}/{log}"] = content
        if "worker" in data:
            require(base.sha(folder / "result.i32le") == data["output_sha256"], f"output changed {name}")
            for tile in data["tiles"]:
                for key, suffix in (("command", "command"), ("terminal", "status")):
                    fn = f"t{tile['command'][1]}.{suffix}"
                    value = (folder / fn).read_bytes()
                    require(list(map(int, value.split())) == tile[key], f"sideband mismatch {name}/{fn}")
                    files[f"{name}/{fn}"] = value
        else:
            require(base.sha(folder / "vectors.json") == data["vectors_sha256"], f"vector list {name}")
            require(base.vectors(folder) == json.loads((folder / "vectors.json").read_bytes()), f"vectors {name}")
            files[f"{name}/vectors.json"] = (folder / "vectors.json").read_bytes()
        summary["results"][name] = dict(result_sha256=digest(raw), xsim_log_sha256=data["log_sha256"]["xsim.log"])
        return data

    def equal(left, right, keys):
        require(all(left[k] == right[k] for k in keys), f"nonidentical evidence fields: {keys}")

    old = json.loads((REPORT.parent / "20261214-pd03-rtl/run.json").read_bytes())
    compat = check("compat02")
    equal(old, compat, ("trace", "guards", "descriptors", "vectors_sha256"))
    before = check("j2g-independent", True)
    final = check("final-guard")
    equal(before, final, ("trace", "edges", "extra", "vectors_sha256"))
    equal(check("j2g-bound", True), final, ("trace", "edges", "extra", "vectors_sha256"))
    sim.check_edges((RUNS / "final-guard/vvp-console.log").read_text())
    sim.check_trace((RUNS / "final-guard/xsim.log").read_text())
    summary.update(legacy_identical=True, independent_trace_identical=True, directed=final["edges"],
                   guard_trace=final["trace"], guard_extra=final["extra"])
    for label in ORDERS:
        category = "orders" if label in ORDERS[:3] else "split"
        first = check(f"j2g-{category}/{label}", True)
        name = f"final-{category}/{label}"
        row = check(name)
        equal(first, row, ("inputs", "worker", "output_sha256", "workload", "handoff"))
        # File polling is in 128-clock chunks. On later tiles this can
        # change the phase of periodic backpressure. Keep both timings.
        differences = []
        for a, b in zip(first["tiles"], row["tiles"], strict=True):
            equal(a, b, ("command", "terminal", "physical_c_sha256"))
            equal(a["wire"], b["wire"], ("ar0", "ar2", "r0", "r2", "aw", "w", "b", "gen", "cause"))
            for receipt in (a, b):
                t = receipt["ticks"]
                if receipt["command"][-1]:
                    require(t["vis"] == t["ack"] == -1 and t["irq"] > 0 and
                            receipt["wire"]["cause"] == 7, "failed tile exposed a success")
                else:
                    require(0 < t["ar"] <= t["r"] < t["vis"] < t["irq"] < t["ack"] and
                            0 < t["aw"] <= t["b"] < t["vis"] and 0 < t["pd"] < t["vis"] and
                            t["wait_vis"] > 0 and t["vis"] <= t["ticks"] < t["irq"],
                            "retirement timeline changed order")
            if a != b:
                differences.append(dict(generation=b["ticks"]["gen"], first=a["ticks"],
                                        first_backpressure={k: v for k, v in a["wire"].items()
                                                            if k.startswith("blocked_")}))
        if label in ("out", "ffn3"):
            require(not differences, "first-step simulations no longer match cycle for cycle")
        item = {key: row[key] for key in ("tiles", "inputs", "worker", "output_sha256", "workload", "handoff")}
        item["prior_timing_differences"] = differences
        item["rtl_trace"] = [s for s in (RUNS / name / "xsim.log").read_text().splitlines()
                             if s.startswith("BEE2_RTL ")]
        require(len(item["rtl_trace"]) == len(item["tiles"]), f"trace count {label}")
        summary["orders"][label] = item
    for name in ("cpu-receipts.json", "device-profile.json"):
        files[name] = (REPORT / name).read_bytes()
    files["snapshot.json"] = encode(summary)
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, content in sorted(files.items()):
            # Stored, no local timestamp or executable permissions.
            info = zipfile.ZipInfo(name, (2026, 12, 14, 0, 0, 0))
            info.create_system = 0
            info.external_attr = 0x20
            archive.writestr(info, content)
    store(ARCHIVE, buf.getvalue(), args.write)
    summary["archive"] = dict(path=ARCHIVE.as_posix(), sha256=digest(buf.getvalue()), members=len(files))
    store((REPORT / "evidence.json").relative_to(ROOT), encode(summary), args.write)
    print("J2_EVIDENCE_OK", len(summary["results"]), "runs", summary["archive"])


if __name__ == "__main__":
    main()
