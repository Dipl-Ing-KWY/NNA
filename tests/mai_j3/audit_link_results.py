import argparse
import hashlib
import json
import pathlib
import struct
import sys

ROOT=pathlib.Path(__file__).resolve().parents[2]
ap=argparse.ArgumentParser()
ap.add_argument('--run-root',type=pathlib.Path,default=ROOT/'build/j2-verify/j3-link02-ordered')
ap.add_argument('--out',type=pathlib.Path,required=True,help='new output directory; must not exist')
ap.add_argument('--source-root',type=pathlib.Path,default=ROOT,help='frozen source tree used to build the candidate')
ap.add_argument('--cases',nargs='+',choices=['seam','split_all','ffn3','out','last_hp2'],default=['seam','split_all','ffn3','out','last_hp2'])
args=ap.parse_args(); runs=args.run_root.resolve(); out=args.out.resolve(); source_root=args.source_root.resolve()
checkroot=(ROOT/'build/j3-check').resolve()
if ROOT not in runs.parents: raise SystemExit(f'FAIL run root must be within {ROOT}')
if ROOT not in source_root.parents and source_root!=ROOT: raise SystemExit(f'FAIL source root must be within {ROOT}')
if checkroot not in out.parents: raise SystemExit(f'FAIL output must be under {checkroot}')
if not runs.is_dir(): raise SystemExit(f'FAIL: missing run root {runs}')
if out.exists(): raise SystemExit(f'FAIL: output path already exists; choose a fresh path: {out}')
out.mkdir(parents=True)

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def s8(x): return x-256 if x>=128 else x
def oracle(a,b,m,k,n,za):
    if len(a)!=m*k or len(b)!=k*n: raise ValueError('input size mismatch')
    c=[]
    for r in range(m):
        for col in range(n):
            v=sum((a[r*k+i]-za)*s8(b[i*n+col]) for i in range(k))
            if not -(1<<31)<=v<(1<<31): raise ValueError('INT32 overflow')
            c.append(v)
    return struct.pack('<%di'%len(c),*c)
def verify(label,ap,bp,cp,m,k,n,za,observed):
    ap,bp,cp=map(pathlib.Path,(ap,bp,cp)); gotp=pathlib.Path(observed)
    expected=oracle(ap.read_bytes(),bp.read_bytes(),m,k,n,za); got=gotp.read_bytes()
    hashes=[sha(ap),sha(bp),sha(cp)]
    return {'label':label,'shape':[m,k,n,za],'input_sha256':hashes[:2],
            'canonical_C_sha256':hashes[2],'oracle_sha256':hashlib.sha256(expected).hexdigest(),
            'observed_sha256':hashlib.sha256(got).hexdigest(),'elements':m*n,
            'match_canonical':expected==cp.read_bytes(),'match_observed':expected==got}

results=[]; bindings=[]
def bind_run(label,calc=None):
    p=runs/label; d=json.loads((p/'result.json').read_text())
    for rel,h in d.get('source_sha256',{}).items():
        q=source_root/rel
        bindings.append({'case':label,'kind':'source','path':rel,'expected':h,'actual':sha(q) if q.is_file() else None,'match':q.is_file() and sha(q)==h})
    for rel,h in d.get('log_sha256',{}).items():
        q=p/rel
        bindings.append({'case':label,'kind':'log','path':rel,'expected':h,'actual':sha(q) if q.is_file() else None,'match':q.is_file() and sha(q)==h})
    op=p/'result.i32le'; bindings.append({'case':label,'kind':'output','path':'result.i32le','expected':d.get('output_sha256'),'actual':sha(op) if op.is_file() else None,'match':op.is_file() and sha(op)==d.get('output_sha256')})
    if not d.get('source_sha256') or not d.get('log_sha256') or not d.get('output_sha256') or not d.get('inputs',{}).get('sha256'): raise SystemExit(f'FAIL incomplete evidence pins: {label}')
    if calc is not None:
        expected=calc['input_sha256']+[calc['canonical_C_sha256']]
        declared=d['inputs']['sha256']
        bindings.append({'case':label,'kind':'declared-inputs','expected':expected,'actual':declared,'match':declared==expected})
        if d.get('output_sha256')!=calc['observed_sha256']: raise SystemExit(f'FAIL declared output hash mismatch: {label}')
G=ROOT/'contracts/mai_v2_j13/golden/seam'; S=ROOT/'contracts/mai_v2_j13/golden/split_all'
if 'seam' in args.cases: results.append(verify('frozen-seam',G/'a.u8',G/'b.i8',G/'c.i32le',1,2433,17,131,runs/'seam/result.i32le')); bind_run('seam',results[-1])
if 'split_all' in args.cases: results.append(verify('frozen-split-all',S/'a.u8',S/'b.i8',S/'c.i32le',33,2433,193,129,runs/'split_all/result.i32le')); bind_run('split_all',results[-1])
B=pathlib.Path('D:/Github_Project/Bienenstock-J2-Link/build/link/handoff')
for label,sub,m,k,n,za in [('ffn3','ffn3',32,640,192,1),('out','',32,2432,192,76)]:
    if label not in args.cases: continue
    p=B/sub if sub else B; case=json.loads((p/'case.json').read_text())
    if (case.get('m'),case.get('k'),case.get('n'),case.get('za'))!=(m,k,n,za): raise SystemExit(f'FAIL: {label} metadata mismatch')
    results.append(verify(label,p/'A.bin',p/'B.bin',p/'C.bin',m,k,n,za,runs/f'{label}/result.i32le')); bind_run(label,results[-1])

def failure_predicate(d):
    return bool(d.get('status')=='PASS' and d.get('worker',{}).get('ok') is False
      and d['worker'].get('published')==0 and d['worker'].get('isolated')==1
      and d['worker'].get('reason')=='quarantine' and d.get('tiles')
      and d['tiles'][-1].get('ticks',{}).get('ack')==-1 and d['worker'].get('confirmed')==7)
F=json.loads((runs/'last_hp2/result.json').read_text()) if 'last_hp2' in args.cases else None
last=None
mutation_rejects=None
if F is not None:
    bind_run('last_hp2')
    last={'status':F.get('status'),'worker':F.get('worker'),'tiles':len(F.get('tiles',[])),
          'last_tile_terminal':F['tiles'][-1].get('terminal') if F.get('tiles') else None,
          'last_tile_ack':F['tiles'][-1].get('ticks',{}).get('ack') if F.get('tiles') else None,
          'failure_is_fail_closed':failure_predicate(F)}
    variants=[]
    for key,value in [('published',1),('isolated',0),('ack',0)]:
        x=json.loads(json.dumps(F))
        if key=='ack': x['tiles'][-1]['ticks']['ack']=value
        else: x['worker'][key]=value
        variants.append(not failure_predicate(x))
    mutation_rejects={'published_1_rejected':variants[0],'isolated_0_rejected':variants[1],'late_ack_rejected':variants[2]}
    if not all(variants): raise SystemExit('FAIL: failure predicate accepted a mutation')

all_match=bool(results) and all(x['match_canonical'] and x['match_observed'] for x in results)
complete=set(args.cases)=={'seam','split_all','ffn3','out','last_hp2'}
report={'method':'Independent unbounded integer accumulation; unsigned activation minus Za; signed int8 weight; little-endian INT32 serialization',
 'run_root':str(runs),'source_root':str(source_root),'selected_cases':args.cases,'cases':results,'elements_total':sum(x['elements'] for x in results),
 'binding_checks':len(bindings),'binding_mismatches':[x for x in bindings if not x['match']],'bindings_match':bool(bindings) and all(x['match'] for x in bindings),'all_match':all_match,'complete_campaign':complete,'status':'PASS' if complete and all_match and F is not None and failure_predicate(F) and bindings and all(x['match'] for x in bindings) else 'PARTIAL','last_hp2_failure':last,'negative_mutation_checks':mutation_rejects,
 'failure_is_fail_closed':failure_predicate(F) if F is not None else None}
(out/'oracle-report.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
if report['status']!='PASS': sys.exit(2)
