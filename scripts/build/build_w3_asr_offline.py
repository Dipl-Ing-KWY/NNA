"""Rebuild v0.6 file entry in a private Windows workspace. No downloads or board access."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
V = Path("D:/vivado/2025.2")
LOCK = json.loads((ROOT / "configs/toolchains/p1_003_runtime_sources.json").read_bytes())
SHAPES = {"fixed_projection_op_shapes": "25c353b6fa925f6a88388f74cbaf7620da40d56476521a749e272ab63233af88",
          "hal_projection_tables": "4293a5af2fe7e8e3abcabe8704362c057c8a483af179a767531a5ed073f8fe27",
          "host_projection_codec": "d823664d6631202cffd9ea34bba2009288a7dccce10ac9507aadea3621184bec",
          "matrix_job_nodes": "5a634ace5a5c0a768bc5de5bafd9337c5c7bfe0c7baf391d980dc6a1a0900554"}


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def check(p, digest):
    if sha(p) != digest:
        raise ValueError(f"mismatched input {p}")


def build(a):
    win = a.profile == "host"
    base = ROOT / "build/w3-asr" / a.profile
    host = a.cache / "host"
    downloads = host / "p1_003_downloads"
    src, gen, obj, tmp = [base / s for s in ("src", "generated", "obj", "tmp")]
    for d in (gen, tmp):
        d.mkdir(exist_ok=True, parents=True)
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), GIT_CEILING_DIRECTORIES=str(base))
    cmake = V / "tps/win64/cmake-3.24.2/bin/cmake.exe"
    tools = (host / "llvm-mingw-20260616/llvm-mingw-20260616-ucrt-x86_64/bin" if win else
             V / "gnu/aarch32/nt/gcc-arm-linux-gnueabi/bin")
    env["PATH"] = str(tools) + os.pathsep + env["PATH"]
    sdk = downloads / ("onnxruntime-win-x64-MD-Release-1.24.4" if win else "onnxruntime-linux-arm-1.24.4")
    if (sdk / "GIT_COMMIT_ID").read_text().strip() != LOCK["ort_commit"]:
        raise ValueError("ORT commit changed")
    lib = sdk / "lib" / ("onnxruntime.dll" if win else "libonnxruntime.so")
    check(lib, "8b695444d1a35ed0c8338b8c14438b3be5e0a3b222b88b1e7b4ce8753f135b50" if win else
          "33961681750ef47caf94aeb877a28891de0feefa36857d7ce299aeec6999f4b2")
    archive = downloads / LOCK["sherpa"]["file"]
    check(archive, LOCK["sherpa"]["sha256"])
    patches = ["fixed-ort-decode"] + (["mingw"] if win else [])
    files = [ROOT / f"third_party/patches/sherpa-onnx-v1.12.40-{p}.patch" for p in patches]
    provenance = {f.name: sha(f) for f in [archive, lib, *files]}
    stamp = base / "sources.json"
    if not stamp.exists():
        src.mkdir()
        with tarfile.open(archive) as tf:
            for m in tf:
                parts = PurePosixPath(m.name).parts[1:]
                if not m.isfile() or not parts:
                    continue
                if any(x in ("/", "..") or ":" in x or "\\" in x for x in parts):
                    raise ValueError(m.name)
                p = src.joinpath(*parts)
                p.parent.mkdir(parents=True, exist_ok=True)
                with tf.extractfile(m) as f, p.open("xb") as dst:
                    shutil.copyfileobj(f, dst)
        for f in files:
            subprocess.run(["git", "apply", "--no-index", "--whitespace=nowarn", "-"], cwd=src,
                           input=f.read_bytes().replace(b"\r\n", b"\n"), env=env, check=True)
        with (src / "CMakeLists.txt").open("a", encoding="utf-8") as f:
            f.write(f'\ninclude("{ROOT.as_posix()}/scripts/build/m4_sherpa_fixed_decode.cmake")\n')
        stamp.write_text(json.dumps(provenance, indent=2))
    if json.loads(stamp.read_bytes()) != provenance:
        raise ValueError("use a fresh source stage for a new toolchain or patch")
    for name, digest in SHAPES.items():
        dest = gen / (name + ".inc")
        if name == "matrix_job_nodes":
            subprocess.run([sys.executable, "-B", ROOT / "scripts/model_preparation/render_matrix_job_v1.py", dest],
                           env=env, check=True)
        else:
            shutil.copyfile(a.cache / "ps-harness-v06-20261212/runtime/arm/generated" / dest.name, dest)
        check(dest, digest)
    deps = host / ("p1_win" if win else "p1_arm") / "obj/_deps"
    paths = {n: deps / f"{n}-src" for n in ("eigen", "json", "kaldi_decoder", "kaldi_native_fbank",
                                             "kissfft", "kaldifst", "openfst", "simple-sentencepiece")}
    if win:
        compat = host / "m4_sherpa_fixed_win02"
        paths.update({"simple-sentencepiece": compat / "sbpe/simple-sentencepiece-0.7",
                      "kaldifst": compat / "kaldifst/kaldifst-1.8.0",
                      "openfst": compat / "openfst/openfst-1.8.5-2026-04-11"})
    paths["onnxruntime"] = sdk
    args = [cmake, "-S", src, "-B", obj, "-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={V.as_posix()}/Vivado/bin/ninja.exe",
            "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=ON", "-DFETCHCONTENT_FULLY_DISCONNECTED=ON",
            "-DFETCHCONTENT_UPDATES_DISCONNECTED=ON", f"-DASR_FIXED_GENERATED_DIR={gen.as_posix()}",
            f"-DASR_MATRIX_JOB_GENERATED_DIR={gen.as_posix()}"]
    for key, path in paths.items():
        local = base / "deps" / key
        if not local.exists():
            shutil.copytree(path, local, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        args.append(f"-DFETCHCONTENT_SOURCE_DIR_{key.upper()}={local.as_posix()}")
    for opt in ("USE_PRE_INSTALLED_ONNXRUNTIME_IF_AVAILABLE", "ENABLE_PORTAUDIO", "ENABLE_WEBSOCKET",
                "ENABLE_TTS", "ENABLE_SPEAKER_DIARIZATION", "ENABLE_BINARY", "BUILD_C_API_EXAMPLES"):
        args.append(f"-DSHERPA_ONNX_{opt}=OFF")
    if win:
        args += ["-DCMAKE_VS_PLATFORM_NAME=x64", "-DSHERPA_ONNX_USE_STATIC_CRT=OFF",
                 "-DCMAKE_CXX_FLAGS=-D_USE_MATH_DEFINES -fsized-deallocation"]
    else:
        args += ["-DCMAKE_SYSTEM_NAME=Linux", "-DCMAKE_SYSTEM_PROCESSOR=armv7l", "-DCMAKE_SKIP_RPATH=ON",
                 f"-DASR_ENABLE_{a.profile.upper()}_FFN3=ON"]
    for lang, compiler in zip(("C", "CXX"), ["clang", "clang++"] if win else ["arm-linux-gnueabihf-gcc",
                                                                            "arm-linux-gnueabihf-g++"]):
        args.append(f"-DCMAKE_{lang}_COMPILER={tools.as_posix()}/{compiler}.exe")
        if not win:
            args.append(f"-DCMAKE_{lang}_FLAGS=-mcpu=cortex-a9 -mfpu=neon -mfloat-abi=hard")
    for step, command in (("configure", args), ("build", [cmake, "--build", obj, "--parallel", str(a.jobs),
                                                           "--target", "asr-sherpa-file"])):
        log = base / (step + ".log")
        with log.open("wb") as fd:
            rc = subprocess.run(command, env=env, cwd=base, stdout=fd, stderr=subprocess.STDOUT).returncode
        if rc:
            print(log.read_text(errors="replace")[-2600:])
            raise SystemExit(rc)
    if win:
        for dll in ("onnxruntime.dll", "onnxruntime_providers_shared.dll"):
            shutil.copyfile(base / "deps/onnxruntime/lib" / dll, obj / "bin" / dll)
    exe = obj / "bin" / ("asr-sherpa-file.exe" if win else "asr-sherpa-file")
    data = exe.read_bytes()
    if any((word in data) != (a.profile == profile) for word, profile in
           ((b"/dev/asr-w3-ffn3", "w3"), (b"/dev/asr-w0-ffn3", "w0"))):
        raise ValueError("entry profile differs from intended backend")
    print(exe, sha(exe))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("profile", choices=["host", "w3", "w0"])
    p.add_argument("--cache", type=Path, required=True, help="read-only v0.6 build directory")
    p.add_argument("--jobs", type=int, default=6)
    build(p.parse_args())
