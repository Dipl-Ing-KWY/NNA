"""Materialize hash-bound ASR inputs and independent M=32 INT32 references. Host only."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "reports/P7-001/20261201-u2-t5-byte-02"
TEXT = "重点呢想谈三个问题首先呢就是这一轮全球金融动荡的表现"
PIN = {"model.int8.onnx": "68c9c943840f7d9cf3e8a4970ba50f404feb5277f611fa82b7e72267786fa84a",
       "model.ffn3-only-custom-op.onnx": "206097c02794c8a597ef325aab332589485692e88a397abd5c3eb46a6a264bf4",
       "tokens.txt": "6fed8c6c248516f38e7faa19404b57413e8ce259f1cbc1fa4aebc86eac32fdfd",
       "1.f32le": "732d63891d961f0c1efa728a871f70f3e097e5c5c7c2b107a9662c97df725972"}
WAV = "30edbabea84ca4c076f5b43bb44495f436f6711319c32a200d3fc5c67c1fee1d"
GOLDEN = {"FFN3": "7a43e98330d44143f1725f88043c0c5b6a7670f2d8865105b8aefef1bf81ddcb",
          "OUT": "8c57825ce509ba9c142662fcc1e82ecfa6342996702629a348ff5a9cd71aaab6"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def need(ok, what):
    if not ok:
        raise ValueError(what)


def stage(model, archive):
    root = ROOT / "build/w3-asr/inputs"
    root.mkdir(parents=True, exist_ok=False)
    wav = model / "test_wavs/1.wav"
    need(sha(wav.read_bytes()) == WAV, "audio provenance")
    with wave.open(str(wav)) as f:
        need(f.getparams()[:4] == (1, 2, 16000, 82449), "PCM WAV properties")
        pcm = f.readframes(82449)
    normalized = b"".join(struct.pack("<f", s / 32768.0) for s, in struct.iter_unpack("<h", pcm))
    rewritten = archive / "build/ffn3-profile-run/result-final3"
    for name, digest in PIN.items():
        data = normalized if name == "1.f32le" else ((rewritten if "ffn3" in name else model) / name).read_bytes()
        need(sha(data) == digest, name)
        (root / name).write_bytes(data)
    refs = root / "golden"
    refs.mkdir()
    profile = json.loads((ROOT / "configs/model_preparation/matrix_job_v1_candidate.json").read_bytes())
    result = {}
    for idx, name, k, za in ((2, "FFN3", 640, 1), (1, "OUT", 2432, 114)):
        node, = [n for n in profile["nodes"] if n["node"] == name]
        a, b = [(FIX / f"p{idx}.{part}.bin").read_bytes() for part in "ab"]
        need(int((FIX / f"p{idx}.za.txt").read_text()) == za and sha(b) == node["b_sha256"], "raw B / Za")
        weights = np.frombuffer(b, np.int8).reshape(k, 192)
        packed = weights.reshape(k, 12, 16).transpose(1, 0, 2).tobytes()
        need(sha(packed) == node["panel_sha256"], "Bpanel-v1")
        activation = np.frombuffer(a, np.uint8).reshape(32, k).astype(np.int64)
        acc = (activation - za) @ weights.astype(np.int64)
        need(acc.min() >= -(1 << 31) and acc.max() < (1 << 31), "accumulator overflow")
        c = acc.astype("<i4").tobytes()
        need(len(c) == 24576 and sha(c) == GOLDEN[name], "mismatch against routed-design RTL regression fixture")
        payloads = {"a.u8": a, "b.i8": b, "bpanel.i8": packed, "c.i32le": c}
        for suffix, data in payloads.items():
            (refs / f"{name}.{suffix}").write_bytes(data)
        result[name] = dict(node=idx, K=k, Za=za, M=32, N=192, hp0_rd_expected=len(a)+11*8*k,
                            hp2_rd_expected=13*8*k, hp0_wr_expected=len(c), outputs=acc.size,
                            sha256={s: sha(d) for s, d in payloads.items()})
    receipt = dict(inputs=PIN, wav_sha256=WAV, sample_rate=16000, samples=82449,
                   transcript=TEXT, arithmetic="(uint8(A)-Za) @ int8(B), int64 oracle, checked int32 LE",
                   board_tested=False, deployable=False, golden=result)
    (root / "reference.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
                                         encoding="utf-8", newline="\n")
    print("PASS 82449 samples, FFN3 and OUT, 12288 independent INT32 references")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", type=Path, required=True)
    p.add_argument("--archive", type=Path, required=True)
    args = p.parse_args()
    stage(args.model, args.archive)
