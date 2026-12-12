"""Link the two board-side helpers, audit ARM dependencies against the pinned FIT and stage RAM files."""
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from stage_w0_sd_review import fit_payloads
from stage_w3_asr_inputs import ROOT, need, sha, PIN

GNU = Path("D:/vivado/2025.2/gnu/aarch32/nt/gcc-arm-linux-gnueabi")
SYS = GNU / "cortexa9t2hf-neon-amd-linux-gnueabi"
BASE = ROOT / "build/w3-asr"
OUT = BASE / "ram"
LIBS = {"libstdc++.so.6": (SYS / "usr/lib/libstdc++.so.6",
                          "f189627c2ad2cbfb783aeec0b97e9fdf110d8531cd78890c45fe0d56f960027d"),
        "libgcc_s.so.1": (SYS / "lib/libgcc_s.so.1",
                          "f163a9f64905075ea8934147d0dd3eb16e7948456885e07a523b3d066b632521"),
        "libonnxruntime.so": (BASE / "w3/deps/onnxruntime/lib/libonnxruntime.so",
                              "33961681750ef47caf94aeb877a28891de0feefa36857d7ce299aeec6999f4b2")}

def cpio(blob):
    data = gzip.decompress(blob)
    i = 0
    while i < len(data):
        need(data[i:i+6] == b"070701", "ramdisk newc format")
        h = [int(data[i+6+j*8:i+14+j*8], 16) for j in range(13)]
        name = data[i+110:i+109+h[11]].decode()
        i = (i+110+h[11]+3) & ~3
        if name == "TRAILER!!!":
            return
        yield name, data[i:i+h[6]]
        i = (i+h[6]+3) & ~3
    raise ValueError("truncated ramdisk")


def arm(name):
    return GNU / "bin" / ("arm-linux-gnueabihf-" + name + ".exe")


def stage():
    OUT.mkdir()
    tmp = BASE / "w3/tmp"
    env = dict(os.environ, TMP=str(tmp), TEMP=str(tmp),
               PATH=str(GNU / "bin") + os.pathsep + os.environ["PATH"])
    for dep, (p, digest) in LIBS.items():
        need(sha(p.read_bytes()) == digest, dep)
        shutil.copyfile(p, OUT / dep)
    for f, h in PIN.items():
        data = (BASE / "inputs" / f).read_bytes()
        need(sha(data) == h, f)
        (OUT / f).write_bytes(data)
    shutil.copytree(BASE / "inputs/golden", OUT / "golden")
    shutil.copyfile(BASE / "w3/obj/bin/asr-sherpa-file", OUT / "asr-sherpa-file")
    flags = ["-O2", "-mcpu=cortex-a9", "-mfpu=neon", "-mfloat-abi=hard"]
    subprocess.run([arm("gcc"), *flags, "-std=c11", "-Werror", "-Wall", "tests/ps_only/runtime/w3_check_cores.c",
                    "-o", OUT / "w3-check-cores"], cwd=ROOT, env=env, check=True)
    subprocess.run([arm("g++"), *flags, "-std=c++17", "-Ips/pl_hal", "-Ips/include", "-Ips/driver",
                    "-Ips/ort_custom_op", "-I" + str(BASE / "w3/generated"), "-pthread",
                    "tests/ps_only/runtime/w3_ffn3_golden.cc", "ps/pl_hal/linux_ffn3_matrix_port.cc",
                    "ps/pl_hal/linux_w3_ffn3_fd.cc", "ps/pl_hal/matrix_job_backend.cc",
                    "-o", OUT / "w3-ffn3-golden"], cwd=ROOT, env=env, check=True)
    image = (BASE / "sd-w3/fat/image.ub").read_bytes()
    need(sha(image) == "d1a9094765992820d0eaff97ee9a446d337c3c1fe6087db4beb567abffbeb43b", "FIT")
    keys = {"libc.so.6", "libm.so.6", "libpthread.so.0", "ld-linux-armhf.so.3"}
    stock = {n.split("/")[-1]: d for n, d in cpio(fit_payloads(image)["ramdisk"]) if n in {"lib/"+x for x in keys}}
    need(stock.keys() == keys, "missing stock runtime")
    for name, blob in stock.items():
        (tmp / name).write_bytes(blob)
    targets = [OUT / s for s in ("asr-sherpa-file", "w3-check-cores", "w3-ffn3-golden", *LIBS)]
    entries = {}
    for p in targets + [tmp / n for n in sorted(stock)]:
        raw = p.read_bytes()
        data = subprocess.check_output([arm("readelf"), "-WhAdVl", p], env=env, text=True, errors="replace")
        need(raw[:6] == b"\x7fELF\x01\x01" and raw[18:20] == b"\x28\0" and "hard-float ABI" in data, p.name)
        interp = re.findall(r"Requesting program interpreter: ([^\]]+)", data)
        if p.name in ("asr-sherpa-file", "w3-check-cores", "w3-ffn3-golden"):
            need(interp == ["/lib/ld-linux-armhf.so.3"], "incorrect PT_INTERP")
        paths = re.findall(r"\((?:RPATH|RUNPATH)\).*?\[(.*?)\]", data)
        need(paths == (["$ORIGIN"] if p.name == "libonnxruntime.so" else []), "unexpected search path")
        needs = re.findall(r"\(NEEDED\).*?\[(.*?)\]", data)
        need(set(needs) <= keys | set(LIBS), str(needs))
        requirements = {}
        lib = None
        for line in data.splitlines():
            if "File: " in line:
                lib = line.split("File: ")[1].split()[0]
            if lib and "Name: " in line:
                requirements.setdefault(lib, []).append(line.split("Name: ")[1].split()[0])
        exports = re.findall(r"Index: +\d+ +Cnt: +\d+ +Name: (\S+)", data)
        entries[p.name] = dict(sha256=sha(raw), supplied_by="FIT" if p.parent == tmp else "RAM",
                               needed=needs, interp=interp, paths=paths, versions=sorted(exports), requires=requirements)
    for key, info in entries.items():
        for lib, names in info["requires"].items():
            missing = set(names) - set(entries[lib]["versions"])
            need(not missing, f"{key} lacks {lib} version nodes {missing}")
    receipt = {"artifacts": entries, "scope": "ELF32 ARM hard-float, dependencies and version nodes, no execution",
               "deployable": False, "board_tested": False, "kernel_changed": False}
    (BASE / "arm-audit.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    from check_w3_asr_capture import EXPECTED
    (OUT / "expected.stdout").write_bytes(EXPECTED.encode())
    (OUT / "expected.affinity").write_bytes(b"cpu=0 samples=4096 mismatches=0\ncpu=1 samples=4096 mismatches=0\n")
    sums = "".join(f"{sha(p.read_bytes())}  {p.relative_to(OUT).as_posix()}\n"
                   for p in sorted(OUT.rglob("*")) if p.is_file()).encode()
    (OUT / "RAM.SHA256SUMS").write_bytes(sums)
    shell = (ROOT / "scripts/run_w3_asr.sh.in").read_bytes().replace(b"\r\n", b"\n")
    need(shell.count(b"@MANIFEST@") == 1, "shell integrity anchor")
    script = OUT / "run-w3-asr.sh"
    script.write_bytes(shell.replace(b"@MANIFEST@", sha(sums).encode()))
    sh = Path("D:/Git/bin/sh.exe")
    subprocess.run([sh, "-n", script.as_posix()], check=True, env=env)
    for args in ([], ["--unknown"], ["--observe-only", "--approved-pair"]):
        refused = subprocess.run([sh, script.as_posix(), *args], cwd=OUT, env=env,
                                 capture_output=True, timeout=10)
        need(refused.returncode == 1 and (b"no default" in refused.stderr or
                                        b"unknown action" in refused.stderr), "unexpected shell default")
    for arg in ("--one-approved-ffn3", "--approved-pair", "--approved-trace-pair"):
        rejected = subprocess.run([sh, script.as_posix(), arg], cwd=OUT, env=env, capture_output=True, timeout=10)
        need(rejected.returncode == 1 and b"owner-off package" in rejected.stderr, "passive build must reject " + arg)
    print("OFFLINE ARM", len(entries), "ELF files, stock FIT runtime closure")


if __name__ == "__main__":
    stage()
