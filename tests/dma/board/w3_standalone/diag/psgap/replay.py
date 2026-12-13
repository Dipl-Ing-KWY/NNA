"""Strict offline consumer for ARM reports. Never publishes simulator time as measured time."""
from pathlib import Path
import json
import struct
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from modes import HERE, IDENT, READY, MODES, TELEMETRY, ORDER, MASK, operations, handoff, digest

MAGIC=0x35514749
IDWORDS=[0x57443331,0x4d4a5631,0xf6060003,0xf6064301,1]
CLEAN=[0,0,0,0,0x10000,7]
META=json.loads((HERE/'image-check.json').read_bytes())
DELTA=lambda a,b:(a-b)&MASK


def decode(mode, raw, audit, expected_bpr=0):
    """Check all operations and GT boundaries before returning any counts."""
    assert mode in range(3) and len(raw)==2048 and len(audit)==8192
    w=list(struct.unpack('<512I',raw))
    assert w[:8]==[MAGIC,2,0,0,0,0,0,770] and w[13:16]==[2,2,2]
    assert w[25]==3 and w[29]&0x3ff==0x1df and w[31]==int(META['audit'],0)
    assert w[37]==2 and w[58]&15==0 and w[59]&15==15 and w[62]==0
    assert w[12]==(2*w[30]-1)%255+1 and w[63]==(w[12]<<24)+0x7f0000
    assert w[64:69]==[MAGIC,0,0,0,expected_bpr] and w[85]==expected_bpr and w[69:75]==[0,1<<31,0,0,128,1]
    assert w[75:78]==[0x55555555,1023,255] and w[79:82]==[1,0,65]
    assert w[92:95]==[1,0,0]
    assert w[448:454]==[0x4d4f4445,mode,MASK^mode,3 if mode else 0,3,int(mode>0)]
    trace=list(struct.iter_unpack('<II',audit))
    assert 0<w[30]<=1024 and all(t==(0,0) for t in trace[w[30]:])
    trace=trace[:w[30]]
    pos=0
    def take(op,want=None):
        nonlocal pos
        assert pos<len(trace)
        code,value=trace[pos]
        assert code==op and (want is None or value==want),(pos,code,op,value,want)
        pos+=1
        return value
    def batch(codes,values):
        for op,value in zip(codes,values,strict=True):
            take(op,value)
    tag=w[420]
    def t(v):
        return DELTA(v,tag)
    duration=(w[421]<<32|w[422])-(w[419]<<32|tag)
    assert 0<duration<=MASK and w[416] in (0,1,8,9)
    assert w[417:419]==[w[416]|1,w[416]] and w[423]>=700 and w[424:427]==[2*w[30]-4,2,0]
    assert w[458:461]==[0x47415031,700,350000] and w[461]>=350000
    assert w[462]==4*len(operations(mode)) and w[463]==w[424]-w[462]>0
    assert w[423]==min(w[232],w[360],w[461])
    take(34,w[430]);take(34,w[433])
    dp=DELTA(w[433],w[430])
    lo,hi=DELTA(w[431],w[429]),DELTA(w[432],w[428])
    assert 100000<=dp<=100000000 and 3.30<=lo/dp<=hi/dp<=3.37
    assert 0<t(w[428])<=t(w[429])<t(w[431])<=t(w[432])<duration
    take(32,IDWORDS[0]);take(33,6);batch(IDENT,IDWORDS);batch(READY,CLEAN)
    prev=take(36)
    windows=[]
    for _ in range(96):
        before=take(36);period=take(35);after=take(36)
        assert prev<=before<=after<=before+10 and 9950000<=period<=10050000
        if before>prev and before>=3:
            windows.extend([before,period,after]);prev=after
            if len(windows)==9:break
    assert windows==w[16:25]
    jobs=[]
    expected=operations(mode)
    for j,k in enumerate([640,2432]):
        irq=w[96+32*j:128+32*j]
        assert irq[:2]==[1,63] and irq[2]&0xff==0x5f and irq[3]&0x9f==0x92 and irq[4]&255==0
        assert irq[5:12]==[1<<31,63,0,0,1,0,1023] and irq[13:16]==[1<<31,1023,0]
        assert 0x09400000<=irq[12]-4<0x09400000+META['loads'][0]['memsz']
        m=w[160+128*j:288+128*j]
        full=6144 if mode==0 else 0
        assert m[:4]==[0xf006+32*j,1,full,0xfef706+32*j] and 9950000<=m[4]<=10050000 and not m[5]&128
        assert m[6:16]==[1,0xfef717+j*32,2,0,65537,7,(6144,32,0)[mode],1,65536,1] and m[43]==full
        desc=[2-j,1+j,0]+[0x08401000+(j<<22)+(o<<20) for o in range(3)]+[114 if j else 1]
        assert m[36:43]==desc
        first=pos
        batch(IDENT,IDWORDS)
        if mode==2:take(47,7)
        else:batch(READY,CLEAN)
        take(33,m[0])
        for i in range(64,71):take(i,0xacce0000+i)
        batch(range(7,14),desc);batch(READY,CLEAN);take(33,m[3]);take(35,m[4])
        take(81,0xacce0051)
        batch([33,5,6,24,47],m[7:12])
        for op in list(range(14,24))+list(range(37,47)):
            val=m[op+2 if op<24 else op-11]
            if op in TELEMETRY[mode]:take(op,val)
            else:assert val==0
        if mode!=2:batch([5,6,24],[2,0,65537])
        take(33,m[7]);take(47,7);take(82,0xacce0052)
        batch(READY,CLEAN);take(33,38+32*j)
        assert [p for p,v in trace[first:pos]]==expected
        assert m[18:22]==[224*k,24576,0,0] and 24*k<=m[26]<8000000
        if mode!=2:
            assert m[16:18]==[150 if j else 52,384] and m[23]>=24*k and m[26]==m[23]+2
            assert m[27:30]==[15*k,13*k,3072]
        if mode==0:
            assert m[22]==24*k and m[24]<=2*m[23] and m[25]<=m[23]
            assert m[30:36]==[15*k//16,13*k//16,384,80 if j else 27,70 if j else 25,384]
        n=len(expected);nw=(56*k+12288,108,0)[mode]
        assert m[58:62]==[n,2*n,nw,nw] and m[66]==0x42415433 and m[69:72]==[nw,nw,mode]
        if mode==0:assert m[62]<=nw and m[63]<=nw and m[65]<=m[64] and m[67:69]==[9,0]
        else:assert not any(m[62:64]+m[65:66]+m[67:69])
        v=list(map(t,m[44:58]))
        entry,iar=map(t,irq[16:18])
        assert all(x<y for x,y in zip(v,v[1:])) and v[-1]<duration
        assert v[4]<entry<=iar<=v[7]
        assert (entry-v[4]+2)*(dp+1)>=m[26]*(lo-1)
        assert n*1400<=m[64]<=v[13]-v[0]
        assert m[73]==700 and 700<=m[72]<=m[64]//(2*n)
        jobs.append(dict(job=('FFN3','OUT')[j],ops=n,frames=2*n,words_per_scan=nw,
                         irq=irq[1],eoi=irq[6],op16_bytes=m[18],op17_bytes=m[19],
                         split_reads=[m[27]*8,m[28]*8] if mode!=2 else None,
                         begin=v[0],end=v[13],descriptor=v[2]))
    take(33,70);batch(READY,CLEAN)
    assert pos==len(trace)
    ff,out=jobs
    assert ff['end']<out['begin']
    if mode:
        assert 0<t(w[456])<t(w[457])<ff['begin']
        assert ff['end']<t(w[454])<t(w[455])<out['begin']
    else:assert not any(w[454:458])
    # The offline scheduler uses virtual ticks. The physical caller labels its own GT values.
    intervals=dict(whole_program_gt=duration, pair_with_intercheck_gt=out['end']-ff['begin'],
                   calls_only_gt=sum(j['end']-j['begin'] for j in jobs),
                   extra_ffn3_gt=DELTA(w[455],w[454]), prep_gt=DELTA(w[457],w[456]))
    assert intervals['whole_program_gt']>intervals['pair_with_intercheck_gt']>=intervals['calls_only_gt']
    return dict(mode=MODES[mode],jobs=jobs,simulated_ticks=intervals,report_sha256=digest(raw),audit_sha256=digest(audit))


def read_model(mode, timing):
    name=MODES[mode]+'-'+timing
    return tuple((HERE/'timing'/f'{name}-{part}.bin').read_bytes() for part in ('report','trace'))


def schedule(next_pair, expected):
    """Stop at the first mode, protocol, terminal, input or output mismatch."""
    rows=[]
    for i,mode in enumerate(ORDER):
        selector=(HERE/'selectors'/(MODES[mode].lower()+'.bin')).read_bytes()
        assert selector==handoff(mode,bytes(2048))
        actual,report,audit,ddr=next_pair(i,selector)
        assert actual==i
        parsed=decode(mode,report,audit)
        assert set(ddr)==set(expected)
        for key,want in expected.items():
            assert ddr[key]==want, (i,key)
        rows.append(dict(pair=i+1,**parsed))
    return rows


def faults(expected):
    # Report words, batch indices and byte offsets. These changes are in RAM only.
    cases={
        'min-job-mismatch':(1,'report',233),'version':(0,'report',458),
        'bad-limit':(1,'report',459),'nonjob-min':(3,'report',460),
        'short-frame-count':(2,'report',462),'slow-frame-count':(2,'report',463),
        'unknown-mode':(0,'report',449),'tamper-inverse':(1,'report',450),
        'wrong-post-mode':(2,'report',231),'missing-poison':(1,'report',451),
        'missing-tail':(8,'report',452),'no-intercheck':(2,'report',453),
        'extra-scan-claim':(2,'report',220),'bad-full-count':(0,'report',230),
        'bad-light-sample-count':(1,'report',172),'no-op-trace':(5,'trace',0),
        'irq':(2,'report',97),'bad-eoi':(7,'report',134),
        'bad-return':(3,'report',5),'terminal':(5,'report',1),
        'wrong-order':(4,'index',0),'wrong-job':(2,'report',163),
        'timer-disabled':(1,'report',417),'timer-step':(0,'report',425),
        'expired':(7,'timeout',0),'counter':(2,'report',306),
        'bad-frames':(2,'report',219),'bad-split-claim':(2,'report',187),
        'bad-descriptor':(6,'report',199),'clock':(1,'report',17),
        'stale-c':(2,'ffn3_c',4096),'out-final-word':(8,'out_c',28671),
        'out-guard':(5,'out_c',32767),'weight':(1,'out_b',9219),
        'activation':(0,'ffn3_a',4500),'wrong-profile':(4,'other',0),
        'truncated-audit':(5,'short',0),'zero-interval':(6,'stamp',0)}
    tests=[]
    for case,(at,kind,word) in cases.items():
        seen=[]
        def supply(i,selector):
            seen.append(i)
            m=ORDER[i]
            raw,audit=read_model(m,'FF')
            ddr=dict(expected)
            if at==i:
                if kind=='other':raw,audit=read_model((m+1)%3,'FF')
                elif kind=='timeout':raise TimeoutError()
                elif kind=='short':audit=audit[:-1]
                elif kind=='index':return i-1,raw,audit,ddr
                elif kind=='stamp':
                    x=bytearray(raw);x[455*4:456*4]=x[454*4:455*4];raw=bytes(x)
                elif kind in ('report','trace'):
                    x=bytearray(raw if kind=='report' else audit)
                    x[word*4]^=1
                    if kind=='report':raw=bytes(x)
                    else:audit=bytes(x)
                else:
                    x=bytearray(ddr[kind]);x[word]^=1;ddr[kind]=bytes(x)
            return i,raw,audit,ddr
        try:
            schedule(supply,expected)
        except (AssertionError,TimeoutError):
            assert seen==list(range(at+1)),(case,seen,at)
            tests.append(dict(case=case,rejected_pair=at+1,following_calls=0))
        else:raise AssertionError(case+' accepted')
    for m,zero in [(-1,bytes(2048)),(3,bytes(2048)),(0,bytes(2047)),(2,b'X'+bytes(2047))]:
        try:handoff(m,zero)
        except ValueError:pass
        else:raise AssertionError('unsafe handoff accepted')
    return tests


if __name__=='__main__':
    assert digest((HERE/'Image/irq.elf').read_bytes())==META['elf_sha256']
    plan=json.loads((HERE/'selectors/plan.json').read_bytes())
    assert plan['elf_sha256']==META['elf_sha256']
    expected={}
    manifest=json.loads((HERE.parent/'data/manifest.json').read_bytes())
    for name in ('ffn3_a','ffn3_b','ffn3_c','out_a','out_b','out_c'):
        payload=(HERE.parent/'live02/observation'/f'final-{name}.bin').read_bytes()
        assert digest(payload)==manifest[name]['final']
        expected[name]=payload
    # This is explicitly a host model. Files from the RTL bench supply only the
    # new C payload. A/B and guards come from the pinned DDR fixtures.
    def model(i,selector):
        mode=struct.unpack_from('<I',selector,449*4)[0]
        assert selector==handoff(ORDER[i],bytes(2048))
        raw,audit=read_model(mode,('FF','FW','WF')[i//3])
        values=(HERE/'rtl_results'/(MODES[mode]+'.bin')).read_bytes()
        assert len(values)==49152
        ddr=dict(expected)
        for n,key in enumerate(('ffn3_c','out_c')):
            ddr[key]=ddr[key][:4096]+values[24576*n:24576*(n+1)]+ddr[key][-4096:]
        return i,raw,audit,ddr
    for m in range(3):
        for t in ('FF','FW','WF','WW'):
            decode(m,*read_model(m,t))
    rejected=faults(expected)
    rows=schedule(model,expected)
    result=dict(offline=True,board_test=False,elf_sha256=META['elf_sha256'],
                operation_cases=12,invalid_handoffs=4,pairs=rows,fail_stop=rejected)
    (HERE/'host-model.json').write_bytes((json.dumps(result,indent=2)+'\n').encode())
    print('OFFLINE_HOST_OK',len(rows),'pairs',len(rejected),'stop cases',4,'invalid handoffs')
