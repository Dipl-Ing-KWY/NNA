#!/usr/bin/env python3
"""Independent read-only binding check for N2 platform contract and sealed N1 inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/"build/n2-verify"
BASE="514ffa3d3efc90121ead6d4def7b9abe111d1fcc"
CONTRACT="reports/J4/20261215-platform/hardware-contract.json"
CONTRACT_SHA="5dbfb7445087f05d02e9da8c99cbb8b560b7c26dab49b2476ec00f56aff77188"
N1_ROOT=ROOT.parent/"NNA-J4-N1"
N1_MANIFEST="reports/J4/20261215-normal/paired-manifest.json"
N1_SHA="4dd0eb1857c96a82d1fb2485815d2421cc4704ee2c98108a52b4c982bd3830c8"
SCHEMA_SHA="6e51f022120b61be2044249f14acee0cc038e6c24c20419bde768ce03b4d388e"

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def need(condition,message):
    if not condition: raise RuntimeError(message)
def load(path): return json.loads(path.read_bytes())

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output",type=Path,default=OUT/"n2-freeze-binding.json")
    args=ap.parse_args()
    head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    ancestry=subprocess.run(["git","merge-base","--is-ancestor",BASE,head],cwd=ROOT,check=False)
    need(ancestry.returncode==0,f"HEAD {head} does not descend from baseline {BASE}")
    contract_path=ROOT/CONTRACT
    need(sha(contract_path)==CONTRACT_SHA,"N2 hardware contract hash mismatch")
    contract=load(contract_path)
    need(contract["source_commit"]==BASE and contract["format"]=="NNA-J4-N2-platform-v1" and
         contract["status"]=="HOLD" and contract["deployable"] is False and
         contract["authorized"] is False and contract["board_tested"] is False and
         contract["production_build_allowlist"]==[],"N2 contract must remain a HOLD/offline view")
    schema_path=ROOT/"contracts/mai_v2_j13/schema.json"
    need(sha(schema_path)==SCHEMA_SHA,"frozen J1.3 schema digest mismatch")
    binding=load(N1_ROOT/N1_MANIFEST)
    need(sha(N1_ROOT/N1_MANIFEST)==N1_SHA and binding.get("candidate_build_id")=="0x4a340101" and
         binding.get("deployable") is False and binding.get("authorized") is False and
         binding.get("production_build_allowlist")==[],"sealed N1 is not the expected disabled candidate")
    artifact_hashes={}
    for role in ("hardware","interface","bitstream","xsa"):
        item=binding[role]
        path=N1_ROOT/item["path"]
        artifact_hashes[role]={"path":item["path"],"expected":item["sha256"],"actual":sha(path)}
        need(sha(path)==item["sha256"],f"sealed N1 {role} hash mismatch")
    with zipfile.ZipFile(N1_ROOT/binding["xsa"]["path"]) as archive:
        bits=[p for p in archive.namelist() if p.lower().endswith(".bit")]
        need(archive.testzip() is None and len(bits)==1,"N1 XSA must contain exactly one bitstream")
        embedded=archive.read(bits[0])
        external=(N1_ROOT/binding["bitstream"]["path"]).read_bytes()
        need(embedded==external,"N1 external bit differs from its paired XSA")
        embedded_sha=hashlib.sha256(embedded).hexdigest()
    need(embedded_sha==binding["bitstream"]["sha256"],"N1 embedded bit hash differs from manifest")
    need(contract["paired_manifest_sha256"]==N1_SHA and
         contract["bindings"]["xsa"]["sha256"]==binding["xsa"]["sha256"] and
         contract["bindings"]["bitstream"]["sha256"]==binding["bitstream"]["sha256"],
         "N2 contract does not bind to sealed N1 artifacts")
    need(contract["candidate_build_id"]==binding["candidate_build_id"] and
         contract["schema_sha256"]==SCHEMA_SHA,"N2 identity/schema changed")
    need(contract["first_session"]["ordered_logical_cases"]==["ffn3","out","m17","one_mv","seam"] and
         contract["first_session"]["expected_physical_jobs"]==6 and
         contract["first_session"]["fallback_count_required"]==0,"N2 run shape/rollback policy drift")
    need(contract["stop"]["cpu_gp0_bound_ns"] is None and
         contract["stop"]["independent_clock_monitor"] is False and
         contract["stop"]["independent_hp2_reset_fence"] is False and
         contract["stop"]["external_visibility_provider"] is False,
         "contract overstates unverified external gates")
    report={"baseline":BASE,"head":head,"status":"PASS_FROZEN_INPUT_BINDING_ONLY",
            "contract":{"path":CONTRACT,"sha256":CONTRACT_SHA},"schema_sha256":SCHEMA_SHA,
            "n1_manifest":{"path":N1_MANIFEST,"sha256":N1_SHA,"artifacts":artifact_hashes,
                           "embedded_bit_sha256":embedded_sha},
            "limits":{"cpu_gp0_bound_ns":None,"independent_clock_monitor":False,
                      "independent_hp2_reset_fence":False,"external_visibility_provider":False},
            "limitations":["No N2 worker execution or XSim was run.",
                            "N1 pairing verifies only the offline artifact binding, not N2 hardware identity or deployment."]}
    out=args.output.resolve(); OUT.mkdir(parents=True,exist_ok=True)
    need(out.is_relative_to(OUT.resolve()),"evidence output must stay under build/n2-verify")
    if out.exists():
        need(load(out)==report,f"existing binding report differs: {out}"); print("REPLAY_MATCH")
    else:
        out.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
        print(report["status"])
    print(out)

if __name__=="__main__":
    try: main()
    except Exception as exc:
        print(f"N2_FREEZE_CHECK_FAIL: {exc}",file=sys.stderr); raise SystemExit(1)
