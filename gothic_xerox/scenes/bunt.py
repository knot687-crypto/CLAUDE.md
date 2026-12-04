"""Plate III -- БУНТ (riot, in russian).

A constructivist / punk xerox poster that assembles itself, rises up, rots
through copy generations and is copied afresh.  Letterforms are original
(see _bunt_glyphs.py); no political symbols, only type and abstract
geometry (bars, a wedge, a disc, a megaphone, a crowd of raised fists).

POSTER LAYOUT (rows, top -> bottom)
    plate marks | kicker  В С Е   Н А   У Л И Ц Ы | the word БУНТ! (~45 %
    of the page height, 88 % of its width) | speed wedge | ticker band with
    the megaphone at its right end | the crowd zone: two diagonal beams, a
    rising disc and haze behind black, rim-lit raised fists | caption.

STORYBOARD (40 s, seamless loop on t mod 40)
   0.0  black page; crop marks, registration targets and a grey step wedge
        flicker in.
   1.2  SLAM Б   each letter drops from ~6x scale with a zoom smear, hits the
   2.0  SLAM У   page: frame shake, misregistered row bands, a page flash,
   2.8  SLAM Н   radial speed lines + a shock ring, and ink drops that fly
   3.6  SLAM Т   up and splat above the word (big ones drip back down).
   4.6  SLAM !   (the hardest hit)
   5.3  geometry sweeps in: a wide mid-tone diagonal beam and a thin dashed
        one slice up through the (still empty) crowd zone; the speed wedge
        stabs in under the word; the kicker types itself.
   7.0  the megaphone slides in and pulses sound arcs; the ticker rules
        draw and "БУНТ · МЯТЕЖ · ВОССТАНИЕ ·" pours out of it, crawling left.
   8.6  a big disc rises behind the crowd zone, haze glows up.
   9.6  the crowd rises: raised fists, black with a rim of light, pump to
        a 116 bpm chant.
  12.5  the word lifts off the page as a 3D slab: extrudes (shaded sides),
        tilts and ripples like a banner carried over the crowd.
  21.5  the slab settles back; the finished poster holds and chants.
  29.0  generational decay: posterise, bleed, contrast, toner erosion
        blotches, a ghosted double image, slipping rows, worn ticker type.
  36.4  a scan lamp re-copies the page onto a clean black sheet  -> 0.0

COPIER BAR (each pass of the engine's lamp): fists under the light surge
up, the megaphone blasts (bigger, brighter arcs), toner eroded by decay is
restored under the lamp, and the ticker under the light is *translated*:
RIOT · MUTINY · UPRISING.

TECHNIQUE
  * Legibility first.  Letter faces are drawn overexposed (FACE = 1.25) so
    the mapper's flat-cell ramp lands on a steady '@' fill.  Edges come from
    exact 4x4-AA polygon coverage, so they get the shape glyphs.  Every
    letter state has an anisotropic keyline: a separable box blur of the
    letter coverage with a hard gain.  It knocks the background out to
    pure black about 1 cell around every letter and fills counters,
    crotches and stencil gaps.
  * The background geometry never shares the letters' texture and stays
    out of the word band, so counters remain pure black.  The beams are a
    flat ':'/'+' tone and a dashed stroke.  The disc is a flat 'x'/'X' tone
    and the haze makes ramp rows.  Fists are black holes cut through all
    of it, with a 1 px rim light so they also read against the black page.
    GLYPH_SET drops '<' '>' '~' from the engine default: on thin horizontal
    strokes they win by a hair over '=' / '-' and read as noise.
  * Slams: per-letter bitmaps sampled with a separable bilinear lookup.
    The scale is axis-aligned, so each frame costs two 1-D gathers.
  * 3D slab: orthographic projection of the rotated word plane.  The face
    is inverse-mapped per pixel with a cloth ripple; the extrusion is K
    shifted copies of the face mask painted back to front with a depth
    shade (':' -> '+' -> 'x'), all inside the slab's bounding box.
  * Bars and wedge: precomputed sparse coverage revealed by animated
    thresholds.  Sprites (fists, heads) are SDF-rasterised once per size
    and stamped per frame.
  * Decay drives the copier through f.fx (posterize, bleed, contrast,
    grain, dropout, text wear, specks) relative to the user's wear setting.
    In-scene it adds erosion on a rank-normalised fbm field, a
    misregistered ghost and slipping rows.  f.fx["jitter"] is set on the
    hits, but the engine only reads jitter from its own parameters, so the
    visible misregistration is done here with f.custom row rolls.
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
SLAMS = (1.2, 2.0, 2.8, 3.6, 4.6)
SLAM_DUR = 0.26
BPM = 116.0
BEAT = 60.0 / BPM
FACE = 1.25          # letter-face light: overexposed -> a steady '@' fill

T_MARKS = 0.3
T_BAR1, T_BAR2 = 5.3, 5.65
T_WEDGE = 6.0
T_KICK = 6.3
T_MEGA = 7.0
T_TICK = 7.5
T_SUN = 8.6
T_CROWD = 9.6
T_SLAB0, T_SLAB1 = 12.5, 21.5
T_DECAY0, T_DECAY1 = 29.0, 36.0
T_WIPE0, T_WIPE1 = 36.4, 39.6

TICKER_RU = "БУНТ · МЯТЕЖ · ВОССТАНИЕ · "
TICKER_EN = "RIOT · MUTINY · UPRISING · "
KICKER = "В С Е   Н А   У Л И Ц Ы"

_BMP = {}  # (text, ppu) -> (bitmap, advance, pad)   (class-level cache)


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


def _eob(t, s=1.70158):
    t = _clip01(t) - 1.0
    return t * t * ((s + 1) * t + s) + 1.0


def _eoc(t):
    t = _clip01(t)
    return 1.0 - (1.0 - t) ** 3


def _sample_sep(bmp, xs, ys):
    """Separable bilinear lookup of ``bmp`` at pixel coords ``xs`` (nx,) x ``ys`` (ny,)."""
    H, W = bmp.shape
    x = np.clip(xs - 0.5, 0.0, W - 1.001)
    y = np.clip(ys - 0.5, 0.0, H - 1.001)
    x0 = x.astype(np.int64)
    y0 = y.astype(np.int64)
    fx = (x - x0).astype(F32)
    fy = (y - y0).astype(F32)[:, None]
    r = bmp[y0] * (1.0 - fy) + bmp[y0 + 1] * fy
    return r[:, x0] * (1.0 - fx) + r[:, x0 + 1] * fx


def _stamp(dst, sp, x, y):
    h, w = dst.shape
    sh, sw = sp.shape
    x0, y0 = max(x, 0), max(y, 0)
    x1, y1 = min(x + sw, w), min(y + sh, h)
    if x0 >= x1 or y0 >= y1:
        return
    sub = dst[y0:y1, x0:x1]
    np.maximum(sub, sp[y0 - y: y1 - y, x0 - x: x1 - x], out=sub)


def _rbox(px, py, x0, x1, y0, y1, r):
    cx_, cy_ = (x0 + x1) * 0.5, (y0 + y1) * 0.5
    qx = np.abs(px - cx_) - ((x1 - x0) * 0.5 - r)
    qy = np.abs(py - cy_) - ((y1 - y0) * 0.5 - r)
    return np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2) + np.minimum(np.maximum(qx, qy), 0) - r


class Plate(Scene):
    NAME = "bunt"
    PLATE = "III"
    TITLE = "БУНТ"
    SUBTITLE = "riot, in russian"
    DURATION = 40.0
    SX, SY = 2, 4
    COLOR_MOD = 0.8
    # engine default minus '<' '>' '~': on thin horizontal strokes those beat
    # '=' / '-' by a hair and turn rules and wedges into '<<>>~' noise
    GLYPH_SET = " .,:;'`\"^-_=+*!|/\\()#%&@"
    XEROX = {"contrast": 1.3, "streaks": 3, "streak_ink": 0.17, "dust": 50, "hairs": 3, "grain": 0.05}

    # ------------------------------------------------------------------ setup
    def setup(self, f):
        h, w, a = f.h, f.w, f.aspect
        sx, sy = f.sx, f.sy
        self.h, self.w, self.a, self.sx_, self.sy_ = h, w, a, sx, sy
        self.rows, self.cols = rows, cols = f.rows, f.cols
        Wsq = w * a
        self.Wsq = Wsq
        self.xq = ((np.arange(w, dtype=F32) + 0.5) * a).astype(F32)
        self.yq = (np.arange(h, dtype=F32) + 0.5).astype(F32)
        rng = np.random.default_rng(self.seed * 7919 + 3)

        # ---------------------------------------------------- vertical layout
        self.r_kick = 2 if rows < 34 else 3
        top_row = self.r_kick + 2
        self.xs_l, TW = G.layout(WORD)
        self.TW = TW
        spare = 10 if rows >= 24 else 7
        C = min(0.46 * h, 0.88 * Wsq * G.CAP / TW, (rows - top_row - spare) * sy)
        C = max(C, 3.0 * sy)
        self.C = C
        self.s = s = C / G.CAP
        self.y_wt = top_row * sy
        self.y_wb = self.y_wt + C
        self.Cx = Wsq * 0.5
        self.Cy = self.y_wt + C * 0.5
        r_w = int(math.ceil(self.y_wb / sy))
        self.r_wedge = min(r_w + (1 if rows >= 30 else 0), rows - 5)
        self.r_tk = self.r_wedge + 1
        self.r_rule = self.r_tk + 1
        self.y_zone0 = int((self.r_rule + 1) * sy)
        self.zh = max(h - self.y_zone0, 0)
        self.Xc = [self.Cx + (x0 + G.GLYPHS[ch][0] * 0.5 - TW * 0.5) * s for ch, x0 in zip(WORD, self.xs_l)]
        self.word_x0 = (self.Cx - TW * 0.5 * s) / a
        self.word_x1 = (self.Cx + TW * 0.5 * s) / a

        # keyline: box radii (px) and gain -> ~1 cell of pure black round letters
        self.kr = (max(2, int(round(1.5 * sx))), max(3, int(round(1.25 * sy))))
        self.kgain = 9.0

        # -------------------------------------------------- resting letters
        self.letters = []
        Lr = np.zeros((h, w), dtype=F32)
        ss = 4
        for i, (ch, x0) in enumerate(zip(WORD, self.xs_l)):
            adv, adds, subs = G.GLYPHS[ch]
            bx0 = int(max(0, math.floor((self.Cx + (x0 - 3 - TW / 2) * s) / a)))
            bx1 = int(min(w, math.ceil((self.Cx + (x0 + adv + 3 - TW / 2) * s) / a) + 1))
            by0 = int(max(0, math.floor(self.y_wt - 3)))
            by1 = int(min(h, math.ceil(self.y_wb + 3) + 1))

            def to_px(poly, x0=x0, bx0=bx0, by0=by0):
                p = np.asarray(poly, dtype=np.float64)
                xx = self.Cx + (p[:, 0] + x0 - TW / 2) * s
                yy = self.Cy - (p[:, 1] - G.CAP / 2) * s
                return np.stack([(xx / a - bx0) * ss, (yy - by0) * ss], 1)

            cov = G.rasterize(adds, subs, to_px, by1 - by0, bx1 - bx0, ss)
            self.letters.append((by0, by1, bx0, bx1, cov))
            sub = Lr[by0:by1, bx0:bx1]
            np.maximum(sub, cov, out=sub)
        self.L_rest = Lr
        self.K_rest = self._keyline(Lr)
        self.V_rest = (Lr * FACE).astype(F32)

        # ------------------------------------------------------- textures
        gy, gx = np.mgrid[0:h, 0:w].astype(F32)
        e = nz.fbm2(gx * 0.05 * a, gy * 0.05, octaves=4, seed=self.seed + 23)
        e = e + 0.22 * nz.perlin2(gx * 0.33 * a, gy * 0.33, seed=self.seed + 29)
        order = np.argsort(e, axis=None)
        rank = np.empty(order.size, dtype=F32)
        rank[order] = np.linspace(0, 1, order.size, dtype=F32)
        self.erode_tex = rank.reshape(h, w)
        X = gx * a + 0.5 * a
        Y = gy + 0.5

        # ----------------------------------------------------------- bars
        y_lo = 1.2 * sy
        y_hi = (self.r_wedge - 0.2) * sy
        kx_, ky_ = self.kr
        band = ((X / a > self.word_x0 - 2 * kx_) & (X / a < self.word_x1 + 2 * kx_)
                & (Y > self.y_wt - ky_) & (Y < self.y_wb + ky_))
        self.bars = []
        yz = self.y_zone0 + 0.5 * self.zh
        for (th, px_, py_, half_th, kind, t0, dur, val) in (
            (-0.56, 0.20 * Wsq, yz, 0.11 * C, "solid", T_BAR1, 0.7, 0.33),
            (-0.56, 0.20 * Wsq + 0.30 * C, yz, 0.03 * C, "dash", T_BAR2, 0.8, 0.8),
        ):
            cth, sth = math.cos(th), math.sin(th)
            Xr = X - px_
            Yr = Y - py_
            along = Xr * cth + Yr * sth
            across = -Xr * sth + Yr * cth
            cov = np.clip(half_th - np.abs(across) + 0.5, 0.0, 1.0)
            if kind == "dash":
                per = max(6.0, 0.07 * C)
                cov = cov * (np.mod(along / per, 1.0) < 0.62)
            cov = cov * (Y > self.y_zone0 + 1.0) * ~band
            m = cov > 0.01
            self.bars.append(dict(along=along[m].astype(F32), idx=np.flatnonzero(m), cov=cov[m].astype(F32),
                                  half_len=0.62 * math.hypot(Wsq, h), t0=t0, dur=dur, val=val))

        # ---------------------------------------------------------- wedge
        yw = (self.r_wedge + 0.5) * sy
        hw = 0.55 * sy
        xa_, xt = 0.03 * Wsq, 0.80 * Wsq
        poly = np.array([(xa_, yw - hw), (xt, yw), (xa_, yw + hw)], dtype=np.float64)
        wm = rs.poly_mask(h * 2, w * 2, np.stack([poly[:, 0] / a * 2, poly[:, 1] * 2], 1))
        wcov = wm.reshape(h, 2, w, 2).mean(axis=(1, 3)).astype(F32)
        m = wcov > 0
        self.wedge = dict(idx=np.flatnonzero(m), cov=wcov[m], along=((X[m] - xa_) / (xt - xa_)).astype(F32))

        # ------------------------------------------------------ megaphone
        hm = 2.0 * sy
        Lm = 4.2 * hm
        Mx = Wsq - 0.035 * Wsq - Lm
        My = (self.r_tk + 0.5) * sy
        self.mega_mouth = (Mx, My, hm)
        cone = [(Mx, My - hm), (Mx + 0.25 * Lm, My - 0.55 * hm), (Mx + Lm, My - 0.3 * hm),
                (Mx + Lm, My + 0.3 * hm), (Mx + 0.25 * Lm, My + 0.55 * hm), (Mx, My + hm)]
        piece = [(Mx + Lm - 1, My - 0.22 * hm), (Mx + Lm + 0.6 * hm, My - 0.16 * hm),
                 (Mx + Lm + 0.6 * hm, My + 0.16 * hm), (Mx + Lm - 1, My + 0.22 * hm)]
        handle = [(Mx + 0.55 * Lm, My + 0.3 * hm), (Mx + 0.72 * Lm, My + 0.3 * hm),
                  (Mx + 0.80 * Lm, My + 1.25 * hm), (Mx + 0.63 * Lm, My + 1.25 * hm)]
        band = [(Mx + 0.16 * Lm, My - 0.95 * hm), (Mx + 0.30 * Lm, My - 0.85 * hm),
                (Mx + 0.30 * Lm, My + 0.85 * hm), (Mx + 0.16 * Lm, My + 0.95 * hm)]
        mm = np.zeros((h * 2, w * 2), dtype=bool)
        for p in (cone, piece, handle):
            pp = np.asarray(p, dtype=np.float64)
            mm |= rs.poly_mask(h * 2, w * 2, np.stack([pp[:, 0] / a * 2, pp[:, 1] * 2], 1))
        pp = np.asarray(band, dtype=np.float64)
        bm = rs.poly_mask(h * 2, w * 2, np.stack([pp[:, 0] / a * 2, pp[:, 1] * 2], 1))
        mcov = mm.reshape(h, 2, w, 2).mean(axis=(1, 3))
        bcov = (mm & bm).reshape(h, 2, w, 2).mean(axis=(1, 3))
        mega = (mcov * 1.05 - bcov * 0.0).astype(F32)
        ys_, xs_ = np.nonzero(mega > 0)
        if ys_.size:
            my0, my1, mx0, mx1 = ys_.min(), ys_.max() + 1, xs_.min(), xs_.max() + 1
        else:
            my0, my1, mx0, mx1 = 0, 1, 0, 1
        self.mega = (my0, my1, mx0, mx1, np.ascontiguousarray(mega[my0:my1, mx0:mx1]))
        self.mega_c0 = int(max(0, (Mx - 3.2 * hm) / a / sx))  # ticker ends here (room for the arcs)

        # -------------------------------------------------- printer's marks
        self.marks = np.zeros((h, w), dtype=F32)
        L = max(3, int(0.022 * Wsq))
        segs = []
        for (cx_, cy_, sxn, syn) in ((1.5 * sx * a, 1.5 * sy, 1, 1), (Wsq - 1.5 * sx * a, 1.5 * sy, -1, 1),
                                     (1.5 * sx * a, h - 1.5 * sy, 1, -1), (Wsq - 1.5 * sx * a, h - 1.5 * sy, -1, -1)):
            segs.append((cx_ + sxn * 2, cy_, cx_ + sxn * (2 + L), cy_))
            segs.append((cx_, cy_ + syn * 2, cx_, cy_ + syn * (2 + L * 0.6)))
        for (cx_, cy_) in ((2.6 * sx * a, self.Cy), (Wsq - 2.6 * sx * a, self.Cy)):
            r = 0.85 * sy
            ang = np.linspace(0, math.tau, 24)
            pts = np.stack([(cx_ + np.cos(ang) * r) / a, cy_ + np.sin(ang) * r], 1)
            rs.polyline(self.marks, pts, 0.8, mode="max")
            segs.append((cx_ - 1.7 * r, cy_, cx_ + 1.7 * r, cy_))
            segs.append((cx_, cy_ - 1.7 * r, cx_, cy_ + 1.7 * r))
        sg = np.asarray(segs, dtype=F32)
        rs.lines(self.marks, sg[:, 0] / a, sg[:, 1], sg[:, 2] / a, sg[:, 3], 0.8, mode="max")
        nsteps = 11
        cw = 2 * sx
        c0 = w // 2 - nsteps * cw // 2
        for k in range(nsteps):
            self.marks[sy: 2 * sy, c0 + k * cw: c0 + (k + 1) * cw] = (k + 1) / nsteps * 0.98
        # the word's own zone stays clean: marks only in the margins
        self.marks[int(self.y_wt): int(self.y_wb), int(self.word_x0) - 2: int(self.word_x1) + 2] = 0.0

        for ch in WORD:
            _bitmap(ch, 1.0)
            _bitmap(ch, 3.0)
        _bitmap(WORD, 1.0 if s * 1.03 < 1.15 else 2.0)
        self._make_splatter(rng)
        self._make_zone(rng)
        self._bg = np.zeros((h, w), dtype=F32)

    def _keyline(self, L):
        k = rs.box_blur(L, self.kr[1], axis=0)
        k = rs.box_blur(k, self.kr[0], axis=1)
        return np.minimum(k * self.kgain, 1.0)

    # ------------------------------------------------------------- splatter
    def _make_splatter(self, rng):
        """Ink thrown up by each slam: blobs that land above the word (+ drips)."""
        h, w, a, s, sy = self.h, self.w, self.a, self.s, self.sy_
        val = np.zeros((h, w), dtype=F32)
        tim = np.full((h, w), np.inf, dtype=F32)
        drops, drips = [], []
        top_lo = 1.3 * sy
        top_hi = max(top_lo + 1.0, self.y_wt - 1.5)
        for i, (ch, T) in enumerate(zip(WORD, SLAMS)):
            adv = G.GLYPHS[ch][0]
            cx, hx = self.Xc[i], adv * 0.5 * s
            n = int(rng.integers(2, 5)) + (2 if ch == "!" else 0)
            for _ in range(n):
                ox = cx + (rng.random() - 0.5) * 1.8 * hx
                oy = self.y_wt + 1.0
                side = 0
                if i == 0 and rng.random() < 0.35:
                    side = -1
                elif i == len(WORD) - 1 and rng.random() < 0.45:
                    side = 1
                if side == 0:
                    lx = ox + (rng.random() - 0.5) * 2.4 * hx
                    ly = top_lo + rng.random() * (top_hi - top_lo)
                else:  # into the side margin
                    m0 = 0.0 if side < 0 else self.word_x1 * a + 2.0
                    m1 = self.word_x0 * a - 2.0 if side < 0 else self.Wsq
                    if m1 - m0 < 4:
                        continue
                    lx = m0 + rng.random() * (m1 - m0)
                    ly = self.y_wt + rng.random() * (self.y_wb - self.y_wt)
                r = s * (1.8 + rng.random() * 3.6)
                r = min(r, 0.45 * (top_hi - top_lo) + 1.0) if side == 0 else r
                tl = T + 0.07 + 0.08 * rng.random()
                drops.append((ox, oy, lx, ly, T, tl))
                th = math.atan2(ly - oy, lx - ox)
                tmp = np.zeros((h, w), dtype=F32)
                rs.disc(tmp, lx / a, ly, r, 0.97, soft=0.8, mode="max", aspect=a)
                dd, rr = r * 1.2, r * 0.55
                for _j in range(int(rng.integers(2, 5))):  # satellites trail back along the flight
                    dd += r * (0.6 + rng.random() * 0.9)
                    rr *= 0.6 + rng.random() * 0.3
                    jit = (rng.random() - 0.5) * 0.4
                    rs.disc(tmp, (lx - math.cos(th + jit) * dd) / a, ly - math.sin(th + jit) * dd * 0.6,
                            max(rr, 0.6), 0.95, soft=0.7, mode="max", aspect=a)
                for _k in range(int(rng.integers(0, 3))):  # fine spray
                    t2 = rng.random() * math.tau
                    d2 = r * (1.4 + rng.random() * 2.2)
                    rs.disc(tmp, (lx + math.cos(t2) * d2) / a, ly + math.sin(t2) * d2 * 0.5,
                            0.5 + rng.random() * 0.5, 0.9, soft=0.6, mode="max", aspect=a)
                tmp[int(self.y_wt) + 1:, int(self.word_x0): int(self.word_x1) + 1] = 0.0  # never in counters
                newer = (tmp > 0.05) & ~np.isfinite(tim)
                tim[newer] = tl
                np.maximum(val, tmp, out=val)
                if side == 0 and r > 2.4:
                    L = self.y_wt + 0.06 * self.C - (ly + r * 0.6)
                    if L > 2:
                        drips.append(dict(x=int(lx / a), y0=int(ly + r * 0.6), L=L, wd=1 if r < 3.6 else 2,
                                          t0=tl + 0.3 + rng.random() * 0.8, grow=1.5 + rng.random() * 3.0))
        self.splat_val = val
        self.splat_t = tim
        self.drops = drops
        self.drips = drips

    # ---------------------------------------------------------- crowd zone
    def _fist(self, F, arm, mirror=False, tilt=0.0):
        """Raised fist + forearm silhouette coverage, origin = top-centre."""
        a = self.a
        Ws = 1.45 * F
        Hs = 1.0 * F + arm
        pw = int(math.ceil(Ws / a)) + 2
        ph = int(math.ceil(Hs)) + 2
        ss = 3
        yy, xx = np.mgrid[0: ph * ss, 0: pw * ss].astype(F32)
        x = (xx + 0.5) / ss * a - pw * a * 0.5
        y = (yy + 0.5) / ss - 1.0
        if mirror:
            x = -x
        if tilt:
            c, s_ = math.cos(tilt), math.sin(tilt)
            x, y = c * x - s_ * (y - F), s_ * x + c * (y - F) + F
        d = _rbox(x, y, -0.5 * F, 0.5 * F, 0.14 * F, 0.82 * F, 0.17 * F)            # knuckle block
        for kx in (-0.36, -0.12, 0.12, 0.36):                                       # knuckles
            d = np.minimum(d, np.sqrt((x - kx * F) ** 2 + (y - 0.2 * F) ** 2) - 0.135 * F)
        d = np.minimum(d, _rbox(x, y, 0.30 * F, 0.62 * F, 0.36 * F, 0.70 * F, 0.12 * F))  # thumb
        taper = 0.23 * F + np.maximum(y - 0.8 * F, 0.0) * 0.06
        d = np.minimum(d, np.maximum(np.abs(x + 0.04 * F) - taper, 0.74 * F - y))     # wrist + forearm
        cov = np.clip(0.5 - d, 0, 1).reshape(ph, ss, pw, ss).mean(axis=(1, 3)).astype(F32)
        return cov

    def _make_zone(self, rng):
        h, w, a, sy, Wsq = self.h, self.w, self.a, self.sy_, self.Wsq
        zh, y0 = self.zh, self.y_zone0
        self.zone_ok = zh >= 2 * sy
        if not self.zone_ok:
            return
        zy = (np.arange(y0, h, dtype=F32) + 0.5)
        self.zy = zy
        # distance (px) of each pixel row from its cell row's line centre
        self.zdist = (np.abs(np.mod(zy, sy) / sy - 0.5) * sy).astype(F32)
        u = (zy - y0) / zh
        self.haze = (0.06 + 0.22 * np.clip(u, 0, 1) ** 1.3).astype(F32)
        # the disc
        R = min(1.0 * zh, 0.34 * Wsq)
        self.sun_R = R
        self.sun_cx = 0.56 * Wsq
        self.sun_cy = h + 0.06 * R
        self.sun_dx2 = ((self.xq - self.sun_cx) ** 2).astype(F32)
        self.sun_c0 = max(0, int((self.sun_cx - R - 2) / a))
        self.sun_c1 = min(w, int((self.sun_cx + R + 2) / a) + 1)
        # fists
        F = float(np.clip(0.065 * Wsq, 6.0, 0.4 * zh))
        self.F = F
        arm = zh + 1.2 * F
        self.sprites = [self._fist(F, arm), self._fist(F * 0.9, arm, mirror=True),
                        self._fist(F * 0.95, arm, tilt=0.12), self._fist(F * 0.86, arm, True, -0.1),
                        self._fist(F * 1.04, arm, True, 0.05)]
        n = max(3, int(Wsq / (1.32 * F)))
        members = []
        for k in range(n):
            x = (k + 0.5 + (rng.random() - 0.5) * 0.55) * Wsq / n
            kind = int(rng.integers(0, len(self.sprites)))
            back = (k % 2 == 1)
            rest = 0.10 * zh + (0.18 * zh if back else 0.0) + rng.random() * 0.12 * zh
            members.append(dict(x=x, kind=kind, rest=rest, amp=(0.25 + rng.random() * 0.2) * F,
                                ph=rng.random() * 0.12 + (0.5 if rng.random() < 0.2 else 0.0)))
        self.members = members
        # heads & shoulders along the bottom (zone-relative)
        yy, xx = np.mgrid[0:zh, 0:w].astype(F32)
        xs = (xx + 0.5) * a
        ys = yy + 0.5
        d = np.full((zh, w), 9e9, dtype=F32)
        nh = int(Wsq / (F * 0.95)) + 2
        for k in range(nh):
            hx = (k + rng.random() * 0.8 - 0.4) * Wsq / (nh - 1)
            r = F * (0.36 + rng.random() * 0.12)
            hy = zh - r * (1.5 + rng.random() * 0.8)
            d = np.minimum(d, np.sqrt((xs - hx) ** 2 + (ys - hy) ** 2) - r)
            ex = (xs - hx) / (r * 2.3)
            ey = (ys - (hy + r * 2.1)) / (r * 1.3)
            d = np.minimum(d, (np.sqrt(ex * ex + ey * ey) - 1.0) * r * 1.2)
        self.heads = np.clip(0.5 - d, 0, 1).astype(F32)
        self.zone_buf = np.zeros((zh, w), dtype=F32)
        self.crowd_buf = np.zeros((zh, w), dtype=F32)

    # ----------------------------------------------------------------- render
    def render(self, f, t):
        tau = t % CYCLE
        h, w, a, sy = self.h, self.w, self.a, self.sy_
        bar = f.bar
        bar_on = bar is not None and bar.active and bar.strength > 0.02
        barv = bar if bar_on else None
        cp = f.copier

        decay = _ss(T_DECAY0, T_DECAY1, tau)
        lift = _ss(T_SLAB0, T_SLAB0 + 1.4, tau) * (1.0 - _ss(T_SLAB1 - 1.4, T_SLAB1, tau))
        beat_t = tau - T_CROWD
        beat_ph = (beat_t / BEAT) % 1.0 if beat_t > 0 else 0.0
        beat_env = math.exp(-beat_ph * 6.0) if beat_t > 0 else 0.0

        bg = self._bg
        bg.fill(0.0)
        flat = bg.reshape(-1)

        # printer's marks
        if tau >= T_MARKS and (tau > T_MARKS + 0.35 or _h(self.seed, int(tau * 30)) > 0.4):
            np.maximum(bg, self.marks, out=bg)

        # diagonal bars & wedge (revealed along their axis)
        for b in self.bars:
            e = _clip01((tau - b["t0"]) / b["dur"])
            if e <= 0:
                continue
            head = -b["half_len"] + 2 * b["half_len"] * _eoc(e)
            cov = b["cov"] * np.clip(head - b["along"] + 0.5, 0, 1)
            flat[b["idx"]] = np.maximum(flat[b["idx"]], cov * b["val"])
        e = _clip01((tau - T_WEDGE) / 0.5)
        if e > 0:
            head = float(mx.ease_out_expo(e)) * 1.02
            cov = self.wedge["cov"] * np.clip((head - self.wedge["along"]) * 30 + 0.5, 0, 1)
            v = 0.95 + 0.25 * beat_env
            flat[self.wedge["idx"]] = np.maximum(flat[self.wedge["idx"]], cov * v)

        # ticker band rules
        if tau >= T_TICK:
            e = _eoc((tau - T_TICK) / 0.8)
            xe = int(e * w)
            yb = int((self.r_rule + 0.5) * sy)
            if yb < h:
                bg[yb, :xe] = np.maximum(bg[yb, :xe], 0.9)

        # megaphone + sound arcs
        blast = 0.0
        if barv is not None:
            blast = float(np.clip(barv.light_at(self.mega_mouth[0] / self.Wsq), 0, 1.5))
        k_m = _clip01((tau - T_MEGA) / 0.45)
        if k_m > 0:
            my0, my1, mx0, mx1, mg = self.mega
            dx = int((1.0 - _eob(k_m, 1.2)) * self.w * 0.25)
            x0 = mx0 + dx
            x1 = min(w, mx1 + dx)
            if x1 > x0:
                sub = bg[my0:my1, x0:x1]
                np.maximum(sub, mg[:, : x1 - x0] * (1.0 + 0.3 * blast), out=sub)
            if k_m >= 1.0:
                self._arcs(bg, tau, beat_env, blast)

        # crowd zone
        if self.zone_ok and tau >= T_SUN:
            self._zone(bg, tau, beat_t, barv)

        # -------------------------------------------------- letters layer
        flash = 0.0
        if lift > 0.002:
            K, V, box = self._slab(tau, lift)
            y0, y1, x0, x1 = box
            sub = bg[y0:y1, x0:x1]
            sub *= 1.0 - K
            sub += V
            out = bg
        else:
            L, flash = self._letters(tau)
            if L is None:
                out = bg * (1.0 - self.K_rest) + self.V_rest
            else:
                K = self._keyline(L)
                out = bg * (1.0 - K) + L * FACE

        # ink splatter, drips, droplets in flight, impact bursts
        if tau >= SLAMS[0]:
            np.maximum(out, np.where(self.splat_t <= tau, self.splat_val, 0.0), out=out)
            self._drips(out, tau)
            self._drops(out, tau)
            self._bursts(out, tau)
        if flash > 0:
            out += 0.2 * flash

        # generational decay
        if decay > 0:
            thr = 0.32 * decay
            if barv is not None:
                thr = thr * (1.0 - np.clip(barv.light_at((np.arange(w, dtype=F32) + 0.5) / w), 0, 1))[None, :]
            out = np.where(self.erode_tex < thr, out * 0.1, out)
            ghost = rs.shift(out, 2 + int(decay * 2), 1)
            np.maximum(out, ghost * (0.3 * decay), out=out)
            p = cp.p if cp is not None else {}
            f.fx["posterize"] = 0 if decay < 0.2 else int(round(7 - 4 * decay))
            f.fx["bleed"] = p.get("bleed", 0.0) + 0.75 * decay
            f.fx["contrast"] = p.get("contrast", 1.3) + 0.5 * decay
            f.fx["grain"] = p.get("grain", 0.05) + 0.08 * decay
            f.fx["dropout"] = p.get("dropout", 0.012) + 0.05 * decay
            f.fx["text_wear"] = p.get("text_wear", 0.015) + 0.28 * decay
            f.fx["specks"] = p.get("specks", 0.0035) + 0.012 * decay

        # slam shake
        dx, dy = self._shake(tau)
        if dx or dy:
            out = rs.shift(out, dx, dy)
            f.fx["jitter"] = 4.0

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
        self._overlays(f, tau, barv, wipe_x)
        self._misregister(f, tau, decay)

    # -------------------------------------------------------------- pieces
    def _arcs(self, bg, tau, beat_env, blast):
        """Sound arcs pulsing out of the megaphone mouth."""
        Mx, My, hm = self.mega_mouth
        a = self.a
        n = 3
        ang = np.linspace(-0.62, 0.62, 11) + math.pi
        xs0, ys0, xs1, ys1, vs = [], [], [], [], []
        for j in range(n):
            q = (tau * 1.9 + j / n) % 1.0
            r = hm * (1.1 + 1.9 * q) * (1.0 + 0.25 * blast)
            v = (0.95 * (1.0 - q) ** 0.8) * (0.75 + 0.35 * beat_env + 0.4 * blast)
            px = (Mx + np.cos(ang) * r) / a
            py = My + np.sin(ang) * r * 0.95
            xs0.append(px[:-1])
            ys0.append(py[:-1])
            xs1.append(px[1:])
            ys1.append(py[1:])
            vs.append(np.full(px.size - 1, v, dtype=F32))
        rs.lines(bg, np.concatenate(xs0), np.concatenate(ys0), np.concatenate(xs1), np.concatenate(ys1),
                 np.concatenate(vs), mode="max")

    def _zone(self, bg, tau, beat_t, bar):
        """Line-halftone disc + haze behind black, rim-lit raised fists."""
        y0 = self.y_zone0
        zone = bg[y0:]
        zb = self.zone_buf
        sy = self.sy_
        k_sun = _clip01((tau - T_SUN) / 2.2)
        env = _ss(T_SUN, T_SUN + 2.5, tau)
        # haze: flat tones -> clean ramp rows (':' ';' '+' '=')
        zb[:] = (self.haze * env)[:, None]
        # the disc rises from below the page
        R = self.sun_R
        cy = self.sun_cy + (1.0 - _eoc(k_sun)) * (R * 1.3 + self.zh)
        c0, c1 = self.sun_c0, self.sun_c1
        dy = self.zy - cy
        rows = np.abs(dy) < R + 1
        if c1 > c0 and rows.any():
            r0 = int(np.argmax(rows))
            r1 = len(rows) - int(np.argmax(rows[::-1]))
            dd = np.sqrt(self.sun_dx2[None, c0:c1] + (dy[r0:r1] ** 2)[:, None])
            inside = np.clip(R - dd + 0.5, 0.0, 1.0)
            tone_d = 0.62 + 0.18 * np.clip((self.zy[r0:r1] - (cy - R)) / (1.2 * R), 0.0, 1.0)
            sub = zb[r0:r1, c0:c1]
            np.maximum(sub, tone_d[:, None] * inside, out=sub)
        # crowd silhouettes
        c_env = _ss(T_CROWD, T_CROWD + 1.6, tau)
        if c_env > 0:
            cm = self._crowd(c_env, beat_t, bar)
            # rim light: 1 px outline outside the silhouette
            dil = cm.copy()
            np.maximum(dil[:, 1:], cm[:, :-1], out=dil[:, 1:])
            np.maximum(dil[:, :-1], cm[:, 1:], out=dil[:, :-1])
            np.maximum(dil[1:], cm[:-1], out=dil[1:])
            np.maximum(dil[:-1], cm[1:], out=dil[:-1])
            rim = (dil - cm) * (0.75 + 0.3 * np.maximum(zb, zone))
            zb *= 1.0 - cm
            zone *= 1.0 - cm
            np.maximum(zb, rim, out=zb)
        np.maximum(zone, zb, out=zone)

    def _crowd(self, env, beat_t, bar):
        mask = self.crowd_buf
        mask.fill(0.0)
        zh, a, F = self.zh, self.a, self.F
        rise = (1.0 - _eoc(env)) * (zh + 1.5 * F)
        bob = 1 if (beat_t > 0 and ((beat_t / BEAT) % 1.0) < 0.2) else 0
        rb = int(round(rise)) - bob
        if rb < zh:
            if rb >= 0:
                mask[rb:] = self.heads[: zh - rb]
            else:
                mask[:] = self.heads
        for m in self.members:
            sp = self.sprites[m["kind"]]
            ph = ((beat_t / BEAT) + m["ph"]) % 1.0 if beat_t > 0 else 0.5
            if ph < 0.16:
                pump = _eoc(ph / 0.16)
            else:
                pump = 1.0 - float(mx.ease_in_out((ph - 0.16) / 0.84))
            lift_px = m["amp"] * pump
            if bar is not None:
                lift_px += 0.9 * F * float(np.clip(bar.light_at(m["x"] / self.Wsq), 0.0, 1.0))
            ytop = m["rest"] - lift_px + rise
            _stamp(mask, sp, int(round(m["x"] / a - sp.shape[1] / 2)), int(round(ytop)))
        return mask

    def _letters(self, tau):
        """Letters in their current slam state -> (coverage or None if at rest, page flash)."""
        if tau >= SLAMS[-1] + 0.32:
            return None, 0.0
        L = np.zeros((self.h, self.w), dtype=F32)
        flash = 0.0
        for i, T in enumerate(SLAMS):
            e = tau - T
            if e < -SLAM_DUR:
                continue
            if e < 0.0:  # incoming: zoom from huge with a smear of ghosts
                p = (e + SLAM_DUR) / SLAM_DUR
                for j, wgt in enumerate((1.0, 0.42, 0.2)):
                    pj = p - j * 0.08
                    if pj < 0:
                        break
                    k = 1.0 + 5.2 * (1.0 - pj ** 2.4)
                    self._draw_scaled(L, i, k, (0.3 + 0.7 * pj * pj) * wgt)
            elif e < 0.32:  # impact bounce
                k = 1.0 - 0.07 * math.exp(-e / 0.06) * math.cos(e * 38.0)
                self._draw_scaled(L, i, k, 1.0)
                if e < 0.09:
                    flash = max(flash, 1.0 - e / 0.09)
            else:
                by0, by1, bx0, bx1, cov = self.letters[i]
                sub = L[by0:by1, bx0:bx1]
                np.maximum(sub, cov, out=sub)
        return L, flash

    def _draw_scaled(self, L, i, k, alpha):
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
        cov = _sample_sep(bmp, (u + pad) * ppu, (G.CAP + pad - v) * ppu)
        sub = L[y0:y1, x0:x1]
        np.maximum(sub, cov * alpha, out=sub)

    def _slab(self, tau, lift):
        """The word as an extruded slab, tilting and rippling like a banner.

        Returns (keyline K, light V, (y0, y1, x0, x1)) for the slab's box."""
        ts = tau - T_SLAB0
        D = 36.0 * lift
        yaw = lift * (-0.26 + 0.2 * math.sin(math.tau * ts / 7.4))
        pitch = lift * (-0.2 + 0.12 * math.sin(math.tau * ts / 5.3 + 0.8))
        roll = lift * 0.06 * math.sin(math.tau * ts / 6.1 + 2.0)
        R = mx.euler(yaw, pitch, roll).astype(np.float64)
        a3, b3, c3 = R[:, 0], R[:, 1], R[:, 2]
        s = self.s * (1.0 + 0.03 * lift)
        A = np.array([[a3[0], b3[0]], [-a3[1], -b3[1]]]) * s
        Ai = np.linalg.inv(A)
        ext = np.array([-c3[0], c3[1]]) * s
        TW, CAP = self.TW, G.CAP
        Cx = self.Cx - 0.5 * D * ext[0]
        Cy = self.Cy - 0.5 * D * ext[1] - 0.04 * self.C * lift
        pts = []
        for cu in (-TW / 2 - 6, TW / 2 + 6):
            for cv in (-CAP / 2 - 12, CAP / 2 + 12):
                p = A @ np.array([cu, cv])
                pts.append(p)
                pts.append(p + D * ext)
        pts = np.array(pts)
        a = self.a
        kx, ky = self.kr
        x0 = max(0, int((Cx + pts[:, 0].min()) / a) - kx - 2)
        x1 = min(self.w, int((Cx + pts[:, 0].max()) / a) + kx + 3)
        y0 = max(0, int(Cy + pts[:, 1].min()) - ky - 2)
        y1 = min(self.h, int(Cy + pts[:, 1].max()) + ky + 3)
        Xb = (self.xq[x0:x1] - Cx)[None, :]
        Yb = (self.yq[y0:y1] - Cy)[:, None]
        u = Ai[0, 0] * Xb + Ai[0, 1] * Yb + TW / 2
        v = Ai[1, 0] * Xb + Ai[1, 1] * Yb + CAP / 2
        ph = math.tau * u / 150.0 - ts * 2.6
        rip = (7.0 * lift) * np.sin(ph)
        ppu = 1.0 if s < 1.15 else 2.0
        bmp, _, pad = _bitmap(WORD, ppu)
        Fm = rs.sample_bilinear(bmp, (u + pad) * ppu, (CAP + pad - (v - rip)) * ppu).astype(F32)
        val = np.zeros_like(Fm)
        al = np.zeros_like(Fm)
        ext_px = math.hypot(ext[0] / a, ext[1]) * D
        K = int(np.clip(ext_px / 1.2, 2, 18))
        for k in range(K, 0, -1):
            o = ext * (D * k / K)
            Fs = rs.shift(Fm, int(round(o[0] / a)), int(round(o[1])))
            shade = 0.26 + 0.26 * (1.0 - k / K)
            val += (shade - val) * Fs
            np.maximum(al, Fs, out=al)
        val += (FACE - val) * Fm
        np.maximum(al, Fm, out=al)
        Kl = self._keyline(al)
        return Kl, val, (y0, y1, x0, x1)

    def _drips(self, out, tau):
        for d in self.drips:
            e = tau - d["t0"]
            if e <= 0:
                continue
            L = int(d["L"] * _eoc(min(1.0, e / d["grow"])))
            if L < 1:
                continue
            x, y0, wd = d["x"], d["y0"], d["wd"]
            if x < 0 or x + wd > self.w:
                continue
            y1 = min(self.h, y0 + L)
            seg = out[y0:y1, x: x + wd]
            np.maximum(seg, 0.95, out=seg)
            yb = min(self.h - 1, y1)
            xb0, xb1 = max(0, x - 1), min(self.w, x + wd + 1)
            sub = out[max(0, yb - 1): yb + 1, xb0:xb1]
            np.maximum(sub, 0.95, out=sub)

    def _drops(self, out, tau):
        """Ink drops in flight: short bright streaks from the letter to their landing spot."""
        sel = [d for d in self.drops if d[4] <= tau < d[5]]
        if not sel:
            return
        dd = np.asarray(sel, dtype=np.float64)
        q = (tau - dd[:, 4]) / np.maximum(dd[:, 5] - dd[:, 4], 1e-3)
        q0 = np.maximum(q - 0.35, 0.0)
        xa = dd[:, 0] + (dd[:, 2] - dd[:, 0]) * q0
        ya = dd[:, 1] + (dd[:, 3] - dd[:, 1]) * q0
        xb = dd[:, 0] + (dd[:, 2] - dd[:, 0]) * q
        yb = dd[:, 1] + (dd[:, 3] - dd[:, 1]) * q
        rs.lines(out, xa / self.a, ya, xb / self.a, yb, 1.0, mode="max", width=2)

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
            ang = (np.arange(n) + _h(self.seed, i)) * (math.tau / n)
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
                amp = math.exp(-e / 0.085) * (1.6 if WORD[i] == "!" else 1.0)
                ang = _h(self.seed, i, "shake") * math.tau
                dx += amp * 3.0 * self.sx_ * math.cos(ang + e * 55.0)
                dy += amp * 1.1 * self.sy_ * math.sin(ang * 1.7 + e * 47.0)
        return int(round(dx)), int(round(dy))

    def _overlays(self, f, tau, bar, wipe_x):
        cols = self.cols
        cut = -1 if wipe_x is None else int(wipe_x * cols)
        # kicker (typewriter), aligned with the word
        if tau >= T_KICK:
            n = int((tau - T_KICK) * 26.0)
            txt = KICKER[:n]
            c0 = int(self.word_x0 / self.sx_)
            txt = "".join(ch if (c0 + j) > cut else " " for j, ch in enumerate(txt))
            f.text(c0, self.r_kick, txt, ink=0.9, transparent=False)
        # ticker pouring out of the megaphone
        if tau >= T_TICK + 0.4:
            width = self.mega_c0
            if width > 4:
                L = len(TICKER_RU)
                off = int((tau - T_TICK - 0.4) * 9.0)
                reveal = min(width, off)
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
