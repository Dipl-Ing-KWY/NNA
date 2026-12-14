#!/usr/bin/env python3
"""Offline physical build + native fixed XSA with the exact embedded bitstream."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess as sp
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_mai_j3 as hw

ROOT, TOP, sha, need = hw.ROOT, hw.TOP, hw.sha, hw.require
EXPORT = ROOT / "scripts/build/export_mai_j3.tcl"
REFINE = ROOT / "scripts/build/refine_mai_j3.tcl"
PACKAGE = Path(__file__).resolve()
NO_RUN = ("ERROR: [Common 17-69] Command failed: Unable to get BIT file from implementation run. "
          "Please ensure implementation has been run all the way through Bitstream generation. "
          "Aborting write_hw_platform..")
FILES = """ps_only.xsa vivado.log metrics.tsv routed_timing.rpt routed_utilization.rpt
routed_paths.rpt hierarchy.rpt drc.rpt clocks.rpt clock_interaction.rpt route.rpt
check_timing.rpt methodology.rpt cdc.rpt synth_timing.rpt placed_timing.rpt synth_utilization.rpt
j3_ps_summary.txt rtl.json routed.dcp command.json""".split()


def read(p):
    return json.loads(p.read_bytes())


def invoke(cwd, tcl):
    exe = shutil.which("vivado")
    need(exe, "Vivado 2025.2 required")
    tmp = cwd / "tmp"
    tmp.mkdir()
    cmd = [exe, "-mode", "batch", "-notrace", "-source", str(tcl)]
    hw.save(cwd / "command.json", dict(command=cmd, cwd=str(cwd), script=sha(PACKAGE),
                                       tcl=sha(tcl), template=sha(hw.SCRIPT)))
    with (cwd / "console.txt").open("xb") as f:
        sp.run(cmd, check=True, stdout=f, stderr=sp.STDOUT, cwd=cwd,
               env=dict(os.environ, TEMP=str(tmp), TMP=str(tmp)))


def implementation():
    # Keep the actual r03 source hashes reproducible. For fresh runs only,
    # split at the original final export; there is no managed impl_1 run.
    text = hw.SCRIPT.read_text()
    cut = "\nwrite_hw_platform -fixed -include_bit -file [file join $out $top.xsa]\n"
    loc = "set repo [file normalize [file join [file dirname [info script]] ../..]]"
    need(text.count(cut) == text.count(loc) == 1, "unexpected Vivado template")
    src = text.split(cut)[0].replace(loc, "set repo [file normalize [file join [pwd] ../../..]]")
    need(src.endswith("write_bitstream [file join $out $top.bit]"), "unexpected bitstream step")
    return (src + '\nputs "J3_IMPLEMENTED_OFFLINE_ONLY"\nclose_project\nexit\n').encode()


def bit_identity(data):
    # Xilinx .bit variable-length header. Only date and time can differ.
    pos = 0

    def take(n):
        nonlocal pos
        need(n >= 0 and pos + n <= len(data), "truncated binary")
        pos += n
        return data[pos-n:pos]

    def word():
        return struct.unpack(">H", take(2))[0]

    need(take(word()) == b"\x0f\xf0"*4 + b"\x00" and word() == 1, "bad bit header")
    fields = {}
    for key in "abcd":
        need(take(1) == key.encode(), "bad bit tag")
        fields[key] = take(word()).decode("ascii").removesuffix("\x00")
    need(fields["a"].startswith(TOP + ";") and fields["b"] == "7z020clg400", "bit identity")
    need(re.fullmatch(r"\d{4}/\d\d/\d\d", fields["c"]) and
         re.fullmatch(r"\d\d:\d\d:\d\d", fields["d"]), "bit timestamps")
    need(take(1) == b"e", "missing config data")
    length = struct.unpack(">I", take(4))[0]
    need(length > 0 and pos + length == len(data), "config data length")
    return dict(design=fields["a"], device=fields["b"], bytes=length,
                payload_sha256=hashlib.sha256(take(length)).hexdigest())


def routes(p):
    text = p.read_text()
    counts = []
    for key in ("routable nets", "fully routed nets", "nets with routing errors"):
        matches = re.findall(r"# of " + key + r"\.+\s*:\s*([0-9]+)\s*:", text)
        need(len(matches) == 1, "route count missing")
        counts.append(int(matches[0]))
    need(counts[0] == counts[1] > 0 and not counts[2], "incomplete route")
    return counts[0]


def verify_impl(folder):
    expected = read(folder / "rtl.json")
    need(hw.inputs() == expected, "different hardware sources")
    cmd = read(folder / "command.json")
    log = (folder / "vivado.log").read_text(errors="replace")
    errors = [s for s in log.splitlines() if s.startswith("ERROR:")]
    need("write_bitstream completed successfully" in log and "Vivado v2025.2" in log, "incomplete bit")
    recovered = cmd["script"] == sha(Path(hw.__file__))
    if recovered:
        need(errors == [NO_RUN] and log.index(NO_RUN) > log.index("write_bitstream completed successfully")
             and Path(cmd["command"][-1]).name == hw.SCRIPT.name, "not a recoverable export-only failure")
    else:
        tcl = folder / "implement.tcl"
        need(not errors and "J3_IMPLEMENTED_OFFLINE_ONLY" in log and
             tcl.read_bytes() == implementation() and sha(tcl) == cmd["tcl"] and
             sha(hw.SCRIPT) == cmd["template"] and sha(PACKAGE) == cmd["script"], "different flow")
    sums = {k: sha(folder/k) for k in FILES}
    if not recovered:
        sums["implement.tcl"] = sha(folder/"implement.tcl")
    sums["original/" + TOP + ".bit"] = sha(folder / (TOP + ".bit"))
    rows = (folder / "metrics.tsv").read_text().splitlines()
    metrics = {}
    for row in rows:
        stage, setup, hold = row.split()
        metrics[stage] = dict(wns_ns=float(setup), whs_ns=float(hold))
    need(len(rows) == 3 and list(metrics) == ["synth", "placed", "routed"], "missing stages")
    need(all(-1e4 < v < 1e4 for v in metrics["routed"].values()), "invalid slacks")
    return dict(status="OFFLINE_ONLY", deployable=False, production_build_allowlist=[],
                part="xc7z020clg400-2", top=TOP, vivado=log.splitlines()[1].lstrip("# "),
                sha256=sums, source_sha256=expected, timing=metrics, routed_nets=routes(folder/"route.rpt"),
                original_export_error=NO_RUN if recovered else None,
                path_slacks_nonnegative=min(metrics["routed"].values()) >= 0,
                critical_warnings=[s for s in log.splitlines() if s.startswith("CRITICAL WARNING:")])


def route_variant(folder):
    raw = verify_impl(folder)
    post = folder / "post"
    if not post.exists():
        return folder, raw
    need(post.resolve() == post and read(post/"input.json") == raw, "different post-route input")
    cmd = read(post/"command.json")
    need(cmd["script"] == sha(PACKAGE) and cmd["tcl"] == sha(REFINE) and
         cmd["template"] == sha(hw.SCRIPT), "different physopt script")
    log = (post/"vivado.log").read_text(errors="replace")
    need("ERROR:" not in log and "J3_POST_COMPLETE_OFFLINE_ONLY" in log and
         "write_bitstream completed successfully" in log, "incomplete physopt trial")
    rows = (post/"metrics.tsv").read_text().splitlines()
    slacks = {k:dict(wns_ns=float(s), whs_ns=float(h)) for k,s,h in (row.split() for row in rows)}
    need(len(rows) == 2 and list(slacks) == ["input","routed"] and slacks["input"] == raw["timing"]["routed"],
         "different input checkpoint timing")
    final = slacks["routed"]
    n = routes(post/"route.rpt")
    need(all(-1e4 < v < 1e4 for v in final.values()), "invalid slacks")
    keep = (final["whs_ns"] >= 0 and (final["wns_ns"] > slacks["input"]["wns_ns"] or
            (final["wns_ns"] >= 0 and slacks["input"]["whs_ns"] < 0)))
    names = [name for name in FILES if not name.startswith(("ps_only","synth_","placed_","j3_ps_","rtl."))]
    bound = {name:sha(post/name) for name in names}
    bound["original/" + TOP + ".bit"] = sha(post/(TOP+".bit"))
    raw["refinement"] = dict(selected=keep, script=sha(REFINE), input=sha(post/"input.json"),
                             sha256=bound, timing=slacks, route_nets=n)
    if not keep:
        return folder, raw
    raw["sha256"].update(bound)
    raw["routed_nets"] = n
    raw["timing"]["pre_refine"] = raw["timing"].pop("routed")
    raw["timing"]["routed"] = final
    raw["path_slacks_nonnegative"] = min(final.values()) >= 0
    raw["critical_warnings"] = [s for s in log.splitlines() if s.startswith("CRITICAL WARNING:")]
    return post, raw


def inspect(folder, *, extract=False):
    selected, data = route_variant(folder)
    data["artifact_dir"] = selected.relative_to(folder).as_posix()
    out = selected / "export"
    log = (out / "vivado.log").read_text(errors="replace")
    need("ERROR:" not in log and "J3_EXPORTED_DCP_OFFLINE_ONLY" in log and
         "write_bitstream completed successfully" in log and "Successfully created Hardware Platform" in log,
         "native export incomplete")
    cmd = read(out/"command.json")
    need(cmd["script"] == sha(PACKAGE) and cmd["tcl"] == sha(EXPORT) and
         cmd["template"] == sha(hw.SCRIPT), "export scripts changed")
    need(read(out/"input.json") == data, "post-route input drift")
    need(routes(out/"checkpoint_route.rpt") == data["routed_nets"], "checkpoint route changed")
    slacks = [line.split() for line in (out/"verify_slack.tsv").read_text().splitlines()]
    need([v[0] for v in slacks] == ["max", "min"], "slack order")
    data["checkpoint_slack_ns"] = dict(wns_ns=float(slacks[0][1]), whs_ns=float(slacks[1][1]))
    need(data["checkpoint_slack_ns"] == data["timing"]["routed"], "routed slack drift")
    xsa, bit = out/(TOP+".xsa"), out/(TOP+".bit")
    with zipfile.ZipFile(xsa) as z, zipfile.ZipFile(folder/"ps_only.xsa") as before:
        need(z.testzip() is None and len(z.namelist()) == len(set(z.namelist())), "XSA damaged")
        keys = [k for k in z.namelist() if k.lower().endswith(".bit")]
        need(keys == [bit.name], "expected one native bitstream")
        data["xsa_members"] = {n:hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()}
        for name in ("j3_ps.hwh", "ps7_init.c", "ps7_init.h", "ps7_init.tcl"):
            need(before.read(name) == z.read(name), "PS metadata drift " + name)
        blob = z.read(keys[0])
    data["configuration"] = bit_identity(blob)
    need(data["configuration"] == bit_identity((selected/bit.name).read_bytes()), "changed configuration")
    if extract:
        with bit.open("xb") as f:
            f.write(blob)
    need(bit.read_bytes() == blob, "external bit does not match XSA")
    data["sha256"].update({p.name:sha(p) for p in (bit, xsa)})
    for name in ("command.json", "vivado.log", "input.json", "verify_slack.tsv", "checkpoint_route.rpt"):
        data["sha256"]["export/"+name] = sha(out/name)
    data["export_scripts"] = {p.relative_to(ROOT).as_posix():sha(p) for p in (PACKAGE, EXPORT)}
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, help="record name under build/j3")
    op = parser.add_mutually_exclusive_group(required=True)
    op.add_argument("--build", action="store_true", help="fresh implementation and native export")
    op.add_argument("--recover", action="store_true", help="only for verified final impl_1 export failure")
    op.add_argument("--verify", action="store_true", help="read only")
    parser.add_argument("--refine", action="store_true", help="one post-route trial if path slacks fail")
    opt = parser.parse_args()
    need(not (opt.verify and opt.refine), "verify never runs implementation")
    need(re.fullmatch(r"[a-z][a-z0-9_-]{1,11}", opt.run), "invalid run")
    folder = ROOT / "build/j3" / opt.run
    need(ROOT.drive.upper() == "D:" and ROOT in folder.resolve().parents and
         folder.resolve() == folder and (folder/"export").resolve().parent == folder, "expected D: checkout")
    if opt.build:
        snapshot = hw.inputs()
        folder.mkdir(parents=True, exist_ok=False)
        hw.save(folder/"rtl.json", snapshot)
        script = folder/"implement.tcl"
        script.write_bytes(implementation())
        invoke(folder, script)
    if not opt.verify:
        before = verify_impl(folder)
        need(bool(before["original_export_error"]) == opt.recover, "wrong mode")
        need(not (folder/"post").exists() and not (folder/"export").exists(), "no directory reuse")
        if opt.refine and not before["path_slacks_nonnegative"]:
            post = folder / "post"
            post.mkdir()
            hw.save(post/"input.json", before)
            invoke(post, REFINE)
        selected, data = route_variant(folder)
        data["artifact_dir"] = selected.relative_to(folder).as_posix()
        out = selected/"export"
        out.mkdir()
        hw.save(out/"input.json", data)
        invoke(out, EXPORT)
        hw.save(folder/"hardware.json", inspect(folder, extract=True))
    data = inspect(folder)
    need(data == read(folder/"hardware.json"), "hardware evidence drift")
    print("J3_PACKAGE_OK", data["timing"], "deployable=false", sha(folder/"hardware.json"))


if __name__ == "__main__":
    main()
