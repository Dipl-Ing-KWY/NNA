"""Replay both physical traces and report per-job rates. No target access."""
from pathlib import Path
import hashlib, json, statistics, subprocess, sys
if not __debug__: raise SystemExit('Run without -O')
src = Path(__file__).resolve().parent
repo = src.parents[5]

def replay(name):
    report = repo / 'reports/P7-003' / ('20261213-w3d-' + name)
    manifest = json.loads((report / 'manifest.json').read_bytes())
    folder = repo / manifest['package']
    archive = folder / (folder.name + '.zip')
    with archive.open('rb') as f:
        assert hashlib.file_digest(f, 'sha256').hexdigest() == manifest['sha256'][archive.name]
    data = subprocess.check_output([sys.executable, '-I', '-B', str(src.parent / name / 'replay.py'), str(archive)])
    result = json.loads(data)
    assert result == json.loads((report / 'verified.json').read_bytes())
    return result

old, new = map(replay, ['pstime', 'psbatch'])
assert old['session'] == '0f4b3c87118f4c86aa4a385a3f14fbc0'
assert old['bit_sha256'] == new['bit_sha256'] and old['pair_count'] == new['pair_count'] == 3
print('job,mode,pair,full_ms,descriptor_to_return_ms,start_to_return_ms,jobs_per_s,pl_cycles,pl_us,frames')
for job in ('ffn3','out'):
    for mode, data, expected in [('pstime', old, 202), ('psbatch', new, 146)]:
        lat = []
        for p in data['pairs']:
            m = p['results'][job]
            assert m['frames'] == expected and m['matches'] == m['poison_readback_words'] == 6144
            assert m['sha256'] == old['pairs'][0]['results'][job]['sha256']
            assert m['irq_count'] == 1 and m['iar'] == m['eoir'] == 63
            t = m['time_us']
            lat.append(t['full'])
            print(','.join(map(str, [job, mode, p['pair'], round(t['full']/1000,6),
                                     round(t['descriptor_to_return']/1000,6), round(t['start_to_return']/1000,6),
                                     round(1e6/t['full'],6),m['pl_start_to_irq_cycles'],round(m['us'],6),m['frames']])))
        metric = new['comparison'][job]['full']
        assert statistics.median(lat) == metric['before_us' if mode=='pstime' else 'after_us']
