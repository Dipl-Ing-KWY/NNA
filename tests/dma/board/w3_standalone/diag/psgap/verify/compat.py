"""Run the remaining PSMODES regressions through the PSGAP independent model."""
import hashlib
import json
from pathlib import Path
import sys

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
import run_harness as model

if not __debug__:
    raise SystemExit('Enable assertions')
elf='de9a10c0994c85b94695ea569e29c250475945fe4cee3534c10796fa869fb8e1'
assert model.sha(model.ELF.read_bytes())==elf
cases=[
    ('bad-mode-magic',0,0,0),('bad-mode-complement',0,0,0),
    ('gt-not-enabled',0,0,0),('light-sample-hit',1,1,0),
    ('bad-iar',0,1,0),('irq-undelivered',0,1,0),
    ('hp2-error',0,1,0),('ack-stuck',0,1,1),('mode-exit-tamper',0,2,2)]
results=[]
for fault,mode,starts,acks in cases:
    out=here/'results'/elf/fault
    x=model.run_one(fault,mode,irq_timing='wait',max_insn=300_000_000,outdir=out)
    checks=x['independent_checks']
    assert x['status']=='PASS' and x['elf_sha256']==elf and x['terminal_safe']
    assert x['report_state']==4 and x['rc']!=0
    assert (x['first_error_stage']==0)==fault.startswith('bad-mode-')
    assert (checks.get('start_count',0),checks.get('ack_count',0))==(starts,acks),(fault,checks)
    row={k:x[k] for k in ('scenario','mode','rc','first_error_stage','status','terminal_safe')}
    row.update(checks=checks,report_sha256=hashlib.sha256((out/'report.bin').read_bytes()).hexdigest())
    results.append(row)
    print(fault,x['rc'],x['first_error_stage'],starts,acks,flush=True)
(out.parent/'compat.json').write_bytes((json.dumps(dict(elf_sha256=elf,simulation_only=True,
    scenarios=results),indent=2)+'\n').encode())
