"""Create a self-contained offline review archive and replay its git delta in a temporary index."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
BASE = "9eddeb95ffa81ac9a63c14e2d0d5f3dd5a117d76"
D = ROOT / "build/w3-asr"
REP = ROOT / "reports/P7-003/20261212-w3-asr"
PL = ROOT / "artifacts/local/W3-P1-9eddeb9"


def git(*args, env=None):
    return subprocess.check_output(["git", *args], cwd=ROOT, env=env)


def need(ok, what):
    if not ok:
        raise ValueError(what)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def put(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)


def pack():
    rev = git("rev-parse", "HEAD").decode().strip()
    need(not git("status", "--porcelain"), "package only a clean snapshot")
    folder = ROOT / "artifacts/local" / ("W3-ASR-" + rev[:7])
    outer = folder / "W3-ASR.zip"
    out = folder / "W3-ASR"
    out.mkdir(parents=True)
    patch = out / "W3-ASR.patch"
    git("diff", "--binary", "--output=" + str(patch), BASE, rev)
    idx = D / (rev + ".index")
    need(not idx.exists(), "use a new temporary Git index")
    env = dict(os.environ, GIT_INDEX_FILE=str(idx))
    git("read-tree", BASE, env=env)
    git("apply", "--cached", "--check", patch, env=env)
    git("apply", "--cached", patch, env=env)
    need(git("write-tree", env=env) == git("rev-parse", "HEAD^{tree}"), "patch replay")
    record = json.loads((REP / "snapshot.json").read_bytes())
    for name, digest in record["inputs"].items():
        need(sha(ROOT / name) == digest, name)
    for name, digest in record["git_blob_sha256"].items():
        need(hashlib.sha256(git("show", rev+":"+name)).hexdigest() == digest, name)
    for d, src in (("candidate", "fat"), ("rollback", "rollback")):
        for name in ("BOOT.BIN", "boot.scr", "image.ub"):
            put(D / "sd-w3" / src / name, out / d / name)
    for name in ("navigator_w3_p1.bit", "w3_100mhz.xsa", "manifest.json"):
        put(PL / name, out / "platform" / name)
    put(D / "sd-w3/optional/asr_stock_ccf_observer.ko", out / "optional/asr_stock_ccf_observer.ko")
    put(REP / "board-guide.md", out / "README.md")
    put(ROOT / "docs/spec/implementation/NAVIGATOR_W3_ASR_PREFLIGHT.md", out / "evidence/spec.md")
    for p in sorted(REP.rglob("*")):
        if p.is_file():
            put(p, out / "evidence" / p.relative_to(REP))
    for src, name in [(D / "w3/src/LICENSE", "sherpa-LICENSE.txt"),
                      (D / "w3/deps/onnxruntime/LICENSE", "onnxruntime-LICENSE.txt"),
                      (D / "w3/deps/onnxruntime/ThirdPartyNotices.txt", "onnxruntime-ThirdPartyNotices.txt")]:
        put(src, out / "licenses" / name)
    for script, local in [("check_w3_asr_capture.py", "check_w3_asr_capture.py"),
                          ("verify_w3_asr_bundle.py", "verify_bundle.py")]:
        put(ROOT / "scripts/verification" / script, out / "host" / local)
    with tarfile.open(out / "ram.tar", "w", format=tarfile.USTAR_FORMAT) as tf:
        for p in sorted((D / "ram").rglob("*")):
            if not p.is_file():
                continue
            info = tarfile.TarInfo(p.relative_to(D).as_posix())
            info.size = p.stat().st_size
            info.mode = 0o700 if p.name in ("run-w3-asr.sh", "asr-sherpa-file", "w3-check-cores",
                                             "w3-ffn3-golden") else 0o600
            with p.open("rb") as fd:
                tf.addfile(info, fd)
    anchor = dict(revision=rev, base=BASE, patch_sha256=sha(patch), tree=git("rev-parse", "HEAD^{tree}").decode().strip(),
                  deployable=False, board_tested=False, active_owner=False, kernel_changed=False,
                  scope="offline cold-boot candidate and separately gated RAM tools")
    (out / "delivery.json").write_text(json.dumps(anchor, indent=2)+"\n", encoding="utf-8", newline="\n")
    items = sorted(p for p in out.rglob("*") if p.is_file())
    (out / "SHA256SUMS.txt").write_bytes("".join(
        f"{sha(p)}  {p.relative_to(out).as_posix()}\n" for p in items).encode())
    subprocess.run([sys.executable, "-B", out / "host/verify_bundle.py"], check=True, cwd=out)
    with zipfile.ZipFile(outer, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=5) as z:
        for p in sorted(out.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(folder).as_posix())
    with zipfile.ZipFile(outer) as z:
        need(not z.testzip(), "ZIP CRC")
        for entry in z.namelist():
            need(z.read(entry) == (folder / entry).read_bytes(), entry)
    sums = "".join(f"{sha(p)}  {p.relative_to(folder).as_posix()}\n"
                   for p in (outer, out / "ram.tar", patch, out / "SHA256SUMS.txt"))
    (folder / "DELIVERY.SHA256SUMS").write_bytes(sums.encode())
    print(folder, sums)


if __name__ == "__main__":
    pack()
