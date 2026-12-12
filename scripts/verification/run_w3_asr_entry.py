"""Exercise the actual v0.6 file entry with the HOST-only, injected Linux syscall fixture."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import time
import shutil

from run_w3_ffn3_fd_port import mingw_linux_headers
from stage_w3_asr_inputs import PIN, ROOT, TEXT, need, sha

BUILD = ROOT / "build/w3-asr"
IN = BUILD / "inputs"
HOST = BUILD / "host"
DEP = HOST / "deps"
MAIN = "ps/app/runtime/sherpa_file_main.cc"
ADAPTER = "tests/ps_only/runtime/w3_asr_fixture_factory.cc"
CPU = "model.int8.onnx"
W3 = "model.ffn3-only-custom-op.onnx"
SUMMARY = "ASR_W3_FFN3 b_loads=1 jobs=8 irq_retired=8 c_bytes=196608"
TARGET = f"transcript={TEXT}\ndecode_calls=8\nPASS sherpa file\n"


def host_build(cxx, out, env):
    include = mingw_linux_headers(out)
    # This file only lets the non-Linux compiler type-check the real syscall path.
    # No test uses that path. The selected factory replaces every call via W3TransportOps.
    sysdir = out / "host-uapi/sys"
    sysdir.mkdir(exist_ok=True)
    (sysdir / "ioctl.h").write_text(
        "#pragma once\n#include <linux/ioctl.h>\n#include <cstdlib>\n"
        "inline int ioctl(int, unsigned long, void*) { std::abort(); }\n"
        "#ifndef O_NOFOLLOW\n#define O_NOFOLLOW 0x20000\n#endif\n"
        "#ifndef O_CLOEXEC\n#define O_CLOEXEC 0x80000\n#endif\n", encoding="ascii")
    flags = [str(cxx), "-std=c++17", "-O2", "-static", "-fsized-deallocation", include,
             "-DNOMINMAX", "-D_USE_MATH_DEFINES", "-DASR_FIXED_ORT_DECODE",
             "-DASR_ENABLE_W3_FFN3_MODE", "-DASR_MATRIX_HOST_DEV", "-DFST_NO_DYNAMIC_LINKING",
             "-DSHERPA_ONNX_ENABLE_TTS=0", "-DSHERPA_ONNX_ENABLE_SPEAKER_DIARIZATION=0",
             "-DSHERPA_ONNX_ENABLE_DIRECTML=0", "-Dkiss_fft_scalar=float"]
    dirs = ["ps/app/runtime", "ps/app/audio", "ps/include", "ps/driver", "ps/pl_hal", "ps/ort_custom_op",
            HOST / "generated", HOST / "src", *[DEP / x for x in ("json/include", "kaldi_decoder",
            "kaldi_native_fbank", "kissfft", "kaldifst", "openfst/src/include", "eigen",
            "simple-sentencepiece", "onnxruntime/include")]]
    flags.extend("-I" + str(x) for x in dirs)
    transport = out / "transport.o"
    exe = out / "host-w3-test-only.exe"
    src = [MAIN, ADAPTER, "ps/pl_hal/host_projection_backend.cc", "ps/pl_hal/matrix_job_backend.cc",
           "ps/pl_hal/linux_ffn3_matrix_port.cc", "ps/ort_custom_op/fixed_projection_op.cc"]
    libs = [HOST / "obj/lib" / f"lib{x}.a" for x in ("asr-sherpa-fixed-decode", "sherpa-onnx-core",
            "kaldi-native-fbank-core", "kissfft-float", "kaldi-decoder-core", "sherpa-onnx-kaldifst-core",
            "ssentencepiece_core", "sherpa-onnx-fstfar", "sherpa-onnx-fst")]
    with (out / "compile.log").open("wb") as fd:
        for cmd in (flags + ["-Dmake_linux_w3_ffn3_fd_port=unused_linux_factory", "-c",
                             "ps/pl_hal/linux_w3_ffn3_fd.cc", "-o", transport],
                    flags + ["tests/ps_only/runtime/w3_ffn3_golden.cc", ADAPTER, transport,
                             "ps/pl_hal/linux_ffn3_matrix_port.cc", "ps/pl_hal/matrix_job_backend.cc",
                             "-o", out / "fixture-golden.exe"],
                    flags + src + [transport, "-Wl,--start-group", *libs,
                                   DEP / "onnxruntime/lib/onnxruntime.lib", "-Wl,--end-group", "-o", exe]):
            subprocess.run(cmd, check=True, env=env, cwd=ROOT, stdout=fd, stderr=subprocess.STDOUT)
    return exe


def smoke(cxx, archive, tag):
    need(re.fullmatch(r"entry-[a-zA-Z0-9-]+", tag), "new entry-NAME required")
    out = BUILD / tag
    out.mkdir()
    evidence = (archive / "build/ffn3-profile-run/result-final3/evidence.json").read_bytes()
    need(sha(evidence) == "6d929d8bbc1d5553cb3a673c7c43f94e7423766e8110e499145e2978d2064ed8", "audio oracle")
    dispatches = json.loads(evidence)["dispatch_records"]
    reference = [re.search(r"A_sha256=(\w+) Za=(\d+) C_sha256=(\w+)", s).groups() for s in dispatches]
    need(len(reference) == 8, "eight reference calls")
    for f, h in PIN.items():
        need(sha((IN / f).read_bytes()) == h, f)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ASR_", "W3_TEST_"))}
    env.update(TEMP=str(out), TMP=str(out), ASR_CPU_BENCH_THREADS="2",
               PATH=str(HOST / "obj/bin") + os.pathsep + os.environ["PATH"])
    for name in ("onnxruntime.dll", "onnxruntime_providers_shared.dll"):
        shutil.copyfile(HOST / "obj/bin" / name, out / name)
    need(sha((out / "onnxruntime.dll").read_bytes()) ==
         "8b695444d1a35ed0c8338b8c14438b3be5e0a3b222b88b1e7b4ce8753f135b50", "host ORT")
    exe = host_build(cxx, out, env)
    for fault in ("", "timeout", "short", "irq"):
        job = subprocess.run([out / "fixture-golden.exe", "--one-authorized-ffn3-job"], cwd=IN, capture_output=True,
                             env=dict(env, W3_TEST_FAULT=fault), timeout=20)
        need((job.returncode == 0) == (not fault), "golden exit " + fault)
        need(job.stdout == (b"" if fault else (IN / "golden/FFN3.c.i32le").read_bytes()), "golden C " + fault)
        (out / ("golden-" + (fault or "ok") + ".stderr")).write_bytes(job.stderr)
    default = HOST / "obj/bin/asr-sherpa-file.exe"
    report = {"scope": "Windows HOST. Real CLI, ORT, model, HAL, FD. Injected kernel and INT8 arithmetic.",
              "board_tested": False, "deployable": False, "historical_dispatches": sha(evidence),
              "default_sha256": sha(default.read_bytes()), "mock_sha256": sha(exe.read_bytes()), "cases": {}}
    def run(name, binary=exe, mode="W3_FFN3", model=W3, tokens="tokens.txt", audio="1.f32le",
            *, fault="", ok=False, trace=False, touched=True):
        args = [binary, mode, IN / model, IN / tokens, IN / audio if audio != "-" else "-"]
        extra = {"ASR_PROFILE_PROJECTION": "1", "ASR_PROFILE_STREAM": "1"} if trace else {}
        start = time.monotonic_ns()
        job = subprocess.run(args, cwd=out, env=dict(env, W3_TEST_FAULT=fault, **extra),
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=90)
        dt = time.monotonic_ns() - start
        for ext, raw in [("stdout", job.stdout), ("stderr", job.stderr)]:
            (out / (name + "." + ext)).write_bytes(raw)
        stdout = job.stdout.decode().replace("\r\n", "\n")
        stderr = job.stderr.decode(errors="replace")
        need(("HOST_ONLY_INJECTED_FD" in stderr) == touched, name + " unexpected open")
        need((job.returncode == 0) == ok and stdout == (TARGET if ok else ""), name + " CLI result")
        need(stderr.count(SUMMARY) == int(ok and touched), name + " retire counts")
        need(stderr.count("ASR_MATRIX_CUSTOM_OP_PROFILE ") == (8 if ok and touched and trace else 0), name + " trace")
        if ok:
            need(f"ASR_ORT_CONFIG intra_op_threads=2 fixed_backend={int(touched)}" in stderr, name + " ORT")
        if touched and ok:
            calls = re.findall(r"HOST_FD g=(\d+) za=(\d+) a=(\w+) c=(\w+)", stderr)
            need([int(g) for g, _, _, _ in calls] == list(range(1, 9)), "generations")
            need([(a, z, c) for _, z, a, c in calls] == reference, "full audio A, Za, or signed C differs")
            need(stderr.count("ASR_MATRIX_B_INIT_PROFILE ") == int(trace), "single B profile")
        report["cases"][name] = dict(exit=job.returncode, host_process_ns=dt, opened_fixture=touched,
                                     stdout_sha256=sha(job.stdout), stderr_sha256=sha(job.stderr))
    run("default-cpu", default, "CPU_ONLY", CPU, ok=True, touched=False)
    run("default-refuse", default, touched=False)
    run("selectable-cpu", mode="CPU_ONLY", model=CPU, ok=True, touched=False)
    run("w3", ok=True)
    run("w3-trace", ok=True, trace=True)
    # A shorter valid recording must not be rejected by the general entry's
    # regression-only eight-decode expectation. Check both invocations agree.
    sample = out / "short.f32le"
    sample.write_bytes((IN / "1.f32le").read_bytes()[:40960*4])
    result = []
    for mode, model in [("CPU_ONLY", CPU), ("W3_FFN3", W3)]:
        job = subprocess.run([exe, mode, IN / model, IN / "tokens.txt", sample], cwd=out,
                             env=env, capture_output=True, timeout=90)
        (out / ("short-" + mode + ".stdout")).write_bytes(job.stdout)
        (out / ("short-" + mode + ".stderr")).write_bytes(job.stderr)
        need(job.returncode == 0, "variable-length input " + mode)
        result.append(job.stdout)
    count = int(re.search(rb"decode_calls=(\d+)", result[0])[1])
    need(0 < count < 8 and result[0] == result[1] and
         f"b_loads=1 jobs={count} irq_retired={count} c_bytes={count*24576}".encode() in job.stderr,
         "dynamic retirement count")
    report["short_audio_decodes"] = count
    run("legacy-selector", mode="W0_FFN3", touched=False)
    run("bad-graph", model=CPU, touched=False)
    run("bad-tokens", tokens="1.f32le", touched=False)
    run("stdin", audio="-", touched=False)
    for fault in ("open", "identity", "timeout", "status", "irq", "short"):
        run("fail-" + fault, fault=fault)
    report.update(result="PASS", transcript=TEXT, calls=8, all_dispatch_sha256_matched=True, golden_cases=4)
    (out / "result.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                                     encoding="utf-8", newline="\n")
    print("HOST PASS", len(report["cases"]), "entry cases")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", type=Path, required=True)
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--name", default="entry-check")
    a = p.parse_args()
    smoke(a.cxx, a.archive, a.name)
