"""Plate III -- БУНТ (riot, in russian).

A constructivist / punk xerox poster that assembles itself, rises up, rots
through copy generations and is copied afresh.  Letterforms are original
(see _bunt_glyphs.py); no political symbols, only type and abstract
geometry.

STORYBOARD (40 s, seamless loop on t mod 40)
   0.0  black page; printer's crop marks, registration targets and a grey
        step wedge (the glyph ramp itself) flicker in.
   1.2  SLAM Б   each letter drops from ~6x scale with a zoom smear, hits the
   2.05 SLAM У   page: shake, misregistered row bands, speed lines, shock
   2.9  SLAM Н   ring and a spray of ink whose big drops start to drip.
   3.75 SLAM Т
   4.75 SLAM !
   5.4  geometry sweeps in: halftone sun (cropped by the top edge), a solid
        and a hatched diagonal bar, a speed wedge under the word, a megaphone
        blasting dashed sound lines; the kicker "ВСЕ НА УЛИЦЫ" types itself.
   8.0  ticker rules draw; "БУНТ · МЯТЕЖ · ВОССТАНИЕ ·" pours out of the
        megaphone and crawls left.
  12.0  the word lifts off the page as a 3D slab: extrudes (hatched sides),
        tilts and ripples like a banner, casting a hard shadow on the sun.
  13.0  the crowd rises: raised fists and placards pump to a 116 bpm chant,
        black against a fire glow; embers drift up.
  21.5  the slab settles back; the finished poster holds and pulses.
  29.0  generational decay: posterise, bleed, toner erosion blotches,
        ghosted double image, slipping rows, worn ticker type.
  36.4  a scan lamp re-copies the page onto a clean black sheet  -> 0.0

COPIER BAR (each pass of the engine's lamp): the crowd surges in a wave that
follows the light, the megaphone blasts, worn toner under the lamp is
restored, and the ticker under the light is *translated* -- RIOT · MUTINY ·
UPRISING.

TECHNIQUE
  * Glyphs are polygons; the resting word is rasterised exactly (4x4 AA) at
    the canvas layout, transformed letters are bilinear-sampled from cached
    bitmaps (two resolutions) -- slams, bounce, the 3D slab.
  * 3D slab: orthographic projection of the rotated word plane; the face is
    inverse-mapped per pixel (with a cloth ripple), the extrusion is the
    union of K shifted face masks painted back-to-front with a hatch screen.
  * Every letter state is a coverage layer; the background is knocked out
    around it (blurred coverage) -- classic poster keyline.
  * Sun: 45-degree halftone screen with dot area tracking a raking light.
  * Bars / wedge / megaphone: precomputed coverage fields revealed by
    animated thresholds, so per frame they cost a few array ops.
  * Crowd: SDF-rasterised fist / placard sprites stamped per frame;
    fire glow = scrolled fbm texture under an exponential profile.
  * Decay drives the copier through f.fx (posterize, bleed, contrast,
    grain, dropout, text wear) relative to the user's wear setting, plus
    in-scene erosion and a misregistered ghost.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import mathx as mx
from ..engine import noise as nz
from ..engine import raster as rs
from ..engine.scene import Scene
from . import _bunt_glyphs as G

F32 = np.float32

CYCLE = 40.0
WORD = "БУНТ!"
SLAMS = (1.2, 2.05, 2.9, 3.75, 4.75)
SLAM_DUR = 0.26
BPM = 116.0
BEAT = 60.0 / BPM

T_MARKS = 0.3
T_SUN = 5.4
T_BAR1, T_BAR2 = 5.75, 6.1
T_WEDGE = 6.5
T_MEGA = 7.0
T_KICK = 7.4
T_TICK = 8.0
T_SLAB0, T_SLAB1 = 12.0, 21.5
T_CROWD = 13.0
T_HOLD = 21.5
T_DECAY0, T_DECAY1 = 29.0, 36.0
T_WIPE0, T_WIPE1 = 36.4, 39.6

TICKER_RU = "БУНТ · МЯТЕЖ · ВОССТАНИЕ · "
TICKER_EN = "RIOT · MUTINY · UPRISING · "
KICKER = "В С Е   Н А   У Л И Ц Ы"

_BMP = {}  # (text, ppu) -> (bitmap, advance, pad)


def _bitmap(text, ppu):
    key = (text, ppu)
    v = _BMP.get(key)
    if v is None:
        bmp, total = G.glyph_bitmap(text, ppu, ss=4 if ppu <= 1.5 else 2)
        v = (bmp, total, 6.0)
        _BMP[key] = v
    return v


def _h(*vals):
    return mx.hash01(*vals)


def _clip01(x):
    return min(max(x, 0.0), 1.0)


def _ss(e0, e1, x):
    t = _clip01((x - e0) / (e1 - e0))
    return t * t * (3 - 2 * t)


class Plate(Scene):
    NAME = "bunt"
    PLATE = "III"
    TITLE = "БУНТ"
    SUBTITLE = "riot, in russian"
    DURATION = 40.0
    SX, SY = 2, 4
    COLOR_MOD = 0.8
    XEROX = {"contrast": 1.3, "streaks": 3, "streak_ink": 0.2, "dust": 60, "hairs": 3, "grain": 0.055}

    # ------------------------------------------------------------------ setup
    def setup(self, f):
        h, w, a = f.h, f.w, f.aspect
        self.h, self.w, self.a = h, w, a
        self.rows, self.cols, self.sx_, self.sy_ = f.rows, f.cols, f.sx, f.sy
        sy = f.sy
        Wsq = w * a
        self.Wsq = Wsq
        self.xq = ((np.arange(w, dtype=F32) + 0.5) * a).astype(F32)
        self.yq = (np.arange(h, dtype=F32) + 0.5).astype(F32)
        X = np.broadcast_to(self.xq[None, :], (h, w))
        Y = np.broadcast_to(self.yq[:, None], (h, w))
        rng = np.random.default_rng(self.seed * 7919 + 3)

        # ---------------------------------------------------- vertical layout
        rows = f.rows
        self.r_kick = 2 if rows < 34 else 3
        top_row = self.r_kick + 2
        self.xs_l, TW = G.layout(WORD)
        self.TW = TW
        C = min(0.46 * h, 0.88 * Wsq * G.CAP / TW)
        C = min(C, (rows - top_row - 10) * sy)
        C = max(C, 3.0 * sy)
        self.C = C
        self.s = C / G.CAP
        self.y_wt = top_row * sy
        self.y_wb = self.y_wt + C
        self.Cx = Wsq * 0.5
        self.Cy = self.y_wt + C * 0.5
        self.r_tk = min(int(math.ceil(self.y_wb / sy)) + 2, rows - 6)
        self.y_tk = (self.r_tk + 0.5) * sy
        self.y_crowd0 = (self.r_tk + 2) * sy
        self.Xc = [self.Cx + (x0 + G.GLYPHS[ch][0] * 0.5 - TW * 0.5) * self.s for ch, x0 in zip(WORD, self.xs_l)]

        # -------------------------------------------------- resting letters
        self.letters = []
        ss = 4
        for i, (ch, x0) in enumerate(zip(WORD, self.xs_l)):
            adv, adds, subs = G.GLYPHS[ch]
            bx0 = int(max(0, math.floor((self.Cx + (x0 - 3 - TW / 2) * self.s) / a)))
            bx1 = int(min(w, math.ceil((self.Cx + (x0 + adv + 3 - TW / 2) * self.s) / a) + 1))
            by0 = int(max(0, math.floor(self.y_wt - 3)))
            by1 = int(min(h, math.ceil(self.y_wb + 3) + 1))

            def to_px(poly, x0=x0, bx0=bx0, by0=by0):
                p = np.asarray(poly, dtype=np.float64)
                xx = self.Cx + (p[:, 0] + x0 - TW / 2) * self.s
                yy = self.Cy - (p[:, 1] - G.CAP / 2) * self.s
                return np.stack([(xx / a - bx0) * ss, (yy - by0) * ss], 1)

            cov = G.rasterize(adds, subs, to_px, by1 - by0, bx1 - bx0, ss)
            self.letters.append((by0, by1, bx0, bx1, cov))

        # ------------------------------------------------------- textures
        gy, gx = np.mgrid[0:h, 0:w].astype(F32)
        tex = nz.fbm2(gx * 0.045, gy * 0.09, octaves=3, seed=self.seed + 11)
        streak = nz.value2(gx * 0.002, gy * 0.33, seed=self.seed + 5)
        self.face_tex = (0.9 + 0.09 * tex - 0.07 * (streak > 0.78)).astype(F32)
        e = nz.fbm2(gx * 0.05 * a, gy * 0.05, octaves=4, seed=self.seed + 23)
        e2 = nz.perlin2(gx * 0.33 * a, gy * 0.33, seed=self.seed + 29)
        e = e + 0.22 * e2
        order = np.argsort(e, axis=None)
        rank = np.empty(order.size, dtype=F32)
        rank[order] = np.linspace(0, 1, order.size, dtype=F32)
        self.erode_tex = rank.reshape(h, w)
        hp = max(3.0, 0.035 * C)
        self.hatch = (0.42 + 0.58 * (np.mod((X + Y) / hp, 1.0) < 0.5)).astype(F32)

        # ------------------------------------------------------------ sun
        self.sun_R = 0.74 * C
        self.sun_c = (0.735 * Wsq, self.y_wt + 0.36 * C)
        self.sun_period = max(5.5, 0.075 * C)

        # ----------------------------------------------------------- bars
        th = -0.36
        cth, sth = math.cos(th), math.sin(th)
        self.bars = []
        for (px_, py_, half_th, kind, t0, dur) in (
            (0.42 * Wsq, self.Cy + 0.10 * C, 0.085 * C, "solid", T_BAR1, 0.75),
            (0.42 * Wsq + 0.0, self.Cy - 0.34 * C, 0.036 * C, "hatch", T_BAR2, 0.85),
        ):
            Xr = X - px_
            Yr = Y - py_
            along = (Xr * cth + Yr * sth).astype(F32)
            across = (-Xr * sth + Yr * cth).astype(F32)
            cov = np.clip(half_th - np.abs(across) + 0.5, 0.0, 1.0).astype(F32)
            half_len = 0.62 * math.hypot(Wsq, h)
            if kind == "hatch":
                stripes = (np.mod((along - across * 0.0) / max(3.0, 0.03 * C), 1.0) < 0.55).astype(F32)
                cov = cov * stripes
            m = cov > 0
            self.bars.append(dict(along=along[m], idx=np.flatnonzero(m), cov=cov[m], half_len=half_len, t0=t0,
                                  dur=dur, val=0.92 if kind == "solid" else 0.8))

        # ---------------------------------------------------------- wedge
        yw = self.y_wb + 0.75 * sy
        hw = 0.62 * sy
        xt = 0.80 * Wsq
        poly = np.array([(0.0 - 4, yw - hw), (xt, yw), (0.0 - 4, yw + hw)], dtype=np.float64)
        wm = rs.poly_mask(h * 2, w * 2, np.stack([poly[:, 0] / a * 2, poly[:, 1] * 2], 1))
        wcov = wm.reshape(h, 2, w, 2).mean(axis=(1, 3)).astype(F32)
        m = wcov > 0
        self.wedge = dict(idx=np.flatnonzero(m), cov=wcov[m], along=(X[m] / xt).astype(F32))

        # ------------------------------------------------------ megaphone
        hm = 1.55 * sy
        Lm = 4.2 * hm
        Mx = Wsq - 0.045 * Wsq - Lm
        My = self.y_tk
        self.mega_mouth = (Mx, My, hm)
        cone = [(Mx, My - hm), (Mx + Lm, My - 0.34 * hm), (Mx + Lm, My + 0.34 * hm), (Mx, My + hm)]
        piece = [(Mx + Lm - 1, My - 0.22 * hm), (Mx + Lm + 0.6 * hm, My - 0.16 * hm),
                 (Mx + Lm + 0.6 * hm, My + 0.16 * hm), (Mx + Lm - 1, My + 0.22 * hm)]
        handle = [(Mx + 0.55 * Lm, My + 0.3 * hm), (Mx + 0.72 * Lm, My + 0.3 * hm),
                  (Mx + 0.80 * Lm, My + 1.25 * hm), (Mx + 0.63 * Lm, My + 1.25 * hm)]
        band = [(Mx + 0.18 * Lm, My - 0.9 * hm), (Mx + 0.30 * Lm, My - 0.8 * hm),
                (Mx + 0.30 * Lm, My + 0.8 * hm), (Mx + 0.18 * Lm, My + 0.9 * hm)]
        mm = np.zeros((h * 2, w * 2), dtype=bool)
        for p in (cone, piece, handle):
            pp = np.asarray(p, dtype=np.float64)
            mm |= rs.poly_mask(h * 2, w * 2, np.stack([pp[:, 0] / a * 2, pp[:, 1] * 2], 1))
        pp = np.asarray(band, dtype=np.float64)
        bm = rs.poly_mask(h * 2, w * 2, np.stack([pp[:, 0] / a * 2, pp[:, 1] * 2], 1))
        mcov = mm.reshape(h, 2, w, 2).mean(axis=(1, 3))
        bcov = (mm & bm).reshape(h, 2, w, 2).mean(axis=(1, 3))
        self.mega = (mcov * 0.95 - bcov * 0.55).astype(F32)
        self.mega_c0 = int(max(0, (Mx - 0.4 * hm) / a / f.sx))  # first ticker-free column

        # -------------------------------------------------- printer's marks
        self.marks = np.zeros((h, w), dtype=F32)
        L = max(3, int(0.022 * Wsq))
        segs = []
        for (cx_, cy_, sxn, syn) in ((1.5 * f.sx * a, 1.5 * sy, 1, 1), (Wsq - 1.5 * f.sx * a, 1.5 * sy, -1, 1),
                                     (1.5 * f.sx * a, h - 1.5 * sy, 1, -1),
                                     (Wsq - 1.5 * f.sx * a, h - 1.5 * sy, -1, -1)):
            segs.append((cx_ + sxn * 2, cy_, cx_ + sxn * (2 + L), cy_))
            segs.append((cx_, cy_ + syn * 2, cx_, cy_ + syn * (2 + L * 0.6)))
        for (cx_, cy_) in ((2.6 * f.sx * a, self.Cy), (Wsq - 2.6 * f.sx * a, self.Cy)):
            r = 0.85 * sy
            ang = np.linspace(0, math.tau, 24)
            pts = np.stack([(cx_ + np.cos(ang) * r) / a, cy_ + np.sin(ang) * r], 1)
            rs.polyline(self.marks, pts, 0.8, mode="max")
            segs.append((cx_ - 1.7 * r, cy_, cx_ + 1.7 * r, cy_))
            segs.append((cx_, cy_ - 1.7 * r, cx_, cy_ + 1.7 * r))
        sg = np.asarray(segs, dtype=F32)
        rs.lines(self.marks, sg[:, 0] / a, sg[:, 1], sg[:, 2] / a, sg[:, 3], 0.8, mode="max")
        nsteps = 11
        cw = 2 * f.sx
        c0 = w // 2 - nsteps * cw // 2
        for k in range(nsteps):
            self.marks[sy: 2 * sy, c0 + k * cw: c0 + (k + 1) * cw] = (k + 1) / nsteps * 0.98

        # -------------------------------------------------------- splatter
        self._make_splatter(rng)
        # ----------------------------------------------------------- crowd
        self._make_crowd(rng)
        # ------------------------------------------------------- fire glow
        zh = max(h - self.y_crowd0, sy)
        self.zh = zh
        fy, fx = np.mgrid[0: zh * 2, 0:w].astype(F32)
        ft = nz.fbm2(fx * 0.06 * a, fy * 0.11, octaves=3, seed=self.seed + 41)
        self.flame_tex = (0.5 + 0.5 * ft).astype(F32)
        yy = np.arange(zh, dtype=F32)
        self.glow_prof = np.clip((yy / zh) ** 1.1, 0, 1).astype(F32)
        # embers
        n = 44
        self.embers = dict(x=rng.random(n) * Wsq, P=2.6 + rng.random(n) * 2.8, ph=rng.random(n),
                           rise=(0.55 + rng.random(n) * 0.6) * (zh + 3 * sy), drift=2 + rng.random(n) * 5,
                           y0=h - rng.random(n) * zh * 0.4)

    def _make_splatter(self, rng):
        h, w, a = self.h, self.w, self.a
        val = np.zeros((h, w), dtype=F32)
        tim = np.full((h, w), np.inf, dtype=F32)
        drips = []
        s = self.s
        for i, (ch, T) in enumerate(zip(WORD, SLAMS)):
            tmp = np.zeros((h, w), dtype=F32)
            ttmp = np.full((h, w), np.inf, dtype=F32)
            adv = G.GLYPHS[ch][0]
            cx, cy = self.Xc[i], self.Cy
            hx, hy = adv * 0.5 * s, self.C * 0.5
            n = int(rng.integers(5, 9))
            for _ in range(n):
                th = rng.random() * math.tau
                dist = math.hypot(hx, hy) * (0.65 + rng.random() * 0.85)
                bx = cx + math.cos(th) * dist * 1.25
                by = cy + math.sin(th) * dist * 0.85
                if by > self.y_crowd0 - 2 or by < 2 * self.sy_:
                    continue
                r = s * (2.0 + rng.random() * 4.8)
                tb = T + 0.02 + dist / 900.0
                blobs = [(bx, by, r)]
                ns = int(rng.integers(2, 7))
                dd = r * 1.3
                rr = r * 0.6
                for _j in range(ns):
                    dd += r * (0.7 + rng.random() * 1.1)
                    rr *= 0.62 + rng.random() * 0.3
                    jit = (rng.random() - 0.5) * 0.35
                    blobs.append((bx + math.cos(th + jit) * dd * 1.2, by + math.sin(th + jit) * dd * 0.8,
                                  max(rr, 0.55)))
                for k in range(int(rng.integers(2, 6))):
                    t2 = th + (rng.random() - 0.5) * 1.2
                    d2 = dist * (0.2 + rng.random() * 0.8)
                    blobs.append((bx + math.cos(t2) * d2 * 0.5, by + math.sin(t2) * d2 * 0.4,
                                  0.5 + rng.random() * 0.7))
                for (x_, y_, r_) in blobs:
                    before = tmp.copy() if False else None
                    rs.disc(tmp, x_ / a, y_, r_, 0.97, soft=0.8, mode="max", aspect=a)
                    del before
                m = (tmp > 0.05) & ~np.isfinite(ttmp)
                ttmp[m] = tb
                if r > 2.9 and by + r < self.y_crowd0 - 2 * self.sy_:
                    Lmax = min(r * (3.0 + rng.random() * 7.0), self.y_crowd0 - 2 * self.sy_ - (by + r))
                    if Lmax > 3:
                        drips.append(dict(x=int((bx + (rng.random() - 0.5) * r * 0.8) / a), y0=int(by + r * 0.6),
                                          L=Lmax, wd=1 if r < 4.2 else 2, t0=tb + 0.25 + rng.random() * 0.6,
                                          grow=2.2 + rng.random() * 4.5))
            newer = ~np.isfinite(tim) & np.isfinite(ttmp)
            tim[newer] = ttmp[newer]
            np.maximum(val, tmp, out=val)
        self.splat_val = val
        self.splat_t = tim
        self.drips = drips

    def _sprite(self, kind, F, rng, mirror=False, tilt=0.0):
        """Rasterise a silhouette sprite (coverage), origin = top-centre."""
        a = self.a
        arm = self.h - self.y_crowd0 + 3 * F + 4
        if kind == "placard":
            Wd, Hd = 2.5 * F, 1.5 * F
            Ws = Wd + 2
        else:
            Ws = 1.6 * F
        Hs = (1.0 * F if kind != "placard" else 1.6 * F) + arm
        pw = int(math.ceil(Ws / a)) + 2
        ph = int(math.ceil(Hs)) + 2
        ss = 3
        yy, xx = np.mgrid[0: ph * ss, 0: pw * ss].astype(F32)
        x = (xx + 0.5) / ss * a - pw * a * 0.5  # square units, centre 0
        y = (yy + 0.5) / ss - 1.0
        if mirror:
            x = -x
        if tilt:
            c, s_ = math.cos(tilt), math.sin(tilt)
            x, y = c * x - s_ * (y - F) + 0.0, s_ * x + c * (y - F) + F

        def rbox(px, py, x0, x1, y0, y1, r):
            cx_, cy_ = (x0 + x1) * 0.5, (y0 + y1) * 0.5
            qx = np.abs(px - cx_) - ((x1 - x0) * 0.5 - r)
            qy = np.abs(py - cy_) - ((y1 - y0) * 0.5 - r)
            return np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2) + np.minimum(np.maximum(qx, qy), 0) - r

        if kind == "placard":
            d = rbox(x, y, -Wd / 2, Wd / 2, 0, Hd, 0.08 * F)
            d = np.minimum(d, rbox(x, y, -0.09 * F, 0.09 * F, Hd - 1, Hd + arm, 0.02 * F))
        else:
            d = rbox(x, y, -0.5 * F, 0.5 * F, 0.1 * F, 0.86 * F, 0.2 * F)
            for kx in (-0.375, -0.125, 0.125, 0.375):
                d = np.minimum(d, np.sqrt((x - kx * F) ** 2 + (y - 0.17 * F) ** 2) - 0.14 * F)
            d = np.minimum(d, rbox(x, y, -0.64 * F, -0.36 * F, 0.3 * F, 0.64 * F, 0.12 * F))  # thumb knuckle
            taper = 0.31 * F + (y - 0.8 * F) * 0.03
            d = np.minimum(d, np.maximum(np.abs(x) - taper, 0.78 * F - y))  # forearm
        cov = np.clip(0.5 - d * 1.2, 0, 1).reshape(ph, ss, pw, ss).mean(axis=(1, 3)).astype(F32)
        return cov

    def _make_crowd(self, rng):
        h, w, a, Wsq = self.h, self.w, self.a, self.Wsq
        F = float(np.clip(0.034 * Wsq, 6.0, 17.0))
        self.F = F
        sprites = [self._sprite("fist", F, rng), self._sprite("fist", F * 0.88, rng, mirror=True),
                   self._sprite("fist", F * 0.95, rng, tilt=0.18), self._sprite("fist", F * 0.92, rng, True, -0.15),
                   self._sprite("placard", F, rng)]
        self.sprites = sprites
        # heads & shoulders band (static)
        zh0 = int(max(0, h - 3.4 * F))
        band = np.zeros((h - zh0, w), dtype=F32)
        yy, xx = np.mgrid[zh0:h, 0:w].astype(F32)
        xs = (xx + 0.5) * a
        ys = yy + 0.5
        nh = int(Wsq / (F * 1.05)) + 2
        d = np.full(band.shape, 9e9, dtype=F32)
        for k in range(nh):
            hx = (k + rng.random() * 0.8 - 0.4) * Wsq / (nh - 1)
            r = F * (0.40 + rng.random() * 0.14)
            hy = h - r * (1.9 + rng.random() * 0.9)
            d = np.minimum(d, np.sqrt((xs - hx) ** 2 + (ys - hy) ** 2) - r)
            sx_ = (xs - hx) / (r * 2.2)
            sy_ = (ys - (hy + r * 2.0)) / (r * 1.25)
            d = np.minimum(d, (np.sqrt(sx_ * sx_ + sy_ * sy_) - 1.0) * r * 1.2)
        band = np.clip(0.5 - d, 0, 1).astype(F32)
        self.heads = (zh0, band)
        # raised arms
        n = int(Wsq / (F * 1.75))
        members = []
        rest = h - 3.4 * F
        for k in range(n):
            x = (k + 0.5 + (rng.random() - 0.5) * 0.7) * Wsq / n
            kind = 4 if rng.random() < 0.13 else int(rng.integers(0, 4))
            members.append(dict(x=x, kind=kind, rest=rest - rng.random() * 0.9 * F,
                                amp=(0.9 + rng.random() * 0.9) * F * (1.0 if kind != 4 else 0.45),
                                ph=rng.random() * 0.22 + (0.5 if rng.random() < 0.28 else 0.0)))
        self.members = members

    # ----------------------------------------------------------------- render
    def render(self, f, t):
        tau = t % CYCLE
        h, w, a, sy = self.h, self.w, self.a, self.sy_
        bar = f.bar
        bar_on = bar is not None and bar.active and bar.strength > 0.02
        cp = f.copier

        decay = _ss(T_DECAY0, T_DECAY1, tau)
        crowd_env = _ss(T_CROWD, T_CROWD + 1.6, tau)
        lift = _ss(T_SLAB0, T_SLAB0 + 1.3, tau) * (1.0 - _ss(T_SLAB1 - 1.3, T_SLAB1, tau))
        beat_t = tau - T_CROWD
        beat_ph = (beat_t / BEAT) % 1.0 if beat_t > 0 else 0.0
        beat_env = math.exp(-beat_ph * 6.0) if beat_t > 0 else 0.0

        bg = np.zeros((h, w), dtype=F32)

        # printer's marks
        if tau >= T_MARKS and (tau > T_MARKS + 0.3 or _h(self.seed, int(tau * 30)) > 0.4):
            np.maximum(bg, self.marks, out=bg)

        # sun
        k_sun = _clip01((tau - T_SUN) / 1.1)
        if k_sun > 0:
            self._sun(bg, tau, float(mx.ease_out_back(k_sun, 1.4)))

        # diagonal bars & wedge (revealed along their axis)
        flat = bg.reshape(-1)
        for b in self.bars:
            e = _clip01((tau - b["t0"]) / b["dur"])
            if e <= 0:
                continue
            head = -b["half_len"] + 2 * b["half_len"] * float(mx.ease_out_cubic(e))
            cov = b["cov"] * np.clip(head - b["along"] + 0.5, 0, 1)
            np.maximum.at(flat, b["idx"], cov * b["val"]) if False else self._maxput(flat, b["idx"], cov * b["val"])
        e = _clip01((tau - T_WEDGE) / 0.55)
        if e > 0:
            head = float(mx.ease_out_expo(e)) * 1.05
            cov = self.wedge["cov"] * np.clip((head - self.wedge["along"]) * 40 + 0.5, 0, 1)
            self._maxput(flat, self.wedge["idx"], cov * 0.95)

        # megaphone sound lines (behind the megaphone, over the geometry)
        blast = 0.0
        if bar_on:
            blast = float(np.clip(bar.light_at(self.mega_mouth[0] / self.Wsq), 0, 1.5))
        if tau >= T_MEGA + 0.3:
            self._fan(bg, tau, beat_env, blast)

        # fire glow + embers live in the crowd zone
        y0c = int(self.y_crowd0)
        if crowd_env > 0:
            zone = bg[y0c:]
            scroll = int(tau * 22.0) % (self.zh * 2 - self.zh + 1) if self.zh > 0 else 0
            ft = self.flame_tex[scroll: scroll + zone.shape[0]]
            flick = 0.86 + 0.14 * float(nz.value1(tau * 7.0, seed=self.seed))
            glow = self.glow_prof[: zone.shape[0], None] * (0.45 + 0.75 * ft) * flick * crowd_env * 0.95
            np.maximum(zone, glow, out=zone)

        # ticker band: clear and rule
        if tau >= T_TICK:
            r0 = (self.r_tk - 1) * sy
            r1 = (self.r_tk + 2) * sy
            bg[r0:r1, : int(self.mega_c0 * self.sx_)] *= 0.0
            e = float(mx.ease_out_cubic(_clip01((tau - T_TICK) / 0.8)))
            xe = int(e * w)
            ya = int((self.r_tk - 1) * sy + sy * 0.5)
            yb = int((self.r_tk + 1) * sy + sy * 0.5)
            bg[ya, :xe] = np.maximum(bg[ya, :xe], 0.9)
            bg[yb, :xe] = np.maximum(bg[yb, :xe], 0.9)
            bg[ya + 1, :xe] = np.maximum(bg[ya + 1, :xe], 0.55)

        # megaphone body
        k_m = _clip01((tau - T_MEGA) / 0.45)
        if k_m > 0:
            dx = int((1.0 - float(mx.ease_out_back(k_m, 1.2))) * self.w * 0.25)
            np.maximum(bg, rs.shift(self.mega, dx, 0) * (1.0 + 0.25 * blast), out=bg)

        # crowd silhouettes (cut out of everything below)
        if crowd_env > 0:
            crowd = self._crowd(tau, crowd_env, beat_t, bar if bar_on else None)
            bg *= 1.0 - crowd
            self._embers(bg, tau, crowd_env)

        # -------------------------------------------------- letters layer
        L_a = np.zeros((h, w), dtype=F32)
        flash = None
        shadow = None
        if lift > 0.002:
            self._slab(L_a, bg, tau, lift)
        else:
            flash = self._letters(L_a, tau)
        if shadow is None and lift > 0.002:
            pass
        # knockout keyline around the letters
        kb = rs.box_blur(L_a, 2)
        bg *= np.clip(1.0 - kb * 3.2, 0.0, 1.0)
        if getattr(self, "_slab_val", None) is not None and lift > 0.002:
            out = bg * (1.0 - L_a) + self._slab_val
            self._slab_val = None
        else:
            bright = 1.0 + 0.10 * beat_env * _ss(T_HOLD, T_HOLD + 0.5, tau)
            out = bg * (1.0 - L_a) + self.face_tex * L_a * bright
        if flash is not None:
            out += flash

        # ink splatter, drips and impact bursts (on top of everything)
        if tau >= SLAMS[0]:
            np.maximum(out, np.where(self.splat_t <= tau, self.splat_val, 0.0), out=out)
            self._drips(out, tau)
            self._bursts(out, tau)

        # generational decay
        if decay > 0:
            thr = 0.5 * decay
            if bar_on:
                thr = thr * (1.0 - np.clip(bar.light_at((np.arange(w, dtype=F32) + 0.5) / w), 0, 1))[None, :]
            out = np.where(self.erode_tex < thr, out * 0.1, out)
            ghost = rs.shift(out, 2 + int(decay * 2), 1)
            np.maximum(out, ghost * (0.32 * decay), out=out)
            p = cp.p if cp is not None else {}
            f.fx["posterize"] = 0 if decay < 0.2 else int(round(7 - 4 * decay))
            f.fx["bleed"] = p.get("bleed", 0.0) + 0.8 * decay
            f.fx["contrast"] = p.get("contrast", 1.3) + 0.55 * decay
            f.fx["grain"] = p.get("grain", 0.05) + 0.09 * decay
            f.fx["dropout"] = p.get("dropout", 0.012) + 0.06 * decay
            f.fx["text_wear"] = p.get("text_wear", 0.015) + 0.28 * decay
            f.fx["specks"] = p.get("specks", 0.0035) + 0.012 * decay

        # slam shake
        dx, dy = self._shake(tau)
        if dx or dy:
            out = rs.shift(out, dx, dy)

        # re-copy wipe: fresh black sheet behind the lamp
        wipe_x = None
        if tau >= T_WIPE0:
            e = _clip01((tau - T_WIPE0) / (T_WIPE1 - T_WIPE0))
            e = e * e * (3 - 2 * e) * 0.35 + e * 0.65
            wipe_x = -0.12 + 1.24 * e
            u = (np.arange(w, dtype=F32) + 0.5) / w
            out = np.where(u[None, :] < wipe_x, 0.0, out)
            d = (u - wipe_x) / 0.022
            core = np.exp(-0.5 * d * d)
            halo = np.exp(-0.5 * (d / 3.0) ** 2)
            out = out * (1.0 + 1.1 * core + 0.45 * halo)[None, :] + (0.5 * core + 0.04 * halo)[None, :]

        f.lum[:] = out

        # --------------------------------------------------------- overlays
        self._overlays(f, tau, bar if bar_on else None, wipe_x, decay)
        self._misregister(f, tau, decay)

    # -------------------------------------------------------------- pieces
    @staticmethod
    def _maxput(flat, idx, vals):
        flat[idx] = np.maximum(flat[idx], vals)

    def _sun(self, bg, tau, k):
        R = self.sun_R * k
        if R < 1.0:
            return
        h, w, a = self.h, self.w, self.a
        cx, cy = self.sun_c
        x0 = max(0, int((cx - R - 2) / a))
        x1 = min(w, int((cx + R + 2) / a) + 1)
        y0 = max(0, int(cy - R - 2))
        y1 = min(h, int(cy + R + 2) + 1)
        if x0 >= x1 or y0 >= y1:
            return
        X = self.xq[x0:x1][None, :] - cx
        Y = self.yq[y0:y1][:, None] - cy
        d = np.sqrt(X * X + Y * Y)
        inside = np.clip(R - 1.5 - d + 0.5, 0.0, 1.0)
        per = self.sun_period
        p = (X + Y) * (0.7071 / per)
        q = (X - Y) * (0.7071 / per)
        dd = np.sqrt((p - np.round(p)) ** 2 + (q - np.round(q)) ** 2)
        la = 2.3 + 0.35 * math.sin(tau * 0.4)  # raking light angle
        lx, ly = math.cos(la), -math.sin(la)
        tone = 0.14 + 0.78 * np.clip(0.5 + 0.55 * (X * lx + Y * ly) / max(R, 1.0), 0.0, 1.0)
        rdot = 0.6 * np.sqrt(tone)
        dots = np.clip((rdot - dd) * per * 0.9 + 0.5, 0.0, 1.0)
        ring = np.clip(1.4 - np.abs(d - R + 0.6), 0.0, 1.0)
        val = np.maximum(dots * inside * 0.95, ring * 0.95)
        sub = bg[y0:y1, x0:x1]
        np.maximum(sub, val, out=sub)

    def _fan(self, bg, tau, beat_env, blast):
        Mx, My, hm = self.mega_mouth
        a = self.a
        n = 11
        ang = math.pi + np.linspace(-0.46, 0.46, n)
        rmax = (0.50 + 0.30 * np.abs(np.cos(np.arange(n) * 2.1))) * self.Wsq * (1.0 + 0.35 * blast)
        per = max(8.0, 0.05 * self.Wsq)
        ph = (tau * 1.7) % 1.0
        r0 = hm * 1.25
        nd = int(self.Wsq / per) + 2
        k = np.arange(nd, dtype=F32)
        ra = r0 + (k[None, :] + ph) * per
        rb = ra + per * 0.5
        rm = rmax[:, None]
        ok = ra < rm
        ra = np.minimum(ra, rm)
        rb = np.minimum(rb, rm)
        ca = np.cos(ang)[:, None]
        sa = np.sin(ang)[:, None]
        v = (0.55 + 0.35 * beat_env + 0.3 * blast) * (1.0 - ra / rm) ** 0.7
        x0 = (Mx + ra * ca) / a
        y0 = My + ra * sa * 0.85
        x1 = (Mx + rb * ca) / a
        y1 = My + rb * sa * 0.85
        rs.lines(bg, x0[ok], y0[ok], x1[ok], y1[ok], np.clip(v[ok], 0, 1.2), mode="max")

    def _crowd(self, tau, env, beat_t, bar):
        h, w, a = self.h, self.w, self.a
        mask = np.zeros((h, w), dtype=F32)
        zh0, band = self.heads
        bob = 1 if (beat_t > 0 and ((beat_t / BEAT) % 1.0) < 0.22) else 0
        rise = (1.0 - float(mx.ease_out_cubic(env))) * (h - zh0 + 3 * self.F)
        rb = int(round(rise)) - bob
        if rb < h - zh0:
            y0 = zh0 + max(rb, 0)
            sub = band[: h - y0] if rb >= 0 else band[-rb:]
            mask[y0: y0 + sub.shape[0]] = np.maximum(mask[y0: y0 + sub.shape[0]], sub[: h - y0])
        for m in self.members:
            sp = self.sprites[m["kind"]]
            ph = ((beat_t / BEAT) + m["ph"]) % 1.0 if beat_t > 0 else 0.5
            if ph < 0.16:
                pump = float(mx.ease_out_cubic(ph / 0.16))
            else:
                pump = 1.0 - float(mx.ease_in_out((ph - 0.16) / 0.84))
            lift_px = m["amp"] * pump
            if bar is not None:
                lift_px += 1.2 * self.F * float(np.clip(bar.light_at(m["x"] / self.Wsq), 0.0, 1.0))
            ytop = m["rest"] - lift_px + rise
            xl = int(round(m["x"] / a - sp.shape[1] / 2))
            yt = int(round(ytop))
            self._stamp(mask, sp, xl, yt)
        return np.clip(mask, 0.0, 1.0)

    @staticmethod
    def _stamp(dst, sp, x, y):
        h, w = dst.shape
        sh, sw = sp.shape
        x0, y0 = max(x, 0), max(y, 0)
        x1, y1 = min(x + sw, w), min(y + sh, h)
        if x0 >= x1 or y0 >= y1:
            return
        sub = dst[y0:y1, x0:x1]
        np.maximum(sub, sp[y0 - y: y1 - y, x0 - x: x1 - x], out=sub)

    def _embers(self, bg, tau, env):
        e = self.embers
        age = np.mod(tau / e["P"] + e["ph"], 1.0)
        y = e["y0"] - age * e["rise"]
        x = (e["x"] + e["drift"] * np.sin(math.tau * (age * 1.3 + e["ph"]))) / self.a
        v = 0.95 * (1.0 - age) ** 1.4 * env
        rs.splat_aa(bg, x, y, v, mode="max")

    def _letters(self, L_a, tau):
        """Resting / slamming letters into the coverage layer; returns a flash layer."""
        flash = None
        for i, T in enumerate(SLAMS):
            e = tau - T
            if e < -SLAM_DUR:
                continue
            if e < 0.0:  # incoming
                p = (e + SLAM_DUR) / SLAM_DUR
                for j, wgt in enumerate((1.0, 0.45, 0.25, 0.14)):
                    pj = p - j * 0.07
                    if pj < 0:
                        break
                    k = 1.0 + 5.2 * (1.0 - pj ** 2.4)
                    self._draw_scaled(L_a, i, k, (0.25 + 0.75 * pj * pj) * wgt)
            elif e < 0.32:  # bounce
                k = 1.0 - 0.07 * math.exp(-e / 0.06) * math.cos(e * 38.0)
                self._draw_scaled(L_a, i, k, 1.0)
                if e < 0.12:
                    if flash is None:
                        flash = np.zeros_like(L_a)
                    by0, by1, bx0, bx1, cov = self.letters[i]
                    sub = flash[by0:by1, bx0:bx1]
                    np.maximum(sub, cov * 0.45 * (1.0 - e / 0.12), out=sub)
            else:
                by0, by1, bx0, bx1, cov = self.letters[i]
                sub = L_a[by0:by1, bx0:bx1]
                np.maximum(sub, cov, out=sub)
        return flash

    def _draw_scaled(self, L_a, i, k, alpha):
        ch = WORD[i]
        adv = G.GLYPHS[ch][0]
        sc = self.s * k
        cx, cy = self.Xc[i], self.Cy
        hw = (adv * 0.5 + 6) * sc
        hh = (G.CAP * 0.5 + 6) * sc
        a = self.a
        x0 = max(0, int((cx - hw) / a))
        x1 = min(self.w, int((cx + hw) / a) + 1)
        y0 = max(0, int(cy - hh))
        y1 = min(self.h, int(cy + hh) + 1)
        if x0 >= x1 or y0 >= y1:
            return
        ppu = 1.0 if sc < 1.3 else 3.0
        bmp, _, pad = _bitmap(ch, ppu)
        u = adv * 0.5 + (self.xq[x0:x1] - cx) / sc
        v = G.CAP * 0.5 - (self.yq[y0:y1] - cy) / sc
        U, V = np.broadcast_arrays(((u + pad) * ppu)[None, :], ((G.CAP + pad - v) * ppu)[:, None])
        cov = rs.sample_bilinear(bmp, U, V)
        sub = L_a[y0:y1, x0:x1]
        np.maximum(sub, cov * alpha, out=sub)

    def _slab(self, L_a, bg, tau, lift):
        ts = tau - T_SLAB0
        D = 32.0 * lift
        yaw = lift * 0.42 * math.sin(math.tau * ts / 7.4)
        pitch = lift * (0.14 + 0.2 * math.sin(math.tau * ts / 5.3 + 0.8))
        roll = lift * 0.07 * math.sin(math.tau * ts / 6.1 + 2.0)
        R = mx.euler(yaw, pitch, roll).astype(np.float64)
        a3, b3, c3 = R[:, 0], R[:, 1], R[:, 2]
        s = self.s * (1.0 + 0.05 * lift)
        A = np.array([[a3[0], b3[0]], [-a3[1], -b3[1]]]) * s
        Ai = np.linalg.inv(A)
        ext = np.array([-c3[0], c3[1]]) * s
        TW, CAP = self.TW, G.CAP
        Cx, Cy = self.Cx, self.Cy - 0.04 * self.C * lift
        pts = []
        for cu in (-TW / 2 - 6, TW / 2 + 6):
            for cv in (-CAP / 2 - 10, CAP / 2 + 10):
                p = A @ np.array([cu, cv])
                pts.append(p)
                pts.append(p + D * ext)
        pts = np.array(pts)
        a = self.a
        x0 = max(0, int((Cx + pts[:, 0].min()) / a) - 2)
        x1 = min(self.w, int((Cx + pts[:, 0].max()) / a) + 3)
        y0 = max(0, int(Cy + pts[:, 1].min()) - 2)
        y1 = min(self.h, int(Cy + pts[:, 1].max()) + 3)
        if x0 >= x1 or y0 >= y1:
            self._slab_val = None
            return
        Xb = (self.xq[x0:x1] - Cx)[None, :]
        Yb = (self.yq[y0:y1] - Cy)[:, None]
        u = Ai[0, 0] * Xb + Ai[0, 1] * Yb + TW / 2
        v = Ai[1, 0] * Xb + Ai[1, 1] * Yb + CAP / 2
        lam = 150.0
        ph = math.tau * u / lam - ts * 2.6
        rip = (7.0 * lift) * np.sin(ph)
        ppu = 1.0 if s < 1.15 else 2.0
        bmp, _, pad = _bitmap(WORD, ppu)
        Fm = rs.sample_bilinear(bmp, (u + pad) * ppu, (CAP + pad - (v - rip)) * ppu).astype(F32)
        face = (0.92 + 0.14 * np.cos(ph)).astype(F32) * self.face_tex[y0:y1, x0:x1]
        hatch = self.hatch[y0:y1, x0:x1]
        val = np.zeros_like(Fm)
        al = np.zeros_like(Fm)
        ext_px = math.hypot(ext[0] / a, ext[1]) * D
        K = int(np.clip(ext_px / 1.0, 3, 26))
        for k in range(K, 0, -1):
            o = ext * (D * k / K)
            ix, iy = int(round(o[0] / a)), int(round(o[1]))
            Fs = rs.shift(Fm, ix, iy)
            shade = (0.30 + 0.32 * (1.0 - k / K)) * hatch
            val = val * (1.0 - Fs) + shade * Fs
            np.maximum(al, Fs, out=al)
        val = val * (1.0 - Fm) + face * Fm
        np.maximum(al, Fm, out=al)
        # hard cast shadow onto the background
        sx_ = int(round(0.075 * self.C * lift / a))
        sy_ = int(round(0.06 * self.C * lift))
        full = np.zeros((self.h, self.w), dtype=F32)
        full[y0:y1, x0:x1] = al
        bg *= 1.0 - 0.9 * rs.shift(full, sx_, sy_)
        L_a[y0:y1, x0:x1] = al
        vf = np.zeros((self.h, self.w), dtype=F32)
        vf[y0:y1, x0:x1] = val
        self._slab_val = vf

    def _drips(self, out, tau):
        for d in self.drips:
            e = tau - d["t0"]
            if e <= 0:
                continue
            L = int(d["L"] * float(mx.ease_out_cubic(min(1.0, e / d["grow"]))))
            if L < 1:
                continue
            x, y0, wd = d["x"], d["y0"], d["wd"]
            if x < 0 or x + wd > self.w:
                continue
            y1 = min(self.h, y0 + L)
            seg = out[y0:y1, x: x + wd]
            np.maximum(seg, 0.9, out=seg)
            yb = min(self.h - 1, y1)
            xb0, xb1 = max(0, x - 1), min(self.w, x + wd + 1)
            out[max(0, yb - 1): yb + 1, xb0:xb1] = np.maximum(out[max(0, yb - 1): yb + 1, xb0:xb1], 0.95)

    def _bursts(self, out, tau):
        a = self.a
        for i, T in enumerate(SLAMS):
            e = tau - T
            if not (0.0 <= e < 0.36):
                continue
            q = e / 0.36
            cx, cy = self.Xc[i], self.Cy
            Rl = self.C * 0.62
            n = 18
            ang = (np.arange(n) + _h(self.seed, i) ) * (math.tau / n)
            ra = (0.75 + 0.9 * q) * Rl
            rb = (1.0 + 1.6 * q) * Rl * (0.8 + 0.4 * np.abs(np.sin(ang * 3.7 + i)))
            v = (1.0 - q) ** 2 * 1.1
            rs.lines(out, (cx + np.cos(ang) * ra * 1.3) / a, cy + np.sin(ang) * ra * 0.8,
                     (cx + np.cos(ang) * rb * 1.3) / a, cy + np.sin(ang) * rb * 0.8, v, mode="max")
            rr = (0.55 + 1.5 * q) * Rl
            th = np.linspace(0, math.tau, 64)
            pts = np.stack([(cx + np.cos(th) * rr * 1.35) / a, cy + np.sin(th) * rr * 0.85], 1)
            rs.polyline(out, pts, 0.85 * (1.0 - q) ** 1.5, closed=True, mode="max")

    def _shake(self, tau):
        dx = dy = 0.0
        for i, T in enumerate(SLAMS):
            e = tau - T
            if 0.0 <= e < 0.45:
                amp = math.exp(-e / 0.085)
                ang = _h(self.seed, i, "shake") * math.tau
                dx += amp * 3.0 * self.sx_ * math.cos(ang + e * 55.0)
                dy += amp * 1.1 * self.sy_ * math.sin(ang * 1.7 + e * 47.0)
        return int(round(dx)), int(round(dy))

    def _overlays(self, f, tau, bar, wipe_x, decay):
        cols = self.cols
        cut = -1 if wipe_x is None else int(wipe_x * cols)
        # kicker (typewriter)
        if tau >= T_KICK:
            n = int((tau - T_KICK) * 26.0)
            txt = KICKER[:n]
            c0 = int((self.Cx - self.TW * 0.5 * self.s) / self.a / self.sx_)
            txt = "".join(ch if (c0 + j) > cut else " " for j, ch in enumerate(txt))
            f.text(c0, self.r_kick, txt, ink=0.86)
        # ticker pouring out of the megaphone
        if tau >= T_TICK + 0.5:
            width = self.mega_c0
            if width > 4:
                L = len(TICKER_RU)
                off = int((tau - T_TICK - 0.5) * 9.0)
                reveal = min(width, int((tau - T_TICK - 0.5) * 9.0))
                chars = []
                for c in range(width):
                    if c < width - reveal or c <= cut:
                        chars.append(" ")
                        continue
                    k = (c + off) % L
                    ch = TICKER_RU[k]
                    if bar is not None and float(bar.light_at((c + 0.5) / cols)) > 0.3:
                        ch = TICKER_EN[k]
                    chars.append(ch)
                f.text(0, self.r_tk, "".join(chars), ink=0.95)

    def _misregister(self, f, tau, decay):
        rows = self.rows
        bands = []
        for i, T in enumerate(SLAMS):
            e = tau - T
            if 0.0 <= e < 0.2:
                for j in range(3):
                    r0 = int(_h(self.seed, i, j, "r") * rows)
                    hh = 1 + int(_h(self.seed, i, j, "h") * 4)
                    sh = (1 + int(_h(self.seed, i, j, "s") * 3)) * (1 if _h(self.seed, i, j, "d") < 0.5 else -1)
                    bands.append((r0, hh, sh))
        if decay > 0.35:
            slot = int(tau * 6)
            if _h(self.seed, slot, "slip") < 0.45 * decay:
                r0 = int(_h(self.seed, slot, "r") * rows)
                bands.append((r0, 1 + int(_h(self.seed, slot, "h") * 6), 1 if _h(self.seed, slot) < 0.5 else -2))
        if not bands:
            return

        def roll(chars, ink, lock, bands=bands):
            for (r0, hh, sh) in bands:
                r1 = min(chars.shape[0], r0 + hh)
                chars[r0:r1] = np.roll(chars[r0:r1], sh, axis=1)
                ink[r0:r1] = np.roll(ink[r0:r1], sh, axis=1)
                lock[r0:r1] = np.roll(lock[r0:r1], sh, axis=1)

        f.custom(roll)
