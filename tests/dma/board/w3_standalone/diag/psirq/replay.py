"""Offline recheck of CPU0, SPI63 and separate W3D1 matrix evidence. Python 3.11+."""
from pathlib import Path
import hashlib,struct,re,sys,json,zipfile,statistics
if not __debug__:raise SystemExit('Run without -O')
root=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent
z=zipfile.ZipFile(root) if root.suffix.lower()=='.zip' else None
def read(k):return z.read(k) if z else (root/k).read_bytes()
def sha(b):return hashlib.sha256(b).hexdigest()
def get(k):return read('live01/'+k)
def blob(k):return get('observation/'+k+'.bin')
if z:
    pins=json.loads(read('file-sha256.json'))
    assert len(set(z.namelist()))==len(z.namelist())==len(pins)+1
    for k,v in pins.items():assert sha(read(k))==v,k
r=json.loads(get('tap-session.json'))
assert get('single-attempt')==r['session'].encode('ascii')
assert r['result']=='PSIRQ_SESSION_OK' and r['prior_session']=='9a061c74f79645c6a60a645261b8f8c5'
assert r['client_rc']==r['server_rc']==0 and not r['remaining_listeners'] and not r['cpu1_release']
assert r['matrix_jobs']==r['job_starts_logged']==2
assert r['observed_stages']==['C'+str(i) for i in range(1,7)]
assert r['bit_sha256']=='0c5b78ffa0304b0a854bad48ff3021571009507d502c568e9ce2eff009a0de46'
assert r['xsa_sha256']=='db5478a4b7778ce9a2dba614c809e4324dee503549f860d4582f7406430580b1'
assert r['elf_sha256']==sha(read('Image/irq.elf'))=='b9a0d2e91bb647b1a7fb14defb2259e7e26ea0bfb6d676ab823012b93bfe3e6e'
assert r['pins_sha256'].lower()==sha(get('pins.json'))
p=json.loads(get('pins.json'))
for k,v in p.items():
    if k.startswith(('../Image/','../image-check','../main.c','../gic.c','../start.S','../irq.ld','../build.py')):assert sha(read(k[3:]))==v,k
    elif not k.startswith('../'):assert sha(get(k))==v,k
assert sha(get('ps.tcl'))==r['script_sha256']
log=get('tap.stdout').decode().replace('\r','')
assert 'DISCONNECTED\nPSIRQ_SESSION_OK' in log and 'ERROR ' not in log
assert not re.search(r'(?im)PS_STOP|ERROR|FAIL|FATAL',get('tap.stderr').decode())
assert re.findall(r'^PL_RESET_BIT0 (.*)$',log,re.M)==['0x00000001','0x00000000']
assert re.findall(r'^BEGIN CON \d+ \{(.*)\}$',log,re.M)==['con -block -timeout 120']
assert re.findall(r'^BEGIN RWR \d+ \{(.*)\}$',log,re.M)==['rwr cp15 12 vbar 0x09000000','rwr pc 0x09000000']
assert not re.search(r'^BEGIN (LOAD|RST|STOP|STPI|DOW) ',log,re.M)
assert not re.search(r'(?i)0xf8f0010c\b',log)  # Host never consumes IAR.
issued=re.findall(r'^BEGIN MWR \d+ \{(.*)\}$',log,re.M)
scalar=[x.split()[-2:] for x in issued if ' -bin ' not in x]
slcr=[(int(a,16),int(b,16)) for a,b in scalar if a.startswith('0xf8')]
assert slcr==[(a,b) for v in [1,0] for a,b in [(0xf8000008,0xdf0d),(0xf8000240,v),(0xf8000004,0x767b)]]
for a,b in scalar:
    if a.startswith('0xf8'):continue
    assert a in ['0xe000a048','0xe000a284','0xe000a288']
    if a=='0xe000a048':
        c=int(b,16)
        if c:assert (c&255)<64 or (c&255)==127
assert log.count('DDR_MATCH ')==12 and log.count('ORIGINAL_OK ')==10
ss=re.findall(r'^GIC_SNAPSHOT (\w+) fields=(\S+) pending=(\S+)$',log,re.M)
assert [i[0] for i in ss]==['prior','handoff','entry','restored','end'] and len({i[1] for i in ss})==1
for _,f,v in ss:
    a=[int(i,16) for i in f.split(',')]
    assert a[8:]==[0xffff,0,0,0,0,0,255] and a[0] in [0,1] and a[1] in [0,1]
    q=[int(i,16) for i in v.split(',')]
    assert not (q[0]&0xffff or q[1]&0x80000000)
meta=json.loads(read('image-check.json'))
chunks=[]
for i,part in enumerate(meta['loads']):
    exp=read('Image/irq-%d.bin'%i)
    assert sha(exp)==part['sha'] and len(exp)==part['memsz']
    for off in range(0,len(exp),32768):
        addr='0x%08x'%(int(part['pa'],0)+off)
        for tag in ['','read-1-','read-2-']:assert blob(tag+addr)==exp[off:off+32768]
        chunks.append((addr,len(exp[off:off+32768])//4))
assert [(x.split()[-2],int(x.split()[-1])) for x in issued if ' -bin ' in x]==chunks and len(chunks)==6
assert blob('rx-after')==read('Image/irq-0.bin')
for k in ['report','rx','rw','psq','code']:assert blob('prior-before-'+k)==blob('prior-after-'+k)
ref=blob('prior-after-rx')
assert sha(ref)=='490c8c5162f6524a34fc611fbd44cc524eef8e32140733715367aee7cbb62b13'
w=list(struct.unpack('<512I',blob('irq-report')))
assert w[:8]==[0x31514749,2,0,0,0,0,0,0x302] and w[13:16]==[2,2,2]
assert w[25]==3 and w[29]&0x3ff==0x1df and w[31]==int(meta['audit'],0)
assert w[37]==2 and w[40]==1 and w[41]==0 and w[58]&15==0 and w[59]&15==15
assert w[62]==0 and w[63]==w[12]<<24|0x7f0000 and w[12]==(2*w[30]-1)%255+1
rows=re.findall(r'^CPU_REPORT (\d+) \{([a-f0-9 ]+)\}$',log,re.M)
assert [int(i) for i,_ in rows]==list(range(0,416,16))
assert [int(i,16) for _,v in rows for i in v.split()]==w[:416]
last=re.findall(r'^RESULT RRD \d+ \{(pc|cpsr|sp|vbar): (\w+)',log,re.M)
assert dict(last)==dict(pc='090000d0',sp='09033450',cpsr='600001df',vbar='09000000')
post=[tuple(int(i,16) for i in xy) for xy in re.findall(r'^W3D_REG C6 (\w+) (\w+)$',log,re.M)]
assert post==[(33,70),(5,0),(6,0),(18,0),(19,0),(24,65536),(47,7),(37,w[314]),(38,36480),(39,31616),(40,3072)]
assert w[64:69]==[0x47363331]+a[:4] and w[69:75]==[0,1<<31,0,0,128,1] and w[75]>>30==1
assert w[79:82]==[1,0,65] and w[92:95]==[1]+a[:2]
trace=list(struct.iter_unpack('<II',blob('irq-trace')))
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
take(32,0x57443331);take(33,6);identity();ready()
prev=take(36)
windows=[]
while len(windows)<3:
    low=take(36);period=take(35);high=take(36)
    assert prev<=low<=high<=low+10 and 9950000<=period<=10050000
    if low>prev and low>=3:windows.append([low,period,high]);prev=high
assert sum(windows,[])==w[16:25]
mhz=statistics.median(v[1] for v in windows)/100000
metrics={}
for j,(job,k,za,digest) in enumerate([('ffn3',640,1,'7a43e98330d44143f1725f88043c0c5b6a7670f2d8865105b8aefef1bf81ddcb'),('out',2432,114,'8c57825ce509ba9c142662fcc1e82ecfa6342996702629a348ff5a9cd71aaab6')]):
    irq=w[96+32*j:128+32*j]
    assert irq[:2]==[1,63] and irq[2]&0xff==0x5f and irq[3]&0x9f==0x92 and irq[4]&255==0
    assert irq[5:12]==[1<<31,63,0,0,1,0 if j else 1<<31,1023 if j else 63]
    assert 0x9000004<=irq[12]<0x9020000 and irq[13:16]==[1<<31,1023,0]
    m=w[160+128*j:288+128*j]
    assert m[:4]==[0xf006+32*j,1,6144,0xfef706+32*j] and 9950000<=m[4]<=10050000 and (m[5]>>7)&1==1-j
    assert m[6:16]==[1,0xfef717+j*32,2,0,65537,7,6144,1,65536,1] and m[43]==6144
    desc_words=[2-j,1+j,0]+[0x08401000+(j<<22)+(o<<20) for o in range(3)]+[za]
    assert m[36:43]==desc_words
    identity();ready();take(33,m[0]);identity();ready()
    for i in range(64,71):take(i,0xacce0000+i)
    desc(desc_words);identity();ready();take(33,m[3]);take(35,m[4])
    take(81,0xacce0051);take(33,m[7]);take(5,2);take(6,0);take(24,65537);take(47,7)
    identity();desc(desc_words)
    for n in range(10):take(14+n,m[16+n])
    for n in range(10):take(37+n,m[26+n])
    take(5,2);take(6,0);take(24,65537);take(33,m[7]);take(47,7);take(82,0xacce0052)
    ready();take(33,38+32*j)
    assert m[16:23]==[150 if j else 52,384,k*224,24576,0,0,k*24]
    assert m[27:36]==[15*k,13*k,3072,15*k//16,13*k//16,384,80 if j else 27,70 if j else 25,384]
    assert m[26]==m[23]+2 and k*24<=m[23]<8000000
    payload=[]
    for n,t in enumerate('abc'):
        name=job+'_'+t
        b=blob('after-'+name)
        assert b==blob('before-'+name)
        for prefix,section in [('pre',b[:4096]),('post',b[-4096:])]:
            assert section==hashlib.shake_256(('W3D1:'+prefix+':'+name).encode()).digest(4096)
        offset=[[0x2710,0x7710,0x25710],[0x2b710,0x3e710,0xb0710]][j][n]
        length=[32*k,k*192,24576][n]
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
take(33,70);ready()
assert pos==len(trace)
print(json.dumps(dict(session=r['session'],bit_sha256=r['bit_sha256'],elf_sha256=r['elf_sha256'],trace_pairs=len(trace),gic_restored=True,clock_windows=windows,median_MHz=mhz,results=metrics),indent=2))
