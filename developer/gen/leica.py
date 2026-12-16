#!/usr/bin/env python3
"""Leica looks for the film shelf: Leica's Vivid, Natural, Monochrome and Monochrome High Contrast, each fitted as a
change from Leica Standard and applied after the camera's own Standard, like every other LUT film.

Leica publishes the same photograph (Milan, Galleria Vittorio Emanuele II) in Standard and in each of these four looks
(leica-camera.com, Leica Looks). The five 720x480 images are pixel aligned, so each look is fitted pixel for pixel:
  colour  OKLab lightness through an 11-knot curve; chroma times a gain that depends on lightness (6 knots); hue kept.
          Per-hue gains were tried and dropped: the picture is mostly warm marble and has a few hundred green or cyan
          pixels, and on held-out pixels they made saturated colours worse, not better.
  mono    lightness of a linear-light channel mix, through an 11-knot curve.
Half the picture (40 px checkerboard) fits, the other half measures; leica_looks.json keeps both errors.

  python3 gen/leica.py          prints the fitted looks and their held-out errors (leica_looks.json, no network)
  python3 gen/leica.py --fit    downloads the five samples (sha256 pinned) into tmp/leica/ and rewrites leica_looks.json
The samples are Leica's pictures and stay out of the repository; only the fitted numbers are kept."""
import json, os, sys, hashlib, urllib.request
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PARAMS = os.path.join(HERE, 'leica_looks.json')
CACHE = os.path.join(HERE, '..', '..', 'tmp', 'leica')
URL = 'https://leica-camera.com/sites/default/files/styles/medium_content_media_desktop/public/2024-09/Leica-Looks-%s-1920x1280.jpg.webp'
SAMPLES = {'standard': ('Core-Standard', '0b899c5c14193e4905a19d99ad75481678fbfa54aaae350cf833cd8145cccb8f'),
           'natural': ('Core-Natural', 'd420804dd067d7ac1bbe2e12db63788a88ee140fba4d927c4bfc4eefe921bbcf'),
           'vivid': ('Vivid', '5a8167a642aa7a940014faa70b09d11154f3dfd5655a1e4e52b95ea693d87189'),
           'mono': ('Core-Monochrome', '67b061770230ee2891af15ece8c1e955aca4b6688f938132bedd8cfa3c245a70'),
           'monohc': ('Core-Monochrome-HC', 'a55f1c667173cf9ee08bad669ad9907ddbde837acf32e2ac42ed5fa9d89b4c05')}
LOOKS = [('vivid', 'Leica Vivid', 'colour'), ('natural', 'Leica Natural', 'colour'),
         ('mono', 'Leica Monochrome', 'mono'), ('monohc', 'Leica Mono HC', 'mono')]
KNOTS_L, KNOTS_G = np.linspace(0, 1, 11), np.linspace(0, 1, 6)
MIN_CHROMA = 0.02

M1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566], [0.0883024619, 0.2817188376, 0.6299787005]])
M2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099], [0.0259040371, 0.7827717662, -0.8086757660]])
def to_lin(x): return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
def to_srgb(x): x = np.clip(x, 0, 1); return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055)
def oklab(rgb): return np.cbrt(to_lin(rgb) @ M1.T) @ M2.T
def oklab_inv(lab): return to_srgb((((lab @ np.linalg.inv(M2).T) ** 3) @ np.linalg.inv(M1).T))

def hat(x, k):
    B = np.zeros((x.size, len(k))); x = x.ravel()
    for i, c in enumerate(k):
        lo = k[i - 1] if i else c - 1; hi = k[i + 1] if i < len(k) - 1 else c + 1
        B[:, i] = np.clip(np.minimum((x - lo) / (c - lo), (hi - x) / (hi - c)), 0, 1)
    return B
def ridge(A, y, lam, prior):
    return np.linalg.solve(A.T @ A + lam * np.eye(A.shape[1]), A.T @ y + lam * prior)
def pl(x, k, v): return hat(np.asarray(x), k) @ np.asarray(v)

def look_rgb(p, rgb):
    """display RGB 0..1 (..., 3) -> the look, display RGB 0..1"""
    rgb = np.asarray(rgb, np.float64); sh = rgb.shape; x = rgb.reshape(-1, 3)
    if p['kind'] == 'mono':
        L = np.cbrt(np.clip(to_lin(x) @ np.array(p['mix']), 0, 1))
        y = to_srgb(np.clip(pl(L, KNOTS_L, p['curve']), 0, 1) ** 3)
        return np.repeat(y[:, None], 3, 1).reshape(sh)
    lab = oklab(x); g = np.exp(p['gain0'] + pl(lab[:, 0], KNOTS_G, p['gain_l']))
    out = np.stack([pl(lab[:, 0], KNOTS_L, p['curve']), lab[:, 1] * g, lab[:, 2] * g], 1)
    return np.clip(oklab_inv(out), 0, 1).reshape(sh)

def load(): return json.load(open(PARAMS))
def look_fn(lid):
    p = load()['looks'][lid]
    return lambda rgb: look_rgb(p, rgb)

def sample(key):
    from PIL import Image
    name, sha = SAMPLES[key]; path = os.path.join(CACHE, name + '.webp')
    if not os.path.exists(path):
        os.makedirs(CACHE, exist_ok=True)
        req = urllib.request.Request(URL % name, headers={'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'})
        open(path, 'wb').write(urllib.request.urlopen(req, timeout=30).read())
    got = hashlib.sha256(open(path, 'rb').read()).hexdigest()
    if got != sha: raise SystemExit('%s: sha256 %s, expected %s (Leica changed the picture: refit and review)' % (path, got, sha))
    return np.asarray(Image.open(path).convert('RGB'), np.float64) / 255.0

def split(shape):
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]; return ((yy // 40 + xx // 40) % 2 == 0).ravel()

def fit_colour(S, T, train):
    s, t = oklab(S.reshape(-1, 3)), oklab(T.reshape(-1, 3))
    curve = ridge(hat(s[train, 0], KNOTS_L), t[train, 0], 1e-3, KNOTS_L)
    C, tC = np.hypot(s[:, 1], s[:, 2]), np.hypot(t[:, 1], t[:, 2]); m = train & (C > MIN_CHROMA)
    X = np.concatenate([np.ones((m.sum(), 1)), hat(s[m, 0], KNOTS_G)], 1)
    w = ridge(X, np.log(np.maximum(tC[m], 1e-4) / C[m]), 1.0, np.zeros(X.shape[1]))
    return dict(kind='colour', curve=curve.tolist(), gain0=float(w[0]), gain_l=w[1:].tolist())

def fit_mono(S, T, train):
    """the channel mix is chosen inside the training half (alternate 40 px rows fit and judge), the held-out half stays
    for the reported errors"""
    s, t = to_lin(S.reshape(-1, 3)), oklab(T.reshape(-1, 3))[:, 0]; best = None
    rows = ((np.mgrid[0:S.shape[0], 0:S.shape[1]][0] // 40) % 2 == 0).ravel(); fit, judge = train & rows, train & ~rows
    for wr in np.arange(0.15, 0.4625, 0.025):
        for wb in np.arange(-0.15, 0.1625, 0.025):
            mix = np.array([wr, 1 - wr - wb, wb]); L = np.cbrt(np.clip(s @ mix, 0, 1))
            curve = ridge(hat(L[fit], KNOTS_L), t[fit], 1e-3, KNOTS_L)
            e = np.abs(pl(L[judge], KNOTS_L, curve) - t[judge]).mean()
            if best is None or e < best[0]: best = (e, mix)
    mix = best[1]; L = np.cbrt(np.clip(s @ mix, 0, 1))
    return dict(kind='mono', mix=[round(float(v), 4) for v in mix], curve=ridge(hat(L[train], KNOTS_L), t[train], 1e-3, KNOTS_L).tolist())

def weights(n=15000):
    """pixels the pack fit weights the Leica tables with: the training half of the sha-pinned Standard sample"""
    S = sample('standard'); px = S.reshape(-1, 3)[split(S.shape)]
    return px[np.random.default_rng(0).choice(len(px), min(n, len(px)), replace=False)]

def errors(p, S, T, mask):
    """mean and 95th percentile OKLab distance x100 over the masked pixels: the look, and Standard left as it is (for a
    mono look its OKLab lightness alone)"""
    t = oklab(T.reshape(-1, 3)[mask]); src = S.reshape(-1, 3)[mask]; s0 = oklab(src)
    if p['kind'] == 'mono': s0[:, 1:] = 0
    d = 100 * np.linalg.norm(oklab(look_rgb(p, src)) - t, axis=1); d0 = 100 * np.linalg.norm(s0 - t, axis=1)
    return dict(mean=round(float(d.mean()), 3), p95=round(float(np.percentile(d, 95)), 3), standard_mean=round(float(d0.mean()), 3))

def fit():
    S = sample('standard'); train = split(S.shape)
    out = dict(source='leica-camera.com Leica Looks, ' + ', '.join(SAMPLES[k][0] for k in SAMPLES), looks={})
    for lid, name, kind in LOOKS:
        T = sample(lid); p = (fit_colour if kind == 'colour' else fit_mono)(S, T, train)
        p['curve'] = [round(v, 5) for v in p['curve']]
        if kind == 'colour': p['gain0'] = round(p['gain0'], 5); p['gain_l'] = [round(v, 5) for v in p['gain_l']]
        p['name'] = name; p['held_out'] = errors(p, S, T, ~train); p['fitted'] = errors(p, S, T, train)
        out['looks'][lid] = p
    json.dump(out, open(PARAMS, 'w'), indent=1); open(PARAMS, 'a').write('\n')
    return out

if __name__ == '__main__':
    d = fit() if '--fit' in sys.argv else load()
    for lid, p in d['looks'].items():
        h = p['held_out']
        print('%-17s held-out OKLab dE x100: %.2f mean, %.2f p95 (Standard as it is, grey for mono: %.2f)' % (p['name'], h['mean'], h['p95'], h['standard_mean']))
