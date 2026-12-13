"""Rebuild and simulate W3D1 PSGAP in a fresh D: scratch directory, offline."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile

src=Path(__file__).resolve().parent
repo=src.parents[5]
if __name__!='__main__' or not __debug__ or repo.drive.upper()!='D:':
    raise SystemExit('Run as a script in the D: worktree with assertions enabled')
args=argparse.ArgumentParser(description=__doc__)
args.add_argument('--part',choices=('all','build','core','independent'),default='all',
                  help='Every run rebuilds the ARM image. core runs timing, RTL and host checks.')
args.add_argument('--fixtures',type=Path,help='Local PSMODES or PSBATCH archive')
opt=args.parse_args()
pin=json.loads((src/'inputs.json').read_bytes())
files=['main.c','start.S','gic.c','irq.ld','build.py','modes.py','contract.txt']
if opt.part in ('all','core'):
    files+=['timing.py','replay.py','rtl.py','guest_trace.svh']
if opt.part in ('all','independent'):
    files+=['verify/run_harness.py','verify/run_suite.py','verify/criteria.md','verify/compat.py']
work=Path(tempfile.mkdtemp(prefix='pg-',dir=repo/'build'))
sim=work/'build/w3d'
target=sim/'psgap'
print('PSGAP_WORK',work,flush=True)
env=dict(os.environ,TEMP=str(work),TMP=str(work))
emulator=repo/'build/w3-matrix/emulator'
def sha(data):
    return hashlib.sha256(data).hexdigest()
def put(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(data)
def load(path):
    return json.loads((target/path).read_bytes())
def fixture(key):
    if key=='fixture/samples.h':
        return work/'build/w3-board-survey/ps-queue-witness-202612131454/Queue/samples.h'
    if key=='fixture/manifest.json':return sim/'data/manifest.json'
    name=key.split('/')[-1]
    if name.startswith('before-'):name='final-'+name[7:]
    return sim/'live02/observation'/name.replace('prior-before-', 'prior-after-')

archives=[repo/'artifacts/local'/name/(name+'.zip') for name in pin['fixture_packages']]
archive=opt.fixtures or next((p for p in archives if p.is_file()),None)
if not archive:
    raise SystemExit('Missing pinned local package: '+', '.join(map(str,archives)))
with zipfile.ZipFile(archive) as z:
    # Only the nine named local input files are read, never a launcher or executable.
    for key,expected in pin['members'].items():
        raw=z.read(key)
        assert sha(raw)==expected,key
        put(fixture(key),raw)
sources={}
for f in files:
    data=(src/f).read_bytes().replace(b'\r\n',b'\n')
    put(target/f,data)
    sources[f]=sha(data)
assert sources['contract.txt']==pin['contract_sha256']

def run(name,*extra,model=False):
    cmd=[sys.executable,'-I','-B']
    if model:
        # The emulator is an installed local tool, not extracted from the package.
        cmd+=['-c','import sys,runpy;sys.path.insert(0,sys.argv.pop(1));sys.argv.pop(0);runpy.run_path(sys.argv[0],run_name="__main__")',str(emulator)]
    cmd+=[str(target/name),*map(str,extra)]
    log=work/(Path(name).stem+'.log')
    print('OFFLINE_RUN',name,flush=True)
    with log.open('wb') as out:
        p=subprocess.run(cmd,cwd=target,env=env,stdout=out,stderr=subprocess.STDOUT,timeout=1400)
    if p.returncode:
        raise SystemExit(f'{name} failed, see {log}\n'+log.read_bytes()[-1600:].decode(errors='replace'))
    print('OFFLINE_OK',name,flush=True)

run('build.py')
meta=load('image-check.json')
assert not meta['deployable']
elf=meta['elf_sha256']
assert sha((target/'Image/irq.elf').read_bytes())==elf==pin['elf_sha256']
assert meta['source']=={k:sources[k] for k in pin['source']}
assert meta['source']==pin['source']
for f,h in pin['generated'].items():
    assert sha((target/'Image'/f).read_bytes())==h,f
run('modes.py')
plan=load('selectors/plan.json')
assert plan['board_results'] is None and plan['elf_sha256']==elf
summary=dict(offline=True,board_test=False,deployable=False,part=opt.part,
             source=sources,elf_sha256=elf,selector_frames={k:v['frames'] for k,v in plan['modes'].items()})
assert summary['selector_frames']==dict(FULL=146,LIGHT=128,FAST=100)
if opt.part in ('all','core'):
    run('timing.py',model=True)
    timing=load('timing/summary.json')
    assert all(r['elf_sha256']==elf and r['terminal'] and
               (r['rc']==0)==(r['scenario']=='normal') for r in timing)
    assert all(len([r for r in timing if r['mode']==name])==27 for name in plan['modes'])
    memory={r['mode']:r['guest_ddr_words'] for r in timing if 'guest_ddr_words' in r}
    assert {k:[v['in_read'] for v in rows] for k,rows in memory.items()}=={
        'FULL':[192512,593920],'LIGHT':[216,216],'FAST':[0,0]}
    summary['guest_ddr_words']=memory
    run('rtl.py',repo)
    rtl=load('rtl_results/summary.json')
    assert rtl['elf_sha256']==elf and len(rtl['results'])==6
    run('replay.py')
    host=load('host-model.json')
    assert host['elf_sha256']==elf and len(host['fail_stop'])==38
    assert [r['mode'] for r in host['pairs']]==plan['order']
    summary.update(timing_cases=len(timing),rtl_matched_int32=sum(j['matched_int32'] for j in rtl['results']),
                   host_negative=len(host['fail_stop'])+host['invalid_handoffs'],planned_pairs=len(host['pairs']))
if opt.part in ('all','independent'):
    run('verify/run_suite.py',model=True)
    suite=load('verify/results/'+elf+'/suite.json')
    assert suite['elf_sha256']==elf and suite['status']=='PASS'
    assert suite['image_check_sha256']==sha((target/'image-check.json').read_bytes())
    normal={(f'{mode}-{timing}','normal',m,timing)
            for m,mode in enumerate(('FULL','LIGHT','FAST')) for timing in ('start','wait')}
    required=normal|{('bad-mode-value','bad-mode-value',0,'wait'),('bad-id','bad-id',0,'wait'),
                     ('irq-early','irq-early',0,'wait'),('LIGHT-blind-spot','light-blind-spot',1,'wait'),
                     ('FAST-FFN3-corrupt','fast-bad-output',2,'wait'),('FAST-OUT-corrupt','fast-bad-out',2,'wait')}
    rows=suite['scenarios']
    assert len(rows)==len(required)
    assert {(s['scenario'],s['input_scenario'],s['mode'],s['irq_timing']) for s in rows}==required
    for s in rows:
        assert s['status']=='PASS'
        folder=target/'verify/results'/elf/s['scenario']
        for k in ('trace','report','audit'):
            assert sha((folder/(k+'.bin')).read_bytes())==s[k+'_sha256']
        if s['input_scenario']=='normal':
            c=s['checks']
            assert c['calibration_gap_count']==4 and c['job_gap_count']==4*(73,64,50)[s['mode']]
            assert c['protocol_frames']==4+c['job_gap_count']+c['nonjob_gap_count']
            assert c['start_count']==c['ack_count']==2
    run('verify/compat.py',model=True)
    compat=load('verify/results/'+elf+'/compat.json')
    assert compat['elf_sha256']==elf and len(compat['scenarios'])==9
    assert all(s['status']=='PASS' for s in compat['scenarios'])
    assert {s['scenario'] for s in compat['scenarios']}=={
        'bad-mode-magic','bad-mode-complement','light-sample-hit','mode-exit-tamper',
        'bad-iar','irq-undelivered','hp2-error','gt-not-enabled','ack-stuck'}
    summary.update(independent_cases=len(rows),compatibility_cases=len(compat['scenarios']))
summary['logs']={p.name:sha(p.read_bytes()) for p in sorted(work.glob('*.log'))}
(work/'result.json').write_bytes((json.dumps(summary,indent=2)+'\n').encode())
print('PSGAP_REPRODUCED',opt.part,elf,work,flush=True)
