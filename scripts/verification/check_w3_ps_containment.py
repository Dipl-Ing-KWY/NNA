#!/usr/bin/env python3
"""C6 evidence checker. Standard library only, no simulator or board API."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT/"build/w3-ps-contain"
SPEC = "91cd8be30cb1333bf5a3f271233a4befb9fee429e8558b3cc68cec019be70267"
IMAGE = "830995c0872ee666cde2ba8f9d44325b5e7c4c3408dc8052f74a186a6b6c0739"
PIN = "c0c5c544ee9ece9b72962caf604e8e6f8b3a40b7b2d22e5e5f0c14494299d18f"
TABLE = "b58ffe1c8ef58bc44952695c9d6672e4a1108d0ecc29e60c946b8ebababcabfa"
PAYLOAD = "b08b8605c772595e23cae30e6c11503b36ac9005cf37d7f29a9090efbae3ea10"
PS = [(0xf800025c, 0), (0xf8000170, 0x300600), (0xf8000108, 0x36008),
      (0xf800010c, 63), (0xf8000178, 0), (0xf8000244, 34), (0xf8006054, 1),
      (0xf8000910, 24), (0xf800000c, 1), (0xf8f02100, 0), (0xf8005000, 448),
      (0xf8f00628, 0), (0xf8007014, 0x40000000), (0xf8003000, 0), (0xf8003d00, 0),
      (0xf8003e00, 112), *((0xf8003100+8*i, 0) for i in range(8)), (0xf8f00000, 3),
      (0xf8f00004, 0x511), (0xf8000240, 15), (0xf8000900, 0), (0xf800700c, 0)]
CONTROL = [[0xf8000008, 0xdf0d], [0xf8000244, 2], [0xf8000244, 34], [0xf8000004, 0x767b]]
NO_FETCH = set("precheck-failed before-fetch ref-stop no-ack broken-block broken-cores broken-masters late-ack drop drain-gap old-sensors".split())
PENDING = set("""busy-master unknown-status status-vector mio-pending ddr-pending lock-pending rst2-pending
rst22-pending relock-pending partial-write first-read-pending second-read-pending observer-first observer-last
publication other-master post-action-pending""".split())
NO_ACK = PENDING | set("no-ack broken-block broken-cores broken-masters late-ack complete-no-ack old-feedback old-sensors".split())
UNKNOWN = NO_ACK | set("ref-stop freeze-after-ack host-tail-complete drop lost-drain".split())
DONE = set("normal-1 normal-2 normal-3 freeze-after-ack host-tail-complete complete-no-ack post-action-pending old-feedback lost-drain".split())


def need(ok, what):
    if not ok:
        raise ValueError(what)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def criteria():
    cases = {}

    def add(stage, reason, names, first=0):
        for name in names.split():
            need(name not in cases, name)
            cases[name] = (stage, reason, first)

    add(0, 1, "precheck-failed")
    add(1, 0, "ref-stop")
    add(1, 2, "reset-first")
    add(1, 4, "before-fetch vector-gap report-init unknown-status mio-pending ddr-pending stale-event stale-vector")
    add(1, 4, "drain-gap old-sensors no-ack broken-block broken-cores broken-masters late-ack drop")
    add(1, 4, "stale-ocm", 0x10007)  # pre-existing, not a current fault publication
    add(1, 4, "status-vector", 0x10084)
    add(3, 2, "cpu-reset")
    add(3, 4, "lock-pending rst2-pending rst22-pending relock-pending")
    add(4, 4, "tail-stuck")
    add(5, 2, "mid-load-pl-pulse")
    add(5, 3, "host-live-cpu")
    add(5, 4, "partial-write first-read-pending")
    add(6, 4, "second-read-pending handoff-stop ddr-vector-gap observer-first observer-last publication")
    add(6, 4, "late-mask late-corrupt other-master observer-reject")
    add(6, 0, " ".join(sorted(DONE)))
    for i in range(1, 7):
        add(i, 3, f"host-{i}")
        add(i, 4, f"cpu-{i}")
    for error, names in {
            0x10005: "missing-premise", 0x10006: "wrong-boot cpu1-unexpected", 0x10007: "sticky-high high-then-low",
            0x1000a: "busy-master", 0x1000d: "wrong-revision", 0x1000e: "pll-stall ddr-stall",
            0x20007: "second-gate-high", 0x20011: "prior-tag", 0x30013: "reset2-ineffective",
            0x30014: "reset22-ineffective", 0x30006: "relock-ineffective", 0x4000b: "unclean-scu",
            0x50017: "dirty-ddr stale-report-flag", 0x50010: "first-corrupt", 0x60010: "second-pass-corrupt"}.items():
        add(error >> 16, 7, names, error)
    add(2, 7, "lost-gate-ack", 0x10003)
    add(2, 7, "wrong-ack", 0x10002)
    return cases


def table_oracle(tables, name, rev):
    memory = dict(PS)
    memory.update({0xf8000244: 0, 0xf8000108: 8, 0xf8000170: 0, 0xf8000b74: 8192,
                   0xf8007000: 1 << 30, 0xf8007080: (rev-1) << 28})
    if name == "pll-stall":
        memory[0xf800010c] = 0
    if name == "ddr-stall":
        memory[0xf8006054] = 0
    ops = []
    for group in ("mio", "pll", "clock", "ddr", "peripherals"):
        for cmd in tables[f"ps7_{group}_init_data_{rev}_0"]["commands"]:
            op = cmd[0]
            if op == "EXIT":
                break
            pa, mask = cmd[1:3]
            val = memory.get(pa, 0)
            if (name, pa) in {("mio-pending", 0xf8000b40), ("ddr-pending", 0xf8006054)}:
                return ops
            if op == "MASKPOLL":
                ops.extend([["R", pa, val]] * (1 if val & mask else 65))
                if not val & mask:
                    return ops
                continue
            if op == "MASKWRITE":
                ops.append(["R", pa, val])
                val = (val & ~mask) | (cmd[3] & mask)
            else:
                need(op == "WRITE", op)
                val = mask
            memory[pa] = val
            if pa in (0xf8000004, 0xf8000008):
                memory[0xf800000c] = int(pa == 0xf8000004)
            ops.append(["W", pa, val])
    return ops


def check_trace(v, name, stage, reason):
    ref = v["ref"]
    t = ref["trace"]
    need(ref["outputs"] == "cycle release_cpu isolate_req ack_toggle stage reason complete contained unknown", "columns")
    need(ref["inputs"] == "clock por_n arm epoch precheck_ok host_toggle req_toggle event_epoch event_code cpu_ok_async safe_ack_async", "inputs")
    o = ref["final"]
    need([o[k] for k in ref["outputs"].split()] == t[-1][1], "snapshot")
    need(o["stage"] == stage and o["reason"] == reason and o["complete"] == (name in DONE), "decision")
    need(v["reference_lost"] == any(not x[0] for x, _ in t) == (name in {"ref-stop", "freeze-after-ack"}), "timebase")
    need(v["terminal_host_record_lost"] == (name == "host-tail-complete"), "host log")
    req = next((i for i, (_, y) in enumerate(t) if y[2]), None)
    held = next((i for i, (_, y) in enumerate(t) if y[7]), None)
    need(ref["action_at"] == req and ref["confirmed_at"] == held, "action history")
    accepted, sent, last_heart, started = [], [], 8, 8
    for i, (x, y) in enumerate(t):
        need(len(x) == 11 and len(y) == 9 and y[0] == i and x[1:4] == [int(i > 0), int(i == 8), 91], "session")
        need(y[1] == (i >= 8 and (req is None or i < req)) and y[2] == (req is not None and i >= req), "permit")
        if not x[0]:
            need(y[1:] == t[i-1][1][1:] and name in UNKNOWN and not x[10], "frozen clock")
        if i and x[6] != t[i-1][0][6]:
            need(x[7] == 91 and i >= 10 and t[i-1][0][7:9] == x[7:9] and
                 all(z[0][7:9] == x[7:9] for z in t[i:i+3]), "bundled data")
            sent.append([i, x[8]])
        if i > 8 and i <= (req or len(t)):
            if y[3] != t[i-1][1][3]:
                need(sent and sent[-1][0]+2 == i and y[3] == x[6], "CDC request")
                accepted.append([i, x[8]])
            if i < (req or len(t)) and y[4] != t[i-1][1][4]:
                need(accepted and accepted[-1] == [i, y[4]-1] and y[4] == t[i-1][1][4]+1, "stage jump")
                started = i
            if i > 10 and t[i-2][0][5] != t[i-3][0][5] and i < (req or len(t)):
                last_heart = i
        if req is not None and i >= req:
            need(y[4:7] == [stage, reason, int(name in DONE)], "first cause changed")
        if x[0] and y[7]:
            need(req is not None and i >= req+5 and not y[8] and t[i-3][0][10], "unconfirmed hold")
        if y[8]:
            need(not y[7] and all(s[1][8] for s in t[i:]), "unknown recovered")
    seq = list(range(1, stage)) + ([15] if reason == 7 else [])
    need([e[-1] for e in v["events"]] == seq and all(e[2] == 91 for e in v["events"]), "target events")
    sent_expected = [[e[0]+2, e[3]] for e in v["events"]]
    if name in DONE:
        sent_expected.append([v["cpu"]["witness_start"]+2, 6])
        need(v["cpu"]["witness_accepted"] == req, "terminal ack")
    need(sent == sent_expected and accepted == [[i+2, code] for i, code in sent], "detached event")
    if name == "ref-stop":
        need(req is held is None and not ref["feedback"] and o["release_cpu"] and not o["unknown"], "frozen output")
        return
    need(req is not None and 8 <= req < 328 and not o["release_cpu"], "timeout")
    if reason == 4:
        need(req-started == 64, "stage deadline")
    if reason == 3:
        need(req-last_heart == 24, "heartbeat deadline")
    need(len(ref["feedback"]) == 25, "missing feedback")
    sensors = ref["sensor_trace"]
    need(len(sensors) == len(t) and all(z[-2] == x[0][10] for z, x in zip(sensors, t)), "feedback linkage")
    need(all(not z[-1] for z in sensors[:req+1]), "early high")
    need(sensors[req][1:5] == [int(name == "old-sensors")]*4, "prior feedback")
    previous, revoked, count = 0, name == "old-sensors", 0
    for d, row in enumerate(ref["feedback"], 1):
        age, link, block, cores, masters, empty, epoch, ack, registered = row
        need(row[1:] == sensors[req+d] and age == d and ack == link*previous, "actuator linkage")
        drain = int(d >= 4 and name not in PENDING and (name, d) not in {("lost-drain", 11), ("drain-gap", 5)})
        need([block, cores, masters, empty, epoch] == [int(d >= 1 and name != "broken-block"),
             int(d >= 2 and name != "broken-cores"), int(d >= 3 and name != "broken-masters"),
             drain, 90 if name == "old-feedback" else 91], "actuator inputs")
        need(link == int(name not in {"no-ack", "complete-no-ack"} and not
                         (name == "late-ack" and d < 18 or name == "drop" and d >= 11)), "feedback link")
        valid = all((block, cores, masters, empty)) and epoch == 91
        revoked |= epoch != 91 or bool(previous and not valid)
        count = count+1 if valid else 0
        need(registered == int(count >= 3 and not revoked), "incorrect feedback qualification")
        previous = registered
    if name in NO_ACK:
        need(held is None and not o["contained"] and o["unknown"] == 1 and t[req+16][1][8] and
             not t[req+15][1][8], "unearned confirmation")
    elif name in {"drop", "lost-drain"}:
        loss = req+(14 if name == "drop" else 15)
        need(held == req+10 and t[loss][1][8] and not t[loss-1][1][8] and not o["contained"] and o["unknown"], "lost confirmation")
    else:
        need(held == req+(12 if name == "drain-gap" else 10) and o["contained"] and not o["unknown"], "ack latency")


def one(v, name, exp, tables, payload):
    stage, reason, first = exp
    c = v["cpu"]
    state = v["state"]
    want = "UNKNOWN" if name in UNKNOWN else ("MODEL_SIX_HELD" if name in DONE else "MODEL_FAULT_HELD")
    need(v["name"] == name and not v["physical_isolation_proven"] and v["result"] == want, "disposition")
    need(bool(v["unresolved"]) == (name in PENDING) and len(v["unresolved"]) <= 1, "pending")
    need(c["entry"] == int(name not in NO_FETCH) and
         c["first_pc"] == (None if name in NO_FETCH else 0x20000), "execution before grant")
    need(state[3] == first, "first fault")
    check_trace(v, name, stage, reason)
    if name in {"stale-ocm", "stale-vector"}:
        need(not v["state_writes"] and not v["events"], "accepted stale report")
    if name == "stale-vector":
        need(state == [0x57334331, 91, 5]+[0]*9, "clobbered prior generation")
    if name in {"stale-vector", "status-vector"}:
        need(c["direct_vector"] and c["direct_vector_first"] == first and v["pc"] == 0x20104, "vector body")
    if reason == 7:
        need([z[3] for z in v["state_writes"] if z[2] == 12] == [first], "overwritten cause")
    if name in {"pll-stall", "ddr-stall"}:
        need(state[5] == 65, "poll limit")
    if name == "high-then-low":
        need(c["cleared_at"] and state[10] == 4, "lost status")
    rev = {"normal-1": 1, "normal-2": 2, "wrong-revision": 4}.get(name, 3)
    need(c["revision"] == rev, "silicon")
    has_tables = stage > 1 or name in {"mio-pending", "ddr-pending", "pll-stall", "ddr-stall"}
    ops = table_oracle(tables, name, rev) if has_tables else []
    need(v["table_events"] == ops, "initialization trace")
    count = {"lock-pending": 1, "rst2-pending": 1, "rst22-pending": 2, "relock-pending": 3,
             "reset2-ineffective": 2, "reset22-ineffective": 3, "relock-ineffective": 4}.get(name, 4 if stage >= 4 else 0)
    expected_writes = [[1, pa, val] for way, pa, val in ops if way == "W"]
    expected_writes += [[3]+r for r in CONTROL[:count]]
    need([[s, pa, val] for s, pc, pa, val in v["control_writes"]] == expected_writes, "SLCR or device write")
    if name in {"rst2-pending", "rst22-pending", "relock-pending"}:
        row, = v["unresolved"]
        need(row[0] == "W" and [row[1], row[3]] == CONTROL[count], "missing in-flight write")
    if name in {"busy-master", "other-master"}:
        pa = 0xf8003138 if name == "busy-master" else 0xf8003100
        need(v["unresolved"] == [["PL330-active", pa, 1]], "master not drained")
    if name == "mid-load-pl-pulse":
        k = v["ref"]["action_at"]
        need([x[0][4] for x in v["ref"]["trace"][k-1:k+2]] == [1, 0, 1], "transient veto")
    if name in {"host-live-cpu", "host-tail-complete"}:
        k = c["host_cut"]
        need(len({x[0][5] for x in v["ref"]["trace"][k:]}) == 1, "heartbeat continued")
    n = {"host-6": 27, "cpu-6": 27, "second-read-pending": 27, "second-pass-corrupt": 28,
         "host-live-cpu": 25, "mid-load-pl-pulse": 4}.get(name, 54 if stage == 6 else 0)
    expected_blocks = [[gate, i, *row] for gate in (5, 6) for i, row in enumerate(payload["ddr_blocks"], 1)]
    need(v["blocks"] == expected_blocks[:n] and len(v["blocks"]) == n, "DDR verification order")
    observes = n == 54 and name != "handoff-stop"
    need(c["observer"] == observes and c["payload_complete"] == (n == 54), "handoff")
    if observes:
        need(c["cpsr_at_ddr"] == 0x400001df and c["ocm_vbar"] == 0x20000, "entry state")
    if name == "observer-reject":
        need(v["pc"] == 0x8000134 and not v["report_writes"], "unexpected early stop")
    ns = {"observer-first": 0, "observer-last": 28, "ddr-vector-gap": 0, "observer-reject": 0}.get(name, 29 if observes else 0)
    need([(pa, val) for pc, pa, val in v["samples"]] == PS[:ns], "observer samples")
    need(c["witness_satisfied"] == (name in DONE), "false witness")
    if name in DONE or name in {"other-master", "late-mask", "late-corrupt"}:
        need(c["stop"] == 8 and v["pc"] == 0x80000cc and c["vbar"] == 0x8000000, "terminal stop")
        need(v["report_writes"][-1][1:] == [0x8200004, 4, 2], "publication order")
        buf = bytearray(464)
        for pc, pa, size, val in v["report_writes"]:
            need(size == 4 and 0x8200000 <= pa <= 0x82001cc and pa % 4 == 0, "report bounds")
            struct.pack_into("<I", buf, pa-0x8200000, val)
        need(hashlib.sha256(buf).hexdigest() == PIN, "guest report writes")
        if name == "late-corrupt":
            buf[96] ^= 1
        need(c["report_hex"] == buf.hex() and c["report_sha256"] == hashlib.sha256(buf).hexdigest(), "final report")
        failed = {"other-master": ["isolated"], "late-mask": ["mask"], "late-corrupt": ["report"]}.get(name, [])
        need([key for key, ok in c["witness"].items() if not ok] == failed, "terminal refusal")
        need(state[:10] == [0x57334331, 91, 6, 0, 5, 1, 27, 27, 204608, [154, 156, 155][rev-1]], "full run")
        need((v["cpu_cpsr"] & 0x1c0 == 0x1c0) == (name != "late-mask"), "terminal mask")
        for gate in range(1, 7):
            rows = {r[2]:r[3] for r in v["control_reads"] if r[0] == gate}
            need(all(rows[pa] == val for pa, val in PS if pa != 0xf8000244), "missing PS boundary")
            need(rows[0xf8000244] == (0 if gate < 3 else 34), "missing reset boundary")
    return dict(result=want, stage=stage, reason=reason, first=first, pending=v["unresolved"],
                table_ops=len(ops), blocks=n, samples=ns, request=v["ref"]["action_at"],
                confirmed=v["ref"]["confirmed_at"], complete=v["ref"]["final"]["complete"])


def verify(boot, run):
    cases = criteria()
    manifest = read(run/"manifest.json")
    need(set(manifest["cases"]) == cases.keys() and len(cases) == 83, "case inventory")
    need({f.stem for f in (run/"cases").glob("*.json")} == cases.keys(), "raw inventory")
    need(manifest["boot"] == digest(boot/"build.json") and manifest["model"] == IMAGE and
         manifest["rtl"] == digest(run/"rtl-build.json") and not manifest["deployable"] and
         manifest["board"] == "NOT_RUN" and manifest["vvp_rc"] == 0, "missing run binding")
    b = read(boot/"build.json")
    need(b["contract"] == SPEC and b["image"] == IMAGE and b["entry"] == 0x20000 and not b["deployable"], "inputs")
    tb = boot/"audit/ps7-tables.json"
    payload = boot/"payload.json"
    need(digest(tb) == TABLE and digest(payload) == PAYLOAD, "oracle inputs")
    t, p = read(tb), read(payload)
    results, coverage = {}, Counter()
    for name in sorted(cases):
        f = run/"cases"/(name+".json")
        need(digest(f) == manifest["cases"][name], name+" hash")
        try:
            row = one(read(f), name, cases[name], t, p)
        except Exception as e:
            raise ValueError(f"{name}: {e}") from e
        results[name] = row
        coverage[row["result"]] += 1
    # Mutations bypass the digest gate deliberately to exercise the semantic checks.
    mutations = {
        "wrong-stage": ("normal-3", lambda v: v["events"][2].__setitem__(3, 5)),
        "torn-report": ("normal-3", lambda v: v["cpu"].update(report_hex="00"*464)),
        "stale-ocm": ("stale-vector", lambda v: v["state"].__setitem__(3, 0x50084)),
        "premature-ack": ("normal-1", lambda v: v["ref"]["feedback"][0].__setitem__(7, 1)),
        "fake-complete": ("complete-no-ack", lambda v: v.update(result="MODEL_SIX_HELD")),
        "master-erased": ("other-master", lambda v: v.update(unresolved=[])),
        "duplicate-block": ("normal-2", lambda v: v["blocks"].__setitem__(39, v["blocks"][38])),
        "table-bit": ("normal-3", lambda v: v["table_events"][3].__setitem__(2, -1)),
        "missing-write": ("normal-3", lambda v: v["control_writes"].pop()),
        "lost-ack-recovered": ("drop", lambda v: v["ref"]["trace"][-2][1].__setitem__(8, 0)),
        "clock-ignored": ("freeze-after-ack", lambda v: v.update(reference_lost=False)),
    }
    rejected = {}
    for key, (name, mutate) in mutations.items():
        v = read(run/"cases"/(name+".json"))
        mutate(v)
        try:
            one(v, name, cases[name], t, p)
        except ValueError as exc:
            rejected[key] = str(exc)
    need(rejected.keys() == mutations.keys(), "false acceptance")
    return dict(cases=results, counts=dict(coverage), rejected=rejected, board="NOT_RUN", release="HOLD",
                digest=digest(run/"manifest.json"), deployable=False, expected_results=len(cases))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: check_w3_ps_containment.py BUILD RUN")
    b, r = (Path(f).resolve() for f in sys.argv[1:])
    need(b.parent == r.parent == WORK.resolve(), "offline workspace")
    report = verify(b, r)
    with (r/"checks.json").open("x", encoding="utf-8", newline="\n") as out:
        json.dump(report, out, sort_keys=True, indent=2)
        out.write("\n")
    print("C6_EXPECTATIONS_MET", report["counts"], "rejected_mutations", len(report["rejected"]))
