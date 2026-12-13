"""Replay both board archives without launching XSDB or executing files from the archives.

Run from repository root with -I -B. Arguments are the two local ZIPs (old first),
the expected new archive SHA256 and an output directory for the derived tables.
"""
from pathlib import Path
import sys
import csv
import hashlib
import json
import re
import statistics as st
import struct
import zipfile

if not __debug__:
    raise SystemExit('Checks require Python assertions')
sys.path.insert(0,str(Path(__file__).resolve().parent))
import replay as gap
sys.path.insert(0,str(Path('tests/dma/board/w3_standalone/diag/psmodes/verify').resolve()))
import replay_board as old

OLD_SHA='405bacc393bfa5d6252237139015e0233220f87246cf552d320ed98bd166f312'
OLD_ID='9d3dcf4b218c4b59a3a2fe3406d6796e'
NEW_ELF='de9a10c0994c85b94695ea569e29c250475945fe4cee3534c10796fa869fb8e1'
PIN_SHA='35acdc151c861399682ec98445e25b87f55df4fd35ada985311be237087783d7'
HOST_SHA='40580187bcbb687fed199f498c92e8208e075611bb73bcce9e13995ba8fbb250'
MODES=old.MODES
delta=old.delta
def sha(data):
    return hashlib.sha256(data).hexdigest()

def validate(z):
    index=json.loads(z.read('capture.json'))
    assert len(set(z.namelist()))==len(z.namelist())
    assert set(z.namelist())==set(index)|{'capture.json'}
    for name,digest in index.items():
        assert sha(z.read(name))==digest,name

def warm(z,previous):
    root=zipfile.Path(z)
    p=root/'build/w3d/psgap'
    last=p/'live01'
    meta=json.loads((p/'image-check.json').read_bytes())
    prior=root/'build/w3d/psmodes/board02'
    begin=json.loads((prior/'tap-session.json').read_bytes())
    session=json.loads((last/'tap-session.json').read_bytes())
    assert session['result']=='PSGAP_SESSION_OK' and not session['remaining_listeners']
    assert session['prior_session']==begin['session']==OLD_ID and session['arrival_utc']==begin['arrival_utc']
    assert session['client_rc']==session['server_rc']==0
    assert session['job_starts_logged']==session['matrix_jobs']==18
    assert session['cpu1_release'] is False and session['reload_allowed'] is False
    assert session['slcr_allowed']==54 and session['pair_limit']==9
    for name in ('bit_sha256','xsa_sha256'):
        assert session[name]==begin[name]
    assert session['elf_sha256']==meta['elf_sha256']==NEW_ELF==sha((p/'Image/irq.elf').read_bytes())
    assert meta==gap.META
    assert sha((last/'pins.json').read_bytes())==session['pins_sha256']==PIN_SHA
    assert sha((last/'run-once.ps1').read_bytes())==HOST_SHA
    for name,field in [('ps','script'),('bind','bind'),('stages','stages')]:
        assert sha((last/(name+'.tcl')).read_bytes())==session[field+'_sha256']
    assert 'debug-poll-enable 0' in session['server_command']
    log=(last/'tap.stdout').read_text(encoding='utf-8').replace('\r','')
    assert log.rstrip().endswith('DISCONNECTED\nPSGAP_SESSION_OK')
    assert not re.search('PS_STOP|ERROR|FAIL|FATAL',(last/'tap.stderr').read_text(encoding='utf-8'),re.I)
    assert session['observed_stages']==re.findall(r'^PASSED (\w+) ',log,re.M)==(
        ['C1','C2']+['C3','C4','C5','C6']*9)
    for prefix,n in [('BEGIN LOAD ',0),('BEGIN DOW ',0),('BEGIN CON ',9),('PL_RESET_BIT0 ',18),
                     ('GIC_SNAPSHOT ',37),('TARGET_START_ACK_ONCE ',18),('IRQ63_JOB ',18),
                     ('DDR_MATCH ',60),('PAIR_CONFIRMED ',9),('PA_WRITE ',38),('PRIOR_INTACT ',10)]:
        assert len(re.findall('^'+prefix,log,re.M))==n,prefix
    order=re.findall(r'^PAIR (\d+) (\d+) (\w+)$',log,re.M)
    assert order==[(str(i),str(m),MODES[m].lower()) for i,m in enumerate(old.ORDER,1)]
    clock=re.search(r'^CLOCK_SAMPLE \{([\d ]+)\} (.+)$',log,re.M)
    periods=list(map(int,clock[1].split()))
    assert len(periods)==7 and all(9950000<=v<=10050000 for v in periods)
    t0,t1,a,b,c,d=map(int,clock[2].split()[:6])
    assert a<=b<c<=d and 95<=delta(t1,t0)/(d-a)<=100.5 and 99.5<=delta(t1,t0)/(c-b)<=105
    confirmed=re.split(r'^PAIR \d+ \d+ \w+$',log,flags=re.M)[1:]
    old.OBS=root/'build/w3d/live02/observation'
    ref,expected=old.canonical_inputs()
    assert sha(ref)==previous['canonical_input_sha256']['prior-after-rx.bin']
    pairs=[]
    for i,chunk in enumerate(confirmed,1):
        m=old.ORDER[i-1]
        assert f'CHECKED {i} {m}\n' in chunk and f'PAIR_CONFIRMED {i} ' in chunk
        assert 'GIC_SNAPSHOT end ' in chunk and 'pending=00000000,00000000,00000000' in chunk
        pair=last/f'observation/pair{i}'
        assert (pair/'after-ref.bin').read_bytes()==ref
        assert sha((pair/'rx-after.bin').read_bytes())==meta['loads'][0]['sha']
        for name,witness in [('psrx','rx-after'),('psreport','irq-report'),('psaudit','irq-trace')]:
            assert (pair/f'after-{name}.bin').read_bytes()==(prior/f'observation/pair9/{witness}.bin').read_bytes()
        selector=bytes(448*4)+struct.pack('<III',0x4d4f4445,m,old.MASK^m)+bytes(61*4)
        for prefix in ('','read-1-','read-2-'):
            assert (pair/(prefix+'0x09440000.bin')).read_bytes()==selector
        raw=(pair/'irq-report.bin').read_bytes()
        audit=(pair/'irq-trace.bin').read_bytes()
        w=struct.unpack('<512I',raw)
        assert w[416:419]==(1,1,1)
        for off in range(0,464,16):
            row=' '.join(f'{v:08x}' for v in w[off:off+16])
            assert f'CPU_REPORT {off} {{{row}}}\n' in chunk
        regs=[(int(op,16),int(v,16)) for op,v in re.findall(r'^W3D_REG C6 (\w+) (\w+)$',chunk,re.M)]
        assert regs==list(zip([33,5,6,18,19,24,47,37,38,39,40,44,45,46],
                             [70,0,0,0,0,65536,7,w[314],36480,31616,3072,80,70,384]))
        checks=gap.decode(m,raw,audit,expected_bpr=2)
        _,regions=old.verify_ddr(pair,m,ref,expected)
        assert regions==previous['pairs'][i-1]['ddr']
        pairs.append(dict(pair=i,mode=MODES[m],ddr=regions,report=checks['report_sha256'],
                          trace=checks['audit_sha256'],short_frames=w[462],long_frames=w[463],
                          min_job_gt=w[423],min_nonjob_gt=w[461]))
    return dict(session=session['session'],prior=OLD_ID,elf_sha256=NEW_ELF,windows=periods,
                host_bracket_mhz=[delta(t1,t0)/(d-a),delta(t1,t0)/(c-b)],pairs=pairs)

def measure(z,rev):
    base='build/w3d/'+('psmodes/board02' if rev=='before' else 'psgap/live01')
    log=z.read(base+'/tap.stdout').decode()
    stages=[(k,int(v)) for k,v in re.findall(r'^PASSED (\w+) (\d+)',log,re.M)]
    jobs=[]
    pairs=[]
    for i,mode in enumerate(old.ORDER,1):
        w=struct.unpack('<512I',z.read(f'{base}/observation/pair{i}/irq-report.bin'))
        assert w[449]==mode
        dp=delta(w[433],w[430])
        low=(delta(w[431],w[429])-1)/(dp+1)
        high=(delta(w[432],w[428])+1)/(dp-1)
        hz=st.median(w[17:25:3])/1e5
        gt=hz*(low+high)/2
        assert 320<gt<350
        ms=lambda a,b:delta(a,b)/gt/1e3
        ident=dict(revision=rev,pair=i,mode=MODES[mode])
        start=len(stages)-36+(i-1)*4
        host=[stages[x][1]-stages[x-1][1] for x in range(start,start+4)]
        for j,k in enumerate((640,2432)):
            r=w[160+j*128:288+j*128]
            irq=w[96+j*32:128+j*32]
            h=r[44:58]
            call=ms(h[13],h[0])
            gap_ms=r[64]/gt/1e3
            pl_mhz=r[4]/1e5
            pl_us=r[26]/pl_mhz
            count=32*192*2*k
            jobs.append(dict(**ident,job=('FFN3','OUT')[j],K=k,call_ms=call,jobs_per_s=1e3/call,
                ps_gops=count/call/1e6,descriptor_ms=ms(h[13],h[2]),start_ms=ms(h[13],h[4]),
                pre_descriptor_ms=ms(h[2],h[0]),desc_start_ms=ms(h[4],h[2]),start_isr_us=ms(irq[16],h[4])*1e3,
                irq_wait_return_ms=ms(h[7],h[4]),status_ms=ms(h[8],h[7]),telemetry_ms=ms(h[9],h[8]),
                ack_eoi_ms=ms(h[12],h[9]),post_eoi_ms=ms(h[13],h[12]),frames=r[59],
                frame_gap_ms=gap_ms,gap_pct=gap_ms*100/call,scan_in_gap_ms=r[65]/gt/1e3,
                words_in_gap_pre=r[62],words_in_gap_post=r[63],scan_words_each=r[60],
                min_gap_gt=w[423] if rev=='before' else r[72],pl_cycles=r[26],pl_us=pl_us,pl_gops=count/pl_us/1e3,
                pl_mhz=pl_mhz,pl_read_MBps=r[18]/pl_us,read_B=r[18],write_B=r[19],
                hp0_read_B=r[27]*8 if mode!=2 else None,hp2_read_B=r[28]*8 if mode!=2 else None,
                irq63_count=irq[0],iar=irq[1],eoir=irq[6]))
        total=sum(v['call_ms'] for v in jobs[-2:])
        pairs.append(dict(**ident,gt_mhz=gt,fclk_mhz=hz,calls_ms=total,calls_pairs_s=1e3/total,
            ffn3_to_out_ms=ms(w[345],w[204]),gt_window_ms=ms(w[422],w[420]),
            intercheck_ms=ms(w[455],w[454]),prep_ms=ms(w[457],w[456]),
            host_staging_ms=host[0],host_reset_ms=host[1],host_run_and_receipt_ms=host[2],host_audit_ms=host[3],
            gt_pl_lo=low,gt_pl_hi=high))
    return jobs,pairs,stages[-1][1]

def summary(jobs,pairs,rev):
    out={}
    for mode in MODES:
        out[mode]={}
        for job in ('FFN3','OUT','PAIR'):
            rows=[r for r in (pairs if job=='PAIR' else jobs)
                  if r['revision']==rev and r['mode']==mode and r.get('job','PAIR')==job]
            assert len(rows)==3
            med={k:st.median(r[k] for r in rows) for k,v in rows[0].items()
                 if k!='pair' and isinstance(v,(int,float))}
            if job!='PAIR':
                med.update(min_ms=min(r['call_ms'] for r in rows),max_ms=max(r['call_ms'] for r in rows))
            out[mode][job]=med
    return out

def main(before,after,after_sha,out):
    assert sha(before.read_bytes())==OLD_SHA and sha(after.read_bytes())==after_sha.lower()
    with zipfile.ZipFile(before) as a, zipfile.ZipFile(after) as b:
        validate(a)
        validate(b)
        prev=old.replay(a)
        result=warm(b,prev)
        j0,p0,t0=measure(a,'before')
        j1,p1,t1=measure(b,'after')
    for i,(before_job,after_job) in enumerate(zip(j0,j1,strict=True)):
        for k in ('mode','pair','job','K','frames','scan_words_each','read_B','write_B',
                  'hp0_read_B','hp2_read_B','irq63_count','iar','eoir'):
            assert before_job[k]==after_job[k],(i,k)
        check=prev['pairs'][i//2]['jobs'][i%2]
        assert abs(before_job['call_ms']*1000-check['r44_to_r57_us'])<1e-6
    m0=summary(j0,p0,'before')
    m1=summary(j1,p1,'after')
    speed={}
    for mode in MODES:
        speed[mode]={}
        for key in ('FFN3','OUT','PAIR'):
            left,right=m0[mode][key],m1[mode][key]
            cols=('calls_ms','ffn3_to_out_ms','gt_window_ms') if key=='PAIR' else ('call_ms','descriptor_ms','start_ms','frame_gap_ms','pl_us')
            speed[mode][key]={k:left[k]/right[k] for k in cols}
            print(mode,key,*(round(v,5) for v in (left[cols[0]],right[cols[0]],speed[mode][key][cols[0]])))
    out.mkdir(parents=True,exist_ok=True)
    for name,rows in [('pairs.csv',p0+p1),('comparison.csv',j0+j1)]:
        with (out/name).open('w',encoding='utf-8',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
            writer.writeheader()
            for row in rows:
                writer.writerow({k:round(v,8) if isinstance(v,float) else v for k,v in row.items()})
    result.update(before_sha256=OLD_SHA,after_sha256=after_sha,previous_elf=prev['elf_sha256'])
    for name,data in [('verified.json',result),('medians.json',dict(before=m0,after=m1,speedup=speed,
            elapsed_to_last_stage_ms=[t0,t1]))]:
        (out/name).write_bytes((json.dumps(data,sort_keys=True,indent=2)+'\n').encode())
    print('PSGAP_COMPARE_OK',result['session'])

if __name__=='__main__':
    if len(sys.argv)!=5:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3],Path(sys.argv[4]))
