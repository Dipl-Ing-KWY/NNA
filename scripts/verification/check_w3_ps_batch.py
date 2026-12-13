#!/usr/bin/env python3
"""Read-only inventory of an unused W3 PS-only batch kit. Never invokes a debugger."""
import hashlib
import json
from pathlib import Path
import sys

BASE = "0bf72cb5120864da3ce4008f3faec5ecc65b79f9"
FROZEN = {
    "clock-only-fsbl.elf": "a507af4e2ee974594cac4dfa940ce522c18c2180867d4eadfe02cfc3dced1e1f",
    "FFN3-ps.elf": "11270a7d0fa7900514ca5b6a76913c8359e8ba0a4875eaf333f7cab4c120e89e",
    "FFN3-0.bin": "fe530896ef545eb24979a964633447eb3527c215946a7f822dcd775d016ade0a",
    "FFN3-1.bin": "7b4c16a83598752523350cedde16c1211d58c6dca67c08218344bb4fa11a4136",
    "FFN3-2.bin": "7c4c2b940c41426e36a4cf6c83afababacfb8bb1a1dc39162a95bb812e1d109f",
}
FIELD = "bd29d23ff98421ac7ee43b3544ae1311bb8e605c4c449d022afccca9c9ad5b70"
OFFLINE = "417b6235093c3b6f9727f4dcce21bea0f9297b8864c7256af0c1c01f07b1d5ee"
GATES = ["--cold", "--fsbl-exit", "--hold-cpu1", "--tail", "--stage", "--observe"]
EVIDENCE = {"limits-check.json", "identity-check.json", "NAVIGATOR_W3_PS_SCOPE.md", "binding.json", "batch-check.json", "tcl-check.json", "archived-check.json",
            "loop-check.json", "archived-loop.json", "reference-check.json",
            "simulated-logs.json", "review.md", "reproduce.md", "batch_criteria.md",
            "NAVIGATOR_W3_PS_BATCH.md"}
COMMON = {"README.md", "SHA256SUMS", "check.py", "entry.sha256", "PS-only/observe.tcl"}
MINIMUM = {"limits-check.json", "binding.json", "identity-check.json", "NAVIGATOR_W3_PS_SCOPE.md",
           "review.md", "batch-check.json", "reference-check.json", "NAVIGATOR_W3_PS_BATCH.md"}
SLIM = COMMON | {"evidence/" + n for n in MINIMUM}
NAMES = COMMON | {"PS-only/" + n for n in FROZEN} | {"evidence/" + n for n in EVIDENCE}


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest(files):
    return "".join(sha(files[p]) + "  " + p + "\n"
                   for p in sorted(files) if p != "SHA256SUMS").encode("ascii")


def verify(files):
    check(set(files) in (NAMES, SLIM), "unexpected or missing files")
    slim = set(files) == SLIM
    check(manifest(files) == files["SHA256SUMS"], "manifest mismatch")
    evidence = {p[9:]: data for p, data in files.items() if p.startswith("evidence/")}
    binding = json.loads(evidence["binding.json"])
    current = {p[8:]: sha(data) for p, data in files.items() if p.startswith("PS-only/")}
    check(binding["ps"] == {**FROZEN, "observe.tcl": OFFLINE} and binding["identity_entry"] == FIELD,
          "entry hashes")
    check(current == ({"observe.tcl": FIELD} if slim else binding["ps"]), "PS artifacts")
    check(files["entry.sha256"] == (current["observe.tcl"] + "\n").encode(), "entry receipt")
    check(binding["baseline"] == BASE and binding["scope"] == "HOST_ONLY" and
          all(binding[k] is False for k in ("deployable", "board_tested", "board_authorized",
                                            "real_dma", "pl_programmed")) and
          binding["measured_hz"] is None and binding["matrix_jobs"] == 0, "scope")
    check(set(binding["evidence"]) == {n for n in EVIDENCE if n.endswith(".json")} -
          {"binding.json", "simulated-logs.json"}, "missing test binding")
    for path, digest in binding["evidence"].items():
        if not slim or path in MINIMUM:
            check(sha(evidence[path]) == digest, path)
    suite = json.loads(evidence["batch-check.json"])
    check(suite["binding"]["entry_sha256"] == OFFLINE and
          suite["binding"]["spec_sha256"] == sha(evidence["NAVIGATOR_W3_PS_BATCH.md"]) and
          len(suite["cases"]) == binding["independent_cases"] and not suite["board_tested"],
          "Tcl test binding")
    identity = json.loads(evidence["identity-check.json"])
    check(sha(evidence["NAVIGATOR_W3_PS_SCOPE.md"]) == identity["spec"] and
          identity["board_tested"] is False and identity["authorization"] == "NONE", "identity scope")
    for record, entry in [(identity["batch"], OFFLINE), (identity["field"][0], FIELD)]:
        check(record["observed_script"] == entry and record["status"] == 0 and
              record["replay_denied"] and len(record["commands"]) == 11 and
              record["commands"][-2:] == [["mrd", "-address-space", "AP0", "-size", "w", "0xf800025c", "1"],
                                           ["disconnect"]], "identity command log")
    check(len(identity["field"]) == 4 and all(r["status"] and not r["commands"] for r in identity["field"][1:]),
          "field refusal")
    limits = json.loads(evidence["limits-check.json"])
    check(limits["entry"] == OFFLINE and limits["identity"] == FIELD and len(limits["cases"]) == 47 and
          all(v["rc"] != 0 and not v["completion"] and v["target_after_fault"] == 0
              for v in limits["cases"].values()), "stop after fault")
    check(all(v["status"] == "PASS" for v in suite["cases"].values()) and
          suite["cases"]["identity_positive"]["entry_sha256"] == FIELD and
          suite["cases"]["positive"]["gate_order"] == GATES, "test outcomes")
    if slim:
        return FIELD
    step = json.loads(evidence["tcl-check.json"])
    prior = json.loads(evidence["archived-check.json"])
    check(step["script"] == current["observe.tcl"] and len(step["cases"]) == 27 and
          step["cases"] == prior["cases"], "single-step CLI")
    old = json.loads(evidence["archived-loop.json"])
    arm = json.loads(evidence["loop-check.json"])
    logs = json.loads(evidence["simulated-logs.json"])
    check(arm["ps"] == current and len(arm["records"]) == len(old) == 3 and
          logs["scope"] == "SIMULATION_ONLY", "ARM records")
    for rec, comparison, case in zip(arm["records"], old, ("normal", "guest-clock-change",
                                                          "guest-payload-change"), strict=True):
        check(rec["case"] == case and rec["rc"] == comparison["rc"] == int(case != "normal") and
              rec["report_sha256"] == comparison["report_sha256"] and
              rec["forbidden_calls"] == 0 and rec["connection_count"] == rec["disconnected"] == 1 and
              comparison["connection_count"] == 6 and rec["readback_blocks"] == 54 and
              rec["writes"] == 27 and rec["transfer_bytes"] == 818432, case)
        raw = logs["runs"][case]
        check(raw["exit"] == rec["rc"] and sha(bytes.fromhex(raw["report_hex"])) == rec["report_sha256"],
              "guest report")
        for key in ("stdout", "stderr", "event_log"):
            check(sha(raw[key].encode()) == rec[key + "_sha256"], key)
        rows = [json.loads(line) for line in raw["event_log"].splitlines()]
        check(rows and all(r["images"] == FROZEN and r["session"] == rows[0]["session"] for r in rows),
              "mixed history")
        check([r["stage"] for r in rows if r["event"] == "start"] == ["--connect", *GATES], "order")
        ok = case == "normal"
        events = [r["event"] for r in rows]
        check(events == ["start", "pass"] * 6 + ["start", "pass" if ok else "stop",
              "disconnect_start", "disconnect_ok"] + (["complete"] if ok else []), "sequence")
        check(rows[-1]["disconnect"] == "ok" and bool(rows[-1]["first_error"]) != ok and
              rows[-1]["final_status"] == ("COMPLETE" if ok else "STOPPED"), "final state")
    ref = json.loads(evidence["reference-check.json"])
    for name in ("FFN3", "OUT"):
        job = ref["jobs"][name]
        check(job["p4_006"] == job["w3_reference"] == job["archived_c_i32le"] and
              job["entries"] == 6144 and not ref["historical_dma_reused"] and
              not ref["historical_timing_reused"] and not ref["ran_job"], "reference " + name)
    return current["observe.tcl"]


def read_kit(root):
    paths = list(root.rglob("*"))
    for path in paths:
        check(not path.is_symlink() and not getattr(path, "is_junction", lambda: False)(), "link in kit")
    check({p.relative_to(root).as_posix() for p in paths if p.is_dir()} == {"PS-only", "evidence"},
          "use a pristine package, do not erase or reuse prior custody")
    names = {p.relative_to(root).as_posix() for p in paths if not p.is_dir()}
    check(names in (NAMES, SLIM), "kit inventory")
    return {name: (root / name).read_bytes() for name in names}


if __name__ == "__main__":
    check(len(sys.argv) == 1, "no arguments accepted")
    kit = read_kit(Path(__file__).resolve().parent)
    entry = verify(kit)
    print("IDENTITY_ONLY" if entry == FIELD else "OFFLINE_SIX_GATES_ONLY")
    print("OFFLINE_INVENTORY_OK", len(kit), "files", "observe.tcl", entry)
    print("AUTHORIZATION=NONE BOARD=UNTESTED PL=HOLD MEASURED_HZ=TBD DMA=DENIED JOBS=0")
