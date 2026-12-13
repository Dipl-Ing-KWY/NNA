"""Owner of the offline handoff data. This module has no hardware transport."""
import hashlib
import json
import struct
from pathlib import Path

if not __debug__:
    raise SystemExit('Run with assertions enabled')
HERE = Path(__file__).resolve().parent
MODES = ('FULL', 'LIGHT', 'FAST')
ORDER = (0, 1, 2, 1, 2, 0, 2, 0, 1)
MASK = 0xffffffff
WORDS = 512
SELECTOR = 448
READY = [5, 6, 18, 19, 24, 47]
IDENT = [32, 0, 1, 2, 3]
TELEMETRY = (list(range(14, 24)) + list(range(37, 47)),
             [14, 15, 16, 17, 18, 19, 21, 37, 38, 39, 40],
             [16, 17, 18, 19, 37])


def operations(mode):
    if mode not in range(3):
        raise ValueError('unknown mode')
    begin = [47] if mode == 2 else READY
    confirm = [33, 47] if mode == 2 else [5, 6, 24, 33, 47]
    ops = (IDENT + begin + [33] + list(range(64, 71)) + list(range(7, 14)) +
           READY + [33, 35, 81, 33, 5, 6, 24, 47] + TELEMETRY[mode] +
           confirm + [82] + READY + [33])
    assert len(ops) == (73, 64, 50)[mode]
    return ops


def handoff(mode, zero):
    if type(mode) is not int or mode not in range(3):
        raise ValueError('mode must be 0, 1 or 2')
    if zero != bytes(4 * WORDS):
        raise ValueError('not a clean report segment')
    raw = bytearray(zero)
    struct.pack_into('<III', raw, 4 * SELECTOR, 0x4d4f4445, mode, MASK ^ mode)
    return bytes(raw)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def generate():
    image = HERE / 'Image'
    meta = json.loads((HERE / 'image-check.json').read_bytes())
    assert meta['entry'] == '0x9300000' and meta['deployable'] is False
    assert digest((image / 'irq.elf').read_bytes()) == meta['elf_sha256']
    for i, part in enumerate(meta['loads']):
        data = (image / f'irq-{i}.bin').read_bytes()
        assert len(data) == part['memsz'] and digest(data) == part['sha']
        assert int(part['pa'], 0) == 0x09300000 + 0x20000 * i
    assert len(meta['loads']) == 3
    target = HERE / 'selectors'
    target.mkdir(exist_ok=True)
    plan = dict(offline=True, deployable=False, board_results=None, modes={},
                elf_sha256=meta['elf_sha256'], report_pa='0x09340000',
                order=[MODES[i] for i in ORDER])
    for i, name in enumerate(MODES):
        path = target / (name.lower() + '.bin')
        payload = handoff(i, data)
        path.write_bytes(payload)
        plan['modes'][name] = dict(mode=i, sha256=digest(path.read_bytes()),
                                   ops=operations(i), frames=2 * len(operations(i)))
    (target / 'plan.json').write_bytes((json.dumps(plan, indent=2) + '\n').encode())
    print('OFFLINE_PLAN_OK', plan['order'])


if __name__ == '__main__':
    generate()
