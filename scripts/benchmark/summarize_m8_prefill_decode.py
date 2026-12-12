"""Read the actual PD-01 scoreboard records and reconcile transfer and cycle windows."""
import argparse
import csv
import json
from pathlib import Path
from m8_prefill_decode import build


def measure(logs):
    cuts = {(c["m"], c["n"], c["k"], c["za"]): c for c in build()["cuts"]}
    matched = set()
    snapshot = None
    by_shape = {}
    for path in logs:
        text = path.read_text(encoding="utf-8", errors="replace")
        if "PD_ALL_CASES_PASS" not in text or "PD_FAIL " in text or "FATAL_ERROR" in text:
            raise ValueError(f"{path}: incomplete or failed run")
        run = json.loads(path.with_name("result.json").read_bytes())
        sources = run["source_hashes_before"]
        if (run["status"] != "PASS" or not run["source_stable_during_run"] or
                not sources or sources != run["source_hashes_after"]):
            raise ValueError(f"{path}: unstable or failed simulation")
        identity = (run["spec_sha256"], run["runner_sha256"], sources)
        if snapshot is not None and snapshot != identity:
            raise ValueError(f"{path}: mixed simulation snapshots")
        snapshot = identity
        cases = {item["label"]: item for item in run["cases"]}
        index = {name: i for i, name in enumerate(cases)}
        prev = None
        for line in text.splitlines():
            if not line.startswith("PD_METRIC "):
                continue
            fields = dict(s.split("=", 1) for s in line.split()[1:] if "=" in s)
            def value(key):
                return int(fields[key])
            cut = cuts.get(tuple(map(value, ("M", "N", "K", "ZA"))))
            if cut is None or not fields["case"].startswith("real_") or value("DONE") < 0:
                continue
            name = fields["case"]
            case = cases[name]
            payload = tuple(case[key] for key in ("input_stream_sha256", "expected_stream_sha256"))
            shape = (cut["node"], cut["m"])
            if (case["a_sha256"] != cut["a_prefix_sha256"] or
                    payload[0] != cut["input_stream_sha256"] or
                    by_shape.setdefault(shape, payload) != payload):
                raise ValueError(f"{path}: conflicting input or golden for {shape}")
            if f"PD_CASE_PASS case={name}" not in text:
                raise ValueError(f"{path}: no pass record for {name}")
            enabled, impl, mode = map(value, ("enable", "decode_impl", "mode"))
            variant = "generic" if not enabled else "gemv" if impl else "shared"
            route = "generic" if not mode else "gemv" if mode == 2 and impl else "shared"
            if (variant != run["variant"] or mode != case["mode"] or
                    value("pace") != case["pace"] or fields not in run["metrics"]):
                raise ValueError(f"{path}: manifest/metric mismatch for {name}")
            a, b, c = map(value, ("A_fire", "B_fire", "C_fire"))
            e0 = value("E0")
            first, last, done = (value(k) - e0 for k in ("first_C", "last_C", "DONE"))
            if not (0 < value("first_A") - e0 <= value("last_A") - e0
                    < value("first_B") - e0 <= value("last_B") - e0 < last
                    and 0 < first <= last < done and done == value("cmd_to_done")
                    and first == value("cmd_to_first_C") and last == value("cmd_to_last_C")
                    and [a, b, c] == cut["beats_abc"]):
                raise ValueError(f"{path}: transfer/edge mismatch in {name}")
            key = (variant, mode, cut["node"], cut["m"], value("pace"), name)
            if key in matched:
                raise ValueError(f"duplicate measurement: {key}")
            matched.add(key)
            # Exclude reset/error/diagnostic cases and boundaries between simulator runs.
            prev_mode = switched = previous_done_to_ack = ack_to_e0 = ""
            if prev is not None and index[name] == prev[0] + 1:
                prev_mode, prev_done = prev[1:]
                switched = int(mode != prev_mode)
                previous_done_to_ack = value("ACK_PREV") - prev_done
                ack_to_e0 = e0 - value("ACK_PREV")
                if (previous_done_to_ack < 0 or ack_to_e0 < 1 or
                        (prev_mode, switched, ack_to_e0) !=
                        (value("PREV_MODE"), value("MODE_SWITCH"), value("ACK_TO_E0"))):
                    raise ValueError(f"{path}: inconsistent transition to {name}")
            prev = (index[name], mode, value("DONE"))
            yield dict(case=name, build=variant, mode=mode, node=cut["node"], m=cut["m"],
                       n=cut["n"], k=cut["k"], pacing=value("pace"),
                       a_beats=a, b_beats=b, c_beats=c, first_c=first, last_c=last, done=done,
                       first_a=value("first_A")-e0, last_a=value("last_A")-e0,
                       first_b=value("first_B")-e0, last_b=value("last_B")-e0,
                       a_stalls=value("A_stall"), b_stalls=value("B_stall"),
                       last_b_to_last_c=value("last_C")-value("last_B"),
                       last_c_to_done=done-last, c_stalls=value("C_stall"),
                       mac_per_cycle=round(cut["mac"]/done, 5),
                       gmac_s_if_100mhz=round(cut["mac"]/done/10, 5),
                       us_if_100mhz=round(done/100, 2),
                       previous_mode=prev_mode, switched=switched,
                       previous_done_to_ack=previous_done_to_ack, ack_to_e0=ack_to_e0,
                       phase_budget=cut["phase_budget_cycles"][route],
                       delta_vs_budget=done-cut["phase_budget_cycles"][route])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("logs", type=Path, nargs="+")
    args = parser.parse_args()
    rows = list(measure(args.logs))
    if not rows:
        raise ValueError("no matching measured projections")
    with args.out.open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
