"""Cross-check Bee's separately built CPU mock and the N1 XSim bridge against the captured inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT/"reports/J4/20261215-normal"
BEE = ROOT.parent/"Bienenstock-J4-N1"
BASE = BEE/"build/n1/independent-20261215"
PIN = "6a0eb88962a7c7a6f8d189b6835b8002fb150fd23f866e8d70efd0fdc7b4969a"
LINK = ROOT.parent/"Bienenstock-J2-Link/build/link/handoff"


def check(ok, err):
    if not ok:
        raise ValueError(err)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def inspect(run):
    mock = read(BASE/"manifest.json")
    lock = read(REPORT/"worker-inputs.json")
    hashes = read(REPORT/"interface.json")["contract"]["sha256"]
    check(sha(BASE/"manifest.json") == PIN and mock["state"] == "OFFLINE_NORMAL_SIM_PASS" and
          all(mock[k] is False for k in ("deployable", "authorized", "hardware_accessed")), "mock")
    check(set(hashes.values()) == {mock["freeze"][k+"_sha256"]
                                   for k in ("schema","manifest","zip","e1","binding")}, "freeze")
    build = read(BASE/"driver-mock/build.json")
    check(build == mock["mock_build"] and "-DMAI2_DRIVER_CPU_MOCK" in build["flags"]
          and build["binary_sha256"] == sha(BASE/"driver-mock/bee-matrix-v2-mock.exe"), "mock build")
    common = {}
    for p in build["compiled"]:
        common[p] = sha(BEE/p)
        check(common[p] == build["sources"][p] == lock["source_sha256"][p], p)
    check(len(common) == 6, "six linked sources")
    records = {}
    for case in ("ffn3","out"):
        name = {"ffn3":"ffn3", "out":"OUT"}[case]
        cap, = [c for c in mock["captures"] if c["name"] == name]
        sim = run/case
        r = read(sim/"result.json")
        check(r["candidate_id"] == "0x4a340101" and r["status"] == "PASS" and
              r["hardware_executed"] is False and r["worker_lock_sha256"] == sha(REPORT/"worker-inputs.json")
              and r["worker_source_sha256"] == lock["source_sha256"], case)
        compiler = r["commands"]["build"]
        check("-DMAI2_EXTERNAL_DRIVER" in compiler and "-DMAI2_DRIVER_CPU_MOCK" not in compiler and
              {str((BEE/p).resolve()) for p in common} == {x for x in compiler if x.endswith(".c")}, "compile")
        check(r["worker_sha256"] == sha(sim/"bee-matrix-rtl.exe") != build["binary_sha256"], "backend")
        for role, expected in cap["input_hashes"].items():
            check(sha(BASE/"captures"/name/role) == expected == sha(LINK/("ffn3" if case == "ffn3" else "")/role),
                  case+" "+role)
        m,k,n = cap["shape"]
        check((m,k,n,cap["za"]) == ((32,640,192,1) if case == "ffn3" else (32,2432,192,76)), "shape")
        paths = (BASE/"captures"/name/"C.bin", BASE/"captures"/name/"C.actual.bin", sim/"result.i32le")
        actual = [struct.unpack("<"+str(m*n)+"i", p.read_bytes()) for p in paths]
        check(cap["published"] == 1 and cap["exact_to_captured_C"] and actual[0] == actual[1] == actual[2]
              and cap["result_sha256"] == r["output_sha256"] == sha(paths[2]), "C mismatch")
        records[case] = dict(input_hashes=cap["input_hashes"], shape=cap["shape"], za=cap["za"],
                             elements=m*n, different=0, sim_worker_sha256=r["worker_sha256"],
                             xsim_result_sha256=sha(sim/"result.json"), output_sha256=sha(paths[2]))
    return dict(cases=records, shared_translation_units=common, worker_lock_sha256=sha(REPORT/"worker-inputs.json"),
                independent_mock_sha256=PIN, cpu_mock_exe_sha256=build["binary_sha256"],
                independent_mock=str(BASE), simulation=run.relative_to(ROOT).as_posix(), deployable=False,
                hardware_executed=False, scope="CPU mock vs XSim driver adapter; excludes kernel and board")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", required=True, type=Path)
    p.add_argument("--record", action="store_true")
    args = p.parse_args()
    run = args.run.resolve()
    check(run.parent == ROOT/"build/j2-verify", "invalid run")
    data = (json.dumps(inspect(run), sort_keys=True, indent=2)+"\n").encode()
    file = REPORT/"cross-check.json"
    if args.record:
        with file.open("xb") as f:
            f.write(data)
    check(file.read_bytes() == data, "cross-check drift")
    print("BEE_N1_XSIM_AGREE 2 x 6144 S32", sha(file), "deployable=false")
