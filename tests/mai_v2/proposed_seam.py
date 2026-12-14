"""Reproduce the review-only K/Bpanel seam proposal outside the J1.2 bundle."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "contracts" / "mai_v2"
REVIEWED = "0d9af9717a1dda8f95576d53a1ab289d64a137c766fa86fb0d516dbf79fcd4be"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fp32(value):
    return int(struct.unpack("<f", struct.pack("<f", value))[0])


def i64(value):
    return struct.unpack("<q", struct.pack("<q", value))[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="new directory outside the reviewed bundle")
    args = parser.parse_args()
    raw = (BASE / "schema.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == REVIEWED, "different review baseline")
    c = json.loads(raw)["constants"]
    k, n, za = 2433, 17, 131
    block, width, beat = c["MAX_K"], c["PANEL_COLS"], c["BEAT_BYTES"]
    require((block, width, beat) == (2432, 16, 8), "review profile")
    old = (BASE / "golden/split_all/c.i32le").read_bytes()
    old_values = struct.unpack("<%di" % (33 * 193), old)
    old_max = max(map(abs, old_values))
    require(old_max == 575936 and all(fp32(x) == x for x in old_values), "split_all")
    a = bytes(k - 2) + bytes([255, 132])
    b = [[0] * n for _ in range(k)]
    for q in range(1, 2431):
        b[q][0] = -128
    b[0][0], b[2431][0], b[2432][0] = -127, 127, 2
    for q, x, y in ((0, 7, -5), (2431, -3, 2), (2432, 9, -11)):
        b[q][15], b[q][16] = x, y

    def dot(lo, hi):
        return [i64(sum((a[q] - za) * b[q][j] for q in range(lo, hi))) for j in range(n)]

    def pad(payload):
        return payload + bytes(-len(payload) % beat)

    files = {"a.u8": a, "b.i8": bytes(x & 255 for row in b for x in row)}
    partials = []
    for t, (lo, hi) in enumerate(((0, block), (block, k))):
        p = dot(lo, hi)
        partials.append(p)
        prefix = f"t{t:03d}/"
        files[prefix + "a.bin"] = pad(a[lo:hi])
        packed = bytes(b[q][j] & 255 if j < n else 0
                       for col in range(0, n, width) for q in range(lo, hi)
                       for j in range(col, col + width))
        files[prefix + "b.bin"] = packed
        files[prefix + "c.bin"] = pad(struct.pack("<17i", *p))
        for j in range(n):
            col = packed[(j // width) * (hi - lo) * width + j % width::width][:hi - lo]
            got = sum((av - za) * bv for av, bv in
                      zip(a[lo:hi], struct.unpack(f"<{hi - lo}b", col), strict=True))
            require(got == p[j], "repacked column")
    total = [i64(x + y) for x, y in zip(*partials, strict=True)]
    require(total == dot(0, k), "unsplit result")
    for row, (x, y, z) in zip([*partials, total],
                              [(40778625, -1289, 903), (2, 9, -11), (40778627, -1280, 892)],
                              strict=True):
        require(row == [x] + [0] * 14 + [y, z], "exact signed result")
    files["c.i32le"] = struct.pack("<17i", *total)
    aliases = [fp32(row[0]) for row in (*partials, total)]
    require(aliases == [40778624, 2, 40778628], "binary32 negative control")
    result = dict(status="proposal_only_outside_j1.2", reviewed_schema_sha256=REVIEWED,
                  existing_split_all=dict(elements=len(old_values), max_abs=old_max, exact_fp32=True),
                  m=1, k=k, n=n, za=za, op="GEMV", k_lengths=[block, 1],
                  partials_i32=partials, final_i32=total, column0_fp32_roundtrip=aliases,
                  files={key: dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                         for key, data in sorted(files.items())})
    if args.out:
        dest = args.out.resolve()
        require(not dest.is_relative_to(BASE.resolve()), "preserve J1.2 bundle")
        dest.mkdir(parents=True, exist_ok=False)
        for key, data in files.items():
            (dest / key).parent.mkdir(exist_ok=True)
            (dest / key).write_bytes(data)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
