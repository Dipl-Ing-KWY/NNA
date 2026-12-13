"""Reproduce the W3D1 simulation in a fresh D: build directory. No hardware commands."""
import argparse
from pathlib import Path
import hashlib, json, os, shutil, subprocess, tempfile, zipfile

src = Path(__file__).resolve().parent
repo = src.parents[4]
evidence = repo / 'reports/P7-003/20261213-w3d-matrix'
if __name__ != '__main__':
    raise SystemExit('Run this file as a script')
args = argparse.ArgumentParser(description=__doc__)
args.add_argument('--route', action='store_true', help='also run offline Vivado implementation')
opts = args.parse_args()
if not __debug__ or repo.drive.upper() != 'D:':
    raise SystemExit('Use D: and enable Python assertions')
manifest = json.loads((evidence/'manifest.json').read_text(encoding='utf-8'))
package = repo / manifest['package'] / 'W3D1-9a061c74.zip'
assert hashlib.sha256(package.read_bytes()).hexdigest() == manifest['sha256'][package.name]
work = Path(tempfile.mkdtemp(prefix='w3d-check-', dir=repo/'build'))
print('W3D_REPLAY_DIR', work, flush=True)
data, rtl = work/'data', work/'r02/rtl'
rtl.mkdir(parents=True)
data.mkdir()
vivado = Path('D:/vivado/2025.2/Vivado/bin')
env = dict(os.environ, TEMP=str(work), TMP=str(work))

def checked(path, key):
    assert hashlib.sha256(path.read_bytes()).hexdigest() == manifest['members'][key], path

def run(cwd, name, cmd, marker=None):
    log = cwd / (name+'.log')
    with log.open('wb') as out:
        p = subprocess.run([str(x) for x in cmd], cwd=cwd, env=env, stdout=out,
                           stderr=subprocess.STDOUT, timeout=3600 if name=='implementation' else 300)
    body = log.read_text(encoding='utf-8', errors='replace')
    if p.returncode or 'Fatal:' in body or 'ERROR:' in body or (marker and marker not in body):
        raise SystemExit(f'{name} failed, see {log}\n{body[-1000:]}')
    print(name, marker or 'OK', flush=True)

with zipfile.ZipFile(package) as z:
    for job in ['ffn3','out']:
        for buf in 'abc':
            key = f'data/{job}_{buf}.hex'
            file = work/key
            file.write_bytes(z.read(key))
            checked(file,key)
for path in (src/'rtl').glob('*'):
    checked(path,'r02/rtl/'+path.name)
    shutil.copyfile(path,rtl/path.name)
for f in ['ps_props.tcl','make_bd3.tcl','reroute.tcl']:
    checked(src/f,f)
    shutil.copyfile(src/f,work/f)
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
deps += [rtl/('w3d_'+name+'.sv') for name in ('hp','ctl','core')]
iv = Path('D:/iverilog/bin')
run(work, 'bridge_compile', [iv/'iverilog.exe','-g2012','-Wall','-s','tb_w3d_hp','-o','hp.vvp',
                             rtl/'w3d_hp.sv',src/'verify/tb_w3d_hp.sv'])
run(work, 'bridge', [iv/'vvp.exe','hp.vvp'], 'PASS W3D independent port-level bridge tests')
for name, tests in [('system02',[('DENY','DENY_PASS'),('BADR','DUAL_DRAIN_PASS reason=82'),
                                 ('','W3D_SYSTEM_PASS late_AW=256')]),
                    ('fault02',[('CROSS','CROSS_PASS reason=82'),('STALL','STALL_PASS reason=92')])]:
    sim = work/name
    sim.mkdir()
    checked(src/name/'tb.sv',name+'/tb.sv')
    run(sim,'compile',[vivado/'xvlog.bat','-sv',*deps,src/name/'tb.sv'])
    run(sim,'elab',[vivado/'xelab.bat','tb','-timescale','1ns/1ps','-s','w3dtb','-mt','3'])
    for test,marker in tests:
        plus = ['-testplusarg',test] if test else []
        run(sim,test.lower() or 'normal',[vivado/'xsim.bat','w3dtb',*plus,'-runall'],marker)
if opts.route:
    run(work,'implementation',[vivado/'vivado.bat','-mode','batch','-notrace','-log','impl02.log',
         '-journal','impl02.jou','-source','reroute.tcl','-tclargs','r02','ip/p04/w3p.xpr'],'W3D_BUILD_COMPLETE')
print('W3D_OFFLINE_REPLAY_OK')
