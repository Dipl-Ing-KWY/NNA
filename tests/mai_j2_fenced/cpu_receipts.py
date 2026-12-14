"""Audit existing CPU receipts from disk without starting any service or inference."""
import hashlib, json, struct
from pathlib import Path

HERE = Path(__file__).resolve()
R = HERE.parents[2]
if (
    HERE != R / "tests/mai_j2_fenced/cpu_receipts.py"
    or not (R / "contracts/mai_v2_j13/schema.json").is_file()
):
    raise RuntimeError("Run from the NNA offline source file")
B = R.parent / "Bienenstock-J2"
L = R.parent / "Bienenstock-J2-Link"
A = R.parent / "ASR_Accelerator"
S = B / "build/drivers/lan-image-01/stream-01"
P = B / "build/drivers/lan-image-01/speech-01"
O = R / "reports/J2/20261214-platform-guard/cpu-receipts.json"
WH = "344f0fd162a0a8b0f6e9db1b4778388ea08d668ab8f146047ba929ebd6a7eca3"
AH = "a72c0b59fdba80850552af7991de07f9f4940846d2d70f0890eeb153c40f164b"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def hf(p):
    return sha(p.read_bytes())


def j(p):
    return json.loads(p.read_bytes())


def jl(p):
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def ck(x, m):
    if not x:
        raise ValueError(m)


def rd(x):
    return round(float(x), 3)


def wav(p):
    b = p.read_bytes()
    ck(b[:4] == b"RIFF" and b[8:12] == b"WAVE", "bad WAV")
    o = 12
    fmt = None
    ds = None
    while o + 8 <= len(b):
        t = b[o : o + 4]
        n = struct.unpack_from("<I", b, o + 4)[0]
        q = o + 8
        ck(q + n <= len(b), "truncated WAV")
        if t == b"fmt ":
            fmt = struct.unpack_from("<HHIIHH", b, q)
        if t == b"data":
            ds = n
            payload = b[q : q + n]
        o = q + n + (n & 1)
    ck(fmt is not None and ds is not None, "WAV chunks missing")
    tag, ch, rate, br, align, bits = fmt
    if tag == 65534:
        tag = struct.unpack_from("<H", b, 12 + 8 + 24)[0]
    ck(tag in (1, 3) and align and ds % align == 0, "unsupported WAV format")
    return payload, dict(
        format_tag=tag,
        channels=ch,
        rate_hz=rate,
        block_align=align,
        bits_per_sample=bits,
        frames=ds // align,
    )


def main():
    wp = L / "docs/j2/link/workload.json"
    w = j(wp)
    ck(hf(wp) == WH, "workload SHA mismatch")
    snap = w["snapshot"]
    ap = A / "build/host/p1_004_board_overlay/bundle/audio/10026684690566417990.wav"
    payload, wi = wav(ap)
    ck(hf(ap) == AH == w["audio"]["sha256"], "audio SHA mismatch")
    ck(
        wi["frames"] == w["audio"]["samples"] and wi["rate_hz"] == w["audio"]["rate"],
        "audio samples/rate mismatch",
    )
    ck(
        (wi["format_tag"], wi["channels"], wi["bits_per_sample"]) == (3, 1, 32),
        "expected mono IEEE float samples",
    )
    for name, h in snap.items():
        if (
            name.startswith(
                ("build/drivers/lan-image-01/stream-01/", "build/drivers/lan-image-01/speech-01/")
            )
            or name == "docs/Zynq_Streaming_Speech.md"
        ):
            ck(hf(B / name) == h, f"source snapshot mismatch: {name}")
    ck("Cpus_allowed_list:\t0-1" in (S / "owner-before.log").read_text(), "owner cpuset")
    models = {"asr": P / "pkg/model.int8.onnx", "tts": P / "pkg/zh_CN-huayan-x_low.onnx"}
    mh = {k: hf(v) for k, v in models.items()}
    ck(
        mh["asr"] == snap["build/drivers/lan-image-01/speech-01/pkg/model.int8.onnx"]
        and mh["tts"] == snap["build/drivers/lan-image-01/speech-01/pkg/zh_CN-huayan-x_low.onnx"],
        "model SHA mismatch",
    )
    bee = S / "bee-stream"
    bh = hf(bee)
    ck(bh == snap["build/drivers/lan-image-01/stream-01/bee-stream"], "bee-stream SHA mismatch")
    vp = S / "verified.json"
    ck(
        hf(vp) == "5da1e6497e618a4024ed89bf16e776f67e37fc39bfea39314715a2968fef0940",
        "verified rollup drift",
    )
    verified = {x["sid"]: x for x in j(vp)}
    specs = (("live1/session-1", 1), ("live1/session-2", 2), ("recovered/session-1", 9))
    sessions = []
    texts = []
    nt = 0
    for rel, sid in specs:
        d = S / rel
        ep, tp, rp = (d / x for x in ("events.jsonl", "trace.jsonl", "result.json"))
        ev, tr, res = jl(ep), jl(tp), j(rp)
        plan = next(x for x in w["sessions"] if x["sid"] == sid)
        ck(
            res["sid"] == sid and res["complete"] and res["stop_reason"] == "completed",
            f"session {sid} incomplete",
        )
        ck(
            res["provider"] == "cpu" and res["threads"] == 2 and res["pid"] == w["runtime"]["pid"],
            f"session {sid} CPU/PID/thread mismatch",
        )
        ck(
            res["recording_sha256"] == AH
            and res["asr_sha256"] == mh["asr"]
            and res["tts_sha256"] == mh["tts"],
            f"session {sid} input/model mismatch",
        )
        ck(
            res["first_exact"] and res["first_cer"] == 0.0,
            f"session {sid} first transcript mismatch",
        )
        th = sha(res["transcript"].encode())
        texts.append(th)
        sub = [x for x in tr if x.get("type") == "task.submit"]
        ck(len(sub) == plan["task_count"], f"session {sid} task count mismatch")
        nt += len(sub)
        states = {}
        for x in tr:
            if x.get("type") == "task.state" and x.get("task_id"):
                states.setdefault(x["task_id"], []).append(x)
        receipts = {x.get("task"): x for x in ev if x.get("task")}
        taskr = []
        for x in sub:
            tid = x["task_id"]
            st = states.get(tid, [])
            rec = receipts.get(tid)
            ck(x.get("ttl_ms") == plan["ttl_ms"] == 15000, f"session {sid} TTL mismatch")
            ck(
                st and st[-1].get("state") == "succeeded" and st[-1].get("resource") == "free",
                f"session {sid} task not succeeded/free",
            )
            ck(rec is not None, f"session {sid} missing event receipt")
            ms = (rec["end_ns"] - rec["start_ns"]) / 1e6
            ck(0 <= ms < 15000, f"session {sid} worker interval exceeded TTL")
            taskr.append(
                dict(terminal="succeeded", resource="free", ttl_ms=15000, worker_interval_ms=rd(ms))
            )
        ck(
            all(
                not x.get("loads", {}).get("asr", 0) and not x.get("loads", {}).get("tts", 0)
                for x in ev
            ),
            "event reload",
        )
        ck(
            all(not n for n in res.get("loads", {}).values())
            and all(not n for n in res.get("evictions", {}).values()),
            "model reload/eviction",
        )
        ck(res["cache_hits"] >= 1 and res["live_contexts"] == 0, "cache/context status")
        wins = [
            x
            for x in ev
            if x.get("action") in ("observe", "reobserve") and x.get("worker") == "asr"
        ]
        ck(wins, "ASR windows absent")
        asm = (wins[-1]["end_ns"] - wins[0]["start_ns"]) / 1e6
        ck(
            res["pl"] is None and len(ev) == len(wins) + 3 and ev[len(wins)]["action"] == "reuse",
            "unexpected scheduling",
        )
        ck(
            [e["samples"] for e in wins] == plan["samples"] and len(wins) >= 2,
            "window config mismatch",
        )
        ck(
            "".join(x["op"] for x in res["calls"]) == "B" + "C" * (len(wins) - 2) + "FTR",
            "CPU call order mismatch",
        )
        cursor = 0
        for i, (call, event) in enumerate(zip(res["calls"], wins)):
            ck(
                cursor == call["start"] == event["sample_offset"]
                and call["count"] == event["samples"] > 0,
                "sample gap or overlap",
            )
            end = cursor + call["count"]
            ck(
                sha(payload[4 * cursor : 4 * end]) == call["input_sha256"],
                "raw audio window hash mismatch",
            )
            ck(
                bool(call["output_bytes"]) == (i == len(wins) - 1),
                "intermediate transcript exposure",
            )
            cursor = end
        ck(cursor == wi["frames"], "incomplete utterance")
        ck(abs(asm - plan["asr_span_ms"]) < 0.001, "primary time mismatch")
        tts = next(x for x in ev if x.get("action") == "synthesize")
        rb = next(x for x in ev if x.get("action") == "verify")
        elapsed = float(res["elapsed_ms"])
        audio_ms = wi["frames"] * 1000 / wi["rate_hz"]
        outside = elapsed - asm
        allowed = elapsed / 2 - outside
        sp = asm / allowed if allowed > 0 else None
        tts_span = (tts["end_ns"] - tts["start_ns"]) / 1e6
        readback_span = (rb["end_ns"] - rb["start_ns"]) / 1e6
        ck(
            abs(tts_span - plan["tts_ms"]) < 0.001
            and abs(readback_span - plan["readback_ms"]) < 0.001,
            "non-ASR span mismatch",
        )
        ck(
            elapsed == plan["warm_elapsed_ms"]
            and abs(res["connect_ms"] - plan["connect_ms"]) < 0.001,
            "elapsed or SSH mismatch",
        )
        v = verified.get(sid)
        ck(
            v
            and v["tasks"] == len(sub)
            and abs(float(v["asr_ms"]) - asm) < 1
            and abs(float(v["elapsed_ms"]) - elapsed) < 1,
            f"verified summary mismatch {sid}",
        )
        sessions.append(
            dict(
                sid=sid,
                path=rel,
                window_ms=plan["window_ms"],
                evidence_sha256={
                    x: hf(d / x) for x in ("events.jsonl", "trace.jsonl", "result.json")
                },
                tasks=dict(
                    submitted=len(sub),
                    succeeded_and_free=len(taskr),
                    ttl_ms=15000,
                    reloads=0,
                    receipts=taskr,
                ),
                asr_windows=[
                    dict(
                        action=x["action"],
                        samples=x["samples"],
                        sample_offset=x["sample_offset"],
                        source_sha256=x["source_sha256"],
                        output_sha256=x["output_sha256"],
                        worker_ms=rd(x["run_ms"]),
                    )
                    for x in wins
                ],
                first_transcript_sha256=th,
                timing_ms=dict(
                    asr_span=rd(asm),
                    connection_setup=rd(res["connect_ms"]),
                    tts_event=rd(tts_span),
                    readback_event=rd(readback_span),
                    tts_nested_worker=rd(tts["run_ms"]),
                    readback_nested_worker=rd(rb["run_ms"]),
                    reuse_event=rd(plan["reuse_ms"]),
                    complete_loop=rd(elapsed),
                    outside_asr_span=rd(outside),
                ),
                quality=dict(
                    first_exact=res["first_exact"],
                    first_cer=res["first_cer"],
                    readback_exact=res["roundtrip_exact"],
                    readback_cer=res["roundtrip_cer"],
                    readback_text_sha256=sha(res["readback"].encode()),
                ),
                paired_math=dict(
                    audio_ms=rd(audio_ms),
                    asr_rtf=rd(asm / audio_ms),
                    net_saving_vs_audio_ms=rd(asm - audio_ms),
                    asr_speedup_needed_for_2x_total_with_other_time_fixed=rd(sp)
                    if sp is not None
                    else None,
                    max_total_speedup_if_asr_instantaneous=rd(elapsed / outside)
                    if outside > 0
                    else None,
                ),
                verified_summary=dict(
                    asr_ms=v["asr_ms"], elapsed_ms=v["elapsed_ms"], tasks=v["tasks"]
                ),
            )
        )
    ck(nt == 15, "expected exactly 15 task receipts")
    ck(len(set(texts)) == 1, "stream first transcript differs")
    ck(
        w["runtime"]["allowed_cpus"] == "0-1" and w["runtime"]["intra_threads"] == 2,
        "dual core manifest mismatch",
    )
    singlep = P / "single1/events.jsonl"
    single = jl(singlep)
    aa = [x for x in single if x.get("stage") == "task" and x.get("op") == "A"]
    tt = [x for x in single if x.get("stage") == "task" and x.get("op") == "T"]
    first = next(x for x in aa if x.get("kind") in ("first", "switch"))
    txt = first.get("transcript", first.get("text"))
    sh = sha(txt.encode())
    ck(aa and tt and sh == texts[0], "single/stream transcript mismatch")
    h = w["historical_profile"]
    ck(h["same_workload"] is False, "historical workload incorrectly paired")
    out = dict(
        format="nna.j2.cpu_receipts.v1",
        read_only=True,
        result="PASS_WITH_SCOPE_LIMITS",
        deployable=False,
        workload=dict(path=str(wp), sha256=hf(wp)),
        recording=dict(
            path=str(ap), sha256=hf(ap), **wi, duration_ms=rd(wi["frames"] * 1000 / wi["rate_hz"])
        ),
        runtime=dict(
            provider=w["runtime"]["provider"],
            allowed_cpus=w["runtime"]["allowed_cpus"],
            intra_threads=w["runtime"]["intra_threads"],
            pid=w["runtime"]["pid"],
            asr_model_sha256=mh["asr"],
            tts_model_sha256=mh["tts"],
            bee_stream_sha256=bh,
        ),
        verified_summary_sha256=hf(vp),
        sessions=sessions,
        aggregate=dict(
            ttl_tasks_submitted=nt,
            succeeded_and_free=nt,
            reloads=0,
            first_transcript_identical=True,
            first_transcript_sha256=texts[0],
            mean_asr_rtf=rd(sum(x["paired_math"]["asr_rtf"] for x in sessions) / 3),
            mean_net_saving_ms=rd(
                sum(x["paired_math"]["net_saving_vs_audio_ms"] for x in sessions) / 3
            ),
            mean_complete_loop_ms=rd(sum(x["timing_ms"]["complete_loop"] for x in sessions) / 3),
            asr_only_speedup_needed_for_2x_range=[
                min(
                    x["paired_math"]["asr_speedup_needed_for_2x_total_with_other_time_fixed"]
                    for x in sessions
                ),
                max(
                    x["paired_math"]["asr_speedup_needed_for_2x_total_with_other_time_fixed"]
                    for x in sessions
                ),
            ],
        ),
        single1_comparison=dict(
            path=str(singlep),
            sha256=hf(singlep),
            asr_tasks=len(aa),
            tts_tasks=len(tt),
            first_asr_e2e_ms=rd(first["e2e"]),
            steady_asr_e2e_ms=rd(next(x["e2e"] for x in aa if x.get("kind") == "stay")),
            first_tts_e2e_ms=rd(tt[0]["e2e"]),
            steady_tts_e2e_ms=rd(next(x["e2e"] for x in tt if x.get("kind") == "stay")),
            transcript_sha256=sh,
        ),
        historical_profile=dict(
            git_blob_sha256=h["git_blob_sha256"],
            same_workload=False,
            kernel_us=h["kernel_us"],
            dynamic_quantize_matmul_us=h["dynamic_quantize_matmul_us"],
            use="context only; not a paired speedup baseline",
        ),
        scope_notes=[
            "Connection setup, ASR span, TTS synthesis and post-TTS readback verification are separate fields.",
            "No transcript, model, waveform, payload or task ID is copied into this output.",
            "Trace state records have no timestamps; succeeded/free and TTL declaration are checked, and worker event interval is separately checked against 15 s.",
            "Historical CPU-only evidence is read from existing artifacts; this script does not invoke board access or inference.",
        ],
    )
    raw = (json.dumps(out, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    ck(O.resolve().is_relative_to(R) and O.resolve() == O, "unsafe output path")
    if O.is_file():
        ck(O.read_bytes() == raw, "CPU evidence differs from the checked-in record")
    else:
        O.parent.mkdir(parents=True, exist_ok=True)
        with O.open("xb") as stream:
            stream.write(raw)
    print(
        json.dumps(
            dict(
                result=out["result"],
                output=str(O),
                sessions=len(sessions),
                ttl_tasks=nt,
                aggregate=out["aggregate"],
                output_sha256=hf(O),
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
