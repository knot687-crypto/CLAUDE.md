"""PLATE IV -- 暴動 (BODO): riot, in Japanese.

The word 暴動 (bo-do, "riot") is written live with a calligraphy brush in
the correct stroke order, signed in a vertical column with ライオット (the
katakana loan-word "riot") and sealed with a carved hanko of 力 (chikara,
"force").  The seal's impact presses the sheet into hard toner; the copy
then riots -- cracks, shatters, is torn into a curl-noise storm of toner
that condenses into an enso, unspools back into the characters *in stroke
order*, and finally decays copy-of-a-copy into black.

Storyboard (40 s loop, cycle time tau)
--------------------------------------
 0.0 -  0.7  black sheet (under the scan lamp: the model sheet shows through).
 0.7 - 12.3  暴 (15 strokes) then 動 (11 strokes), stroke by stroke: the brush
             (tip, hair bundle, shaft) presses in, runs, stops (tome), flicks
             (hane) or sweeps out (harai); fresh ink shines then dries; long
             fast strokes run dry into kasure; flicks throw droplets.
12.6 - 14.4  ライオット brushed small in the signature column.
14.9         the 力 hanko thuds in (overshoot, shake, spatter); the shock
             presses the soft brush ink into hard toner, radiating from the seal.
18.8 - 21.0  pressure: tremor, misregistration, toner flakes lift, cracks
             race out from between the two characters.
21.0 - 28.5  RIOT: shards explode, are torn into filaments by a curl-noise
             flow (divergence-free sum of travelling Fourier modes + a
             growing vortex), and condense into an enso with a dry tail.
28.5 - 31.0  the enso unspools: toner streams home stroke by stroke, in
             stroke order, re-writing 暴動; the seal slams back last.
32.6 - 38.6  generation loss: each re-copy erodes, bleeds and slips the
             image until it dissolves into black.  Loop.

Scan bar (engine-scheduled, every pass is answered)
    writing / hold / black: the lamp acts as a light-table -- the model sheet
    (thin centre lines of every stroke) and the stroke-order numerals glow
    through the paper under the bar.  Riot: light pressure shoves the toner
    storm forward and ignites it.  Decay: the lamp briefly re-reads the
    first-generation master beneath the bar.

Technique
---------
* Stroke geometry: KanjiVG cubic Béziers (_bodo_strokes.py, CC BY-SA 3.0),
  arc-length resampled; corners / hooks from the turning angle.
* ASCII hinting: per canvas size the kanji are warped by monotone piecewise-
  linear maps (x and y separately) that snap every horizontal stem onto a
  row band and every vertical stem onto column bands, with at least one
  empty row / column between overlapping stems; horizontal strokes get a
  whole number of rows of thickness, verticals a whole number of columns.
  (The 2x4 shape mapper turns 2-px horizontal bands into '|' -- hinting is
  what makes 暴動 legible down to 100x30.)
* Brush: per stroke-type radius profiles (angled press-in head, tome stops,
  shoulder presses, hane hooks, harai sweeps, swelling dots); a round brush
  is swept as capsules into bbox-local maps of coverage, first-arrival arc
  length and across-stroke offset, once per size.  Bristle bundles run dry
  against an ink-load model (re-dipped every few strokes) -> kasure.  A
  partially written stroke is just ``arrival_time <= p`` plus the brush.
* Riot: particles are (stroke, u, v) coordinates, integrated once per
  process through the flow in size-independent glyph units (12 Hz key
  frames); each size only maps them to pixels.  Ensō / return are closed-
  form blends, so every frame is seekable and deterministic.
* Japanese never touches the character grid as text -- it is all light.
  The scene never drives the copier; it only reads ``f.bar``.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import noise as nz
from ..engine import raster as rs
from ..engine.scene import Scene
from ._bodo_strokes import GLYPHS

F32 = np.float32
TAU = 2.0 * math.pi

# ------------------------------------------------------------------ timeline
CYCLE = 40.0
T_WRITE0, T_WRITE1 = 0.7, 12.3
T_KANA0, T_KANA1 = 12.6, 14.4
T_SEAL = 14.9
T_TENSE = 18.8
T_CRACK = 20.4
T_SHATTER = 21.0
U_RING0, U_RING1 = 4.3, 5.9          # seconds after the shatter: storm -> enso
T_RETURN0, T_RETURN1 = 28.5, 31.0
T_DECAY0, T_DECAY1 = 32.6, 38.6
FLOW_HZ = 12.0
U_FLOW = U_RING1 + 0.25
N_PART = 8000

KANJI_W = 3.55   # natural brush radius, KanjiVG units (box = 109)
ORDER = ("BO", "DO", "RA", "I", "O", "TSU", "TO")
SWEEP = ("P", "N", "T", "HP")
FLICK = ("P", "N", "T", "VG", "HZG", "HP")
ENTRY = ("H", "HZ", "HZG", "HP", "V", "VG", "P", "T")


def _ss(e0, e1, x):
    t = np.clip((np.asarray(x, dtype=np.float64) - e0) / (e1 - e0 if e1 != e0 else 1e-6), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _sf(e0, e1, x):
    t = min(max((x - e0) / (e1 - e0 if e1 != e0 else 1e-6), 0.0), 1.0)
    return t * t * (3.0 - 2.0 * t)


# ---------------------------------------------------------------------------
# stroke geometry (size independent, once per process)
# ---------------------------------------------------------------------------
class StrokeDef:
    __slots__ = ("code", "glyph", "index", "kanji", "pts", "L", "cfrac")

    def __init__(self, code, flat, glyph, index, step=0.5):
        self.code, self.glyph, self.index = code, glyph, index
        self.kanji = glyph in ("BO", "DO")
        a = np.asarray(flat, dtype=np.float64)
        parts = [a[0:2][None, :]]
        p0 = a[0:2]
        for j in range(2, len(a), 6):
            c1, c2, p1 = a[j:j + 2], a[j + 2:j + 4], a[j + 4:j + 6]
            n = max(int(math.ceil((np.linalg.norm(c1 - p0) + np.linalg.norm(c2 - c1)
                                   + np.linalg.norm(p1 - c2)) / 0.25)), 2)
            t = np.linspace(0.0, 1.0, n + 1)[1:, None]
            mt = 1.0 - t
            parts.append(mt ** 3 * p0 + 3 * mt * mt * t * c1 + 3 * mt * t * t * c2 + t ** 3 * p1)
            p0 = p1
        P = np.concatenate(parts)
        d = np.r_[0.0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
        keep = np.r_[True, np.diff(d) > 1e-9]
        P, d = P[keep], d[keep]
        self.L = float(d[-1])
        n = max(int(math.ceil(self.L / step)), 2)
        s = np.linspace(0.0, self.L, n + 1)
        self.pts = np.stack([np.interp(s, d, P[:, 0]), np.interp(s, d, P[:, 1])], 1)
        self.cfrac = self._corners(s)
        if self.kanji and code in ("H", "HZ", "HZG", "HP"):
            # calm the rising horizontals (they read better inside one row band)
            k = len(s) if code == "H" or not self.cfrac else int(self.cfrac[0] * (len(s) - 1))
            if k > 4:
                Q = self.pts[:k]
                m = np.polyfit(Q[:, 0], Q[:, 1], 1)[0]
                pivot = Q[:, 0].mean() if code == "H" else Q[-1, 0]
                self.pts[:k, 1] -= 0.6 * m * (Q[:, 0] - pivot)

    def _corners(self, s):
        p = self.pts
        if len(p) < 9:
            return []
        dv = np.diff(p, axis=0)
        ang = np.unwrap(np.arctan2(dv[:, 1], dv[:, 0]))
        w = 4
        turn = np.zeros(len(ang))
        turn[w:-w] = ang[2 * w:] - ang[:-2 * w]
        mag = np.abs(turn)
        out, i = [], 0
        while i < len(mag):
            if mag[i] > 0.95:
                j = i
                while j + 1 < len(mag) and mag[j + 1] > 0.95:
                    j += 1
                k = i + int(np.argmax(mag[i:j + 1]))
                out.append(float(s[min(k + 1, len(s) - 1)]) / self.L)
                i = j + 1
            else:
                i += 1
        return out

    def stems(self):
        """(horizontal stem, vertical stem) as (coord, extent0, extent1) in units, or None."""
        c, P, n = self.code, self.pts, len(self.pts)
        k0 = int(self.cfrac[0] * (n - 1)) if self.cfrac else None
        hs = vs = None
        if c == "H":
            hs = P
        elif c in ("HZ", "HZG", "HP") and k0:
            hs = P[:k0]
            if c == "HZ":
                vs = P[k0:]
        elif c == "V":
            vs = P
        elif c == "VG":
            vs = P[:int(self.cfrac[-1] * (n - 1))] if self.cfrac else P
        h = None if hs is None or len(hs) < 2 else (hs[:, 1].mean(), hs[:, 0].min(), hs[:, 0].max())
        v = None if vs is None or len(vs) < 2 else (vs[:, 0].mean(), vs[:, 1].min(), vs[:, 1].max())
        return h, v


STROKES = [StrokeDef(code, flat, key, i) for key in ORDER for i, (code, flat) in enumerate(GLYPHS[key])]
NS = len(STROKES)
SEAL_DEFS = [s for s in STROKES if s.glyph == "DO" and s.index in (9, 10)]   # 力, right half of 動
STEMS = {}
for _k in ORDER:
    _h = [s.stems()[0] for s in STROKES if s.glyph == _k]
    _v = [s.stems()[1] for s in STROKES if s.glyph == _k]
    STEMS[_k] = ([x for x in _h if x], [x for x in _v if x])


def _u_of_p(p, code):
    """Arc fraction drawn at time fraction p (sweeps accelerate, others press/run/stop)."""
    if code in SWEEP:
        return p * p * (1.6 - 0.6 * p)
    return 0.45 * p + 0.55 * p * p * (3 - 2 * p)


_PT = np.linspace(0.0, 1.0, 41)
_UT = {c: _u_of_p(_PT, c) for c in ("H", "P")}


def _p_of_u(u, code):
    return np.interp(np.clip(u, 0.0, 1.0), _UT["P" if code in SWEEP else "H"], _PT)


def _schedule():
    def plan(strokes, speed, base, gap0, t0, t1):
        times, t, prev = [], 0.0, None
        for st in strokes:
            if prev is not None:
                t += gap0 + float(np.hypot(*(st.pts[0] - prev))) / 520.0 + (0.22 if st.index == 0 else 0.0)
            dur = (base + st.L / speed) * (0.85 if st.code in SWEEP else 1.0)
            times.append((t, t + dur))
            t += dur
            prev = st.pts[-1]
        k = (t1 - t0) / t
        return [(t0 + a * k, t0 + b * k) for a, b in times]

    kanji = [s for s in STROKES if s.kanji]
    kana = [s for s in STROKES if not s.kanji]
    return np.array(plan(kanji, 150.0, 0.13, 0.09, T_WRITE0, T_WRITE1)
                    + plan(kana, 260.0, 0.05, 0.05, T_KANA0, T_KANA1), dtype=np.float64)


SCHED = _schedule()
_DIPS = {0, 5, 9, 15, 20, 24, 26, 32}    # brush re-dipped before these strokes
INK_D0 = []
_last = 0
for _i in range(NS):
    _last = _i if _i in _DIPS else _last
    INK_D0.append(0.09 * (_i - _last))


# ---------------------------------------------------------------------------
# composition (in units of the glyph box g)
# ---------------------------------------------------------------------------
KANA_K = 0.17      # kana box
SEAL_Q = 0.17      # seal square


def _canon(portrait):
    """Glyph boxes ``key -> (x, y, size)`` and the seal box, in g units, plus
    the composition's ink bbox and its riot anchors."""
    place = {}
    k = KANA_K
    if not portrait:
        place["BO"] = (0.0, 0.0, 1.0)
        place["DO"] = (0.818, 0.0, 1.0)
        xc = 0.818 + 0.881 + 0.07 + SEAL_Q * 0.5
        ytop = 0.078
        bbox = (0.115, 0.105, xc + SEAL_Q * 0.5, 0.97)
        impact = (0.893, 0.52)
    else:
        place["BO"] = (0.125, 0.0, 1.0)
        place["DO"] = (0.125, 0.88, 1.0)
        xc = SEAL_Q * 0.5
        ytop = 0.078 + 0.79
        bbox = (0.0, 0.105, 0.125 + 0.881, 1.76)
        impact = (0.56, 0.93)
    y = ytop
    for key in ("RA", "I", "O", "TSU", "TO"):
        if key == "TSU":   # small tsu: smaller, pushed up and right (vertical writing)
            place[key] = (xc - 0.5 * k + 0.16 * k, y - 0.08 * k, 0.75 * k)
            y += 0.66 * k
        else:
            place[key] = (xc - 0.5 * k, y, k)
            y += 0.86 * k
    seal = (xc - SEAL_Q * 0.5, y + 0.14 * k, SEAL_Q)
    bbox = (bbox[0], bbox[1], bbox[2], max(bbox[3], seal[1] + SEAL_Q))
    centre = ((bbox[0] + bbox[2]) * 0.5, (bbox[1] + bbox[3]) * 0.5)
    return place, seal, bbox, centre, impact


# ---------------------------------------------------------------------------
# rasterisation helpers
# ---------------------------------------------------------------------------
def _hint(stems, nat0, scale, cell, th, lo=-20.0, hi=130.0):
    """Monotone piecewise-linear map units -> px that centres every stem body
    on the cell grid (``th`` cells thick) with >= 1 empty cell between
    overlapping stems."""
    us, ps, placed = [], [], []
    sep = (th + 1) * cell
    last = -1e9
    for (c, e0, e1) in sorted(stems):
        if us and c - us[-1] < 0.3:
            continue
        nat = nat0 + c * scale
        snap = (math.floor(nat / cell) + 0.5) * cell if th % 2 else round(nat / cell) * cell
        for (pc, a, b) in placed:
            ov = min(e1, b) - max(e0, a)
            if ov > 0.15 * min(e1 - e0, b - a):
                snap = max(snap, pc + sep)
        snap = max(snap, last + 0.25)
        placed.append((snap, e0, e1))
        us.append(c)
        ps.append(snap)
        last = snap
    if not us:
        return np.array([lo, hi]), np.array([nat0 + lo * scale, nat0 + hi * scale])
    d0 = ps[0] - (nat0 + us[0] * scale)
    d1 = ps[-1] - (nat0 + us[-1] * scale)
    return (np.array([lo] + us + [hi]),
            np.array([nat0 + lo * scale + d0] + ps + [nat0 + hi * scale + d1]))


def _resample(P, step):
    d = np.r_[0.0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
    keep = np.r_[True, np.diff(d) > 1e-6]
    P, d = P[keep], d[keep]
    n = max(int(math.ceil(d[-1] / step)), 1)
    s = np.linspace(0.0, d[-1], n + 1)
    return np.stack([np.interp(s, d, P[:, 0]), np.interp(s, d, P[:, 1])], 1), s


def _rast(x, y, r, u, asp, w, h, pad=0.0):
    """Sweep a round brush (radius ``r``, physical px) along the polyline as
    capsules.  Returns (x0, y0, alpha, first-arrival u, across offset v)."""
    rmax = float(r.max())
    x0 = max(int(math.floor(x.min() - (rmax + pad) / asp - 2)), 0)
    x1 = min(int(math.ceil(x.max() + (rmax + pad) / asp + 2)), w)
    y0 = max(int(math.floor(y.min() - rmax - pad - 2)), 0)
    y1 = min(int(math.ceil(y.max() + rmax + pad + 2)), h)
    if x0 >= x1 or y0 >= y1 or len(x) < 2:
        z = np.zeros((0, 0), F32)
        return 0, 0, z, z, z
    bw, bh = x1 - x0, y1 - y0
    ax, ay, bx, by = x[:-1], y[:-1], x[1:], y[1:]
    dx = (bx - ax) * asp
    dy = by - ay
    l2 = dx * dx + dy * dy
    Rw = rmax + 0.5 * math.sqrt(float(l2.max())) + 1.0
    ox = np.arange(-int(math.ceil(Rw / asp)), int(math.ceil(Rw / asp)) + 1)
    oy = np.arange(-int(math.ceil(Rw)), int(math.ceil(Rw)) + 1)
    OX, OY = np.meshgrid(ox, oy)
    gx = np.floor((ax + bx) * 0.5).astype(np.int64)[:, None] + OX.ravel()[None, :]
    gy = np.floor((ay + by) * 0.5).astype(np.int64)[:, None] + OY.ravel()[None, :]
    rx = (gx + 0.5 - ax[:, None]) * asp
    ry = gy + 0.5 - ay[:, None]
    dx, dy, l2 = dx[:, None], dy[:, None], l2[:, None]
    t = np.clip((rx * dx + ry * dy) / np.maximum(l2, 1e-9), 0.0, 1.0)
    cx = rx - t * dx
    cy = ry - t * dy
    dist = np.sqrt(cx * cx + cy * cy)
    rr = r[:-1, None] + t * (r[1:] - r[:-1])[:, None]
    a = np.clip(rr + 0.5 - dist, 0.0, 1.0)
    ok = (a > 0) & (gx >= x0) & (gx < x1) & (gy >= y0) & (gy < y1)
    idx = ((gy - y0) * bw + (gx - x0))[ok]
    av = a[ok].astype(F32)
    uu = (u[:-1, None] + t * (u[1:] - u[:-1])[:, None])[ok]
    vv = ((cy * dx - cx * dy) / np.sqrt(np.maximum(l2, 1e-9)) / np.maximum(rr, 1e-3))[ok]
    alpha = np.zeros(bh * bw, F32)
    np.maximum.at(alpha, idx, av)
    arr = np.full(bh * bw, 9.0, F32)
    vmap = np.zeros(bh * bw, F32)
    _, first = np.unique(idx, return_index=True)
    arr[idx[first]] = uu[first]
    vmap[idx[first]] = vv[first]
    return x0, y0, alpha.reshape(bh, bw), arr.reshape(bh, bw), vmap.reshape(bh, bw)


def _radius(code, s, L, E, RH, RV, cf):
    """Brush radius (physical px) along arc length ``s`` (px)."""
    bump = lambda c, wd: np.exp(-((s - c) / wd) ** 2)   # noqa: E731
    sm = lambda a, b: _ss(a, b, s)                         # noqa: E731
    k = RV
    c0 = E + cf[0] * (L - E) if cf else None
    c1 = E + cf[-1] * (L - E) if cf else None
    headH = 0.58 * (RH + RV)

    def head(body, big):
        return body + (big - body) * (1.0 - sm(E, E + 1.8 * k))

    if code == "H":
        r = head(RH, headH) * (1.0 + 0.16 * bump(L - 0.9 * k, 0.8 * k))
    elif code == "V":
        r = head(0.95 * RV, 1.12 * RV) * (1.0 + 0.07 * bump(L - k, k))
    elif code in ("HZ", "HZG", "HP"):
        c = c0 if c0 is not None else 0.6 * L
        post = {"HZ": 0.86, "HZG": 0.92, "HP": 0.85}[code] * RV
        r = head(RH, headH)
        r = r + (post - RH) * sm(c - 0.3 * k, c + 0.9 * k) + 0.32 * RV * bump(c + 0.1 * k, 0.7 * k)
        if code == "HZ":
            r = r * (1.0 + 0.06 * bump(L - k, k))
        elif code == "HZG":
            hk = c1 if (c1 is not None and c1 > c + 3 * k) else L - 2.2 * k
            r = r * (1.0 + 0.15 * bump(hk, 0.8 * k)) * (1.0 - 0.86 * sm(hk, L))
        else:
            r = r * (1.0 - 0.9 * sm(c + 0.15 * (L - c), L) ** 0.9)
    elif code == "P":
        r = head(0.88 * RV, 1.06 * RV) * (1.0 - 0.9 * sm(0.3 * L, L) ** 0.85)
    elif code == "N":
        r = RV * (0.42 + 0.85 * sm(0.0, 0.78 * L)) * (1.0 - 0.88 * sm(0.83 * L, L))
    elif code == "VG":
        hk = c1 if c1 is not None else L - 2.2 * k
        r = head(0.95 * RV, 1.12 * RV) * (1.0 + 0.14 * bump(hk, 0.8 * k)) * (1.0 - 0.88 * sm(hk, L))
    elif code == "D":
        r = RV * (0.45 + 0.8 * sm(0.0, 0.85 * L))
    elif code == "T":
        r = head(0.95 * RV, 1.1 * RV) * (1.0 - 0.88 * sm(0.3 * L, L))
    else:
        r = np.full_like(s, RV)
    return np.maximum(r, 0.4)


class Stroke:
    """One stroke at one canvas size."""
    __slots__ = ("x0", "y0", "x1", "y1", "ink", "tarr", "alpha", "tx", "ty", "tr", "R")


# ---------------------------------------------------------------------------
# riot: size-independent particle flow (glyph units), once per orientation
# ---------------------------------------------------------------------------
_RIOT = {}


def _riot_canon(portrait):
    R = _RIOT.get(portrait)
    if R is not None:
        return R
    rng = np.random.default_rng(4242 + int(portrait))
    place, seal, bbox, centre, impact = _canon(portrait)
    # particle budget proportional to ink area
    area = []
    for st in STROKES:
        s = place[st.glyph][2]
        area.append(st.L * s * s * (2.2 if st.kanji else 1.2))
    area.append((seal[2] * 109.0) ** 2 * 0.55)
    area = np.array(area)
    cnt = np.maximum(np.round(area / area.sum() * N_PART).astype(np.int64), 3)
    j = np.repeat(np.arange(NS + 1), cnt)
    n = j.size
    u = rng.random(n)
    v = rng.random(n) * 2.0 - 1.0
    X = np.empty(n)
    Y = np.empty(n)
    for i, st in enumerate(STROKES):
        m = j == i
        gx0, gy0, s = place[st.glyph]
        P = st.pts
        k = u[m] * (len(P) - 1)
        i0 = np.minimum(k.astype(np.int64), len(P) - 2)
        f = k - i0
        px = P[i0, 0] + (P[i0 + 1, 0] - P[i0, 0]) * f
        py = P[i0, 1] + (P[i0 + 1, 1] - P[i0, 1]) * f
        tx, ty = P[i0 + 1, 0] - P[i0, 0], P[i0 + 1, 1] - P[i0, 1]
        tn = np.hypot(tx, ty) + 1e-9
        wdt = (KANJI_W if st.kanji else 4.0) * (1.0 - 0.6 * u[m] ** 3)
        X[m] = gx0 + (px - ty / tn * v[m] * wdt) / 109.0 * s
        Y[m] = gy0 + (py + tx / tn * v[m] * wdt) / 109.0 * s
    m = j == NS
    X[m] = seal[0] + (0.06 + 0.88 * u[m]) * seal[2]
    Y[m] = seal[1] + (0.06 + 0.88 * (v[m] * 0.5 + 0.5)) * seal[2]
    # explosion: worley shards fly out of the impact
    cx, cy = impact
    _, _, cid = nz.worley2(X / 0.065, Y / 0.065, seed=7)
    _, sid = np.unique(cid, return_inverse=True)
    ns = int(sid.max()) + 1
    c_n = np.maximum(np.bincount(sid, minlength=ns), 1)
    scx = np.bincount(sid, weights=X, minlength=ns) / c_n
    scy = np.bincount(sid, weights=Y, minlength=ns) / c_n
    ddx, ddy = scx - cx, scy - cy
    dn = np.hypot(ddx, ddy) + 1e-3
    spd = (0.7 + 1.1 * rng.random(ns)) * (0.7 + 0.7 * np.exp(-dn / 0.45))
    a = rng.normal(0.0, 0.4, ns)
    ux, uy = ddx / dn, ddy / dn
    VX = ((ux * np.cos(a) - uy * np.sin(a)) * spd)[sid]
    VY = ((ux * np.sin(a) + uy * np.cos(a)) * spd - 0.35 * rng.random(ns))[sid]
    SW = (rng.normal(0.0, 1.0, ns) * 4.0)[sid]          # shard spin (rad/s)
    SCX, SCY = scx[sid], scy[sid]
    # flow: travelling Fourier modes of a stream function (curl noise) + vortex
    M = 6
    th = rng.random(M) * TAU
    lam = 0.3 + 0.75 * rng.random(M)
    kx, ky = np.cos(th) * TAU / lam, np.sin(th) * TAU / lam
    amp = (0.45 + 0.5 * rng.random(M)) * lam / TAU          # stream amplitude -> speed ~0.45..0.95 g/s
    om = (0.8 + 1.6 * rng.random(M)) * np.where(rng.random(M) < 0.5, -1, 1)
    ph = rng.random(M) * TAU
    ax_, ay_ = (0.86, 0.42) if not portrait else (0.42, 0.86)     # keep the storm on the page
    ccx, ccy = centre
    nk = int(U_FLOW * FLOW_HZ) + 2
    KF = np.empty((nk, 2, n), F32)
    x, y = X.copy(), Y.copy()
    sub = 1
    dt = 1.0 / (FLOW_HZ * sub)
    kx_, ky_, om_, ph_, amp_ = (a_[:, None] for a_ in (kx, ky, om, ph, amp))
    for kf in range(nk):
        KF[kf, 0], KF[kf, 1] = x, y
        for ss in range(sub):
            uu = (kf * sub + ss) * dt
            e = math.exp(-2.6 * uu)
            # rigid shard phase: translation + spin about the shard centre
            vx = VX * e
            vy = VY * e
            wsp = SW * e * (1.0 - _sf(0.6, 1.6, uu))
            vx += -wsp * (y - SCY - VY * (1 - e) / 2.6)
            vy += wsp * (x - SCX - VX * (1 - e) / 2.6)
            A = _sf(0.25, 1.1, uu) * (1.0 - 0.7 * _sf(3.4, 5.2, uu))
            if A > 0:
                c = np.cos(kx_ * x + ky_ * y + (om_ * uu + ph_)) * (amp_ * A)
                vx += (c * ky_).sum(0)
                vy -= (c * kx_).sum(0)
            ex, ey = x - ccx, y - ccy
            Om = 2.2 * _sf(1.3, 3.8, uu)
            if Om > 0:
                prof = Om * (0.3 + np.exp(-(ex * ex + ey * ey) / (2 * 0.5 ** 2)))
                vx += -prof * ey
                vy += prof * ex
            re = np.sqrt((ex / ax_) ** 2 + (ey / ay_) ** 2) + 1e-6
            kc = 8.0 * np.maximum(re - 1.0, 0.0) / re
            vx -= kc * ex
            vy -= kc * ey
            x = x + vx * dt
            y = y + vy * dt
    # enso targets: rank by angle when the ring starts to gather
    k0 = int(U_RING0 * FLOW_HZ)
    hx, hy = KF[k0, 0] - ccx, KF[k0, 1] - ccy
    order = np.argsort(np.arctan2(hy, hx), kind="stable")
    rank = np.empty(n, np.int64)
    rank[order] = np.arange(n)
    frac = (rank + 0.5) / n
    gap = 0.5
    start = -math.pi * 0.62
    ring_r = 1.05 * min(ax_, ay_)
    rr = rng.random(n)
    thick = 0.10 * (1.0 - 0.6 * frac) + 0.012
    hairs = np.floor(rr * 9).astype(np.int64)
    hth = rng.random(9)
    dry = np.clip((frac - 0.5) / 0.5, 0, 1)
    R = dict(
        n=n, j=j, u=u.astype(F32), v=v.astype(F32), KF=KF, X0=X.astype(F32), Y0=Y.astype(F32),
        phi=(start + frac * (TAU - gap)).astype(F32), roff=((rr - 0.5) * thick).astype(F32),
        rb=np.where(dry * 1.3 > hth[hairs] + 0.1 * rng.random(n), 0.0, 1.0).astype(F32),
        ring_r=ring_r, centre=centre, impact=impact, rnd=rng.random(n).astype(F32),
    )
    _RIOT[portrait] = R
    return R


# ---------------------------------------------------------------------------
# per-size assets
# ---------------------------------------------------------------------------
class Assets:
    def __init__(self, w, h, asp, sx, sy, seed):
        self.w, self.h, self.asp, self.sx, self.sy = w, h, asp, sx, sy
        rng = np.random.default_rng(seed * 7 + 404)
        self._layout()
        g = self.g
        sc = g / 109.0
        wv = KANJI_W * sc
        th_cols = max(1, int(round(2.0 * wv / (sx * asp))))
        th_rows = max(1, int(round(2.0 * 0.78 * wv / sy)))
        self.RV = 0.5 * th_cols * sx * asp * 0.96
        self.RH = min(0.5 * th_rows * sy * 0.96, self.RV)
        # kana: one row / two columns per stroke -- a hinted "pixel font" signature
        self.RK = 0.5 * sy * 0.92
        kc = max(1, int(round(2.0 * self.RK / (sx * asp))))
        self.maps = {}
        for key in ORDER:
            X0, Y0, s = self.place[key]
            hs, vs = STEMS[key]
            tc, tr = (th_cols, th_rows) if key in ("BO", "DO") else (kc, 1)
            self.maps[key] = (_hint(vs, (self.ox + X0 * g) / asp, s * sc / asp, sx, tc),
                              _hint(hs, self.oy + Y0 * g, s * sc, sy, tr))
        # ---- strokes
        self.strokes = [self._stroke(i, st, rng) for i, st in enumerate(STROKES)]
        soft = np.zeros((h, w), F32)
        owner = np.full((h, w), -1, np.int16)
        for i, S in enumerate(self.strokes):
            if S.ink.size:
                sub = soft[S.y0:S.y1, S.x0:S.x1]
                m = S.ink > sub
                sub[m] = S.ink[m]
                owner[S.y0:S.y1, S.x0:S.x1][m & (S.ink > 0.2)] = i
        self.strokes_soft = soft.copy()
        self._seal(rng)
        self.stamp_seal(soft, 1.0)
        sx0, sy0 = self.seal_xy
        sh, sw = self.seal_img.shape
        qy0, qy1, qx0, qx1 = max(sy0, 0), min(sy0 + sh, h), max(sx0, 0), min(sx0 + sw, w)
        seal_sub = self.seal_img[qy0 - sy0:qy1 - sy0, qx0 - sx0:qx1 - sx0]
        owner[qy0:qy1, qx0:qx1][seal_sub > 0.3] = NS
        self.soft = soft
        self.owner = owner
        # ---- hard copy (binary toner, mottled, pinholed)
        b = rs.box_blur(soft, 1)
        hard = np.clip((b - 0.30) * 5.5, 0.0, 1.0)
        mot = self._lowres_noise(3.0, 55)
        hard *= 0.9 + 0.1 * mot
        self.hard = hard.astype(F32)
        # per-stroke hard patches (for the stroke-order reassembly)
        self.patch = []
        for i, S in enumerate(self.strokes + [None]):
            if S is None:
                y0, y1, x0, x1 = qy0, qy1, qx0, qx1
            else:
                y0, y1, x0, x1 = S.y0, S.y1, S.x0, S.x1
            if y1 <= y0 or x1 <= x0:
                self.patch.append(None)
                continue
            self.patch.append((y0, y1, x0, x1, np.where(owner[y0:y1, x0:x1] == i, self.hard[y0:y1, x0:x1], 0)
                               .astype(F32)))
        # ---- model sheet (light table) + stroke-order numerals
        teh = np.zeros((h, w), F32)
        self.labels = []
        used = set()
        for i, S in enumerate(self.strokes):
            if S.tx.size < 2:
                continue
            rs.polyline(teh, np.stack([S.tx, S.ty], 1), 0.75 if STROKES[i].kanji else 0.5, mode="max")
            if STROKES[i].kanji:
                c = int(round((S.tx[0] - 0.9 * self.RV / asp) / sx - 0.5))
                r = int(round((S.ty[0] - 0.7 * self.RV) / sy - 0.5))
                lab = str(STROKES[i].index + 1)
                if (r, c) not in used and 1 <= r < h // sy - 1:
                    used.update({(r, c), (r, c + 1)})
                    self.labels.append((c, r, lab, (c + 0.5) * sx / w))
        self.tehon = teh
        # ---- crack network, decay noise
        ys, xs = np.nonzero(hard > 0.3)
        f1, f2, _ = nz.worley2(xs * asp / self.shard, ys / self.shard, seed=seed + 11)
        crack = np.zeros((h, w), bool)
        crack[ys, xs] = (f2 - f1) < 0.12
        self.crack = crack
        gy, gx = np.mgrid[0:h, 0:w].astype(F32)
        ix, iy = self.impact
        self.crack_dist = np.sqrt(((gx + 0.5 - ix) * asp) ** 2 + (gy + 0.5 - iy) ** 2).astype(F32)
        qx, qy = self.seal_centre
        self.seal_dist = np.sqrt(((gx + 0.5 - qx) * asp) ** 2 + (gy + 0.5 - qy) ** 2).astype(F32)
        self.blob = (0.62 * self._lowres_noise(2.6, 21) + 0.38 * self._lowres_noise(1.1, 22)).astype(F32)
        self.fine = rng.random((h, w), dtype=F32)
        self._particles()

    # ----------------------------------------------------------------- layout
    def _layout(self):
        w, h, asp, sy = self.w, self.h, self.asp, self.sy
        Wp = w * asp
        top = bot = 2.0 * sy
        side = max(1.5 * sy, 0.02 * Wp)
        aw, ah = Wp - 2 * side, h - top - bot
        best = None
        for portrait in (False, True):
            place, seal, bb, centre, impact = _canon(portrait)
            cw, ch = bb[2] - bb[0], bb[3] - bb[1]
            g = min(aw / cw, ah / ch) * (0.93 if portrait else 1.0)
            if best is None or g > best[0]:
                best = (g, portrait, place, seal, bb, centre, impact)
        g, portrait, place, seal, bb, centre, impact = best
        g = max(g, 8.0)
        cw, ch = bb[2] - bb[0], bb[3] - bb[1]
        self.g, self.portrait, self.place = g, portrait, place
        self.ox = side + (aw - cw * g) * 0.5 - bb[0] * g     # physical px
        self.oy = top + (ah - ch * g) * 0.5 - bb[1] * g
        self.seal_box = seal
        self.centre = self.to_px(*centre)
        self.impact = self.to_px(*impact)
        self.shard = max(0.065 * g, 3.0)

    def to_px(self, X, Y):
        return (self.ox + np.asarray(X) * self.g) / self.asp, self.oy + np.asarray(Y) * self.g

    def _lowres_noise(self, scale, seed):
        h, w = self.h, self.w
        hy, hx = (h + 1) // 2, (w + 1) // 2
        gy, gx = np.mgrid[0:hy, 0:hx].astype(F32)
        n = nz.value2(gx * 2 * self.asp / scale, gy * 2 / scale, seed=seed)
        return np.repeat(np.repeat(n, 2, 0), 2, 1)[:h, :w]

    # ----------------------------------------------------------------- stroke
    def _stroke(self, i, st, rng):
        asp, g = self.asp, self.g
        X0, Y0, s = self.place[st.glyph]
        P = st.pts
        (ux, px_), (uy, py_) = self.maps[st.glyph]
        x = np.interp(P[:, 0], ux, px_)
        y = np.interp(P[:, 1], uy, py_)
        if st.kanji:
            RH, RV = self.RH, self.RV
        else:
            RH = RV = self.RK
        E = 0.0
        if st.kanji and st.code in ENTRY:
            E = 0.72 * RV
            dxe, dye = (-0.42, -0.58) if st.code != "P" else (-0.15, -0.72)
            x = np.r_[x[0] + dxe * E / asp, x]
            y = np.r_[y[0] + dye * E, y]
        Q, sl = _resample(np.stack([x * asp, y], 1), 1.2)
        L = float(sl[-1])
        r = _radius(st.code, sl, L, E, RH, RV, st.cfrac)
        u = sl / max(L, 1e-6)
        x, y = Q[:, 0] / asp, Q[:, 1]
        S = Stroke()
        S.R = RV
        flick = st.code in FLICK
        pad = 3.6 * RV if flick else 0.0
        x0, y0, alpha, arr, vv = _rast(x, y, r, u, asp, self.w, self.h, pad)
        S.x0, S.y0 = x0, y0
        S.y1, S.x1 = y0 + alpha.shape[0], x0 + alpha.shape[1]
        S.tx, S.ty, S.tr = x.astype(F32), y.astype(F32), r.astype(F32)
        if not alpha.size:
            S.ink = S.tarr = S.alpha = alpha
            return S
        seed = 1000 + i * 17
        uu = np.clip(arr, 0.0, 1.0)
        rmean = float(np.mean(r))
        nh = int(np.clip(round(2.0 * rmean / 2.6), 1, 8))
        hair = np.clip(((vv + 1.0) * 0.5 * nh).astype(np.int64), 0, nh - 1)
        edge = np.abs((np.arange(nh) + 0.5) / nh * 2 - 1)
        theta = (0.5 + 0.6 * rng.random(nh)) * (1.0 - 0.4 * edge)
        dk = (0.18 + 0.5 * min(L / (30.0 * rmean + 1e-3), 1.0)) * (1.45 if st.code in SWEEP else 1.0)
        dry = (INK_D0[i] + dk * uu ** 1.6) * (1.0 if st.kanji else 0.45)
        streak = nz.value1(uu * L / 5.0 + hair * 13.71, seed=seed) - 0.5
        gap = (dry + 0.4 * streak) > theta[hair]
        ink = alpha * (0.94 + 0.05 * rng.random()) * np.where(gap, 0.3, 1.0)
        if st.code in ("H", "V", "HZ", "D"):
            ink = ink * (1.0 + 0.08 * _ss(0.85, 1.0, uu))
        if flick and rng.random() < 0.85:
            bh, bw = alpha.shape
            gx = (np.arange(x0, x0 + bw, dtype=F32) + 0.5)[None, :]
            gy = (np.arange(y0, y0 + bh, dtype=F32) + 0.5)[:, None]
            k = min(4, len(x) - 1)
            ddx, ddy = (x[-1] - x[-1 - k]) * asp, y[-1] - y[-1 - k]
            dn = math.hypot(ddx, ddy) or 1.0
            ddx, ddy = ddx / dn, ddy / dn
            for _ in range(int(rng.integers(1, 4))):
                dist = RV * (1.0 + 2.4 * rng.random())
                sp = rng.normal(0.0, 0.35)
                cdx = ddx * math.cos(sp) - ddy * math.sin(sp)
                cdy = ddx * math.sin(sp) + ddy * math.cos(sp)
                rr = max(RV * (0.18 + 0.3 * rng.random()), 0.7)
                d2 = np.sqrt(((gx - x[-1] - cdx * dist / asp) * asp) ** 2 + (gy - y[-1] - cdy * dist) ** 2)
                drop = np.clip(rr + 0.5 - d2, 0.0, 1.0) * 0.95
                m = drop > 0
                ink = np.where(m, np.maximum(ink, drop), ink)
                alpha = np.maximum(alpha, drop)
                arr = np.where(m & (arr > 8), 1.0, arr)
        S.ink = ink.astype(F32)
        S.alpha = alpha.astype(F32)
        S.tarr = np.where(arr > 8, 9.0, _p_of_u(arr, st.code)).astype(F32)
        return S

    # ------------------------------------------------------------------- seal
    def _seal(self, rng):
        """Hakubun seal: a toner block with 力 carved out, built on the cell grid
        so the carving maps to clean blank cells."""
        asp, sx, sy = self.asp, self.sx, self.sy
        X0, Y0, q = self.seal_box
        qx0, qy0 = self.to_px(X0, Y0)
        C = max(int(round(q * self.g / asp / sx)), 5)
        Rr = max(int(round(q * self.g / sy)), 4)
        cy, cx = np.mgrid[0:Rr, 0:C].astype(np.float64)
        Wp, Hp = C * sx * asp, Rr * sy
        allp = np.concatenate([st.pts for st in SEAL_DEFS])
        b0, b1 = allp.min(0), allp.max(0)
        span = max(b1[0] - b0[0], b1[1] - b0[1])
        kx = 0.78 * (Wp - 2 * sx * asp) / (b1[0] - b0[0])
        ky = 0.80 * (Hp - 2 * sy) / (b1[1] - b0[1])
        offx = (Wp - (b1[0] - b0[0]) * kx) * 0.5
        offy = (Hp - (b1[1] - b0[1]) * ky) * 0.5
        hy = offy + (41.0 - b0[1]) * ky                    # 力's horizontal on a row centre
        offy += (math.floor(hy / sy) + 0.5) * sy - hy
        carve = np.zeros((Rr, C), bool)
        for st in SEAL_DEFS:                               # cell-occupancy raster: 1-cell lines
            ci = np.floor((offx + (st.pts[:, 0] - b0[0]) * kx) / (sx * asp)).astype(np.int64)
            ri = np.floor((offy + (st.pts[:, 1] - b0[1]) * ky) / sy).astype(np.int64)
            ok = (ci > 0) & (ci < C - 1) & (ri > 0) & (ri < Rr - 1)
            carve[ri[ok], ci[ok]] = True
        if Rr >= 9:
            carve[:, 1:] |= carve[:, :-1]
        field = 0.86 + 0.14 * nz.value2(cx * 0.7, cy * 0.7, seed=92)
        edge = (cx == 0) | (cx == C - 1) | (cy == 0) | (cy == Rr - 1)
        chew = edge & (nz.rand2(cx.astype(np.int64), cy.astype(np.int64), seed=93) < 0.25)
        cells = np.where(carve, 0.03, field * np.where(chew, 0.45, 1.0))
        cells[0, 0] = cells[0, -1] = cells[-1, 0] = cells[-1, -1] = 0.0
        self.seal_img = np.repeat(np.repeat(cells, sy, 0), sx, 1).astype(F32)
        sxi = int(round(qx0 / sx)) * sx
        syi = int(round(qy0 / sy)) * sy
        self.seal_xy = (sxi, syi)
        self.seal_centre = (sxi + C * sx * 0.5, syi + Rr * sy * 0.5)

    def stamp_seal(self, lum, scale, v=1.0):
        img = self.seal_img
        H, W = img.shape
        sx0, sy0 = self.seal_xy
        cx, cy = sx0 + W * 0.5, sy0 + H * 0.5
        hw, hh = W * 0.5 * scale, H * 0.5 * scale
        x0, x1 = max(int(math.floor(cx - hw)), 0), min(int(math.ceil(cx + hw)), lum.shape[1])
        y0, y1 = max(int(math.floor(cy - hh)), 0), min(int(math.ceil(cy + hh)), lum.shape[0])
        if x0 >= x1 or y0 >= y1:
            return
        xs = ((np.arange(x0, x1) + 0.5 - cx) / scale + W * 0.5).astype(np.int64)
        ys = ((np.arange(y0, y1) + 0.5 - cy) / scale + H * 0.5).astype(np.int64)
        okx, oky = (xs >= 0) & (xs < W), (ys >= 0) & (ys < H)
        patch = np.zeros((y1 - y0, x1 - x0), F32)
        patch[np.ix_(oky, okx)] = img[np.ix_(ys[oky], xs[okx])]
        sub = lum[y0:y1, x0:x1]
        np.maximum(sub, patch * v, out=sub)

    # -------------------------------------------------------------- particles
    def _particles(self):
        R = _riot_canon(self.portrait)
        self.R = R
        asp = self.asp
        j, u, v = R["j"], R["u"], R["v"]
        hx = np.empty(R["n"], F32)
        hy = np.empty(R["n"], F32)
        for i, S in enumerate(self.strokes):
            m = j == i
            if not m.any():
                continue
            n = S.tx.size
            if n < 2:
                hx[m], hy[m] = self.to_px(R["X0"][m], R["Y0"][m])
                continue
            k = u[m] * (n - 1)
            i0 = np.minimum(k.astype(np.int64), n - 2)
            f = k - i0
            x = S.tx[i0] + (S.tx[i0 + 1] - S.tx[i0]) * f
            y = S.ty[i0] + (S.ty[i0 + 1] - S.ty[i0]) * f
            r = S.tr[i0] + (S.tr[i0 + 1] - S.tr[i0]) * f
            tx = (S.tx[i0 + 1] - S.tx[i0]) * asp
            ty = S.ty[i0 + 1] - S.ty[i0]
            tn = np.hypot(tx, ty) + 1e-6
            off = v[m] * r * 0.85
            hx[m] = x - ty / tn * off / asp
            hy[m] = y + tx / tn * off
        m = j == NS
        hx[m], hy[m] = self.to_px(R["X0"][m], R["Y0"][m])
        self.hx, self.hy = hx, hy
        x0, y0 = self.to_px(R["X0"], R["Y0"])
        self.dhx = (hx - x0).astype(F32)
        self.dhy = (hy - y0).astype(F32)
        lit = float((self.hard > 0.45).sum())
        self.pw = max(lit / R["n"], 0.6)
        # return delay: stroke order (kanji, kana, then the seal)
        self.delay = (np.minimum(j, NS) / NS * 1.7).astype(F32)


_CACHE = {}


def _assets(w, h, asp, sx, sy, seed):
    key = (w, h, round(asp, 4), sx, sy, seed)
    a = _CACHE.get(key)
    if a is None:
        if len(_CACHE) > 2:
            _CACHE.clear()
        a = Assets(w, h, asp, sx, sy, seed)
        _CACHE[key] = a
    return a


# ---------------------------------------------------------------------------
class Plate(Scene):
    NAME = "bodo"
    PLATE = "IV"
    TITLE = "BODO"
    SUBTITLE = "riot, in japanese"
    DURATION = CYCLE
    SX, SY = 2, 4
    XEROX = {"vignette": 0.22, "grain": 0.045}

    def __init__(self, seed=0):
        super().__init__(seed)
        self.A = None
        self._canvas = None
        self._cn = 0
        self._ccyc = -1

    def setup(self, f):
        self.A = _assets(f.w, f.h, f.aspect, f.sx, f.sy, self.seed)
        self._canvas = np.zeros((f.h, f.w), F32)
        self._cn = 0
        self._ccyc = -1

    def reset(self):
        self._cn = 0
        self._ccyc = -1

    # ------------------------------------------------------------ writing
    def _done_canvas(self, tau, cyc, upto=None):
        A = self.A
        n = int(np.searchsorted(SCHED[:, 1], tau, side="right")) if upto is None else upto
        if cyc != self._ccyc or n < self._cn:
            self._canvas.fill(0.0)
            self._cn = 0
            self._ccyc = cyc
        while self._cn < n:
            S = A.strokes[self._cn]
            if S.ink.size:
                sub = self._canvas[S.y0:S.y1, S.x0:S.x1]
                np.maximum(sub, S.ink, out=sub)
            self._cn += 1
        return n

    def _write(self, lum, tau, cyc):
        A = self.A
        n = self._done_canvas(tau, cyc)
        lum[:] = self._canvas
        cur = n if (n < NS and SCHED[n, 0] <= tau) else None
        for k in range(max(n - 2, 0), n + (1 if cur is not None else 0)):
            S = A.strokes[k]
            if not S.ink.size:
                continue
            t0, t1 = SCHED[k]
            sub = lum[S.y0:S.y1, S.x0:S.x1]
            dep = t0 + S.tarr * (t1 - t0)
            if k == cur:
                p = (tau - t0) / max(t1 - t0, 1e-6)
                np.maximum(sub, np.where(S.tarr <= p, S.ink, 0.0), out=sub)
            age = tau - dep
            sub += (0.3 * np.exp(-np.maximum(age, 0.0) / 0.7) * (age >= 0) * S.alpha).astype(F32)
        if cur is not None:
            S = A.strokes[cur]
            p = (tau - SCHED[cur, 0]) / max(SCHED[cur, 1] - SCHED[cur, 0], 1e-6)
            self._brush(lum, S, _u_of_p(p, STROKES[cur].code), True)
        elif 0 < n < NS:
            Sp, Sn = A.strokes[n - 1], A.strokes[n]
            tp, tn = SCHED[n - 1, 1], SCHED[n, 0]
            q = (tau - tp) / max(tn - tp, 1e-3)
            if Sp.tx.size and Sn.tx.size and q < 1.0:
                x = Sp.tx[-1] + (Sn.tx[0] - Sp.tx[-1]) * q
                y = Sp.ty[-1] + (Sn.ty[0] - Sp.ty[-1]) * q - math.sin(math.pi * q) * A.g * 0.05
                self._brush_at(lum, x, y, A.RV * 0.6, 0.0, lifted=math.sin(math.pi * q))

    def _brush(self, lum, S, u, down):
        n = S.tx.size
        if n < 2:
            return
        k = min(max(u, 0.0), 1.0) * (n - 1)
        i0 = min(int(k), n - 2)
        f = k - i0
        x = float(S.tx[i0] + (S.tx[i0 + 1] - S.tx[i0]) * f)
        y = float(S.ty[i0] + (S.ty[i0 + 1] - S.ty[i0]) * f)
        r = float(S.tr[i0] + (S.tr[i0 + 1] - S.tr[i0]) * f)
        mdx = float(S.tx[i0 + 1] - S.tx[i0]) * self.A.asp
        mdy = float(S.ty[i0 + 1] - S.ty[i0])
        mn = math.hypot(mdx, mdy) or 1.0
        self._brush_at(lum, x, y, r, mdx / mn, lifted=0.0)

    def _brush_at(self, lum, x, y, r, mdx, lifted):
        """The brush: wet glint at the tip, hair bundle and shaft rising from it."""
        A = self.A
        asp = A.asp
        lift = lifted * A.g * 0.06
        rs.glow(lum, x, y - lift, max(r * 1.1, 1.5), 0.32 * (1.0 - 0.6 * lifted), aspect=asp)
        lean = 0.62 - 0.12 * mdx        # the handle leans up-right, clear of the wet stroke
        n = 7
        hl = A.g * 0.075
        for i in range(n):
            t = i / (n - 1)
            rr = max(r * (0.45 + 0.75 * math.sin(math.pi * min(t * 1.15, 1.0))), 0.8)
            cx = x + lean * t * hl / asp
            cy = y - lift - t * hl
            rs.disc(lum, cx, cy, rr * (1.0 - 0.35 * t), 1.15 - 0.2 * t, soft=1.0, aspect=asp)
        sx0 = x + lean * hl / asp
        sy0 = y - lift - hl
        Ls = A.g * 0.26
        rs.lines(lum, sx0, sy0, sx0 + lean * 0.6 * Ls / asp, sy0 - Ls, 1.0, mode="max", width=2)

    # ------------------------------------------------------------ the lamp
    def _lamp(self, lum, f, tau, labels=True):
        """Light-table: under the scan bar the model sheet shows through."""
        b = f.bar
        if b is None or not b.active or b.strength <= 0.05:
            return
        A = self.A
        w = lum.shape[1]
        u = (np.arange(w, dtype=F32) + 0.5) / w
        core, halo = b.profiles(u)
        prof = (core + 0.35 * halo) / max(b.strength, 1e-3)
        cols = np.nonzero(prof > 0.04)[0]
        if cols.size:
            c0, c1 = cols[0], cols[-1] + 1
            sub = lum[:, c0:c1]
            np.maximum(sub, A.tehon[:, c0:c1] * np.minimum(prof[None, c0:c1] * 3.0, 2.2), out=sub)
        if labels:
            for (c, r, s, uc) in A.labels:
                d = abs(uc - b.x) / max(b.width, 1e-3)
                if d < 2.6:
                    f.text(c + 1, r, " %s " % s, ink=float(1.0 - 0.25 * d / 2.6), align="right",
                           transparent=False)

    # ------------------------------------------------------------ the riot
    def _riot_xy(self, uu):
        """Particle pixel positions at riot time ``uu`` (seconds after the shatter)."""
        A, R = self.A, self.A.R
        KF = R["KF"]
        k = min(max(uu, 0.0), U_FLOW - 1e-3) * FLOW_HZ
        i0 = min(int(k), KF.shape[0] - 2)
        fr = k - i0
        X = KF[i0, 0] + (KF[i0 + 1, 0] - KF[i0, 0]) * fr
        Y = KF[i0, 1] + (KF[i0 + 1, 1] - KF[i0, 1]) * fr
        wr = _sf(U_RING0, U_RING1, uu)
        if wr > 0:
            cx, cy = R["centre"]
            phi = R["phi"] + 0.32 * max(uu - U_RING0, 0.0)
            rad = R["ring_r"] + R["roff"]
            dX, dY = X - cx, Y - cy
            rho = np.sqrt(dX * dX + dY * dY)
            ang = np.arctan2(dY, dX)
            d = (phi - ang + math.pi) % TAU - math.pi
            ang = ang + d * wr
            rho = rho + (rad - rho) * wr
            X = cx + rho * np.cos(ang)
            Y = cy + rho * np.sin(ang)
        x, y = A.to_px(X, Y)
        e = 1.0 - _sf(0.0, 0.7, uu)
        if e > 0:
            x = x + A.dhx * e
            y = y + A.dhy * e
        return x, y, wr

    def _riot(self, lum, f, tau):
        A, R = self.A, self.A.R
        asp = A.asp
        uu = tau - T_SHATTER
        x, y, wr = self._riot_xy(uu)
        xp, yp, _ = self._riot_xy(uu - 0.06)
        landed = None
        if tau > T_RETURN0:
            q = np.clip((tau - T_RETURN0 - A.delay) / 0.6, 0.0, 1.0)
            e = q * q * (3 - 2 * q)
            qp = np.clip((tau - 0.06 - T_RETURN0 - A.delay) / 0.6, 0.0, 1.0)
            ep = qp * qp * (3 - 2 * qp)
            arc = np.sin(np.pi * e) * A.g * 0.12 * (R["rnd"] - 0.5)
            x = x + (A.hx - x) * e + arc / asp
            y = y + (A.hy - y) * e - np.abs(arc) * 0.5
            xp = xp + (A.hx - xp) * ep
            yp = yp + (A.hy - yp) * ep
            landed = q >= 1.0
        b = np.where(R["rb"] > 0, 1.0, 1.0 - wr).astype(F32) * A.pw
        # light pressure of the scan bar
        bar = f.bar
        if bar is not None and bar.active and bar.strength > 0.05:
            up = x / A.w
            d = bar.x - up
            push = np.where(d > -0.01, np.exp(-np.maximum(d, 0.0) / 0.07), 0.0) * (0.05 * A.w * bar.strength)
            x = x + push
            xp = xp + push * 0.6
            b = b * (1.0 + 1.5 * np.exp(-((up - bar.x) / 0.04) ** 2))
        if landed is not None:
            b = np.where(landed, 0.0, b)
        acc = np.zeros(lum.shape, F32)
        rs.splat(acc, x, y, b, mode="add")
        if uu > 0.08:
            sel = slice(0, None, 3)
            rs.lines(acc, xp[sel], yp[sel], x[sel], y[sel], (0.5 * b[sel]).astype(F32), mode="add", aa=False)
        lum += 1.0 - np.exp(-1.6 * acc)
        if landed is not None:      # strokes that are home again are drawn from the hard copy
            js = R["j"]
            done = np.ones(NS + 1, bool)
            np.logical_and.at(done, js, landed)
            fl = np.clip(tau - T_RETURN0 - np.arange(NS + 1) / NS * 1.7 - 0.6, 0.0, 9.0)
            for i in np.nonzero(done)[0]:
                P = A.patch[i]
                if P is not None:
                    y0, y1, x0, x1, img = P
                    sub = lum[y0:y1, x0:x1]
                    np.maximum(sub, img * (1.0 + 0.6 * math.exp(-fl[i] * 6.0)), out=sub)
        # shockwave + ink burst at the shatter
        if 0.0 <= uu < 1.0:
            ix, iy = A.impact
            rad = A.g * (0.06 + 1.4 * uu ** 0.7)
            th = np.linspace(0, TAU, 180)
            rs.polyline(lum, np.stack([ix + np.cos(th) * rad / asp, iy + np.sin(th) * rad], 1),
                        0.9 * (1.0 - uu) ** 1.5, closed=True, mode="max")
            rs.disc(lum, ix, iy, A.g * 0.05 * (1.0 - uu), 1.3 * (1.0 - uu), soft=2.0, aspect=asp)

    # ------------------------------------------------------------ decay
    def _decay(self, lum, f, tau):
        A = self.A
        p = (tau - T_DECAY0) / (T_DECAY1 - T_DECAY0)
        steps = 6
        gen = min(int(p * steps), steps - 1)
        local = p * steps - gen
        img = A.hard if gen < 1 else rs.box_blur(A.hard, 1)
        thr = 0.06 + 0.15 * gen + 0.03 * gen * gen
        keep = A.blob > thr * (0.85 + 0.3 * A.fine)
        out = np.where(keep, np.clip((img - 0.25) * (2.5 + gen), 0, 1), 0.0).astype(F32)
        out = rs.shift(out, gen // 2, 0)
        fade = 1.0 - _sf(0.86, 1.0, p)
        flash = 0.35 * math.exp(-local * 9.0) if gen > 0 else 0.0
        lum += out * fade * (1.0 + flash)
        b = f.bar
        if b is not None and b.active and b.strength > 0.05:   # the lamp re-reads the master
            u = (np.arange(lum.shape[1], dtype=F32) + 0.5) / lum.shape[1]
            core, _ = b.profiles(u)
            wgt = np.clip(core / max(b.strength, 1e-3) * 1.3, 0, 1)[None, :]
            np.maximum(lum, A.hard * wgt * 0.9, out=lum)
        f.fx["grain"] = 0.05 + 0.05 * gen
        f.fx["dropout"] = 0.012 + 0.03 * gen
        if gen >= 3:
            f.fx["posterize"] = 5
        if gen >= 1:
            f.fx["jitter"] = 2.0 + gen

    # ------------------------------------------------------------ misc
    @staticmethod
    def _shake(tau):
        amp = 0.0
        for t0, a, k in ((T_SEAL, 3.5, 6.0), (T_SHATTER, 6.0, 3.0), (T_RETURN1 - 0.05, 4.0, 6.0)):
            if tau >= t0:
                amp += a * math.exp(-(tau - t0) * k)
        if T_TENSE < tau < T_SHATTER:
            amp += 1.8 * _sf(T_TENSE, T_SHATTER, tau)
        if amp < 0.35:
            return 0, 0
        fr = int(tau * 30)
        dx = (float(nz.rand2(fr, 1, 77)) - 0.5) * 2 * amp
        dy = (float(nz.rand2(fr, 2, 77)) - 0.5) * 1.2 * amp
        return int(round(dx)), int(round(dy))

    def _seal_spatter(self, lum, uu):
        A = self.A
        cx, cy = A.seal_centre
        q = SEAL_Q * A.g
        rng = np.random.default_rng(1234)
        n = 16
        a = rng.random(n) * TAU
        dist = (0.55 + 0.9 * rng.random(n)) * q * (0.4 + 0.6 * min(uu / 0.1, 1.0))
        rr = (0.5 + 1.2 * rng.random(n)) * max(A.g / 140.0, 0.7)
        for i in range(n):
            rs.disc(lum, cx + math.cos(a[i]) * dist[i] / A.asp, cy + math.sin(a[i]) * dist[i] * 0.8,
                    float(rr[i]), 0.9 * (1.0 - uu / 0.7), aspect=A.asp)

    def _flakes(self, lum, tau):
        A = self.A
        p = _sf(T_TENSE, T_SHATTER, tau)
        n = A.hx.size
        k = int(30 + 330 * p)
        sel = slice(0, min(k * 13, n), 13)
        r = A.R["rnd"][sel]
        life = (tau * (0.6 + r) + r * 13.0) % 1.0
        x = A.hx[sel] + (np.sin(r * 40 + tau * 3) * 2.0 + life * 6.0 * (r - 0.5)) / A.asp
        y = A.hy[sel] - life * A.g * 0.12 * (0.5 + r)
        rs.splat(lum, x, y, (1.0 - life) * 0.9 * p, mode="max")

    # ------------------------------------------------------------ render
    def render(self, f, t):
        A = self.A
        cyc = int(t // CYCLE)
        tau = t - cyc * CYCLE
        lum = f.lum
        if tau < T_WRITE0 or tau >= T_DECAY1:
            self._lamp(lum, f, tau, labels=False)
        elif tau < T_SEAL - 0.16:
            self._write(lum, tau, cyc)
            self._lamp(lum, f, tau)
        elif tau < T_SHATTER:
            self._done_canvas(tau, cyc, NS)
            us = tau - T_SEAL
            if us < 0.0:              # the seal hovers, out of focus, then drops
                lum[:] = A.strokes_soft
                A.stamp_seal(lum, 1.0 + 0.6 * (-us / 0.16) ** 2, 0.35)
            else:
                R0 = (us - 0.04) / 0.5 * A.g * 2.4
                if R0 < A.g * 2.4:
                    m = A.seal_dist < R0
                    lum[:] = np.where(m, A.hard, A.soft)
                    if R0 > 0:
                        ring = np.abs(A.seal_dist - R0) < 2.0
                        lum[ring & (A.soft > 0.2)] *= 1.6
                else:
                    lum[:] = A.hard
                if us < 0.7:
                    self._seal_spatter(lum, us)
                    lum += A.hard * (0.5 * math.exp(-us * 9.0))
                if tau > T_TENSE:
                    self._flakes(lum, tau)
                    f.fx["jitter"] = 1.0 + 4.0 * _sf(T_TENSE, T_SHATTER, tau)
                if tau > T_CRACK:
                    pr = (tau - T_CRACK) / (T_SHATTER - T_CRACK)
                    lum[A.crack & (A.crack_dist < A.g * 2.4 * pr ** 0.8)] = 0.0
                    rs.glow(lum, A.impact[0], A.impact[1], A.g * 0.05 * (1 + pr), 0.7 * pr, aspect=A.asp)
            self._lamp(lum, f, tau)
        elif tau < T_RETURN1 + 0.02:
            self._riot(lum, f, tau)
            f.fx["jitter"] = 3.0
        elif tau < T_DECAY0:
            lum += A.hard * (1.0 + 0.7 * math.exp(-(tau - T_RETURN1) * 6.0))
            self._lamp(lum, f, tau, labels=False)
        else:
            self._decay(lum, f, tau)
        dx, dy = self._shake(tau)
        if dx or dy:
            lum[:] = rs.shift(lum, dx, dy)
