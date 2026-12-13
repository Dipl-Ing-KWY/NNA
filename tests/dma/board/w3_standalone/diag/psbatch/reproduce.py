"""Rebuild CPU0 in a new scratch directory, then run only local models and archive checks."""
from pathlib import Path
import tempfile,hashlib,zipfile,sys,json,subprocess,os
if not __debug__:raise SystemExit('Run without -O')
src=Path(__file__).resolve().parent
repo=src.parents[5]
report=repo/'reports/P7-003/20261213-w3d-psbatch'
manifest=json.loads((report/'manifest.json').read_bytes())
package=repo/manifest['package']
archive=package/'W3D1-PSBATCH-e694b9a3.zip'
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
assert sha(archive)==manifest['sha256'][archive.name]
res=subprocess.check_output([sys.executable,'-I','-B',str(src/'replay.py'),str(archive)])
assert json.loads(res)==json.loads((report/'verified.json').read_bytes())
print('ARCHIVE_AND_INT32_OK',archive)
work=Path(tempfile.mkdtemp(prefix='psbatch-recheck-',dir=repo/'build'))
sim=work/'build/w3d'
target=sim/'psbatch'
old=sim/'live02/observation'
psq=work/'build/w3-board-survey/ps-queue-witness-202612131454'
unicorn=repo/'build/w3-matrix/emulator'
env=dict(os.environ,TMP=str(work),TEMP=str(work))
def put(p,b):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(b)
def run(script,*args,model=False):
    cmd=[sys.executable,'-I','-B']
    if model:cmd+=['-c','import sys,runpy;sys.path.insert(0,sys.argv.pop(1));sys.argv.pop(0);runpy.run_path(sys.argv[0],run_name="__main__")',str(unicorn)]
    cmd+=[str(target/script),*args]
    p=subprocess.run(cmd,cwd=target,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    (work/(Path(script).stem+'.log')).write_bytes(p.stdout)
    if p.returncode:raise SystemExit(p.stdout[-1800:].decode(errors='replace'))
    print('OFFLINE_OK',script)
with zipfile.ZipFile(archive) as z:
    meta=json.loads(z.read('image-check.json'))
    for k in ['build.py','start.S','main.c','gic.c','irq.ld','replay.py','compare.py']:
        raw=(src/k).read_bytes().replace(b'\r\n',b'\n')
        assert raw==z.read(k).replace(b'\r\n',b'\n'),k
        put(target/k,raw)
    # No hardware runner is extracted. Tcl is interpreted only by the local mock.
    for k in ['timing.py','live01/bind.tcl','live01/ps.tcl','live01/stages.tcl','fixture/report.bin','fixture/audit.bin','live01/elf.tcl','live01/offline.py','verify/run_harness.py','verify/run_suite.py']:
        put(target/k,z.read(k))
    put(psq/'Queue/samples.h',z.read('fixture/samples.h'))
    put(psq/'tap.stdout',z.read('fixture/psq.stdout'))
    for key,name in [('rx','prior-after-rx'),('rw','prior-after-rw'),('psq','psq-report'),('code','read-2-0x08100000'),('report','prior-after-report')]:
        raw=z.read('live01/observation/pair1/prior-before-'+key+'.bin')
        put(psq/'observation'/(name+'.bin'),raw)
        if key=='rx':put(old/'prior-after-rx.bin',raw)
    for name,source in [('rx-after','code'),('irq-report','report'),('irq-trace','trace')]:
        put(sim/'psirq/live01/observation'/(name+'.bin'),z.read('live01/observation/pair1/psirq-before-'+source+'.bin'))
    for name,source in [('rx-after','code'),('irq-report','report'),('irq-trace','trace'),('psirq-after-rw','psirq-rw')]:
        witness=('pstime-before-'+source if source!='psirq-rw' else 'psirq-before-rw')
        put(sim/'pstime/live01/observation/pair3'/(name+'.bin'),z.read('live01/observation/pair1/'+witness+'.bin'))
    put(target/'contract.txt',z.read('contract.txt'))
    put(sim/'data/manifest.json',z.read('fixture/manifest.json'))
    for job in ['ffn3','out']:
        for ext in 'abc':
            k=job+'_'+ext
            put(old/('final-'+k+'.bin'),z.read('live01/observation/pair1/before-'+k+'.bin'))
            for suffix in ['.bin','.expected']:put(sim/'data'/(k+suffix),z.read('fixture/'+k+suffix))
    # Prove the checkout and the original build inputs give the same ELF.
    run('build.py')
    check=json.loads((target/'image-check.json').read_bytes())
    assert check['source']=={k:sha(target/k) for k in meta['source']}
    assert dict(check,source=meta['source'])==meta
    assert (target/'Image/irq.elf').read_bytes()==z.read('Image/irq.elf')
    for k in meta['source']:put(target/k,z.read(k))
    run('build.py')
    assert json.loads((target/'image-check.json').read_bytes())==meta
    for k in ['irq.elf','irq-0.bin','irq-1.bin','irq-2.bin']:assert (target/'Image'/k).read_bytes()==z.read('Image/'+k)
    run('timing.py',model=True)
    for mode in ('FF','FW','WF','WW'):
        for name in ('report','trace'):
            k=f'timing/{mode}-{name}.bin'
            assert (target/k).read_bytes()==z.read(k)
    timing=json.loads((target/'timing/summary.json').read_bytes())
    frozen=json.loads(z.read('timing/summary.json'))
    assert len(timing)==len(frozen)==17
    for a,b in zip(timing,frozen,strict=True):
        assert a.keys()==b.keys() and all(a[k]==b[k] for k in b if k!='elapsed_s')
    run('live01/offline.py')
    h=json.loads((target/'live01/offline.json').read_bytes())
    before=json.loads(z.read('live01/offline.json'))
    assert h.keys()==before.keys() and set(h['tests'])==set(before['tests'])
    for k,v in h['tests'].items():
        assert v['rc']==int(k!='ok') and v['counts']==before['tests'][k]['counts'] and v.get('data_writes')==before['tests'][k].get('data_writes')
    run('verify/run_suite.py',model=True)
    base='verify/results/'+meta['elf_sha256']
    suite=json.loads((target/base/'suite.json').read_bytes())
    frozen=json.loads(z.read(base+'/suite.json'))
    assert len(suite['scenarios'])==len(frozen['scenarios'])>=12
    for item,saved in zip(suite['scenarios'],frozen['scenarios'],strict=True):
        assert item['status']=='PASS' and item.keys()==saved.keys()
        assert all(item[k]==saved[k] for k in saved if k!='elapsed_s')
        for f in ['report.bin','audit.bin','trace.bin']:
            name=base+'/'+item['scenario']+'/'+f
            assert (target/name).read_bytes()==z.read(name),name
    oracle=json.loads((target/base/'normal/run.json').read_bytes())
    assert oracle['terminal'] and oracle['elf_sha256']==meta['elf_sha256'] and oracle['report_state']==2 and oracle['rc']==0
    assert oracle['irq_exception_entries']==oracle['iar_read_count']==2 and oracle['eoir_tokens']==[63,63]
print('PSBATCH_REPRODUCED',meta['elf_sha256'],work)
