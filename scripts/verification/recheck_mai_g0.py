"""Recheck G0 on this host. --record creates a new local review archive once."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess as sp
import sys
import zipfile
import tkinter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_mai_j2 as base

root = base.ROOT
j3 = root.parent/"NNA-J3"
report = root/"reports/J4/20261215-gate0"
build = root/"build"
index = report/"evidence.json"
archive = root/"artifacts/local/J4/gate0-review.zip"
reference = "0e123bc340ee57b7cd3509a3cc8d45f20f333497"
pair_sha = "de2edd7cb1740d3d6c5f4aa301078510d73b121861b40b4e211bb5b19eef161c"
files = {}
need, sha = base.require, base.sha


def include(path, expected=None):
    key = path.resolve().relative_to(root).as_posix()
    value = sha(path)
    need(expected is None or expected == value, key)
    need(files.setdefault(key, value) == value, "drift " + key)
    return value


def read(path):
    include(path)
    return json.loads(path.read_bytes())


def check_map(folder, data):
    need(data, "empty hash map")
    for filename, digest in data.items():
        path = (folder/filename).resolve()
        if path.is_relative_to(root):
            include(path, digest)
        else:
            need(sha(path) == digest, filename)




def boot(pair):
    import struct
    directory = (j3/pair["fsbl"]["path"]).resolve().parent
    elf = (directory/"executable.elf").read_bytes()
    need(hashlib.sha256(elf).hexdigest() == pair["fsbl"]["sha256"] ==
         "5875f5c5b55bc7b8c1aa777250b2f4c182195077658c76eac664696994c6e972", "FSBL")
    need(elf[:6] == b"\x7fELF\x01\x01" and struct.unpack_from("<H",elf,18)[0] == 40, "ARM ELF32 LE")
    phoff = struct.unpack_from("<I",elf,28)[0]
    size, count = struct.unpack_from("<HH",elf,42)
    headers = [struct.unpack_from("<8I",elf,phoff+i*size) for i in range(count)]
    loads = [(h[1], h[2], elf[h[1]:h[1]+h[4]]) for h in headers if h[0] == 1]
    with zipfile.ZipFile(j3/pair["xsa"]["path"]) as z:
        hwh, init = z.read("j3_ps.hwh"), z.read("ps7_init.c")
    need(sha(directory/"ps7_init.c") == hashlib.sha256(init).hexdigest() ==
         "773475d7c3f4e327117e70d346288998369dea981ca29babe484a586c598f5c4" and
         hashlib.sha256(hwh).hexdigest() == pair["topology"]["with_bit"]["sha256"], "FSBL vs XSA")
    fields = {"CRYSTAL_PERIPHERAL_FREQMHZ":"33.333333", "IOPLL_CTRL_FBDIV":"30",
              "FCLK0_PERIPHERAL_DIVISOR0":"5", "FCLK0_PERIPHERAL_DIVISOR1":"2"}
    for key, value in fields.items():
        need(f'NAME="PCW_{key}" VALUE="{value}"'.encode() in hwh, key)
    ops = [[0x33,0xf8000108,0x7f000,0x1e000], [0x42,0xf800010c,4],
           [0x33,0xf8000170,0x03f03f30,0x00200500], [0x33,0xf8000240,0xffffffff,0]]
    offsets = {}
    for words in ops:
        pattern = struct.pack("<%dI"%len(words), *words)
        hits = [hex(off+i) for off, _, buf in loads for i in range(0,len(buf),4) if buf.startswith(pattern,i)]
        need(len(hits) == 3, "PS init tables")
        offsets[" ".join(map(hex, words))] = hits
    calls = {0xe0c8:0xebffd2e2, 0x126c:0x1a000019, 0x12d8:0xeb00063e, 0xe354:0x1a000015, 0xe3b0:0xebffd208}
    for pc, word in calls.items():
        need(any(va <= pc and pc+4 <= va+len(buf) and struct.unpack_from("<I",buf,pc-va)[0] == word
                 for _,va,buf in loads), hex(pc))
    return dict(fsbl=pair["fsbl"], ps7_init_sha256=hashlib.sha256(init).hexdigest(), hwh_fields=fields,
                main_source=sha(directory/"main.c"), init_header=sha(directory/"ps7_init.h"),
                loadable_table_file_offsets=offsets, code_va={hex(k):hex(v) for k,v in calls.items()},
                post_config_conditional=True, later_clock_handover_proven=False)


def old_pair():
    p = j3/"reports/J3/20261214-navigator/paired-manifest.json"
    need(sha(p) == pair_sha, "pair")
    pair = json.loads(p.read_bytes())
    need(pair["status"] == "MATCHED_DISABLED_OFFLINE" and pair["physical_variant"] == "post"
         and pair["candidate_build_id"] == "0x4a330003" and not pair["production_build_allowlist"]
         and pair["boot_image"] is None and all(pair[key] is False for key in
         ["deployable", "hardware_executed", "verified_on_board", "user_accepted"]), "gate posture")
    for key in ["bitstream", "xsa"]:
        need(sha(j3/pair[key]["path"]) == pair[key]["sha256"], key)
    sp.run([sys.executable, "-I", "-B", "scripts/verification/recheck_mai_j3.py"], cwd=j3, check=True)
    sp.run(["D:/anaconda3/python.exe", "-I", "-B", "scripts/verification/audit_mai_g0_dcp.py"], cwd=root, check=True)
    dcp = read(report/"r03-structure.json")
    topo = dcp["topology"]
    interp = tkinter.Tcl()  # Tcl interpreter only, no Tk and no STA
    interp.setvar("argv", "--pins")
    rows = interp.call("source", str(root/"scripts/build/audit_mai_g0_paths.tcl"))
    q = [list(interp.splitlist(r)) for r in interp.splitlist(rows)]
    expected = []
    for i in topo["inputs"]:
        expected.extend([["inbound", i["source"], i["first"]+"/D"],
                         ["resolution", i["first"]+"/C", i["sole_next"]+"/D"],
                         ["sampling", i["sole_next"]+"/C", i["sample"]+"/D"]])
    for src, dst in topo["returns"]:
        expected.append(["return", src[:-1]+"C", dst])
    src = "ps/ps7/inst/PS7_i/FCLKRESETN[0]"
    for i in range(4):
        reg = f"ps/ps_reset/U0/EXT_LPF/ACTIVE_LOW_EXT.ACT_LO_EXT/syncstages_ff_reg[{i}]"
        expected.append(["reset", src, reg+"/D"])
        src = reg+"/C"
    need(len(q) == 324 and q == expected, "path inventory vs DCP")
    return dict(boot=boot(pair), paired_manifest=pair_sha, bit=pair["bitstream"], xsa=pair["xsa"], dcp=pair["routed_dcp_sha256"],
                query_pairs=len(q), inventory_only=True, slack_ns_r03=dcp["slack_ns"])


def observed(run, guard, family):
    d = read(run/"result.json")
    need(d["guard"] == guard and d["gate"] == "HOLD" and d["board_tested"] is False
         and d["deployable"] is False, "boundary scope")
    check_map(root, d["source_sha256"])
    check_map(run, d["logs"])
    rows = d["observations"]
    if family == "boundary":
        log = run/"xsim.log"
        need(len(rows) == 11 and rows[:5] == ["G0_RESET cold_release=55"] + [
             f"G0_FILTER width={i} low_samples={48 if i == 4 else 0}" for i in range(1,5)] and
             "resp=2 hold=0 lite=1 upstream=0" in rows[5] and "data=3249414d resp=0" in rows[6] and
             ("data=" + ("4a340001" if guard else "4a330003") +
              " resp=0 hold=40 lite=3 upstream=2 isolated=0 cause=0") in rows[7] and
             rows[8:10] == ["G0_STOP missed_pulse_ns=1000 online=1 isolated=0",
                            "G0_STOP held_low_restart_to_assert=11 online=0"] and
             f"guard={guard} reads=3 physical_proof=0 gate=HOLD" in rows[10], "GP/clock evidence")
    else:
        log = run/"vvp-console.log"
        include(run/"fixture.sv", d["bench_sha256"])
        for k in "abc":
            f = run/f"min_t000_{k}.mem"
            include(f)
            need(bytes.fromhex(f.read_text()) == (base.CONTRACT/f"golden/min/t000/{k}.bin").read_bytes(), k)
        need(len(rows) == 4 and all(s.startswith(f"G0_GAP {what} wait=256 ") and
             s.endswith("T=0 busy=1 isolated=1") for s, what in zip(rows, ["HP2_RLAST","HP0_B","WITNESS"]))
             and all("late_pin_handshake=1" in s for s in rows[:2]) and
             rows[-1] == f"G0_GAPS_OBSERVED guard={guard} gate=HOLD", "retirement evidence")
    need(rows == [s for s in log.read_text(encoding="utf-8", errors="replace").splitlines()
                  if s.startswith("G0_")], "raw observations")
    return rows


def linked(name, guard, pins):
    oracle = read(build/f"j3-check/{name}/oracle-report.json")
    need(oracle["status"] == "PASS" and oracle["elements_total"] == 18674 and oracle["all_match"]
         and oracle["complete_campaign"] and oracle["binding_checks"] == 234 and oracle["bindings_match"]
         and oracle["failure_is_fail_closed"] and all(oracle["negative_mutation_checks"].values()), name)
    runs = {}
    for case, count in (("ffn3",1),("out",1),("seam",2),("split_all",8),("last_hp2",8)):
        folder = build/f"j2-verify/{name}/{case}"
        d = read(folder/"result.json")
        need(d["status"] == "PASS" and d["pins"] == pins and not d["deployable"] and
             d["candidate_id"] == ("0x4a340001" if guard else "0x4a330003"), case+" build")
        if guard:
            need(d["paired_hardware"] is False and d["hardware_executed"] is False, case+" scope")
        check_map(root,d["source_sha256"])
        check_map(folder,d["log_sha256"])
        include(folder/"link.sv", d["generated_bench_sha256"])
        include(folder/"result.i32le", d["output_sha256"])
        w, tiles = d["worker"], d["tiles"]
        fail = case == "last_hp2"
        need(len(tiles) == w["issues"] == count and w["confirmed"] == count-int(fail)
             and w["isolated"] == int(fail) and w["published"] == int(not fail) and w["ok"] != fail, case)
        for i, tile in enumerate(tiles):
            t, h, wire = tile["ticks"], tile["terminal"], tile["wire"]
            if fail and i == 7:
                need(h[2:4] == [15,0] and t["vis"] == t["ack"] == -1 and t["irq"] > 0
                     and wire["cause"] == 7 and w["reason"] == "quarantine", "late HP2")
            else:
                need(h[2:4] == [0,63] and t["ack"] > t["irq"] > t["vis"] > max(t["b"],t["r"],t["pd"])
                     and [wire[x]*8 for x in ["r0","r2","w"]] == h[4:7]
                     and wire["aw"] == wire["w"] == wire["b"], case+" order")
        if not fail:
            score = next(o for o in oracle["cases"] if o["shape"] == d["inputs"]["logical"])
            need(d["output_sha256"] == score["oracle_sha256"] == score["canonical_C_sha256"], case+" oracle")
        runs[case] = dict(worker=w, inputs=d["inputs"], output_sha256=d["output_sha256"],
                          irq_ticks=[t["ticks"]["irq"] for t in tiles],
                          ack_ticks=[t["ticks"]["ack"] for t in tiles],
                          terminal=[t["terminal"] for t in tiles], details=tiles[0] if count==1 else None)
    return runs


def common(pins):
    run = build/"j2-verify/g0-fenced01"
    d = read(run/"result.json")
    need(d["status"] == "PASS" and d["pins"] == pins and len(d["edges"]) == 12 and len(d["trace"]) == 18,
         "fenced regression")
    check_map(root,d["source_sha256"])
    check_map(run,d["log_sha256"])
    include(run/"vectors.json", d["vectors_sha256"])
    need(any("published=0" in s for s in d["extra"]) and any("c_unchanged=1" in s for s in d["extra"]), "cancel/tail")
    return dict(edges=d["edges"], trace_lines=len(d["trace"]), extra=d["extra"])


def check_run():
    pins = base.verify_inputs()
    need(pins["version"] == "2.0.0-j1.3" and pins["package_members"] == 489, "frozen package")
    result = dict(baseline=reference, gate="HOLD", deployable=False, board_tested=False, user_accepted=False,
                  old_pair=old_pair(), frozen=pins, simulation_only="0x4a340001", common=common(pins))
    campaigns = []
    for guard, name in enumerate(["g0-base01","g0-link01"]):
        campaigns.append(linked(name, guard, pins))
        result[name] = dict(cases=campaigns[-1], int32_scored=18674, bindings=234,
            boundary=observed(build/f"g0-boundary/r05/guard{guard}", guard, "boundary"),
            retirement=observed(build/f"g0-retirement/r01/guard{guard}", guard, "retirement"))
    for name in campaigns[0]:
        a,b = (c[name] for c in campaigns)
        for key in ("worker", "inputs", "output_sha256", "terminal"):
            need(a[key] == b[key], name+" mismatch "+key)
        if name in ("ffn3","out"):
            need(a["details"] == b["details"], name+" single-tile trace")
    return result


def independent(op, stamp):
    run = build/f"j4-verify/g0-{op}/run-20261215T{stamp}Z"
    meta = read(run/"manifest.json")
    need(meta["baseline_commit"] == reference and meta["spec_sha256"] == sha(root/"docs/j4/G0_SPEC.md"),
         "independent input")
    modes = ["header", "direction"]
    if op == "consumer":
        check_map(root, meta["sources"])
    else:
        check_map(root, meta["rtl_sha256"])
        check_map(run, meta["fixture_sha256"])
        check_map(Path(meta["fixture_root"]), meta["fixture_sha256"])
        include(run/"tb_g0_op9.sv", meta["testbench_sha256"])
        include(Path(meta["fixture_root"])/"mai_j2_vectors.svh", meta["fixture_include_sha256"])
        modes += ["valid-header", "valid-direction"]
    rows = {}
    for case in meta["runs"]:
        mode, guard = case["revocation"], case["guard"]
        key = f"guard{guard}-{mode}"
        need(case["compile_exit"] == case["run_exit"] == 0, key)
        for stage in ("compile","run"):
            include(run/f"{key}.{stage}.log", case[f"{stage}_log_sha256"])
        log = (run/f"{key}.run.log").read_text(encoding="utf-8", errors="replace")
        need("FATAL" not in log and "G0_FAIL" not in log, key)
        if op == "consumer":
            result = "op8_consumer_edge=REJECTED online=0 isolated=1" if guard else "op8_consumer_edge=ACCEPTED online=1 isolated=1"
            need("G0_PASS" in log and "reset_recovery=PASS" in log and result in log and
                 ("rejected=1 seen=0" if guard else "seen_after_restored_stable_window=1") in log, key)
        elif mode.startswith("valid-"):
            need(f"G0_VALID guard={guard}" in log and "held=1 addr=00010000 len=0" in log, key)
        else:
            result = ("consumer=rejected pending_unpublished=1 isolated=1 vis_req=0 irq=0" if guard else
                      "consumer=accepted despite synchronized revoke online=1 isolated=1 irq=1")
            need(result in log, key)
        rows[key] = [s for s in log.splitlines() if s.startswith("G0_") and not s.startswith("G0_TRACE")]
    need(set(rows) == {f"guard{g}-{mode}" for mode in modes for g in (0,1)}
         and len(meta["runs"]) == len(rows), "independent coverage")
    return dict(directory=run.relative_to(root).as_posix(), records=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="initial creation only, never overwrite")
    args = parser.parse_args()
    facts = check_run()
    facts["op8"] = independent("consumer","002125")
    facts["op9"] = independent("op9","001748")
    facts["integrator_replay"] = {}
    for key, op, stamp in (("op8","consumer","002428"), ("op9","op9","002434")):
        extra = independent(op, stamp)
        need(extra["records"] == facts[key]["records"], "replayed pin observations")
        facts["integrator_replay"][key] = extra["directory"]
    for item in ["docs/j4/G0_SPEC.md", "docs/j4/POWER_PLAN.md",
                 "docs/j4/REPLAY.md", "scripts/build/audit_mai_g0_paths.tcl",
                 "scripts/verification/audit_mai_g0_dcp.py", "scripts/verification/recheck_mai_g0.py",
                 "tests/mai_j3/audit_link_results.py", "tests/mai_j4/criteria.md",
                 "tests/mai_j4/independent-verification.md", "tests/mai_j4/run_g0_consumer.py", "tests/mai_j4/run_g0_op9.py"]:
        include(root/item)
    include(report/"summary.md")
    if args.record:
        need(not archive.exists() and not index.exists(), "preserve prior review")
        archive.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as z:
            for name in sorted(files):
                z.writestr(zipfile.ZipInfo(name, (2026,12,15,0,0,0)), (root/name).read_bytes(),
                           compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(archive) as z:
        need(sorted(z.namelist()) == sorted(files), "archive entries")
        for key,digest in files.items():
            need(hashlib.sha256(z.read(key)).hexdigest() == digest, key)
    data = dict(facts=facts, files=files, archive=archive.relative_to(root).as_posix(), sha256=sha(archive))
    if args.record:
        with index.open("x", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, sort_keys=True, indent=2)
            f.write("\n")
    need(json.loads(index.read_bytes()) == data, "evidence drift")
    print("G0_REVIEW_MATCH", len(files), "files;", len(facts["op8"]["records"])+len(facts["op9"]["records"]),
          "independent runs; per mode 18674 INT32 and 234 bindings; gate=HOLD")
    print("archive",sha(archive))
    print("index",sha(index))


if __name__ == "__main__":
    main()
