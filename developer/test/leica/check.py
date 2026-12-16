#!/usr/bin/env python3
"""check.py NEW_PACK BASE_PACK BASE_LOOKS_C BASE_FILMDB_C: L1..L5 and the records half of L6 of test/leica/README.md, one PASS/FAIL line each."""
import hashlib, os, re, struct, sys
import numpy as np

DEV = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
sys.path[:0] = [os.path.join(DEV, 'gen'), os.path.join(DEV, 'tools')]
import leica, looks_lib as LL, cube2gx3 as C

BASE_SHA = 'bd14acf9eec5be24b6e6ba1f49c0d7b253ea66fe0b229aa640fe01d9875343a8'   # NOVA-1.0.0.zip NOVA-MANIFEST.json
RS = 2212
fails = 0
def say(ok, msg):
    global fails; fails += not ok; print(('PASS ' if ok else 'FAIL ') + msg)

def records(d):
    n = struct.unpack_from('<H', d, 4)[0]
    return [(d[8 + i * RS:8 + i * RS + 20].rstrip(b'\0').decode(), np.frombuffer(d[8 + i * RS + 24:8 + i * RS + 24 + 2187], np.uint8).reshape(9, 9, 9, 3)) for i in range(n)]
def rows(path, start):
    s = open(path).read(); recs = dict(re.findall(r'unsigned char (rec_\w+)\[42\]=(\{[0-9,]+\});', s))
    expand = lambda l: re.sub(r'^( \{"[^"]*","[^"]*",)(rec_\w+),', lambda m: m.group(1) + recs[m.group(2)] + ',', l)
    return [expand(l) for l in s[s.index(start):].split('\n')[1:] if l.startswith(' {"')]

new, base = open(sys.argv[1], 'rb').read(), open(sys.argv[2], 'rb').read()
nb = struct.unpack_from('<H', base, 4)[0]; rec = records(new)
names = [lk[1] for lk in leica.LOOKS]
say(hashlib.sha256(base).hexdigest() == BASE_SHA and new[8:len(base)] == base[8:] and [r[0] for r in rec[nb:]] == names,
    'L1 records 0..%d byte-identical to NOVA 1.0.0, then %s' % (nb - 1, ', '.join(r[0] for r in rec[nb:])))
pin = [l.split(None, 1) for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'records.sha256')).read().splitlines() if l.strip()]
got = [[hashlib.sha256(new[8 + i * RS:8 + (i + 1) * RS]).hexdigest(), rec[i][0]] for i in range(nb, len(rec))]
say(got == pin, 'L6 records %d..%d byte-identical to test/leica/records.sha256%s' % (nb, len(rec) - 1, '' if got == pin else ': got ' + '; '.join(h[:12] + ' ' + n for h, n in got)))

LOOKS, FILMS = 'const look looks[]={', 'const filmspec filmdb[] = {'
lk_new, lk_base = rows(os.path.join(DEV, 'src', 'looks.c'), LOOKS), rows(sys.argv[3], LOOKS)
fd_new, fd_base = rows(os.path.join(DEV, 'src', 'filmdb.c'), FILMS), rows(sys.argv[4], FILMS)
NEW = LL.LEICA + LL.FUJI
say(lk_new[:len(lk_base)] == lk_base and fd_new[:len(fd_base)] == fd_base and len(lk_new) == len(lk_base) + len(NEW) == len(fd_new),
    'L2 the %d older looks and shelf rows unchanged; %d looks now' % (len(lk_base), len(lk_new)))

ROW = re.compile(r'^ \{"([^"]+)","[^"]*",\{[0-9,]+\},\w+,(\d+),(-?\d+),(\d+),(\d+),(-?\d+),(\d+),(\d+),\{[^}]*\},"([^"]*)"\},$')
bad = []
for l, (want, shelf, rname) in zip(lk_new[len(lk_base):], NEW):
    m = ROW.match(l); name, mono, lut, lutname = m.group(1), int(m.group(5)), int(m.group(6)), m.group(9)
    if not (name == want and 0 <= lut < len(rec) and rec[lut][0] == lutname == rname and mono == (shelf == 'B&W')): bad.append(want)
say(not bad, 'L3 every new look (%s) names its own pack record and mono flag%s' % (', '.join(n for n, _, _ in NEW), ': ' + ', '.join(bad) if bad else ''))

S = leica.sample('standard'); held = ~leica.split(S.shape); par = leica.load()['looks']
for lid, name, kind in leica.LOOKS:
    T = leica.sample(lid); t = rec[names.index(name) + nb][1]
    src = S.reshape(-1, 3)[held]; out = np.clip(C.apply_table_rgb(t, src * 255.0), 0, 255) / 255.0
    e = float((100 * np.linalg.norm(leica.oklab(out) - leica.oklab(T.reshape(-1, 3)[held]), axis=1)).mean())
    fn, std = par[lid]['held_out']['mean'], par[lid]['held_out']['standard_mean']
    say(e <= 1.25 * fn and e <= 0.8 * std, 'L4 %-16s camera table %.2f, fitted function %.2f, Standard as it is %.2f (OKLab x100, held-out)' % (name, e, fn, std))

rgb = np.random.default_rng(1).uniform(0, 255, (5000, 3))
for name in ('Leica Monochrome', 'Leica Mono HC'):
    o = C.apply_table_rgb(rec[names.index(name) + nb][1], rgb); spread = float(np.max(o.max(1) - o.min(1)))
    say(spread <= 4, 'L5 %s: largest channel spread %.1f/255 over 5000 colours' % (name, spread))
sys.exit(1 if fails else 0)
