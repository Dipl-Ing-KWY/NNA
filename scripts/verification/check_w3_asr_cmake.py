"""Configure stage-only targets to verify combinatorial CMake gates without compiling a kernel."""
from pathlib import Path
import json
import os
import subprocess
from stage_w3_asr_inputs import need, ROOT

d = ROOT / "build/w3-asr"
results = {}
cmake = "D:/vivado/2025.2/tps/win64/cmake-3.24.2/bin/cmake.exe"
ninja = "D:/vivado/2025.2/Vivado/bin/ninja.exe"
env = dict(os.environ, TEMP=str(d / "host/tmp"), TMP=str(d / "host/tmp"))
for label, real, flags, expected in [
        ("default", "w3", [], ""),
        ("non_linux", "host", ["W3_FFN3"], "requires a Linux target"),
        ("legacy_conflict", "w3", ["W0_FFN3", "W3_FFN3"], "require separate builds"),
        ("hybrid_conflict", "w3", ["NAVIGATOR_HYBRID", "W3_FFN3"], "require separate builds")]:
    base = d / ("gate-" + label)
    src = base / "src"
    src.mkdir(exist_ok=True, parents=True)
    (src / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.21)\nproject(gates NONE)\n"
        "set(WIN32 OFF)\nset(CMAKE_SYSTEM_NAME " + ("Linux" if real == "w3" else "Windows") + ")\n"
        "add_library(sherpa-onnx-core STATIC stub.cc)\n"
        "add_library(nlohmann_json::nlohmann_json INTERFACE IMPORTED)\n"
        f'include("{ROOT.as_posix()}/scripts/build/m4_sherpa_fixed_decode.cmake")\n'
        'if(ASR_ENABLE_W3_FFN3 OR ASR_ENABLE_W0_FFN3 OR ASR_ENABLE_NAVIGATOR_HYBRID)\n'
        '  message(FATAL_ERROR "unexpected hardware mode")\nendif()\n'
        'message(FATAL_ERROR "observed all modes disabled")\n')
    cmd = [cmake, "-G", "Ninja", "-DCMAKE_MAKE_PROGRAM=" + ninja, "-S", src, "-B", base / "obj",
           "-DASR_MATRIX_JOB_GENERATED_DIR=" + (d / "w3/generated").as_posix()]
    proc = subprocess.run(cmd + [f"-DASR_ENABLE_{s}=ON" for s in flags], env=env,
                          cwd=base, capture_output=True, text=True, errors="replace")
    log = proc.stdout + proc.stderr
    (base / "gate.log").write_text(log)
    need(proc.returncode and (expected or "observed all modes disabled") in " ".join(log.split()), label)
    results[label] = expected or "observed all modes disabled"
(d / "cmake-gates.json").write_text(json.dumps(results, indent=2)+"\n", encoding="utf-8", newline="\n")
print(results)
