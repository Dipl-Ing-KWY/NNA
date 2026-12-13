"""Independent PSMODES 0.4 Unicorn validation bound to one exact ELF."""
from pathlib import Path
import importlib.util, json, traceback

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
spec=importlib.util.spec_from_file_location('psmodes_harness',HERE/'run_harness.py')
h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
ELFSHA=h.sha(h.ELF.read_bytes())
EXPECTED='0890f70dca15293eca3409f0e23b5de8b94e102b7202a4bf19e1c75021ce70f6'
if ELFSHA!=EXPECTED:raise SystemExit(f'ELF SHA mismatch: expected {EXPECTED}, got {ELFSHA}')
OUT=HERE/'results'/ELFSHA
inputs=['prior-after-rx.bin']+[f'final-{n}.bin' for n in ('ffn3_a','ffn3_b','ffn3_c','out_a','out_b','out_c')]
input_hashes={name:h.sha((h.OBS/name).read_bytes()) for name in inputs}
cases=[('normal',0,'normal'),('light',1,'normal'),('fast',2,'normal'),
       ('bad-mode-value',0,'bad-mode-value'),('bad-mode-magic',0,'bad-mode-magic'),
       ('bad-mode-complement',0,'bad-mode-complement'),('light-sample-hit',1,'light-sample-hit'),
       ('light-blind-spot',1,'light-blind-spot'),('fast-bad-output',2,'fast-bad-output'),
       ('fast-bad-out',2,'fast-bad-out'),
       ('mode-exit-tamper',0,'mode-exit-tamper'),('bad-id',0,'bad-id'),
       ('bad-iar',0,'bad-iar'),('irq-undelivered',0,'irq-undelivered'),
       ('irq-early',0,'irq-early'),('hp2-error',0,'hp2-error'),
       ('gt-not-enabled',0,'gt-not-enabled'),('ack-stuck',0,'ack-stuck')]
rows=[]
for dirname,mode,scenario in cases:
    dest=OUT/dirname
    print('RUN',dirname,'mode',mode,'scenario',scenario,flush=True)
    try:
        if h.sha(h.ELF.read_bytes())!=ELFSHA:raise RuntimeError('ELF changed during suite')
        result=h.run_one(scenario,mode,outdir=dest)
        if result['elf_sha256']!=ELFSHA:raise RuntimeError('scenario ran a different ELF')
        checks=result.get('independent_checks',{})
        row={'scenario':dirname,'injected_fault':scenario,'mode':mode,'status':'PASS',
             'terminal_safe':result['terminal_safe'],'report_state':result['report_state'],
             'rc':result['rc'],'first_error_stage':result['first_error_stage'],
             'protocol_frames':checks.get('protocol_frames',0),'logical_ops':checks.get('logical_ops',0),
             'start_count':checks.get('start_count',0),'ack_count':checks.get('ack_count',0),
             'irq_exception_entries':result['irq_exception_entries'],'eoir_tokens':result['eoir_tokens'],
             'guest_instruction_count':result['guest_instruction_count'],'elapsed_s':result['elapsed_s'],
             'evidence':str(dest.relative_to(ROOT)).replace('\\','/')}
        print('PASS',dirname,'rc',result['rc'],'stage',result['first_error_stage'],flush=True)
    except Exception as e:
        row={'scenario':dirname,'injected_fault':scenario,'mode':mode,'status':'FAIL',
             'error':f'{type(e).__name__}: {e}','traceback':traceback.format_exc(),
             'evidence':str(dest.relative_to(ROOT)).replace('\\','/')}
        print('FAIL',dirname,type(e).__name__,str(e),flush=True)
    rows.append(row)
    if dirname in ('normal','light','fast') and row['status']!='PASS':break
suite={'elf':str(h.ELF.relative_to(ROOT)).replace('\\','/'),'elf_sha256':ELFSHA,
       'command':'python build/w3d/psmodes/verify/run_suite.py',
       'unicorn_mode':'exact guest ELF; modeled MMIO/PL/GIC/DDR/GT; w3_gap cycle-skipped; no silicon claim',
       'fixtures':input_hashes,'scenarios':rows}
OUT.mkdir(parents=True,exist_ok=True)
(OUT/'suite.json').write_text(json.dumps(suite,indent=2)+'\n',encoding='utf-8',newline='\n')
print('SUITE',OUT/'suite.json',flush=True)
if any(row['status']!='PASS' for row in rows):raise SystemExit(1)
