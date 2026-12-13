"""Run guest request sequences with unmodified r02 control, DMA and matrix RTL."""
from pathlib import Path
import os, json, struct, shutil, subprocess, sys, re, hashlib, tempfile
here = Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from modes import operations, MODES, digest
root = here.parents[2]
repo = Path(sys.argv[1]).resolve() if len(sys.argv)==2 else root
diag = repo / 'tests/dma/board/w3_standalone/diag'
work = Path(tempfile.mkdtemp(prefix='xsim-',dir=here))
print('XSim work',work,flush=True)
data, sim = work/'data', work/'sim'
data.mkdir()
sim.mkdir()
vivado = Path('D:/vivado/2025.2/Vivado/bin')
env = dict(os.environ, TEMP=str(work), TMP=str(work))
manifest = json.loads((repo/'reports/P7-003/20261213-w3d-matrix/manifest.json').read_bytes())
pins = {}
def checked(path,key):
    content=path.read_bytes()
    pins[key]=digest(content)
    assert pins[key]==manifest['members'][key],path
    return content
def run(cwd, name, cmd, timeout=300):
    log = cwd / (name+'.log')
    with log.open('wb') as out:
        p = subprocess.run([str(x) for x in cmd], cwd=cwd, env=env, stdout=out,
                           stderr=subprocess.STDOUT, timeout=timeout)
    body = log.read_text(encoding='utf-8', errors='replace')
    if p.returncode or 'Fatal:' in body or 'ERROR:' in body:
        raise SystemExit(f'{name} failed, see {log}\n{body[-1300:]}')
    print(name,'OK',flush=True)
    return body

core = [
    "integration/navigator_matrix_w0_engine.sv",
    "integration/matrix_w0_mmio.sv",
    "integration/matrix_w0_projection.sv",
    "integration/matrix_w0_projection_input.sv",
    "control/axil_frontend.sv",
    "control/matrix_w0_panel_read.sv",
    "dataflow/matrix_private_c_writer.sv",
    "dataflow/matrix_raw_loader.sv",
    "dataflow/m7_a_panel_cache.sv",
    "compute/compute_engine_top.sv",
    "compute/systolic_array.sv",
    "compute/m8_w4_broadcast_array.sv",
    "integration/matrix_w3_projection_input.sv"
]
deps = [repo/'pl/rtl'/f for f in core]
for f,path in zip(core,deps):
    checked(path,'baseline/pl/rtl/'+f)
for name in ('hp','ctl','core'):
    path=diag/'rtl'/('w3d_'+name+'.sv')
    checked(path,'r02/rtl/'+path.name)
    deps.append(path)
# Reuse the reviewed AXI responders, seeded backpressure and scoreboard.
# Generate a simulation-only driver, never rewrite the checked-in bench.
tb=checked(diag/'system02/tb.sv','system02/tb.sv').decode().replace('\r\n','\n')
prefix=tb[:tb.index('    task automatic ident;')]
load=tb[tb.index('    task automatic job('):tb.index("            ck('h20,")]
load=load.replace('task automatic job(', 'task automatic load_matrix(')
# Introduce staggered invalid codewords on assertion/removal and check
# reply stability. Exercise a 180-cycle minimum low dwell, below the
# nominal 210 cycles (700 GT) of the physical candidate at 100 MHz.
assert prefix.count('request={tag,~tag,~op,op};')==1
assert prefix.count('v=reply[15:0];request=0;repeat(5)@(negedge clk);')==1
prefix=prefix.replace('request={tag,~tag,~op,op};', """request={tag,~tag,16'b0};
            repeat(3) @(negedge clk);
            if(reply[31:24]===tag) $fatal(1,"partial request");
            request={tag,~tag,~op,op};""").replace(
    'v=reply[15:0];request=0;repeat(5)@(negedge clk);',
    """v=reply[15:0]; repeat(3) @(negedge clk);
            if (reply!=={tag,op,v}) $fatal(1,"unstable reply");
            request={16'b0,~op,op}; repeat(2) @(negedge clk);
            request=0; repeat(179) @(negedge clk);
            if (reply!=={tag,op,v}) $fatal(1,"zero transition reissued");""")
(sim/'tb.sv').write_text(prefix+load+'        end\n    endtask\n'+(here/'guest_trace.svh').read_text(),encoding='ascii',newline='\n')
fixtures=root/'build/w3d/live02/observation'
golden=[]
for job,k,za in (('ffn3',640,1),('out',2432,114)):
    payload=[]
    for buf in 'abc':
        name=f'{job}_{buf}'
        b=(fixtures/f'final-{name}.bin').read_bytes()
        for edge,guard in [('pre',b[:4096]),('post',b[-4096:])]:
            assert guard==hashlib.shake_256(('W3D1:'+edge+':'+name).encode()).digest(4096)
        payload.append(b[4096:-4096])
        path=data/f'{name}.hex'
        path.write_text(''.join(f'{v:016x}\n' for v, in struct.iter_unpack('<Q',payload[-1])),encoding='ascii',newline='\n')
        checked(path,'data/'+path.name)
    x,y,z=payload
    assert (len(x),len(y),len(z))==(32*k,k*192,24576)
    # Independent unsigned activation minus Za, signed packed B, row-major INT32.
    signed=memoryview(y).cast('b')
    cols=[signed[(c//16)*k*16+c%16:(c//16+1)*k*16:16] for c in range(192)]
    rows=[[val-za for val in x[row*k:row*k+k]] for row in range(32)]
    vals=[sum(a*b for a,b in zip(row,col,strict=True)) for row in rows for col in cols]
    assert struct.pack('<6144i',*vals)==z
    golden.append(z)
meta=json.loads((here/'image-check.json').read_bytes())
assert digest((here/'Image/irq.elf').read_bytes())==meta['elf_sha256']
run(sim, 'compile', [vivado/'xvlog.bat','-sv',*deps,sim/'tb.sv'])
run(sim, 'elaborate', [vivado/'xelab.bat','tb','-timescale','1ns/1ps','-s','gap_tb','-mt','3'])
output=here/'rtl_results'
output.mkdir(exist_ok=True)
results=[]
for mi,mode in enumerate(MODES):
    prefix=here/'timing'/(mode+'-FF')
    words=struct.unpack('<512I',Path(str(prefix)+'-report.bin').read_bytes())
    raw=Path(str(prefix)+'-trace.bin').read_bytes()
    trace=list(struct.iter_unpack('<II',raw))
    size=words[30]
    assert words[:3]==(0x35514749,2,0) and words[449]==mi and 0<size<=1024
    ops=operations(mi)
    assert all(v==(0,0) for v in trace[size:])
    assert [op for op,_ in trace[:size]][-2*len(ops)-7:-7]==ops*2
    assert all(0<=op<127 for op,_ in trace[:size])
    (sim/'guest.hex').write_text(''.join(f'{op:02x}{v:08x}\n' for op,v in trace[:size]),encoding='ascii',newline='\n')
    (sim/'plan.hex').write_bytes(f'{size:08x}\n{len(ops):08x}\n'.encode())
    body=run(sim,mode,[vivado/'xsim.bat','gap_tb','-runall'])
    # Every third transaction forces W-before-AW. RNG stalls may add more.
    done=re.findall(r'PSGAP_RTL_OK ops=(\d+) total=(\d+) starts=(\d+) late_aw=(\d+)',body)
    assert len(done)==1
    count,total,starts,late=map(int,done[0])
    assert (count,total,starts)==(len(ops),size,2) and 256<=late<=768
    rows=re.findall(r'RTL_MATCH job=(\d+) words=6144 ops=(\d+) cycles=(\d+) hp0=(\d+) hp2=(\d+) write=(\d+)',body)
    assert len(rows)==2
    result=b''.join(struct.pack('<Q',int(l,16)) for l in (sim/'actual.hex').read_text().splitlines())
    assert result==b''.join(golden)
    (output/(mode+'.bin')).write_bytes(result)
    shutil.copyfile(sim/(mode+'.log'),output/(mode+'.log'))
    for i,k in enumerate([640,2432]):
        j,n,cyc,h0,h2,w=map(int,rows[i])
        assert (j,n,h0,h2,w)==(i,len(ops),k*15,k*13,3072)
        results.append(dict(mode=mode,job=('FFN3','OUT')[j],job_ops=n,guest_trace_sha256=digest(raw),
            matched_int32=6144,pair_late_aw=late,rtl_cycles=cyc,hp0_rd_beats=h0,hp2_rd_beats=h2,hp0_wr_beats=w,
            result_sha256=digest(result[24576*i:24576*(i+1)])))
        print('RTL_MATCH',results[-1],flush=True)
for name in ('compile','elaborate'):
    shutil.copyfile(sim/(name+'.log'),output/(name+'.log'))
summary=dict(simulation_only=True,board_test=False,elf_sha256=meta['elf_sha256'],
             sources=pins,bench_sha256=digest((sim/'tb.sv').read_bytes()),results=results)
(output/'summary.json').write_bytes((json.dumps(summary,indent=2)+'\n').encode())
print('OFFLINE_RTL_MATCH',sum(r['matched_int32'] for r in results))
