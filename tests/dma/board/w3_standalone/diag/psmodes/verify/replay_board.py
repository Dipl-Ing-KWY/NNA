"""Read the PSMODES capture without running any code inside it or opening a device.

Usage: python -I -B replay_board.py W3D1-PSMODES-BOARD-<session>.zip [SHA256]
The archive format preserves the isolated workspace's build/ paths.
"""
from __future__ import annotations
import hashlib, json, statistics, struct, sys, re, zipfile
from pathlib import Path

if not __debug__:
    raise SystemExit('Validation requires assertions enabled')
MASK=0xffffffff
MAGIC=0x34514749
MODES=('FULL','LIGHT','FAST')
ORDER=(0,1,2,1,2,0,2,0,1)
READY=[5,6,18,19,24,47]
IDENT=[32,0,1,2,3]
TELEM=(list(range(14,24))+list(range(37,47)),[14,15,16,17,18,19,21,37,38,39,40],[16,17,18,19,37])
RX_OFFSETS=((0x2710,20480),(0x7710,122880),(0x25710,24576),(0x2b710,77824),(0x3e710,466944),(0xb0710,24576))
NAMES=('ffn3_a','ffn3_b','ffn3_c','out_a','out_b','out_c')
JOB_LAYOUT=((0,640,1,('ffn3_a','ffn3_b','ffn3_c')),(1,2432,114,('out_a','out_b','out_c')))


def sha(data:bytes)->str:return hashlib.sha256(data).hexdigest()
def delta(a:int,b:int)->int:return (a-b)&MASK
def take_factory(trace):
    pos=0
    def take(op,want=None):
        nonlocal pos
        assert pos<len(trace),('trace underrun',pos,op)
        got,value=trace[pos]
        assert got==op and (want is None or value==want),(pos,hex(got),hex(value),op,want)
        pos+=1
        return value
    def batch(codes,values):
        assert len(codes)==len(values)
        for op,value in zip(codes,values):take(op,value)
    return take,batch,lambda:pos

def operations(mode):
    begin=[47] if mode==2 else READY
    confirm=[33,47] if mode==2 else [5,6,24,33,47]
    result=IDENT+begin+[33]+list(range(64,71))+list(range(7,14))+READY+[33,35,81,33,5,6,24,47]+TELEM[mode]+confirm+[82]+READY+[33]
    assert len(result)==(73,64,50)[mode]
    return result

def guard_matches(name,raw):
    n=len(raw); pre=raw[:4096];post=raw[-4096:]
    return (pre==hashlib.shake_256(('W3D1:pre:'+name).encode()).digest(4096)
            and post==hashlib.shake_256(('W3D1:post:'+name).encode()).digest(4096))

def canonical_inputs():
    ref=(OBS/'prior-after-rx.bin').read_bytes()
    assert len(ref)==747296
    files={}
    for i,name in enumerate(NAMES):
        b=(OBS/f'final-{name}.bin').read_bytes()
        off,n=RX_OFFSETS[i]
        assert len(b)==n+8192 and b[4096:-4096]==ref[off:off+n]
        assert guard_matches(name,b)
        files[name]=b
    return ref,files

def independent_dot(ref,job):
    j,k,za,names=job
    xa,wb,_=names
    xoff=RX_OFFSETS[NAMES.index(xa)][0]
    boff=RX_OFFSETS[NAMES.index(wb)][0]
    x=ref[xoff:xoff+32*k]
    b=memoryview(ref[boff:boff+k*192]).cast('b')
    out=[]
    for row in range(32):
        rowdata=x[row*k:row*k+k]
        for col in range(192):
            c=b[(col//16)*k*16+col%16:(col//16+1)*k*16:16]
            assert len(c)==k
            out.append(sum((v-za)*w for v,w in zip(rowdata,c,strict=True)))
    assert len(out)==6144 and all(-(1<<31)<=v<(1<<31) for v in out)
    return struct.pack('<6144i',*out)

def verify_ddr(pairdir,mode,ref,expected,provided=None):
    ddr={};rows=[]
    for i,name in enumerate(NAMES):
        raw=provided[name] if provided is not None else (pairdir/f'after-{name}.bin').read_bytes()
        offset,n=RX_OFFSETS[i]
        assert len(raw)==n+8192,(name,len(raw),n)
        assert raw[:4096]==expected[name][:4096] and raw[-4096:]==expected[name][-4096:],(name,'guard differs from canonical fixture')
        assert guard_matches(name,raw),(name,'guard pattern')
        if name.endswith('_c'):
            job=JOB_LAYOUT[0 if name=='ffn3_c' else 1]
            golden=independent_dot(ref,job)
            assert expected[name][4096:-4096]==golden,(name,'pinned golden does not match independent INT32 dot')
            payload=raw[4096:-4096]
            assert payload==golden,(name,'captured result differs from independent INT32 dot')
            expected_sha=sha(golden)
        else:
            assert raw[4096:-4096]==expected[name][4096:-4096],(name,'captured input changed')
            payload=raw[4096:-4096];expected_sha=sha(expected[name][4096:-4096])
        ddr[name]=raw
        rows.append(dict(name=name,bytes=len(raw),payload_bytes=n,payload_sha256=sha(payload),whole_region_sha256=sha(raw),golden_payload_sha256=expected_sha,guards='match'))
    return ddr,rows

def decode(mode,report,audit,ddr_dir,ref,expected,provided_ddr=None,expected_bpr=2):
    assert mode in range(3) and len(report)==2048 and len(audit)==8192
    w=list(struct.unpack('<512I',report)); assert w[:8]==[MAGIC,2,0,0,0,0,0,770]
    assert w[13:16]==[2,2,2] and w[25]==3 and w[29]&0x3ff==0x1df and w[31]==int(META['audit'],0)
    assert w[37]==2 and w[58]&15==0 and w[59]&15==15 and w[62]==0
    assert w[12]==(2*w[30]-1)%255+1 and w[63]==(w[12]<<24)+0x7f0000
    assert w[64:69]==[MAGIC,0,0,0,expected_bpr] and w[69:75]==[0,1<<31,0,0,128,1]
    assert w[75:78]==[0x55555555,1023,255] and w[79:82]==[1,0,65] and w[92:95]==[1,0,0]
    # PSMODES does not modify BPR. Board captures use the independently
    # established live baseline 2; the offline timing model uses 0.
    assert w[85]==expected_bpr,("GICC_BPR setup snapshot changed",w[85],expected_bpr)
    assert w[448:454]==[0x4d4f4445,mode,MASK^mode,3 if mode else 0,3,int(mode>0)]
    trace=list(struct.iter_unpack('<II',audit));assert 0<w[30]<=1024 and all(x==(0,0) for x in trace[w[30]:]);trace=trace[:w[30]]
    take,batch,pos=take_factory(trace)
    tag=w[420]
    t=lambda v:delta(v,tag)
    start=(w[419]<<32)|w[420];end=(w[421]<<32)|w[422];duration=end-start
    assert 0<duration<=MASK and w[416] in (0,1,8,9)
    assert w[417:419]==[w[416]|1,w[416]] and w[423]>=350000 and w[424:427]==[2*w[30]-4,2,0]
    take(34,w[430]);take(34,w[433]);dp=delta(w[433],w[430]);lo=delta(w[431],w[429]);hi=delta(w[432],w[428])
    assert 100000<=dp<=100000000 and 3.30<=lo/dp<=hi/dp<=3.37
    assert 0<t(w[428])<=t(w[429])<t(w[431])<=t(w[432])<duration
    rmin=(lo-1)/(dp+1);rmax=(hi+1)/(dp-1);ratio=(rmin+rmax)/2
    take(32,0x57443331);take(33,6);batch(IDENT,[0x57443331,0x4d4a5631,0xf6060003,0xf6064301,1]);batch(READY,[0,0,0,0,0x10000,7])
    prev=take(36);windows=[]
    for _ in range(96):
        before=take(36);period=take(35);after=take(36)
        assert prev<=before<=after<=before+10 and 9950000<=period<=10050000
        if before>prev and before>=3:
            windows.extend((before,period,after));prev=after
            if len(windows)==9:break
    assert windows==w[16:25]
    ps_mhz=statistics.median(windows[1::3])/100000
    assert rmin*ps_mhz>320 and rmax*ps_mhz<350 and w[423]/(rmax*ps_mhz)>=1000
    gt_mhz=ratio*ps_mhz
    jobs=[];expected_ops=operations(mode)
    for j,(jidx,k,za,names) in enumerate(JOB_LAYOUT):
        irq=w[96+32*j:128+32*j]
        assert irq[:2]==[1,63] and irq[2]&0xff==0x5f and irq[3]&0x9f==0x92 and irq[4]&255==0
        assert irq[5:12]==[1<<31,63,0,0,1,0,1023] and irq[13:16]==[1<<31,1023,0]
        assert 0x09300000<=irq[12]-4<0x09300000+META['loads'][0]['memsz']
        m=w[160+128*j:288+128*j];full=6144 if mode==0 else 0
        assert m[:4]==[0xf006+32*j,1,full,0xfef706+32*j] and 9950000<=m[4]<=10050000 and not m[5]&128
        assert m[6:16]==[1,0xfef717+j*32,2,0,65537,7,(6144,32,0)[mode],1,65536,1] and m[43]==full
        desc=[2-j,1+j,0]+[0x08401000+(j<<22)+(o<<20) for o in range(3)]+[114 if j else 1]
        assert m[36:43]==desc
        first=pos();batch(IDENT,[0x57443331,0x4d4a5631,0xf6060003,0xf6064301,1])
        if mode==2:take(47,7)
        else:batch(READY,[0,0,0,0,0x10000,7])
        take(33,m[0])
        for op in range(64,71):take(op,0xacce0000|op)
        batch(range(7,14),desc);batch(READY,[0,0,0,0,0x10000,7]);take(33,m[3]);take(35,m[4])
        take(81,0xacce0051);batch([33,5,6,24,47],m[7:12])
        for op in list(range(14,24))+list(range(37,47)):
            value=m[op+2 if op<24 else op-11]
            if op in TELEM[mode]:take(op,value)
            else:assert value==0,(mode,j,op,value)
        if mode!=2:batch([5,6,24],[2,0,65537])
        take(33,m[7]);take(47,7);take(82,0xacce0052);batch(READY,[0,0,0,0,0x10000,7]);take(33,38+32*j)
        assert [p for p,v in trace[first:pos()]]==expected_ops
        assert m[18:22]==[224*k,24576,0,0] and 24*k<=m[26]<8000000
        if mode!=2:
            assert m[16:18]==[150 if j else 52,384] and m[23]>=24*k and m[26]==m[23]+2
            assert m[27:30]==[15*k,13*k,3072]
        if mode==0:assert m[22]==24*k and m[24]<=2*m[23] and m[25]<=m[23] and m[30:36]==[15*k//16,13*k//16,384,80 if j else 27,70 if j else 25,384]
        n=len(expected_ops);nw=(56*k+12288,108,0)[mode]
        assert m[58:62]==[n,2*n,nw,nw] and m[66]==0x42415433 and m[69:72]==[nw,nw,mode]
        if mode==0:assert 0<m[62]<=nw and 0<m[63]<=nw and 0<m[65]<=m[64] and m[67:69]==[9,0]
        else:assert not any(m[62:64]+m[65:66]+m[67:69])
        v=list(map(t,m[44:58]));entry,iar=map(t,irq[16:18])
        assert all(a<b for a,b in zip(v,v[1:])) and v[-1]<duration and v[4]<entry<=iar<=v[7]
        assert (entry-v[4]+2)*(dp+1)>=m[26]*(lo-1)
        assert n*700000<=m[64]<=v[13]-v[0]
        pl_us=m[26]/(m[4]/100000)
        entry_data=dict(job=('FFN3','OUT')[j],M=32,K=k,N=192,Za=za,ops=n,frames=2*n,scan_words=nw,
            r44_to_r57_gt=v[13]-v[0],r46_to_r57_gt=v[13]-v[2],r48_to_r57_gt=v[13]-v[4],
            r44_to_r57_us=(v[13]-v[0])/gt_mhz,r46_to_r57_us=(v[13]-v[2])/gt_mhz,r48_to_r57_us=(v[13]-v[4])/gt_mhz,
            pl_cycles=m[26],pl_mhz=m[4]/100000,pl_us=pl_us,estimated_gops=32*192*k*2/(pl_us*1000),
            op16_bytes=m[18],op17_bytes=m[19],read_MBps=m[18]/pl_us,
            hp0_read_bytes=(m[27]*8 if mode!=2 else None),hp2_read_bytes=(m[28]*8 if mode!=2 else None),hp0_write_bytes=(m[29]*8 if mode!=2 else None),
            overlap_words=m[62:64] if mode==0 else None,irq_count=irq[0],iar=irq[1],eoir=irq[6],
            irq_report_words=irq[:18],gt_markers=m[44:58],irq_gt_samples=irq[16:18],
            report_counters=dict(r1=m[1],r2=m[2],r12=m[12],r43=m[43],r58_r71=m[58:72],frame_gap_cycles=m[64]))
        jobs.append(entry_data)
    take(33,70);batch(READY,[0,0,0,0,0x10000,7]);assert pos()==len(trace)
    ff,out=jobs;assert ff['r44_to_r57_gt']>0 and out['r44_to_r57_gt']>0
    if mode:
        assert 0<t(w[456])<t(w[457])<t(w[160+44])
        assert t(w[160+44+13])<t(w[454])<t(w[455])<t(w[288+44])
    else:assert not any(w[454:458])
    gt_intervals=dict(whole_program_gt=duration,ffn3_to_out_full_window_gt=delta(out['gt_markers'][13],ff['gt_markers'][0]),
                      calls_only_sum_gt=ff['r44_to_r57_gt']+out['r44_to_r57_gt'],extra_ffn3_check_gt=delta(w[455],w[454]) if mode else 0,
                      shared_prefill_gt=delta(w[457],w[456]) if mode else 0)
    assert gt_intervals['whole_program_gt']>gt_intervals['ffn3_to_out_full_window_gt']>=gt_intervals['calls_only_sum_gt']
    ddr,ddr_rows=verify_ddr(ddr_dir,mode,ref,expected,provided_ddr)
    metrics=dict(jobs=jobs,report_mode_summary=dict(r451_r453=w[451:454],r454_r457=w[454:458]),
        job_sum_us=ff['r44_to_r57_us']+out['r44_to_r57_us'],
        ffn3_to_out_full_window_us=gt_intervals['ffn3_to_out_full_window_gt']/gt_mhz,
        gt_window_us=duration/gt_mhz,gt_window_s=duration/(gt_mhz*1e6),gt_intervals=gt_intervals,
        ps_clock_mhz=ps_mhz,gt_clock_mhz=gt_mhz,gt_ps_ratio_bounds=[rmin,rmax],
        timer_windows=[windows[i:i+3] for i in range(0,9,3)],ddr=ddr_rows,
        trace_pairs=len(trace),trace_sha256=sha(audit),report_sha256=sha(report))
    return metrics

def board_run(path):
    ref,expected=canonical_inputs();pairs=[]
    for i,mode in enumerate(ORDER,1):
        d=path/f'pair{i}';assert d.is_dir(),f'missing {d}'
        report=(d/'irq-report.bin').read_bytes();trace=(d/'irq-trace.bin').read_bytes()
        mode_result=decode(mode,report,trace,d,ref,expected,expected_bpr=2)
        mode_result.update(pair=i,mode=MODES[mode],evidence_kind='board_observation')
        pairs.append(mode_result)
    by_mode={}
    for mode in range(3):
        samples=[p for p in pairs if p['mode']==MODES[mode]]
        assert len(samples)==3
        jobs=[]
        for j in range(2):
            vals=[x['jobs'][j] for x in samples]
            keys=('r44_to_r57_us','r46_to_r57_us','r48_to_r57_us','pl_cycles','pl_us','estimated_gops','read_MBps')
            jobs.append(dict(job=vals[0]['job'],n=3,medians={k:statistics.median(v[k] for v in vals) for k in keys}))
        by_mode[MODES[mode]]=dict(jobs=jobs,median_job_sum_us=statistics.median(x['job_sum_us'] for x in samples),
            median_ffn3_to_out_full_window_us=statistics.median(x['ffn3_to_out_full_window_us'] for x in samples),
            median_gt_window_us=statistics.median(x['gt_window_us'] for x in samples),
            median_gt_window_s=statistics.median(x['gt_window_s'] for x in samples))
    return dict(result_kind='board_measurement',board_test=True,elf_sha256=META['elf_sha256'],
        canonical_input_sha256={'prior-after-rx.bin':sha(ref),**{f'final-{k}.bin':sha(v) for k,v in expected.items()}},
        gic_bpr_board_baseline=2,mode_order=[MODES[m] for m in ORDER],pair_count=9,pairs=pairs,by_mode=by_mode)


def replay(z):
    global PS,OBS,META
    root=zipfile.Path(z)
    PS=root/'build/w3d/psmodes'
    OBS=root/'build/w3d/live02/observation'
    META=json.loads((PS/'image-check.json').read_bytes())
    first=PS/'board01'
    last=PS/'board02'
    begin=json.loads((first/'tap-session.json').read_bytes())
    assert begin['result']=='STOPPED' and not begin['observed_stages'] and not begin['matrix_jobs']
    initial=(first/'tap.stdout').read_text(encoding='utf-8')
    assert re.findall('^BEGIN (\\w+) ',initial,re.M)==['CONNECT','TAP','ALL','DISCONNECT']
    assert 'COUNT ALL 0' in initial
    session=json.loads((last/'tap-session.json').read_bytes())
    assert session['result']=='PSMODES_SESSION_OK' and not session['remaining_listeners']
    assert session['prior_enumeration']==begin['session'] and session['arrival_utc']==begin['arrival_utc']
    assert session['client_rc']==session['server_rc']==0
    assert session['job_starts_logged']==session['matrix_jobs']==18
    assert session['cpu1_release'] is False
    assert session['bit_sha256']=='0c5b78ffa0304b0a854bad48ff3021571009507d502c568e9ce2eff009a0de46'
    assert session['xsa_sha256']=='db5478a4b7778ce9a2dba614c809e4324dee503549f860d4582f7406430580b1'
    assert session['fsbl_sha256']=='a507af4e2ee974594cac4dfa940ce522c18c2180867d4eadfe02cfc3dced1e1f'
    assert session['elf_sha256']==META['elf_sha256']=='0890f70dca15293eca3409f0e23b5de8b94e102b7202a4bf19e1c75021ce70f6'
    assert sha((PS/'Image/irq.elf').read_bytes())==META['elf_sha256']
    assert sha((last/'pins.json').read_bytes())==session['pins_sha256']
    assert sha((last/'ps.tcl').read_bytes())==session['script_sha256']
    assert sha((last/'modes.tcl').read_bytes())==session['stages_sha256']
    assert 'debug-poll-enable 1' in session['server_command']
    log=(last/'tap.stdout').read_text(encoding='utf-8').replace('\r','')
    assert log.rstrip().endswith('DISCONNECTED\nPSMODES_SESSION_OK')
    assert not re.search('PS_STOP|ERROR|FAIL|FATAL',(last/'tap.stderr').read_text(encoding='utf-8'),re.I)
    assert session['observed_stages']==re.findall('^PASSED (\\w+) ',log,re.M)==(
        ['B1','B2','B3','B4','C1','C2']+['C3','C4','C5','C6']*9)
    for prefix,n in [('BEGIN LOAD ',1),('BEGIN DOW ',1),('BEGIN CON ',10),('PL_RESET_BIT0 ',18),
                     ('GIC_SNAPSHOT ',37),('TARGET_START_ACK_ONCE ',18),('IRQ63_JOB ',18),
                     ('DDR_MATCH ',54),('PAIR_CONFIRMED ',9),('PA_WRITE ',86)]:
        assert len(re.findall('^'+prefix,log,re.M))==n,prefix
    order=re.findall(r'^PAIR (\d+) (\d+) (\w+)$',log,re.M)
    assert order==[(str(i),str(m),MODES[m].lower()) for i,m in enumerate(ORDER,1)]
    clock=re.search(r'^CLOCK_SAMPLE \{([\d ]+)\} (.+)$',log,re.M)
    periods=list(map(int,clock[1].split()))
    assert len(periods)==7 and all(9950000<=p<=10050000 for p in periods)
    t0,t1,a,b,c,d=map(int,clock[2].split()[:6])
    assert a<=b<c<=d and 95<=delta(t1,t0)/(d-a)<=100.5 and 99.5<=delta(t1,t0)/(c-b)<=105
    confirmed=re.split('^PAIR \\d+ \\d+ \\w+$',log,flags=re.M)[1:]
    ref_sha='490c8c5162f6524a34fc611fbd44cc524eef8e32140733715367aee7cbb62b13'
    assert sha((OBS/'prior-after-rx.bin').read_bytes())==ref_sha
    for i,chunk in enumerate(confirmed,1):
        m=ORDER[i-1]
        assert f'CHECKED {i} {m}\n' in chunk and f'PAIR_CONFIRMED {i} ' in chunk
        assert 'GIC_SNAPSHOT end ' in chunk and 'pending=00000000,00000000,00000000' in chunk
        pair=last/f'observation/pair{i}'
        assert sha((pair/'ref-after.bin').read_bytes())==ref_sha
        assert sha((pair/'rx-after.bin').read_bytes())==META['loads'][0]['sha']
        selector=bytes(448*4)+struct.pack('<III',0x4d4f4445,m,MASK^m)+bytes(61*4)
        for prefix in ('','read-1-','read-2-'):
            assert (pair/(prefix+'0x09340000.bin')).read_bytes()==selector
        w=struct.unpack('<512I',(pair/'irq-report.bin').read_bytes())
        assert w[416:419]==(1,1,1)
        for off in range(0,464,16):
            row=' '.join(f'{v:08x}' for v in w[off:off+16])
            assert f'CPU_REPORT {off} {{{row}}}\n' in chunk
        regs=[(int(op,16),int(v,16)) for op,v in re.findall('^W3D_REG C6 (\\w+) (\\w+)$',chunk,re.M)]
        assert regs==list(zip([33,5,6,18,19,24,47,37,38,39,40,44,45,46],
                             [70,0,0,0,0,65536,7,w[314],36480,31616,3072,80,70,384]))
    return board_run(last/'observation')


if __name__=='__main__':
    if len(sys.argv) not in (2,3):
        raise SystemExit(__doc__)
    archive=Path(sys.argv[1])
    if len(sys.argv)==3:
        assert sha(archive.read_bytes())==sys.argv[2].lower(),'archive hash'
    with zipfile.ZipFile(archive) as z:
        assert len(set(z.namelist()))==len(z.namelist())
        manifest=json.loads(z.read('capture.json'))
        assert set(z.namelist())==set(manifest)|{'capture.json'}
        for name,digest in manifest.items():
            assert sha(z.read(name))==digest,name
        print(json.dumps(replay(z),indent=2,sort_keys=True))
