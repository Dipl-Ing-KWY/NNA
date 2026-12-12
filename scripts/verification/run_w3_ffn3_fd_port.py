"""Build and execute the real W3 Linux FD transport with injected HOST syscalls."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "reports/P7-001/20261201-u2-t5-byte-02"
FIXTURE_HASHES = {
    "p2.a.bin": "0bf74a4774196a8363057e8e89e73da4f7582cf82a2aa1ebf35b906b993c8a0c",
    "p2.b.bin": "3666fad16d5093df478272dabbde67d0745824bea90d5e17b090327bc1c8b8e3",
}
SOURCES = (
    "ps/pl_hal/linux_ffn3_matrix_port.cc",
    "ps/pl_hal/linux_w3_ffn3_fd.cc",
    "ps/pl_hal/matrix_job_backend.cc",
    "tests/ps_only/runtime/custom_op/test_w3_ffn3_fd_port.cc",
)
M5_IDENTITY_SOURCE = "tests/ps_only/runtime/custom_op/test_w3_m5_profile_identity.cc"
BINDING_FILES = SOURCES + ("tests/ps_only/runtime/custom_op/w3_fd_fixture.h", M5_IDENTITY_SOURCE,
                           "tests/ps_only/runtime/custom_op/test_w3_m5_admission.cc",
                           "tests/ps_only/runtime/custom_op/test_w3_m5_regs_order.cc",
                           "tests/ps_only/runtime/custom_op/w3_verification_criteria.md")
M5_ADMISSION_SOURCE = "tests/ps_only/runtime/custom_op/test_w3_m5_admission.cc"
M5_REGS_SOURCE = "tests/ps_only/runtime/custom_op/test_w3_m5_regs_order.cc"
M5_PROFILE_FILES = (
    "ps/driver/asr_w3_ffn3_profile.h", "ps/driver/asr_w3_admission.h", "ps/driver/Makefile",
    "ps/driver/asr_w0_ffn3_linux.c", "ps/driver/asr_matrix_w0_linux_owner.c",
    "ps/driver/asr_matrix_w0_regs.c", "ps/driver/asr_matrix_w0_submit_core.c",
)
SPEC = "docs/spec/implementation/NAVIGATOR_W3_ASR_PREFLIGHT.md"
CRITERIA = "build/w3-asr/verify/criteria.md"
CHECKED_IN_CRITERIA = "tests/ps_only/runtime/custom_op/w3_verification_criteria.md"
CRITERIA_SHA256 = "4e99978a1329963a576fad3ec1950182b784d7877f94db3b3e66984a6f79edf5"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run(command, cwd, out, stem, timeout=180):
    result = subprocess.run(command, cwd=cwd, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=timeout, check=False)
    (out / (stem + ".stdout.txt")).write_text(result.stdout, encoding="utf-8")
    (out / (stem + ".stderr.txt")).write_text(result.stderr, encoding="utf-8")
    (out / (stem + ".command.json")).write_text(
        json.dumps({"argv": [str(x) for x in command], "exit_code": result.returncode}, indent=2) + "\n",
        encoding="utf-8")
    if result.returncode:
        raise RuntimeError(f"{stem} failed with exit {result.returncode}; see {out}")
    return result


def mingw_linux_headers(out):
    linux = out / "host-uapi/linux"
    sys_dir = out / "host-uapi/sys"
    linux.mkdir(parents=True, exist_ok=True)
    sys_dir.mkdir(parents=True, exist_ok=True)
    (linux / "types.h").write_text(
        "#pragma once\n#include <stdint.h>\ntypedef uint32_t __u32; typedef uint64_t __u64; "
        "typedef uint8_t u8; typedef uint64_t u64;\n",
        encoding="utf-8")
    (linux / "ioctl.h").write_text(
        "#pragma once\n#define _IO(type,nr) (((unsigned)(type)<<8)|(unsigned)(nr))\n"
        "#define _IOR(type,nr,arg) (0x80000000u | ((unsigned)sizeof(arg)<<16) | "
        "((unsigned)(type)<<8) | (unsigned)(nr))\n"
        "#define _IOW(type,nr,arg) (0x40000000u | ((unsigned)sizeof(arg)<<16) | "
        "((unsigned)(type)<<8) | (unsigned)(nr))\n", encoding="utf-8")
    (sys_dir / "ioctl.h").write_text(
        "#pragma once\n#include <linux/ioctl.h>\n#include <errno.h>\n"
        "extern \"C\" inline int ioctl(int, unsigned long, ...) { errno = ENOSYS; return -1; }\n",
        encoding="utf-8")
    (linux / "errno.h").write_text("#pragma once\n#include <errno.h>\n", encoding="utf-8")
    return "-I" + str(linux.parent)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", type=Path, required=True)
    parser.add_argument("--run-id", default=None)
    args = parser.parse_args()
    cxx = args.cxx.resolve()
    if not cxx.is_file():
        parser.error(f"compiler does not exist: {cxx}")
    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = ROOT / "build/w3-asr/verify" / run_id
    if out.exists():
        parser.error(f"evidence directory already exists: {out}")
    out.mkdir(parents=True)
    for name, expected in FIXTURE_HASHES.items():
        if sha256(FIX / name) != expected:
            raise RuntimeError(f"pinned model fixture hash mismatch: {name}")
    if sha256(ROOT / SPEC) != "5faa05f34492e6a32ee645510a24a7127166f03dfef9c55107f7e131b2c120e2":
        raise RuntimeError("frozen spec SHA-256 mismatch")
    if (ROOT / CRITERIA).exists() and sha256(ROOT / CRITERIA) != CRITERIA_SHA256:
        raise RuntimeError("frozen independent criteria SHA-256 mismatch")
    if sha256(ROOT / CHECKED_IN_CRITERIA) != CRITERIA_SHA256:
        raise RuntimeError("checked-in verification criteria SHA-256 mismatch")
    render = [sys.executable, "-B", "scripts/model_preparation/render_matrix_job_v1.py",
              str(out / "matrix_job_nodes.inc")]
    run(render, ROOT, out, "render-matrix-job")
    flags = ["-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", "-pthread",
             "-DO_CLOEXEC=0x80000", "-DO_NOFOLLOW=0x20000",
             "-I" + str(out), mingw_linux_headers(out), "-Ips/include", "-Ips/driver",
             "-Ips/pl_hal", "-Ips/ort_custom_op"]
    host = out / ("w3_ffn3_fd_port_host.exe" if os.name == "nt" else "w3_ffn3_fd_port_host")
    run([str(cxx), *flags, "-static", *SOURCES, "-o", str(host)], ROOT, out, "host-build")
    execution = run([str(host), str(FIX / "p2.a.bin"), str(FIX / "p2.b.bin")],
                    ROOT, out, "host-execution", timeout=300)
    version = run([str(cxx), "--version"], ROOT, out, "compiler-version")
    m5_flags = ["-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", "-static",
                mingw_linux_headers(out), "-Ips/include", "-Ips/driver"]
    for profile, define in (("w0", []), ("w3", ["-DASR_W3_P1_LINUX"])):
        profile_binary = out / (f"m5_{profile}_profile_identity.exe" if os.name == "nt"
                                else f"m5_{profile}_profile_identity")
        run([str(cxx), *m5_flags, *define, M5_IDENTITY_SOURCE, "-o", str(profile_binary)],
            ROOT, out, f"m5-{profile}-identity-build")
        run([str(profile_binary)], ROOT, out, f"m5-{profile}-identity-execution")
    admission_binary = out / ("m5_admission.exe" if os.name == "nt" else "m5_admission")
    run([str(cxx), *m5_flags, M5_ADMISSION_SOURCE, "-o", str(admission_binary)],
        ROOT, out, "m5-admission-build")
    run([str(admission_binary)], ROOT, out, "m5-admission-execution")
    regs_binary = out / ("m5_regs_order.exe" if os.name == "nt" else "m5_regs_order")
    cxx_s = str(cxx)
    c_compiler = Path(cxx_s.replace("clang++.exe", "clang.exe").replace("clang++", "clang"))
    if not c_compiler.is_file():
        raise RuntimeError(f"matching C compiler does not exist: {c_compiler}")
    regs_object = out / "asr_matrix_w0_regs.w3-host.o"
    run([str(c_compiler), "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
         "-DASR_W3_P1_LINUX", mingw_linux_headers(out), "-Ips/include", "-Ips/driver",
         "-Ips/pl_hal", "-c", "ps/driver/asr_matrix_w0_regs.c", "-o", str(regs_object)],
        ROOT, out, "m5-regs-order-c-build")
    run([str(cxx), *m5_flags, "-DASR_W3_P1_LINUX", M5_REGS_SOURCE, str(regs_object),
         "-o", str(regs_binary)],
        ROOT, out, "m5-regs-order-build")
    run([str(regs_binary)], ROOT, out, "m5-regs-order-execution")

    make = shutil.which("mingw32-make") or shutil.which("make")
    kbuild_gate_results = {}
    if make:
        cases = (
            ("m5-w3-w0-conflict", ["ASR_W3_P1_LINUX=1", "ASR_W0_LINUX=1"],
             "cannot be enabled with ASR_W0_LINUX"),
            ("m5-w3-review-conflict", ["ASR_W3_P1_LINUX=1", "ASR_W0_REVIEW=1"],
             "cannot be enabled with ASR_W0_LINUX or ASR_W0_REVIEW"),
            ("m5-w3-external-module", ["ASR_W3_P1_LINUX=1", "KBUILD_EXTMOD=external",
                                       "ASR_W3_ATTEST_DIR=missing"],
             "requires boot-lifetime built-in state"),
            ("m5-w3-missing-attestation", ["ASR_W3_P1_LINUX=1"],
             "requires ASR_W3_ATTEST_DIR containing asr_w3_boot_attestation.h"),
        )
        for stem, variables, expected in cases:
            result = subprocess.run([make, "-f", "ps/driver/Makefile", *variables], cwd=ROOT,
                                    text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=30, check=False)
            (out / (stem + ".stdout.txt")).write_text(result.stdout, encoding="utf-8")
            (out / (stem + ".stderr.txt")).write_text(result.stderr, encoding="utf-8")
            (out / (stem + ".command.json")).write_text(json.dumps({
                "argv": [make, "-f", "ps/driver/Makefile", *variables],
                "exit_code": result.returncode, "expected_error": expected}, indent=2) + "\n",
                encoding="utf-8")
            output = result.stdout + result.stderr
            if result.returncode == 0 or expected not in output:
                raise RuntimeError(f"{stem} failed to reject configuration; see {out}")
            kbuild_gate_results[stem] = {"exit_code": result.returncode, "expected_error": expected}
    else:
        kbuild_gate_results["status"] = "BLOCKED: make executable unavailable"

    uses = {}
    for name in M5_PROFILE_FILES:
        text = (ROOT / name).read_text(encoding="utf-8")
        uses[name] = {"sha256": sha256(ROOT / name),
                      "identity_predicate_calls": text.count("asr_matrix_profile_identity_ok")}
    required_calls = {
        "ps/driver/asr_w0_ffn3_linux.c": 1,
        "ps/driver/asr_matrix_w0_linux_owner.c": 1,
        "ps/driver/asr_matrix_w0_regs.c": 1,
        "ps/driver/asr_matrix_w0_submit_core.c": 1,
    }
    missing_uses = [name for name, count in required_calls.items()
                    if uses[name]["identity_predicate_calls"] < count]
    if missing_uses:
        raise RuntimeError(f"M5 identity predicate missing from register/submit code: {missing_uses}")
    (out / "m5-profile-callsite-audit.json").write_text(json.dumps(uses, indent=2) + "\n",
                                                          encoding="utf-8")
    manifest = {
        "task": "P7-003/V06-08 W3-P1 host FD transport independent verification",
        "scope": "real shared Linux W3 FD transport and MatrixPort with injected host syscalls; no kernel, physical DMA, board or ASR audio",
        "run_id": run_id,
        "spec_sha256": sha256(ROOT / SPEC),
        "criteria_sha256": sha256(ROOT / CHECKED_IN_CRITERIA),
        "checked_in_criteria_sha256": sha256(ROOT / CHECKED_IN_CRITERIA),
        "fixture_sha256": {name: sha256(FIX / name) for name in FIXTURE_HASHES},
        "source_sha256": {name: sha256(ROOT / name) for name in BINDING_FILES},
        "m5_profile_sha256": {name: sha256(ROOT / name) for name in M5_PROFILE_FILES},
        "m5_kbuild_gate_results": kbuild_gate_results,
        "m5_register_submit_identity_callsite_counts": uses,
        "trusted_w3_boot_attestation": "absent in repository; full W3 M5 build not attempted",
        "compiler": version.stdout.splitlines()[0] if version.stdout else "unknown",
        "compiler_path": str(cxx),
        "binary_sha256": sha256(host),
        "exit_code": 0,
        "result": execution.stdout.strip(),
        "physical_dma": False,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"evidence": str(out), "result": manifest["result"],
                      "binary_sha256": manifest["binary_sha256"]}, indent=2))


if __name__ == "__main__":
    main()
