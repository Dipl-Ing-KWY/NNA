"""Independent strict Unicorn harness for the frozen W3D IRQ ELF.

This executes the guest ELF unchanged. MMIO/PL/GIC are explicit testbench models,
not silicon evidence. Only w3_gap is cycle-skipped (it has no externally visible
side effect and returns with r0=0); all guest IRQ/vector/ISR instructions execute.
"""
from __future__ import annotations
import argparse, hashlib, json, struct, time
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
sys.path.insert(0,str(ROOT/'build/w3-matrix/emulator'))
import unicorn as uc
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_A9, UC_ARM_REG_CPSR, UC_ARM_REG_PC,
    UC_ARM_REG_LR, UC_ARM_REG_SPSR, UC_ARM_REG_R0, UC_ARM_REG_R1)

ELF=HERE.parent/'Image'/'irq.elf'
OBS=ROOT/'build/w3d/live02/observation'
MASK=uc.UC_PROT_READ|uc.UC_PROT_WRITE|uc.UC_PROT_EXEC
SAMPLES=[
(0xf800025c,0xffffffff,0),(0xf8000170,0xffffffff,0x00300600),(0xf8000108,0xffffffff,0x36008),(0xf800010c,0xffffffff,0x3f),(0xf8000178,0xffffffff,0),(0xf8000244,0xffffffff,0x02),(0xf8006054,0xffe0000f,1),(0xf8000910,0xffffffff,0x18),(0xf800000c,0xffffffff,1),(0xf8f02100,0xffffffff,0),(0xf8005000,0xffffffff,0x1c0),(0xf8f00628,1,0),(0xf8007014,0xc1f7f000,0x40000000),(0xf8003000,15,0),(0xf8003d00,1,0),(0xf8003e00,0x70,0x70),
]+[(0xf8003100+8*i,15,0) for i in range(8)]+[(0xf8f00000,0xffffffff,3),(0xf8f00004,0xffffffff,0x511),(0xf8000240,15,0),(0xf8000900,15,15),(0xf800700c,0x00f4c864,4)]
SAMPLE_MORE=(0xf800012c,0x015c040d)
GICD=0xf8f01000; GICC=0xf8f00100
GICD_READS={GICD+x for x in (0x000,0x084,0x104,0x184,0x204,0x284,0x304,0x384,0xc0c,0x43c,0x83c)}
GICD_WRITES=GICD_READS
GICC_READS={GICC+x for x in (0x000,0x004,0x008,0x00c,0x014,0x018)}
GICC_WRITES={GICC+x for x in (0x000,0x004,0x008,0x010)}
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
 def __init__(self,cpu,fault,mode,irq_timing='wait'):
    self.c=cpu; self.fault=fault; self.mode=mode; self.mm={a:v for a,m,v in SAMPLES}; self.mm[SAMPLE_MORE[0]]=SAMPLE_MORE[1]
    self.mm[0xe000a284]=0xffffffff;self.mm[0xe000a288]=0xffffffff;self.mm[0xe000a2c4]=0;self.mm[0xe000a2c8]=0;self.mm[0xe000a048]=0
    self.dist=0; self.cpuif=0; self.pmr=0; self.bpr=2; self.group=0; self.enable=0;self.pending=0;self.active=0
    self.priority_word=0x80808080;self.target_word=0; self.icfgr=0x55555555
    self.iar=IRQ; self.iar_reads=0;self.priority=128;self.eoir=[];self.pl_irq=False;self.delivered=0;self.irq_entries=0
    self.job=0;self.started=False;self.acked=False;self.stopped=False;self.tag=0;self.upper=0;self.reply=0;self.regs={};self.desc={};self.tick=100;self.status_reads=0
    self.log=[];self.gap_skips=0;self.gap_pcs=[];self.bad_mmio=[];self.windows=0
    self.audit_expected=[];self.ddr_guest_writes=[[],[]];self.poison_blocks=[0,0];self.scan_reads={};self.scan_overlap_reads={};self.scan_chunks=[];self.sample_reads={}
    self.scan_chunk_active=False;self.scan_chunk_addrs=[];self.scan_chunk_job=0;self.scan_chunk_phase=0;self.scan_chunk_source=''
    self.sample_active=False;self.sample_job=0;self.sample_poison=0;self.sample_addrs=[];self.mode_guard_calls=0
    self.gt=0xfffff000;self.gt_hi=0;self.gt_ctl=1;self.pl_count=0;self.gt_reads=0;self.irq_schedule=irq_timing
    self.commit64=None;self.irq_target64=None;self.pl_cycles=(33970,93674);self.irq_events=[]
    self.frame_gaps=[];self.frame_gap_start=None;self.frame_gap_job=None;self.frame_gap_calls=0
    self.data_zero_at=None;self.job_active_addr=None;self.scan_finish_reads=[]
    self.frame_gap_calibration=False;self.job_gap_accum=[[],[]];self.job_gap_min_writes=[[],[]]
    self.scan_r65=[[],[]];self.gap_report_writes={}
    self.pending_reply=None;self.pending_reply_reads=0;self.pending_reply_delay=100001;self.late_reply_injected=False
    self.rx=(OBS/'prior-after-rx.bin').read_bytes()
    if len(self.rx)!=747296: raise ValueError(f'RX length {len(self.rx)}')
    self.regs.update({0:0x4d4a5631,1:0xf6060003,2:0xf6064301,3:1,32:0x57443331,18:0,19:0})
    self.regs[35]=10_000_000
 def advance(self,gt,pl):
    old=self.gt; total=old+gt; self.gt=total & 0xffffffff; self.gt_hi=(self.gt_hi+(total>>32)) & 0xffffffff; self.pl_count=(self.pl_count+pl)&0xffffffff
 def now64(self):return (self.gt_hi<<32)|self.gt
 def schedule_completion(self):
    if self.commit64 is None:raise RuntimeError('completion scheduled before START')
    j=0 if self.job==0 else 1
    target=self.commit64+(self.pl_cycles[j]*10//3)
    now=self.now64()
    if target>now:
      delta=target-now;self.advance(delta,delta*3//10)
    self.irq_target64=target;self.pl_irq=True;self.pending|=SPI
    self.irq_events.append({'job':j,'target_gt':target,'actual_gt':self.now64(),'pl_cycles':self.pl_cycles[j]})
 def gt_read(self,addr):
    if addr==0xf8f00208:return self.gt_ctl
    if addr==0xf8f00204:return self.gt_hi
    if addr==0xf8f00200:
      self.gt_reads+=1; val=self.gt
      if self.fault not in ('gt-stopped','gt-not-enabled'): self.advance(100 if self.gt_reads%2 else 500,30 if self.gt_reads%2 else 150)
      return val
    return None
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
    raise RuntimeError(f'unexpected GIC read {a:#x}/{size}')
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
    if op==0 and self.acked and self.job==0:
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
    if op in (18,19):return 0
    if op==5 and self.fault=='preflight-ready' and not self.started:return 2
    if op==24 and self.fault=='preflight-bridge' and not self.started:return 0
    if op==47 and self.fault=='preflight-phase' and not self.started:return 5
    if op==24:return 0x10001 if self.started else 0x10000
    if op==47:return 5 if self.fault in ('hp2-error','hp2-badid') and self.started else 7
    if op==34:return self.pl_count
    if op==35:return 10_000_000
    if op==36:self.tick+=1;self.windows+=1;return self.tick
    if 7<=op<=13:
      j=self.job
      return [2-j,1+j,0,0x08401000+(j<<22),0x08501000+(j<<22),0x08601000+(j<<22),1 if j==0 else 114][op-7]
    if 14<=op<=23:
      k=2432 if self.job else 640;c0=80 if self.job else 27;c2=70 if self.job else 25
      vals=[c0+c2,384,k*224,24576,0,0,k*24,k*24,0,0]
      return vals[op-14]
    if 37<=op<=46:
      k=2432 if self.job else 640;c0=80 if self.job else 27;c2=70 if self.job else 25
      vals=[k*24+2,15*k,13*k,3072,15*k//16,13*k//16,384,c0,c2,384]
      return vals[op-37]
    return self.regs.get(op,0)
 def gpio_read(self,a,size):
    if a==0xe000a06c:
      if self.pending_reply is not None:
        self.pending_reply_reads+=1
        if self.pending_reply_reads>self.pending_reply_delay:
          self.reply=self.pending_reply;self.pending_reply=None
      return self.reply
    if a not in self.mm:raise RuntimeError(f'unexpected GPIO read {a:#x}/{size}')
    return self.mm[a]
 def gpio_write(self,a,size,v):
    self.mm[a]=v
    if a!=0xe000a048:raise RuntimeError(f'unexpected GPIO write {a:#x}/{size}={v:#x}')
    if v==0:
      self.data_zero_at=self.now64()
      return
    t=(v>>24)&255; op=v&255
    if t!=((~((v>>16)&255))&255) or ((v>>8)&255)!=(~op&255):
      self.reply=(t<<24)|(op<<16)|0x00fe;return
    self.tag=t
    if op==127: val=self.upper
    elif 64<=op<=70:
      if op==64 and self.acked and self.job==0:
        self.job=1;self.acked=False;self.desc={}
      self.desc[op]=0xacce0000|op;val=self.desc[op]
    elif op==81:
      self.started=True;self.acked=False;self.pl_irq=False;self.pending&=~SPI
      self.commit64=self.now64();self.irq_target64=None
      # Independent fixed live02 golden payload becomes the modeled PL result.
      name='ffn3_c' if self.job==0 else 'out_c';gold=(OBS/f'final-{name}.bin').read_bytes(); base=0x08601000 if self.job==0 else 0x08a01000
      self.c.mem_write(base,gold[4096:-4096])
      if (self.fault in ('wrong-output','wrong-ffn3') and self.job==0) or (self.fault=='wrong-out' and self.job==1):
        b=bytearray(self.c.mem_read(base,24576));b[0]^=1;self.c.mem_write(base,bytes(b))
      if self.fault=='high-half-output' and self.job==0:
        b=bytearray(self.c.mem_read(base,24576));b[2]^=1;self.c.mem_write(base,bytes(b))
      if self.fault=='light-sample-hit' and self.mode==1 and self.job==0:
        b=bytearray(self.c.mem_read(base,24576));b[0]^=1;self.c.mem_write(base,bytes(b))
      if self.fault=='light-blind-spot' and self.mode==1 and self.job==0:
        b=bytearray(self.c.mem_read(base,24576));b[4]^=1;self.c.mem_write(base,bytes(b))
      if self.fault=='fast-bad-output' and self.mode==2 and self.job==0:
        b=bytearray(self.c.mem_read(base,24576));b[4]^=1;self.c.mem_write(base,bytes(b))
      if self.fault=='fast-bad-out' and self.mode==2 and self.job==1:
        b=bytearray(self.c.mem_read(base,24576));b[4]^=1;self.c.mem_write(base,bytes(b))
      val=0xacce0000|op
    elif op==82:
      if self.fault=='ack-stuck':
        self.started=True;self.acked=False;self.pl_irq=True
      else:
        self.started=False;self.acked=True;self.pl_irq=False
      self.job=0 if self.job==0 else 1;val=0xacce0000|op
    else:val=self.pl_value(op)
    if op!=127:
      self.upper=(val>>16)&0xffff
      self.audit_expected.append((op,val&0xffffffff))
    low=val&0xffff
    self.reply=(t<<24)|(op<<16)|low
    if self.fault=='late-reply' and not self.late_reply_injected:
      self.pending_reply=self.reply;self.pending_reply_reads=0;self.late_reply_injected=True
      self.reply=(t-1 & 255)<<24
    elif self.fault=='bad-tag' and not self.late_reply_injected:
      self.reply=((t+1)&255)<<24 | (op<<16) | low
      self.late_reply_injected=True
    self.log.append({'event':'gpio_reply','job':self.job,'op':op,'tag':t,'value':hex(val&0xffffffff)})
 def before_read(self,addr,size):
    if addr in (0xf8f00200,0xf8f00204,0xf8f00208):return self.gt_read(addr)
    if addr in GICD_READS or addr in GICC_READS:return self.gread(addr,size)
    if 0xe000a000<=addr<0xe000b000:return self.gpio_read(addr,size)
    if addr in self.mm:return self.mm[addr]
    raise RuntimeError(f'unmapped MMIO read {addr:#x}/{size}')
 def write(self,addr,size,v):
    if addr==0xf8f00208:
      self.gt_ctl=v;return
    if addr in (0xf8f00200,0xf8f00204):raise RuntimeError(f'forbidden GT write {addr:#x}={v:#x}')
    if addr in GICD_WRITES or addr in GICC_WRITES:self.gwrite(addr,size,v);return
    if addr in (0xf8f00200,0xf8f00204):raise RuntimeError(f'forbidden GT write {addr:#x}={v:#x}')
    if 0xe000a000<=addr<0xe000b000:self.gpio_write(addr,size,v);return
    raise RuntimeError(f'unexpected MMIO write {addr:#x}/{size}={v:#x}')
 def deliverable(self):
    return bool(self.pl_irq and self.pending&SPI and self.enable&SPI and not self.group&SPI and self.dist&1 and self.cpuif&1 and ((self.priority_word>>24)&255)<self.pmr and self.fault!='irq-undelivered')

def read_u(c,a,n):return int.from_bytes(c.mem_read(a,n),'little')
def buffer_spans():
    return [(base-4096,base+n+4096) for _,_,_,n,base in SPECS]
def buffer_job_for_addr(addr):
    for _,job,_,n,base in SPECS:
      if base-4096<=addr<base+n+4096:return job
    raise ValueError(f'not a DDR result/guard address: {addr:#x}')
def expected_scan_addresses(job):
    result=[]
    for name,j,off,n,base in SPECS:
      if j!=job:continue
      result.extend(range(base-4096,base,4))
      result.extend(range(base,base+n,4))
      result.extend(range(base+n,base+n+4096,4))
    return result

def expected_job_ops():
    return ([32,0,1,2,3,5,6,18,19,24,47,33]
        +list(range(64,71))+list(range(7,14))+[5,6,18,19,24,47,33,35,81]
        +[33,5,6,24,47]+list(range(14,24))+list(range(37,47))
        +[5,6,24,33,47,82,5,6,18,19,24,47,33])
def expected_stream():
    pre=[34,34,32,33,32,0,1,2,3,5,6,18,19,24,47,36,36,35,36,36,35,36,36,35,36]
    tail=[33,5,6,18,19,24,47]
    return pre+expected_job_ops()+expected_job_ops()+tail

def expected_mode_job_ops(mode):
    if mode==0:return expected_job_ops()
    if mode==1:
      return ([32,0,1,2,3,5,6,18,19,24,47,33]
        +list(range(64,71))+list(range(7,14))+[5,6,18,19,24,47,33,35,81]
        +[33,5,6,24,47]+list(range(14,20))+[21]+list(range(37,41))
        +[5,6,24,33,47,82,5,6,18,19,24,47,33])
    if mode==2:
      return ([32,0,1,2,3,47,33]+list(range(64,71))+list(range(7,14))
        +[5,6,18,19,24,47,33,35,81]+[33,5,6,24,47]
        +list(range(16,20))+[37,33,47,82,5,6,18,19,24,47,33])
    raise ValueError(f'unsupported mode {mode}')

def expected_mode_stream(mode):
    pre=[34,34,32,33,32,0,1,2,3,5,6,18,19,24,47,36,36,35,36,36,35,36,36,35,36]
    tail=[33,5,6,18,19,24,47]
    ops=expected_mode_job_ops(mode)
    return pre+ops+ops+tail

def expected_sample_addresses(job):
    out=[]
    for name,j,off,n,base in SPECS:
      if j!=job:continue
      words=n//4
      out.extend(base+4*((i*(words-1))//31) for i in range(32))
      out.extend((base-4096,base-4,base+n,base+n+4092))
    return out

def verify_modes_result(m,c,syms,report,fault,mode,gap_counters):
    if fault in ('bad-mode-value','bad-mode-magic','bad-mode-complement'):
      assert report[0]==0x35514749 and report[1]==4 and report[5]==0x804,(report[0],report[1],report[5])
      assert report[6]==0 and report[7]==0
      assert not [x for x in m.log if x['event']=='write' and (int(x['addr'],16)==0xe000a048 or int(x['addr'],16) in GICD_WRITES|GICC_WRITES)]
      assert not m.audit_expected and not any(m.ddr_guest_writes)
      return {'invalid_prefill_rejected':True,'state':report[1],'rc':report[5],'protocol_frames':0,'logical_ops':0,'no_gic_emio_or_ddr':True}
    assert report[0]==0x35514749,hex(report[0])
    writes=[int(x['value'],16) for x in m.log if x['event']=='write' and int(x['addr'],16)==0xe000a048 and int(x['value'],16)!=0]
    frames=[];tag=0
    for value in writes:
      t=(value>>24)&255; inv_t=(value>>16)&255; inv_op=(value>>8)&255;op=value&255
      assert t!=0 and inv_t==(~t&255) and inv_op==(~op&255),(hex(value),t,inv_t,inv_op,op)
      assert t==(1 if tag==255 else tag+1),(hex(value),tag)
      tag=t;frames.append((t,op,value))
    dangling=None
    if len(frames)&1:
      assert fault!='normal','success ended on a partial frame'
      dangling=frames[-1][1];assert dangling!=127;frames=frames[:-1]
    logical=[]
    for i in range(0,len(frames),2):
      assert frames[i+1][1]==127,(i,frames[i:i+2])
      logical.append(frames[i][1])
    starts=[i for i,x in enumerate(logical) if x==81];acks=[i for i,x in enumerate(logical) if x==82]
    nops={0:73,1:64,2:50}[mode]
    if fault=='normal':
      assert report[1]==2 and report[5]==0 and report[6]==0
      assert len(starts)==2 and len(acks)==2 and starts[1]-starts[0]==nops
      assert logical==expected_mode_stream(mode),(mode,len(logical),len(expected_mode_stream(mode)))
      assert [len(x) for x in m.ddr_guest_writes]==[6144,6144]
      assert m.poison_blocks==[1,1],m.poison_blocks
      audit=struct.unpack('<2048I',c.mem_read(syms['audit'],8192));count=report[30]
      observed=list(zip(audit[:2*count:2],audit[1:2*count:2]))
      assert observed==m.audit_expected,(len(observed),len(m.audit_expected),next(((i,a,b) for i,(a,b) in enumerate(zip(observed,m.audit_expected)) if a!=b),None))
      assert report[31]==syms['audit'] and len(observed)==len(m.audit_expected)
      assert report[64]==0x35514749 and report[80]==0 and report[81]!=0
      assert report[68]==report[85]==2,(report[68],report[85])
      assert report[92:95]==(1,0,0)
      assert m.irq_entries==2 and sum(x['event']=='read' and int(x['addr'],16)==GICC+0xc for x in m.log)==2
      eoi=[int(x['value'],16) for x in m.log if x['event']=='write' and int(x['addr'],16)==GICC+0x10]
      assert eoi==[63,63]
      assert report[416:419]==(1,1,1) and report[426]==0 and report[425]==2
      assert report[458:461]==(0x47415031,700,350000)
      assert report[461]>=350000 and report[462]==4*nops and report[463]==report[424]-4*nops
      assert report[423]==min(report[232],report[360],report[461])
      assert report[424]==2*report[30]-4
      assert report[451:454]==((0,3,0) if mode==0 else (3,3,1))
      if mode==0:assert report[454:458]==(0,0,0,0)
      else:
        assert all(report[i]!=0 for i in range(454,458))
        assert (report[455]-report[454])&0xffffffff>0
        assert (report[457]-report[456])&0xffffffff>0
      expected_ops={0:73,1:64,2:50}[mode];expected_frames=2*expected_ops
      for j in range(2):
        r=report[160+128*j:160+128*(j+1)]
        assert r[58]==expected_ops and r[59]==expected_frames and r[66]==0x42415433 and r[71]==mode,(mode,j,r[58:72])
        assert r[1]==1 and r[2]==(6144 if mode==0 else 0) and r[43]==(6144 if mode==0 else 0)
        assert r[12]==(6144 if mode==0 else (32 if mode==1 else 0))
        assert r[64]>0
        assert r[72]>=700 and r[73]==700
        if mode==0:
          k=640 if j==0 else 2432;total=(224*k+49152)//4
          assert r[60]==r[61]==r[69]==r[70]==total
          assert r[62]==len(m.scan_overlap_reads.get((j,0),[]))
          assert r[63]==len(m.scan_overlap_reads.get((j,1),[]))
          assert len(m.scan_reads.get((j,0),[]))==len(m.scan_reads.get((j,1),[]))==total
          expected=expected_scan_addresses(j)
          assert m.scan_reads.get((j,0),[])==expected and m.scan_reads.get((j,1),[])==expected
        elif mode==1:
          assert (r[60],r[61],r[69],r[70])==(108,108,108,108)
          assert r[62]==r[63]==r[65]==0 and not m.scan_reads
          for poison in (1,0):
            seq=m.sample_reads.get((j,poison),[])
            assert [a for a,v in seq]==expected_sample_addresses(j),(j,poison,len(seq),len(expected_sample_addresses(j)))
            assert len(seq)==108
            for addr,value in seq:
              assert value==sample_expected_word(c,addr,j,poison),(j,poison,hex(addr),hex(value),hex(sample_expected_word(c,addr,j,poison)))
        else:
          assert (r[60],r[61],r[62],r[63],r[65],r[69],r[70])==(0,0,0,0,0,0,0)
          assert not m.scan_reads and not m.sample_reads
      calibration=[x for x in m.frame_gaps if x['calibration']]
      timed=[x for x in m.frame_gaps if not x['calibration']]
      job_gaps=[x for x in timed if x['job_active']]
      nonjob_gaps=[x for x in timed if not x['job_active']]
      # The fixed calibration path is the four w3_gap calls; frame_gap timing is counted separately.
      assert m.gap_skips==4 and len(m.gap_pcs)==4
      assert len(calibration)==4
      assert len(timed)==report[424] and len(job_gaps)==4*nops and len(nonjob_gaps)==report[424]-4*nops
      assert all(x['elapsed_gt']>=700 for x in job_gaps)
      assert all(x['elapsed_gt']>=350000 for x in nonjob_gaps)
      assert report[462]==len(job_gaps) and report[463]==len(nonjob_gaps)
      for j in range(2):
        updates=m.job_gap_accum[j]
        assert updates and updates[0]==0
        prev=0;deltas=[]
        for value in updates[1:]:deltas.append((value-prev)&0xffffffff);prev=value
        r=report[160+128*j:288+128*j]
        assert len(deltas)==2*nops and sum(deltas)==r[64]
        assert min(deltas)==r[72] and min(deltas)>=700
        assert m.job_gap_min_writes[j][0]==0
        assert min(x for x in m.job_gap_min_writes[j] if x)>0 and min(x for x in m.job_gap_min_writes[j] if x)==r[72]
      allmins=[x for x in m.gap_report_writes.get(423,[]) if x]
      nonjobmins=[x for x in m.gap_report_writes.get(461,[]) if x]
      assert allmins and min(allmins)==report[423]
      assert nonjobmins and min(nonjobmins)==report[461]
      assert report[423]==min(report[232],report[360],report[461])
      assert m.gap_report_writes[424][-1]==report[424]
      assert m.gap_report_writes[462][-1]==report[462] and m.gap_report_writes[463][-1]==report[463]
      assert len(m.irq_events)==2 and len(m.eoir)==2
      assert all(e['actual_gt']>=e['target_gt'] and e['pl_cycles']==m.pl_cycles[e['job']] for e in m.irq_events)
      irq_sites=[int(e['interrupted_pc'],16) for e in m.log if e['event']=='exception_inject']
      if m.irq_schedule=='start':assert len(irq_sites)==2 and all(pc in gap_counters for pc in irq_sites)
      else:assert len(irq_sites)==2 and irq_sites==[syms['g_wait'],syms['g_wait']]
      for name,j,off,n,base in SPECS:
        golden=(OBS/f'final-{name}.bin').read_bytes()
        assert bytes(c.mem_read(base-4096,len(golden)))==golden, f'final pair golden mismatch: {name}'
      return {'protocol_frames':len(frames),'logical_ops':len(logical),'start_count':len(starts),'ack_count':len(acks),'audit_records':len(observed),'mode':mode,'irq_timing':m.irq_schedule,'scan_words':{f'job{j}_pass{p}':len(m.scan_reads.get((j,p),[])) for j in range(2) for p in range(2)},'scan_overlap_words':{f'job{j}_pass{p}':len(m.scan_overlap_reads.get((j,p),[])) for j in range(2) for p in range(2)},'sample_words':{f'job{j}_poison{p}':len(m.sample_reads.get((j,p),[])) for j in range(2) for p in (1,0)},'poison_words':[len(x) for x in m.ddr_guest_writes], 'calibration_gap_count':len(calibration),'job_gap_count':len(job_gaps),'nonjob_gap_count':len(nonjob_gaps)}
    assert report[1]==4 and report[5]!=0 and report[6]!=0,(report[1],report[5],report[6])
    assert starts==starts[:2] and len(starts)<=2 and len(acks)<=len(starts)
    stream=logical+([dangling] if dangling is not None else [])
    assert stream==expected_mode_stream(mode)[:len(stream)],(fault,mode,stream[-12:])
    if fault=='light-blind-spot':assert mode==1 and starts==[starts[0]] and len(starts)==1 and len(acks)==1
    if fault=='fast-bad-output':assert mode==2 and len(starts)==1 and len(acks)==1
    if fault=='fast-bad-out':assert mode==2 and len(starts)==2 and len(acks)==2
    if fault=='light-sample-hit':assert mode==1 and len(starts)==1 and len(acks)==0
    if fault=='mode-exit-tamper':assert len(starts)==2 and len(acks)==2
    return {'protocol_frames':len(frames),'logical_ops':len(logical),'start_count':len(starts),'ack_count':len(acks),'mode':mode,'dangling_frame':dangling}

def sample_expected_word(c,addr,job,poison):
    for name,j,off,n,base in SPECS:
      if j!=job:continue
      if base-4096<=addr<base+n+4096:
        golden=(OBS/f'final-{name}.bin').read_bytes()
        value=int.from_bytes(golden[addr-(base-4096):addr-(base-4096)+4],'little')
        if name.endswith('_c') and poison and base<=addr<base+n:value=(~value)&0xffffffff
        return value
    raise ValueError(f'address outside mode sample windows: {addr:#x}')

def run_one(fault='normal',mode=0,irq_timing='wait',max_insn=100_000_000,outdir=None):
    raw=ELF.read_bytes(); elfhash=sha(raw); entry,loads=parse_elf(raw)
    nm=(HERE.parent/'Image'/'irq.nm').read_text(encoding='ascii')
    syms={m.group(2):int(m.group(1),16) for line in nm.splitlines() if (m:=__import__('re').match(r'^([0-9a-f]{8}) [A-Za-z] (\S+)$',line))}
    gap=syms['w3_gap'];stop=syms['w3_stopped']; irqvec=0x09400018; irqhandler=syms['irq_entry']; wait=syms['g_wait']; precommit=syms['g_precommit']
    scan_addr=next(v for k,v in syms.items() if k.startswith('scan_chunk'))
    frame_gap_addr=syms['frame_gap'];scan_finish_addr=syms['scan_finish']
    dis=(HERE.parent/'Image'/'irq.dis').read_text(encoding='ascii')
    gap_body=dis.split('<frame_gap>:',1)[1].split('\n\n',1)[0]
    gap_counters={int(x,16) for x in __import__('re').findall(r'^\s*([0-9a-f]+):.*\bldr\s+.*#512\]',gap_body,__import__('re').M)}
    if not gap_counters:raise ValueError('no GT counter reads found in frame_gap disassembly')
    frame_gap_returns=[]
    for line in dis.splitlines():
      match=__import__('re').match(r'^\s*([0-9a-f]+):\s+[0-9a-f]+\s+bl\s+[0-9a-f]+\s+<frame_gap>',line)
      if match:frame_gap_returns.append(int(match.group(1),16)+4)
    if len(frame_gap_returns)!=2:raise ValueError(f'expected two frame_gap callsites, got {frame_gap_returns}')
    scan_calls=[];scan_finish_return=None
    for line in dis.splitlines():
      match=__import__('re').match(r'^\s*([0-9a-f]+):\s+[0-9a-f]+\s+bl\s+[0-9a-f]+\s+<scan_chunk',line)
      if match and frame_gap_addr<=int(match.group(1),16)<scan_finish_addr:scan_calls.append(int(match.group(1),16)+4)
      if match and scan_finish_addr<=int(match.group(1),16)<syms['reg32']:scan_finish_return=int(match.group(1),16)+4
    if len(scan_calls)!=1:raise ValueError(f'expected one frame_gap scan callsite, got {scan_calls}')
    scan_return=scan_calls[0]
    if scan_finish_return is None:raise ValueError('missing synchronous scan_finish chunk callsite')
    m_scan_finish_return=scan_finish_return
    sample_addr=syms['sample_check'];job_addr=syms['job']
    sample_returns=[]
    for line in dis.splitlines():
      match=__import__('re').match(r'^\s*([0-9a-f]+):\s+[0-9a-f]+\s+bl\s+[0-9a-f]+\s+<sample_check>',line)
      if match and job_addr<=int(match.group(1),16)<syms['w3_ps_main']:sample_returns.append(int(match.group(1),16)+4)
    if len(sample_returns)!=2:raise ValueError(f'expected two LIGHT sample callsites in job(), got {sample_returns}')
    # run() is inlined in this build. Tamper after its last guest mode_guard and
    # immediately before w3_ps_main reloads the supplied mode for exit checking.
    exit_check_pc=0x09402844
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
    host_magic=0x4d4f4445 ^ (1 if fault=='bad-mode-magic' else 0)
    host_mode=3 if fault=='bad-mode-value' else mode
    host_comp=(~host_mode)&0xffffffff
    if fault=='bad-mode-complement':host_comp^=1
    c.mem_write(REPORT+448*4,struct.pack('<III',host_magic,host_mode&0xffffffff,host_comp))
    if fault=='bad-guard':
      guard_addr=SPECS[0][4]-4
      c.mem_write(guard_addr,bytes([c.mem_read(guard_addr,1)[0]^1])+c.mem_read(guard_addr+1,3))
    # Cold CPU/GIC state captured by live02: secure SYS, ARM, low vectors, MMU/caches off; GIC controls/PMR zero.
    c.reg_write(UC_ARM_REG_CPSR,0x600001df);c.cpr_write(15,0,12,0,0,1,False,0x09400000);c.cpr_write(15,0,1,0,0,1,False,0x08c50078)
    c.reg_write(UC_ARM_REG_PC,entry)
    m=Model(c,fault,mode,irq_timing)
    # Apply requested pre-existing/error conditions, not by altering guest code.
    if fault=='bad-id':m.regs[2]^=1
    if fault=='dirty-active':m.active=SPI
    if fault=='dirty-enabled':m.enable=SPI
    if fault=='dirty-pending':m.pending=SPI
    if fault=='wrong-icfgr':m.icfgr=0xc0000000
    if fault in ('iar-invalid','bad-iar'):m.iar=62
    if fault=='gt-not-enabled':m.gt_ctl=0
    if fault=='wrong-ffn3':pass
    if fault=='wrong-out':pass
    if fault=='ack-stuck':pass
    instr=0; start=time.perf_counter(); pending_exception=None; vector_exec=[]; handler_exec=[]; terminal_safe=False
    def memread(ucpu,access,addr,size,value,user):
      if m.sample_active and size==4 and any(lo<=addr<hi for lo,hi in buffer_spans()):
        m.sample_addrs.append((addr,read_u(ucpu,addr,4)))
        return
      if m.scan_chunk_active and size==4 and any(lo<=addr<hi for lo,hi in buffer_spans()):
        if m.scan_chunk_job is None:m.scan_chunk_job=buffer_job_for_addr(addr)
        m.scan_chunk_addrs.append(addr)
        return
      if not (addr in GICD_READS or addr in GICC_READS or 0xe000a000<=addr<0xe000b000 or 0xf8000000<=addr<0xf8100000 or 0xf8f00000<=addr<0xf8f10000):return
      v=m.before_read(addr,size)
      ucpu.mem_write(addr,int(v).to_bytes(size,'little'))
      if addr!=0xf8f00200:m.note('read',addr,size,v)
    def memwrite(ucpu,access,addr,size,value,user):
      if REPORT<=addr<REPORT+2048:
        word=(addr-REPORT)//4
        for j in range(2):
          base=160+128*j
          if word==base+64:m.job_gap_accum[j].append(value&0xffffffff)
          elif word==base+72:m.job_gap_min_writes[j].append(value&0xffffffff)
          elif word==base+65:m.scan_r65[j].append(value&0xffffffff)
        if word in (423,424,461,462,463):m.gap_report_writes.setdefault(word,[]).append(value&0xffffffff)
        return
      if 0x08400000<=addr<0x08c00000:
        target=next(((j,b) for j,b in ((0,0x08601000),(1,0x08a01000)) if b<=addr<b+24576),None)
        if target is None:raise RuntimeError(f'guest wrote non-C DDR buffer/guard {addr:#x}/{size}')
        j,expected_base=target
        if len(m.ddr_guest_writes[j])==6144:raise RuntimeError(f'extra poison pass for job {j}')
        expected_addr=expected_base+4*len(m.ddr_guest_writes[j])
        if m.started or size!=4 or addr!=expected_addr:
          raise RuntimeError(f'unexpected guest DDR write {addr:#x}/{size}={value:#x}; job={j}, started={m.started}')
        ref_addr=(0x08025710 if j==0 else 0x080b0710)+4*len(m.ddr_guest_writes[j])
        expected=(~read_u(ucpu,ref_addr,4))&0xffffffff
        if value!=expected:raise RuntimeError(f'poison value mismatch at {addr:#x}: {value:#x}!={expected:#x}')
        m.ddr_guest_writes[j].append((addr,size,value))
        if len(m.ddr_guest_writes[j])==6144:
          m.poison_blocks[j]+=1;m.log.append({'event':'poison_complete','job':j,'words':6144,'last':hex(addr)})
        return
      if 0x08000000<=addr<0x09500000:return
      if not (addr in GICD_WRITES or addr in GICC_WRITES or addr==0xf8f00208 or addr==0xe000a048):
        raise RuntimeError(f'unexpected MMIO write {addr:#x}/{size}={value:#x}')
      m.write(addr,size,value);m.note('write',addr,size,value)
    c.hook_add(uc.UC_HOOK_MEM_READ,memread)
    c.hook_add(uc.UC_HOOK_MEM_WRITE,memwrite)
    def frame_gap_entry(ucpu,addr,size,user):
      if addr==frame_gap_addr:
        m.frame_gap_start=m.now64();m.frame_gap_job=read_u(ucpu,syms['job_active'],4)
        m.frame_gap_calibration=(m.gap_skips<4);m.frame_gap_calls+=1
    def frame_gap_exit(ucpu,addr,size,user):
      if addr in frame_gap_returns and m.frame_gap_start is not None:
        end=m.now64();m.frame_gaps.append({'job_active':m.frame_gap_job,'calibration':m.frame_gap_calibration,
          'start_gt':m.frame_gap_start,'end_gt':end,'elapsed_gt':end-m.frame_gap_start})
        m.frame_gap_start=None
    def gap_hook(ucpu,addr,size,user):
      nonlocal instr
      if addr==gap:
        instr+=1; ucpu.reg_write(UC_ARM_REG_R0,0);ucpu.reg_write(UC_ARM_REG_PC,ucpu.reg_read(UC_ARM_REG_LR));m.gap_skips+=1;m.gap_pcs.append(hex(addr))
        if m.fault not in ('gt-stopped','gt-not-enabled'): m.advance(10_000_000,3_000_000)
        m.log.append({'event':'w3_gap_skip','gt':m.gt,'gt_hi':m.gt_hi,'pl':m.pl_count});ucpu.emu_stop();return
    def scan_entry(ucpu,addr,size,user):
      lr=ucpu.reg_read(UC_ARM_REG_LR)
      if lr in (scan_return,m_scan_finish_return):
        if m.scan_chunk_active:raise RuntimeError('nested overlap scan chunk')
        m.scan_chunk_active=True;m.scan_chunk_addrs=[];m.scan_chunk_job=None;m.scan_chunk_phase=1 if m.started else 0
        m.scan_chunk_source='gap' if lr==scan_return else 'scan_finish'
    def scan_exit(ucpu,addr,size,user):
      if m.scan_chunk_active:
        key=(m.scan_chunk_job,m.scan_chunk_phase);seq=m.scan_chunk_addrs
        m.scan_reads.setdefault(key,[]).extend(seq)
        if m.scan_chunk_source=='gap':m.scan_overlap_reads.setdefault(key,[]).extend(seq)
        digest=hashlib.sha256(b''.join(struct.pack('<I',x) for x in seq)).hexdigest()
        m.scan_chunks.append((key,seq))
        m.log.append({'event':'scan_chunk','source':m.scan_chunk_source,'job':key[0],'pass':key[1],'words':len(seq),'first':hex(seq[0]) if seq else None,'last':hex(seq[-1]) if seq else None,'address_sha256':digest})
        m.scan_chunk_active=False;m.scan_chunk_addrs=[];m.scan_chunk_source=''
    def sample_entry(ucpu,addr,size,user):
      if addr==sample_addr:
        if m.sample_active:raise RuntimeError('nested sample_check')
        m.sample_active=True;m.sample_addrs=[];m.sample_job=ucpu.reg_read(UC_ARM_REG_R0);m.sample_poison=ucpu.reg_read(UC_ARM_REG_R1)
    def sample_exit(ucpu,addr,size,user):
      if m.sample_active:
        key=(m.sample_job,m.sample_poison);seq=m.sample_addrs
        m.sample_reads[key]=list(seq)
        m.log.append({'event':'sample_pass','job':key[0],'poison':key[1],'words':len(seq),'first':hex(seq[0][0]) if seq else None,'last':hex(seq[-1][0]) if seq else None})
        m.sample_active=False;m.sample_addrs=[]
    def mode_guard_hook(ucpu,addr,size,user):
      m.mode_guard_calls+=1
    def exit_prefill_tamper(ucpu,addr,size,user):
      if fault=='mode-exit-tamper' and not getattr(m,'exit_tampered',False):
        current=read_u(ucpu,REPORT+449*4,4)
        ucpu.mem_write(REPORT+449*4,struct.pack('<I',current^1))
        m.exit_tampered=True;m.log.append({'event':'mode_exit_tamper','old':current,'new':current^1,'pc':hex(addr)})
    def irq_point(ucpu,addr,size,user):
      nonlocal pending_exception,instr
      instr+=1
      if addr==precommit and m.fault=='irq-early' and not m.pl_irq:
        m.pl_irq=True;m.pending|=SPI;m.log.append({'event':'early_irq_before_start','pc':hex(addr)})
      start_point=(addr in gap_counters and m.irq_schedule=='start' and m.started)
      wait_point=(addr==wait and m.irq_schedule=='wait' and m.started)
      if (start_point or wait_point) and not m.delivered and not m.pl_irq:
        m.schedule_completion()
        m.log.append({'event':'async_gt_advance','point':'frame_gap/start' if start_point else 'g_wait','gt64':m.now64(),'job':m.job})
      if ((start_point or wait_point) and m.deliverable()) and m.delivered<2:
        cpsr=ucpu.reg_read(UC_ARM_REG_CPSR)
        if (cpsr&0x80)==0: pending_exception=(addr,cpsr);ucpu.emu_stop()
    def proof_hook(ucpu,addr,size,user):
      if addr==irqvec:vector_exec.append(addr)
      if addr==irqhandler:handler_exec.append(addr)
    c.hook_add(uc.UC_HOOK_CODE,gap_hook,begin=gap,end=gap)
    c.hook_add(uc.UC_HOOK_CODE,frame_gap_entry,begin=frame_gap_addr,end=frame_gap_addr)
    for ret in frame_gap_returns:c.hook_add(uc.UC_HOOK_CODE,frame_gap_exit,begin=ret,end=ret)
    c.hook_add(uc.UC_HOOK_CODE,scan_entry,begin=scan_addr,end=scan_addr)
    c.hook_add(uc.UC_HOOK_CODE,scan_exit,begin=scan_return,end=scan_return)
    c.hook_add(uc.UC_HOOK_CODE,scan_exit,begin=m_scan_finish_return,end=m_scan_finish_return)
    for ret in sample_returns:c.hook_add(uc.UC_HOOK_CODE,sample_exit,begin=ret,end=ret)
    c.hook_add(uc.UC_HOOK_CODE,sample_entry,begin=sample_addr,end=sample_addr)
    c.hook_add(uc.UC_HOOK_CODE,mode_guard_hook,begin=syms['mode_guard'],end=syms['mode_guard'])
    c.hook_add(uc.UC_HOOK_CODE,exit_prefill_tamper,begin=exit_check_pc,end=exit_check_pc)
    for target in gap_counters:c.hook_add(uc.UC_HOOK_CODE,irq_point,begin=target,end=target)
    c.hook_add(uc.UC_HOOK_CODE,irq_point,begin=wait,end=wait)
    c.hook_add(uc.UC_HOOK_CODE,irq_point,begin=precommit,end=precommit)
    c.hook_add(uc.UC_HOOK_CODE,proof_hook,begin=irqvec,end=irqvec)
    c.hook_add(uc.UC_HOOK_CODE,proof_hook,begin=irqhandler,end=irqhandler)
    try:
      while c.reg_read(UC_ARM_REG_PC)!=stop and instr<max_insn:
        pc=c.reg_read(UC_ARM_REG_PC)
        c.emu_start(pc,stop,count=max_insn-instr)
        if pending_exception is not None:
          addr,old=pending_exception;pending_exception=None
          new=(old&0xf0000040)|(old&0x03000000)|0x192
          c.reg_write(UC_ARM_REG_CPSR,new);c.reg_write(UC_ARM_REG_SPSR,old);c.reg_write(UC_ARM_REG_LR,addr+4);c.reg_write(UC_ARM_REG_PC,irqvec)
          m.delivered+=1;m.irq_entries+=1
          m.log.append({'event':'exception_inject','interrupted_pc':hex(addr),'old_cpsr':hex(old),'new_cpsr':hex(new),'vector':hex(irqvec),'lr_irq':hex(addr+4)})
        else: instr+=1
      terminal=c.reg_read(UC_ARM_REG_PC)==stop;terminal_safe=terminal
      if not terminal:raise TimeoutError(f'guest instruction limit, pc={c.reg_read(UC_ARM_REG_PC):#x}, instructions={instr}')
    except Exception as e:
      terminal=False; fault_error=f'{type(e).__name__}: {e}; pc={c.reg_read(UC_ARM_REG_PC):#x}, cpsr={c.reg_read(UC_ARM_REG_CPSR):#x}'
    else:fault_error=None
    report=struct.unpack('<512I',c.mem_read(REPORT,2048)); rc=report[5]; stage=report[6]
    # Independent trace checks are deliberately separate from guest result fields.
    iar_reads=sum(1 for x in m.log if x['event']=='read' and int(x['addr'],16)==GICC+0xc)
    eoi_writes=[x for x in m.log if x['event']=='write' and int(x['addr'],16)==GICC+0x10]
    result={'scenario':fault,'mode':mode,'terminal':terminal,'terminal_safe':terminal_safe,'fault':fault_error,'elf_sha256':elfhash,'report_magic':hex(report[0]),'report_state':report[1],'rc':rc,'first_error_stage':stage,'error_detail':list(report[26:29]),'entry_flags':hex(report[29]),'guest_stage':report[7],'report_gic':list(report[64:96]),'job0':list(report[96:128]),'job1':list(report[128:160]),'guest_instruction_count':instr,'w3_gap_skips':m.gap_skips,'irq_exception_entries':m.irq_entries,'vector_execution_count':len(vector_exec),'handler_execution_count':len(handler_exec),'iar_read_count':iar_reads,'eoir_tokens':[int(x['value'],16) for x in eoi_writes],'elapsed_s':round(time.perf_counter()-start,3),'model_event_count':len(m.log),'gt_low_read_count':m.gt_reads,'model_timing':{'simulation_only':True,'ps_clock_hz':100000000,'gt_clock_hz':333333333,'gt_ticks_per_ps_cycle':'10/3','irq_completion_pl_cycles_by_job':list(m.pl_cycles)} }
    if outdir is not None:
      Path(outdir).mkdir(parents=True,exist_ok=True)
      Path(outdir,'report.bin').write_bytes(c.mem_read(REPORT,2048))
      audit=syms['audit']
      Path(outdir,'audit.bin').write_bytes(c.mem_read(audit,8192))
      Path(outdir,'trace.bin').write_bytes(('\n'.join(json.dumps(x,separators=(',',':')) for x in m.log)+'\n').encode('utf-8'))
      Path(outdir,'run.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    assert terminal and terminal_safe,(fault,'target did not reach terminal-safe stop',result)
    result['independent_checks']=verify_modes_result(m,c,syms,report,fault,mode,gap_counters)
    result['status']='PASS'
    if outdir is not None:
      Path(outdir).mkdir(parents=True,exist_ok=True)
      Path(outdir,'report.bin').write_bytes(c.mem_read(REPORT,2048))
      Path(outdir,'audit.bin').write_bytes(c.mem_read(syms['audit'],8192))
      Path(outdir,'trace.bin').write_bytes(('\n'.join(json.dumps(x,separators=(',',':')) for x in m.log)+'\n').encode('utf-8'))
      Path(outdir,'run.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    return result

def main():
 p=argparse.ArgumentParser();p.add_argument('--scenario',default='normal',choices=['normal','bad-mode-value','bad-mode-magic','bad-mode-complement','bad-id','bad-guard','dirty-active','dirty-enabled','dirty-pending','wrong-icfgr','iar-invalid','bad-iar','irq-undelivered','wrong-output','wrong-ffn3','wrong-out','high-half-output','hp2-error','hp2-badid','ack-stuck','gt-stopped','gt-not-enabled','irq-early','light-sample-hit','light-blind-spot','fast-bad-output','fast-bad-out','mode-exit-tamper']);p.add_argument('--mode',type=int,choices=[0,1,2],default=0);p.add_argument('--irq-timing',choices=['start','wait'],default='wait');p.add_argument('--max-insn',type=int,default=300_000_000);p.add_argument('--out',type=Path,default=HERE/'results')
 a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 try:r=run_one(a.scenario,a.mode,a.irq_timing,a.max_insn,a.out)
 except Exception as e:
  r={'scenario':a.scenario,'status':'FAIL','error':f'{type(e).__name__}: {e}'}
  print(json.dumps(r,indent=2));raise
 path=a.out/f'{a.scenario}.json';path.write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({k:v for k,v in r.items() if k!='trace'},indent=2));print('TRACE',path)
if __name__=='__main__':main()
