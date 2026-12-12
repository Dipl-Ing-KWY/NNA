"""PD-01 workload and transfer ledger. No clock or bandwidth measurement here."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "configs/model_preparation/matrix_job_v1_candidate.json"
BASELINE = ROOT / "reports/P7-001/20261202-v06-00-baseline/manifest.json"
FIX = ROOT / "reports/P7-001/20261201-u2-t5-byte-02"
BASES = {"aligned": (0x100000, 0x200000, 0x400000),
         "tb_page_edges": (0x100FF8, 0x200FE8, 0x401FF8)}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def divup(a, b):
    return (a + b - 1) // b


def traffic(spans):
    """One CMD per page fragment of each extent, up to 16 64-bit beats per burst."""
    commands = bursts = beats = 0
    for start, size in spans:
        if start % 8 or size % 8 or size <= 0:
            raise ValueError("the W0 transport estimate requires aligned whole beats")
        while size:
            fragment = min(size, 4096 - start % 4096)
            beats += fragment // 8
            commands += 1
            bursts += divup(fragment, 128)
            size -= fragment
            start += fragment
    return dict(beats=beats, commands=commands, min_incr_bursts=bursts)


def transport(m, n, k, bases):
    a, b, c = bases
    p = divup(n, 16)
    rd = traffic([(a, m * k)] + [(b + 16 * k * j, 16 * k) for j in range(p)])
    wr = traffic((c + 4 * (r * n + 16 * j), 64) for j in range(p) for r in range(m))
    if rd["beats"] * 8 != (m + n) * k or wr["beats"] * 8 != 4 * m * n:
        raise ValueError("byte conservation")
    return dict(read=rd, scatter_c=wr, contiguous_c=traffic([(c, m * n * 4)]))


def project(job, m, a, panel):
    n, k = job["n"], job["k"]
    if n % 16 or k % 8 or not 1 <= m <= job["m"]:
        raise ValueError("this transport ledger is for full-width archived cuts only")
    p, t = divup(n, 16), divup(m, 16)
    read = m * divup(k, 8) + 2 * p * k
    write = m * divup(n, 2)
    # Budgets for the prescribed non-overlapping phases, before FSM/RAM overhead.
    # Shared consumes the first M tile during input. GEMV consumes both halves live.
    os_tail = 30 * p * t + m * n
    phases = dict(generic=read + p * k * t + os_tail,
                  shared=read + p * k * (t - 1) + os_tail)
    if m == 1:
        phases["gemv"] = read + write
    paths = {name: transport(m, n, k, base) for name, base in BASES.items()}
    edge = paths["tb_page_edges"]
    if job["node"] == "FFN3" and m == 32:
        if (edge["read"]["commands"], edge["scatter_c"]["commands"]) != (48, 390):
            raise ValueError("W0 FFN3 command cross-check")
    return dict(node=job["node"], m=m, n=n, k=k, za=job["za"], mac=m*n*k,
                a_prefix_sha256=digest(a[:m*k]), bpanel_sha256=job["panel_sha256"],
                input_stream_sha256=digest(a[:m*k] + panel),
                bytes_abc=[m*k, k*n, 4*m*n], beats_abc=[m*k//8, 2*p*k, write],
                external_b_copies=1, onchip_replay_vectors_generic=p*t*k,
                onchip_replay_vectors_streaming=p*(t-1)*k,
                active_os_pe_fraction=m*n/(256*t*p),
                phase_budget_cycles=phases, transfer_plan=paths,
                read_service_cycles_at_payload_fraction={
                    str(percent): divup(read * 100, percent) for percent in (100, 75, 50)})


def build():
    ident = json.loads(PROFILE.read_bytes())
    frozen = json.loads(BASELINE.read_bytes())
    if ident["model_sha256"] != frozen["model_sha256"]:
        raise ValueError("wrong model")
    cuts = []
    for i, job in enumerate(frozen["jobs"], 1):
        desc = ident["nodes"][i-1]
        a = (FIX / f"p{i}.a.bin").read_bytes()
        b = (FIX / f"p{i}.b.bin").read_bytes()
        za = int((FIX / f"p{i}.za.txt").read_text())
        if (any(job[key] != value for key, value in desc.items()) or
                (digest(a), digest(b), za) != (job["a_sha256"], job["b_sha256"], job["za"])):
            raise ValueError(f"unbound projection {i}")
        n, k = job["n"], job["k"]
        panel = b"".join(b[r*n + col:r*n + col + 16]
                         for col in range(0, n, 16) for r in range(k))
        if digest(panel) != job["panel_sha256"]:
            raise ValueError(f"Bpanel-v1 mismatch at projection {i}")
        cuts.extend(project(job, m, a, panel) for m in (1, 16, 32))
    return dict(deployable=False, scope="analytical, no physical DMA or AXI measurement",
                model_sha256=ident["model_sha256"], input_order="prefix rows of captured A, Bpanel-v1",
                page_bytes=4096, max_burst_beats=16, base_addresses=BASES,
                assumptions=[
                    "Phase budgets omit control, RAM fill, output packing gaps and external stalls.",
                    "Read sensitivity is for A+B only. Do not add it again to phase budgets.",
                    "One request per A matrix, per B panel, and per 64-byte C row segment.",
                    "Contiguous C needs a reorder buffer for M>1. No W0 support for M<32.",
                    "Command, status, DDR contention and software costs are not measured."],
                cuts=cuts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new ledger JSON")
    args = parser.parse_args()
    ledger = build()
    with args.out.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(ledger, f, indent=2)
        f.write("\n")
    for row in ledger["cuts"]:
        print(row["node"], row["m"], row["beats_abc"], row["phase_budget_cycles"])
