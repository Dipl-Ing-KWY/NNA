#!/usr/bin/env python3
"""One local simulation run, always to fresh directories. No hardware backend."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.dont_write_bytecode = True
from audit_w3_guard_fsbl import ROOT, FSBL, XSA, TOOLS, check, digest, dump, sha
from check_w3_ps_containment import WORK, IMAGE, SPEC, read, verify
from w3_aon_bridge import IV, VVP, SRC

HERE = Path(__file__).resolve().parent
BASE = "f29672b4e651404ef5dcb1bbee1883c753946fa2"
CONTRACT = ROOT/"docs/spec/implementation/NAVIGATOR_W3_PS_CONTAINMENT.md"
FEEDBACK = CONTRACT.with_name("NAVIGATOR_W3_PS_FEEDBACK.md")
RULES = SRC.parent/"verify/containment_criteria.md"
BUILD = ROOT/"scripts/build/build_w3_ps_containment.py"
TEST = HERE/"test_w3_aon_guard.py"
REPLAY = HERE/"replay_w3_ps_containment.py"
CHECK = HERE/"check_w3_ps_containment.py"
FBTEST = SRC.parent/"verify/tb_w3_hold_feedback.sv"
OBSERVER = FSBL.parent/"FFN3-ps.elf"
PACKAGE = HERE/"package_w3_ps_containment.py"


def manifest():
    sources = [CONTRACT, FEEDBACK, RULES, BUILD, TEST, REPLAY, CHECK, FBTEST, PACKAGE, Path(__file__),
               SRC.parent/"verify/tb_w3_aon_guard.sv",
               *(SRC/f for f in ("chain.c", "chain.ld", "boot.S", "w3_aon_guard.sv", "w3_hold_feedback.sv",
                                  "tb_w3_chain.sv")),
               *(HERE/f for f in ("w3_aon_bridge.py", "audit_w3_guard_fsbl.py", "check_w3_matrix_arm.py",
                                   "replay_w3_guard_handoff.py")),
               ROOT/"reports/P7-003/20261213-w3-ps-batch/loop-check.json"]
    return {f.relative_to(ROOT).as_posix(): digest(f) for f in sources}


def execute():
    tag = str(time.time_ns())
    dirs = {key: WORK/(key+"-"+tag) for key in ("boot", "repeat", "aon", "feedback", "run", "log")}
    log = dirs["log"]
    log.mkdir(parents=True)
    env = dict(os.environ, TMP=str(log), TEMP=str(log), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    binding = manifest()
    check(digest(CONTRACT) == SPEC, "frozen contract")
    tools = {str(f): digest(f) for f in (IV, VVP, Path(sys.executable),
             *(TOOLS/("arm-none-eabi-"+name+".exe") for name in ("gcc", "nm", "objdump", "readelf")),
             ROOT/"build/w3-matrix/emulator/unicorn/lib/unicorn.dll")}
    commands = {}

    def call(key, cmd, expected_failure=None):
        cmd = [str(x) for x in cmd]
        print(key, " ".join(cmd), flush=True)
        p = subprocess.run(cmd, env=env, cwd=ROOT, timeout=300, capture_output=True)
        out, err = (x.decode("utf-8", "replace") for x in (p.stdout, p.stderr))
        record = dict(argv=cmd, rc=p.returncode, stdout=out, stderr=err, expected_rejection=expected_failure)
        dump(log/(key+".json"), record)
        commands[key] = p.returncode
        if expected_failure is None:
            check(not p.returncode, (key, out[-400:], err[-1200:]))
        else:
            check(p.returncode == 1 and ("ValueError: "+expected_failure) in err, (key, record))
        return out

    def python(key, script, *paths, reject=None):
        cmd = [sys.executable, "-B", *(f.relative_to(ROOT) for f in (script, *paths))]
        return call(key, cmd, reject)

    b, r = dirs["boot"], dirs["run"]
    for k in ("boot", "repeat"):
        python(k, BUILD, dirs[k])
    repeated = {}
    for f in ("chain.model.elf", "bound_tables.h", "nm.txt", "readelf.txt", "objdump.txt", "build.json",
              "observer-objdump.txt", "payload.json", "audit/ps7-tables.json"):
        repeated[f] = digest(b/f)
        check(repeated[f] == digest(dirs["repeat"]/f), "reproducibility "+f)
    check(repeated["chain.model.elf"] == IMAGE, "model pin")
    print("repeat ELF", IMAGE, flush=True)
    python("aon", TEST, dirs["aon"])
    independent = read(dirs["aon"]/"aon-check.json")
    check(independent["aggregate"] == "PASS" and independent["case_count"] == 49 and
          independent["dut"]["sha256"] == digest(SRC/"w3_aon_guard.sv") and
          independent["spec_sha256"] == SPEC, "independent RTL")
    dirs["feedback"].mkdir()
    unit = dirs["feedback"]/"feedback.vvp"
    call("fb_compile", [IV, "-g2012", "-s", "tb_w3_hold_feedback", "-o", unit, SRC/"w3_hold_feedback.sv", FBTEST])
    fb = call("fb_test", [VVP, unit])
    check(fb.splitlines().count("HOLD_FEEDBACK_OK") == 1 and "ERROR:" not in fb and "FATAL:" not in fb, "feedback TB")
    (unit.parent/"unit.log").write_bytes(fb.encode())

    # Use the same CLI for positive operation and for corrupted-input rejection.
    for i, (filename, error) in enumerate((("body", "boot input"), ("load", "load header"),
                                           ("symbols", "nm.txt"), ("descriptor", "payload.json")), 1):
        alt, out = WORK/("invalid-"+tag+str(i)), WORK/("run-"+tag+str(i))
        (alt/"audit").mkdir(parents=True)
        for f in ("nm.txt", "payload.json", "audit/ps7-tables.json", "chain.model.elf", "build.json"):
            (alt/f).write_bytes((b/f).read_bytes())
        if filename == "load":
            m = read(alt/"build.json")
            m["size"] -= 4
            (alt/"build.json").write_text(json.dumps(m), encoding="utf-8")
        elif filename == "body":
            path = alt/"chain.model.elf"
            data = bytearray(path.read_bytes())
            data[4100] ^= 1
            path.write_bytes(data)
            m = read(alt/"build.json")
            m["image"] = sha(data)
            (alt/"build.json").write_text(json.dumps(m), encoding="utf-8")
        else:
            path = alt/("nm.txt" if filename == "symbols" else "payload.json")
            path.write_bytes(path.read_bytes()+b" ")
        python("reject_"+filename, REPLAY, alt, out, reject=error)
        check(not (out/"manifest.json").exists() and not list((out/"cases").glob("*.json")), "invalid inputs ran")
    python("replay", REPLAY, b, r)
    python("checker", CHECK, b, r)
    joint = verify(b, r)
    check(joint == read(r/"checks.json") and joint["expected_results"] == 83 and
          joint["counts"] == {"MODEL_SIX_HELD": 3, "MODEL_FAULT_HELD": 50, "UNKNOWN": 30}, "joint results")
    rtl = read(r/"rtl-build.json")
    check(all(digest(SRC/f) == h for f, h in rtl["sources"].items()) and not rtl["rc"], "DUT snapshot")
    check(manifest() == binding, "source changed during run")
    outputs = {}
    for key, folder in dirs.items():
        for file in sorted(folder.rglob("*")):
            if file.is_file() and file.suffix in (".txt", ".json", ".log", ".elf", ".h"):
                outputs[key+"/"+file.relative_to(folder).as_posix()] = digest(file)
    receipt = dict(result="OFFLINE_CHECKS_COMPLETE", sources=binding, tools=tools, directories={k: v.name for k, v in dirs.items()},
         outputs=outputs, log=log.name, repeated=repeated, base=BASE, commands=commands, board_tested=False,
         six_gates="HOLD", deployable=False, board_gates=0, measured_reference_hz=None, measured_fclk_hz=None,
         aon_cases=independent["case_count"], feedback_unit="HOLD_FEEDBACK_OK", joint_cases=joint["expected_results"],
         joint_results=joint["counts"], mutations_rejected=len(joint["rejected"]), invalid_inputs_rejected=4,
         fixed_inputs={f.name:digest(f) for f in (FSBL, XSA, OBSERVER)}, actuator="model only",
         reference_supply_proven=False, physical_isolation_proven=False, observer_terminal_report=read(b/"payload.json")["expected_report"])
    dump(log/"receipt.json", receipt)
    print("C6_OFFLINE_ONLY", log/"receipt.json", digest(log/"receipt.json"), joint["counts"], flush=True)


if __name__ == "__main__":
    check(len(sys.argv) == 1, "no live mode or device arguments")
    execute()
