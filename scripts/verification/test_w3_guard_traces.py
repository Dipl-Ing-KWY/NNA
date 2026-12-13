#!/usr/bin/env python3
"""Independently check saved G4 restricted-execution event traces (no DUT execution)."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
XSA = ROOT / "artifacts/local/W3-P1-9eddeb9/w3_100mhz.xsa"
XSA_SHA = "29ff9332e5561e1e8ab3d45c145f445d987ae08c724d7906e9eed387744e5d7d"
CSHA = "de789ae3b9cdbb49b4f01c5ae413517699a8925f4a757837a6e6d8919d414c48"
HSHA = "3a497f8b108da86b2d8b435414119c60faaed0b82676426c6e8378c69831ee75"
ORIG_ELF = "a507af4e2ee974594cac4dfa940ce522c18c2180867d4eadfe02cfc3dced1e1f"
TRACE_SHA = "b8b7b07df2e1131adc7ae9838b39a923e724c95b28e9743d80d82819ad9213ae"
OPS = {"EXIT": 0, "WRITE": 0x22, "MASKWRITE": 0x33, "MASKPOLL": 0x42}
GROUPS = ("mio", "pll", "clock", "ddr", "peripherals")
MASKWRITE_READ_PC, POLL_PCS, WRITE_PC = 0x2B88, (0x2B4C, 0x2B6C), 0x2B98
PARKED = 0x5041524B


def sha(b):
    return hashlib.sha256(b).hexdigest()


def load_expected():
    raw = XSA.read_bytes()
    if sha(raw) != XSA_SHA:
        raise ValueError("frozen XSA SHA-256 mismatch")
    with zipfile.ZipFile(XSA) as z:
        cdata = z.read(next(n for n in z.namelist() if n.rsplit("/", 1)[-1] == "ps7_init.c"))
        hdata = z.read(next(n for n in z.namelist() if n.rsplit("/", 1)[-1] == "ps7_init.h"))
    if sha(cdata) != CSHA or sha(hdata) != HSHA:
        raise ValueError("frozen ps7_init source SHA mismatch")
    csrc = re.sub(rb"/\*.*?\*/|//[^\n]*", b"", cdata, flags=re.S).decode("ascii")
    opcodes = {k: int(v) for k, v in re.findall(r"#define\s+OPCODE_(\w+)\s+([0-9]+)U", hdata.decode("ascii"))}
    if opcodes != {"EXIT": 0, "CLEAR": 1, "WRITE": 2, "MASKWRITE": 3, "MASKPOLL": 4, "MASKDELAY": 5}:
        raise ValueError("unexpected XSA opcode definitions")
    result = {}
    for rev in (1, 2, 3):
        all_ops = []
        for group in GROUPS:
            name = f"ps7_{group}_init_data_{rev}_0"
            match = re.search(r"unsigned long\s+" + name + r"\s*\[\]\s*=\s*\{(.*?)\};", csrc, re.S)
            if not match:
                raise ValueError("missing XSA table " + name)
            body = match.group(1)
            for opname, args_text in re.findall(r"EMIT_(\w+)\(([^)]*)\)", body):
                if opname not in OPS:
                    raise ValueError(f"unsupported table operation {opname}")
                args = [int(x.strip().rstrip("Uu"), 0) for x in args_text.split(",") if x.strip()]
                expected_n = {"EXIT": 0, "WRITE": 2, "MASKWRITE": 3, "MASKPOLL": 2}[opname]
                if len(args) != expected_n:
                    raise ValueError(f"bad {opname} tuple in {name}")
                all_ops.append((opname, *args))
        if not all_ops or all_ops[-1][0] != "EXIT":
            raise ValueError("table sequence lacks terminal EXIT")
        result[rev] = all_ops
    return result


def validate_case(name, case, expected_ops, initial):
    errors = []
    events = case.get("events")
    if not isinstance(events, list) or any(not isinstance(e, list) or len(e) != 4 or e[1] not in ("R", "W") for e in events):
        return ["malformed event list"]
    if any(not all(isinstance(e[i], int) for i in (0, 2, 3)) for e in events):
        return ["event fields must be integer PC/address/value"]
    writes = [(e[2], e[3]) for e in events if e[0] == WRITE_PC and e[1] == "W"]
    polls = [(e[2], e[3]) for e in events if e[0] in POLL_PCS and e[1] == "R"]
    actual_table_actions = [(e[1], e[2], e[3]) for e in events
                            if (e[0] == MASKWRITE_READ_PC and e[1] == "R") or (e[0] == WRITE_PC and e[1] == "W")]
    regs = dict(initial)
    expected_writes = []
    expected_polls = []
    expected_actions = []
    for op in expected_ops:
        kind = op[0]
        if kind == "WRITE":
            _, addr, value = op
            regs[addr] = value
            if addr not in (0xF8000004, 0xF8000008):
                expected_writes.append((addr, value))
                expected_actions.append(("W", addr, value))
        elif kind == "MASKWRITE":
            _, addr, mask, value = op
            old = regs.get(addr, 0)
            new = (old & (~mask & 0xFFFFFFFF)) | (value & mask)
            regs[addr] = new
            if addr not in (0xF8000004, 0xF8000008):
                expected_actions.extend([("R", addr, old), ("W", addr, new)])
                expected_writes.append((addr, new))
        elif kind == "MASKPOLL":
            _, addr, mask = op
            expected_polls.append((addr, mask))
            # MASKPOLL runs in a distinct helper at PC 0x2b4c.
    rev = case.get("revision")
    completed = case.get("completed_tables")
    parked, commit = case.get("parked"), case.get("commit")
    stage, reason = case.get("stage"), case.get("reason")
    if name.startswith("normal-"):
        if writes != expected_writes:
            errors.append(f"table writes differ: expected {len(expected_writes)}, observed {len(writes)}")
        if (stage, reason, completed, parked, commit) != (3, 4, 5, True, PARKED):
            errors.append("normal terminal metadata mismatch")
        if actual_table_actions != expected_actions:
            errors.append(f"table read/write action trace differs: expected {len(expected_actions)}, observed {len(actual_table_actions)}")
        for (addr, mask), (seen_addr, seen_value) in zip(expected_polls, polls[-len(expected_polls):] if expected_polls else []):
            if addr != seen_addr or (seen_value & mask) == 0:
                errors.append(f"MASKPOLL not satisfied: {hex(addr)} mask {hex(mask)} observed {hex(seen_value)}")
    elif name in ("loss-early", "loss-middle", "loss-late", "loss-during-mio", "loss-during-clock", "loss-during-final"):
        target = {"loss-early": (1, 0), "loss-middle": (2, 2), "loss-late": (3, 4),
                  "loss-during-mio": (2, 2), "loss-during-clock": (3, 4), "loss-during-final": (3, 5)}[name]
        expected_reason = 4 if name == "loss-during-final" else 1
        if (stage, reason, completed) != (target[0], expected_reason, target[1]):
            errors.append("license-loss stage/reason/table-prefix mismatch")
        if not parked or commit != PARKED:
            errors.append("loss case not target-committed park")
        accepted = case.get("accepted")
        expected_accepted = {"loss-early": [], "loss-middle": [1], "loss-late": [1, 2],
                             "loss-during-mio": [1], "loss-during-clock": [1, 2], "loss-during-final": [1, 2, 3]}[name]
        if accepted != expected_accepted:
            errors.append(f"wrong license acceptance sequence: {accepted}")
        if name == "loss-during-final" and (reason != 4 or completed != 5):
            errors.append("final-window scenario did not finish in the defined refusal outcome")
        if len(writes) > len(expected_writes):
            errors.append("table write trace exceeds expected sequence")
        elif writes != expected_writes[:len(writes)]:
            errors.append("table write trace is not a valid expected prefix")
    elif name in ("pll-stall", "ddr-stall"):
        address = 0xF800010C if name == "pll-stall" else 0xF8006054
        if reason != 7 or not parked or commit != PARKED:
            errors.append("poll-stall terminal metadata mismatch")
        selected = [(a, v) for a, v in polls if a == address]
        mask = 1 if name == "pll-stall" else 7
        if len(selected) != 65 or any((v & mask) != 0 for _, v in selected):
            errors.append("poll stall must show first read + 64 not-ready rereads")
    elif name.startswith("no-return-"):
        if parked or commit != 0:
            errors.append("nonreturning transaction cannot count as target park")
        if case.get("reason") != 0:
            errors.append("nonreturning transaction must remain without target reason")
    elif name in ("high-then-low", "sticky-high"):
        if reason != 8 or not parked or commit != PARKED:
            errors.append("PCFG_DONE hazardous status should terminate with error 8")
        status_reads = [(pc, val) for pc, op, addr, val in events if op == "R" and addr == 0xF800700C]
        if not status_reads or (status_reads[0][1] & 4) == 0:
            errors.append("first PCFG_DONE sample was not high")
        post = [pc for pc, op, addr, _ in events if pc in (0xE7AC, 0xE7B0, 0xE7B4)]
        if post:
            errors.append("post_config became reachable after hazardous PCFG_DONE sample")
    elif name in ("bad-address", "bad-length", "bad-opcode", "bad-revision", "bad-token", "status-data-abort", "unknown-status"):
        expected = {
            "bad-address": (0, 6, 0), "bad-length": (0, 6, 0), "bad-opcode": (0, 6, 0),
            "bad-revision": (0, 9, 0), "bad-token": (2, 2, 2),
            "status-data-abort": (3, 3, 5), "unknown-status": (3, 0, 5),
        }[name]
        if (stage, reason, completed) != expected:
            errors.append("negative-case stage/reason/completed-table mismatch")
        if name == "unknown-status":
            if parked or commit != 0:
                errors.append("unknown status must not publish a commit")
        elif not parked or commit != PARKED:
            errors.append("negative case lacks target-side refusal commit")
        if name.startswith("bad-") and not events:
            if case.get("lock_state") != "locked":
                errors.append("preflight rejection did not retain modeled locked state")
    if name.startswith("normal-") and rev not in (1, 2, 3):
        errors.append("invalid silicon revision")
    if case.get("stop_pc") == 0 and events:
        errors.append("nonempty trace has zero stop PC")
    return errors


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("evidence_dir", type=Path)
    args = ap.parse_args()
    folder = args.evidence_dir.resolve()
    output = folder / "trace-check.json"
    report = {"criteria": "guard_criteria.md G4", "scope": "offline saved-trace review; no DUT execution", "cases": {}, "aggregate": "FAIL"}
    try:
        path = folder / "scenarios.json"
        raw = path.read_bytes()
        doc = json.loads(raw)
        if sha(raw) != TRACE_SHA:
            raise ValueError("trace-03/05 evidence SHA-256 mismatch")
        expected = load_expected()
        report["input"] = {"path": str(path), "sha256": sha(raw), "xsa_sha256": sha(XSA.read_bytes()),
            "frozen_original_elf_sha256": ORIG_ELF, "model_only": doc.get("model_only"),
            "board_tested": doc.get("board_tested"), "unicorn_version": doc.get("unicorn")}
        if doc.get("board_tested") is not False or doc.get("model_only") is not True:
            raise ValueError("trace must explicitly identify itself as model-only and not board-tested")
        if doc.get("original") != ORIG_ELF:
            raise ValueError("trace provenance does not match frozen original FSBL ELF")
        regs = {int(k): int(v) for k, v in doc.get("initial_registers", {}).items()}
        expected_regs = {0xF800010C: 63, 0xF8000B74: 8192, 0xF8006054: 1}
        if any(regs.get(addr, 0) != value for addr, value in expected_regs.items()):
            raise ValueError("initial PS register model mismatch")
        cases = doc.get("cases", {})
        required = [f"normal-{r}" for r in (1, 2, 3)] + ["bad-address", "bad-length", "bad-opcode", "bad-revision", "bad-token", "status-data-abort", "unknown-status", "loss-early", "loss-middle", "loss-late", "loss-during-mio", "loss-during-clock", "loss-during-final", "pll-stall", "ddr-stall", "no-return-mio", "no-return-ddr", "high-then-low", "sticky-high"]
        for name in required:
            case = cases.get(name)
            if not isinstance(case, dict):
                report["cases"][name] = {"verdict": "FAIL", "errors": ["required case missing"]}
                continue
            rev = case.get("revision")
            errors = validate_case(name, case, expected.get(rev, []), regs)
            report["cases"][name] = {"verdict": "PASS" if not errors else "FAIL", "errors": errors,
                "revision": rev, "stage": case.get("stage"), "reason": case.get("reason"),
                "parked": case.get("parked"), "commit": case.get("commit"),
                "completed_tables": case.get("completed_tables"), "stop_pc": case.get("stop_pc"),
                "lock_state": case.get("lock_state"), "event_count": len(case.get("events", []))}
        report["aggregate"] = "PASS" if all(c["verdict"] == "PASS" for c in report["cases"].values()) else "FAIL"
    except Exception as exc:
        report["fatal"] = f"{type(exc).__name__}: {exc}"
        report["aggregate"] = "INCOMPLETE"
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"aggregate": report["aggregate"], "output": str(output),
        "case_verdicts": {k: v["verdict"] for k, v in report.get("cases", {}).items()}}, indent=2))
    return 0 if report["aggregate"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
