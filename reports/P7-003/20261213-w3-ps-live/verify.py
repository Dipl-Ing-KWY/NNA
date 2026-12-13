"""Verify the sealed W3 PS-only local archive without any hardware access."""
from pathlib import Path
import hashlib
import json
import re
import struct
import sys
import zipfile

HERE = Path(__file__).resolve().parent
if not __debug__:
    raise SystemExit("Use standard Python without -O so validation is enabled")
receipt = json.loads((HERE / "receipt.json").read_bytes())
bundle = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parents[2] / receipt["package"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_words(data, n):
    return struct.unpack("<" + str(n) + "I", data)


def commands(log, tag):
    return re.findall(r"^BEGIN " + tag + r" \d+ (.+)$", log, re.M)


def check_loads(read, folder, stems, shape):
    count = 0
    size = 0
    for i, (start, length) in enumerate(shape):
        payload = read(f"{folder}/{stems}{i}.bin")
        assert len(payload) == length
        for offset in range(0, length, 32768):
            chunk = payload[offset:offset + 32768]
            for prefix in ("", "read-1-", "read-2-"):
                assert read(f"{folder}/observation/{prefix}0x{start + offset:08x}.bin") == chunk
            count += 1
            size += len(chunk)
    return count, size


def check():
    assert sha(bundle.read_bytes()) == receipt["package_sha256"]
    result = {}
    with zipfile.ZipFile(bundle) as z:
        read = z.read
        inventory = json.loads(read("inventory.json"))
        assert len(inventory) == receipt["members"]
        assert len(z.namelist()) == len(set(z.namelist())) == len(inventory) + 2
        assert set(z.namelist()) == set(inventory) | {"sessions.json", "inventory.json"}
        for path, meta in inventory.items():
            raw = read(path)
            assert len(raw) == meta["bytes"] and sha(raw) == meta["sha256"], path
        rows = json.loads(read("sessions.json"))
        assert rows == receipt["sessions"] and len(rows) == 4
        a, b, c, d = [r["label"] for r in rows]
        e = "E-offline-corrected"
        logs = {}
        for r in rows:
            p = r["label"]
            session = json.loads(read(p + "/tap-session.json"))
            assert session == r["receipt"] and not session["remaining_listeners"]
            assert session["server_rc"] == 0
            log = read(p + "/tap.stdout").decode().replace("\r\n", "\n")
            logs[p] = log
            assert len(commands(log, "CONNECT")) == len(commands(log, "DISCONNECT")) == 1
            assert "DISCONNECTED\n" in log
            assert session["result"] == ("QUEUE_WITNESS_OK" if p == d else "STOPPED")
            assert not session.get("six_gate_receipt", False)
            assert not session.get("matrix_jobs", 0)
            result[p] = dict(session=session["session"], outcome=session["result"],
                             actions={k: len(commands(log, k))
                                      for k in ("DOW", "STOP", "STPI", "RWR", "MWR", "CON")})
        assert "0xF0000021" in logs[a] and "0x30000021" in logs[b]
        assert len(commands(logs[a], "MWR")) == 3 and not commands(logs[a], "RWR")
        assert not any(commands(logs[b], k) for k in ("MRD", "MWR", "RRD", "RWR", "CON", "STOP", "STPI", "DOW"))
        assert "CPU1_READBACK A9_CPU_RST_CTRL=00000002 LOCKSTA=1 CLOCK_STOP_REQUEST=0" in logs[c]
        assert "PS_STOP B6" in read(c + "/tap.stderr").decode()
        assert re.findall(r"^PASSED (\w+)", logs[c], re.M) == ["B1", "B2", "B3", "B4", "B5"]
        assert re.findall(r"^PASSED (\w+)", logs[d], re.M) == ["C1", "C2", "C3"]
        assert commands(logs[c], "MWR")[:3] == [
            "{mwr -address-space PA -size w " + pair + "}" for pair in (
                "0xf8000008 0xdf0d", "0xf8000244 0x02", "0xf8000004 0x767b")]
        assert commands(logs[d], "RWR") == ["{rwr cp15 12 vbar 0x08100000}", "{rwr pc 0x08100000}"]
        assert commands(logs[d], "CON") == ["{con -block -timeout 60}"]
        assert not any(commands(logs[d], tag) for tag in ("STOP", "DOW", "STPI"))
        assert logs[d].rstrip().endswith("DISCONNECTED\nQUEUE_WITNESS_OK")
        assert not read(d + "/tap.stderr")
        assert "pc: 081000cc" in logs[d] and "vbar: 08100000" in logs[d]
        for folder, shape, stem, skip, expected in (
                (c, [(0x08000000, 747296), (0x080b7000, 70672), (0x08200000, 464)], "ResetHeld/FFN3-", 3, (27, 818432)),
                (d, [(0x08100000, 2544), (0x08101000, 70672), (0x08120000, 384)], "Queue/psq-", 0, (5, 73600))):
            assert check_loads(read, folder, stem, shape) == expected
            wr = commands(logs[folder], "MWR")[skip:]
            allowed = [(f"0x{addr + j:08x}", min(32768, n - j) // 4)
                       for addr, n in shape for j in range(0, n, 32768)]
            assert len(wr) == len(allowed)
            for cmd, (address, count) in zip(wr, allowed):
                assert cmd.startswith("{mwr -address-space PA -size w -bin -file ")
                assert cmd.endswith("/" + address + ".bin " + address + " " + str(count) + "}")
            result[folder].update(chunks=expected[0], bytes_per_pass=expected[1], read_passes=2)
        old_report = read(c + "/observation/ps-report.bin")
        w = read_words(old_report, 116)
        assert w[:8] == (0x57335231, 2, 0, 0, 0, 0xffffffff, 0, 64)
        assert w[21:23] == (2, 0x801) and not any(w[23:48])
        assert w[48:55] == (1, 10, 1, 3, 0, 2, 1) and not any(w[55:])
        assert sha(old_report) == "52cd9e0b3c1300a892037f11450fd02daee4ad6632fa1b943bc37eb9064b0223"
        result[c].update(first_invalid_sample=6, verified=0, raw_ddrc=hex(w[22]), report_sha256=sha(old_report))
        prior_hashes = {}
        for name in ("rx", "rw", "report"):
            pre = read(f"{d}/observation/prior-before-{name}.bin")
            assert pre == read(f"{d}/observation/prior-after-{name}.bin")
            prior_hashes[name] = sha(pre)
        rx = read(c + "/ResetHeld/FFN3-0.bin")
        assert prior_hashes["rx"] == sha(rx) and prior_hashes["report"] == sha(old_report)
        assert read(d + "/observation/prior-before-rw.bin")[8:12] == b"\x01\x00\x00\x00"
        data = read(d + "/observation/psq-report.bin")
        w = read_words(data, 96)
        assert sha(data) == "8f1c0efdac77def4a14aad71f85a053f42983789a5744dc7144850e56ff7275d"
        assert w[:8] == (0x31515350, 2, 0, 0, 0, 0, 63, 0)
        assert w[8:16] == (0x08c50078, 0x600001df, 0x80000000, 0x08100000,
                            99999999, 29, 96, 0x4b4f5350)
        masks = [0xffffffff] * 11 + [1, 0xc1f7f000, 15, 1, 0x70] + [15] * 8
        masks += [0xffffffff, 0xffffffff, 15, 15, 0x00f4c864]
        masks[6] = 0xffe0000f
        values = [0, 0x00300600, 0x36008, 0x3f, 0, 2, 1, 0x18, 1, 0, 0x1c0, 0,
                  0x40000000, 0, 0, 0x70] + [0] * 8 + [3, 0x511, 15, 0, 0]
        assert len(values) == len(masks) == 29 and not any(w[45:48])
        for i, mask in enumerate(masks):
            assert (w[16+i] & mask) in ((0, 10) if i == 27 else (values[i],)), i
        assert w[22] == 0x801
        offsets = [0x2710, 0x7710, 0x25710, 0x2b710, 0x3e710, 0xb0710, 0xb6710]
        digests = [sha(rx[i:j]) for i, j in zip(offsets, offsets[1:])]
        assert data[192:].hex() == "".join(digests)
        assert [x["sha256"] for x in json.loads(read(d + "/image-check.json"))["payloads"]] == digests
        result[d].update(report_sha256=sha(data), original_regions_sha256=prior_hashes,
                         verified=63, raw_samples=[f"{v:08x}" for v in w[16:45]],
                         payload_hashes=digests, physical_clock_hz=None)
        before = read(c + "/ResetHeld/FFN3-ps.elf")
        fixed = read(e + "/ResetHeld/FFN3-ps.elf")
        assert sha(fixed) == "c0844c8fb35ebf5766f4c70c9cc25ad0ff5f007c5823db89399889e47cdb5eec"
        assert before[:0x336c] + struct.pack("<I", 0xffe0000f) + before[0x3370:] == fixed
        reproduction = read_words(read(e + "/reproduce.model.bin"), 116)
        actual = read_words(old_report, 116)
        assert [(i, a ^ b) for i, (a, b) in enumerate(zip(reproduction, actual)) if a != b] == [(8, 1 << 27)]
        model = read_words(read(e + "/lpr2.model.bin"), 116)
        assert model[6:8] == (63, 0) and model[22] == 0x801 and model[5] == 0xffffffff
        result[e] = dict(board_tested=False, elf_sha256=sha(fixed),
                         baseline_reproduction_difference="SCTLR[27] in word 8 only")
        for p, count in zip((a, b, c, d, e), (19, 7, 29, 37, 35)):
            observed = json.loads(read(p + "/offline.json"))["tests"]
            assert len(observed) == count
            result[p]["offline_entry_cases"] = count
        for p, count in ((d, 12), (e, 13)):
            observed = json.loads(read(p + "/model.json"))["tests"]
            assert len(observed) == count and all(x["model"] for x in observed.values())
            result[p]["arm_model_cases"] = count
    return dict(inventory_entries=len(inventory), six_gate_receipt=False, matrix_jobs=0,
                package_sha256=receipt["package_sha256"], results=result)


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))
