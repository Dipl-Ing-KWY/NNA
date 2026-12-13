"""Exercise the board replay gates using artificial, internally rehashed ZIPs in RAM."""
import sys
import io
import re
import json
import functools
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import compare as c

def exercise(before,after,after_sha):
    assert c.sha(before.read_bytes())==c.OLD_SHA and c.sha(after.read_bytes())==after_sha
    # The canonical dot product depends only on immutable fixture bytes and the job.
    c.old.independent_dot=functools.lru_cache(maxsize=2)(c.old.independent_dot)
    with ZipFile(before) as f:
        c.validate(f)
        previous=c.old.replay(f)
    with ZipFile(after) as f:
        c.validate(f)
        original=c.warm(f,previous)
        files={name:f.read(name) for name in json.loads(f.read('capture.json'))}
    prefix='build/w3d/psgap/live01/'
    first=prefix+'observation/pair1/'
    def flip(name,offset):
        x=files[first+name]
        return {first+name:x[:offset]+bytes([x[offset]^1])+x[offset+1:]}
    def field(word,value):
        # Keep the text echo and the binary in agreement to exercise the semantics.
        name=first+'irq-report.bin'
        loc=word*4
        data=files[name]
        data=data[:loc]+value.to_bytes(4,'little')+data[loc+4:]
        tag=prefix+'tap.stdout'
        row=(word//16)*16
        line=b'CPU_REPORT %d {'%row+b' '.join(b'%08x'%int.from_bytes(data[i:i+4],'little')
                for i in range(row*4,row*4+64,4))+b'}'
        changed,count=re.subn(rb'(?m)^CPU_REPORT %d [^\r\n]+'%row,line,files[tag],count=1)
        assert count==1 and changed!=files[tag] and data!=files[name]
        return {name:data,tag:changed}
    session=prefix+'tap-session.json'
    link=json.loads(files[session])
    link['prior_session']='f'*32
    changes={
        'broken-warm-continuity':{session:json.dumps(link).encode()},
        'wrong-selector-readback':flip('read-2-0x09440000.bin',449*4),
        'old-program-state-changed':flip('after-psreport.bin',0),
        'wrong-new-code':flip('rx-after.bin',0),
        'guard':flip('after-ffn3_a.bin',16),
        'dot':flip('after-out_c.bin',4096),
        'trace':flip('irq-trace.bin',4),
        'irq-source':field(97,62),
        'short-dwell':field(232,699),
        'wrong-job-limit':field(233,699),
        'short-idle-dwell':field(461,349999),
        'wrong-frame-count':field(462,291),
        'lost-full-tail':field(229,48127),
        'gt-control':field(418,0),
    }
    rejected=[]
    for case,edits in changes.items():
        mem=io.BytesIO()
        variant=files|edits
        with ZipFile(mem,'w') as z:
            for name,b in variant.items():
                z.writestr(name,b)
            z.writestr('capture.json',json.dumps({n:c.sha(b) for n,b in variant.items()}))
        with ZipFile(mem) as z:
            c.validate(z)
            try:
                c.warm(z,previous)
            except AssertionError:
                rejected.append(case)
            else:
                raise RuntimeError('accepted '+case)
    print(json.dumps(dict(source=after_sha,session=original['session'],offline_only=True,
                          unchanged_control='PASS',rejected=rejected),indent=2))

if __name__=='__main__':
    exercise(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3])
