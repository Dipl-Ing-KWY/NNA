#!/usr/bin/env python3
"""Independent read-only audit of N3 observer/edge and physical artifact receipts.
Writes only a JSON summary under build/n3-verify. It does not execute hardware.
"""
from pathlib import Path
import argparse, hashlib, json, re, zipfile
ROOT=Path(__file__).resolve().parents[2]
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def load(p): return json.loads(Path(p).read_text(encoding='utf-8'))
def need(ok,msg):
    if not ok: raise SystemExit('FAIL: '+msg)
def lines(p): return Path(p).read_text(encoding='utf-8',errors='replace').splitlines()
def check_frames(name):
    d=ROOT/'build/n3-observer'/name; c=load(d/'check.json')
    peer=c["peer"]
    need(c['peer']==c['compiled'],'Bee source pin')
    need({k:sha(d/k) for k in peer}==peer,'Bee local copies')
    f,r=c['frames'],c['reader']
    need((f['success'],f['total'],r['success'],r['total'])==(126,126,38,38),'frame/reader counts')
    need(sha(d/'frames.log')==f['log_sha256'] and sha(d/'reader.log')==r['log_sha256'],'raw log hashes')
    fl=[x.split() for x in lines(d/'frames.log') if x.strip()]
    rl=[x.split() for x in lines(d/'reader.log') if x.strip()]
    need(len(fl)==126 and len(rl)==38 and all(int(x[3])==0 for x in fl+rl),'raw result rows')
    return {'status':'PASS_HOST_FORMAT_ONLY','source_sha256':peer,
            'frames':{'rows':len(fl),'success':126,'log_sha256':f['log_sha256']},
            'reader':{'rows':len(rl),'success':38,'log_sha256':r['log_sha256']},
            'hardware_executed':False,'review_only':False,'disposition':'HOLD'}
def check_edges(name):
    d=ROOT/'build/n3-observer'/name; c=load(d/'check.json')
    need(c['total']==84 and c['peer']=={k:sha(d/k) for k in c['peer']},'edge source pin/count')
    need(c['peer'].get('bee_board.c')==c.get('compiled_c') and c.get('review_only') is False,'edge uses unmodified compiled peer')
    rows=[list(map(int,x.split())) for x in lines(d/'edges.log') if x.strip()]
    need(len(rows)==84 and all(r[4]==2 for r in rows),'edge raw rows/word count')
    ok=sum(r[3]==0 for r in rows); errors=[r for r in rows if r[3]!=0]
    need(ok==c['success'],'edge count vs checker')
    need(ok==84 and not c['failed_job_op_offset_rc'],'final peer accepted normal edge replays')
    tr=c['transitions']; need(len(tr)==14 and all(len(v)==13 for v in tr.values()),'14 transition captures')
    decoded=[]
    for tx,v in tr.items():
        word=int(v[0],16); op=(word>>19)&15; seen=(word>>23)&1
        samples=[int(q,16) for q in v[1:]]
        need(op in (8,9),'captured op must be 8/9')
        need(len(set(samples[-3:]))==1,'edge settles by final phase')
        decoded.append({'tx':int(tx),'op':op,'seen_before_toggle':seen,
                        'first_sample':f'{samples[0]:08x}','distinct_phase_samples':[f'{x:08x}' for x in dict.fromkeys(samples)],
                        'final_sample':f'{samples[-1]:08x}'})
    return {'status':'PASS_REPLAY_ACCOUNTING','rows':84,'success':ok,'failures':len(errors),
            'first_failure':errors[0] if errors else None,'trace_sha256':c['trace'],
            'peer':c['peer'],'review_only':c['review_only'],'transitions':decoded,
            'raw_log_sha256':sha(d/'edges.log'),'disposition':'HOLD'}
def check_normal(name):
    d=ROOT/'build/j2-verify'/name; r=load(d/'result.json'); wire=d/'plane/wire.log'; xs=d/'plane/xsim-console.log'
    need(sha(wire)==r['files']['wire.log'],'normal wire receipt digest')
    need(sha(xs)==r['files']['xsim-console.log'],'normal console receipt digest')
    tx=[]
    for x in lines(wire):
        m=re.fullmatch(r'TX (\d+) (\d+) (\d+) ([0-9a-f]{8}) ([0-9a-f]{8}) ([0-9a-f]{8})',x)
        if m: tx.append(tuple([int(m[1]),int(m[2]),int(m[3]),*(int(m[i],16) for i in (4,5,6))]))
    need(len(tx)==r['requests']==7312,'wire TX count')
    code12=[t for t in tx if t[2]==12]
    edge={}
    for x in lines(xs):
        m=re.fullmatch(r'N3_EDGE tx=(\d+) word=([0-9a-f]{8}) echo=([0-9a-f]{8})',x)
        if m: edge.setdefault(int(m[1]),[int(m[2],16)]).append(int(m[3],16))
    need(len(edge)==14 and all(len(a)==13 for a in edge.values()),'N3_EDGE 14 x 12')
    want={360:([0x002f0000]*4+[0x00310000]*8),
          363:([0x00310000]*4+[0x80300000]+[0xc0310000]*7),
          821:([0xd02f0000]*4+[0xd0330000]*8),
          824:([0xd0330000]*4+[0x50320000,0x40330000]+[0x48330000]*6),
          1969:([0x502f0000]*4+[0x50330000]*8),
          1972:([0x50330000]*4+[0xd0320000,0xc0330000]+[0xc8330000]*6),
          3117:([0xd02f0000]*4+[0xd0330000]*8),
          3120:([0xd0330000]*4+[0x50320000,0x40330000]+[0x48330000]*6),
          4265:([0x502f0000]*4+[0x50330000]*8),
          4268:([0x50330000]*4+[0xd0320000,0xc0330000]+[0xc8330000]*6),
          5413:([0xd02f0000]*4+[0xd0330000]*8),
          5416:([0xd0330000]*4+[0x50320000,0x40330000]+[0x48330000]*6),
          6561:([0x502f0000]*4+[0x50330000]*8),
          6564:([0x50330000]*4+[0xd0320000,0xc0330000]+[0xc8330000]*6)}
    got={k:v[1:] for k,v in edge.items()}
    need(got==want,'per-cycle edge data vs independently specified normal phases')
    direct=[t for t in code12 if t[0] not in {360,363,821,824,1969,1972,3117,3120,4265,4268,5413,5416,6561,6564}]
    need(len(code12)==4085,'TX code12 total')
    return {'status':'PASS_N3_NORMAL_XSIM_EDGE_ONLY','requests':len(tx),'gpio_reads_code12':len(code12),
            'n3_edge_groups':len(edge),'samples_per_group':12,'transition_sequences':{str(k):[f'{x:08x}' for x in dict.fromkeys(v)] for k,v in got.items()},
            'wire_sha256':sha(wire),'console_sha256':sha(xs),'hardware_executed':False,'disposition':'HOLD'}
def check_hardware():
    hpath=ROOT/'reports/J4/20261215-board/hardware.json'; h=load(hpath)
    need(sha(hpath)=='e77ad017bd9c029008dc0d138aa3bb0f68fadc48072927b3b4bc5a3f1033dd55','paired hardware.json pin')
    need(h['candidate_build_id']=='0x4a340301' and h['synthesis_bindings']=={'G0_SYNC_GUARD':"1'b1",'STAGED_W0':'1\'b1','GUARDED_BUILD_ID':'1244922625'},'guard receipt')
    bit=ROOT/h['bitstream']['path']; xsa=ROOT/h['xsa']['path']; p=ROOT/h['physical_build']['path']
    need(sha(bit)==h['bitstream']['sha256'] and bit.stat().st_size==h['bitstream']['bytes'],'final bit receipt')
    need(sha(xsa)==h['xsa']['sha256'] and xsa.stat().st_size==h['xsa']['bytes'],'XSA receipt')
    need(sha(p)==h['physical_build']['sha256'],'physical build receipt')
    phy=load(p)
    need(phy['sha256']['navigator_mai_n3.bit']==sha(bit),'final bit rerun matches export report')
    original=phy['sha256']['original/navigator_mai_n3.bit']
    orig=ROOT/'build/j3/n3b/navigator_mai_n3.bit'
    need(sha(orig)==original and sha(ROOT/'build/j3/n3b/export/navigator_mai_n3.bit')==sha(bit),'original vs resubmitted bit')
    with zipfile.ZipFile(xsa) as z:
        need(z.testzip() is None,'XSA zip integrity')
        names=z.namelist(); need('navigator_mai_n3.bit' in names and 'j3_ps.hwh' in names,'XSA entries')
        embedded=z.read('navigator_mai_n3.bit'); hwh=z.read('j3_ps.hwh')
        need(hashlib.sha256(embedded).hexdigest()==sha(bit),'XSA embedded bit matches final bit')
        need(hashlib.sha256(hwh).hexdigest()==h['hwh_sha256'],'XSA HWH digest')
    log=lines(ROOT/'build/j3/n3b/vivado.log')
    guardtxt='\n'.join(log)
    need("Parameter G0_SYNC_GUARD bound to: 1'b1" in guardtxt and
         "Parameter STAGED_W0 bound to: 1'b1" in guardtxt and
         'Parameter GUARDED_BUILD_ID bound to: 1244922625' in guardtxt,'Vivado elaboration guard binding')
    need("GUARDED_BUILD_ID(32'h4a340301)" in (ROOT/'pl/rtl/integration/mai_n3_plane.sv').read_text(),'RTL candidate ID')
    top=(ROOT/'pl/rtl/integration/navigator_mai_n3.sv').read_text()
    plane=(ROOT/'pl/rtl/integration/mai_n3_plane.sv').read_text()
    obs=(ROOT/'pl/rtl/integration/mai_n3_observer.sv').read_text()
    hwhtext=hwh.decode('utf-8',errors='strict')
    ports={'hp0_racount':3,'hp0_rcount':8,'hp0_wacount':6,'hp0_wcount':8,
           'hp2_racount':3,'hp2_rcount':8,'hp2_wacount':6,'hp2_wcount':8}
    mapping={}
    for name,bits in ports.items():
        need(re.search(rf'\.({name})\({name}\)',top) is not None,f'top PS-to-wire connection {name}')
        need(re.search(rf'wire \[{bits-1}:0\][^;]*\b{name}\b',top) is not None,f'top width {name}')
        need(f'NAME="{name}"' in hwhtext,f'HWH external port {name}')
        m=re.search(rf'<PORT DIR="O" LEFT="{bits-1}" NAME="{name}" RIGHT="0"[^>]*SIGNAME="([^"]+)"',hwhtext)
        need(m is not None,f'HWH output/width {name}')
        mapping[name]={'bits':bits,'net':m.group(1)}
    for hp in ('hp0','hp2'):
        need(re.search(rf'wire \[24:0\] {hp}_queues = \{{{hp}_wcount,{hp}_wacount,{hp}_rcount,{hp}_racount\}};',top) is not None,f'{hp} exact concatenation')
    platform=(ROOT/'pl/rtl/integration/mai_n3_platform.sv').read_text()
    need('hp0_queues' in plane and 'hp2_queues' in plane and 'hp0_queues' in platform and 'hp2_queues' in platform and '.hp0_queues(hp0_queues), .hp2_queues(hp2_queues)' in platform and 'hp0_queues' in obs and 'hp2_queues' in obs,'two 25-bit observer buses connected by names')
    ev={}
    for key,v in h['physical_evidence'].items():
        f=ROOT/v['path']; need(sha(f)==v['sha256'] and f.stat().st_size==v['bytes'],f'evidence file {key}')
        ev[key]={'sha256':v['sha256'],'bytes':v['bytes']}
    need(h['stages']['routed']['wns_ns']==0.193 and h['stages']['routed']['whs_ns']==0.036,'routed timing receipt')
    need(h['status']=='HOLD' and not h['deployable'] and not h['authorized'] and not h['board_tested'],'HOLD guard')
    return {'status':'PASS_OFFLINE_PAIR_INTEGRITY_WITH_LIMITS','hardware_manifest_sha256':sha(hpath),
       'bit_sha256':sha(bit),'xsa_sha256':sha(xsa),'embedded_bit_matches':True,
       'original_bit_sha256':sha(orig),'original_vs_final_distinct':sha(orig)!=sha(bit),
       'routed_export_matches_final':True,'build_id':'0x4a340301','guard_bound':True,
       'queue_ports':mapping,'routed_wns_ns':h['stages']['routed']['wns_ns'],'routed_whs_ns':h['stages']['routed']['whs_ns'],
       'resources':h['resources'],'drc_warnings':h['drc_warnings'],'physical_evidence':ev,
       'status':'HOLD','board_tested':False,'deployable':False,
       'limits':['RTL/HWH prove source-level connectivity; no independent post-synthesis netlist pin-trace extraction performed.',
                 'WNS/WHS and PSFCLK0 configuration do not prove physical clock frequency.',
                 'No physical DDR visibility, GP0 bounded response, GIC, Linux cache, HP-reset containment, or board test.']}
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--frames',default='frames04'); ap.add_argument('--edges',default='edge01'); ap.add_argument('--normal',default='n3-normal04'); ap.add_argument('--out',default='build/n3-verify/n3-final-audit.json'); a=ap.parse_args()
    result={'baseline':'6df0d1bd071f91e78c3b97c27b5f0234eefeca17','criteria_sha256':sha(ROOT/'tests/mai_j4_n3/criteria.md'),
       'frames':check_frames(a.frames),'edge_replay':check_edges(a.edges),'normal':check_normal(a.normal),'hardware':check_hardware(),
       'checker_sha256':sha(__file__),'command':f'python tests/mai_j4_n3/independent_n3_final_audit.py --frames {a.frames} --edges {a.edges} --normal {a.normal} --out {a.out}'}
    out=ROOT/a.out; out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps({k:v.get('status') if isinstance(v,dict) else v for k,v in result.items() if k in ('frames','edge_replay','normal','hardware')},indent=2))
    print('report',out,'sha256',sha(out))
if __name__=='__main__': main()
