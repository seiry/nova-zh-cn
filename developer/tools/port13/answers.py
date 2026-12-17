#!/usr/bin/env python3
"""answers.py -- the v1.3 rewrite without the firmware images: every question mkv13 asks fwreloc, with its answer.

With the decrypted images present, mkv13 asks fwreloc through Recorder and writes v13_answers.tsv; commit it with the
source change that asked something new. Without them (CI), Replay answers from that file and refuses any question it does
not hold, so a stale file stops the build instead of producing a different tree.

  v13_answers.tsv:  '# model <id>' (fwreloc.py + manual_v13.tsv), then one row per question:
    reloc  ADDR  -     NEW|-  CONF  REGION  EVIDENCE
    same12 ADDR  BLOB  1|0                           (are the v1.2 bytes at ADDR this blob of the source?)
    b13    ADDR  N     HEX|-                         (bytes13: v1.3 bytes at ADDR, the ones the tree gets)
"""
import hashlib, os

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, 'v13_answers.tsv')


def model_id():
    h = hashlib.sha256()
    for n in ('fwreloc.py', 'manual_v13.tsv'):
        h.update(open(os.path.join(HERE, n), 'rb').read())
    return h.hexdigest()[:16]


class Recorder:
    def __init__(self, reloc):
        self.R = reloc; self.rows = {}

    def reloc(self, a):
        r = self.R.reloc(a)
        new = '-' if r['new'] is None else f"{r['new']:#x}"
        self.rows[('reloc', a, '-')] = (new, r['conf'], str(r['region']), r['evidence'])
        return r

    def _bytes(self, kind, a, n, b):
        self.rows[(kind, a, str(n))] = ('-' if b is None else b.hex(),)
        return b

    def same12(self, a, blob):
        r = self.R.same12(a, blob); self.rows[('same12', a, blob.hex())] = (str(int(r)),); return r

    def bytes13(self, a, n): return self._bytes('b13', a, n, self.R.bytes13(a, n))

    def save(self, path=PATH):
        lines = [f'# model {model_id()}']
        for (kind, a, n), v in sorted(self.rows.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])):
            cells = (kind, f'{a:#x}', n) + v
            if any('\t' in c or '\n' in c for c in cells): raise SystemExit(f'answers: a tab or newline in {cells}')
            lines.append('\t'.join(cells))
        text = '\n'.join(lines) + '\n'
        if os.path.exists(path) and open(path).read() == text: return False
        open(path, 'w').write(text); return True


class Replay:
    def __init__(self, path=PATH):
        self.path = path
        if not os.path.exists(path): raise SystemExit(f'answers: no firmware images and no {path}')
        lines = open(path).read().splitlines()
        want = f'# model {model_id()}'
        if lines[0] != want:
            self._stale(f'it was recorded for {lines[0][2:]}, fwreloc.py and manual_v13.tsv now make {want[2:]}')
        self.rows = {}
        for l in lines[1:]:
            f = l.split('\t'); self.rows[(f[0], int(f[1], 16), f[2])] = f[3:]

    def _stale(self, why):
        raise SystemExit(f'answers: {os.path.basename(self.path)} is stale ({why}). Run FW=13 cn/build-cn.sh once with '
                         f'the decrypted firmware images (GX80_ROOT) and commit tools/port13/v13_answers.tsv.')

    def _get(self, key):
        if key not in self.rows: self._stale(f'no answer to {key[0]} {key[1]:#x} {key[2]}')
        return self.rows[key]

    def reloc(self, a):
        new, conf, region, evidence = self._get(('reloc', a, '-'))
        return dict(addr=a, region=None if region == 'None' else region, new=None if new == '-' else int(new, 16), conf=conf,
                    evidence=evidence)

    def _bytes(self, kind, a, n):
        v = self._get((kind, a, str(n)))[0]
        return None if v == '-' else bytes.fromhex(v)

    def same12(self, a, blob): return self._get(('same12', a, blob.hex()))[0] == '1'
    def bytes13(self, a, n): return self._bytes('b13', a, n)
