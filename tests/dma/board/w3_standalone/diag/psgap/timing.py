"""Additional delivery-timing experiment derived from the independent Unicorn harness for the frozen W3D IRQ ELF.

This executes the guest ELF unchanged. MMIO/PL/GIC are explicit testbench models,
not silicon evidence. Only w3_gap is cycle-skipped (it has no externally visible
side effect and returns with r0=0); all guest IRQ/vector/ISR instructions execute.
"""
from __future__ import annotations
import argparse, hashlib, json, struct, time
from pathlib import Path
import sys, re
sys.path.insert(0,str(Path(__file__).resolve().parent))
from modes import operations,MODES, handoff
if not __debug__: raise SystemExit('Run with assertions enabled')
HERE=Path(__file__).resolve().parent/'timing'
ROOT=HERE.parents[3]
sys.path.insert(0,str(ROOT/'build/w3-matrix/emulator'))
import unicorn as uc
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_A9, UC_ARM_REG_CPSR, UC_ARM_REG_PC,
    UC_ARM_REG_LR, UC_ARM_REG_SPSR, UC_ARM_REG_R0)

ELF=HERE.parent/'Image'/'irq.elf'
OBS=ROOT/'build/w3d/live02/observation'
MASK=uc.UC_PROT_READ|uc.UC_PROT_WRITE|uc.UC_PROT_EXEC
SAMPLES=[
(0xf800025c,0xffffffff,0),(0xf8000170,0xffffffff,0x00300600),(0xf8000108,0xffffffff,0x36008),(0xf800010c,0xffffffff,0x3f),(0xf8000178,0xffffffff,0),(0xf8000244,0xffffffff,0x02),(0xf8006054,0xffe0000f,1),(0xf8000910,0xffffffff,0x18),(0xf800000c,0xffffffff,1),(0xf8f02100,0xffffffff,0),(0xf8005000,0xffffffff,0x1c0),(0xf8f00628,1,0),(0xf8007014,0xc1f7f000,0x40000000),(0xf8003000,15,0),(0xf8003d00,1,0),(0xf8003e00,0x70,0x70),
]+[(0xf8003100+8*i,15,0) for i in range(8)]+[(0xf8f00000,0xffffffff,3),(0xf8f00004,0xffffffff,0x511),(0xf8000240,15,0),(0xf8000900,15,15),(0xf800700c,0x00f4c864,4)]
SAMPLE_MORE=(0xf800012c,0x015c040d)
GICD=0xf8f01000; GICC=0xf8f00100
SPI=1<<31; IRQ=63; NOIRQ=1023; REPORT=0x09440000
RX_BASE=0x08000000
SPECS=[('ffn3_a',0,0x08002710,20480,0x08401000),('ffn3_b',0,0x08007710,122880,0x08501000),('ffn3_c',0,0x08025710,24576,0x08601000),('out_a',1,0x0802b710,77824,0x08801000),('out_b',1,0x0803e710,466944,0x08901000),('out_c',1,0x080b0710,24576,0x08a01000)]

def sha(b): return hashlib.sha256(b).hexdigest()
def parse_elf(raw):
    if raw[:4]!=b'\x7fELF' or raw[4:7]!=b'\x01\x01\x01': raise ValueError('ELF must be ELF32 little-endian')
    machine=struct.unpack_from('<H',raw,18)[0]
    if machine!=40: raise ValueError(f'ELF machine={machine}, expected ARM')
    entry,phoff=struct.unpack_from('<II',raw,24); phsize,n=struct.unpack_from('<HH',raw,42)
    loads=[]
    for i in range(n):
        typ,off,va,pa,fs,ms,flags,align=struct.unpack_from('<8I',raw,phoff+i*phsize)
        if typ==1:
            if va!=pa or fs>ms or off+fs>len(raw): raise ValueError(f'bad PT_LOAD {i}')
            loads.append((pa,raw[off:off+fs],ms,flags))
    if entry!=0x09400000 or len(loads)!=3 or [x[0] for x in loads]!=[0x09400000,0x09420000,0x09440000]:
        raise ValueError(f'load layout/entry mismatch: {hex(entry)} {[hex(x[0]) for x in loads]}')
    return entry,loads

class Model:
 def __init__(self,cpu,fault):
    self.c=cpu; self.fault=fault; self.mm={a:v for a,m,v in SAMPLES}; self.mm[SAMPLE_MORE[0]]=SAMPLE_MORE[1]
    self.mm[0xe000a284]=0xffffffff;self.mm[0xe000a288]=0xffffffff;self.mm[0xe000a2c4]=0;self.mm[0xe000a2c8]=0;self.mm[0xe000a048]=0
    self.dist=0; self.cpuif=0; self.pmr=0; self.bpr=0; self.group=0; self.enable=0;self.pending=0;self.active=0
    self.priority_word=0;self.target_word=0; self.icfgr=0x55555555
    self.priority=128;self.iar=IRQ; self.iar_reads=0;self.eoir=[];self.pl_irq=False;self.delivered=0;self.irq_entries=0
    self.short=False;self.zero_at=None;self.frames=[];self.last_op=None
    self.ctrl=ctl; self.gt=(5<<32)-100000;self.origin=self.gt;self.commit=0;self.stores=0
    self.reply=0;self.job=0;self.started=False;self.acked=False;self.stopped=False;self.tag=0;self.upper=0;self.regs={};self.desc={};self.tick=100;self.status_reads=0
    self.log=[];self.gap_skips=0;self.gap_pcs=[];self.bad_mmio=[];self.windows=0
    self.rx=(OBS/'prior-after-rx.bin').read_bytes()
    if len(self.rx)!=747296: raise ValueError(f'RX length {len(self.rx)}')
    self.regs.update({0:0x4d4a5631,1:0xf6060003,2:0xf6064301,3:1,32:0x57443331,18:0,19:0})
    self.regs[35]=10_000_000
 def note(self,what,addr,size,val): self.log.append({'event':what,'addr':hex(addr),'size':size,'value':hex(val & ((1<<(8*size))-1))})
 def gread(self,a,size):
    off=a-GICD
    if GICD<=a<GICD+0x1000:
      if off==0:return self.dist
      if off==0x084:return self.group
      if off==0x104:return self.enable
      if off==0x184:return self.enable
      if off==0x204:return self.pending
      if off==0x284:return self.pending
      if off==0x304:return self.active
      if off==0x384:return self.active
      if off==0xc0c:return self.icfgr
      if off==0x43c:return self.priority_word
      if off==0x83c:return self.target_word
    off=a-GICC
    if GICC<=a<GICC+0x1000:
      if off==0:return self.cpuif
      if off==4:return self.pmr
      if off==8:return self.bpr
      if off==0xc:
        self.iar_reads+=1; val=self.iar if self.active==0 else NOIRQ
        if (val&0x3ff)==IRQ:self.active|=SPI;self.pending&=~SPI
        return val
      if off==0x14:return 0xff if not self.active else self.priority
      if off==0x18:return IRQ if self.pending&SPI and self.enable&SPI and not self.group&SPI else NOIRQ
    return 0
 def gwrite(self,a,size,v):
    off=a-GICD
    if GICD<=a<GICD+0x1000:
      if off==0:self.dist=v
      elif off==0x80+4: self.group=v
      elif off==0x104:self.enable|=v
      elif off==0x184:self.enable&=~v
      elif off==0x204:self.pending|=v
      elif off==0x284:self.pending&=~v
      elif off==0x304:self.active|=v
      elif off==0x384:self.active&=~v
      elif off==0xc0c:self.icfgr=(v&0x80000000)|(self.icfgr&0x40000000)|(v&0x3fffffff)
      elif off==0x43c:self.priority_word=v
      elif off==0x83c:self.target_word=v
      return
    off=a-GICC
    if GICC<=a<GICC+0x1000:
      if off==0:self.cpuif=v
      elif off==4:self.pmr=v&255
      elif off==8:self.bpr=v&255
      elif off==0x10:
        self.eoir.append(v); self.active&=~SPI
      return
 def pl_value(self,op):
    if op==0 and self.acked and not self.job:
      self.job=1;self.desc.clear();self.delivered=0;self.acked=False
    if op==32:return 0x57443331
    if op==33:
      self.status_reads+=1
      if self.status_reads==1:return 6
      if self.acked:return 0x26+32*self.job
      if self.started:return 0xfef717+32*self.job
      if self.desc:return 0xfef706+32*self.job
      return 0xf006+32*self.job
    if op in (5,):return 2 if self.started else 0
    if op==6:return 0
    if op in (18,19):return int(self.started and self.fault==('pending' if op==18 else 'dma-status'))
    if op==16 and self.fault=='short-read':return 1
    if op==17 and self.fault=='short-write':return 24572
    if op==37 and self.fault=='short-cycles':return 5
    if op==37 and self.fault=='late-cycles':return 8000000
    if op==35 and self.fault=='bad-clock':return 1
    if op==24:return 0x10001 if self.started else 0x10000
    if op==47:return 5 if self.fault in ('hp2-error','hp2-badid') and self.started else 7
    if op==34:return ((self.gt-self.origin)*3//10)&0xffffffff
    if op==35:return 10_000_000
    if op==36:return 50+(self.gt-self.origin)*3//100000000
    if 7<=op<=13:
      j=self.job
      return [2-j,1+j,0,0x08401000+(j<<22),0x08501000+(j<<22),0x08601000+(j<<22),1 if j==0 else 114][op-7]
    if 14<=op<=23:
      k=2432 if self.job else 640;c0=80 if self.job else 27;c2=70 if self.job else 25
      vals=[c0+c2,384,k*224,24576,0,0,k*24,k*40,1,1]
      return vals[op-14]
    if 37<=op<=46:
      k=2432 if self.job else 640;c0=80 if self.job else 27;c2=70 if self.job else 25
      vals=[k*40+2,15*k,13*k,3072,15*k//16,13*k//16,384,c0,c2,384]
      return vals[op-37]
    return self.regs.get(op,0)
 def gpio_read(self,a,size):
    if a==0xe000a06c:
      return self.reply
    return self.mm.get(a,0)
 def gpio_write(self,a,size,v):
    self.mm[a]=v
    if a!=0xe000a048:return
    if v==0:
      self.zero_at=self.gt
      return
    t=(v>>24)&255; op=v&255
    if t!=((~((v>>16)&255))&255) or ((v>>8)&255)!=(~op&255):
      self.reply=(t<<24)|(op<<16)|0x00fe;return
    assert t==self.tag%255+1
    if self.frames:
      assert self.zero_at is not None
      assert self.gt-self.zero_at>=(700 if self.short else 350000),(self.gt,self.zero_at,op)
    self.zero_at=None
    assert (op==127)==bool(len(self.frames)&1)
    self.frames.append((op,self.gt))
    self.tag=t
    if op==127: val=self.upper
    elif 64<=op<=70:
      self.desc[op]=0xacce0000|op;val=self.desc[op]
    elif op==81:
      self.commit=self.gt;self.stores+=1
      self.started=True;self.acked=False
      # Independent fixed live02 golden payload becomes the modeled PL result.
      name='ffn3_c' if self.job==0 else 'out_c';gold=(OBS/f'final-{name}.bin').read_bytes(); base=0x08601000 if self.job==0 else 0x08a01000
      assert bytes(self.c.mem_read(base,24576))==bytes(v^255 for v in gold[4096:-4096])
      if self.fault!='stale-c':self.c.mem_write(base,gold[4096:-4096])
      if self.fault=='blind-spot' and self.job==0:
        self.c.mem_write(base+4,bytes([gold[4100]^1]))
      if self.fault=='selector-drift' and self.job==1:
        self.c.mem_write(REPORT+449*4,struct.pack('<I',(profile+1)%3))
      if self.fault==('wrong-'+('ffn3' if self.job==0 else 'out')):
        b=bytearray(self.c.mem_read(base,24576));b[0]^=1;self.c.mem_write(base,bytes(b))
      if self.fault=='tail-guard' and self.job==1:
        tail=base+24576+4095
        self.c.mem_write(tail,bytes([self.c.mem_read(tail,1)[0]^1]))
      self.pl_irq=True;self.pending|=SPI
      val=0xacce0000|op
    elif op==82:
      if self.fault=='ack-stuck':
        self.started=True;self.acked=False;self.pl_irq=True
      else:
        self.started=False;self.acked=True;self.pl_irq=False
      self.job=0 if self.job==0 else 1;val=0xacce0000|op
    else:val=self.pl_value(op)
    if op!=127:self.upper=(val>>16)&0xffff
    low=val&0xffff
    if op==127 and self.fault=='bad-upper' and self.last_op==69:low^=1
    if self.fault=='spoiled-guard' and self.started and op==47 and not getattr(self,'corrupted',False):
        self.corrupted=True
        b=bytes(self.c.mem_read(0x08600000,1))
        self.c.mem_write(0x08600000,bytes([b[0]^0xff]))
    self.reply=(t<<24)|(op<<16)|low
    self.last_op=op
 def before_read(self,addr,size):
    if addr==0xf8f00208:return self.ctrl
    if addr==0xf8f00204:return self.gt>>32
    if addr==0xf8f00200:
      if self.ctrl&1 and self.fault!='stopped':
        # Coarse steps force scan_finish to handle the tail outside a frame.
        coarse=(injection=='FW' or self.fault=='tail-guard') and self.gt-self.origin>48_500_000
        self.gt+=(1000 if coarse else 100) if self.short else 1000
      return self.gt&0xffffffff
    if GICD<=addr<GICD+0x1000 or GICC<=addr<GICC+0x100:return self.gread(addr,size)
    if 0xe000a000<=addr<0xe000b000:return self.gpio_read(addr,size)
    if 0xf8000000<=addr<0xf8100000 or 0xf8f00000<=addr<0xf8f10000:return self.mm.get(addr,0)
    raise RuntimeError(f'unmapped MMIO read {addr:#x}/{size}')
 def write(self,addr,size,v):
    if addr==0xf8f00208:
      assert not ((self.ctrl^v)&~1);self.ctrl=v;return
    if addr in (0xf8f00200,0xf8f00204):raise ValueError("counter write")
    if GICD<=addr<GICD+0x3000 or GICC<=addr<GICC+0x1000:self.gwrite(addr,size,v);return
    if 0xe000a000<=addr<0xe000b000:self.gpio_write(addr,size,v);return
    raise RuntimeError(f'unexpected MMIO write {addr:#x}/{size}={v:#x}')
 def deliverable(self):
    return bool(self.pl_irq and self.pending&SPI and self.enable&SPI and not self.group&SPI and self.dist&1 and self.cpuif&1 and ((self.priority_word>>24)&255)<self.pmr and self.fault!='irq-undelivered')

def read_u(c,a,n):return int.from_bytes(c.mem_read(a,n),'little')
class MemoryProbe:
    """Observe guest data reads/writes by the actual r44/r57 report stores.

    Count directly at the DDR addresses, including calls outside scan_chunk or
    sample_check. The model's PL writes via mem_write are not guest accesses.
    """
    def __init__(self,cpu):
        self.inside=None
        self.next_job=0
        self.counts=[dict(in_read=0,out_read=0,in_write=0,out_write=0,reference=0)
                     for _ in range(2)]
        cpu.hook_add(uc.UC_HOOK_MEM_WRITE,self.mark,begin=REPORT+204*4,end=REPORT+345*4)
        cpu.hook_add(uc.UC_HOOK_MEM_READ|uc.UC_HOOK_MEM_WRITE,self.access,
                     begin=0x08400000,end=0x08a07fff)
        cpu.hook_add(uc.UC_HOOK_MEM_READ,self.reference,begin=0x08002710,end=0x080b670f)

    def mark(self,c,kind,addr,size,value,unused):
        j,r=divmod((addr-REPORT)//4-160,128)
        if r==44:
            assert self.inside is None and j==self.next_job
            self.inside=j
        elif r==57:
            assert self.inside==j
            self.inside=None
            self.next_job+=1

    def reference(self,c,kind,addr,size,value,unused):
        if self.inside is not None:
            assert size==4 and not addr%4
            self.counts[self.inside]['reference']+=1

    def access(self,c,kind,addr,size,value,unused):
        assert size==4 and not addr%4
        job=(addr-0x08400000)>>22
        assert self.inside is None or self.inside==job
        writing=kind==uc.UC_MEM_WRITE
        if writing:
            assert (0x08601000+(job<<22))<=addr<(0x08607000+(job<<22))
        key=('out_' if self.inside is None else 'in_')+('write' if writing else 'read')
        self.counts[job][key]+=1

    def finish(self,mode):
        assert self.inside is None and self.next_job==2
        for j,n in enumerate((48128,148480)):
            stats=self.counts[j]
            assert stats==dict(in_read=(4*n,216,0)[mode],
                               reference=(4*(n-6144)+6144,192,0)[mode],
                               in_write=6144 if mode==0 else 0,
                               out_write=6144 if mode else 0,
                               out_read=n*((4-j) if mode else 2)),(mode,j,stats)
        return self.counts


def run_one(fault='normal',max_insn=1800):
    raw=ELF.read_bytes(); elfhash=sha(raw); entry,loads=parse_elf(raw)
    nm=(HERE.parent/'Image'/'irq.nm').read_text(encoding='ascii')
    syms={m.group(2):int(m.group(1),16) for line in nm.splitlines() if (m:=__import__('re').match(r'^([0-9a-f]{8}) [A-Za-z] (\S+)$',line))}
    gap=syms['w3_gap'];stop=syms['w3_stopped']; irqvec=0x09400018
    # Find candidate GT counter loads in the linked frame_gap. The hook
    # only fires when an unmasked, pending SPI63 can actually be delivered.
    asm=(HERE.parent/'Image'/'irq.dis').read_text(encoding='ascii')
    body=asm.split('<frame_gap>:',1)[1].split('\n\n',1)[0]
    counters={int(m[1],16) for m in re.finditer(r'^\s*([0-9a-f]+):.*\bldr\s+.*#512\]',body,re.M)}
    assert counters, 'review GT polling PC in new disassembly'
    c=uc.Uc(uc.UC_ARCH_ARM,uc.UC_MODE_ARM);c.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A9)
    c.mem_map(0x08000000,0x01500000,MASK)
    for page,size in [(0xe000a000,0x1000),(0xf8000000,0x100000),(0xf8f00000,0x10000)]:c.mem_map(page,size,MASK)
    rx=(OBS/'prior-after-rx.bin').read_bytes();c.mem_write(RX_BASE,rx)
    for name,j,off,n,base in SPECS:
      data=(OBS/f'final-{name}.bin').read_bytes();assert len(data)==n+8192,(name,len(data),n)
      rel=off-RX_BASE
      c.mem_write(base-4096,data[:4096]);c.mem_write(base,rx[rel:rel+n]);c.mem_write(base+n,data[-4096:])
      assert read_u(c,base,4)==struct.unpack_from('<I',rx,rel)[0],(name,hex(read_u(c,base,4)),hex(struct.unpack_from('<I',rx,rel)[0]))
    for pa,b,ms,flags in loads:
      c.mem_write(pa,b)
      if ms>len(b):c.mem_write(pa+len(b),bytes(ms-len(b)))
    # The unmodified linked report is zero. Use the actual serialized mode input.
    payload=(HERE.parent/'selectors'/(MODES[profile].lower()+'.bin')).read_bytes()
    assert payload==handoff(profile,bytes(c.mem_read(REPORT,2048)))
    c.mem_write(REPORT,payload)
    # CPU state per live02 and modeled GIC D/C state: secure SYS, ARM, low vectors, MMU/caches off; GIC controls/PMR zero.
    c.reg_write(UC_ARM_REG_CPSR,0x600001df);c.cpr_write(15,0,12,0,0,1,False,0x09400000);c.cpr_write(15,0,1,0,0,1,False,0x08c50078)
    c.reg_write(UC_ARM_REG_PC,entry)
    m=Model(c,fault)
    probe=MemoryProbe(c) if fault=='normal' and injection=='FF' else None
    # Apply requested pre-existing/error conditions, not by altering guest code.
    if fault=='bad-id':m.regs[2]^=1
    if fault=='dirty-active':m.active=SPI
    if fault=='dirty-enabled':m.enable=SPI
    if fault=='dirty-pending':m.pending=SPI
    if fault=='wrong-icfgr':m.icfgr=0x15555555
    if fault=='iar-invalid':m.iar=62
    if fault=='wrong-ffn3':pass
    if fault=='wrong-out':pass
    if fault=='ack-stuck':pass
    instr=0; start=time.perf_counter()
    def memread(ucpu,access,addr,size,value,user):
      if not (GICD<=addr<GICD+0x3000 or GICC<=addr<GICC+0x1000 or 0xe000a000<=addr<0xe000b000 or 0xf8000000<=addr<0xf8100000 or 0xf8f00000<=addr<0xf8f10000):return
      v=m.before_read(addr,size)
      ucpu.mem_write(addr,int(v).to_bytes(size,'little'))
      if addr!=0xf8f00200:m.note('read',addr,size,v)
    def memwrite(ucpu,access,addr,size,value,user):
      if 0x08000000<=addr<0x09500000:return
      if not (GICD<=addr<GICD+0x3000 or GICC<=addr<GICC+0x1000 or 0xe000a000<=addr<0xe000b000):
        raise RuntimeError(f'unexpected MMIO write {addr:#x}/{size}={value:#x}')
      m.write(addr,size,value);m.note('write',addr,size,value)
    def job_boundary(ucpu,access,addr,size,value,user):
        j,r=divmod((addr-REPORT)//4-160,128)
        if r==44:m.short=True
        if r==57:m.short=False
    c.hook_add(uc.UC_HOOK_MEM_WRITE,job_boundary,begin=REPORT+204*4,end=REPORT+345*4)
    c.hook_add(uc.UC_HOOK_MEM_READ,memread,begin=0xe0000000,end=0xffffffff)
    c.hook_add(uc.UC_HOOK_MEM_WRITE,memwrite,begin=0xe0000000,end=0xffffffff)
    def code(ucpu,addr,size,user):
      nonlocal instr
      instr+=1
      cpsr=ucpu.reg_read(UC_ARM_REG_CPSR)
      early=addr==syms['g_precommit'] and fault=='early'
      if early:m.pl_irq=True;m.pending|=SPI
      correct_time=(addr in counters if injection[m.job]=='F' else addr==syms['g_wait'])
      # Advance the independently clocked PL model to a valid IRQ instant
      # while a slow upper frame is in flight (F) or at g_wait (W).
      if m.deliverable() and correct_time and not m.delivered and not early:
        m.gt=max(m.gt,m.commit+((40*(2432 if m.job else 640)+2)*10+2)//3+100)
      enough=(m.gt-m.commit)*3>=(40*(2432 if m.job else 640)+2)*10
      if m.deliverable() and (cpsr&0x80)==0 and not m.delivered and (early or (enough and correct_time)):
        old=cpsr;new=(old&0xf0000040)|0x192
        ucpu.reg_write(UC_ARM_REG_CPSR,new)
        ucpu.reg_write(UC_ARM_REG_SPSR,old)
        ucpu.reg_write(UC_ARM_REG_LR,addr+4)
        ucpu.reg_write(UC_ARM_REG_PC,irqvec)
        m.delivered+=1;m.irq_entries+=1;m.log.append({'event':'exception_inject','interrupted_pc':hex(addr),'old_cpsr':hex(old),'new_cpsr':hex(new),'vector':hex(irqvec),'lr_irq':hex(addr+4)})
        ucpu.emu_stop();return
      if addr==gap:
        m.gt+=12_000_000
        ucpu.reg_write(UC_ARM_REG_R0,0);ucpu.reg_write(UC_ARM_REG_PC,ucpu.reg_read(UC_ARM_REG_LR));m.gap_skips+=1;ucpu.emu_stop();return
    for target in [gap,syms['g_wait'],syms['g_precommit'],*counters]:
        c.hook_add(uc.UC_HOOK_CODE,code,begin=target,end=target)
    try:
      while c.reg_read(UC_ARM_REG_PC)!=stop and instr<1500000:
        pc=c.reg_read(UC_ARM_REG_PC)
        c.emu_start(pc,stop,count=90000000)
        if instr>1500000:raise ValueError("execution bound")
      terminal=c.reg_read(UC_ARM_REG_PC)==stop
      if not terminal:raise TimeoutError(f'guest instruction limit, pc={c.reg_read(UC_ARM_REG_PC):#x}, instructions={instr}')
    except Exception as e:
      terminal=False; fault_error=f'{type(e).__name__}: {e}; pc={c.reg_read(UC_ARM_REG_PC):#x}, cpsr={c.reg_read(UC_ARM_REG_CPSR):#x}'
    else:fault_error=None
    report=struct.unpack('<512I',c.mem_read(REPORT,2048)); rc=report[5]; stage=report[6]
    # Independent trace checks are deliberately separate from guest result fields.
    iar_reads=sum(1 for x in m.log if x['event']=='read' and int(x['addr'],16)==GICC+0xc)
    eoi_writes=[x for x in m.log if x['event']=='write' and int(x['addr'],16)==GICC+0x10]
    result={'scenario':fault,'terminal':terminal,'fault':fault_error,'elf_sha256':elfhash,'report_magic':hex(report[0]),'report_state':report[1],'rc':rc,'first_error_stage':stage,'error_detail':list(report[26:29]),'entry_flags':hex(report[29]),'guest_stage':report[7],'report_gic':list(report[64:96]),'job0':list(report[96:128]),'job1':list(report[128:160]),'hook_count':instr,'w3_gap_skips':m.gap_skips,'irq_exception_entries':m.irq_entries,'iar_read_count':iar_reads,'eoir_tokens':[int(x['value'],16) for x in eoi_writes],'elapsed_s':round(time.perf_counter()-start,3),'trace':m.log}
    # The ISR proof requires actual exception vector and executed code; verify the link-register/report evidence.
    if fault=='normal':
      assert report[0]==report[64]==0x35514749 and len(m.frames)==2*report[30]
      pattern=operations(profile); n=len(pattern)
      ops=[op for op,_ in m.frames[::2]]
      assert ops[-(2*n+7):-7]==pattern+pattern
      assert report[162]==report[290]==(6144 if profile==0 else 0)
      assert report[448:454]==(0x4d4f4445,profile,profile^0xffffffff,3 if profile else 0,3,int(profile>0))
      for j in [0,1]:
        a=160+128*j
        nw=(56*(2432 if j else 640)+12288,108,0)[profile]
        assert report[a+58:a+62]==(n,2*n,nw,nw)
        assert report[a+64]>=700*2*n and report[a+72]>=700 and report[a+73]==700
        assert report[a+66]==0x42415433 and report[a+69:a+72]==(nw,nw,profile)
        if profile==0:
            assert report[a+62]<=nw and report[a+63]<=nw and report[a+65]<=report[a+64]
            if injection=='FW': assert max(report[a+62:a+64])<nw
        else: assert report[a+62]==report[a+63]==report[a+65]==0
        assert ((report[96+32*j+16]-report[a+48])&0xffffffff)>0
      assert terminal and report[1]==2 and rc==0,(fault,{k:v for k,v in result.items() if k!='trace'},list(report[:16]))
      assert m.irq_entries==2 and iar_reads==2 and len(eoi_writes)==2,(m.irq_entries,iar_reads,len(eoi_writes))
      assert [int(x['value'],16) for x in eoi_writes]==[63,63]
      assert report[96]==report[128]==1 and report[97]==report[129]==63
      assert report[102]==report[134]==63 # original token retained for EOI
      assert report[105]==report[137]==1 # exactly one EOI per job
      assert report[101]==report[133]==SPI # active at IRQ entry
      assert report[99]&0x1f==0x12 and report[131]&0x1f==0x12
      assert report[99]&0x80 and report[131]&0x80
      assert report[106]==0 and report[107]==NOIRQ # job0 pending before unmask
      assert report[138]==0 and report[139]==NOIRQ # job1 clean before unmask
      assert report[109]==report[141]==SPI # active before mainline EOI
      assert report[103]==report[135]==0 # active cleared after EOI
      assert report[110]==report[142]==NOIRQ # post-EOI HPPIR
    if fault=='normal':
      (HERE/(MODES[profile]+'-'+injection+'-report.bin')).write_bytes(bytes(c.mem_read(REPORT,2048)))
      (HERE/(MODES[profile]+'-'+injection+'-trace.bin')).write_bytes(bytes(c.mem_read(report[31],8192)))
    assert m.ctrl==ctl
    if probe:result['guest_ddr_words']=probe.finish(profile)
    result['stores']=m.stores
    result['control']=ctl
    if fault=='normal':
      assert report[416]==report[418]==ctl and report[417]==(ctl|1) and m.stores==2
      assert report[421]-report[419]==1 and report[423]>=700 and report[424]==2*report[30]-4
      assert report[458:461]==(0x47415031,700,350000) and report[461]>=350000
      assert report[462:464]==(4*n,report[424]-4*n)
      assert report[423]==min(report[232],report[360],report[461])
    result['scans']=[list(report[a+58:a+71]) for a in (160,288)]
    if fault=='tail-guard' and profile==0:
      assert m.stores==2 and m.eoir==[63] and report[26]==0x08a07ffc and rc==0x922
    if fault in ('spoiled-guard','wrong-ffn3','stale-c','blind-spot'):
      assert m.stores==1 and len(m.eoir)==int(profile==2 or (profile==1 and fault=='blind-spot'))
    if fault in ('short-read','short-write','pending','dma-status','short-cycles','late-cycles','hp2-error'):
      assert m.stores==1 and not m.eoir
      assert all(op!=82 for op,gt in m.frames)
    if fault in ('early','stopped','wrong-ctrl','bad-id','bad-upper','bad-clock'):assert not m.stores
    result['acks']=sum(op==82 for op,gt in m.frames)
    result['audit_sha256']=sha(bytes(c.mem_read(report[31],8192)))
    return result

HERE.mkdir(exist_ok=True)
results=[]
pin=json.loads((HERE.parent/'image-check.json').read_bytes())['elf_sha256']
for profile in range(3):
  for injection,ctl in [('FF',9),('FW',8),('WF',0),('WW',1),('FF',5)]:
    faults=['normal']
    if ctl==9:
      faults+=['early','stopped','bad-id','bad-upper','spoiled-guard','tail-guard',
               'iar-invalid','wrong-ffn3','wrong-out','hp2-error','ack-stuck',
               'irq-undelivered','bad-clock','short-read','short-write','pending',
               'dma-status','short-cycles','late-cycles','blind-spot','stale-c','selector-drift']
    if ctl==5:faults=['wrong-ctrl']
    if '--smoke' in sys.argv:faults=['normal'] if ctl==9 else []
    for f in faults:
        r=run_one(f)
        assert r['terminal'] and r['elf_sha256']==pin,(profile,injection,f,r['fault'])
        if f!='normal':assert r['rc'] and r['report_state']==4,(profile,injection,f,r['rc'])
        events=[x for x in r.pop('trace') if x['event']=='exception_inject']
        r.update(mode=MODES[profile],timing=injection,events=events)
        results.append(r)
        print(MODES[profile],injection,f,r['rc'],r['first_error_stage'],r['irq_exception_entries'],r['eoir_tokens'],flush=True)
(HERE/'summary.json').write_text(json.dumps(results,indent=2)+'\n',encoding='ascii',newline='\n')
print('PSGAP_IRQ_MODEL_OK',len(results))
