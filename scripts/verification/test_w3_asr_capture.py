"""Self-test capture comparators on temporary files only. No target access."""
from pathlib import Path
import copy
import json
import tempfile
import uuid
import check_w3_asr_capture as check
from stage_w3_asr_sd import inspect_boot
from stage_w3_asr_inputs import need, ROOT

BASE = ROOT / "build/w3-asr"
rejections = []


def reject(label, fn, *args):
    try:
        fn(*args)
    except ValueError:
        rejections.append(label)
        return
    raise AssertionError("accepted " + label)


def tests(p):
    sd = BASE / "sd-w3"
    old = (sd / "rollback/BOOT.BIN").read_bytes()
    new = (sd / "fat/BOOT.BIN").read_bytes()
    bit = (sd / "inputs/w3.bit").read_bytes()
    need(check.digest(new) == check.BOOT, "BOOT digest")
    inspect_boot(old, new, bit)
    for n in (2386, 65536, 2000000, len(new)-1):
        changed = bytearray(new)
        changed[n] ^= 1
        reject("BOOT delta " + str(n), inspect_boot, old, bytes(changed), bit)
    bid = str(uuid.uuid4())
    def write(name, value):
        (p / name).write_text(value, encoding="utf-8", newline="\n")
    for f, text in [("boot_id", bid), ("release", "6.12.40-xilinx-g31626ef92ff1"), ("online", "0-1"),
                    ("affinity", "cpu=0 samples=4096 mismatches=0\ncpu=1 samples=4096 mismatches=0")]:
        write(f, text)
    # This is intentionally a synthetic consistency fixture, never a boot receipt.
    from stage_w0_sd_review import fit_payloads
    dt = fit_payloads((sd / "fat/image.ub").read_bytes())["fdt"]
    (p / "effective.dtb").write_bytes(dt)
    write("complete", "")
    reject("interrupted affinity observation", check.cold, p)
    write("complete", bid)
    need(check.cold(p)["metadata_only"], "metadata must never imply identity")
    write("clock.log", "ASR_STOCK_CCF status=PASS provider=test index=15 clock=test parent=test "
          "rate_hz=99999999 enabled=1 enable_count=UNKNOWN\n"
          "ASR_STOCK_FCLK0_REGS status=PASS ps_hz=33333333 iopll_ctrl=0x00036000 pll_status=0x4 "
          "fclk0_ctrl=0x00300600 fclk0_gate=0 boot_mode=0 nominal_hz=99999999\n")
    write("frequency.log", "synthetic input")
    write("boot.log", "synthetic input")
    words = "\n".join(f"0x{0x43c40000+k:08x} 0x{v:08x}" for k, v in check.WORDS.items())
    write("registers.txt", words)
    meta = dict(boot_id=bid, effective_fdt_sha256=check.digest(dt), boot_sha256=check.BOOT, source="MMC0",
                fit_sha256=check.digest((sd / "fat/image.ub").read_bytes()), measured_hz=100000000,
                uncertainty_hz=10, independent_timebase="synthetic", sha256={
                    f: check.digest((p / f).read_bytes()) for f in ("clock.log", "frequency.log", "registers.txt", "boot.log")})
    write("capture.json", json.dumps(meta))
    need(check.cold(p)["identity_matched"], "synthetic cold tuple")
    write("boot_id", check.OLD)
    reject("stale boot", check.cold, p)
    write("boot_id", bid)
    reject("duplicate word", check.identity, words + "\n" + words.splitlines()[0])
    reject("W0", check.identity, words.replace("f6060003", "f6060002"))
    reject("pending", check.identity, words.replace("0048 0x00000000", "0048 0x00000001"))
    for before, after in [("rate_hz=99999999", "rate_hz=50000000"), ("gate=0", "gate=1"),
                          ("0x00300600", "0x00600600"), ("status=0x4", "status=0x0"),
                          ("0x00036000", "0x00036010")]:
        reject(before, check.clock, check.read(p / "clock.log").replace(before, after))
    for node, (index, hp0, hp2, digest) in check.GOLD.items():
        name = node + ".c.i32le"
        golden = BASE / "inputs/golden"
        raw = (golden / name).read_bytes()
        (p / name).write_bytes(raw)
        reject("changed C " + node, check.compare, node, bytes([raw[0]^1])+raw[1:], golden / name)
        reject("truncated C " + node, check.compare, node, raw[:-4], golden / name)
        telemetry = p / "telemetry.json"
        if telemetry.exists():
            telemetry.unlink()
        need(check.job(p, node, golden)["port_rates_MB_s"] is None, "no measured rates")
        t = dict(boot_id=bid, node=index, c_sha256=digest, generation=2, completed_generation=2,
                 status=2, error=0, rd_pending=0, wr_pending=0, rd_bytes=hp0+hp2, wr_bytes=24576,
                 irq_source=65537, irq_source_after_ack=65536, irq_quiesced=True, cpu_acquired=True,
                 guards_intact=True, sts_verified=True, timed_out=False, start_ns=1, irq_ns=100001,
                 ack_ns=100005, cpu_visible_ns=100007)
        write("telemetry.json", json.dumps(t))
        need(check.job(p, node, golden)["port_rates_MB_s"] is None, "aggregate cannot prove split")
        write("handshakes.log", "synthetic capture")
        t["handshakes"] = dict(sha256=check.digest((p/"handshakes.log").read_bytes()), window="START_to_IRQ",
                               hp0_read_bytes=hp0, hp2_read_bytes=hp2, hp0_write_bytes=24576,
                               hp0_stall_cycles=5, hp2_stall_cycles=7)
        write("telemetry.json", json.dumps(t))
        need(check.job(p, node, golden)["port_rates_MB_s"]["hp2_read_bytes"] == hp2/100, "rate calculation")
        for key, bad in [("sts_verified", False), ("cpu_acquired", False), ("timed_out", True),
                         ("completed_generation", 1), ("rd_pending", 1), ("irq_ns", 1), ("irq_quiesced", False)]:
            write("telemetry.json", json.dumps({**t, key: bad}))
            reject(node+" "+key, check.job, p, node, golden)
        wrong = copy.deepcopy(t)
        wrong["handshakes"]["hp2_read_bytes"] -= 8
        write("telemetry.json", json.dumps(wrong))
        reject(node+" HP2 bytes", check.job, p, node, golden)
    for side, start, end in (("CPU", "1.00", "2.00"), ("W3", "2.01", "3.01")):
        for ext, text in (("start", start), ("end", end), ("stdout", check.EXPECTED), ("exit", "0"),
                          ("stderr", f"ASR_ORT_CONFIG intra_op_threads=2 fixed_backend={int(side=='W3')}\n" +
                           ("ASR_W3_FFN3 b_loads=1 jobs=8 irq_retired=8 c_bytes=196608" if side == "W3" else ""))):
            write(side + "." + ext, text)
    need(check.pair(p)["single_pair_ratio"] == 1, "process windows")
    write("W3.stderr", check.read(p / "W3.stderr").replace("irq_retired=8", "irq_retired=7"))
    reject("lost IRQ", check.pair, p)
    write("W3.exit", "1")
    reject("failed run", check.pair, p)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=BASE) as root:
        tests(Path(root))
    result = {"scope": "synthetic comparator tests, no board observations", "result": "PASS",
              "negative_cases": len(rejections), "rejected": rejections}
    (BASE / "capture-tests.json").write_text(json.dumps(result, indent=2) + "\n", newline="\n")
    print("HOST comparator negatives", len(rejections))
