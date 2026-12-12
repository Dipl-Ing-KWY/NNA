"""Build pinned sherpa with the P1 probe or the offline fixed Decode adapter."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile


ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "configs/toolchains/p1_003_runtime_sources.json"
PATCH = ROOT / "third_party/patches/sherpa-onnx-v1.12.40-zipformer2-ctc-custom-op.patch"
WINDOWS_PATCH = ROOT / "third_party/patches/sherpa-onnx-v1.12.40-mingw.patch"
FIXED_PATCH = ROOT / "third_party/patches/sherpa-onnx-v1.12.40-fixed-ort-decode.patch"
FIXED_CMAKE = ROOT / "scripts/build/m4_sherpa_fixed_decode.cmake"
FIXED_TABLES = ROOT / "scripts/model_preparation/generate_hal_projection_tables.py"
MATRIX_JOB_TABLE = ROOT / "scripts/model_preparation/render_matrix_job_v1.py"
FIXED_BUNDLE = ROOT / "model/prepared/20261123-navigator-8x8-reference"
OP = ROOT / "ps/ort_custom_op"
ARM_FLAGS = "-mcpu=cortex-a9 -mfpu=neon -mfloat-abi=hard"


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def archive(cache, entry):
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / entry["file"]
    if not path.exists():
        request = urllib.request.Request(entry["url"], headers={"User-Agent": "ASR-Accelerator-P1-003"})
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as output:
            temporary = Path(output.name)
            try:
                with urllib.request.urlopen(request, timeout=90) as source:
                    shutil.copyfileobj(source, output)
            except BaseException:
                output.close()
                temporary.unlink()
                raise
        try:
            if digest(temporary) != entry["sha256"]:
                raise ValueError(f"download SHA-256 mismatch: {path}")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    if digest(path) != entry["sha256"]:
        raise ValueError(f"cached SHA-256 mismatch: {path}")
    return path


def expand(path, destination):
    destination.mkdir()
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as source:
            source.extractall(destination)
    else:
        with tarfile.open(path) as source:
            for member in source:
                relative = PurePosixPath(member.name)
                if relative.is_absolute() or ".." in relative.parts or "\\" in member.name or ":" in member.name:
                    raise ValueError(f"unsafe archive member: {member.name}")
                target = destination.joinpath(*relative.parts)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isfile():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with source.extractfile(member) as content, target.open("xb") as out:
                        shutil.copyfileobj(content, out)
                # Upstream example symlinks are unused by these C API builds.
    [root] = destination.iterdir()
    return root


def apply_compatibility_edits(path, replacements):
    content = path.read_text(encoding="utf-8")
    for old, new in replacements:
        if content.count(old) != 1:
            raise ValueError(f"unexpected upstream source at {path}: {old}")
        content = content.replace(old, new, 1)
    path.write_text(content, encoding="utf-8", newline="\n")


def windows_dependencies(cache, lock, run):
    # Apply compiler-specific guards to working copies of the pinned sources.
    sbpe = expand(archive(cache, lock["simple_sentencepiece"]), run / "sbpe")
    apply_compatibility_edits(sbpe / "CMakeLists.txt", (
        ("if(NOT WIN32)\n  check_cxx_compiler_flag", "if(NOT MSVC)\n  check_cxx_compiler_flag"),
        ("if(WIN32)\n  # disable various warnings for MSVC", "if(MSVC)\n  # disable various warnings for MSVC"),
    ))
    kaldifst = expand(archive(cache, lock["kaldifst"]), run / "kaldifst")
    apply_compatibility_edits(kaldifst / "CMakeLists.txt", (
        ("if(WIN32)\n  set(disabled_warnings", "if(MSVC)\n  set(disabled_warnings"),
    ))
    apply_compatibility_edits(kaldifst / "kaldifst/csrc/basic-filebuf.h", (
        ("fseek(_M_file_, -c, SEEK_CUR)", "fseek(_M_file, -c, SEEK_CUR)"),
    ))
    openfst = expand(archive(cache, lock["openfst"]), run / "openfst")
    apply_compatibility_edits(openfst / "CMakeLists.txt", (
        ("  add_compile_options(/bigobj)", "  if(MSVC)\n    add_compile_options(/bigobj)\n  endif()"),
        ("    target_compile_options(${target} PRIVATE /bigobj)",
         "    if(MSVC)\n      target_compile_options(${target} PRIVATE /bigobj)\n    endif()"),
    ))
    return {"SIMPLE-SENTENCEPIECE": sbpe, "KALDIFST": kaldifst, "OPENFST": openfst}


def build(args, run, record):
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    w0_ffn3_enabled = any(value in ("-DASR_ENABLE_W0_FFN3=ON",
                                    "-DASR_ENABLE_W0_FFN3:BOOL=ON")
                          for value in args.cmake_arg)
    record["source_lock_sha256"] = digest(LOCK)
    sources = [Path(__file__).resolve()]
    if args.fixed_ort:
        sources.extend((FIXED_PATCH, FIXED_CMAKE, FIXED_TABLES, FIXED_BUNDLE / "manifest.json"))
        if w0_ffn3_enabled:
            sources.append(MATRIX_JOB_TABLE)
        for rel in ("ps/include/asr_fixed_projection_backend.h", "ps/include/asr_warm_ipc.h", "ps/include/audio_types.h",
                    "ps/pl_hal/job_planner.h", "ps/pl_hal/job_planner.cc",
                    "ps/pl_hal/host_projection_backend.h", "ps/pl_hal/host_projection_backend.cc",
                    "ps/ort_custom_op/fixed_projection_op.h", "ps/ort_custom_op/fixed_projection_op.cc",
                    "ps/app/runtime/sherpa_adapter.h", "ps/app/runtime/sherpa_adapter.cc",
                    "ps/app/runtime/sherpa_file_main.cc",
                    "ps/app/runtime/inference_worker.h", "ps/app/runtime/inference_worker.cc",
                    "ps/app/audio/wave_queue.h", "ps/app/audio/wave_queue.cc",
                    "tests/ps_only/runtime/test_sherpa_fixed_decode.cc",
                    "docs/spec/implementation/M4_STDIN_STREAMING.md",
                    "docs/spec/implementation/M4_SHERPA_FIXED_DECODE.md"):
            sources.append(ROOT / rel)
        if w0_ffn3_enabled:
            for rel in ("ps/pl_hal/matrix_job_backend.h", "ps/pl_hal/matrix_job_backend.cc",
                        "ps/pl_hal/linux_ffn3_matrix_port.h", "ps/pl_hal/linux_ffn3_matrix_port.cc",
                        "ps/pl_hal/linux_ffn3_fd.cc", "scripts/model_preparation/derive_ffn3_only_model.py",
                        "reports/P7-003/20261204-v06-08-ffn3-fixed-audio/evidence.json"):
                sources.append(ROOT / rel)
    else:
        sources.extend((PATCH, OP / "pl_custom_op.cc", OP / "pl_custom_op.h"))
    record["source_sha256"] = {p.relative_to(ROOT).as_posix(): digest(p) for p in sources}
    source = expand(archive(args.cache_dir, lock["sherpa"]), run / "src")
    sdk = expand(archive(args.cache_dir, lock[args.target]), run / "sdk")
    if (sdk / "GIT_COMMIT_ID").read_text().strip() != lock["ort_commit"]:
        raise ValueError("unexpected ONNX Runtime SDK commit")
    windows = args.target == "windows-x64"
    toolchain = args.toolchain_bin.resolve()
    prefix = "clang" if windows else "arm-linux-gnueabihf-gcc"
    cxx = "clang++" if windows else "arm-linux-gnueabihf-g++"
    env = os.environ.copy()
    env["PATH"] = str(toolchain) + os.pathsep + env.get("PATH", "")

    def execute(name, *command, cwd=ROOT):
        argv = [str(part) for part in command]
        print(f"{name}: {run / (name + '.log')}", flush=True)
        with (run / (name + ".log")).open("wb") as log:
            completed = subprocess.run(argv, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
        record["commands"].append({"argv": argv, "cwd": str(cwd), "exit_code": completed.returncode})
        completed.check_returncode()

    execute("compiler", toolchain / f"{cxx}.exe", "--version")
    execute("apply_patch", "git", "apply", "--whitespace=nowarn",
            FIXED_PATCH if args.fixed_ort else PATCH, cwd=source)
    if args.fixed_ort:
        model_source = source / "sherpa-onnx/csrc/online-zipformer2-ctc-model.cc"
        if "run_with_context" not in model_source.read_text(encoding="utf-8"):
            raise ValueError("fixed Decode source patch was not applied")
        with (source / "CMakeLists.txt").open("a", encoding="utf-8") as cmake:
            cmake.write(f'\ninclude("{FIXED_CMAKE.as_posix()}")\n')
    if windows:
        execute("apply_windows_patch", "git", "apply", "--whitespace=nowarn", WINDOWS_PATCH, cwd=source)
        record["source_sha256"][WINDOWS_PATCH.relative_to(ROOT).as_posix()] = digest(WINDOWS_PATCH)
    configure = [
        args.cmake, "-S", source, "-B", run / "obj", "-G", "Ninja",
        f"-DCMAKE_MAKE_PROGRAM={args.ninja.resolve().as_posix()}",
        f"-DCMAKE_C_COMPILER={(toolchain / (prefix + '.exe')).as_posix()}",
        f"-DCMAKE_CXX_COMPILER={(toolchain / (cxx + '.exe')).as_posix()}",
        f"-DFETCHCONTENT_SOURCE_DIR_ONNXRUNTIME={sdk.as_posix()}",
        "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=ON",
        "-DSHERPA_ONNX_USE_PRE_INSTALLED_ONNXRUNTIME_IF_AVAILABLE=OFF",
    ]
    configure.extend(f"-DSHERPA_ONNX_ENABLE_{option}=OFF" for option in (
        "PORTAUDIO", "WEBSOCKET", "TTS", "SPEAKER_DIARIZATION", "BINARY"))
    configure.append("-DSHERPA_ONNX_BUILD_C_API_EXAMPLES=OFF")
    if args.fixed_ort:
        generated = run / "generated"
        generated.mkdir()
        for mode, name in (((), "hal_projection_tables.inc"),
                           (("--codec",), "host_projection_codec.inc"),
                           (("--adapter",), "fixed_projection_op_shapes.inc")):
            execute(f"generate_{name.removesuffix('.inc')}", sys.executable, FIXED_TABLES,
                    "--bundle", FIXED_BUNDLE, *mode, "--output", generated / name)
        record["generated"] = {path.name: digest(path) for path in generated.iterdir()}
        configure.append(f"-DASR_FIXED_GENERATED_DIR={generated.as_posix()}")
        if w0_ffn3_enabled:
            matrix_jobs = run / "matrix-job-generated"
            matrix_jobs.mkdir()
            execute("generate_matrix_job_nodes", sys.executable, MATRIX_JOB_TABLE,
                    matrix_jobs / "matrix_job_nodes.inc")
            record["generated"]["matrix_job_nodes.inc"] = digest(matrix_jobs / "matrix_job_nodes.inc")
            configure.append(f"-DASR_MATRIX_JOB_GENERATED_DIR={matrix_jobs.as_posix()}")
    else:
        configure.append(f"-DASR_POC_CUSTOM_OP_DIR={OP.as_posix()}")
    if windows:
        configure.extend(("-DCMAKE_VS_PLATFORM_NAME=x64", "-DSHERPA_ONNX_USE_STATIC_CRT=OFF",
                          "-DCMAKE_CXX_FLAGS=-D_USE_MATH_DEFINES -fsized-deallocation"))
        configure.extend(f"-DFETCHCONTENT_SOURCE_DIR_{package}={path.as_posix()}"
                         for package, path in windows_dependencies(args.cache_dir, lock, run).items())
    else:
        configure.extend(("-DCMAKE_SYSTEM_NAME=Linux", "-DCMAKE_SYSTEM_PROCESSOR=armv7l",
                          "-DCMAKE_SKIP_RPATH=ON",
                          f"-DCMAKE_C_FLAGS={ARM_FLAGS}", f"-DCMAKE_CXX_FLAGS={ARM_FLAGS}"))
    for entry in args.cmake_arg:
        configure.append(entry)
    execute("configure", *configure)
    targets = ("asr-sherpa-fixed-decode-replay", "asr-sherpa-file") if args.fixed_ort else ("sherpa-onnx-c-api",)
    execute("compile", args.cmake, "--build", run / "obj", "--parallel", args.jobs,
            "--target", *targets)
    lib_dir = run / "runtime"
    lib_dir.mkdir()
    if args.fixed_ort:
        names = tuple(target + (".exe" if windows else "") for target in targets)
    else:
        names = ("libsherpa-onnx-c-api.dll", "libsherpa-onnx-c-api.dll.a") if windows else ("libsherpa-onnx-c-api.so",)
    runtime = [next((run / "obj").rglob(name)) for name in names]
    if windows:
        runtime.extend((sdk / "lib").glob("*.dll"))
    else:
        runtime.append(sdk / "lib/libonnxruntime.so")
    for item in runtime:
        shutil.copyfile(item, lib_dir / item.name)
    record["artifacts"] = {item.name: digest(item) for item in sorted(lib_dir.iterdir())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, choices=("windows-x64", "linux-armhf"))
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--toolchain-bin", required=True, type=Path)
    parser.add_argument("--cmake", required=True, type=Path)
    parser.add_argument("--ninja", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--cache-dir", type=Path, default=ROOT / "build/host/p1_003_downloads")
    parser.add_argument("--cmake-arg", action="append", default=[], help="additional CMake configure option")
    parser.add_argument("--fixed-ort", action="store_true", help="build the offline fixed-projection Decode executable")
    args = parser.parse_args()
    run = args.output_dir.resolve()
    if ROOT / "build" not in run.parents or args.jobs < 1:
        parser.error("output-dir must be under project build/ and jobs must be positive")
    args.cmake = args.cmake.resolve(strict=True)
    run.mkdir(parents=True, exist_ok=False)
    record = {"target": args.target, "deployable": False, "status": "FAIL", "commands": []}
    if args.fixed_ort:
        record["mode"] = "offline_fixed_decode"
    try:
        build(args, run, record)
        record["status"] = "PASS"
    except (OSError, ValueError, StopIteration, subprocess.CalledProcessError) as exc:
        record["error"] = str(exc)
        print(exc, file=sys.stderr)
    finally:
        (run / "build_manifest.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return 0 if record["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
