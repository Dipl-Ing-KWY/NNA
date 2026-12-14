"""Executable expectations for J1 review. No ioctl, device I/O, DMA or MMIO."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import struct

DEFAULT = Path(__file__).resolve().parents[2] / "contracts/mai_v2"
U64 = (1 << 64) - 1


def pair(d, prefix):
    return d[prefix + "_LO"] | (d[prefix + "_HI"] << 32)


def align(value, quantum):
    return (value + quantum - 1) // quantum * quantum


def parse(raw, kind, schema, env):
    """Decode distinct user and privileged wire fixtures with synthetic apertures."""
    user = kind == "user"
    c = schema["constants"]
    if len(raw) != c["USER_BYTES" if user else "DESC_BYTES"]:
        return "LENGTH"
    fields = (schema["user_record"]["words"] if user else
              [r["name"][2:] for r in schema["registers"] if r["name"].startswith("D_")])
    d = dict(zip(fields, struct.unpack("<16I", raw), strict=True))
    if user:
        if d["ABI"] != c["ABI_VERSION"]:
            return "BAD_ABI"
    elif pair(d, "EPOCH") != env["epoch"] or pair(d, "GEN") <= env["previous_generation"]:
        return "STALE_TAG"
    if d["OP"] not in (c["OP_GEMM"], c["OP_GEMV"]) or d["ZA"] > c["MAX_ZA"] or d["FLAGS"]:
        return "BAD_FIELD"
    m, k, n = d["M"], d["K"], d["N"]
    if not all(1 <= d[axis] <= c["MAX_" + axis] for axis in "MKN"):
        return "BAD_SHAPE"
    if d["OP"] == c["OP_GEMV"] and m != 1:
        return "BAD_SHAPE"
    # Check bounds before multiplying. User A/C are compact, B is already bound.
    stride = 1 if user else c["BEAT_BYTES"]
    lengths = [m * align(k, stride), k * align(n, c["PANEL_COLS"]), m * align(n*4, stride)]
    if [d[x+"_BYTES"] for x in "ABC"] != lengths:
        return "LENGTH"
    if user:
        ids = [pair(d, x+"_HANDLE") for x in "ABC"]
        if not all(ids) or ids != env["handles"] or len(set(ids)) != 3:
            return "STALE_HANDLE"
    else:
        starts = [d[x+"_IOVA"] for x in "ABC"]
        if any(lo % c["BASE_ALIGN"] for lo in starts):
            return "ALIGN"
        regions = sorted((lo, lo+align(span,c["REGION_ALIGN"])) for lo,span in zip(starts,lengths))
        if any(hi > 1 << c["ADDR_BITS"] for lo,hi in regions):
            return "RANGE"
        if any(left[1] > right[0] for left,right in zip(regions,regions[1:])):
            return "OVERLAP"
    return "OK"


@dataclass
class Owner:
    """One software slot. The fence event explicitly assumes independent external proof."""
    epoch: int
    generation: int
    state: str = "IDLE"
    bound: bool = True
    in_cache: bool = False
    published: int = 0
    denied: int = 0
    quarantined: bool = False
    fenced: bool = False
    reused: int = 0
    joined: bool = False
    synced: bool = False
    closed: int = 0
    token: tuple = ()
    first_error: str = ""

    def isolate(self, why):
        self.first_error = self.first_error or why
        self.state = "QUARANTINED"
        self.quarantined = True
        self.bound = self.in_cache = False

    def event(self, event):
        if event == "late":
            # Callback carrying an older tuple, not proof about the current level.
            self.denied += 1
            return
        if self.quarantined:
            if event == "fence":
                self.fenced = True
            elif event == "recover" and self.fenced and self.epoch < U64:
                self.epoch += 1
                self.state = "IDLE"
                self.quarantined = self.fenced = False
                self.token = ()
            else:
                self.denied += 1
            return
        if event in ("timeout", "reset", "err0", "err2", "errw", "cache_error",
                     "wrong_ack", "stale_terminal"):
            self.isolate(event)
        elif event == "submit":
            if self.state != "IDLE" or not self.bound or self.generation == U64:
                self.denied += 1
                return
            self.generation += 1
            self.token = self.epoch, self.generation
            self.state = "DEVICE_OWNED"
            self.closed = 0
            self.joined = self.synced = False
            self.in_cache = True
        elif event in ("reuse", "rebind", "busy_rebind", "old_handle"):
            if event == "reuse":
                assert self.state == "IDLE" and self.bound and self.in_cache
                self.reused += 1
            elif event == "old_handle" or self.state != "IDLE":
                self.denied += 1
            else:
                assert event == "rebind"
                self.bound, self.in_cache = True, False
        elif event in ("stall2", "stallc"):
            assert self.state == "DEVICE_OWNED"
        elif event in ("rd0", "rd2", "wr", "core"):
            assert self.state == "DEVICE_OWNED"
            bit = {"core":1, "rd0":2, "rd2":4, "wr":8}[event]
            assert not self.closed & bit
            self.closed |= bit
        elif event == "terminal":
            assert self.state == "DEVICE_OWNED"
            # rd0/rd2/wr symbolize certified closure, NOT a single status or IDLE.
            if self.closed != 15 or self.token != (self.epoch,self.generation):
                self.isolate("incomplete terminal")
            else:
                self.state = "IRQ_DRAIN"
        elif event == "ack" and self.state == "IRQ_DRAIN" and self.token:
            self.token = ()
        elif event == "join" and self.state == "IRQ_DRAIN" and not self.token:
            self.joined = True
            self.state = "CPU_SYNC"
        elif event == "sync" and self.state == "CPU_SYNC" and self.joined:
            self.synced = True
        elif event == "publish" and self.state == "CPU_SYNC" and self.synced and self.joined:
            self.published += 1
            self.state = "UNREAD"
        elif event == "consume" and self.state == "UNREAD":
            self.state = "IDLE"
        elif event in ("ack", "join", "sync", "publish", "consume"):
            self.isolate("misordered " + event)
        else:
            raise ValueError(f"unrecognized event: {event}")


def check_traces(proto):
    results = {}
    for case in proto["traces"]:
        owner = Owner(proto["epoch"], proto["previous_generation"])
        for event in case["events"]:
            prior = vars(owner).copy()
            owner.event(event)
            if event.startswith("stall"):
                assert vars(owner) == prior
            if event in ("late", "old_handle", "busy_rebind") or (
                    event == "submit" and prior["state"] != "IDLE"):
                prior["denied"] += 1
                assert vars(owner) == prior
            if prior["quarantined"] and event != "recover":
                assert owner.quarantined and owner.published == prior["published"]
            assert owner.generation >= prior["generation"]
        assert owner.state == case["end"] and owner.published == case["published"], case["id"]
        assert owner.reused == case["events"].count("reuse")
        if owner.quarantined:
            assert owner.first_error and not owner.bound and not owner.in_cache
        results[case["id"]] = dict(state=owner.state, published=owner.published,
            generation=owner.generation, epoch=owner.epoch, denied=owner.denied,
            first_error=owner.first_error)
    return results

def shadow_checks(schema, env, valid):
    """Directed, conceptual state checks only. They do not model bus cycles."""
    c = schema["constants"]
    full = list(struct.unpack("<16I", valid))
    fresh = {}
    fired = []

    def commit(epoch, floor):
        bank = fresh.copy()
        fresh.clear()
        if len(bank) != len(full):
            return "PARTIAL"
        raw = struct.pack("<16I", *(bank[i] for i in range(len(full))))
        result = parse(raw, "descriptor", schema, dict(epoch=epoch, previous_generation=floor))
        if result == "OK":
            fired.append(raw)
        return result

    epoch, floor = env["epoch"], env["previous_generation"]
    for missing in range(len(full)):
        fresh.update((i,v) for i,v in enumerate(full) if i != missing)
        assert commit(epoch, floor) == "PARTIAL"
        fresh[missing] = full[missing]
        assert commit(epoch, floor) == "PARTIAL" and not fired
    fresh.update(enumerate(full))
    assert commit(epoch+1, floor) == "STALE_TAG"
    fresh.update(enumerate(full))
    assert commit(epoch, floor) == "OK" and fired == [valid]
    fresh.update(enumerate(full))
    assert commit(epoch, floor+1) == "STALE_TAG" and fired == [valid]
    owner = Owner(epoch, U64)
    owner.event("submit")
    assert owner.denied == 1 and owner.state == "IDLE" and owner.generation == U64
    for missing in ("rd0", "rd2", "wr", "core"):
        owner = Owner(epoch, floor)
        for e in ("submit", "rd0", "rd2", "core", "wr", "terminal"):
            if e != missing:
                owner.event(e)
        assert owner.quarantined and owner.published == 0
    assert c["SUCCESS_MASK"] == sum(c[k] for k in c if k.startswith("PROOF_"))
    return {"missing_words":len(full), "stale_epoch":True, "replay":True,
            "carry_32":True, "exhausted":True, "missing_closures":4}


def main():
    if not __debug__:
        raise SystemExit("Enable assertions")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--bundle", type=Path, default=DEFAULT)
    args = cli.parse_args()
    base = args.bundle
    raw = (base / "schema.json").read_bytes()
    s = json.loads(raw)
    p = json.loads((base / "golden/protocol.json").read_bytes())
    digest = hashlib.sha256(raw).hexdigest()
    assert p["schema_sha256"] == digest and p["traces"] == s["traces"]
    controls = {}
    for case in p["controls"]:
        name = case["id"]
        assert name.isidentifier() and name not in controls
        assert case["kind"] in ("user", "descriptor")
        path = f"golden/controls/{name}.bin"
        assert case["path"] == path
        rc = parse((base / path).read_bytes(), case["kind"], s, p)
        assert rc == case["expected"] and "ERR_"+rc in s["constants"], (name,rc)
        controls[name] = rc
    checks = shadow_checks(s, p, (base / "golden/controls/descriptor_valid.bin").read_bytes())
    print(json.dumps(dict(candidate_model_only=True, schema_sha256=digest, records=controls,
                          shadows=checks, traces=check_traces(p)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
