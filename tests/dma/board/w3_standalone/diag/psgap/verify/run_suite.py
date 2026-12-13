"""Reproducible selected PSGAP Unicorn suite, bound to one exact ELF."""
from pathlib import Path
import hashlib, importlib.util, json, statistics, time
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('psgap_harness',HERE/'run_harness.py')
h=importlib.util.module_from_spec(spec); spec.loader.exec_module(h)
EXPECTED='de9a10c0994c85b94695ea569e29c250475945fe4cee3534c10796fa869fb8e1'
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
if sha(h.ELF)!=EXPECTED: raise SystemExit(f'ELF SHA mismatch: {sha(h.ELF)}')
fixtures=['prior-after-rx.bin']+[f'final-{n}.bin' for n,_,_,_,_ in h.SPECS]
fixture_hashes={n:sha(h.OBS/n) for n in fixtures}
cases=[]
for mode,name in ((0,'FULL'),(1,'LIGHT'),(2,'FAST')):
  for timing in ('start','wait'):
    cases.append((f'{name}-{timing}', 'normal', mode, timing))
cases += [
 ('bad-mode-value','bad-mode-value',0,'wait'),
 ('bad-id','bad-id',0,'wait'),
 ('irq-early','irq-early',0,'wait'),
 ('LIGHT-blind-spot','light-blind-spot',1,'wait'),
 ('FAST-FFN3-corrupt','fast-bad-output',2,'wait'),
 ('FAST-OUT-corrupt','fast-bad-out',2,'wait'),
]
out=HERE/'results'/EXPECTED
rows=[]; started=time.time()
for label,scenario,mode,timing in cases:
  dest=out/label
  print('RUN',label,flush=True)
  r=h.run_one(scenario,mode,irq_timing=timing,max_insn=300_000_000,outdir=dest)
  if r.get('status')!='PASS': raise SystemExit(f'{label} failed: {r}')
  rows.append({'scenario':label,'input_scenario':scenario,'mode':mode,'irq_timing':timing,'status':r['status'],'path':str(dest.relative_to(HERE)),'report_sha256':sha(dest/'report.bin'),'audit_sha256':sha(dest/'audit.bin'),'trace_sha256':sha(dest/'trace.bin'),'checks':r['independent_checks']})
suite={'schema':'PSGAP-VERIFY-SUITE-v0.1','elf_sha256':EXPECTED,'image_check_sha256':sha(HERE.parent/'image-check.json'),'fixture_sha256':fixture_hashes,'model_timing':{'simulation_only':True,'ps_clock_hz':100000000,'gt_clock_hz':333333333,'gt_ticks_per_ps_cycle':'10/3','irq_completion_pl_cycles_by_job':[33970,93674]},'scenarios':rows,'elapsed_s':round(time.time()-started,3),'status':'PASS' if all(x['status']=='PASS' for x in rows) else 'FAIL'}
(out/'suite.json').write_text(json.dumps(suite,indent=2)+'\n',encoding='utf-8')
summary=['# PSGAP 独立 Unicorn 验证报告','','- ELF SHA-256: `'+EXPECTED+'`','- image-check SHA-256: `'+suite['image_check_sha256']+'`','- Status: **'+suite['status']+'**','- Scope: 6 normal cases (3 modes × START/wait IRQ timing) and 6 selected fail-stop/error cases.','- Model only: PS 100 MHz, GT 333.333333 MHz, ratio 10/3; IRQ completion is independently scheduled at 33,970 / 93,674 PL cycles. This is a control-flow model assumption, not measured board performance.','- GIC BPR baseline is set to the board-observed value 2.','- No board, JTAG, serial port, service, network or Git operation was used.','', '## Runs','']
for x in rows: summary.append(f"- `{x['scenario']}`: {x['status']}, mode={x['mode']}, IRQ={x['irq_timing']}, report `{x['report_sha256'][:16]}…`, trace `{x['trace_sha256'][:16]}…`.")
summary += ['', '## Findings', '', 'All three modes passed normal execution with both IRQ timing injection points. FULL verified exact scans and golden data; LIGHT verified 108 sampled addresses per pass and poison/final checks; FAST verified no in-job scan claims and group-tail checks. START-boundary and g_wait injection each traversed the real guest vector/handler and produced IRQ63 IAR/EOI.','', 'The selected invalid-mode case terminated before EMIO/GIC/DDR activity. Bad identity stopped before descriptor/START. Early IRQ stopped before ACK. LIGHT unsampled corruption was caught by the mandatory FFN3 check before OUT. FAST FFN3 corruption was caught before OUT; FAST OUT corruption was caught at group tail.','', '## Limits', '', 'These are independent Unicorn simulations with explicit peripheral and clock models. They do not prove physical timing, EMIO electrical behavior, asynchronous IRQ delivery, HP data integrity, or board-level GT frequency. The parent-provided board run is separate evidence. FAST does not expose per-port throughput, and no per-port statistic is inferred here.','']
(out/'report.md').write_text('\n'.join(summary),encoding='utf-8')
print(json.dumps({'status':suite['status'],'scenarios':len(rows),'suite':str(out/'suite.json'),'report':str(out/'report.md')},indent=2))
