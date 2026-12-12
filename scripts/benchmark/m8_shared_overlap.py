"""Reconcile PD-02 XSim results with the PD-01 controls and the W0 MMIO baseline."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re

from m8_prefill_decode import build
from pl_throughput import rate, shape

ROOT = Path(__file__).resolve().parents[2]
OLD = ROOT / "reports/P4-001/20261212-pl-throughput"
DEPTH = {"FFN3": 640, "OUT": 2432}


def check(condition, name):
    if not condition:
        raise ValueError(f"invalid PD-02 evidence: {name}")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_pd(directory, suite, enabled, count):
    run = json.loads((directory / "result.json").read_bytes())
    log = (directory / "xsim.log").read_text(encoding="utf-8")
    defines = {"PD_ENABLE": 1, "PD_DECODE_IMPL": 0}
    if enabled:
        defines["PD_OVERLAP"] = 1
    check(run["status"] == "PASS" and run["suite"] == suite and run["simulator"] == "xsim"
          and run["compile_defines"] == defines and run["variant"] == "shared"
          and run["source_stable_during_run"] and run["source_hashes_before"]
          and run["source_hashes_before"] == run["source_hashes_after"]
          and run["cases_passed"] == len(run["cases"]) == count
          and f"PD_ALL_CASES_PASS count={count} " in log and "PD_FAIL " not in log,
          directory)
    spec = "M8_SHARED_OVERLAP_V02" if enabled else "M8_PREFILL_DECODE_V01"
    check(run["spec_sha256"] == digest(ROOT / f"docs/spec/implementation/{spec}.md")
          and run["runner_sha256"] == digest(ROOT / "scripts/verification/run_m8_prefill_decode.py"),
          f"{directory}: unexpected spec or runner")
    for name, sha in run["source_hashes_before"].items():
        check(digest(ROOT / name.replace("\\", "/")) == sha, name)
    cases = {x["label"]: x for x in run["cases"]}
    passed = re.findall(r"^PD_CASE_PASS case=(\S+)", log, re.M)
    check(list(cases) == passed and len(cases) == count, "case ordering")
    def records(tag):
        return [dict(re.findall(r"(\w+)=([^ ]+)", line))
                for line in log.splitlines() if line.startswith(tag + " ")]
    metrics = records("PD_METRIC")
    check(metrics == run["metrics"], f"{directory}: manifest/trace mismatch")
    diag = {d["case"]: d for d in records("PD_OVERLAP_METRIC")}
    if suite == "boundaries":
        check(int(diag["late_bad_last_queued_c"]["queued_stall"]) > 0
              and "PD_RESET_PASS case=reset_queued_c" in log, "late error / reset coverage")
        return {}
    check(len(metrics) == count, "metric count")
    result = {}
    for entry in metrics:
        label = entry["case"]
        c = cases[label]
        m, n, k, pace = (int(entry[key]) for key in ("M", "N", "K", "pace"))
        node = {640: "FFN3", 2432: "OUT"}[k]
        key = (node, m, pace)
        check(key not in result and c["kind"] == "real" and n == 192 and
              (m, n, k, pace) == (c["m"], c["n"], c["k"], c["pace"]), label)
        mode = 0 if suite == "core" else (2 if m == 1 else 1)
        check(int(entry["mode"]) == c["mode"] == mode and int(entry["ERROR"]) < 0
              and [int(entry[f"{x}_fire"]) for x in "ABC"] == [m*k//8, 24*k, m*96], label)
        e0 = int(entry["E0"])
        first, last, done = (int(entry[x])-e0 for x in ("first_C", "last_C", "DONE"))
        check(0 < first <= last < done == int(entry["cmd_to_done"]), label)
        b_gaps = int(entry["last_B"]) - int(entry["first_B"]) + 1 - 24*k
        d = diag.get(label, {})
        if enabled and mode:
            check(bool(d), label)
            if pace == 0 and m == 1:
                check(b_gaps == 0 and int(entry["B_stall"]) == 0, "decode source was blocked")
            if m == 32:
                check(int(d["prefetch_mac"]) > 0, "no useful prefetch")
            if pace == 6:
                check(int(d["c_full"]) > 0, "sink did not fill queue")
        elif pace == 0:
            check(done == shape(m, n, k)["cycles" if mode else "generic"], label)
        result[key] = dict(node=node, m=m, n=n, k=k, pace=pace, first_c=first,
                           last_c=last, b_gaps=b_gaps, c_stall=int(entry["C_stall"]),
                           prefetch_mac=int(d.get("prefetch_mac", 0)),
                           queue_full_cycles=int(d.get("c_full", 0)),
                           input_sha256=c["input_stream_sha256"], golden_sha256=c["expected_stream_sha256"],
                           **rate(m*n*k, done))
    return result


def compare_pd(root):
    control = read_pd(root / "pd02-pipe-control", "pipeline", False, 8)
    current = read_pd(root / "pd02-pipe-a", "pipeline", True, 8)
    stress = read_pd(root / "pd02-stress-a", "throughput", True, 9)
    read_pd(root / "pd02-edge-a", "boundaries", True, 43)
    read_pd(root / "pd02-mode0-a", "core", True, 1)
    disabled = json.loads((root / "pd02-disabled-a/result.json").read_bytes())
    check(disabled["status"] == "PASS" and not disabled["effective_ENABLE_PD"]
          and len(disabled["cases_passed"]) == 3, "disabled priority")
    check(set(current) == set(control) == {(node, m, 0) for node in DEPTH for m in (1, 16, 17, 32)},
          "pipeline coverage")
    old = json.loads((OLD / "evidence/result.json").read_bytes())
    old_cases = {c["label"]: c for c in old["cases"]}
    previous = {}
    for r in old["metrics"]:
        c = old_cases[r["case"]]
        previous["FFN3", c["m"], c["pace"]] = dict(cycles=int(r["cmd_to_done"]),
            input_sha256=c["input_stream_sha256"], golden_sha256=c["expected_stream_sha256"])
    check(set(stress) == set(previous), "pressure coverage")
    rows = []
    for group, before, after in (("pipeline", control, current), ("pressure", previous, stress)):
        for key, row in after.items():
            prior = before[key]
            check(all(prior[k] == row[k] for k in ("input_sha256", "golden_sha256")), key)
            rows.append(dict(group=group, before=prior["cycles"],
                             ratio=round(prior["cycles"]/row["cycles"], 6), **row))
    return rows


def log_records(text, prefix):
    return [dict(re.findall(r"(\w+)=([^ ]+)", line)) for line in text.splitlines()
            if line.startswith(prefix)]


def compare_w0(root):
    cuts = {r["node"]: r for r in build()["cuts"] if r["m"] == 32}
    baseline = json.loads((OLD / "audit.json").read_bytes())["w0_mmio"]["base"]["jobs"]
    rows = []
    hashes = None
    vectors = json.loads((OLD / "manifest.json").read_bytes())["w0_vector_sha256"]["archived_golden_run"]
    for switches in ("00", "10", "01", "11"):
        directory = root / ("pd02-w0-" + switches)
        b, c = [digit == "1" for digit in switches]
        run = json.loads((directory / "result.json").read_bytes())
        log = (directory / "xsim.log").read_text(encoding="utf-8")
        check(run["config"] == {"prefetch_b": b, "queue_c": c} and run["status"] == "PASS"
              and run["source_stable_during_run"] and run["simulator"] == "xsim"
              and "MMIO_W0 two IRQ/ACK jobs" in log and "$finish called" in log
              and digest(directory / "vectors.txt") == vectors, directory)
        if hashes is None:
            hashes = run["source_sha256"]
            for name, sha in hashes.items():
                check(digest(ROOT / name.replace("\\", "/")) == sha, name)
        check(hashes and hashes == run["source_sha256"], "W0 mixed sources")
        groups = [log_records(log, tag) for tag in ("node=", "private C node=", "W0_EVENTS ", "W0_OVERLAP ")]
        check(all(len(lines) == 2 for lines in groups), "W0 measurements")
        for i, (projection, writer, events, ov) in enumerate(zip(*groups), 1):
            node = ("OUT", "FFN3")[i-1]
            cut = cuts[node]
            hist = list(map(int, events["bins_000_to_111"].split(",")))
            cycles = int(writer["cycles"])
            rm = hist[6]+hist[7]
            cw = int(ov["nextrow_write_samebeat"])
            check(all(int(r["node"]) == i for r in (projection, writer, events, ov))
                  and len(hist) == 8 and cycles == int(events["sampled"]) == sum(hist)
                  and sum(hist[4:]) == sum(cut["beats_abc"][:2]) == int(projection["bytes"])//8
                  and sum(hist[1::2]) == cut["beats_abc"][2] == int(writer["bytes"])//8
                  and sum(hist[2:4])+rm == cut["mac"]//256 == int(projection["vectors"])
                  and int(projection["M8_results"]) == 6144 and int(projection["requests"]) == 13
                  and int(projection["cmds"]) == (146 if node == "OUT" else 48)
                  and int(writer["commands"]) == 390 and int(writer["short"]) == 12
                  and int(writer["delayed_final"]) == 32 and int(projection["cycles"]) < cycles
                  and int(ov["c_statuses"]) == 390 and (rm > 0) == b
                  and rm == int(ov["read_mac"]) and (cw > 0) == c
                  and (switches != "00" or cycles == baseline[i-1]["cycles"]), (switches, node))
            rows.append(dict(config=switches, node=node, input_done=int(projection["cycles"]),
                             read_mac=rm, next_row_write=cw, result_stalls=int(ov["result_stalls"]),
                             **rate(cut["mac"], cycles)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "build/pd01/verify")
    parser.add_argument("--w0-root", type=Path, help="override directory containing the four W0 runs")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    pd = compare_pd(args.root)
    jobs = compare_w0(args.w0_root or args.root)
    # Extra half-rate case reuses the already elaborated 11 binary.
    half = args.root / "pd02-w0-half"
    log = (half / "xsim.log").read_text(encoding="utf-8")
    check("MMIO_W0 two IRQ/ACK jobs" in log and "$finish called" in log and
          digest(half / "vectors.txt") == digest((args.w0_root or args.root) / "pd02-w0-11/vectors.txt"),
          "half-rate trace")
    waits = log_records(log, "W0_READ_WAIT ")
    writes = log_records(log, "private C node=")
    check(len(waits) == len(writes) == 2 and [int(r["cycles"]) for r in waits] == [67950, 17872]
          and all(int(r["period"]) == 2 for r in waits), "read pacing")
    for name in ("faults", "reject"):
        for sim in ("iverilog", "xsim"):
            path = args.root / f"pd02-{name}" / f"{sim}.log"
            check(f"PD02_{name.upper()}_PASS" in path.read_text(encoding="utf-8"), path)
    mac = sum(32*192*k for k in DEPTH.values())
    local = [r for r in pd if r["group"] == "pipeline" and r["m"] == 32]
    totals = {"local_" + col: rate(mac, sum(r[col] for r in local)) for col in ("before", "cycles")}
    for config in ("00", "10", "01", "11"):
        totals["w0_" + config] = rate(mac, sum(r["cycles"] for r in jobs if r["config"] == config))
    totals["w0_11_read_half"] = rate(mac, sum(int(r["cycles"]) for r in writes))
    args.out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("pd", pd), ("w0", jobs)):
        with (args.out / (name+".csv")).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    summary = dict(deployable=False, unit="one useful MAC", conditional_frequency_mhz=100,
                   mac=mac, totals=totals, w0_gain=totals["w0_00"]["cycles"]/totals["w0_11"]["cycles"])
    (args.out / "totals.json").write_bytes((json.dumps(summary, indent=2)+"\n").encode())
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
