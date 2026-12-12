"""Verify the extracted review pack locally, including executable modes inside ram.tar."""
from pathlib import Path
import hashlib
import tarfile


def require(ok, name):
    if not ok:
        raise ValueError(name)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest(blob):
    items = {}
    for line in blob.decode().splitlines():
        h, name = line.split("  ", 1)
        require(len(h) == 64 and name not in items and name, "manifest entry")
        items[name] = h
    return items


def verify(root):
    base = root / "SHA256SUMS.txt"
    items = manifest(base.read_bytes())
    blobs = {p.relative_to(root).as_posix(): sha(p.read_bytes()) for p in root.rglob("*")
             if p.is_file() and p != base}
    require(items == blobs, "unexpected, missing, or corrupt file")
    for f, h in {"candidate/BOOT.BIN": "dcb10cbfc5fa4381d521ef0056bb858cc4cf0d1e6ce1be7344855636693a0e5d",
                 "rollback/BOOT.BIN": "098eb883b51a82c3353b0214c771bc4fb2b2bd6bd0ab44ae3607d5449d0c9649",
                 "platform/navigator_w3_p1.bit": "4ddf144542ba5bdfa251ba91586ad0b6b7e77ff9d6a78d72618bf4f1ad070a7d",
                 "platform/w3_100mhz.xsa": "29ff9332e5561e1e8ab3d45c145f445d987ae08c724d7906e9eed387744e5d7d"}.items():
        require(items[f] == h, f)
    for f, h in [("boot.scr", "4c7ed60cad10872084bf727b2c9ab0eca9eab992635cf3abf67dfe7ed9cc7807"),
                 ("image.ub", "d1a9094765992820d0eaff97ee9a446d337c3c1fe6087db4beb567abffbeb43b")]:
        require(items["candidate/"+f] == items["rollback/"+f] == h, f)
    with tarfile.open(root / "ram.tar", "r:") as tf:
        data = {}
        for m in tf:
            require(m.isfile() and m.name.startswith("ram/") and m.name.count("/") <= 2 and
                    all(x and x not in (".", "..") and "\\" not in x and ":" not in x for x in m.name.split("/"))
                    and m.name[4:] not in data, "bad RAM archive")
            name = m.name[4:]
            if name in ("asr-sherpa-file", "w3-check-cores", "w3-ffn3-golden", "run-w3-asr.sh"):
                require(m.mode == 0o700, "exec permission")
            data[name] = tf.extractfile(m).read()
    sums, shell = data.pop("RAM.SHA256SUMS"), data.pop("run-w3-asr.sh")
    require(sha(sums).encode() in shell and b"@MANIFEST@" not in shell, "script pin")
    require(manifest(sums) == {n: sha(v) for n, v in data.items()}, "RAM manifest")
    require(b"/dev/asr-w3-ffn3" in data["asr-sherpa-file"] and
            all(s not in data["asr-sherpa-file"] for s in (b"HOST_ONLY_INJECTED_FD", b"/dev/asr-w0-ffn3")),
            "unexpected endpoint")
    print("OFFLINE integrity OK", len(items), "outer files,", len(data)+2, "RAM files, owner-off")


if __name__ == "__main__":
    verify(Path(__file__).resolve().parents[1])
