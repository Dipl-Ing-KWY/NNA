#!/usr/bin/env python3
"""Emit or recheck the driver view of the existing N1 hardware. No MMIO or live attestation."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SEALED = ROOT.parent/"NNA-J4-N1"
N1 = Path("reports/J4/20261215-normal")
N2 = ROOT/"reports/J4/20261215-platform"
PIN = "4dd0eb1857c96a82d1fb2485815d2421cc4704ee2c98108a52b4c982bd3830c8"
BASE = "514ffa3d3efc90121ead6d4def7b9abe111d1fcc"


def need(ok, what):
    if not ok:
        raise ValueError(what)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def describe():
    pair = ROOT/N1/"paired-manifest.json"
    need(sha(pair)==sha(SEALED/N1/pair.name)==PIN, "baseline mismatch")
    m = read(pair)
    need(m["status"]=="HOLD" and not m["deployable"] and not m["authorized"] and
         m["candidate_build_id"]=="0x4a340101" and not m["production_build_allowlist"], "N1 candidate")
    for item in ("hardware","interface","bitstream","xsa"):
        x = m[item]
        need(sha(SEALED/x["path"]) == x["sha256"], item)
    with zipfile.ZipFile(SEALED/m["xsa"]["path"]) as z:
        bits = [x for x in z.namelist() if x.endswith(".bit")]
        need(len(bits)==1 and z.read(bits[0])==(SEALED/m["bitstream"]["path"]).read_bytes(), "bit pairing")
    hw = read(SEALED/m["hardware"]["path"])
    for p,d in hw["guard_source_sha256"].items():
        need(sha(ROOT/p)==d,"N1 implementation changed "+p)
    contract = m["contract"]
    for p,d in contract["sha256"].items():
        need(sha(ROOT/p)==d, p)
    schema = read(ROOT/contract["schema"])
    c = schema["constants"]
    regs = {r["name"]:r["offset"] for r in schema["registers"]}
    digest = contract["sha256"][contract["schema"]]
    limits = {k:c[k.removeprefix("LIMIT_")] for k in regs if k.startswith("LIMIT_")}
    identity = dict(ID=c["MAGIC"], ABI=c["ABI_VERSION"], BUILD_ID=int(m["candidate_build_id"],0),
                    **{f"HASH{i}":v for i,v in enumerate(struct.unpack("<8I",bytes.fromhex(digest)))}, **limits)
    need(len(limits)==16 and len(regs)==len(schema["registers"]), "discovery")
    return dict(format="NNA-J4-N2-platform-v1", stage="offline", status="HOLD", deployable=False,
        board_tested=False, authorized=False, approved_build_ids=[], production_build_allowlist=[],
        source_commit=BASE, paired_manifest_sha256=PIN, paired_manifest=(SEALED/N1/pair.name).as_posix(),
        candidate_build_id=m["candidate_build_id"], schema_sha256=digest, contract=contract,
        bindings={k:m[k] for k in ("hardware","xsa","bitstream","interface")},
        input_root=SEALED.as_posix(), platform=m["platform"], device=m["device"],
        software_binding="N1 only. A changed Linux image, driver or DT needs independent N2 pairing.",
        register_source="Generated view of the single frozen schema, byte offsets. No extension.",
        registers=schema["registers"], constants=c, schema_mmio=schema["mmio"], dma=schema["layout"]["dma"],
        discover_equal=identity, caps_required_mask=c["REQUIRED_CAPS"],
        discover_before_writes=["external proof including bounded GP0", "op8 + online",
            "identity and limits", "DISARMED, IRQ low, T_VALID=0, no sideband fault"],
        emio=dict(scope="privileged platform, both GPIO banks exclusive; directions are GPIO_T at PL boundary",
            gpio_t="0xffffffff00000000", o_normal_prefix="0xae000000", o_revoke_bit=24,
            o_output_bits="31:0", i_input_bits="63:32", o_toggle=23, o_op=[22,19], o_zero=[18,16], o_payload=[15,0],
            i={"seen":63,"online":62,"isolated":61,"vis_req":60,"irq":59,"isolate_cause":[58,55],
               "failed":54,"neutral":53,"op":[52,49],"prepared":48,"payload":[47,32]},
            startup="zero before grant; wait stable neutral, no failure and seen=0",
            transfer=["keep previous toggle and write complete frame", "order and verify stable seen/echo/prepared plus phase",
                      "toggle bit 23 only and hold until stable matching seen", "check status separately; no retry on ambiguity"],
            words=["epoch[15:0]","epoch[31:16]","epoch[47:32]","epoch[63:48]",
                   "key[15:0]","key[31:16]","key[47:32]","key[63:48]"],
            op8="op0..7 fresh epoch + persisted floor; op8 data=0 once under external quiescence. Then verify online.",
            op9="Only on vis_req after independent proof. op0..7 current epoch + generation; op9 data=0. No automatic ACK.",
            unobservable=["vis_base","vis_bytes","vis_epoch","vis_gen","per-beat AXI and stall counters","actual FCLK0"]),
        retirement=dict(
            hp0="A then B odd global 512-byte stripes; C writes only. B starts after first 512 bytes.",
            hp2="B even global 512-byte stripes from offset 0. No writes.",
            rd_commands="Split each role segment at absolute 4KiB pages. T_RDx counts mover commands and statuses, not bursts.",
            rd_beats="AXI3 INCR, 8 bytes/beat, <=16 beats. Page splits do not change global B parity.",
            wr_commands="C_BYTES/8 single-beat AW/W/B; zero high half on odd N; full strobes.",
            before_op9=["one admitted job mapped to exclusive padded ranges","vis_req asserted after local engine and wire closure",
                        "independent matched external retirement and output observation at point of coherence"],
            after_irq=["same epoch, generation, HWM and immutable T; all SUCCESS_MASK bits, no fault",
                       "exact per-lane byte and command counts; status and terminal stable",
                       "mask controller, exact keyed ACK, confirm READY and cleared T_VALID/IRQ, barrier",
                       "reconcile GIC level, pending, active and callbacks outside handler lock",
                       "CPU cache sync after proven DMA and IRQ retirement; trusted private copy only",
                       "durable CONSUMED, idempotent CONFIRM_HANDOFF before rebind or next issue",
                       "checked private INT64 reduction, final INT32 range, publish once after all tiles"],
            result_scope="PL does not own Linux E1 or logical jobs. A stage failure or uncertain order prevents publication."),
        stop=dict(local_gp0_limit_cycles=16, local_gp0_scope="only unpaired received writes or B/R stalls at Lite slave with FCLK0 running",
                  cpu_gp0_bound_ns=None, independent_clock_monitor=False, independent_hp2_reset_fence=False,
                  external_visibility_provider=False, issue="NNA #27; Bienenstock #6",
                  on_uncertainty=["no new work, no results","quarantine device and keep buffers, ownership, keys and first error",
                                  "no ACK of ambiguous job, no reset, hot reload or retry","recover only with independently verified retirement or containment"],
                  before_first_mmio=["trusted identity chain, ownership and production allowlist","actual clock and reset health",
                      "independent full GP0 bound and late transfer containment","external isolation and fresh HP queues",
                      "dedicated DMA pool, IRQ and cache ownership","trusted retirement and visibility provider"]),
        first_session={"ordered_logical_cases":["ffn3","out","m17","one_mv","seam"],
                       "expected_physical_jobs":6, "first_epoch":"external nonzero fresh", "generation":"persist before doorbell",
                       "fallback_count_required":0,"short_asr":"separate after actual matrix gates and review; no CPU substitution"})


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--record", action="store_true")
    args=p.parse_args()
    file=N2/"hardware-contract.json"
    payload=(json.dumps(describe(),indent=2,sort_keys=True)+"\n").encode()
    if args.record:
        file.parent.mkdir(parents=True,exist_ok=True)
        with file.open("xb") as f:
            f.write(payload)
    need(file.read_bytes()==payload,"contract drift")
    print("N2_HW_VIEW_OK",sha(file),"HOLD")
