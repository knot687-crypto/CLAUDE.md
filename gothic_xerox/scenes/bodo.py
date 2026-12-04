"""PLATE IV -- 暴動 (BODO): riot, in Japanese.

The word 暴動 (bo-do, "riot") is written live with a calligraphy brush in the
correct stroke order, signed with ライオット (the katakana loan-word "riot")
and sealed with a carved hanko of 力 (chikara, "force").  The copier then
photocopies the sheet into hard toner -- and the copy riots: it cracks,
shatters, is whipped into a vortex that closes like an ensō, slams back
together, and finally decays copy-of-a-copy into black.

Storyboard (40 s loop, cycle time tau)
--------------------------------------
 0.0 -  0.8  black sheet.
 0.8 - 12.6  暴 (15 strokes) then 動 (11 strokes) written stroke by stroke;
             the wet brush tip glints, fresh ink shines then dries, long fast
             strokes run dry into kasure streaks, flicks throw droplets.
12.8 - 14.9  ライオット brushed small in a vertical signature column.
15.0 - 15.8  the 力 hanko seal thuds in (overshoot, shake, spatter).
17.0 - 19.4  the copier's scan bar sweeps the sheet; behind it the brush
             work hardens into binary toner (bleed, mottling, pinholes).
19.4 - 22.0  pressure builds: tremor, misregistration, toner flakes lift.
22.0 - 22.6  cracks race out from the impact point.
22.6 - 29.6  RIOT: rigid shards explode and spin, dissolve into a swirling
             vortex of toner (coherent travelling waves + differential
             rotation) that organises into an ensō ring with a dry tail.
29.6 - 32.4  the ring collapses; every particle flies home; lock-in thud.
33.2 - 38.4  generation loss: each re-copy erodes, bleeds and slips the
             image until it dissolves into black.  Loop.
Every scan-bar pass is answered: under the lamp the soft ink reads as hard
copy, flying toner is shoved by the light, and the bar *is* the copy pass.

Technique
---------
* Stroke geometry: KanjiVG cubic Béziers (see _bodo_strokes.py, CC BY-SA 3.0)
  resampled by arc length; corners/hooks found from the turning angle.
* Brush: width profiles per stroke type (press-in "kihitsu", tome stops,
  harai sweeps, hane hooks, swelling dots, shoulder presses at turns) with a
  slow wobble; each stroke is rasterised once per canvas size into bbox-local
  maps of soft coverage, *first-arrival arc length* and across-stroke offset,
  so a partially written stroke is just ``arrival <= u(t)`` plus the round
  tip stamp.  Bristle bundles run dry against an ink-load model (re-dipped
  every few strokes) giving kasure streaks; flick strokes bake droplets.
* The riot is closed-form in time (seekable, deterministic): shards (Worley
  cells of the toner) follow exponential explosions with spin, then blend into
  a vortex field and an ensō target ring, then ease back home.
* Japanese never touches the character grid as text -- it is all light.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import noise as nz
from ..engine import raster as rs
from ..engine.mathx import ease_in_out, smoothstep
from ..engine.scene import Scene
from ._bodo_strokes import GLYPHS

F32 = np.float32
TAU2 = 2.0 * math.pi

CYCLE = 40.0
T_WRITE0, T_WRITE1 = 0.8, 12.6
T_KANA0, T_KANA1 = 12.8, 14.9
T_SEAL = 15.0
T_COPY, T_COPY_DUR = 17.0, 2.4
T_HOLD = T_COPY + T_COPY_DUR
T_CRACK = 22.0
T_SHATTER = 22.6
T_RETURN0, T_RETURN1 = 29.6, 32.4
T_DECAY0, T_DECAY1 = 33.2, 38.4

KANJI_W = 3.55     # base brush radius for kanji, KanjiVG units (box = 109)
KANA_W = 7.0       # base brush radius for the small katakana
PARTICLE_CAP = 14000


def _ss(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0 if e1 != e0 else 1e-6), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


# ---------------------------------------------------------------------------
# stroke geometry (size independent, computed once per process)
# ---------------------------------------------------------------------------
class StrokeDef:
    __slots__ = ("code", "pts", "s", "L", "corners", "glyph", "index")

    def __init__(self, code, flat, glyph, index, step=0.5):
        self.code = code
        self.glyph = glyph
        self.index = index
        a = np.asarray(flat, dtype=np.float64)
        parts = [a[0:2][None, :]]
        p0 = a[0:2]
        for j in range(2, len(a), 6):
            c1, c2, p1 = a[j:j + 2], a[j + 2:j + 4], a[j + 4:j + 6]
            ln = np.linalg.norm(c1 - p0) + np.linalg.norm(c2 - c1) + np.linalg.norm(p1 - c2)
            n = max(int(math.ceil(ln / 0.25)), 2)
            t = np.linspace(0.0, 1.0, n + 1)[1:, None]
            mt = 1.0 - t
            parts.append(mt ** 3 * p0 + 3 * mt * mt * t * c1 + 3 * mt * t * t * c2 + t ** 3 * p1)
            p0 = p1
        P = np.concatenate(parts)
        seg = np.hypot(*np.diff(P, axis=0).T)
        keep = np.r_[True, seg > 1e-9]
        P = P[keep]
        d = np.r_[0.0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
        L = float(d[-1])
        n = max(int(math.ceil(L / step)), 2)
        s = np.linspace(0.0, L, n + 1)
        self.pts = np.stack([np.interp(s, d, P[:, 0]), np.interp(s, d, P[:, 1])], 1)
        self.s = s
        self.L = L
        self.corners = self._find_corners()

    def _find_corners(self):
        p = self.pts
        if len(p) < 9:
            return []
        dv = np.diff(p, axis=0)
        ang = np.unwrap(np.arctan2(dv[:, 1], dv[:, 0]))
        w = 4
        turn = np.zeros(len(ang))
        turn[w:-w] = ang[2 * w:] - ang[:-2 * w]
        mag = np.abs(turn)
        out = []
        i = 0
        while i < len(mag):
            if mag[i] > 0.95:
                j = i
                while j + 1 < len(mag) and mag[j + 1] > 0.95:
                    j += 1
                k = i + int(np.argmax(mag[i:j + 1]))
                out.append(float(self.s[min(k + 1, len(self.s) - 1)]))
                i = j + 1
            else:
                i += 1
        return out

    def width(self, s, W, seed):
        """Brush radius (KanjiVG units) along arc length ``s``."""
        L = self.L
        code = self.code
        a = 0.9 * W
        press_in = 0.62 + 0.62 * _ss(0.0, a, s) - 0.24 * _ss(a, 2.6 * a, s)
        tome = 1.0 + 0.10 * _ss(L - 2.4 * W, L - 0.6 * W, s)
        c0 = self.corners[0] if self.corners else None
        ch = self.corners[-1] if self.corners else None
        if code == "H":
            f = 0.80 * press_in * tome
        elif code == "V":
            f = 1.0 * press_in * tome
        elif code in ("HZ", "HZG", "HP") and c0 is not None:
            body = 0.80 + 0.20 * _ss(c0 - W, c0 + W, s)
            bump = 1.0 + 0.34 * np.exp(-((s - c0) / (0.9 * W)) ** 2)
            f = body * press_in * bump
            if code == "HZ":
                f = f * tome
            elif code == "HZG":
                hk = ch if (ch is not None and ch > c0 + 2 * W) else L - 2.5 * W
                f = f * (1.0 + 0.2 * np.exp(-((s - hk) / (0.8 * W)) ** 2)) * (1.0 - 0.88 * _ss(hk, L, s))
            else:  # HP: horizontal, shoulder, then a harai sweep
                f = f * (1.0 - 0.9 * _ss(c0 + 0.12 * (L - c0), L, s))
        elif code == "P":
            f = press_in * (1.0 - 0.93 * _ss(0.36 * L, L, s) ** 0.9)
        elif code == "N":
            f = (0.42 + 0.98 * _ss(0.0, 0.8 * L, s)) * (1.0 - 0.8 * _ss(0.84 * L, L, s))
        elif code == "VG":
            hk = ch if ch is not None else L - 2.5 * W
            f = press_in * (1.0 + 0.22 * np.exp(-((s - hk) / (0.8 * W)) ** 2)) * (1.0 - 0.9 * _ss(hk, L, s))
        elif code == "D":
            f = 0.38 + 0.94 * _ss(0.0, 0.9 * L, s)
        elif code == "T":
            f = (0.7 + 0.6 * _ss(0.0, 0.6 * a, s)) * (1.0 - 0.86 * _ss(0.2 * L, L, s))
        else:
            f = press_in
        wob = 1.0 + 0.12 * (nz.value1(s * 0.22 + seed * 7.31, seed=seed) - 0.5)
        return np.maximum(f * wob * W, 0.18 * W * 0.4)


def _stroke_defs():
    out = []
    for key in ("BO", "DO", "RA", "I", "O", "TSU", "TO"):
        for i, (code, flat) in enumerate(GLYPHS[key]):
            out.append(StrokeDef(code, flat, key, i))
    return out


STROKES = _stroke_defs()
# the seal carves 力 -- the right-hand component of 動 (its strokes 10 & 11)
SEAL_STROKES = [s for s in STROKES if s.glyph == "DO" and s.index in (9, 10)]


def _schedule():
    """(t0, t1) for every stroke, scaled into the writing windows."""
    kanji = [s for s in STROKES if s.glyph in ("BO", "DO")]
    kana = [s for s in STROKES if s.glyph not in ("BO", "DO")]

    def plan(strokes, speed, base, gap_base, t0, t1):
        times = []
        t = 0.0
        prev_end = None
        for st in strokes:
            if prev_end is not None:
                travel = float(np.hypot(*(st.pts[0] - prev_end)))
                gap = gap_base + travel / 520.0
                if st.index == 0:  # moving on to a new character: breathe
                    gap += 0.22
                t += gap
            dur = base + st.L / speed
            if st.code in ("P", "N", "T", "HP"):
                dur *= 0.85  # sweeps are thrown quickly
            times.append([t, t + dur])
            t += dur
            prev_end = st.pts[-1]
        total = t
        k = (t1 - t0) / total
        return [(t0 + a * k, t0 + b * k) for a, b in times]

    sched = plan(kanji, 150.0, 0.13, 0.09, T_WRITE0, T_WRITE1)
    sched += plan(kana, 260.0, 0.05, 0.05, T_KANA0, T_KANA1)
    return np.array(sched, dtype=np.float64)


SCHED = _schedule()
# brush re-dipped before these kanji strokes (indices into STROKES)
_DIPS = {0, 5, 9, 15, 20, 24, 26, 32}


def _ink_load():
    d0 = []
    last = 0
    for i in range(len(STROKES)):
        if i in _DIPS:
            last = i
        d0.append(0.08 * (i - last))
    return d0


INK_D0 = _ink_load()


# ---------------------------------------------------------------------------
# per-size assets
# ---------------------------------------------------------------------------
class Raster:
    """One stroke rasterised into its bbox."""

    __slots__ = ("y0", "y1", "x0", "x1", "ink", "arr", "alpha", "tip_x", "tip_y", "tip_r", "L")


def _rasterise(st, W, place, asp, h, w, seed, d0):
    """place(u, v) -> (x_px, y_px); scale = px per unit (vertical)."""
    ox, oy, sc = place
    s = st.s
    r_units = st.width(s, W, seed)
    px = ox + st.pts[:, 0] * sc / asp
    py = oy + st.pts[:, 1] * sc
    rpx = r_units * sc
    # resample to ~1 px segments
    step = max(int(round(1.0 / max(sc * 0.5, 1e-3))), 1)
    idx = np.unique(np.r_[np.arange(0, len(s), step), len(s) - 1])
    px, py, rpx, uu = px[idx], py[idx], rpx[idx], s[idx] / st.L
    pad = float(rpx.max()) / asp + 3.0
    x0 = max(int(math.floor(px.min() - pad)), 0)
    x1 = min(int(math.ceil(px.max() + pad)) + 1, w)
    pady = float(rpx.max()) + 3.0
    y0 = max(int(math.floor(py.min() - pady)), 0)
    y1 = min(int(math.ceil(py.max() + pady)) + 1, h)
    R = Raster()
    R.y0, R.y1, R.x0, R.x1 = y0, y1, x0, x1
    R.L = st.L
    if x0 >= x1 or y0 >= y1:
        R.ink = np.zeros((0, 0), F32)
        R.arr = np.zeros((0, 0), F32)
        R.alpha = np.zeros((0, 0), F32)
        R.tip_x, R.tip_y, R.tip_r = px, py, rpx
        return R
    gx = (np.arange(x0, x1, dtype=F32) + 0.5)[None, :]
    gy = (np.arange(y0, y1, dtype=F32) + 0.5)[:, None]
    shape = (y1 - y0, x1 - x0)
    alpha = np.zeros(shape, F32)
    arr = np.full(shape, 9.0, F32)
    vv = np.zeros(shape, F32)
    for i in range(len(px) - 1):
        ax, ay, bx, by = px[i], py[i], px[i + 1], py[i + 1]
        dx, dy = (bx - ax) * asp, by - ay
        l2 = dx * dx + dy * dy
        rx = (gx - ax) * asp
        ry = gy - ay
        if l2 < 1e-12:
            t = np.zeros(1, F32)
        else:
            t = np.clip((rx * dx + ry * dy) / l2, 0.0, 1.0)
        cx = rx - t * dx
        cy = ry - t * dy
        dist = np.sqrt(cx * cx + cy * cy)
        r = rpx[i] + t * (rpx[i + 1] - rpx[i])
        a = np.clip(r + 0.5 - dist, 0.0, 1.0)
        new = (a > 0.0) & (arr > 8.0)
        if np.any(new):
            u = uu[i] + t * (uu[i + 1] - uu[i])
            ln = math.sqrt(l2) if l2 > 1e-12 else 1.0
            side = (cy * dx - cx * dy) / ln if l2 > 1e-12 else cx
            v = side / np.maximum(r, 1e-3)
            arr = np.where(new, np.broadcast_to(u, shape), arr)
            vv = np.where(new, np.broadcast_to(v, shape), vv)
        np.maximum(alpha, a, out=alpha)
    # ---------------------------------------------------------------- ink
    rng = np.random.default_rng(seed)
    nh = 7
    hair = np.clip(((vv + 1.0) * 0.5 * nh).astype(np.int64), 0, nh - 1)
    edge = np.abs((np.arange(nh) + 0.5) / nh * 2 - 1)
    theta = (0.42 + 0.75 * rng.random(nh)) * (1.0 - 0.45 * edge)
    dk = 0.22 + 0.62 * min(st.L / 75.0, 1.0)
    u = np.clip(arr, 0.0, 1.0)
    dry = d0 + dk * u ** 1.7
    streak = nz.value1(u * st.L / 5.0 + hair * 13.71, seed=seed + 3) - 0.5
    gap = (dry + 0.38 * streak) > theta[hair]
    tone = 0.93 + 0.05 * rng.random()
    ink = alpha * tone * np.where(gap, 0.06, 1.0)
    # wet pooling where the brush stops
    if st.code in ("H", "V", "HZ", "D"):
        ink = ink * (1.0 + 0.07 * _ss(0.8, 1.0, u))
    # thrown droplets at the end of flicks / sweeps
    if st.code in ("P", "N", "T", "VG", "HZG", "HP") and rng.random() < 0.85:
        ex, ey = px[-1], py[-1]
        k = min(3, len(px) - 1)
        dirx, diry = (px[-1] - px[-1 - k]) * asp, py[-1] - py[-1 - k]
        dn = math.hypot(dirx, diry) or 1.0
        dirx, diry = dirx / dn, diry / dn
        base_r = float(rpx.max())
        for _ in range(int(rng.integers(1, 4))):
            dist = base_r * (1.2 + 3.2 * rng.random())
            spread = rng.normal(0.0, 0.35)
            cdx = dirx * math.cos(spread) - diry * math.sin(spread)
            cdy = dirx * math.sin(spread) + diry * math.cos(spread)
            cxp = ex + cdx * dist / asp
            cyp = ey + cdy * dist
            rr = base_r * (0.12 + 0.28 * rng.random())
            d2 = np.sqrt(((gx - cxp) * asp) ** 2 + (gy - cyp) ** 2)
            drop = np.clip(rr + 0.5 - d2, 0.0, 1.0) * 0.95
            m = drop > 0
            ink = np.where(m, np.maximum(ink, drop), ink)
            alpha = np.maximum(alpha, drop)
            arr = np.where(m & (arr > 8.0), 1.0, arr)
    R.ink = ink.astype(F32)
    R.arr = arr.astype(F32)
    R.alpha = alpha.astype(F32)
    R.tip_x, R.tip_y, R.tip_r = px.astype(F32), py.astype(F32), rpx.astype(F32)
    return R


class Assets:
    """Everything that depends on the canvas size."""

    def __init__(self, w, h, asp, sy, seed):
        self.w, self.h, self.asp = w, h, asp
        rng = np.random.default_rng(seed + 404)
        self._layout(w, h, asp, sy)
        # ---- strokes
        self.rasters = []
        for i, st in enumerate(STROKES):
            if st.glyph in ("BO", "DO"):
                place, W = self.place[st.glyph], KANJI_W
            else:
                place, W = self.place[st.glyph], KANA_W
            self.rasters.append(_rasterise(st, W, place, asp, h, w, seed * 1000 + i * 17 + 3, INK_D0[i]))
        soft = np.zeros((h, w), F32)
        for R in self.rasters:
            if R.ink.size:
                sub = soft[R.y0:R.y1, R.x0:R.x1]
                np.maximum(sub, R.ink, out=sub)
        self.strokes_soft = soft
        # ---- seal
        self._make_seal(rng)
        full = soft.copy()
        self._stamp_seal(full, 1.0)
        self.soft = full
        self.hard = self._harden(full, rng)
        # ---- crack network & decay noise
        ys, xs = rs.grid(h, w)
        cx, cy = self.impact
        f1, f2, _ = nz.worley2(xs * asp / self.shard, ys / self.shard, seed=seed + 11)
        self.crack_line = ((f2 - f1) < 0.13) & (self.hard > 0.3)
        self.crack_dist = np.sqrt(((xs - cx) * asp) ** 2 + (ys - cy) ** 2).astype(F32)
        self.noise_blob = (0.62 * nz.value2(xs * asp / 2.6, ys / 2.6, seed=seed + 21)
                           + 0.38 * nz.value2(xs * asp / 1.1, ys / 1.1, seed=seed + 22)).astype(F32)
        self.noise_fine = rng.random((h, w), dtype=F32)
        self._particles(rng)

    # ----------------------------------------------------------------- layout
    def _layout(self, w, h, asp, sy):
        Wp = w * asp
        top, bot = 2.2 * sy, 2.2 * sy
        avail_h = h - top - bot
        avail_w = Wp - 2.0 * max(2.0 * sy, 0.03 * Wp)
        g_h = min(avail_w / 2.36, avail_h / 1.03)
        g_v = min(avail_w / 1.32, avail_h / 2.08)
        self.vertical = g_v >= g_h * 0.97
        g = g_v if self.vertical else g_h
        self.g = g
        sc = g / 109.0
        k = 0.165 * g
        q = 0.215 * g
        self.place = {}
        if not self.vertical:
            total_w = 2.36 * g
            x0p = (Wp - total_w) * 0.5
            y0 = top + (avail_h - g) * 0.5
            self.place["BO"] = (x0p / asp, y0, sc)
            self.place["DO"] = ((x0p + 1.05 * g) / asp, y0, sc)
            kx = x0p + 2.17 * g
            ky = y0 + 0.02 * g
            seal_x, seal_y = kx + (k - q) * 0.5 + 0.02 * g, y0 + g - q
            comp = (x0p, y0, total_w, g)
        else:
            total_w = 1.32 * g
            x0p = (Wp - total_w) * 0.5
            y0 = top + (avail_h - 2.08 * g) * 0.5
            kxp = x0p
            self.place["BO"] = ((x0p + 0.32 * g) / asp, y0, sc)
            self.place["DO"] = ((x0p + 0.32 * g) / asp, y0 + 1.06 * g, sc)
            kx = kxp
            ky = y0 + 0.08 * g
            seal_x, seal_y = kx + (k - q) * 0.5, ky + 4.7 * k
            comp = (x0p, y0, total_w, 2.08 * g)
        ks = k / 109.0
        yy = ky
        for key in ("RA", "I", "O", "TSU", "TO"):
            if key == "TSU":
                # small tsu sits high and right in vertical writing
                self.place[key] = ((kx + 0.11 * k) / asp, yy - 0.26 * k, ks)
                yy += 0.72 * k
            else:
                self.place[key] = (kx / asp, yy, ks)
                yy += 0.92 * k
        self.seal_box = (seal_x / asp, seal_y, q / asp, q)  # px: x, y, w, h
        cxp, cyp, cw, ch = comp
        self.center = ((cxp + cw * 0.5) / asp, cyp + ch * 0.5)
        if self.vertical:
            self.impact = ((x0p + 0.82 * g) / asp, y0 + 1.03 * g)
        else:
            self.impact = ((x0p + 1.03 * g) / asp, y0 + 0.5 * g)
        self.shard = max(0.05 * g, 3.0)
        self.ring_r = 0.6 * min(ch, Wp * 0.9) if not self.vertical else 0.55 * cw * 1.6
        self.ring_r = min(self.ring_r, 0.47 * avail_h, 0.47 * Wp)

    # ------------------------------------------------------------------- seal
    def _make_seal(self, rng):
        x, y, sw, sh = self.seal_box
        W = max(int(math.ceil(sw)) + 2, 4)
        H = max(int(math.ceil(sh)) + 2, 4)
        img = np.zeros((H, W), F32)
        gy, gx = np.mgrid[0:H, 0:W].astype(F32) + 0.5
        u = (gx - 1.0) / max(sw, 1)
        v = (gy - 1.0) / max(sh, 1)
        # rounded square with chewed edges
        e = 0.06 + 0.035 * (nz.value2(gx * 0.7, gy * 0.7, seed=91) - 0.5)
        inside = (u > e) & (u < 1 - e) & (v > e) & (v < 1 - e)
        corner = np.minimum(np.minimum(u, 1 - u), np.minimum(v, 1 - v))
        mottle = 0.80 + 0.2 * nz.value2(gx * 0.45, gy * 0.45, seed=92)
        img[inside] = (0.95 * mottle)[inside]
        img[(corner < 0.02)] = 0.0
        # carve 力 (white-letter "hakubun" seal => dark lines in our negative)
        carve = np.zeros((H, W), F32)
        allx = np.concatenate([s.pts[:, 0] for s in SEAL_STROKES])
        ally = np.concatenate([s.pts[:, 1] for s in SEAL_STROKES])
        bx0, bx1, by0, by1 = allx.min(), allx.max(), ally.min(), ally.max()
        span = max(bx1 - bx0, by1 - by0)
        scale = 0.66 * min(sw * self.asp, sh) / span
        ox = 1.0 + (sw - (bx1 - bx0) * scale / self.asp) * 0.5 - bx0 * scale / self.asp
        oy = 1.0 + (sh - (by1 - by0) * scale) * 0.5 - by0 * scale
        lw = max(0.085 * min(sw * self.asp, sh), 1.1)
        for st in SEAL_STROKES:
            pts = np.stack([ox + st.pts[:, 0] * scale / self.asp, oy + st.pts[:, 1] * scale], 1)
            for d in np.linspace(-lw * 0.5, lw * 0.5, max(int(lw * 1.5), 2)):
                rs.polyline(carve, pts + [d / self.asp * 0.7, d * 0.7], 1.0, mode="max", aa=False)
        carve = rs.box_blur(carve, 1) > 0.18
        img[carve & inside] = 0.0
        # inner border line
        border = (np.abs(corner - 0.13) < 0.028) & inside
        img[border] *= 0.25
        self.seal_img = img
        self.seal_xy = (x - 1.0, y - 1.0)

    def _stamp_seal(self, lum, scale, dx=0.0, dy=0.0, alpha=1.0):
        img = self.seal_img
        H, W = img.shape
        sx, sy = self.seal_xy
        cx = sx + W * 0.5 + dx
        cy = sy + H * 0.5 + dy
        hw, hh = W * 0.5 * scale, H * 0.5 * scale
        x0 = max(int(math.floor(cx - hw)), 0)
        x1 = min(int(math.ceil(cx + hw)), lum.shape[1])
        y0 = max(int(math.floor(cy - hh)), 0)
        y1 = min(int(math.ceil(cy + hh)), lum.shape[0])
        if x0 >= x1 or y0 >= y1:
            return
        xs = ((np.arange(x0, x1) + 0.5 - cx) / scale + W * 0.5).astype(np.int64)
        ys = ((np.arange(y0, y1) + 0.5 - cy) / scale + H * 0.5).astype(np.int64)
        okx = (xs >= 0) & (xs < W)
        oky = (ys >= 0) & (ys < H)
        patch = np.zeros((y1 - y0, x1 - x0), F32)
        patch[np.ix_(oky, okx)] = img[np.ix_(ys[oky], xs[okx])]
        sub = lum[y0:y1, x0:x1]
        m = patch > 0.02
        sub[m] = sub[m] * (1 - alpha) + patch[m] * alpha
        # the carved strokes cut through whatever was beneath
        inside = np.zeros_like(m)
        inside[np.ix_(oky, okx)] = True
        cut = inside & ~m
        sub[cut] *= (1 - alpha * 0.0)

    # ----------------------------------------------------------------- harden
    def _harden(self, img, rng):
        b = rs.box_blur(img, 1)
        hard = np.clip((b - 0.30) * 6.5, 0.0, 1.0)
        n = nz.value2(*np.meshgrid(np.arange(img.shape[1]) * 0.9, np.arange(img.shape[0]) * 0.9), seed=55)
        hard = hard * (0.84 + 0.16 * n)
        pin = rng.random(img.shape) < 0.012
        hard[pin] *= 0.15
        return hard.astype(F32)

    # -------------------------------------------------------------- particles
    def _particles(self, rng):
        hard = self.hard
        ys, xs = np.nonzero(hard > 0.42)
        val = hard[ys, xs]
        n = ys.size
        if n > PARTICLE_CAP:
            pick = rng.choice(n, PARTICLE_CAP, replace=False)
            ys, xs, val = ys[pick], xs[pick], val[pick]
            self.p_weight = n / PARTICLE_CAP
        else:
            self.p_weight = 1.0
        hx = xs.astype(F32) + 0.5
        hy = ys.astype(F32) + 0.5
        asp = self.asp
        self.hx, self.hy, self.pv = hx, hy, val.astype(F32)
        # shards = worley cells of the toner
        _, _, cid = nz.worley2(hx * asp / self.shard, hy / self.shard, seed=7)
        _, sid = np.unique(cid, return_inverse=True)
        ns = int(sid.max()) + 1 if sid.size else 0
        cnt = np.maximum(np.bincount(sid, minlength=ns), 1)
        scx = (np.bincount(sid, weights=hx, minlength=ns) / cnt).astype(F32)
        scy = (np.bincount(sid, weights=hy, minlength=ns) / cnt).astype(F32)
        ix, iy = self.impact
        dx = (scx - ix) * asp
        dy = scy - iy
        dn = np.sqrt(dx * dx + dy * dy) + 1e-3
        spd = (0.55 + 0.9 * rng.random(ns)) * self.g * (0.7 + 0.5 * np.exp(-dn / self.g))
        ang = rng.normal(0.0, 0.35, ns)
        ux, uy = dx / dn, dy / dn
        vx = (ux * np.cos(ang) - uy * np.sin(ang)) * spd
        vy = (ux * np.sin(ang) + uy * np.cos(ang)) * spd - 0.25 * self.g * rng.random(ns)
        self.sid = sid
        self.scx, self.scy = scx, scy
        self.svx, self.svy = vx.astype(F32), vy.astype(F32)
        self.sw = (rng.normal(0.0, 1.0, ns) * 3.2).astype(F32)
        # coherent turbulence: a few travelling waves over the home position
        K = 5
        th = rng.random(K) * TAU2
        lam = self.g * (0.18 + 0.5 * rng.random(K))
        self.wk = np.stack([np.cos(th) / lam * TAU2, np.sin(th) / lam * TAU2], 1).astype(F32)
        self.wo = (0.6 + 1.4 * rng.random(K)).astype(F32)
        self.wp = (rng.random(K) * TAU2).astype(F32)
        self.wa = (self.g * (0.05 + 0.08 * rng.random(K))).astype(F32)
        # ensō ring targets: rank by angle around the centre
        cx, cy = self.center
        hang = np.arctan2(hy - cy, (hx - cx) * asp)
        order = np.argsort(hang, kind="stable")
        rank = np.empty(hx.size, np.int64)
        rank[order] = np.arange(hx.size)
        frac = (rank + 0.5) / max(hx.size, 1)
        gap = 0.42  # radians of open gap
        start = -math.pi * 0.62  # the brush lands at ~10 o'clock... sweeps clockwise on screen
        self.ring_phi = (start + frac * (TAU2 - gap)).astype(F32)
        thick = self.g * (0.12 * (1.0 - 0.55 * frac) + 0.025)
        rr = rng.random(hx.size)
        self.ring_off = ((rr - 0.5) * thick).astype(F32)
        # dry tail: bristle streaks thin out the end of the ring
        hairs = np.floor(rr * 8).astype(np.int64)
        hth = rng.random(8)
        dry = np.clip((frac - 0.55) / 0.45, 0, 1)
        self.ring_b = np.where(dry * 1.25 > hth[hairs] + 0.1 * rng.random(hx.size), 0.0, 1.0).astype(F32)
        self.ring_frac = frac.astype(F32)
        self.p_rand = rng.random(hx.size).astype(F32)
        # spatter droplets for the shatter burst
        nd = 90
        a = rng.random(nd) * TAU2
        self.drop_dir = np.stack([np.cos(a), np.sin(a)], 1).astype(F32)
        self.drop_spd = (self.g * (0.6 + 1.8 * rng.random(nd))).astype(F32)
        self.drop_r = (self.g * (0.004 + 0.012 * rng.random(nd))).astype(F32)


_CACHE = {}


def _assets(w, h, asp, sy, seed):
    key = (w, h, round(asp, 4), sy, seed)
    a = _CACHE.get(key)
    if a is None:
        if len(_CACHE) > 3:
            _CACHE.clear()
        a = Assets(w, h, asp, sy, seed)
        _CACHE[key] = a
    return a


def _copy_front(tau):
    """Scan-bar position (page fraction) during the scheduled copy pass --
    the same law as engine.xerox.Copier.update so both bars coincide."""
    p = min(max((tau - T_COPY) / T_COPY_DUR, 0.0), 1.0)
    e = p * p * (3 - 2 * p) * 0.35 + p * 0.65
    return -0.12 + 1.24 * e


# ---------------------------------------------------------------------------
class Plate(Scene):
    NAME = "bodo"
    PLATE = "IV"
    TITLE = "BODO"
    SUBTITLE = "riot, in japanese"
    DURATION = 40.0
    SX, SY = 2, 4
    XEROX = {"scan_period": 21.0, "vignette": 0.22, "scan_dur": T_COPY_DUR}

    def __init__(self, seed=0):
        super().__init__(seed)
        self.A = None
        self._canvas = None
        self._canvas_n = 0
        self._canvas_cycle = -1
        self._forced = False
        self._copier = None

    def setup(self, f):
        self.A = _assets(f.w, f.h, f.aspect, f.sy, self.seed)
        self._canvas = np.zeros((f.h, f.w), F32)
        self._canvas_n = 0
        self._canvas_cycle = -1

    def reset(self):
        self._canvas_n = 0
        self._canvas_cycle = -1
        if self._forced and self._copier is not None:
            self._copier.force_bar(None)
        self._forced = False

    # -------------------------------------------------------------- helpers
    def _strokes_canvas(self, tau, cyc):
        """Max-composite of all strokes finished by ``tau`` (incremental)."""
        A = self.A
        n_done = int(np.searchsorted(SCHED[:, 1], tau, side="right"))
        if cyc != self._canvas_cycle or n_done < self._canvas_n:
            self._canvas.fill(0.0)
            self._canvas_n = 0
            self._canvas_cycle = cyc
        while self._canvas_n < n_done:
            R = A.rasters[self._canvas_n]
            if R.ink.size:
                sub = self._canvas[R.y0:R.y1, R.x0:R.x1]
                np.maximum(sub, R.ink, out=sub)
            self._canvas_n += 1
        return n_done

    def _write(self, lum, tau, cyc):
        A = self.A
        n_done = self._strokes_canvas(tau, cyc)
        lum[:] = self._canvas
        # wet sheen on the freshest strokes, and the stroke being written
        k_cur = n_done if (n_done < len(STROKES) and SCHED[n_done, 0] <= tau) else None
        lo = max(n_done - 2, 0)
        hi = n_done + (1 if k_cur is not None else 0)
        for k in range(lo, hi):
            R = A.rasters[k]
            if not R.ink.size:
                continue
            t0, t1 = SCHED[k]
            sub = lum[R.y0:R.y1, R.x0:R.x1]
            dep = t0 + _stroke_u_inv(R.arr, STROKES[k].code) * (t1 - t0)
            age = tau - dep
            if k == k_cur:
                u = _stroke_u(tau, t0, t1, STROKES[k].code)
                m = R.arr <= u
                # round brush cap at the tip
                tx, ty, tr = _tip(R, u)
                gy = (np.arange(R.y0, R.y1, dtype=F32) + 0.5)[:, None]
                gx = (np.arange(R.x0, R.x1, dtype=F32) + 0.5)[None, :]
                cap = (((gx - tx) * A.asp) ** 2 + (gy - ty) ** 2) <= (tr + 0.5) ** 2
                m = m | (cap & (R.alpha > 0))
                ink = np.where(m, R.ink, 0.0)
                np.maximum(sub, ink, out=sub)
            wet = np.where((age >= 0) & (R.arr < 8), np.exp(-np.maximum(age, 0) / 0.85), 0.0)
            sub += (0.16 * wet * R.alpha).astype(F32)
        # brush tip glint (or the lifted brush travelling to the next stroke)
        if k_cur is not None:
            R = A.rasters[k_cur]
            u = _stroke_u(tau, SCHED[k_cur, 0], SCHED[k_cur, 1], STROKES[k_cur].code)
            tx, ty, tr = _tip(R, u)
            rs.glow(lum, tx, ty, max(tr * 0.9, 1.2), 0.45, aspect=A.asp)
            rs.disc(lum, tx, ty, max(tr * 0.45, 0.8), 1.1, soft=1.0, aspect=A.asp)
        elif 0 < n_done < len(STROKES) and tau > T_WRITE0:
            Rp, Rn = A.rasters[n_done - 1], A.rasters[n_done]
            t_prev, t_next = SCHED[n_done - 1, 1], SCHED[n_done, 0]
            p = (tau - t_prev) / max(t_next - t_prev, 1e-3)
            if Rp.tip_x.size and Rn.tip_x.size:
                x = Rp.tip_x[-1] + (Rn.tip_x[0] - Rp.tip_x[-1]) * p
                y = Rp.tip_y[-1] + (Rn.tip_y[0] - Rp.tip_y[-1]) * p - math.sin(math.pi * p) * A.g * 0.06
                rs.glow(lum, x, y, 1.6, 0.22, aspect=A.asp)
        return n_done

    def _bar_harden(self, lum, f):
        """Under the copier lamp, soft brush ink reads as hard toner."""
        b = f.bar
        if b is None or not b.active:
            return
        u = (np.arange(lum.shape[1], dtype=F32) + 0.5) / lum.shape[1]
        core, _ = b.profiles(u)
        cols = np.nonzero(core > 0.05)[0]
        if cols.size == 0:
            return
        c0, c1 = cols[0], cols[-1] + 1
        sub = lum[:, c0:c1]
        hard = np.clip((sub - 0.3) * 6.5, 0.0, 1.0)
        wgt = np.clip(core[c0:c1] / max(b.strength, 1e-3), 0, 1)[None, :]
        lum[:, c0:c1] = sub + (hard - sub) * wgt

    # ----------------------------------------------------------------- riot
    def _riot(self, lum, tau):
        A = self.A
        asp = A.asp
        u = tau - T_SHATTER
        x, y = self._riot_pos(u)
        # reassembly: everything eases home
        if tau > T_RETURN0:
            e = float(ease_in_out((tau - T_RETURN0) / (T_RETURN1 - T_RETURN0)))
            x = x + (A.hx - x) * e
            y = y + (A.hy - y) * e
        else:
            e = 0.0
        wR = float(_ss(3.2, 5.6, u)) * (1.0 - e)
        b = A.pv * (1.0 - wR * (1.0 - A.ring_b))
        acc = np.zeros(lum.shape, F32)
        rs.splat(acc, x, y, b * A.p_weight, mode="add")
        # motion streaks for a third of the toner
        if 0.15 < u and e < 0.95:
            sel = slice(0, None, 3)
            x2, y2 = self._riot_pos(u - 0.045)
            if tau > T_RETURN0:
                ep = float(ease_in_out((tau - 0.045 - T_RETURN0) / (T_RETURN1 - T_RETURN0)))
                x2 = x2 + (A.hx - x2) * ep
                y2 = y2 + (A.hy - y2) * ep
            rs.lines(acc, x2[sel], y2[sel], x[sel], y[sel], 0.55 * b[sel], mode="add", aa=False)
        lum += 1.0 - np.exp(-1.7 * acc)
        # shockwave ring + ink burst right after the shatter
        if 0.0 <= u < 1.0:
            ix, iy = A.impact
            rad = A.g * (0.08 + 1.6 * u ** 0.7)
            th = np.linspace(0, TAU2, 160)
            rs.polyline(lum, np.stack([ix + np.cos(th) * rad / asp, iy + np.sin(th) * rad], 1),
                        0.9 * (1.0 - u) ** 1.5, closed=True, mode="max")
            k = (1 - math.exp(-2.6 * u)) / 2.6
            dx = A.drop_dir[:, 0] * A.drop_spd * k
            dy = A.drop_dir[:, 1] * A.drop_spd * k + 0.5 * A.g * 0.6 * u * u
            for i in range(0, len(dx), 2):
                rs.disc(lum, ix + dx[i] / asp, iy + dy[i], float(A.drop_r[i]) * (1.2 - 0.6 * u), 0.95,
                        aspect=asp)
        return e

    def _riot_pos(self, u):
        A = self.A
        asp = A.asp
        u = max(u, 0.0)
        sid = A.sid
        # phase A -- rigid shards explode and spin
        k = (1.0 - math.exp(-2.3 * u)) / 2.3
        ka = (1.0 - math.exp(-1.6 * u)) / 1.6
        cx = A.scx[sid] + A.svx[sid] / asp * k
        cy = A.scy[sid] + A.svy[sid] * k
        ang = A.sw[sid] * ka
        ca, sa = np.cos(ang), np.sin(ang)
        rx = (A.hx - A.scx[sid]) * asp
        ry = A.hy - A.scy[sid]
        ax = cx + (ca * rx - sa * ry) / asp
        ay = cy + (sa * rx + ca * ry)
        wB = float(_ss(0.7, 2.4, u))
        if wB <= 0.0:
            return ax, ay
        # phase B -- vortex: differential rotation + coherent turbulence
        Cx, Cy = A.center
        X = (ax - Cx) * asp
        Y = ay - Cy
        rho = np.sqrt(X * X + Y * Y) + 1e-3
        phi = np.arctan2(Y, X)
        spin = 2.4 * max(u - 0.6, 0.0) ** 1.25
        phi2 = phi + spin * np.sqrt(A.g * 0.5 / (rho + A.g * 0.5))
        tx = np.zeros_like(rho)
        ty = np.zeros_like(rho)
        amp = float(_ss(0.3, 2.0, u)) * (1.0 + 0.6 * math.sin(u * 1.7))
        for i in range(len(A.wo)):
            arg = A.wk[i, 0] * A.hx * asp + A.wk[i, 1] * A.hy + A.wo[i] * u * 2.2 + A.wp[i]
            sarg = np.sin(arg)
            tx += A.wa[i] * sarg * (-A.wk[i, 1])
            ty += A.wa[i] * np.cos(arg + 0.7) * A.wk[i, 0]
        g = A.g
        tx *= amp * g * 0.08
        ty *= amp * g * 0.08
        # phase C -- organise into the enso ring
        wR = float(_ss(3.2, 5.6, u))
        ring_spin = 0.55 * max(u - 3.2, 0.0)
        phiR = A.ring_phi + ring_spin
        d = (phiR - phi2 + math.pi) % TAU2 - math.pi
        phif = phi2 + d * wR
        rhof = rho + ((A.ring_r + A.ring_off) - rho) * wR
        damp = 1.0 - 0.75 * wR
        bx = Cx + (rhof * np.cos(phif) + tx * damp) / asp
        by = Cy + rhof * np.sin(phif) + ty * damp
        return ax + (bx - ax) * wB, ay + (by - ay) * wB

    def _bar_push(self, lum_x_shift, f):
        return lum_x_shift

    # ---------------------------------------------------------------- decay
    def _decay(self, lum, f, tau):
        A = self.A
        p = (tau - T_DECAY0) / (T_DECAY1 - T_DECAY0)
        steps = 6
        gen = min(int(p * steps), steps - 1)
        local = p * steps - gen
        img = A.hard
        if gen >= 1:
            img = rs.box_blur(img, 1) if gen < 4 else img
        thr = 0.06 + 0.15 * gen + 0.03 * gen * gen
        keep = A.noise_blob > thr * (0.85 + 0.3 * A.noise_fine)
        out = np.where(keep, np.clip((img - 0.25) * (2.5 + gen), 0, 1), 0.0)
        out = rs.shift(out.astype(F32), gen // 2, 0)
        fade = 1.0 - _ss(0.86, 1.0, p)
        flash = 0.35 * math.exp(-local * 9.0) if gen > 0 else 0.0
        lum += out * fade * (1.0 + flash)
        f.fx["grain"] = 0.05 + 0.05 * gen
        f.fx["dropout"] = 0.012 + 0.03 * gen
        if gen >= 3:
            f.fx["posterize"] = 5
        if gen >= 1:
            f.fx["jitter"] = 2.0 + gen

    # ---------------------------------------------------------------- shake
    @staticmethod
    def _shake(tau):
        amp = 0.0
        for t0, a, k in ((T_SEAL, 3.0, 5.0), (T_SHATTER, 6.0, 3.0), (T_RETURN1, 4.5, 5.5)):
            if tau >= t0:
                amp += a * math.exp(-(tau - t0) * k)
        if T_HOLD < tau < T_SHATTER:
            amp += 1.6 * float(_ss(T_HOLD, T_SHATTER, tau))
        if T_SHATTER < tau < T_RETURN0:
            amp += 0.8
        if amp < 0.35:
            return 0, 0
        fr = int(tau * 30)
        dx = (nz.rand2(fr, 1, 77) - 0.5) * 2 * amp
        dy = (nz.rand2(fr, 2, 77) - 0.5) * 2 * amp * 0.6
        return int(round(float(dx))), int(round(float(dy)))

    # --------------------------------------------------------------- render
    def render(self, f, t):
        A = self.A
        self._copier = f.copier
        cyc = int(t // CYCLE)
        tau = t - cyc * CYCLE
        lum = f.lum
        if tau < T_SEAL:
            if tau >= T_WRITE0:
                self._write(lum, tau, cyc)
        elif tau < T_SHATTER:
            self._strokes_canvas(tau, cyc)
            if tau < T_COPY:
                lum[:] = A.strokes_soft
                p = (tau - T_SEAL) / 0.18
                scale = 1.0 + 0.45 * (1.0 - min(p, 1.0)) ** 2 if p < 1 else 1.0
                A._stamp_seal(lum, scale)
                if tau < T_SEAL + 0.6:
                    self._seal_spatter(lum, tau - T_SEAL)
            else:
                front = _copy_front(tau) * f.w if tau < T_HOLD else f.w + 1
                cols = np.arange(f.w)[None, :] < front
                lum[:] = np.where(cols, A.hard, A.soft)
                if tau >= T_HOLD:
                    self._pressure(lum, f, tau)
                if tau >= T_CRACK:
                    pr = (tau - T_CRACK) / (T_SHATTER - T_CRACK)
                    reach = A.g * 2.2 * pr ** 0.8
                    cut = A.crack_line & (A.crack_dist < reach)
                    lum[cut] = 0.0
                    rs.glow(lum, A.impact[0], A.impact[1], A.g * 0.05 * (1 + pr), 0.6 * pr, aspect=A.asp)
        elif tau < T_RETURN1 + 0.05:
            e = self._riot(lum, tau)
            if e > 0.85:
                w = (e - 0.85) / 0.15
                lum[:] = lum * (1 - w) + A.hard * w
            f.fx["jitter"] = 4.0
        elif tau < T_DECAY0:
            lum += A.hard
            fl = math.exp(-(tau - T_RETURN1) * 7.0)
            lum += 0.5 * fl * A.hard
        elif tau < T_DECAY1:
            self._decay(lum, f, tau)
        # every scan pass: soft ink reads as hard toner under the lamp
        if tau < T_COPY:
            self._bar_harden(lum, f)
        self._drive_copy_bar(f, tau)
        dx, dy = self._shake(tau)
        if dx or dy:
            lum[:] = rs.shift(lum, dx, dy)
        if T_HOLD < tau < T_RETURN0:
            f.fx.setdefault("jitter", 1.0 + 4.0 * float(_ss(T_HOLD, T_SHATTER, tau)))

    def _drive_copy_bar(self, f, tau):
        cp = f.copier
        if cp is None:
            return
        if T_COPY <= tau < T_HOLD + 0.05:
            if not self._forced:
                cp.scan_now(T_COPY_DUR)
                self._forced = True
            cp.force_bar(_copy_front(tau))
        elif self._forced:
            cp.force_bar(None)
            self._forced = False

    def _seal_spatter(self, lum, u):
        A = self.A
        x, y, sw, sh = A.seal_box
        cx, cy = x + sw * 0.5, y + sh * 0.5
        rng = np.random.default_rng(1234)
        n = 14
        a = rng.random(n) * TAU2
        dist = (0.6 + 0.9 * rng.random(n)) * max(sw * A.asp, sh) * (0.35 + 0.65 * min(u / 0.12, 1.0))
        rr = (0.4 + 1.3 * rng.random(n)) * max(A.g / 130.0, 0.6)
        v = 0.9 * (1.0 - u / 0.6)
        for i in range(n):
            rs.disc(lum, cx + math.cos(a[i]) * dist[i] / A.asp, cy + math.sin(a[i]) * dist[i] * 0.8,
                    float(rr[i]), v, aspect=A.asp)

    def _pressure(self, lum, f, tau):
        """Toner flakes lifting off the edges before the riot."""
        A = self.A
        p = float(_ss(T_HOLD, T_SHATTER, tau))
        n = int(40 + 260 * p)
        sel = slice(0, min(n * 7, A.hx.size), 7)
        hx, hy = A.hx[sel], A.hy[sel]
        r = A.p_rand[sel]
        life = ((tau * (0.6 + r)) + r * 13.0) % 1.0
        x = hx + (np.sin(r * 40 + tau * 3) * 2.0 + life * 6.0 * (r - 0.5)) / A.asp
        y = hy - life * A.g * 0.12 * (0.5 + r)
        rs.splat(lum, x, y, (1.0 - life) * 0.9 * p, mode="max")


def _stroke_u(tau, t0, t1, code):
    """Arc-length fraction drawn at time tau (brush accelerates through sweeps)."""
    p = min(max((tau - t0) / max(t1 - t0, 1e-6), 0.0), 1.0)
    if code in ("P", "N", "T", "HP"):
        return p * p * (1.6 - 0.6 * p) if p < 1 else 1.0
    e = p * p * (3 - 2 * p)
    return 0.45 * p + 0.55 * e


def _stroke_u_inv(arr, code, n=33):
    """Inverse of _stroke_u (time fraction at which arc fraction ``arr`` is reached)."""
    ps = np.linspace(0.0, 1.0, n)
    us = np.array([_stroke_u(p, 0.0, 1.0, code) for p in ps])
    return np.interp(np.clip(arr, 0.0, 1.0), us, ps).astype(F32)


def _tip(R, u):
    """Brush tip position / radius at arc fraction u."""
    n = R.tip_x.size
    if n == 0:
        return 0.0, 0.0, 0.0
    i = u * (n - 1)
    i0 = int(min(max(math.floor(i), 0), n - 1))
    i1 = min(i0 + 1, n - 1)
    fr = i - i0
    x = float(R.tip_x[i0] + (R.tip_x[i1] - R.tip_x[i0]) * fr)
    y = float(R.tip_y[i0] + (R.tip_y[i1] - R.tip_y[i0]) * fr)
    r = float(R.tip_r[i0] + (R.tip_r[i1] - R.tip_r[i0]) * fr)
    return x, y, r
