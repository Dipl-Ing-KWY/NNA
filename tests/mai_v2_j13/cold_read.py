"""Read a pinned J1.3 ZIP using only local validators and an isolated scratch folder."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]


def require(condition, label):
    if not condition:
        raise ValueError(label)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unpack(path, dst, pins):
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == pins.sha256, "archive SHA-256")
        f.seek(0)
        with zipfile.ZipFile(f) as z:
            names = z.namelist()
            require(len(names) == len({n.casefold() for n in names}), "duplicate ZIP member")
            manifest = z.read("manifest.json")
            require(sha(manifest) == pins.manifest, "manifest SHA-256")
            m = json.loads(manifest)
            require(m["deployable"] is False and m["status"] == "J1_CANDIDATE"
                    and m["version"] == "2.0.0-j1.3", "wrong candidate")
            require(m["schema_sha256"] == pins.schema == m["files"]["schema.json"], "schema binding")
            require(set(names) == set(m["files"]) | {"manifest.json"}, "member set")
            for name in names:
                require(re.fullmatch(r"[a-zA-Z0-9._/-]+", name)
                        and not {"", ".", ".."}.intersection(name.split("/")), "unsafe member")
                raw = z.read(name)
                require(sha(raw) == (pins.manifest if name == "manifest.json" else m["files"][name]),
                        "payload " + name)
                p = dst / name
                require(p.resolve().is_relative_to(dst), "escaped path")
                p.parent.mkdir(parents=True, exist_ok=True)
                with p.open("xb") as out:
                    out.write(raw)
    return len(names)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    for pin in ("sha256", "schema", "manifest"):
        parser.add_argument("--" + pin, required=True, help="expected lowercase SHA-256 from the handoff")
    args = parser.parse_args()
    scratch = ROOT / "build" / "j13-cold"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as work:
        base = Path(work).resolve()
        count = unpack(args.zip, base, args)

        def execute(entry):
            p = subprocess.run([sys.executable, "-I", "-B", ROOT / entry, "--bundle", base],
                               cwd=ROOT, timeout=300, check=True, stdout=subprocess.PIPE)
            return p.stdout.replace(b"\r\n", b"\n")

        proof = execute("tests/mai_v2_j13/verify.py")
        require(("schema_sha256=" + args.schema).encode() in proof, "independent validation digest")
        protocol = execute("tests/mai_v2_j13/protocol_model.py")
        report = json.loads(protocol)
        require(report["schema_sha256"] == args.schema, "protocol digest")
        consumers = execute("tests/mai_v2/consumers.py")
        c = json.loads(consumers)
        require(c["c"] == "C_OK " + args.schema and c["sv"] == "SV_OK " + args.schema,
                "consumer identity")
        index = json.loads((base / "golden/index.json").read_bytes())
        out = dict(status="PASS", deployable=False, version="2.0.0-j1.3",
                   archive_sha256=args.sha256, schema_sha256=args.schema,
                   manifest_sha256=args.manifest, files=count,
                   arithmetic_cases=len(index["cases"]),
                   physical_tiles=sum(len(t["tiles"]) for t in index["cases"]),
                   controls=len(report["records"]), physical_traces=len(report["physical"]),
                   requests=len(report["requests"]), protocol_report_sha256=sha(protocol),
                   consumer_report_sha256=sha(consumers), c=c["c"], sv=c["sv"])
        print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
