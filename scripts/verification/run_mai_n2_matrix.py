#!/usr/bin/env python3
"""Prepare or run one N2 public-API sequence on a single simulated N1 plane."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_mai_j2_link as linkrun

ROOT = linkrun.ROOT
SELF = "scripts/verification/run_mai_n2_matrix.py"
CALLER = "pl/tb/integration/mai_n2_matrix.c"
HOST = linkrun.HOST
CROSS = linkrun.CROSS
LABELS = ("ffn3", "out", "m17", "one_mv", "seam")
EXPECTED_PHYSICAL = {"ffn3": 1, "out": 1, "m17": 1, "one_mv": 1, "seam": 2}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def need(condition, why):
    if not condition:
        raise RuntimeError(why)


def transform_normal_bench(bee, folder):
    """Use N1's production-shaped fixture, removing only deliberate negative ACK."""
    tb = linkrun.bench(bee, folder, board=True, normal_n1=True)
    generated = tb.read_text(encoding="utf-8")
    invalid_read_note = "      // Deliberately invalid reads exist in this isolated BFM only."
    need(generated.count(invalid_read_note) == 1, "generated identity note drift")
    generated = generated.replace(invalid_read_note, "      // Normal N2 admission path: no deliberate invalid-address probes.")
    bad_ack = """        axil_write(MAI_REG_ACK_EPOCH_LO,ep); axil_write(MAI_REG_ACK_EPOCH_HI,0);
        axil_write(MAI_REG_ACK_GEN_LO,(gen>1 ? gen-1 : gen+1)); axil_write(MAI_REG_ACK_GEN_HI,0);
        check_reg(MAI_REG_DIRTY,32'h00f00000); axil_write(MAI_REG_ACK_COMMIT,MAI_ACK_KEY);
        check_reg(MAI_REG_CONTROL_RC,MAI_ERR_STALE_TAG);
        check_reg(MAI_REG_T_VALID,1);
        check(irq,"wrong ACK cleared IRQ");
"""
    need(generated.count(bad_ack) == 1, "generated N1 bench wrong-ACK block drift; preserve artifact and stop")
    generated = generated.replace(bad_ack, "")
    correct_ack = """        axil_write(MAI_REG_ACK_GEN_LO,gen); axil_write(MAI_REG_ACK_GEN_HI,0);
        check_reg(MAI_REG_DIRTY,32'h00f00000); axil_write(MAI_REG_ACK_COMMIT,MAI_ACK_KEY);"""
    need(generated.count(correct_ack) == 1, "expected one correct ACK commit after removing negative probe")
    generated = generated.replace(correct_ack,
                        "        axil_write(MAI_REG_ACK_GEN_LO,gen); axil_write(MAI_REG_ACK_GEN_HI,0);\n"
                        "        check_reg(MAI_REG_DIRTY,32'h00f00000); axil_write(MAI_REG_ACK_COMMIT,MAI_ACK_KEY);\n"
                        "        n2_ack_count=n2_ack_count+1;\n"
                        "        check(n2_ack_count==gen,\"ACK commit count/generation mismatch\");\n"
                        "        $display(\"N2_ACK_COMMIT generation=%0d count=%0d\",gen,n2_ack_count);")
    marker = "  logic [31:0] N1_BUILD_ID_READBACK;\n"
    need(generated.count(marker) == 1, "N1 identity declaration changed")
    generated = generated.replace(marker, marker + "  integer n2_ack_count=0;\n")
    old_end = '    $display("BEE2_RTL_COMPLETE tiles=%0d",seq-1);'
    need(generated.count(old_end) == 1, "N1 driver completion marker changed")
    generated = generated.replace(old_end,
                        '    check(seq-1==6 && n2_ack_count==6,"N2 expected six physical tiles and ACKs");\n'
                        '    $display("N2_ACK_COUNT total=%0d generations=1..6",n2_ack_count);\n' + old_end)
    need("gen>1 ? gen-1 : gen+1" not in generated and "wrong ACK cleared IRQ" not in generated and
         "j3_read_reject(" not in generated and "J3_WINDOW" not in generated and
         "Deliberately invalid reads exist" not in generated and
         generated.count("MAI_REG_ACK_COMMIT") == 1,
         "negative or duplicate ACK remained in generated N2 driver")
    tb.write_text(generated, encoding="utf-8", newline="\n")
    return tb


def prepare_worker(bee, folder, lock):
    src = bee / "ports/zynq/mai2"
    local = folder / "include"
    local.mkdir()
    for name in ("bee_freeze.h", "mai_v2.h"):
        rel = f"build/j2/generated/{name}"
        target = local / name
        shutil.copyfile(bee / rel, target)
        need(sha(target) == lock["generated_headers"][rel], f"generated Bee header mismatch: {rel}")
    sysroot = sp.check_output([CROSS, "-print-sysroot"], cwd=folder, text=True).strip()
    linux_headers = Path(sysroot).resolve() / "usr/include"
    need(sysroot and (linux_headers / "linux/ioctl.h").is_file(), "missing ARM Linux UAPI headers")
    common = [HOST, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-DMAI2_EXTERNAL_DRIVER",
              "-I", local, "-I", src, "-I", src / "linux", "-idirafter", linux_headers]
    adapter = src / "rtl/driver_adapter.c"
    adapter_obj = folder / "driver_adapter_n2.o"
    adapter_cmd = [*common, "-Dmai2_sim_tile=n2_adapter_sim_tile", "-c", adapter, "-o", adapter_obj]
    with (folder / "compile-adapter.log").open("xb") as log:
        sp.run(adapter_cmd, cwd=folder, stdout=log, stderr=sp.STDOUT, timeout=100, check=True)
    files = [src / name for name in ("mai2.c", "mai2_phys.c", "linux/bee_matrix2_core.c",
                                      "linux/bee_matrix2_ioctl_bridge.c")]
    exe = folder / "mai2-n2-matrix.exe"
    link_cmd = [*common, ROOT / CALLER, *files, adapter_obj, "-o", exe]
    with (folder / "compile-caller.log").open("xb") as log:
        sp.run(link_cmd, cwd=folder, stdout=log, stderr=sp.STDOUT, timeout=100, check=True)
    for rel, expected in lock["source_sha256"].items():
        if rel.startswith("ports/zynq/mai2/") or rel in ("tools/mai2.lock.json",):
            need(sha(bee / rel) == expected, f"Bee worker source changed while compiling: {rel}")
    return exe, [list(map(str, adapter_cmd)), list(map(str, link_cmd))]


def write_cases(folder, bee, handoff, table):
    constants = json.loads((linkrun.base.CONTRACT / "schema.json").read_bytes())["constants"]
    cases, jobs = {}, []
    for label in LABELS:
        data, a_path, b_path, gold, receipt = linkrun.fixture(label, handoff, table, constants)
        target = folder / "cases" / label
        target.mkdir(parents=True)
        a_bytes, b_bytes = a_path.read_bytes(), b_path.read_bytes()
        for name, value in (("A.bin", a_bytes), ("B.bin", b_bytes), ("C.bin", gold)):
            (target / name).write_bytes(value)
        logical = dict(op=data["op"], m=data["m"], k=data["k"], n=data["n"], za=data["za"],
                       physical=len(data["tiles"]), tiles=data["tiles"], receipt=receipt)
        (target / "case.json").write_text(json.dumps(logical, indent=2) + "\n", encoding="utf-8")
        need(logical["physical"] == EXPECTED_PHYSICAL[label], f"{label}: physical tile count differs")
        cases[label] = {"logical": logical,
                        "files_sha256": {p.name: sha(p) for p in sorted(target.iterdir())}}
        op = "GEMV" if data["op"] == "GEMV" else "GEMM"
        jobs.append(" ".join(map(str, (label, op, data["m"], data["k"], data["n"], data["za"],
                                       logical["physical"], target / "A.bin", target / "B.bin", target / "C.bin",
                                       target / "published.i32le"))))
    need(sum(EXPECTED_PHYSICAL.values()) == 6, "expected six physical generations")
    jobs_path = folder / "jobs.txt"
    jobs_path.write_text("\n".join(jobs) + "\n", encoding="ascii", newline="\n")
    return cases, jobs_path


def run_xsim(folder, bee, handoff, table, lock, exe, tb, cases, jobs_path):
    sim = linkrun.sim
    verified = linkrun.base.verify_inputs()
    inputs = sim.snapshot() | {SELF: sha(ROOT / SELF), CALLER: sha(ROOT / CALLER),
                               **{p: sha(ROOT / p) for p in linkrun.J3_RTL + [linkrun.J3_DRIVER]}}
    programs = {tool: shutil.which(tool) for tool in ("xvlog", "xelab", "xsim")}
    need(all(programs.values()), "XSim executables unavailable")
    rtl = sim.RTL + linkrun.J3_RTL
    commands = {
        "xvlog": [programs["xvlog"], "--sv", *[str(ROOT / p) for p in rtl], str(tb)],
        "xelab": [programs["xelab"], "--mt", "2", "--timescale", "1ns/1ps", "--override_timeunit",
                  "--override_timeprecision", "tb_mai_j2_fenced", "-s", "linked"],
        "xsim": [programs["xsim"], "linked", "--runall", "--onerror", "quit"],
        "caller": [str(exe), str(jobs_path), "6"],
    }
    for key in ("xvlog", "xelab"):
        linkrun.base.invoke(key, commands[key], folder, folder, 300)
    for gen in range(1, 7):
        (folder / f"t{gen}.go").touch(exist_ok=False)
    with (folder / "driver.log").open("xb") as log:
        proc = sp.Popen(commands["caller"], cwd=folder, stdout=log, stderr=sp.STDOUT)
        try:
            until = time.monotonic() + 20
            while not (folder / "t1.go").stat().st_size:
                need(proc.poll() is None and time.monotonic() < until, "C API did not submit first tile")
                time.sleep(.02)
            xlog = linkrun.base.invoke("xsim", commands["xsim"], folder, folder, 360)
            need(proc.wait(timeout=20) == 0, "public-API sequence caller failed")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    driver = (folder / "driver.log").read_text(encoding="utf-8")
    ack = re.findall(r"^N2_ACK_COMMIT generation=(\d+) count=(\d+)$", xlog, re.M)
    need(ack == [(str(i), str(i)) for i in range(1, 7)] and
         xlog.count("N2_ACK_COUNT total=6 generations=1..6") == 1 and
         xlog.count("BEE2_RTL_COMPLETE tiles=6") == 1 and "$finish called" in xlog and
         not re.search(r"(?im)^\s*(?:fatal:|error:)", xlog), "N2 guarded six-tile run incomplete")
    need(driver.count("N2_MATRIX_PASS logical=5 physical=6 generations=1..6 same_lease=1 op8=1 correct_ACKs=6 final_close=1 fallback=0") == 1,
         "worker did not confirm five logical results without fallback")
    need(linkrun.bind_n1(bee, handoff)[0] == table and linkrun.bind_n1(bee, handoff)[1] == lock and
         verified == linkrun.base.verify_inputs() and
         all(sha(ROOT / path) == digest for path, digest in inputs.items()), "inputs drifted during run")
    record = dict(deployable=False, hardware_executed=False, xsim_executed=True, status="PASS",
                  worker_lock=linkrun.N1_LOCK, worker_lock_sha256=linkrun.N1_LOCK_SHA,
                  worker_source_sha256=lock["source_sha256"], handoff_sha256=lock["link_sha256"],
                  generated_bench_sha256=sha(tb), caller_sha256=sha(ROOT / CALLER),
                  cases=cases, commands={key: list(map(str, value)) for key, value in commands.items()},
                  xsim_sha256=hashlib.sha256(xlog.encode()).hexdigest(),
                  logs_sha256={p.name: sha(p) for p in sorted(folder.glob("*.log"))},
                  limitations=["simulated PS, DDR, IRQ, cache and file transport",
                               "single-session public MAI2 API; test-only adapter close wrapper",
                               "not Linux UAPI/provider or physical DMA; no board measurements"])
    (folder / "result.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print("N2_MATRIX_XSIM_PASS logical=5 physical=6 generations=1..6 fallback=0", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--bee", type=Path, default=Path(r"D:\Github_Project\Bienenstock-J4-N2"))
    ap.add_argument("--link", type=Path, default=Path(r"D:\Github_Project\Bienenstock-J2-Link"))
    ap.add_argument("--prepare-only", action="store_true", help="compile and emit inputs, do not invoke XSim")
    ap.add_argument("--first-tile-probe", action="store_true",
                    help="after compile, stop at the public API's first tile wrapper before adapter/DUT")
    args = ap.parse_args()
    need(not args.first_tile_probe or args.prepare_only,
         "--first-tile-probe requires --prepare-only and never runs XSim")
    folder = args.out.resolve()
    allowed = [(ROOT / "build/n2-impl").resolve(), (ROOT / "build/j2-verify").resolve()]
    need(any(root in folder.parents and ROOT in root.parents for root in allowed) and not folder.exists(),
         "choose a fresh output directory under build/n2-impl or build/j2-verify")
    folder.mkdir(parents=True)
    for name in ("TMP", "TEMP", "TMPDIR"):
        os.environ[name] = str(folder)
    bee, handoff = args.bee.resolve(), args.link.resolve()
    table, lock = linkrun.bind_n1(bee, handoff)
    cases, jobs_path = write_cases(folder, bee, handoff, table)
    exe, compile_commands = prepare_worker(bee, folder, lock)
    tb = transform_normal_bench(bee, folder)
    need("gen>1 ? gen-1 : gen+1" not in tb.read_text(encoding="utf-8") and
         "wrong ACK cleared IRQ" not in tb.read_text(encoding="utf-8") and
         tb.read_text(encoding="utf-8").count("MAI_REG_ACK_COMMIT") == 1,
         "generated bench contains a negative or duplicate ACK")
    summary = dict(deployable=False, profile="N2 normal five-case sequence", xsim_executed=False,
                   cases=cases, job_file_sha256=sha(jobs_path), caller_sha256=sha(ROOT / CALLER),
                   generated_bench_sha256=sha(tb), executable_sha256=sha(exe),
                   worker_lock=linkrun.N1_LOCK, worker_lock_sha256=linkrun.N1_LOCK_SHA,
                   worker_start_head=lock["bee_start_head"], worker_observed_head=sp.check_output(
                       ["git", "-C", str(bee), "rev-parse", "HEAD"], text=True).strip(),
                   worker_source_sha256=lock["source_sha256"], generated_headers=lock["generated_headers"],
                   handoff_sha256=lock["link_sha256"], compile_commands=compile_commands,
                   ack_policy="remove exactly the single stale/future ACK attempt from generated N1 copy; one correct ACK per generation",
                   sequence=["fence_open once", "ffn3", "out", "m17", "one_mv", "seam K=2432+1"],
                   limitations=["compile-only when --prepare-only is set", "no XSim, hardware, Linux provider or real DMA in prepare-only"])
    if args.first_tile_probe:
        probe_env = dict(os.environ, N2_STOP_AT_FIRST_TILE="1")
        probe = sp.run([str(exe), str(jobs_path), "6"], cwd=folder, env=probe_env,
                       stdout=sp.PIPE, stderr=sp.STDOUT, text=True, timeout=20, check=False)
        (folder / "first-tile-probe.log").write_text(probe.stdout, encoding="utf-8", newline="\n")
        need(probe.returncode == 0 and
             len(re.findall(r"^N2_TILE_CONTROL generation=1 logical_job=1 logical_last=1 session_last=0$",
                            probe.stdout, re.M)) == 1 and
             "N2_EXECUTE_FAIL" not in probe.stdout and "N2_MATRIX_PASS" not in probe.stdout,
             "first public-API tile did not reach wrapper before adapter")
        summary.update(first_tile_probe=True, probe_exit_code=probe.returncode,
                       probe_log_sha256=sha(folder / "first-tile-probe.log"),
                       probe_contract="mai2_open/prepare_b/execute reached wrapper; test wrapper exited before adapter")
    (folder / "inputs.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("N2_MATRIX_PREPARE_PASS", flush=True)
    print(f"caller={exe}", flush=True)
    print(f"xsim_tb={tb}", flush=True)
    print(f"caller_sha256={sha(exe)}", flush=True)
    print(f"bench_sha256={sha(tb)}", flush=True)
    if args.first_tile_probe:
        print(f"first_tile_probe_log={folder / 'first-tile-probe.log'}", flush=True)
    if not args.prepare_only:
        run_xsim(folder, bee, handoff, table, lock, exe, tb, cases, jobs_path)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError, sp.SubprocessError) as exc:
        sys.exit(f"FAIL: {exc}")
