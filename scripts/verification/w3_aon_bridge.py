#!/usr/bin/env python3
"""Synchronous co-simulation bridge to a real Icarus instance. No device I/O."""
from pathlib import Path
import os
import subprocess
import sys
import threading
import queue

sys.dont_write_bytecode = True
from audit_w3_guard_fsbl import ROOT, check, digest, dump

SRC = ROOT/"tests/dma/board/w3_standalone/contain"
IV = Path("D:/iverilog/bin/iverilog.exe")
VVP = IV.with_name("vvp.exe")
INPUTS = "clock por_n arm epoch precheck_ok host_toggle req_toggle event_epoch event_code cpu_ok_async safe_ack_async"
OUTPUTS = "cycle release_cpu isolate_req ack_toggle stage reason complete contained unknown"
EPOCH = 0x5b


def compile_rtl(folder):
    sources = [SRC/"w3_aon_guard.sv", SRC/"w3_hold_feedback.sv", SRC/"tb_w3_chain.sv"]
    cmd = [str(IV), "-g2012", "-s", "tb_w3_chain", "-o", "aon.vvp", *map(str, sources)]
    env = dict(os.environ, TMP=str(folder), TEMP=str(folder))
    p = subprocess.run(cmd, cwd=folder, capture_output=True, timeout=60, env=env)
    dump(folder/"rtl-build.json", dict(command=cmd, rc=p.returncode, stdout=p.stdout.decode(),
         stderr=p.stderr.decode(), sources={f.name: digest(f) for f in sources},
         tools={f.name: digest(f) for f in (IV, VVP)}))
    check(not p.returncode, p.stderr)
    return folder/"aon.vvp"


class Supervisor:
    def __init__(self, exe):
        self.p = subprocess.Popen([str(VVP), "-i", exe.name], cwd=exe.parent, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        self.lines = queue.Queue()
        self.reader = threading.Thread(target=self._receive, daemon=True)
        self.reader.start()
        self.i = dict(zip(INPUTS.split(), [1, 0, 0, EPOCH, 1, 0, 0, EPOCH, 0, 1, 0]))
        self.trace, self.o = [], {}
        self.heart = True
        self.sensors = [1, 0, 0, 0, 0, EPOCH]
        self.observed = []
        self.request_index = None
        self.ack_index = None
        self.feedback = []
        check(self.line() == "BRIDGE 2", "RTL bridge greeting")

    def _receive(self):
        for line in self.p.stdout:
            self.lines.put(line.strip())
        self.lines.put(None)

    def line(self):
        try:
            s = self.lines.get(timeout=6)
        except queue.Empty:
            self.p.kill()
            raise RuntimeError("HOST harness stopped responding, no target verdict") from None
        check(s is not None, "lost simulator")
        return s

    def close(self):
        self.p.stdin.close()
        check(self.p.wait(timeout=8) == 0, "vvp failed")
        self.reader.join(timeout=3)
        self.p.stdout.close()

    def tick(self, **kw):
        n = len(self.trace)
        check(n < 520, "HOST reference-step budget, no target verdict")
        if self.heart and self.o.get("release_cpu") and n % 6 == 0:
            self.i["host_toggle"] ^= 1
        self.i.update(kw)
        data = [self.i[k] for k in INPUTS.split()[:-1]] + self.sensors
        self.p.stdin.write(" ".join(map(str, data))+"\n")
        self.p.stdin.flush()
        words = self.line().split()
        check(len(words) == 12 and words[0] == "Q", words)
        reply = [int(x) for x in words[1:10]]
        sampled, registered = map(int, words[10:])
        self.observed.append([*self.sensors, sampled, registered])
        data = data[:10]+[sampled]
        self.o = o = dict(zip(OUTPUTS.split(), reply))
        check(o["cycle"] == n and not (o["release_cpu"] and o["isolate_req"]), (n, o))
        self.trace.append([data, reply])
        if o["isolate_req"] and self.request_index is None:
            self.request_index = n
        if o["contained"] and self.ack_index is None:
            self.ack_index = n
        return o

    def arm(self, eligible=True):
        self.tick()
        for _ in range(7):
            check(not self.tick(por_n=1)["release_cpu"], "released before arm")
        self.tick(arm=1, precheck_ok=int(eligible))
        self.i["arm"] = 0
        check(self.o["release_cpu"] == int(eligible), self.o)

    def event(self, code, epoch=EPOCH):
        check(self.o["release_cpu"] and self.i["req_toggle"] == self.o["ack_toggle"], "unauthorized send")
        self.tick(event_epoch=epoch, event_code=code)
        if not self.o["release_cpu"]:
            return
        self.i["req_toggle"] ^= 1
        for _ in range(8):
            o = self.tick()
            if o["isolate_req"]:
                return
            if o["ack_toggle"] == self.i["req_toggle"]:
                # Model two source-side sampling edges, data held until ack.
                self.tick()
                self.tick()
                return
        raise RuntimeError("no event response in model")

    def wait_action(self, mode="normal"):
        # Stop only the selected source. The independent watchdog keeps ticking.
        if mode == "host":
            self.heart = False
        if mode == "cpu-reset":
            self.i["cpu_ok_async"] = 0
        if mode == "reference":
            for _ in range(32):
                self.tick(clock=0)
            return
        while not self.o["isolate_req"]:
            self.tick()

    def finish(self, mode, pending=False):
        check(self.o["isolate_req"], "no action")
        # Independent actuator model. No signal is inferred from a CPU report,
        # event acknowledgment or release alone. A stuck write cannot drain.
        first = self.request_index
        for d in range(1, 26):
            block = int(d >= 1 and mode != "broken-block")
            cores = int(d >= 2 and mode != "broken-cores")
            masters = int(d >= 3 and mode != "broken-masters")
            empty = int(d >= 4 and not pending)
            if (mode == "lost-drain" and d == 11) or (mode == "drain-gap" and d == 5):
                empty = 0
            link = int(not (mode == "no-ack" or (mode == "late-ack" and d < 18) or (mode == "drop" and d >= 11)))
            self.sensors = [link, block, cores, masters, empty, EPOCH-int(mode == "old-feedback")]
            o = self.tick()
            self.feedback.append([d, *self.observed[-1]])
            check(not o["release_cpu"] and o["isolate_req"], "reopened")
            check(o["reason"] == self.trace[first][1][5] and o["stage"] == self.trace[first][1][4],
                  "first cause changed")
        if mode == "freeze-after-ack":
            for _ in range(8):
                self.sensors[0] = 0
                self.tick(clock=0)

    def evidence(self):
        return dict(inputs=INPUTS, outputs=OUTPUTS, trace=self.trace, action_at=self.request_index,
                    confirmed_at=self.ack_index, feedback=self.feedback, final=self.o,
                    feedback_fields="age link block cores masters empty epoch sampled_ack qualified",
                    sensor_trace=self.observed)
