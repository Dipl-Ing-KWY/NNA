"""Cycle accounting for the Navigator W0 job and the selected local shared-array prototype."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess

from m8_prefill_decode import build, divup

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/P4-001/20261212-pl-throughput"
HISTORY = ROOT / "reports/P4-001/20261212-pd01/cycles.csv"
DEPTH = {"FFN3": 640, "OUT": 2432}


def require(test, reason):
    if not test:
        raise ValueError(reason)


def rate(mac, cycles):
    return dict(cycles=cycles, mac_per_cycle=round(mac / cycles, 6),
                gmac_s_if_100mhz=round(mac / cycles / 10, 6),
                peak_pct=round(100 * mac / (256 * cycles), 5))


def shape(m, n, k):
    """E0 to first sampled DONE. Continuous source and always-ready sink."""
    require(1 <= m <= 32 and 1 <= n <= 192 and 1 <= k <= 2432, "shape out of range")
    p, t = divup(n, 16), divup(m, 16)
    a, b, replay = m * divup(k, 8), 2 * p * k, (t - 1) * p * k
    scalar, drain, ctrl = m * n, 30 * p * t, 4 * p * t + 1
    cycles = a + b + replay + scalar + drain + ctrl
    c = m * divup(n, 2)
    mac = m * n * k
    # Hypothesis only. Two complete B banks, conservative fill of panel 0,
    # then fetch the next panel while processing this panel from local memory.
    panel = t * (k + 34) + 16 * m
    ping = a + 2*k + (p-1)*max(2*k, panel) + t*(k+34) + (n-16*(p-1))*m + 1
    return dict(m=m, n=n, k=k, mac=mac, a_load=a, b_stream=b, replay=replay,
                c_scalar=scalar, drain=drain, control=ctrl, c_beats=c,
                first_c=a+2*k+33+min(n, 2), generic=cycles+p*k,
                fully_overlapped_floor=max(a+b, c, p*t*k),
                model_two_banks=ping, **rate(mac, cycles))


def check_history(cuts):
    """Reconcile both measured routes against the same six captured shapes."""
    seen = set()
    for r in csv.DictReader(HISTORY.read_text(encoding="utf-8").splitlines()):
        if (r["build"] not in ("generic", "shared") or int(r["pacing"]) != 0
                or (r["build"] == "shared" and r["mode"] == "0")):
            continue
        node, m = r["node"], int(r["m"])
        x = shape(m, int(r["n"]), int(r["k"]))
        generic = r["build"] == "generic"
        key = (node, m, generic)
        require(key not in seen and x["k"] == DEPTH[node] and x["n"] == 192,
                f"duplicate or wrong projection {key}")
        seen.add(key)
        expected = x["generic" if generic else "cycles"]
        require([int(r[f"{part}_beats"]) for part in "abc"] == cuts[node, m]["beats_abc"]
                and int(r["done"]) == expected and int(r["last_c"]) == expected - 2
                and int(r["first_c"]) == x["first_c"] + generic*x["k"], f"history {key}")
    require(len(seen) == 12, f"missing history, found {len(seen)}")
    return len(seen)


# Archived results are bound to their original source, even after later RTL changes.
# A caller supplying a new run directory always checks the live checkout.
ARCHIVE_REV = "acfcb880bf3d804b626141ea289dba53c753467f"


def source_bytes(name, archived):
    if archived:
        return subprocess.check_output(["git", "show", f"{ARCHIVE_REV}:{name}"], cwd=ROOT)
    return (ROOT / name).read_bytes()


def check_pd(folder, cuts, archived=False):
    run = json.loads((folder / "result.json").read_bytes())
    log = (folder / "xsim.log").read_text(encoding="utf-8")
    require(run["status"] == "PASS" and run["suite"] == "throughput"
            and run["simulator"] == "xsim" and run["variant"] == "shared"
            and run["compile_defines"] == {"PD_ENABLE": 1, "PD_DECODE_IMPL": 0}
            and run["source_stable_during_run"] and run["source_hashes_before"]
            and run["source_hashes_before"] == run["source_hashes_after"]
            and "PD_ALL_CASES_PASS" in log and "PD_FAIL " not in log,
            "incomplete shared pressure run")
    sources = {p.replace("\\", "/"): h for p, h in run["source_hashes_after"].items()}
    sources["scripts/verification/run_m8_prefill_decode.py"] = run["runner_sha256"]
    sources["docs/spec/implementation/M8_PREFILL_DECODE_V01.md"] = run["spec_sha256"]
    for p, sha in sources.items():
        original = source_bytes(p, archived)
        lf = original.replace(b"\r\n", b"\n")
        variants = (original, lf, lf.replace(b"\n", b"\r\n"))
        require(sha in {hashlib.sha256(b).hexdigest() for b in variants},
                f"source changed since shared run: {p}")
    cases = {r["label"]: r for r in run["cases"]}
    lines = [dict(re.findall(r"(\w+)=([^ ]+)", line)) for line in log.splitlines()
             if line.startswith("PD_METRIC ")]
    require(lines == run["metrics"] and len(lines) == len(cases) == run["cases_passed"] == 9,
            "shared metric count or record mismatch")
    profiles = {(m, pace) for m in (1, 32) for pace in (0, 1, 4, 5)} | {(32, 6)}
    rows = []
    for r in lines:
        label = r["case"]
        c = cases.pop(label)
        m, pace = int(r["M"]), int(r["pace"])
        profiles.remove((m, pace))
        x = shape(m, int(r["N"]), int(r["K"]))
        cut = cuts["FFN3", m]
        cycles = int(r["DONE"]) - int(r["E0"])
        require(f"PD_CASE_PASS case={label}" in log and c["pace"] == pace
                and int(r["mode"]) == (2 if m == 1 else 1) and int(r["ERROR"]) < 0
                and (x["n"], x["k"], int(r["ZA"])) == (192, 640, cut["za"])
                and c["input_stream_sha256"] == cut["input_stream_sha256"]
                and [int(r[f"{part}_fire"]) for part in "ABC"] == cut["beats_abc"]
                and cycles == int(r["cmd_to_done"]) and cycles - 2 == int(r["cmd_to_last_C"])
                and (cycles == x["cycles"] if not pace else cycles > x["cycles"])
                and (int(r["C_stall"]) > 0) == (pace in (1, 5, 6)), f"PD mismatch {label}")
        rows.append(dict(m=m, pace=pace, first_c=int(r["cmd_to_first_C"]),
                         c_stalls=int(r["C_stall"]), extra=cycles-x["cycles"], **rate(x["mac"], cycles)))
    return rows

def check_w0(path, cuts):
    """MMIO harness: TB start (before programming) through private C job_done."""
    text = path.read_text(encoding="utf-8", errors="replace")
    require("MMIO_W0 two IRQ/ACK jobs" in text and "$finish called" in text
            and not re.search(r"Fatal:|FATAL_ERROR|^ERROR:", text, re.M), f"failed run {path}")
    rows = []
    for i, node in enumerate(("OUT", "FFN3"), 1):
        def match(pattern):
            matches = re.findall(pattern, text, re.M)
            require(len(matches) == 1, f"missing/duplicate {pattern} in {path}")
            return matches[0]

        before, cmds, nb, vec = map(int, match(
            rf"^node={i} cycles=(\d+) requests=13 cmds=(\d+) bytes=(\d+) "
            r"vectors=(\d+) stalls=\d+ M8_results=6144"))
        writes, done = map(int, match(
            rf"^private C node={i} commands=(\d+) short=12 bytes=24576 cycles=(\d+) delayed_final=32"))
        sampled, bins, stalls, wait = match(
            rf"^W0_EVENTS node={i} sampled=(\d+) bins_000_to_111=([\d,]+) "
            r"stalls_R_M_W=([\d,]+) status_wait=(\d+)")
        period, gaps = map(int, match(rf"^W0_READ_WAIT node={i} period=(\d+) cycles=(\d+)"))
        hist = list(map(int, bins.split(",")))
        r, v, w = [sum(x for j, x in enumerate(hist) if j & bit) for bit in (4, 2, 1)]
        cut = cuts[node, 32]
        plan = cut["transfer_plan"]["tb_page_edges"]
        require(done == sum(hist) == int(sampled) and len(hist) == 8 and before < done
                and r == nb // 8 == sum(cut["beats_abc"][:2]) and w == cut["beats_abc"][2]
                and vec == v == cut["mac"] // 256 and hist[6:] == [0, 0]
                and cmds == plan["read"]["commands"] and writes == plan["scatter_c"]["commands"],
                f"inconsistent W0 events for {node} in {path}")
        require(period == (2 if path.stem == "w0-read2" else 1)
                and gaps == (r - cmds) * (period - 1)
                and (int(stalls.split(",")[2]) == 0) == (path.stem == "w0-free"),
                f"wrong pressure profile {path}")
        rows.append(dict(node=node, read_cmd=cmds, write_cmd=writes, input_done=before, read_gaps=gaps,
                         bins_RMW=hist, stalls_RMW=list(map(int, stalls.split(","))),
                         status_wait=int(wait), **rate(cut["mac"], done)))
    return rows


def pair_bounds(pair):
    mac = sum(x["mac"] for x in pair)
    read = sum(x["a_load"] + x["b_stream"] for x in pair)
    write = sum(x["c_beats"] for x in pair)
    vec = mac // 256
    retired = sum(x["drain"] + x["c_scalar"] for x in pair)
    # First 15 rows of each tile must finish CMD + eight beats + STS
    # before scalar output continues. Give the last row free overlap.
    blocked = len(pair) * 24 * 15 * (1 + 8 + 1)
    bounds = {"array_only": vec, "ideal_independent_rw": max(read, write, vec),
              "ideal_one_aggregate_beat": max(read+write, vec),
              "w0_load_then_mac": read + vec,
              "w0_serial_floor": read + vec + retired + blocked,
              "local_generic": sum(x["generic"] for x in pair),
              "local_shared": sum(x["cycles"] for x in pair),
              "hypothesis_two_banks": sum(x["model_two_banks"] for x in pair)}
    # For these two M=32 jobs, both local tile times already exceed the
    # next panel's 2K load. Non-overlapped per-row waits extend this branch.
    ping = bounds["hypothesis_two_banks"]
    bounds["hypothesis_plus_10_per_nonfinal_row"] = ping + blocked
    bounds["hypothesis_plus_11_per_nonfinal_row"] = ping + blocked + len(pair) * 24 * 15
    return {name: rate(mac, d) for name, d in bounds.items()}


def chart(rows):
    """No plotting packages required. Only the six markers are simulated data."""
    def x(m):
        return 84 + 24*(m-1)

    def y(per_cycle):
        return 375 - 1.72*per_cycle

    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="960" height="460" viewBox="0 0 960 460">',
             '<rect width="100%" height="100%" fill="white"/>',
             '<g font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif" font-size="15" fill="#24364a">',
             '<text x="35" y="33" font-size="21" font-weight="600">共享 INT8 阵列的吞吐随行数变化　N = 192</text>',
             '<text x="35" y="57">有效 MAC / 拍　局部描述符提交至 DONE　连续供数、输出无反压</text>',
             '<rect x="456" y="76" width="384" height="299" fill="#f3f6fa"/>',
             '<text x="471" y="120">第 17 行触发第二个行块的权重回放</text>']
    for tick in (0, 40, 80, 120, 160, 166.4):
        h = y(tick)
        if tick == 166.4:
            parts.extend([f'<path d="M84 {h}h752" stroke="#996327" stroke-dasharray="6 4"/>',
                          f'<text x="846" y="{h+5}" fill="#996327">峰值的 65%</text>'])
        else:
            parts.extend([f'<path d="M84 {h}h752" stroke="#d7dee7"/>',
                          f'<text x="71" y="{h+5}" text-anchor="end">{tick}</text>'])
    for m in (1, 4, 8, 12, 16, 17, 20, 24, 28, 32):
        parts.append(f'<text x="{x(m)}" y="399" text-anchor="middle">{m}</text>')
    for node, color in (("OUT", "#076c68"), ("FFN3", "#ac442f")):
        values = [(r["m"], r["mac_per_cycle"]) for r in rows if r["node"] == node]
        points = " ".join(f"{x(m)},{y(v):.2f}" for m, v in values)
        parts.append(f'<polyline points="{points}" stroke="{color}" stroke-width="3" fill="none"/>')
        for m, v in values:
            if m in (1, 16, 32):
                parts.append(f'<circle cx="{x(m)}" cy="{y(v):.2f}" r="5" fill="{color}"/>')
        parts.append(f'<text x="845" y="{y(values[-1][1])+5:.2f}" fill="{color}">{node} {values[-1][1]:.1f}</text>')
    parts += ['<text x="84" y="437">行数 M</text>',
              '<text x="288" y="437">折线为周期模型　实心点为 XSim 校验形状（M = 1、16、32）</text>', '</g></svg>']
    return "\n".join(parts) + "\n"


def w0_sources(archived=False):
    # Normalized line endings let the manifest survive a Git checkout on either OS.
    inputs = [
        "pl/rtl/integration/matrix_w0_projection_input.sv",
        "pl/rtl/integration/matrix_w0_projection.sv",
        "pl/rtl/integration/matrix_w0_mmio.sv",
        "pl/rtl/control/axil_frontend.sv",
        "pl/rtl/control/matrix_w0_panel_read.sv",
        "pl/rtl/dataflow/matrix_raw_loader.sv",
        "pl/rtl/dataflow/m7_a_panel_cache.sv",
        "pl/rtl/dataflow/matrix_private_c_writer.sv",
        "pl/rtl/compute/systolic_array.sv",
        "pl/rtl/compute/compute_engine_top.sv",
        "pl/tb/dataflow/tb_matrix_raw_loader.sv",
        "pl/tb/dataflow/matrix_mmio_driver.svh",
        "pl/tb/dataflow/matrix_private_c_transport.svh",
        "scripts/verification/run_matrix_raw_loader.py",
        "scripts/verification/run_m8_prefill_decode_w0_baseline.py",
        "scripts/benchmark/matrix_job_baseline.py",
    ]
    return {p: hashlib.sha256(source_bytes(p, archived).replace(b"\r\n", b"\n")).hexdigest()
            for p in inputs}


def compute(raw):
    fixture = build()
    cuts = {(x["node"], x["m"]): x for x in fixture["cuts"]}
    history = check_history(cuts)
    rows = [dict(node=node, **shape(m, 192, k))
            for node, k in DEPTH.items() for m in range(1, 33)]
    pair = [r for r in rows if r["m"] == 32]
    mac = sum(x["mac"] for x in pair)
    bounds = pair_bounds(pair)
    # For fixed panel counts, throughput increases with M and N. For each
    # K-word count, its largest K wins. Aligned endpoints increase with K.
    best = max((shape(m, n, 2432) for m in (16, 32) for n in range(16, 193, 16)),
               key=lambda r: r["mac"] / r["cycles"])
    archived = raw.resolve() == (REPORT / "evidence").resolve()
    pd = check_pd(raw, cuts, archived)
    simulations = {}
    for test in ("base", "read2", "free"):
        jobs = check_w0(raw / f"w0-{test}.log", cuts)
        cycles = sum(j["cycles"] for j in jobs)
        require(cycles >= bounds["w0_serial_floor"]["cycles"], "invalid serial floor")
        simulations[test] = dict(jobs=jobs, pair=rate(mac, cycles))
    require(simulations["free"]["pair"]["cycles"] < simulations["base"]["pair"]["cycles"]
            < simulations["read2"]["pair"]["cycles"], "unexpected W0 pressure ordering")
    read = sum(r["a_load"] + r["b_stream"] for r in pair)
    goals = {pct: {"max_job_cycles": mac * 100 // (256 * pct),
                   "min_input_GB_s_if_100mhz": round(read * 8 * 0.1 * (256*pct/100) / mac, 6)}
             for pct in (65, 80, 100)}
    report = dict(deployable=False, scope="behavioral W0 MMIO and local shared, separate windows",
                  model_sha256=fixture["model_sha256"], history_checks=history,
                  w0_source_sha256_lf=w0_sources(archived), w0_defines=["MATRIX_PRIVATE_C", "MATRIX_MMIO"],
                  max_local_shared=best, pair=bounds, peak_pct_goals=goals,
                  w0_mmio=simulations, shared_ffn3=pd)
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return {"audit.json": json.dumps(report, indent=2) + "\n", "shapes.csv": out.getvalue(),
            "throughput.svg": chart(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=REPORT / "evidence")
    parser.add_argument("--out", type=Path, help="write a fresh report instead of checking the archive")
    args = parser.parse_args()
    outputs = compute(args.raw)
    if args.out:
        args.out.mkdir(exist_ok=True, parents=True)
    for name, value in outputs.items():
        if args.out:
            (args.out / name).write_bytes(value.encode())
        else:
            require((REPORT / name).read_text(encoding="utf-8") == value, f"archive differs: {name}")
    print("Reconciled W0 MMIO traces, shared FFN3 pressure, 12 historical controls and 64 modeled shapes.")


if __name__ == "__main__":
    main()
