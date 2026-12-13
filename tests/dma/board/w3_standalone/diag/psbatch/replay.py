"""Recheck three same-power W3D1 diagnostic pairs, including PS/PL time brackets, without opening hardware."""
from pathlib import Path
import hashlib,struct,re,sys,json,zipfile,statistics,math
if not __debug__:raise SystemExit('Run without -O')
root=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent
z=zipfile.ZipFile(root) if root.suffix.lower()=='.zip' else None
def read(k):return z.read(k) if z else (root/k).read_bytes()
def sha(b):return hashlib.sha256(b).hexdigest()
def get(k):return read('live01/'+k)
def blob(k,n=1):return get('observation/pair%d/%s.bin'%(n,k))
if z:
    pins=json.loads(read('file-sha256.json'))
    assert len(set(z.namelist()))==len(z.namelist())==len(pins)+1
    for k,v in pins.items():assert sha(read(k))==v,k
r=json.loads(get('tap-session.json'))
assert get('single-attempt')==r['session'].encode('ascii')
assert r['result']=='PSBATCH_SESSION_OK' and r['prior_session']=='0f4b3c87118f4c86aa4a385a3f14fbc0'
assert r['client_rc']==r['server_rc']==0 and not r['remaining_listeners'] and not r['cpu1_release']
assert r['matrix_jobs']==r['job_starts_logged']==6
assert r['observed_stages']==['C1','C2']+['C3','C4','C5','C6']*3
assert r['bit_sha256']=='0c5b78ffa0304b0a854bad48ff3021571009507d502c568e9ce2eff009a0de46'
assert r['xsa_sha256']=='db5478a4b7778ce9a2dba614c809e4324dee503549f860d4582f7406430580b1'
assert r['elf_sha256']==sha(read('Image/irq.elf'))=='fd4a3720c32f4aadae3cae298ce09eb57d8dfdd7daa79349ce1984720810fcee'
assert r['pins_sha256'].lower()==sha(get('pins.json'))
p=json.loads(get('pins.json'))
for k,v in p.items():
    if k.startswith(('../Image/','../image-check','../main.c','../gic.c','../start.S','../irq.ld','../build.py','../fixture/','../timing.py','../timing/')):assert sha(read(k[3:]))==v,k
    elif z and k.startswith('../../pstime/live01/') and k.split('/')[-1] in ['tap.stdout','tap-session.json','pins.json']:assert sha(read('prior/'+k.split('/')[-1]))==v,k
    elif not k.startswith('../'):assert sha(get(k))==v,k
for script,field in [('ps.tcl','script'),('bind.tcl','bind'),('stages.tcl','stages'),('offline.json','offline')]:
    assert sha(get(script))==r[field+'_sha256'].lower()
assert r['session']=='e694b9a353fd45dfaf211128c9123a6e'
assert sha(get('tap.stdout'))=='d3283c93327334dc2993dd9bb854bd7f07a1ad8a6debb8a8026548a6eb4fbb54'
log=get('tap.stdout').decode().replace('\r','')
assert 'DISCONNECTED\nPSBATCH_SESSION_OK' in log and 'ERROR ' not in log
assert not re.search(r'(?im)PS_STOP|ERROR|FAIL|FATAL',get('tap.stderr').decode())
assert re.findall(r'^PL_RESET_BIT0 (.*)$',log,re.M)==['0x00000001','0x00000000']*3
assert re.findall(r'^BEGIN CON \d+ \{(.*)\}$',log,re.M)==['con -block -timeout 120']*3
assert re.findall(r'^BEGIN RWR \d+ \{(.*)\}$',log,re.M)==['rwr cp15 12 vbar 0x09200000','rwr pc 0x09200000']*3
assert not re.search(r'^BEGIN (LOAD|RST|STOP|STPI|DOW) ',log,re.M)
assert not re.search(r'(?i)0xf8f0010c\b',log)  # Host never consumes IAR.
issued=re.findall(r'^BEGIN MWR \d+ \{(.*)\}$',log,re.M)
scalar=[x.split()[-2:] for x in issued if ' -bin ' not in x]
slcr=[(int(a,16),int(b,16)) for a,b in scalar if a.startswith('0xf8')]
assert slcr==[(a,b) for v in [1,0] for a,b in [(0xf8000008,0xdf0d),(0xf8000240,v),(0xf8000004,0x767b)]]*3
for a,b in scalar:
    if a.startswith('0xf8'):continue
    assert a in ['0xe000a048','0xe000a284','0xe000a288']
    if a=='0xe000a048':
        c=int(b,16)
        if c:assert (c&255)<64 or (c&255)==127
assert log.count('DDR_MATCH ')==24 and log.count('ORIGINAL_OK ')==20 and log.count('PSIRQ_MATCH ')==16
ss=re.findall(r'^GIC_SNAPSHOT (\w+) fields=(\S+) pending=(\S+)$',log,re.M)
assert [i[0] for i in ss]==['prior']+['handoff','entry','restored','end']*3 and len({i[1] for i in ss})==1
for _,f,v in ss:
    a=[int(i,16) for i in f.split(',')]
    assert a[8:]==[0xffff,0,0,0,0,0,255] and a[0] in [0,1] and a[1] in [0,1]
    q=[int(i,16) for i in v.split(',')]
    assert not (q[0]&0xffff or q[1]&0x80000000)
meta=json.loads(read('image-check.json'))
controls=[int(i) for i in re.findall(r'^TIMER_CTRL \w+ (\d+)$',log,re.M)]
assert len(controls)==13 and len(set(controls))==1 and controls[0] in [0,1,8,9]
assert 'PSTIME_CONTINUITY cpu0_pc=091000d0 cpsr=600001df held=2 locked=1' in log
assert 'R02_CONFIRMED 0f4b3c87118f4c86aa4a385a3f14fbc0' in log
assert re.findall(r'^PAIR_CONFIRMED (\d)',log,re.M)==['1','2','3']
assert sha(blob('pstime-before-code'))=='b19b2d4035aef5c3b81c52960a1bcd60f158b6489e8e6b5ec2209e1c91c6dd91'
assert sha(blob('pstime-before-report'))=='8c859359be819e4bc6e54a8cb017d8431162b22ed795280b87e0385744064f8b'
assert sha(blob('pstime-before-trace'))=='57856ea1512b277139841d28155a92b4aaf45ef6ba35fdd8e2437409ae11b6e2'
assert len(blob('pstime-before-rw'))==78944 and blob('pstime-before-rw')[24:8216]==blob('pstime-before-trace')
assert sha(blob('psirq-before-rw'))=='bf34599a497aef33b72c852a05567af986b664e1a6a36cd613dddec6ef7f0250'
assert log.count('PSTIME_MATCH ')==16 and log.count('BATCH_METRICS ')==6
assert sha(blob('psirq-before-report'))=='47bcf652cf70d07ae3e47a5a66570d30357a161a624299e92c51ade37d40cd59'
assert sha(blob('psirq-before-trace'))=='0a50536194f7863f7ae6886a066403d99760bc61c446415661ad81929aa4534e'
assert sha(blob('psirq-before-code'))=='a490cef4d7aaad3782586a49a7f1a68f0ec2ed075f197f8e32a812ec1b182163'
assert blob('psirq-before-rw')[12:8204]==blob('psirq-before-trace')
chunks=[]
for i,part in enumerate(meta['loads']):
    exp=read('Image/irq-%d.bin'%i)
    assert sha(exp)==part['sha'] and len(exp)==part['memsz']
    for off in range(0,len(exp),32768):
        addr='0x%08x'%(int(part['pa'],0)+off)
        for n in (1,2,3):
            for tag in ([''] if i or n==1 else [])+['read-1-','read-2-']:assert blob(tag+addr,n)==exp[off:off+32768]
        chunks.append((addr,len(exp[off:off+32768])//4))
assert [(x.split()[-2],int(x.split()[-1])) for x in issued if ' -bin ' in x]==chunks+chunks[2:]*2 and len(chunks)==6
for n in (1,2,3):
    assert blob('rx-after',n)==read('Image/irq-0.bin')
    for k in ['code','rw','report','trace']:assert blob('psirq-before-'+k)==blob('psirq-after-'+k,n)
    for k in ['code','rw','report','trace']:assert blob('pstime-before-'+k)==blob('pstime-after-'+k,n)
    for k in ['report','rx','rw','psq','code']:assert blob('prior-before-'+k)==blob('prior-after-'+k,n)
ref=blob('prior-after-rx')
assert sha(ref)=='490c8c5162f6524a34fc611fbd44cc524eef8e32140733715367aee7cbb62b13'
logs=re.split(r'^PAIR [123]$',log,flags=re.M)[1:]
assert len(logs)==3
stats=[]
for n,section in enumerate(logs,1):
    w=list(struct.unpack('<512I',blob('irq-report',n)))
    assert w[:8]==[0x33514749,2,0,0,0,0,0,0x302] and w[13:16]==[2,2,2]
    assert w[25]==3 and w[29]&0x3ff==0x1df and w[31]==int(meta['audit'],0)
    assert w[37]==2 and w[40]==1 and w[41]==0 and w[58]&15==0 and w[59]&15==15
    assert w[62]==0 and w[63]==w[12]<<24|0x7f0000 and w[12]==(2*w[30]-1)%255+1
    rows=re.findall(r'^CPU_REPORT (\d+) \{([a-f0-9 ]+)\}$',section,re.M)
    assert [int(i) for i,_ in rows]==list(range(0,448,16))
    assert [int(i,16) for _,v in rows for i in v.split()]==w[:448]
    last=re.findall(r'^RESULT RRD \d+ \{(pc|cpsr|sp|vbar): (\w+)',section,re.M)
    assert dict(last)['pc']=='092000d0' and dict(last)['sp']==format(int(meta['sp'],16),'08x') and dict(last)['vbar']=='09200000' and int(dict(last)['cpsr'],16)&0xfffffff==0x1df
    post=[tuple(int(i,16) for i in xy) for xy in re.findall(r'^W3D_REG C6 (\w+) (\w+)$',section,re.M)]
    assert post==[(33,70),(5,0),(6,0),(18,0),(19,0),(24,65536),(47,7),(37,w[314]),(38,36480),(39,31616),(40,3072)]
    assert w[64:69]==[0x33514749]+a[:4] and w[69:75]==[0,1<<31,0,0,128,1] and w[75]>>30==1
    assert w[79:82]==[1,0,65] and w[92:95]==[1]+a[:2]
    trace=list(struct.iter_unpack('<II',blob('irq-trace',n)))
    assert 0<w[30]<=1024 and all(pair==(0,0) for pair in trace[w[30]:])
    trace=trace[:w[30]]
    pos=0
    def take(op,v=None):
        global pos
        i,r=trace[pos]
        assert i==op and (v is None or v==r),(pos,hex(i),hex(r),op,v)
        pos+=1
        return r
    def identity():
        for k,v in [(32,0x57443331),(0,0x4d4a5631),(1,0xf6060003),(2,0xf6064301),(3,1)]:take(k,v)
    def ready():
        for k,v in [(5,0),(6,0),(18,0),(19,0),(24,65536),(47,7)]:take(k,v)
    def desc(values):
        for i,x in enumerate(values):take(i+7,x)
    take(34,w[430]);take(34,w[433])
    delta=lambda b,a:(b-a)&0xffffffff
    start=(w[419]<<32)|w[420]
    end=(w[421]<<32)|w[422]
    assert 0<end-start<2**32 and w[416:419]==[controls[0],controls[0]|1,controls[0]]
    assert w[423]>=350000 and w[424:427]==[w[30]*2-4,2,0]
    dp=delta(w[433],w[430])
    lo=delta(w[431],w[429])
    hi=delta(w[432],w[428])
    assert 100000<=dp<=100000000 and 3.30<=lo/dp<=hi/dp<=3.37
    # Conservative quantization on both counter observations.
    rmin=(lo-1)/(dp+1)
    rmax=(hi+1)/(dp-1)
    ratio=(rmin+rmax)/2
    take(32,0x57443331);take(33,6);identity();ready()
    prev=take(36)
    windows=[]
    while len(windows)<3:
        low=take(36);period=take(35);high=take(36)
        assert prev<=low<=high<=low+10 and 9950000<=period<=10050000
        if low>prev and low>=3:windows.append([low,period,high]);prev=high
    assert sum(windows,[])==w[16:25]
    mhz=statistics.median(v[1] for v in windows)/100000
    assert rmin*mhz>320 and rmax*mhz<350 and w[423]/(rmax*mhz)>=1000
    assert all(0<=delta(w[i],w[420])<=end-start for i in (428,429,431,432))
    metrics={}
    for j,(job,k,za,digest) in enumerate([('ffn3',640,1,'7a43e98330d44143f1725f88043c0c5b6a7670f2d8865105b8aefef1bf81ddcb'),('out',2432,114,'8c57825ce509ba9c142662fcc1e82ecfa6342996702629a348ff5a9cd71aaab6')]):
        irq=w[96+32*j:128+32*j]
        assert irq[:2]==[1,63] and irq[2]&0xff==0x5f and irq[3]&0x9f==0x92 and irq[4]&255==0
        assert irq[5:12]==[1<<31,63,0,0,1,0,1023]
        assert 0x09200004<=irq[12]<0x09220000 and irq[13:16]==[1<<31,1023,0]
        m=w[160+128*j:288+128*j]
        assert m[:4]==[0xf006+32*j,1,6144,0xfef706+32*j] and 9950000<=m[4]<=10050000 and (m[5]>>7)&1==0
        assert m[6:16]==[1,0xfef717+j*32,2,0,65537,7,6144,1,65536,1] and m[43]==6144
        desc_words=[2-j,1+j,0]+[0x08401000+(j<<22)+(o<<20) for o in range(3)]+[za]
        assert m[36:43]==desc_words
        first_op=pos
        identity();ready();take(33,m[0])
        for i in range(64,71):take(i,0xacce0000+i)
        desc(desc_words);ready();take(33,m[3]);take(35,m[4])
        take(81,0xacce0051);take(33,m[7]);take(5,2);take(6,0);take(24,65537);take(47,7)
        for q in range(10):take(14+q,m[16+q])
        for q in range(10):take(37+q,m[26+q])
        take(5,2);take(6,0);take(24,65537);take(33,m[7]);take(47,7);take(82,0xacce0052)
        ready();take(33,38+32*j)
        assert m[16:23]==[150 if j else 52,384,k*224,24576,0,0,k*24]
        assert m[27:36]==[15*k,13*k,3072,15*k//16,13*k//16,384,80 if j else 27,70 if j else 25,384]
        assert m[26]==m[23]+2 and k*24<=m[23]<8000000
        payload=[]
        for lane,t in enumerate('abc'):
            name=job+'_'+t
            b=blob('after-'+name,n)
            assert b==blob('before-'+name)
            for prefix,guard in [('pre',b[:4096]),('post',b[-4096:])]:
                assert guard==hashlib.shake_256(('W3D1:'+prefix+':'+name).encode()).digest(4096)
            offset=[[0x2710,0x7710,0x25710],[0x2b710,0x3e710,0xb0710]][j][lane]
            length=[32*k,k*192,24576][lane]
            assert len(b)==length+8192 and b[4096:-4096]==ref[offset:offset+length]
            payload.append(b[4096:-4096])
        x,y,zout=payload
        assert sha(zout)==digest
        signed=memoryview(y).cast('b')
        cols=[signed[(col//16)*k*16+col%16:(col//16+1)*k*16:16] for col in range(192)]
        rows=[[val-za for val in x[row*k:row*k+k]] for row in range(32)]
        vals=[sum(a*b for a,b in zip(row,col,strict=True)) for row in rows for col in cols]
        assert struct.pack('<6144i',*vals)==zout
        local_mhz=m[4]/100000
        us=m[26]/local_mhz
        metrics[job]=dict(M=32,K=k,N=192,Za=za,poison_readback_words=m[2],matches=len(vals),sha256=digest,pre_start_MHz=local_mhz,irq_count=irq[0],iar=irq[1],spsr=hex(irq[2]),irq_cpsr=hex(irq[3]),lr_irq=hex(irq[12]),resume_pc=hex(irq[12]-4),eoir=irq[6],pre_pending=hex(irq[10]),pre_hppir=irq[11],active=hex(irq[5]),eoi_active=irq[7],eoi_pending=irq[8],hp0_read_bytes=8*m[27],hp2_read_bytes=8*m[28],hp0_write_bytes=8*m[29],busy=m[23],pl_start_to_irq_cycles=m[26],us=us,read_MBps=m[18]/us,gops=32*192*k*2/(us*1000),read_wait=m[24],write_wait=m[25])
        gtmhz=ratio*local_mhz
        v=[delta(i,w[420]) for i in m[44:58]]
        isr,iar=[delta(i,w[420]) for i in irq[16:18]]
        assert all(x<y for x,y in zip(v,v[1:])) and v[-1]<=end-start
        assert v[4]<isr<=iar<=v[7]
        s0,s1=v[4],v[5]
        # The PL elapsed counter may be uncertain by one clock at the measured edges.
        lower=max(0,isr-s1-math.ceil((m[26]+1)*rmax)-1)
        upper=isr-s0-math.floor((m[26]-1)*rmin)+1
        assert 0<=lower<=upper
        metrics[job]['time_us']=dict(
            full=(v[13]-v[0])/gtmhz, preflight_poison=(v[1]-v[0])/gtmhz,
            input_check_to_descriptor=(v[2]-v[1])/gtmhz, descriptor_to_return=(v[13]-v[2])/gtmhz,
            descriptor_to_start=(s0-v[2])/gtmhz, start_write_to_vector_sample=(isr-s0)/gtmhz,
            start_bracket=(s1-s0)/gtmhz, start_to_transport_done=(v[6]-s0)/gtmhz,
            start_to_wait_done=(v[7]-s0)/gtmhz, start_to_data_checked=(v[9]-s0)/gtmhz,
            start_to_return=(v[13]-s0)/gtmhz, sample_to_iar_sample=(iar-isr)/gtmhz,
            ack_and_ready=(v[11]-v[10])/gtmhz, ack_ready_to_eoi_checked=(v[12]-v[11])/gtmhz,
            source_to_vector_sample_lo=lower/(rmax*local_mhz),source_to_vector_sample_hi=upper/(rmin*local_mhz))
        metrics[job]['frames']=2*(pos-first_op)
        nw=56*k+12288
        assert metrics[job]['frames']==146 and m[58:62]==[73,146,nw,nw]
        assert 0<m[62]<=nw and 0<m[63]<=nw and 0<m[65]<=m[64] and m[64]>=146*350000 and m[66]==0x42415433 and m[69:71]==[nw,nw]
        assert m[64]<=v[13]-v[0]
        metrics[job]['words_per_pass']=nw
        metrics[job]['overlap_words']=m[62:64]
        metrics[job]['gap_us']=m[64]/gtmhz
        metrics[job]['overlap_measured_us']=m[65]/gtmhz
        metrics[job]['diagnostic_jobs_per_s']=1e6/metrics[job]['time_us']['full']
        metrics[job]['descriptor_jobs_per_s']=1e6/metrics[job]['time_us']['descriptor_to_return']
        metrics[job]['full_gops']=32*192*k*2/(metrics[job]['time_us']['full']*1000)
        metrics[job]['gt_MHz']=gtmhz
        metrics[job]['gt_markers']=m[44:58]+irq[16:18]
        metrics[job]['in_start_exchange']=isr<v[6]
        assert s1<isr<=iar and 0x09200000<=irq[12]-4<0x09200000+meta['loads'][0]['memsz']
    take(33,70);ready()
    assert pos==len(trace)
    assert delta(metrics['out']['gt_markers'][0],w[420])>delta(metrics['ffn3']['gt_markers'][13],w[420])
    stats.append(dict(pair=n,frame_min_gt=w[423],timed_frames=w[424],trace_pairs=len(trace),clock_windows=windows,
            median_MHz=mhz,gt_ratio_bounds=[rmin,rmax],gt_MHz=mhz*ratio,gt_duration_s=(end-start)/mhz/ratio/1e6,
            for_recovery=dict(last_reply=re.search(r'^PAIR_CONFIRMED \d+ \d+ (\w+)$',section,re.M)[1]),
            results=metrics))
medians={}
for job in ('ffn3','out'):
    rows=[p['results'][job] for p in stats]
    medians[job]={k:statistics.median(x[k] for x in rows) for k in ['pl_start_to_irq_cycles','us','read_MBps','gops']}
    medians[job]['time_us']={k:statistics.median(x['time_us'][k] for x in rows) for k in rows[0]['time_us']}
baseline=read('fixture/previous.json') if z else (root.parents[2]/'reports/P7-003/20261213-w3d-pstime/verified.json').read_bytes()
assert sha(baseline)=='e487d879197adb556c11257b1bee263c6d332345037eb264657f7f75b8b37530'
old=json.loads(baseline)
assert old['session']==r['prior_session'] and old['bit_sha256']==r['bit_sha256'] and old['pair_count']==3
assert old['elf_sha256']=='811480c25e41052c96f25b4c273262d984fc2fcf9480894e5721d0b4c49837d0'
comparison={}
for name in ['ffn3','out']:
    prev=old['medians'][name]
    now=medians[name]
    rows=[p['results'][name] for p in stats]
    for b,a in zip(old['pairs'],stats,strict=True):
        prior=b['results'][name]
        cur=a['results'][name]
        assert prior['frames']==202 and cur['frames']==146
        for key in ['M','N','K','Za','matches','poison_readback_words','sha256','iar','eoir','irq_count','hp0_read_bytes','hp2_read_bytes','hp0_write_bytes']:
            assert prior[key]==cur[key],(key,name)
    compare={}
    for k in ['full','descriptor_to_return','descriptor_to_start','start_to_return','start_to_data_checked','start_write_to_vector_sample']:
        before,after=prev['time_us'][k],now['time_us'][k]
        compare[k]=dict(before_us=before,after_us=after,latency_reduction_pct=100*(1-after/before),throughput_ratio=before/after)
        if k in ['full','descriptor_to_return']:
            compare[k].update(before_jobs_s=1e6/before,after_jobs_s=1e6/after,throughput_gain_pct=(before/after-1)*100)
    compare['pl']=dict(before_us=prev['us'],after_us=now['us'],before_gops=prev['gops'],after_gops=now['gops'])
    compare['overlapped_compare_us']=statistics.median(i['overlap_measured_us'] for i in rows)
    compare['zero_gap_us']=statistics.median(i['gap_us'] for i in rows)
    comparison[name]=compare
def per_pair(p):
    jobs=p['results']
    elapsed=((jobs['out']['gt_markers'][13]-jobs['ffn3']['gt_markers'][0])&0xffffffff)/p['gt_MHz']
    return dict(job_window_us=elapsed,job_window_pairs_s=1e6/elapsed,cpu_program_s=p['gt_duration_s'],cpu_program_pairs_s=1/p['gt_duration_s'])
def summarize(pairs):
    values=[per_pair(p) for p in pairs]
    return dict(samples=values,median={k:statistics.median(row[k] for row in values) for k in values[0]})
comparison['pair']=dict(before=summarize(old['pairs']),after=summarize(stats))
print(json.dumps(dict(session=r['session'],bit_sha256=r['bit_sha256'],elf_sha256=r['elf_sha256'],gic_restored=True,
                      GT_control=controls[0],pair_count=len(stats),medians=medians,pairs=stats,comparison=comparison),indent=2))
