#!/usr/bin/env python3
"""bands.py DIR OUT -- reduce every simulator screenshot in DIR to one line of OUT, then delete it.

A tour of all shelves and details pages is ~600 screenshots of 1 MB each; only these bands are compared:
    full      the whole frame                               (English: byte-identical to the baseline)
    name      shelf film name, y 330..372                   (which film is in the middle)
    stag      shelf tagline, y 376..400                     (src/menu.c DESC_Y 392)
    dtag      details tagline, x 336..700, y 160..205       (ui_wrap at y 178, two lines of 20 px)
    dline2    details tagline second line, y 186..205
ink = pixels brighter than 90 in all channels (the tagline colours are grey on near-black)."""
import glob, hashlib, os, sys

W, H = 720, 480


def load(p):
    d = open(p, 'rb').read()
    return d[len(d) - W * H * 3:]


def crop(px, x0, x1, y0, y1):
    return b''.join(px[(y * W + x0) * 3:(y * W + x1) * 3] for y in range(y0, y1))


def ink(b):
    return sum(1 for i in range(0, len(b), 3) if min(b[i:i + 3]) > 90)


def md5(b):
    return hashlib.md5(b).hexdigest()[:12]


out = open(sys.argv[2], 'a')
for p in sorted(glob.glob(os.path.join(sys.argv[1], '*.ppm'))):
    px = load(p); n = os.path.basename(p)[:-4]
    st, dt, d2 = crop(px, 0, W, 376, 400), crop(px, 336, 700, 160, 205), crop(px, 336, 700, 186, 205)
    out.write('%s %s %s %s %d %s %d %d\n' % (n, md5(px), md5(crop(px, 0, W, 330, 372)), md5(st), ink(st), md5(dt), ink(dt), ink(d2)))
    os.remove(p)
