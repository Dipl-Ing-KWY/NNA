#!/usr/bin/env python3
"""Read-only J1.3 handoff errata check; finite contract reference, not a backend."""
from __future__ import annotations
import hashlib, json, sys, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = ROOT / "contracts/mai_v2_j13/schema.json"
MANIFEST = ROOT / "contracts/mai_v2_j13/manifest.json"
ZIP = ROOT / "artifacts/local/MAI-v2-J1-6e51f022/MAI-v2-2.0.0-j1.3-6e51f022.zip"
LOCKED = {
    "schema": "6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e",
    "manifest": "cad54c7c6846bb4b4d61e3232734ee6c09dad45e8572e0fd4390528c4147f016",
    "zip": "6b3ab0fbd9c9feed673ddfb4d514321b452eabffc9cbcbc531c16848f6cfac4e",
}
KEY = "lease-A/instance-1/epoch-9/generation-1/C-handle-7"
BAD_KEY = "lease-A/instance-1/epoch-9/generation-2/C-handle-8"

class CheckError(Exception): pass
def need(ok, msg):
    if not ok: raise CheckError(msg)
def sha(b): return hashlib.sha256(b).hexdigest()
def load_json(raw, name):
    need(not raw.startswith(b"\xef\xbb\xbf"), f"{name}: BOM")
    def pairs(xs):
        d={}
        for k,v in xs:
            need(k not in d, f"{name}: duplicate key {k}")
            d[k]=v
        return d
    try: return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
    except (UnicodeError, ValueError) as e: raise CheckError(f"{name}: {e}")

# The original physical eligibility proofs are preconditions for private COPY.
# Only the trusted worker knows whether this is the last required tile.
# Expected counters: confirms, merges, publishes, isolated, denied slot actions.
PREFIX = "copy consume status "
LOCKS = "next rebind recycle "
SCENARIOS = (
    ("ordinary_nonfinal", PREFIX+LOCKS+"confirm "+LOCKS+"merge", False, (1,1,0,0,3)),
    ("query_only_last", PREFIX+LOCKS+"merge publish", True, (0,0,0,0,3)),
    ("confirm_before_consume", "copy confirm "+LOCKS+"publish", True, (0,0,0,0,3)),
    ("wrong_key", PREFIX+"wrong_confirm "+LOCKS+"merge publish", True, (0,0,0,0,3)),
    ("duplicate_confirm", PREFIX+"confirm confirm merge merge publish publish", True, (1,1,1,0,0)),
    ("consume_reply_lost", "copy consume_lost status "+LOCKS+"confirm merge publish", True, (1,1,1,0,3)),
    ("confirm_not_sent", PREFIX+"status "+LOCKS+"confirm merge publish", True, (1,1,1,0,3)),
    ("confirm_reply_lost", PREFIX+"confirm_lost merge publish status merge publish", True, (1,1,1,0,0)),
    ("lost_no_query", PREFIX+"confirm_lost "+LOCKS+"merge publish", True, (1,0,0,0,3)),
    ("cancel_consumed", PREFIX+"cancel "+LOCKS+"confirm publish", True, (1,0,0,0,3)),
    ("reset_before_confirm", PREFIX+"reset confirm status merge publish", True, (0,0,0,1,0)),
    ("reset_after_prefix", PREFIX+"confirm reset status merge publish", False, (1,0,0,1,0)),
    ("reset_after_last", PREFIX+"confirm reset "+LOCKS+"merge publish", True, (1,1,1,1,3)),
    ("lost_then_reset", PREFIX+"confirm_lost reset status merge publish", True, (1,1,1,1,0)),
    ("reset_uncertain", PREFIX+"confirm_lost reset no_proof status merge publish", True, (1,0,0,1,0)),
    ("private_invalid", PREFIX+"confirm reset corrupt merge publish", True, (1,0,0,1,0)),
    ("cancel_wins", PREFIX+"confirm reset merge cancel publish", True, (1,1,0,1,0)),
    ("cancel_too_late", PREFIX+"confirm merge publish cancel publish", True, (1,1,1,0,0)),
    ("final_overflow", PREFIX+"confirm reset merge overflow publish", True, (1,1,0,1,0)),
    ("unknown_dma", "dma_unknown copy consume status confirm "+LOCKS+"publish", True, (0,0,0,1,3)),
)


def verify_order_table():
    out = []
    for name, sequence, last, expected in SCENARIOS:
        private = consumed = consumer_knows = confirmed = worker_knows = False
        isolated = blocked = cancelled = overflow = False
        proof = True
        commits = merges = published = denials = 0
        for op in sequence.split():
            if op == "copy":
                private = not isolated
            elif op in ("consume", "consume_lost"):
                consumed = private and not isolated
                consumer_knows = consumed and op == "consume"
            elif op == "status":
                # Authorized read of retained software evidence, never a confirmation.
                consumer_knows = consumed and proof
                worker_knows = confirmed and proof
            elif op in ("confirm", "confirm_lost", "wrong_confirm"):
                key = BAD_KEY if op == "wrong_confirm" else KEY
                if key == KEY and consumer_knows and private and not isolated:
                    if not confirmed:
                        confirmed = True
                        commits += 1
                    worker_knows = op != "confirm_lost"
            elif op in ("next", "rebind", "recycle"):
                denials += int(not confirmed or not worker_knows or isolated)
            elif op == "reset":
                isolated = True
                blocked |= not (last and confirmed)
            elif op in ("no_proof", "dma_unknown", "corrupt"):
                proof = False
                isolated = blocked = True
                if op == "corrupt":
                    private = False
            elif op == "merge":
                if private and worker_knows and proof and not blocked and not merges:
                    merges += 1
            elif op == "cancel":
                cancelled = not published
            elif op == "overflow":
                overflow = True
            elif op == "publish":
                if last and merges and not (blocked or cancelled or overflow or published):
                    published += 1
            else:
                raise CheckError(op)
        observed = commits, merges, published, int(isolated), denials
        need(observed == expected, f"{name}: {observed} != {expected}")
        out.append(f"{name} {observed}")
    return out


def verify_snapshot():
    sb=SCHEMA.read_bytes(); mb=MANIFEST.read_bytes(); zb=ZIP.read_bytes()
    hashes={"schema":sha(sb),"manifest":sha(mb),"zip":sha(zb)}
    for k,v in hashes.items(): need(v==LOCKED[k],f"{k} SHA mismatch: {v}")
    schema=load_json(sb,"schema"); manifest=load_json(mb,"manifest")
    for name,obj in (("schema",schema),("manifest",manifest)):
        need(obj.get("status")=="J1_CANDIDATE" and obj.get("deployable") is False,f"{name} candidate/deployable marker")
    need(manifest.get("schema_sha256")==hashes["schema"],"manifest/schema SHA mismatch")
    need(all("CONFIRM_HANDOFF" not in r.get("name","") for r in schema.get("registers",[])),"errata must not add a PL register")
    with zipfile.ZipFile(ZIP,"r") as z:
        names=[i.filename for i in z.infolist()]
        need(len(names)==len(set(names))==489,"J1.3 ZIP entry count/uniqueness changed")
        need(z.read("schema.json")==sb and z.read("manifest.json")==mb,"original ZIP schema/manifest bytes differ")
    return hashes,len(names)
def main():
    hashes,count=verify_snapshot()
    errata=Path(__file__).with_name("MAI-v2-J1.3-E1.md").read_bytes()
    need(sha(errata)=="c779346e362e149c01820a992337eef5ee2df62cf8bcb2b446de3d890d64b62d","wrong E1 text")
    lines=verify_order_table()
    print("errata_sha256="+sha(errata))
    print("PASS: original J1.3 snapshot hashes and handoff errata order table")
    for k in ("schema","manifest","zip"): print(k+"_sha256="+hashes[k])
    print(f"zip_entries={count} CONFIRM_HANDOFF adds no PL register")
    print(f"{len(lines)} rows (confirm_effects, merges, publications, isolated, blocked_slot_actions)")
    for line in lines: print(line)
    print("ordering: full private copy -> CONSUME -> query CONSUMED -> CONFIRM_HANDOFF(original key); until matching confirmation, next slice/B rebind/slot recycle remain blocked, including runtime last slice")
    print("scope: finite contract reference only; not a driver/RTL/backend, hardware or event-runtime test")
    return 0
if __name__=="__main__":
    try: raise SystemExit(main())
    except (CheckError,OSError,KeyError,zipfile.BadZipFile) as e:
        print("FAIL: "+str(e),file=sys.stderr); raise SystemExit(1)
