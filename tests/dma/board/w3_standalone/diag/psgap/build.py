"""Build the DDR-only, ARM-state interrupt demonstration. No debugger commands."""
import json,re,hashlib,struct,subprocess,os
from pathlib import Path
here=Path(__file__).resolve().parent
repo=here.parents[2]
orig=repo/'build/w3-board-survey/ps-queue-witness-202612131454'
old=repo/'build/w3d/live02/observation'
sha=lambda b:hashlib.sha256(b).hexdigest()
prior=(old/'prior-after-rx.bin').read_bytes()
assert sha(prior)=='490c8c5162f6524a34fc611fbd44cc524eef8e32140733715367aee7cbb62b13'
out=here/'Image'
out.mkdir(exist_ok=True)
os.environ.update(TEMP=str(out),TMP=str(out))
def save(name,raw):
    (out/name).write_text(raw,encoding="ascii",newline="\n")
cfg=(orig/'Queue/samples.h').read_text(encoding="ascii")
for a,b in [('0xf8000240, 15, 15','0xf8000240, 15, 0'),('0xf8000900, 15, 0','0xf8000900, 15, 15'),('0xf800700c, 0x00f4c864, 0','0xf800700c, 0x00f4c864, 4')]:
    assert cfg.count(a)==1
    cfg=cfg.replace(a,b)
save('samples.h',cfg)
guard=[]
manifest=json.loads((here.parent/'data/manifest.json').read_text())
for name in ['ffn3_a','ffn3_b','ffn3_c','out_a','out_b','out_c']:
    data=(old/('final-'+name+'.bin')).read_bytes()
    assert sha(data)==manifest[name]['final']
    for block in (data[:4096],data[-4096:]):
        guard.append('  {'+','.join('0x%08xu'%x for x in struct.unpack('<1024I',block))+'}')
save('guards.h','static const u32 guards[12][1024]={\n'+',\n'.join(guard)+'\n};\n')
tool=Path('D:/vivado/2025.2/gnu/aarch32/nt/gcc-arm-none-eabi/bin')
cmds=[]
def run(t,*args):
    cmd=[str(tool/f'arm-none-eabi-{t}.exe'),*map(str,args)]
    cmds.append(cmd)
    p=subprocess.run(cmd,cwd=out,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,check=False)
    if p.returncode:raise SystemExit(p.stdout.decode(errors='replace'))
    return p.stdout.decode('ascii').replace('\r\n','\n')
cc='-mcpu=cortex-a9 -marm -mfloat-abi=soft -std=c11 -O2 -Wall -Wextra -Werror -fno-common -fno-pic -ffreestanding -fno-builtin -fno-stack-protector -nostdlib -fno-unwind-tables -fno-asynchronous-unwind-tables -fno-ident'.split()
save('gcc.version',run('gcc','--version'))
run('gcc',*cc,'-I.','-T','../irq.ld','-Wl,--build-id=none','-Wl,-Map,irq.map','-o','irq.elf','../start.S','../main.c','../gic.c','-lgcc')
assert not run('nm','-u','irq.elf').strip()
sym=run('nm','-n','irq.elf');save('irq.nm',sym)
def val(key):return int(re.search(r'^([0-9a-f]{8}) . '+key+'$',sym,re.M)[1],16)
assert val('_start')==0x09400000 and val('__report')==val('report')==0x09440000 and val('__stack_top')<=0x09440000
assert 0x09420000<=val('audit')<val('__stack_top')-0x11400
save('irq.dis',run('objdump','-d','irq.elf'))
save('irq.headers',run('readelf','-hl','irq.elf'))
save('commands.json',json.dumps(cmds,indent=2)+'\n')
e=(out/'irq.elf').read_bytes()
entry,phoff=struct.unpack_from('<II',e,24)
phsize,n=struct.unpack_from('<HH',e,42)
assert (entry,phsize,n)==(0x09400000,32,3)
pp=[]
for u in range(n):
 t,off,va,pa,fs,ms,flags,align=struct.unpack_from('<8I',e,phoff+u*phsize)
 assert t==1 and pa==va==[0x09400000,0x09420000,0x09440000][u] and 0<ms<=0x20000 and fs<=ms and ms%4==0
 assert flags==[5,6,6][u]
 b=e[off:off+fs]+bytes(ms-fs)
 if u==0:
    assert fs==ms and struct.unpack_from('<I',b,val('w3_stopped')-entry)[0]==0xeafffffe
    assert b.count(struct.pack('<III',0xf8000244,0xffffffff,2))==1
    branch=struct.unpack_from('<I',b,24)[0]
    assert branch>>24==0xea and entry+32+(branch&0xffffff)*4==val('irq_entry')
 if u==1:assert pa+ms==val('__stack_top') and not any(b)
 if u==2:assert ms==2048 and fs==0
 (out/f'irq-{u}.bin').write_bytes(b)
 pp.append(dict(pa=hex(pa),filesz=fs,memsz=ms,sha=sha(b),flags=flags,blocks=(ms+32767)//32768))
meta=dict(elf_sha256=sha(e),entry=hex(entry),stop=hex(val('w3_stopped')),sp=hex(val('__stack_top')),audit=hex(val('audit')),vector=hex(val('irq_entry')),loads=pp,deployable=False,contract='W3D1 r02 P0/P1 PSGAP 0.1',gap={'job_active_min_ticks':700,'non_job_min_ticks':350000,'report_words':[423,424,458,459,460,461,462,463],'job_report_words':[72,73]},mode_prefill={'report_words':[448,449,450],'magic':'0x4d4f4445','mode_values':{'FULL':0,'LIGHT':1,'FAST':2},'complement':'~mode'},source={p:sha((here/p).read_bytes()) for p in ['main.c','start.S','irq.ld','gic.c','build.py']})
(here/'image-check.json').write_text(json.dumps(meta,indent=2)+'\n',encoding='ascii',newline='\n')
print('PSGAP_BUILD_OK',meta['elf_sha256'],pp)
