import argparse, hashlib, pathlib, subprocess, sys
ROOT=pathlib.Path(__file__).resolve().parents[2]
ap=argparse.ArgumentParser();ap.add_argument('--source-root',type=pathlib.Path,default=ROOT);ap.add_argument('--out',type=pathlib.Path,required=True);a=ap.parse_args()
srcroot=a.source_root.resolve(); dut=srcroot/'pl/rtl/control/matrix_w0_panel_read.sv'; tb=ROOT/'tests/mai_j3/tb_w0_prepare.sv'; out=a.out.resolve()
if not dut.is_file(): raise SystemExit(f'FAIL missing DUT: {dut}')
if not tb.is_file(): raise SystemExit(f'FAIL missing testbench: {tb}')
if out.exists(): raise SystemExit(f'FAIL output path already exists: {out}')
checkroot=(ROOT/'build/j3-check').resolve()
if checkroot not in out.parents: raise SystemExit(f'FAIL output must remain under {checkroot}')
out.mkdir(parents=True)
summary=[]
for prep in (0,1):
    d=out/f'prepare_{prep}';d.mkdir()
    image=d/'sim.vvp'
    cc=['D:/iverilog/bin/iverilog.exe','-g2012','-Wall','-s','tb_w0_prepare',f'-Ptb_w0_prepare.PREP={prep}','-o',str(image),str(tb),str(dut)]
    c=subprocess.run(cc,cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    (d/'compile.log').write_text(c.stdout)
    if c.returncode: print(c.stdout);raise SystemExit(f'FAIL compile PREP={prep}')
    rr=subprocess.run(['D:/iverilog/bin/vvp.exe','-n',str(image)],cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    (d/'vvp.log').write_text(rr.stdout)
    print(rr.stdout,end='')
    if rr.returncode or 'PASS PREP=' not in rr.stdout: raise SystemExit(f'FAIL simulation PREP={prep}')
    summary.append({'prepare_size':prep,'compile_rc':c.returncode,'compile_sha256':hashlib.sha256((d/'compile.log').read_bytes()).hexdigest(),'sim_rc':rr.returncode,'log':str(d/'vvp.log'),'log_sha256':hashlib.sha256((d/'vvp.log').read_bytes()).hexdigest()})
(out/'summary.json').write_text(__import__('json').dumps({'source_root':str(srcroot),'dut':str(dut),'dut_sha256':hashlib.sha256(dut.read_bytes()).hexdigest(),'testbench':str(tb),'testbench_sha256':hashlib.sha256(tb.read_bytes()).hexdigest(),'results':summary,'all_pass':len(summary)==2},indent=2)+'\n')
