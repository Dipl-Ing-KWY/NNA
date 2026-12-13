"""Replay each isolated PS descriptor on the W3-P1 RTL, with fixed raw fixtures."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time

sys.dont_write_bytecode = True
from run_matrix_w3_engine import ROOT, SOURCES, TB, run_logged, sha

GOLD = ROOT / "build/w3-asr/inputs/golden"
REF = ROOT / "reports/P7-003/20261212-w3-asr/reference.json"
DUT = [ROOT / x for x in SOURCES[:12]]
SOURCE = DUT + [TB, TB.with_name("matrix_mmio_driver.svh"), Path(__file__).resolve(),
                ROOT / "scripts/verification/run_matrix_w3_engine.py", REF]


def snapshot():
    return {f.relative_to(ROOT).as_posix(): sha(f) for f in SOURCE}


def run():
    base = ROOT / "build/w3-matrix"
    out = base / ("xsim-" + str(time.time_ns()))
    out.mkdir(parents=True)
    print(out, flush=True)
    os.environ["TEMP"] = os.environ["TMP"] = str(out)
    ref = json.loads(REF.read_text(encoding="utf-8"))["golden"]
    before = snapshot()
    stages, cases = [], {}
    for job, node in (("FFN3", 2), ("OUT", 1)):
        for name, ext, n in (("a", "a.u8", 8), ("b", "bpanel.i8", 8), ("c", "c.i32le", 4)):
            data = (GOLD / f"{job}.{ext}").read_bytes()
            if hashlib.sha256(data).hexdigest() != ref[job]["sha256"][ext]:
                raise ValueError(f"{job}.{ext} digest")
            (out / f"p{node}.{name}.hex").write_text(
                "".join(data[i:i+n][::-1].hex() + "\n" for i in range(0, len(data), n)),
                encoding="ascii")
    def action(name, prog, args):
        command = shutil.which(prog)
        if not command:
            raise RuntimeError(prog)
        run_logged(name, [command, *args], out, out, stages, timeout=600)
    flags = [value for symbol in ("W3_DUAL", "W3_P1", "W3_BOARD_P1", "W3_RAM_MATRIX")
             for value in ("--define", symbol)]
    action("compile", "xvlog", ["--sv", *flags, "--include", TB.parent, *DUT, TB])
    action("elab", "xelab", ["--mt", "2", "--timescale", "1ns/1ps",
                            "--override_timeunit", "--override_timeprecision",
                            "tb_matrix_w3_engine", "-s", "w3_ram"])
    for suffix in ("full", "half"):
        for job, node in (("FFN3", 2), ("OUT", 1)):
            case = f"{job}-{suffix}"
            args = ["w3_ram", "--runall", "--onerror", "quit"]
            if node == 1:
                args.extend(["--testplusarg", "W3_RAM_OUT"])
            if suffix == "half":
                args.extend(["--testplusarg", "W3_READ_HALF"])
            action(case, "xsim", args)
            log = (out / (case + ".log")).read_text(encoding="utf-8")
            metrics = [dict(re.findall(r"(\w+)=([0-9,-]+)", line))
                       for line in log.splitlines() if line.startswith("W3_METRIC ")]
            counters = [(int(i), int(x)) for i, x in re.findall(r"W3_COUNT idx=(\d+) raw=(\d+)", log)]
            if (log.count("W3_RAM_PASS jobs=1 private_c_words=6144") != 1
                    or f"W3_RESULT node={node} checked_int32=6144 all_match=1" not in log
                    or "build=f6060003 config=f6064301 abi=1" not in log.lower()
                    or len(metrics) != 1 or int(metrics[0]["node"]) != node
                    or int(metrics[0]["pace"]) != int(suffix == "half")
                    or [i for i, _ in counters] != list(range(10))):
                raise RuntimeError(case + " incomplete")
            raw = [x for i, x in counters]
            if (raw[:7] != [52 if node == 2 else 150, 384, 143360 if node == 2 else 544768,
                            24576, 0, 0, 24 * ref[job]["K"]] or not raw[7] or max(raw) >= 0xffffffff):
                raise RuntimeError(f"{case} counters {raw}")
            words = (out / "c-observed.hex").rename(out / f"{case}.hex").read_text().splitlines()
            data = b"".join(bytes.fromhex(w.strip())[::-1] for w in words
                            if w.strip() and not w.lstrip().startswith(("//", "@")))
            if (len(data) != 24576 or hashlib.sha256(data).hexdigest() != ref[job]["sha256"]["c.i32le"]):
                raise RuntimeError(case + " C readback mismatch")
            (out / f"{case}.i32le").write_bytes(data)
            cases[case] = dict(metrics=metrics[0], counts=raw, c_sha256=hashlib.sha256(data).hexdigest(),
                               log_sha256=sha(out / f"{case}.log"))
            print(case, metrics[0]["cycles"], raw, flush=True)
    if before != snapshot():
        raise RuntimeError("inputs changed")
    result = dict(scope="XSIM_ENGINE_MOCK_MOVERS", board_tested=False, deployable=False,
                  cases=cases, sources=before)
    (out / "stages.json").write_text(json.dumps(stages, indent=2) + "\n")
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    run()
