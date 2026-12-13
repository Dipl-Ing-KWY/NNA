"""Read-only W3D1 evidence replay, Python standard library only. Never contacts a board."""
from pathlib import Path
import hashlib, json, re, statistics, struct, zipfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
if not __debug__:
    raise RuntimeError('Assertions must be enabled')
SHA = lambda blob: hashlib.sha256(blob).hexdigest()
M = json.loads((HERE/'manifest.json').read_text(encoding='utf-8'))
assert M['package']=='artifacts/local/W3D1-9a061c74' and M['deployable'] is False
PKG = REPO/M['package']
for name, h in M['sha256'].items():
    assert SHA((PKG/name).read_bytes()) == h, name
assert M['sha256']['w3d.bit']=='0c5b78ffa0304b0a854bad48ff3021571009507d502c568e9ce2eff009a0de46'
assert M['sha256']['w3d.xsa']=='db5478a4b7778ce9a2dba614c809e4324dee503549f860d4582f7406430580b1'
z = zipfile.ZipFile(PKG/'W3D1-9a061c74.zip')
assert len(z.namelist()) == len(set(z.namelist())) and set(z.namelist()) == set(M['members'])
for name, h in M['members'].items():
    with z.open(name) as f:
        assert hashlib.file_digest(f,'sha256').hexdigest()==h, name
for name in ['w3d.bit','w3d.xsa']:
    assert M['sha256'][name]==M['members']['r02/'+name]
assert M['members']['r02/rtl/w3d_hp.sv']=='a3669d88296f978d6fb7223584d19928d8ba65635cfc3c875c0fd767241f6547'
E,F='live01/','live02/'
def txt(path):
    return z.read(path).decode('utf-8-sig').replace('\r\n','\n')
def trace(sub):
    a=txt(sub+'tap.stdout')
    session=json.loads(txt(sub+'tap-session.json'))
    assert session['server_rc']==session['client_rc']==0 and session['remaining_listeners']==[]
    assert session['bit_sha256']==M['sha256']['w3d.bit']
    assert session['script_sha256']==SHA(z.read(sub+'ps.tcl'))
    assert session['session']==txt(sub+'single-attempt')
    assert session['pins_sha256'].lower()==SHA(z.read(sub+'pins.json'))
    assert not re.search(r'^BEGIN (CON|DOW|STPI|RWR|STOP|BPADD|BPREMOVE) ',a,re.M)
    assert 'PSQ1_CONTINUITY cpu0_pc=081000cc cpsr=600001df held=2 locked=1' in a
    assert a.count('DISCONNECTED')==1 and 'ERROR ' not in a
    assert (HERE/(sub[:-1]+'-stdout.txt')).read_text(encoding='utf-8')=='\n'.join(x.rstrip() for x in a.splitlines())+'\n'
    assert json.loads((HERE/(sub[:-1]+'-receipt.json')).read_text())==session
    return a,session

e,es=trace(E)
f,fs=trace(F)
assert es['session']==fs['prior_session']=='d58194b406dd46588f49d79bac617dc9'
assert fs['session']=='9a061c74f79645c6a60a645261b8f8c5'
assert es['prior_session']=='f01ed5797b1546d9ad5c149d60316e9d'
assert es['job_starts_logged']==0 and es['result']=='STOPPED' and ' -bin -file ' not in e
assert txt(E+'tap.stderr').strip()=='PS_STOP C3 insufficient new frequency windows'
assert 'VOLATILE_BIT '+M['sha256']['w3d.bit'] in e and e.count('BEGIN LOAD ')==1
assert e.count('CONFIGURED_EOS_PCFG_DONE')==1 and 'POST_CONFIG_OK' in e
assert es['observed_stages']==['C1','C2'] and fs['observed_stages']==['C1','C2','C3','C4','C5','C6']
assert 'BEGIN LOAD ' not in f and 'CONTINUITY_R02 '+es['session'] in f and '0x727f0000' in f
assert fs['result']=='W3D_SESSION_OK' and not txt(F+'tap.stderr').strip()
assert fs['matrix_jobs']==fs['job_starts_logged']==2
assert f.rstrip().endswith('DISCONNECTED\nW3D_SESSION_OK')
assert re.findall(r'^JOB_VERIFIED (\w+) (\d+)$',f,re.M)==[('ffn3','6144'),('out','6144')]
assert re.findall(r'^START_ONCE (\w+)',f,re.M)==re.findall(r'^ACK_ONCE (\w+)',f,re.M)==['ffn3','out']
assert f.count('DDR_MATCH ')==18 and f.count('ORIGINAL_OK ')==10
for name in ('code','psq','report','rx','rw'):
    data=z.read(E+'observation/prior-before-'+name+'.bin')
    assert data==z.read(F+'observation/prior-before-'+name+'.bin')==z.read(F+'observation/prior-after-'+name+'.bin')
assert SHA(z.read(F+'observation/prior-after-psq.bin'))=='8f1c0efdac77def4a14aad71f85a053f42983789a5744dc7144850e56ff7275d'

def replay_gpio(log,seq):
    # Recover every low/high operation from the actual words written and sampled.
    # Require a blank frame between two tags and two equal replies per request.
    frames=[]
    other=[]
    payload=[]
    opened=None
    for line in log.splitlines():
        if line.startswith('BEGIN MWR'):
            msg=line.split('{',1)[1][:-1].split()
            assert msg[:5]==['mwr','-address-space','PA','-size','w']
            if msg[5]=='-bin':
                assert opened is None and msg[6]=='-file'
                start=int(msg[-2],0)
                data=z.read(F+'observation/'+msg[7].split('/')[-1])
                assert len(data)==4*int(msg[-1])
                payload.append((start,data))
                continue
            addr,v=(int(v,0) for v in msg[5:])
            if addr!=0xe000a048:
                other.append((addr,v))
                continue
            if v:
                assert opened is None
                op=v & 255
                seq=seq%255+1
                assert v==(seq<<24)|((255-seq)<<16)|((255-op)<<8)|op
                opened=op
                samples=[]
            elif opened is not None:
                assert len(samples)>=2 and samples[-2]==samples[-1]
                raw=samples[-1]
                assert raw>>16==(seq<<8)|opened
                frames.append((opened,raw&65535))
                opened=None
        elif opened is not None and line.startswith('RESULT MRD') and 'E000A06C:' in line:
            samples.append(int(line.split('E000A06C:')[1].strip(),16))
    assert opened is None and len(frames)%2==0
    values=[]
    for (op,lo),(high,hi) in zip(frames[::2],frames[1::2]):
        assert high==127 and op!=127
        values.append((op,lo|(hi<<16)))
    printed=[(int(op,16),int(v,16)) for op,v in re.findall(r'^W3D_REG C\d (\w+) (\w+)$',log,re.M)]
    assert printed==values
    return seq,values,other,payload

last,first,post,empty=replay_gpio(e,0)
assert last==114 and not empty and all(op<64 for op,v in first)
assert post==[(0xf8000008,0xdf0d),(0xf8000900,15),(0xf8000240,0),(0xf8000004,0x767b),(0xe000a284,0xffffffff),(0xe000a288,0xffffffff)]
end,words,cleanup,ram=replay_gpio(f,last)
assert cleanup==[(0xe000a288,0),(0xe000a284,0)] and end==102
assert [op for op,v in words if op>=64]==[64,65,66,67,68,69,70,81,82]*2
windows=[tuple(map(int,m)) for m in re.findall(r'^WINDOW (\d+) (\d+) (\d+)$',f,re.M)]
assert len(windows)==7 and windows[0][0]>62 and all(b>=a and b-a<=10 and 9950000<=p<=10050000 for a,p,b in windows)
assert all(x[2]<y[0] for x,y in zip(windows,windows[1:]))
periods=[p for a,p,b in windows]
assert [v for op,v in words if op==35][:7]==periods
mhz=statistics.mean(periods)/100000
t0,t1,u0,u1,u2,u3=map(int,re.search(r'^CLOCK_SAMPLE \{[^}]+\} ((?:\d+ ){6})',f,re.M)[1].split())
assert [v for op,v in words if op==34]==[t0,t1]
delta=(t1-t0)&0xffffffff
bounds=[delta/(u3-u0),delta/(u2-u1)]
assert 95<bounds[0]<mhz<bounds[1]<105 and u0<=u1<u2<=u3

metrics={}
spans=[]
goldens={'ffn3':'7a43e98330d44143f1725f88043c0c5b6a7670f2d8865105b8aefef1bf81ddcb',
         'out':'8c57825ce509ba9c142662fcc1e82ecfa6342996702629a348ff5a9cd71aaab6'}
for j,(job,k,za) in enumerate([('ffn3',640,1),('out',2432,114)]):
    stage='C'+str(4+j)
    fields=[(int(op,16),int(v,16)) for op,v in re.findall(r'^W3D_REG '+stage+r' (\w+) (\w+)$',f,re.M)]
    a=fields.index((81,0xacce0051))
    b=fields.index((82,0xacce0052))
    before,done,after=map(dict,(fields[:a],fields[a+1:b],fields[b+1:]))
    ident={32:0x57443331,0:0x4d4a5631,1:0xf6060003,2:0xf6064301,3:1}
    ready={5:0,6:0,18:0,19:0,24:0x10000,47:7}
    for reg,v in ident.items():
        assert before[reg]==done[reg]==v
    for reg,v in ready.items():
        assert before[reg]==after[reg]==v
    assert (before[33],done[33],after[33])==(0xfef706+j*32,0xfef717+j*32,0x26+j*32)
    assert (done[5],done[6],done[18],done[19],done[24],done[47])==(2,0,0,0,0x10001,7)
    base=0x08400000+j*0x400000
    desc=[2-j,1+j,0,base+4096,base+0x101000,base+0x201000,za]
    for reg,v in enumerate(desc,7):
        assert before[reg]==done[reg]==v
    assert [done[i] for i in [14,15,16,17,20]]==[[52,150][j],384,k*224,24576,k*24]
    assert [done[i] for i in range(38,47)]==[k*15,k*13,3072,k*15//16,k*13//16,384,[27,80][j],[25,70][j],384]
    busy,cycles=done[21],done[37]
    assert 0<busy and busy+2==cycles<8000000
    assert f.index('START_ONCE '+job)<f.index('DDR_MATCH result '+job+'_c')<f.index('ACK_ONCE '+job)<f.index('JOB_VERIFIED '+job)
    int_inputs=[]
    for i,buf in enumerate('abc'):
        key=job+'_'+buf
        blobs=[z.read(F+'observation/'+point+'-'+key+'.bin') for point in ['stage','result','final']]
        pre,res,final=blobs
        assert pre==z.read('data/'+key+'.bin') and res==final==z.read('data/'+key+'.expected')
        assert pre[:4096]==res[:4096] and pre[-4096:]==res[-4096:]
        assert len(pre)==8192+[32*k,192*k,24576][i]
        addr=base+0x100000*i
        for offset in range(0,len(pre),32768):
            spans.append((addr+offset,pre[offset:offset+32768]))
        if i<2:
            assert pre==res
            int_inputs.append(pre[4096:-4096])
        else:
            assert all(x^y==255 for x,y in zip(pre[4096:-4096],res[4096:-4096]))
            assert SHA(res[4096:-4096])==goldens[job]
    # Recompute using only the actual staged A bytes and signed B panels.
    activations,weights=int_inputs
    matrix=memoryview(weights).cast('b')
    expected=bytearray()
    for row in range(32):
        x=[v-za for v in activations[row*k:row*k+k]]
        for panel in range(12):
            tiles=matrix[panel*k*16:(panel+1)*k*16]
            for col in range(16):
                y=tiles[col::16]
                expected.extend(struct.pack('<i',sum(a*b for a,b in zip(x,y,strict=True))))
    assert expected==res[4096:-4096] and len(expected)==6144*4
    us=cycles/mhz
    metrics[job]=dict(M=32,K=k,N=192,Za=za,words=6144,sha256=goldens[job],
        hp0_read_bytes=done[38]*8,hp2_read_bytes=done[39]*8,hp0_write_bytes=done[40]*8,
        hp0_ar=done[41],hp2_ar=done[42],hp0_aw=done[43],
        read_commands=done[14],write_commands=done[15],vectors=done[20],busy=busy,
        start_to_irq_cycles=cycles,us=us,read_MBps=done[16]/us,
        gops=32*k*192*2/(us*1000),read_wait=done[22],write_wait=done[23])
assert len(spans)==25 and spans==ram
assert f.count('GIC_RAW ')==f.count('pending=00000000 active=00000000 enable=00000000 route=00000000')==7
assert 'W3D_SYSTEM_PASS late_AW=256' in txt('system02/normal.log')
assert 'CROSS_PASS reason=82' in txt('fault02/cross.log') and 'STALL_PASS reason=92' in txt('fault02/stall.log')
assert 'All user specified timing constraints are met.' in txt('r02/timing.rpt')
assert 'W3D_TIMING 0.131 0.050' in txt('impl02.console.txt')
summary=dict(verified=True,independently_recomputed_words=12288,deployable=False,clock_MHz=mhz,reference_Hz=50000000,
    ref_edges_per_window=5000000,intervals=windows,host_MHz_bounds=bounds,
    gpio_registers=[len(first),len(words)],loads=1,starts=2,acks=2,
    PL_IRQ_observed=True,CPU_IRQ_delivery_observed=False,metrics=metrics)
print(json.dumps(summary,indent=2,sort_keys=True))
