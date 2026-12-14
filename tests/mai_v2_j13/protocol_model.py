"""Offline J1.3 trace checker. Proof events are assumptions, not hardware observations."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from mai_v2.protocol_model import parse, shadow_checks

MAX = (1 << 64) - 1
CLOSURES = {"core", "rd0", "rd2", "wr"}
FAULTS = {"reset", "timeout", "tie", "err0", "err2", "errw", "cache_error",
          "wrong_ack", "stale_terminal", "lost_lease", "unknown_record"}


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Key:
    lease: int
    instance: int
    epoch: int
    generation: int
    c_handle: int


class Slot:
    """One physical result. No logical shape, caller model or reduction state."""

    def __init__(self, env):
        self.epoch = env["epoch"]
        self.floor = env["previous_generation"]
        self.state = "IDLE"
        self.key = None
        self.last = None
        self.records = {}
        self.closures = set()
        self.issued = self.ready = self.consumed = self.discarded = 0
        self.denied = self.reused = self.acks = self.samples = 0
        self.synced = self.masked = self.fenced = self.cached = False
        self.bound = True
        self.first_error = ""
        self.admission = "NEVER_ACCEPTED"
        self.irq_owner = None
        self.copy_key = None
        self.confirmed = None
        self.deadline_armed = False
        self.lease_open = True
        self.reader = False
        self.unresolved = False

    def deny(self):
        self.denied += 1
        return False

    def isolate(self, event):
        self.first_error = self.first_error or event
        self.state = "QUARANTINED"
        self.bound = self.cached = False
        self.masked = True
        # No return of ownership or new programming on a failure.
        return False

    def submit(self, how):
        if self.state != "IDLE" or self.unresolved or self.reader or not self.bound or self.floor == MAX:
            return self.deny()
        self.issued += 1
        self.floor += 1
        self.key = Key(7, 42, self.epoch, self.floor, (3 << 32) + self.issued)
        check(self.key not in self.records, "C reuse")
        self.records[self.key] = "NOT_READY"
        self.closures.clear()
        self.deadline_armed = True
        self.irq_owner = self.key
        self.masked = False
        self.samples += 1  # re-enable and sample with owner installed
        self.state = "DEVICE_OWNED"
        self.cached = True
        self.synced = False
        self.copy_key = self.confirmed = None
        self.admission = "ACCEPTED" if how == "submit" else "PENDING"
        self.samples += 1  # post-submit sample
        if how == "ambiguous":
            self.admission = "UNKNOWN"
            return self.isolate("ambiguous")
        return True

    def copy(self, key, *, worker=True, complete=True):
        if self.reader or not worker or self.state != "UNREAD" or key != self.key:
            return self.deny()
        if not complete:
            self.copy_key = None
            return False
        self.copy_key = key
        return True

    def release(self, key, *, discard=False, lost=False):
        if self.reader or self.state != "UNREAD" or self.key != key or self.records[key] != "UNREAD":
            return self.deny()
        if not discard and self.copy_key != key:
            return self.deny()
        if discard:
            self.records[key] = "DISCARDED"
            self.discarded += 1
        else:
            self.records[key] = "CONSUMED"
            self.consumed += 1
        self.last = key
        self.key = None
        self.state = "IDLE"
        self.confirmed = None if lost or discard else key
        self.unresolved = lost
        return True

    def query(self, key):
        if not self.lease_open or self.state == "QUARANTINED" or key is None:
            return self.deny()
        if self.records.get(key) == "UNREAD" and self.key == key:
            return "UNREAD"
        if (self.records.get(key) == "CONSUMED" and self.last == key
                and self.copy_key == key and self.state == "IDLE"):
            self.confirmed = key
            self.unresolved = False
            return "CONSUMED"
        return self.deny()

    def event(self, event):
        if not self.lease_open:
            return self.deny()
        if event == "late":
            # A stale callback cannot change the active mask, tag, ACK count or state.
            return self.deny()
        if self.state == "QUARANTINED":
            if event == "fence":
                self.fenced = True
            elif event == "recover" and self.fenced and self.epoch < MAX:
                self.epoch += 1
                self.state = "IDLE"
                self.fenced = self.deadline_armed = self.reader = self.unresolved = False
                self.key = self.last = self.irq_owner = self.copy_key = self.confirmed = None
                self.records.clear()
                self.bound = self.cached = False
            else:
                return self.deny()
            return True
        if event in ("submit", "early_submit", "ambiguous"):
            return self.submit(event)
        if event in ("stall2", "stallc", "wait", "interrupted"):
            check(self.state == "DEVICE_OWNED", event)
            return True
        if event in ("timeout", "tie") and not self.deadline_armed:
            return self.deny()
        if event in FAULTS:
            return self.isolate(event)
        if event == "deadline_after_ready":
            check(self.state == "UNREAD" and not self.deadline_armed, event)
        elif event in ("busy_rebind", "rebind", "old_handle", "reuse"):
            if event == "old_handle" or self.state != "IDLE" or self.unresolved or self.reader:
                return self.deny()
            if event == "reuse":
                check(self.cached and self.bound, "invalid B reuse")
                self.reused += 1
            else:
                # A rebind event includes prior eviction/ownership return and a complete seal.
                self.cached = False
                self.bound = True
        elif event == "close":
            # A normal close cannot release a pinned read. A forced loss of the
            # lease is a separate fault, and retains the backing pages.
            if self.reader or self.unresolved or self.state != "IDLE":
                return self.deny()
            self.bound = self.cached = self.lease_open = False
        elif event == "mask_injected":
            self.masked = True
        elif event == "restore_recheck":
            check(self.masked and self.irq_owner == self.key, "mask ownership")
            self.masked = False
            self.samples += 1
        elif event in ("readback", "uncertain_readback", "rejected_readback"):
            check(self.key and self.admission == "PENDING", "admission readback")
            if event == "uncertain_readback":
                self.admission = "UNKNOWN"
                return self.isolate("unconfirmed submit")
            if event == "rejected_readback":
                check(self.state == "DEVICE_OWNED" and not self.closures, "late rejection")
                self.admission = "NEVER_ACCEPTED"
                self.deadline_armed = False
                self.state = "IDLE"
                self.records[self.key] = "REJECTED"
                self.irq_owner = self.key = None
            else:
                self.admission = "ACCEPTED"
        elif event in ("read_begin", "read_end"):
            check(self.state == "UNREAD" and self.reader == (event == "read_end"), event)
            self.reader = event == "read_begin"
        elif event in CLOSURES:
            check(self.state == "DEVICE_OWNED" and event not in self.closures, event)
            self.closures.add(event)
        elif event == "terminal":
            if self.state != "DEVICE_OWNED" or self.closures != CLOSURES:
                return self.isolate("incomplete terminal")
            self.state = "IRQ_DRAIN"
        elif event == "ack":
            if (self.state != "IRQ_DRAIN" or self.admission != "ACCEPTED"
                    or self.key != self.irq_owner or self.masked):
                return self.isolate("unverified ACK")
            self.masked = True
            self.acks += 1
            self.irq_owner = None
        elif event == "join":
            if self.state != "IRQ_DRAIN" or self.irq_owner is not None or not self.masked:
                return self.isolate("IRQ still active")
            self.state = "CPU_SYNC"
        elif event == "sync":
            if self.state != "CPU_SYNC":
                return self.isolate("invalid CPU sync")
            self.synced = True
        elif event == "tile_ready":
            if not (self.state == "CPU_SYNC" and self.synced and self.deadline_armed
                    and self.key and self.key.generation == self.floor
                    and self.key.epoch == self.epoch and self.records[self.key] == "NOT_READY"):
                return self.isolate("unproven tile")
            self.ready += 1
            self.records[self.key] = "UNREAD"
            self.state = "UNREAD"
            self.deadline_armed = False
        elif event in ("copy", "copy_error", "model_read"):
            return self.copy(self.key, worker=event != "model_read", complete=event != "copy_error")
        elif event in ("foreign_copy", "foreign_consume", "wrong_instance", "wrong_epoch",
                       "wrong_gen", "wrong_handle"):
            field = {"wrong_instance": "instance", "wrong_epoch": "epoch",
                     "wrong_gen": "generation", "wrong_handle": "c_handle"}.get(event, "lease")
            alien = replace(self.key, **{field: getattr(self.key, field) + 1})
            return self.release(alien) if event == "foreign_consume" else self.copy(alien)
        elif event == "old_consume":
            return self.release(self.last)
        elif event in ("consume", "consume_lost", "discard"):
            return self.release(self.key or self.last, discard=event == "discard",
                                lost=event == "consume_lost")
        else:
            raise ValueError(f"unknown physical event {event}")
        return True


def physical(slot, event):
    before = (slot.state, slot.floor, slot.epoch, slot.key, slot.masked, slot.irq_owner, slot.acks,
              slot.ready, slot.consumed, slot.discarded, slot.copy_key, slot.deadline_armed)
    accepted = slot.event(event)
    if event in ("stall2", "stallc", "wait", "interrupted", "late", "deadline_after_ready",
                 "old_handle", "busy_rebind", "model_read", "foreign_copy", "foreign_consume",
                 "wrong_instance", "wrong_gen", "wrong_epoch", "wrong_handle", "old_consume"):
        check(before == (slot.state, slot.floor, slot.epoch, slot.key, slot.masked, slot.irq_owner,
                         slot.acks, slot.ready, slot.consumed, slot.discarded, slot.copy_key,
                         slot.deadline_armed), f"{event}: unexpected side effect")
        if event not in ("stall2", "stallc", "wait", "interrupted", "deadline_after_ready"):
            check(not accepted, event)
    check(slot.floor >= before[1], "generation went backwards")
    check(slot.consumed + slot.discarded <= slot.ready <= slot.acks <= slot.issued, "slot accounting")
    return accepted


def expand(events, count, spec):
    macros = spec["macros"]
    check(macros["normal"] == ["submit", "drain", "finish"], "normal macro")
    for event in events:
        if event in ("all", "all_but_last"):
            yield from expand(["normal"] * (count - (event == "all_but_last")), count, spec)
        elif event in macros:
            check(event in {"drain", "finish", "normal"}, "unknown macro")
            if event != "normal":
                check(not set(macros[event]).intersection(set(macros) | {"all", "all_but_last"}),
                      "recursive macro")
            yield from expand(macros[event], count, spec)
        else:
            yield event


class Sequence:
    """Trusted worker's private test oracle. Operates on real packed Golden tile bytes."""

    def __init__(self, base, env, case, request):
        self.base, self.case, self.tiles = base, case, case["tiles"]
        self.slot = Slot(env)
        self.ops = request["ops"]
        self.case_id = case["id"]
        self.request_id = request["id"]
        self.published = self.reissues = self.rejected = self.too_late = 0
        self.end = None
        self.copied = None
        self.receipt_pending = False
        self.tickets = {}
        self.merged = set()
        self.candidate = None
        self.exposed = None
        self.max_partial = 0
        size = case["m"] * case["n"]
        self.private = [0] * size
        self.k_end = [0] * size
        policy = request["policy"]
        check(policy in ("inherit", "gemv_tail"), "plan policy")
        wanted = ["GEMV" if policy == "gemv_tail" and t["m"] == 1 else case["op"]
                  for t in self.tiles]
        check(self.ops == wanted, "mismatched physical OP")
        check(all(op == "GEMM" or (op == "GEMV" and t["m"] == 1)
                  for op, t in zip(self.ops, self.tiles, strict=True)), "unsafe OP")

    def snapshot(self):
        slot = self.slot
        check(slot.copy_key == slot.key and slot.key is not None, "foreign copy")
        tile = self.tiles[len(self.merged)]
        data = (self.base / tile["path"] / "c.bin").read_bytes()
        pitch = (tile["n"] * 4 + 7) // 8 * 8
        check(len(data) == tile["m"] * pitch, "physical C span")
        values = []
        for r in range(tile["m"]):
            line = data[r*pitch:(r+1)*pitch]
            check(not any(line[tile["n"]*4:]), "C padding")
            values.extend(struct.unpack(f"<{tile['n']}i", line[:tile["n"]*4]))
        self.copied = (slot.key, tuple(values))

    def merge(self):
        if self.end or self.receipt_pending or self.copied is None:
            self.rejected += 1
            return
        key, values = self.copied
        if key in self.merged or key != self.slot.confirmed:
            self.rejected += 1
            return
        i = len(self.merged)
        t = self.tiles[i]
        check(self.tickets[i] == key == self.candidate, "wrong generation")
        check(self.slot.records[key] == "CONSUMED", "unconfirmed consume")
        for r in range(t["m"]):
            for col in range(t["n"]):
                pos = (t["m0"] + r) * self.case["n"] + t["n0"] + col
                check(self.k_end[pos] == t["k0"], "overlap or omitted K interval")
                self.k_end[pos] += t["k"]
                total = self.private[pos] + values[r * t["n"] + col]
                check(-(1 << 63) <= total < 1 << 63, "signed 64-bit overflow")
                self.private[pos] = total
                self.max_partial = max(self.max_partial, abs(total))
        self.merged.add(key)
        self.copied = None

    def publish(self):
        if self.end:
            self.rejected += 1
            return
        if (self.slot.state != "IDLE" or self.receipt_pending or
                len(self.merged) != len(self.tiles) or any(k != self.case["k"] for k in self.k_end)):
            self.end = "FAILED"
            return
        path = self.base / "golden" / self.case_id / "c.i32le"
        if any(not -(1 << 31) <= x < (1 << 31) for x in self.private):
            check(not path.exists() and self.case["result"] == "OVERFLOW", "overflow published")
            self.end = "OVERFLOW"
            return
        output = struct.pack(f"<{len(self.private)}i", *self.private)
        check(output == path.read_bytes(), "logical C mismatch")
        self.exposed = output
        self.end = "LOGICAL_PUBLISHED"
        self.published += 1

    def event(self, event):
        slot = self.slot
        if slot.state == "QUARANTINED":
            if event in ("submit", "close", "late", "idle", "tile_ready"):
                check(not physical(slot, event), "unsafe recovery")
            else:
                check(event == "publish", "unsupported quarantine action")
            self.rejected += 1
            return
        if event == "cancel":
            if self.published:
                self.too_late += 1
            else:
                self.end = "CANCELLED"
        elif event in ("submit", "early_submit", "ambiguous"):
            if self.end or self.receipt_pending or slot.state != "IDLE":
                self.rejected += 1
                return
            i = len(self.merged)
            if i in self.tickets:
                self.reissues += 1
                raise ValueError("attempted DMA reissue")
            check(i < len(self.tiles), "extra tile")
            physical(slot, event)
            self.candidate = slot.key
            self.tickets[i] = self.candidate
        elif event == "reject":
            check(slot.state == "IDLE", "rejection while busy")
            self.end = "FAILED"
        elif event == "copy":
            check(not self.end and physical(slot, event), "copy not authorized")
            self.snapshot()
        elif event == "copy_error":
            check(not physical(slot, event) and slot.state == "UNREAD", "consumed after copy error")
            self.copied = None
        elif event == "consume_unsent":
            check(slot.state == "UNREAD" and self.copied, "no copy")
            self.receipt_pending = True
        elif event == "query":
            check(self.receipt_pending, "unsolicited receipt")
            status = slot.query(self.candidate)
            check(status in ("UNREAD", "CONSUMED"), "tombstone missing")
            self.receipt_pending = False
        elif event in ("consume", "consume_lost", "discard"):
            if self.receipt_pending:
                self.rejected += 1
                return
            was_reading = slot.reader
            accepted = physical(slot, event)
            if was_reading:
                check(not accepted and slot.state == "UNREAD", "reader pin lost")
            if event == "consume_lost":
                check(accepted and slot.confirmed is None and slot.unresolved, "tombstone")
                self.receipt_pending = True
            if accepted and event == "discard":
                self.end = self.end or "FAILED"
                self.copied = None
        elif event == "merge":
            self.merge()
        elif event == "stale_merge":
            key = next(iter(self.merged))
            check(key != self.candidate, "not a stale tile")
            current = self.copied
            self.copied = (key, ())
            self.merge()
            self.copied = current
        elif event == "publish":
            self.publish()
        else:
            physical(slot, event)
        if slot.state == "QUARANTINED":
            self.end = "QUARANTINED"
        if self.end and not self.published:
            self.private = None
            self.copied = None
        check(self.published <= 1 and (self.exposed is not None) == bool(self.published),
              "unexpected visibility")

    def receipt(self):
        slot = self.slot
        end = self.end or slot.state
        check(not self.published or self.published == 1 and end == "LOGICAL_PUBLISHED", "publication")
        check(not self.published or len(self.merged) == slot.consumed == len(self.tiles), "partial C")
        check(not self.published or self.slot.state == "IDLE", "active result")
        check(len(set(self.tickets.values())) == len(self.tickets), "ticket reuse")
        check(slot.samples >= slot.issued * 2, "missing IRQ sample")
        check(not self.reissues, "repeated DMA")
        if self.request_id == "too_late":
            check(self.too_late == 1, "late cancel")
        if self.request_id == "prefix_cancel":
            check(self.max_partial == 2222653440, "premature INT32 conversion")
        return dict(issues=slot.issued, ready=slot.ready, consumed=slot.consumed,
                    discarded=slot.discarded, merged=len(self.merged), published=self.published,
                    reusable=slot.state == "IDLE" and not slot.unresolved and not self.receipt_pending,
                    dma_reissues=self.reissues, end=end)


def checks_on_proofs(env):
    events = "submit core rd0 rd2 wr terminal ack join sync tile_ready".split()
    omissions = []
    for omit in events[1:-1]:
        slot = Slot(env)
        for event in events:
            if event != omit:
                physical(slot, event)
        check(slot.state == "QUARANTINED" and not slot.ready, "missing " + omit)
        omissions.append(omit)
    slot = Slot(env)
    for event in ["early_submit", *events[1:]]:
        physical(slot, event)
    check(slot.state == "QUARANTINED" and not slot.acks, "ACK before acceptance proof")
    slot = Slot(env)
    for event in [*events, "copy", "consume_lost"]:
        physical(slot, event)
    check(not slot.submit("submit") and not slot.query(replace(slot.last, lease=99)),
          "unauthorized handoff")
    pending_b = (slot.bound, slot.cached, slot.reused, slot.last, slot.floor)
    for forbidden in ("rebind", "reuse", "close"):
        check(not slot.event(forbidden), f"unresolved receipt allowed {forbidden}")
        check(pending_b == (slot.bound, slot.cached, slot.reused, slot.last, slot.floor),
              "binding changed before receipt")
    check(slot.query(slot.last) == "CONSUMED" and slot.event("reuse") and slot.event("rebind")
          and slot.submit("submit"), "lost receipt recovery")
    check(slot.floor == env["previous_generation"] + 2, "wrong generation")
    slot = Slot(env)
    for event in [*events, "copy", "read_begin"]:
        check(physical(slot, event), event)
    for forbidden in ("copy", "consume", "discard", "rebind", "reuse", "close", "submit"):
        check(not slot.event(forbidden) and slot.reader and slot.state == "UNREAD",
              f"reader allowed {forbidden}")
    check(slot.event("read_end") and slot.event("consume") and slot.event("close"),
          "reader not released")
    check(not slot.query(slot.last) and not slot.event("rebind"), "closed lease still accessible")
    slot = Slot(env)
    slot.floor = MAX
    check(not slot.submit("submit") and slot.issued == 0, "generation wrap")
    return dict(omitted=omissions, early_ack_blocked=True, unresolved_blocks_reuse=True,
                unresolved_blocks_rebind_and_close=True, reader_prevents_retirement=True,
                exhausted_generation_blocked=True)


def run(base):
    raw = (base / "schema.json").read_bytes()
    s = json.loads(raw)
    env = json.loads((base / "golden/protocol.json").read_bytes())
    index = json.loads((base / "golden/index.json").read_bytes())
    check(s["version"] == "2.0.0-j1.3" and not s["deployable"], "wrong contract")
    check(env["schema_sha256"] == sha(raw) == index["schema_sha256"], "schema binding")
    check(env["traces"] == s["traces"] and env["kind"] == "simulated_only", "trace binding")
    check(len(env["requests"]) == len(s["requests"]), "request count")
    records, slots, sequences = {}, {}, {}
    for c in env["controls"]:
        name = c["id"]
        check(name.isidentifier() and name not in records, "record name")
        check(c["path"] == f"golden/controls/{name}.bin", name)
        rc = parse((base / c["path"]).read_bytes(), c["kind"], s, env)
        check(rc == c["expected"], name)
        records[name] = rc
    shadow = shadow_checks(s, env, (base / "golden/controls/descriptor_valid.bin").read_bytes())
    for row in s["traces"]:
        slot = Slot(env)
        for event in row["events"]:
            physical(slot, event)
        name = row["id"]
        check(name not in slots and row["end"] == slot.state and
              row["tile_cpu_ready"] == slot.ready and slot.reused == row["events"].count("reuse"),
              f"physical {name} {slot.state} / {slot.ready}")
        if slot.state == "QUARANTINED":
            check(slot.first_error and not slot.fenced and not slot.bound, "uncontained fault")
        slots[name] = dict(end=slot.state, ready=slot.ready, consumed=slot.consumed, denied=slot.denied,
                           epoch=slot.epoch, generation=slot.floor, first_error=slot.first_error)
    cases = {case["id"]: case for case in index["cases"]}
    for wanted, r in zip(s["requests"], env["requests"], strict=True):
        name = r["id"]
        check(name not in sequences and r == dict(wanted, ops=r["ops"]), "request binding")
        job = Sequence(base, env, cases[r["case"]], r)
        for event in expand(r["events"], len(job.tiles), s["replay"]):
            job.event(event)
        rec = job.receipt()
        check(rec == wanted["expect"], f"{name}: {rec} != {wanted['expect']}")
        sequences[name] = dict(rec, case=r["case"], ops=r["ops"], first_error=job.slot.first_error,
                               generations=[key.generation for key in job.tickets.values()],
                               output_sha256=sha(job.exposed) if job.exposed is not None else None)
    a, b = sequences["split_all"], sequences["split_tail"]
    check(a["ops"] == ["GEMM"]*8 and b["ops"] == ["GEMM"]*4 + ["GEMV"]*4, "tail OP")
    check(a["output_sha256"] and a["output_sha256"] == b["output_sha256"], "tail result")
    return dict(scope="offline proof-event model only", deployable=False, schema_sha256=sha(raw),
                records=records, shadow=shadow, physical=slots, requests=sequences,
                proof_injections=checks_on_proofs(env))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for inherited fixture checks")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=ROOT / "contracts/mai_v2_j13")
    print(json.dumps(run(parser.parse_args().bundle.resolve()), indent=2, sort_keys=True))
