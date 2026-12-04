"""ROSA -- Plate VIII: the rose window (fenestra rotunda).

Storyboard (40 s, loops seamlessly)
-----------------------------------
 0-3 s    the stone is drawn first, in the dark; then light floods the glass.
 0-10     FIG. I    ROSA COELI     12-fold: sexfoil oculus, twelve lancet petals
                                   under pointed heads, roundels between them.
 10-20    FIG. II   ROSA BOREALIS  two tiers: 8 round-headed lights inside 16
                                   split lancets, roundels on the rim.
 20-30    FIG. III  ROTA FORTUNAE  wheel window: hub, 24 colonnettes, round arcade.
 30-40    FIG. IV   ROSA FLAMMEA   flamboyant: interlaced curved daggers (mouchettes).
 Each design ends with a *bloom morph*: a ring of light opens from the centre
 and the next design swirls into place behind it (kaleidoscope).
 Throughout, the sun sweeps round the window once per loop, clouds drift over
 the glass and rays stream out of the sunlit rim into the dark nave.
 Scan bar: the glass under and behind the copier lamp blooms; as the lamp
 crosses the centre the whole window ignites -- glass blown out, rays
 flaring -- then settles as the lamp moves on.

Technique
---------
Per-pixel polar coordinates around the window centre (``f.aspect`` keeps it
round).  Every tracery member is a 2D distance function evaluated after
folding the angle by the member's own symmetry (and mirroring): rings, radial
colonnettes, pointed / round arch heads, roundels, cusped foils (union of
lobe circles -- exact through angular folding), spiral daggers.  Stone is
drawn as crisp anti-aliased bright strokes (the engraving).  Glass panes are
*flat* tones keyed by which stone shapes enclose them (rings crossed, sector
parity, inside arch heads / roundels / foils, spiral lattice cell), so the
glyph mapper renders them as calm hatching while the strokes take line
glyphs.  A cached per-design structure-tensor pass (``f.custom``) replaces
hatch glyphs that land on stone with the stroke's own direction glyph
(``| / \\ - _``) -- a cell-wide vertical stroke otherwise looks "flat" to the
mapper.  Light: periodic value-noise clouds (sampled on a circle in noise
space, so t and t+40 s match) plus a rotating sun beam.  God rays: glass
emission around the rim is binned by angle (bincount), thresholded to the
sunlit side and streamed radially outwards with travelling pulses.  The
frame (mouldings, voussoirs, square bay, spandrel quatrefoils, flanking
two-light lancets) is a static layer.  Designs are cached per canvas size;
only the incoming swirling design is evaluated live during a morph.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import mathx as mx
from ..engine import noise as nz
from ..engine import raster as rs
from ..engine.scene import Scene

TAU = 2.0 * math.pi
F32 = np.float32
T_LOOP = 40.0        # seconds for the whole cycle
SEG = 10.0           # seconds per design
MORPH = 2.6          # bloom-morph duration at the end of each segment
UP = math.pi / 2     # sector axes point straight up
NBINS = 480          # angular bins for the rays
GLASS_R = 0.985      # glass ends here; main ring at 1.0

# stroke half widths in pixels (scaled gently with the window size)
HW = {"M": 0.95, "m": 0.8, "t": 0.62, "h": 0.48}
HATCH = np.array(list("xX#%&@=+"), dtype="<U1")


# ---------------------------------------------------------------------------
# geometry helpers (all distances in units of the window radius R)
# ---------------------------------------------------------------------------
def _fold(th, n, rot):
    """Angle relative to the nearest of n axes starting at ``rot``: (phi, k)."""
    a = TAU / n
    rel = th - rot
    k = np.floor(rel / a + 0.5)
    return (rel - k * a).astype(F32), k.astype(np.int64)


def _sector_xy(rho, th, n, rot, edge):
    a = TAU / n
    phi, k = _fold(th, n, rot + (a / 2 if edge else 0.0))
    return rho * np.cos(phi), rho * np.sin(phi), k


def arch_geom(n, rs_, ka):
    a = TAU / n
    xs = rs_ * math.cos(a / 2)
    ys = rs_ * math.sin(a / 2)
    ra = ka * ys
    cy = ys - ra
    apex = xs + math.sqrt(max(ra * ra - cy * cy, 0.0))
    return xs, ys, ra, cy, apex


def _spiral_off(rho, r0, r1, twist):
    s = np.clip((rho - r0) / (r1 - r0), 0.0, 1.0)
    q = s * (math.pi / 2)
    g = np.sin(q)
    dg = np.cos(q) * (math.pi / 2) / (r1 - r0)
    return twist * g, twist * dg


def _hash01(key, seed):
    return (nz.hash2(key, seed, 17) >> np.uint32(8)).astype(F32) * F32(1.0 / 16777216.0)


# ---------------------------------------------------------------------------
# the four designs (members chosen to stay legible down to R ~ 45 px)
# ---------------------------------------------------------------------------
def _designs():
    tw = 0.62 * TAU / 8
    return [
        dict(
            name="ROSA COELI", fig="I",
            elements=[
                ("foil", 0.118, 6, "m", 1.0, UP),
                ("boss", 0.026, 1.0),
                ("ring", 0.17, "M", 1.0),
                ("spokes", 12, 0.17, 0.25, "t", 0.85, True),
                ("ring", 0.25, "M", 1.0),
                ("spokes", 12, 0.25, 0.55, "M", 1.0, True),
                ("arches", 12, 0.55, 2.0, "M", 1.0),
                ("circles", 12, 0.795, 0.098, "m", 1.0, True),
                ("circles", 12, 0.885, 0.062, "t", 0.9, False),
            ],
        ),
        dict(
            name="ROSA BOREALIS", fig="II",
            elements=[
                ("foil", 0.1, 4, "m", 1.0, UP + math.pi / 4),
                ("boss", 0.022, 1.0),
                ("ring", 0.135, "M", 1.0),
                ("spokes", 8, 0.135, 0.30, "m", 1.0, True),
                ("arches", 8, 0.30, 1.0, "m", 1.0),
                ("ring", 0.44, "M", 1.0),
                ("spokes", 16, 0.44, 0.68, "M", 1.0, True),
                ("arches", 16, 0.68, 1.6, "M", 1.0),
                ("spokes", 16, 0.44, 0.615, "h", 0.7, False),
                ("circles", 16, 0.857, 0.068, "m", 1.0, True),
            ],
        ),
        dict(
            name="ROTA FORTUNAE", fig="III",
            elements=[
                ("boss", 0.034, 1.0),
                ("ring", 0.075, "t", 0.9),
                ("ring", 0.13, "M", 1.0),
                ("spokes", 12, 0.13, 0.24, "m", 1.0, True),
                ("ring", 0.24, "M", 1.0),
                ("spokes", 24, 0.24, 0.74, "m", 1.0, True),
                ("ring", 0.47, "t", 0.85),
                ("arches", 24, 0.74, 1.0, "m", 1.0),
                ("ring", 0.865, "M", 1.0),
                ("spokes", 48, 0.865, GLASS_R, "t", 0.85, True),
            ],
        ),
        dict(
            name="ROSA FLAMMEA", fig="IV",
            elements=[
                ("foil", 0.112, 8, "m", 1.0, UP),
                ("boss", 0.024, 1.0),
                ("ring", 0.145, "M", 1.0),
                ("spiral", 8, 0.145, 0.92, tw, "M", 1.0, 1),
                ("spiral", 8, 0.145, 0.92, tw, "M", 1.0, -1),
                ("ring", 0.53, "t", 0.75),
                ("ring", 0.92, "m", 1.0),
            ],
        ),
    ]


DESIGNS = _designs()


def eval_design(D, rho, th, R, rot, sc, seed=0):
    """(coverage, stroke_light, glass_tone) for points (rho, th).

    The glass tone of a point is a hash of *which stone shapes enclose it*, so
    every pane is flat and pane borders always coincide with tracery.
    """
    cov = np.zeros(rho.shape, F32)
    sl = np.zeros(rho.shape, F32)
    key = np.zeros(rho.shape, np.int64)
    jewel = np.zeros(rho.shape, F32)
    for i, el in enumerate(D["elements"]):
        kind = el[0]
        prime = (i + 3) * 7919
        if kind == "ring":
            _, r, wk, br = el
            d = np.abs(rho - r)
            key += (rho > r) * prime
        elif kind == "spokes":
            _, n, r0, r1, wk, br, edge = el
            X, Y, k = _sector_xy(rho, th, n, rot, edge)
            Ya = np.abs(Y)
            d = np.hypot(X - np.clip(X, r0, r1), Ya)
            inr = (rho > r0) & (rho < r1)
            if edge:  # sectors between edge spokes are the axis sectors
                _, ka = _fold(th, n, rot)
                key += inr * ((ka % 2) + 1) * prime
            else:
                key += inr * ((Y > 0) + 1) * prime
        elif kind == "arches":
            _, n, rs_, ka_, wk, br = el
            a = TAU / n
            phi, _ = _fold(th, n, rot)
            X = rho * np.cos(phi)
            Y = np.abs(rho * np.sin(phi))
            xs, ys, ra, cy, _apex = arch_geom(n, rs_, ka_)
            dc = np.hypot(X - xs, Y - cy)
            d = np.where(X >= xs, np.abs(dc - ra), np.hypot(X - xs, Y - ys))
            inside = (X >= xs) & (dc < ra)
            key += inside * prime
            jewel += inside * 0.08
        elif kind == "circles":
            _, n, rc, r, wk, br, edge = el
            X, Y, _k = _sector_xy(rho, th, n, rot, edge)
            q = np.hypot(X - rc, Y)
            d = np.abs(q - r)
            inside = q < r
            key += inside * prime
            jewel += inside * 0.22
        elif kind == "foil":
            _, r, lobes, wk, br, lrot = el
            psi = th - (lrot + (rot - UP))
            b = TAU / lobes
            psi = psi - b * np.floor(psi / b + 0.5)
            sd = np.hypot(rho * np.cos(psi) - r * 0.47, rho * np.sin(psi)) - r * 0.53
            d = np.abs(sd)
            key += (sd < 0) * prime
            jewel += (sd < 0) * 0.3
        elif kind == "spiral":
            _, n, r0, r1, twist, wk, br, dirn = el
            a = TAU / n
            off, slope = _spiral_off(rho, r0, r1, twist)
            rel = th - rot - dirn * off
            phi = rel - a * np.floor(rel / a + 0.5)
            dd = rho * np.abs(phi) / np.sqrt(1.0 + (rho * slope) ** 2)
            gap = np.maximum(np.maximum(r0 - rho, rho - r1), 0.0)
            d = np.hypot(dd, gap)
            j = np.floor(rel / a).astype(np.int64)
            key += ((rho > r0) & (rho < r1)) * (j % 2 + 1) * prime
        elif kind == "boss":
            _, r, br = el
            c = np.clip((r - rho) * R + 0.5, 0.0, 1.0).astype(F32)
            np.maximum(cov, c, out=cov)
            np.maximum(sl, c * br, out=sl)
            continue
        else:
            continue
        hw = HW[wk] * sc / R
        c = np.clip((hw - d) * R + 0.5, 0.0, 1.0).astype(F32)
        np.maximum(cov, c, out=cov)
        np.maximum(sl, c * br, out=sl)
    h = _hash01(key, seed + 11)
    tone = 0.22 + 0.5 * h + jewel
    tone = np.where(rho < GLASS_R, tone, 0.0).astype(F32)
    return cov, sl, tone


def orient_glyphs(C, rows, cols, sy, sx):
    """Per-cell stroke direction glyph + cell stroke coverage from a coverage image."""
    gy, gx = np.gradient(C)
    a = rs.box_blur(gx * gx, 1).reshape(rows, sy, cols, sx).sum((1, 3))
    b = rs.box_blur(gy * gy, 1).reshape(rows, sy, cols, sx).sum((1, 3))
    c = rs.box_blur(gx * gy, 1).reshape(rows, sy, cols, sx).sum((1, 3))
    ang = 0.5 * np.arctan2(2.0 * c, a - b)
    beta = (np.degrees(ang) + 90.0) % 180.0  # line direction, y down
    Cc = C.reshape(rows, sy, cols, sx)
    wsum = Cc.sum((1, 3))
    yc = (Cc.sum(3) * np.arange(sy, dtype=F32)[None, :, None]).sum(1) / np.maximum(wsum, 1e-6) / max(sy - 1, 1)
    glyph = np.full((rows, cols), "|", dtype="<U1")
    horiz = (beta < 25.0) | (beta >= 155.0)
    glyph[horiz] = np.where(yc[horiz] > 0.62, "_", "-")
    glyph[(beta >= 25.0) & (beta < 68.0)] = "\\"
    glyph[(beta >= 112.0) & (beta < 155.0)] = "/"
    coh = np.sqrt((a - b) ** 2 + 4.0 * c * c) / np.maximum(a + b, 1e-9)
    return glyph, (wsum / (sy * sx)).astype(F32), coh.astype(F32)


# ---------------------------------------------------------------------------
class Plate(Scene):
    NAME = "rosa"
    PLATE = "VIII"
    TITLE = "ROSA"
    SUBTITLE = "fenestra rotunda"
    DURATION = 40.0
    SX, SY = 2, 4
    XEROX = {"grain": 0.035, "vignette": 0.22, "dropout": 0.008}

    _cache = {}

    def setup(self, f):
        h, w, asp = f.h, f.w, f.aspect
        key = (h, w, f.rows, f.cols, round(asp, 4), self.seed)
        cached = Plate._cache.get(key)
        if cached is not None:
            self.__dict__.update(cached)
            return
        R = min(0.405 * h, 0.94 * w * asp / 2.45)
        cx, cy = 0.5 * w, 0.5 * h
        ys, xs = np.mgrid[0:h, 0:w].astype(F32)
        u = ((xs + 0.5 - cx) * asp / R).astype(F32)
        v = (-(ys + 0.5 - cy) / R).astype(F32)
        rho = np.hypot(u, v).astype(F32)
        th = np.arctan2(v, u).astype(F32)
        sc = float(np.clip(R / 78.0, 0.85, 1.35))
        st = dict(R=R, cx=cx, cy=cy, sc=sc, h=h, w=w, rows=f.rows, cols=f.cols, sy=f.sy, sx=f.sx)
        flat_rho = rho.reshape(-1)
        flat_th = th.reshape(-1)
        disc = np.flatnonzero(flat_rho < 0.99)
        st["disc"] = disc
        st["rho_d"] = flat_rho[disc]
        st["th_d"] = flat_th[disc]
        st["u_d"] = u.reshape(-1)[disc]
        st["v_d"] = v.reshape(-1)[disc]
        st["xpage_d"] = ((xs.reshape(-1)[disc] + 0.5) / w).astype(F32)
        # static frame layer
        fcov, fsl, side_tone = self._frame(u, v, rho, th, R, sc, asp)
        st["frame_cov"] = fcov
        st["frame_sl"] = fsl
        st["side_tone"] = side_tone
        # cached designs at rest + their stroke-direction glyph grids
        st["designs"] = []
        for D in DESIGNS:
            cov, sl, tone = eval_design(D, st["rho_d"], st["th_d"], R, UP, sc, self.seed)
            C = fcov.copy()
            C.reshape(-1)[disc] = np.maximum(C.reshape(-1)[disc], cov)
            og = orient_glyphs(C, f.rows, f.cols, f.sy, f.sx)
            st["designs"].append((cov, sl, tone, og))
        # rays: rim bins and outside pixels
        bins_all = (np.floor((flat_th + math.pi) / TAU * NBINS).astype(np.int64)) % NBINS
        rim = (st["rho_d"] > 0.42) & (st["rho_d"] < 0.97)
        st["rim"] = np.flatnonzero(rim)
        st["rim_bins"] = bins_all[disc][rim]
        st["rim_count"] = np.maximum(np.bincount(st["rim_bins"], minlength=NBINS), 1).astype(F32)
        out = np.flatnonzero(flat_rho >= 0.99)
        st["out"] = out
        st["rho_o"] = flat_rho[out]
        st["th_o"] = flat_th[out]
        st["bin_o"] = bins_all[out]
        rng = np.random.default_rng(self.seed + 808)
        st["ray_phase"] = (rng.random(NBINS) * TAU).astype(F32)
        gain = rng.random(NBINS).astype(F32)
        st["ray_gain"] = (gain ** 2.5).astype(F32)  # few strong streaks
        st["ray_mask_o"] = (1.0 - np.clip(side_tone.reshape(-1)[out] * 6.0, 0.0, 1.0)).astype(F32)
        st["glow_o"] = np.exp(-np.maximum(st["rho_o"] - 1.0, 0.0) / 0.05).astype(F32)
        Plate._cache[key] = st
        self.__dict__.update(st)

    # ------------------------------------------------------------- frame layer
    def _frame(self, u, v, rho, th, R, sc, asp):
        h, w = u.shape
        cov = np.zeros((h, w), F32)
        sl = np.zeros((h, w), F32)

        def stroke(d, wk, br, mask=None):
            c = np.clip((HW[wk] * sc / R - d) * R + 0.5, 0.0, 1.0).astype(F32)
            if mask is not None:
                c = c * mask
            np.maximum(cov, c, out=cov)
            np.maximum(sl, c * br, out=sl)

        # main ring, outer moulding and voussoir joints
        stroke(np.abs(rho - 1.0), "M", 1.0)
        stroke(np.abs(rho - 1.12), "m", 0.9)
        band = ((rho > 1.0) & (rho < 1.12)).astype(F32)
        phi, _ = _fold(th, 32, UP + TAU / 64)
        stroke(np.abs(rho * np.sin(phi)), "h", 0.6, band)
        # square bay
        S = 1.2
        U = (w * 0.5) * asp / R
        Vv = (h * 0.5) / R
        box = np.maximum(np.abs(u), np.abs(v))
        stroke(np.abs(box - S), "m", 0.75)
        # spandrel quatrefoils
        dd = 1.375 / math.sqrt(2.0)
        for sx_ in (-1, 1):
            for sy_ in (-1, 1):
                qx = u - sx_ * dd
                qy = v - sy_ * dd
                q = np.hypot(qx, qy)
                psi = np.arctan2(qy, qx) - math.pi / 4
                b = TAU / 4
                psi = psi - b * np.floor(psi / b + 0.5)
                stroke(np.abs(np.hypot(q * np.cos(psi) - 0.06, q * np.sin(psi)) - 0.068), "t", 0.8)
                stroke(np.abs(q - 0.022), "h", 0.7)
        # flanking two-light lancets
        side_tone = np.zeros((h, w), F32)
        room = U - S
        if room > 0.42:
            hwl = min(0.32, room * 0.3)
            for sgn in (-1, 1):
                uc = sgn * (S + room * 0.5)
                apex = min(Vv - 0.14, 1.1)
                vs = apex - math.sqrt(3.0) * hwl
                bottom = -Vv - 0.2
                du = u - uc
                body = (np.abs(du) < hwl) & (v < vs) & (v > bottom)
                dl_ = np.hypot(du + hwl, v - vs)
                dr_ = np.hypot(du - hwl, v - vs)
                head = (v >= vs) & (dl_ < 2 * hwl) & (dr_ < 2 * hwl)
                inside = body | head
                jamb = np.where((v < vs) & (v > bottom), np.abs(np.abs(du) - hwl), 9.0)
                arc = np.where((v >= vs) & (du <= 0), np.abs(dr_ - 2 * hwl), 9.0)
                arc = np.minimum(arc, np.where((v >= vs) & (du > 0), np.abs(dl_ - 2 * hwl), 9.0))
                stroke(np.minimum(jamb, arc), "m", 0.85)
                # two lights with pointed heads + central mullion
                hws = hwl * 0.5
                vs2 = vs - 0.18
                sub_apex = vs2 + math.sqrt(3.0) * hws
                stroke(np.where((v < sub_apex - 0.02) & (v > bottom), np.abs(du), 9.0), "t", 0.8)
                key = np.zeros((h, w), np.int64)
                for j, sub in enumerate((-1, 1)):
                    d2 = du - sub * hws
                    a_l = np.hypot(d2 + hws, v - vs2)
                    a_r = np.hypot(d2 - hws, v - vs2)
                    arc_s = np.where((v >= vs2) & (d2 <= 0), np.abs(a_r - 2 * hws), 9.0)
                    arc_s = np.minimum(arc_s, np.where((v >= vs2) & (d2 > 0), np.abs(a_l - 2 * hws), 9.0))
                    stroke(arc_s, "t", 0.8)
                    inl = ((np.abs(d2) < hws) & (v < vs2)) | ((v >= vs2) & (a_l < 2 * hws) & (a_r < 2 * hws))
                    key += inl * (j + 1)
                # oculus above the lights
                oc_v = vs + 0.62 * hwl
                orr = min(0.44 * hwl, 0.22 - 0.25 * hwl)
                q = np.hypot(du, v - oc_v)
                if orr * R > 4.0:
                    stroke(np.abs(q - orr), "t", 0.85)
                    key += (q < orr) * 7
                # glass: flat tone per light, stepping down the lancet in panels
                panel = np.floor((vs2 - v) / 0.5).astype(np.int64)
                hq = _hash01(key * 131 + panel * 7 + (sgn > 0), 99)
                tone = 0.16 + 0.22 * hq + 0.12 * (key == 7)
                side_tone = np.where(inside, tone, side_tone).astype(F32)
        return cov, sl, side_tone

    # ----------------------------------------------------------------- render
    def _light(self, tau):
        """Periodic light field over the disc pixels (clouds + rotating sun beam)."""
        ang = TAU * tau / T_LOOP
        u, v, th = self.u_d, self.v_d, self.th_d
        c1 = nz.value2(u * 1.4 + 1.7 * math.cos(ang), v * 1.4 + 1.7 * math.sin(ang), self.seed + 1)
        c2 = nz.value2(u * 2.6 - 1.3 * math.sin(ang), v * 2.6 + 1.3 * math.cos(ang), self.seed + 2)
        cloud = 0.62 * c1 + 0.38 * c2
        sun = UP - ang
        sweep = 0.5 + 0.5 * np.cos(th - sun)
        return (0.25 + 0.55 * cloud + 0.75 * sweep ** 4).astype(F32), sun

    def render(self, f, t):
        tau = t % T_LOOP
        seg = int(tau // SEG) % len(DESIGNS)
        lt = tau - seg * SEG
        R = self.R
        rho, th = self.rho_d, self.th_d
        cov, sl, tone, og = self.designs[seg]
        morph_p = None
        rb = 0.0
        if lt > SEG - MORPH:
            p = (lt - (SEG - MORPH)) / MORPH
            morph_p = p
            nxt = (seg + 1) % len(DESIGNS)
            e = float(mx.ease_in_out(p))
            rb = -0.06 + 1.12 * e
            swirl = (1.0 - float(mx.ease_out_cubic(p))) * (TAU / 8.0) * 1.2
            idx = np.flatnonzero(rho < rb)
            if idx.size:
                c2, s2, t2 = eval_design(DESIGNS[nxt], rho[idx], th[idx], R, UP - swirl, self.sc, self.seed)
                cov = cov.copy()
                sl = sl.copy()
                tone = tone.copy()
                cov[idx] = c2
                sl[idx] = s2
                tone[idx] = t2
                C = self.frame_cov.copy()
                C.reshape(-1)[self.disc] = np.maximum(C.reshape(-1)[self.disc], cov)
                og = orient_glyphs(C, self.rows, self.cols, self.sy, self.sx)
        # ----- light
        L, sun = self._light(tau)
        intro_stone = float(mx.smoothstep(0.0, 1.3, t))
        intro_glass = float(mx.smoothstep(0.7, 3.2, t))
        glass = tone * L * (0.55 * intro_glass)
        stone = sl * intro_stone
        # ----- scan bar: bloom under / behind the lamp, ignition at the centre
        ig = 0.0
        b = f.bar
        if b is not None and b.active and b.strength > 0:
            rel = (b.x - self.cx / self.w) / (R / f.aspect / self.w)
            ig = float(b.strength * math.exp(-(rel / 1.1) ** 2))
            dx = self.xpage_d - b.x
            core = np.exp(-0.5 * (dx / max(b.width * 1.8, 1e-3)) ** 2)
            after = np.where(dx < 0, np.exp(dx / 0.14), 0.0)
            glass = glass * (1.0 + 2.6 * ig + 1.8 * core + 1.1 * after * b.strength)
        lum_d = glass * (1.0 - cov) + stone
        # ----- morph ring of light
        if morph_p is not None:
            amp = math.sin(math.pi * morph_p)
            ring = np.exp(-(((rho - rb) * R) / 1.8) ** 2) * (1.2 * amp)
            halo = np.exp(-np.abs((rho - rb) * R) / 7.0) * (0.22 * amp) * (rho < rb + 0.3)
            lum_d = np.maximum(lum_d, ring) + halo
        # ----- static frame + flanking lancets
        lum = f.lum
        side_light = (0.75 + 0.25 * math.sin(TAU * tau / T_LOOP * 2.0 + 1.0)) * intro_glass * (1.0 + 2.0 * ig)
        np.multiply(self.side_tone, side_light, out=lum)
        lum *= 1.0 - self.frame_cov
        lum += self.frame_sl * intro_stone
        flat = lum.reshape(-1)
        flat[self.disc] = lum_d
        # ----- rays streaming out of the sunlit rim
        E = np.bincount(self.rim_bins, weights=glass[self.rim] * (1.0 - cov[self.rim]), minlength=NBINS)
        E = (E / self.rim_count).astype(F32)
        E = (np.roll(E, 1) + 2.0 * E + np.roll(E, -1)) * 0.25
        E = np.maximum(E - (0.13 - 0.1 * ig), 0.0) * 2.2
        ro = self.rho_o
        fall = np.exp(-(ro - 1.0) / 0.75)
        pulse = 0.55 + 0.45 * np.sin(TAU * (ro * 1.2 - tau / T_LOOP * 10.0) + self.ray_phase[self.bin_o])
        rays = E[self.bin_o] * self.ray_gain[self.bin_o] * fall * pulse * self.ray_mask_o
        rays = rays * (1.0 + 2.0 * ig) + self.glow_o * (0.05 + 0.3 * ig) * intro_glass
        flat[self.out] += rays
        # ----- crisp stroke glyphs where the mapper would hatch over stone
        if ig < 0.3 and intro_stone > 0.5:
            glyph, ccov, coh = og

            def fix(chars, ink, lock, glyph=glyph, ccov=ccov, coh=coh):
                m = (ccov > 0.2) & (coh > 0.35) & np.isin(chars, HATCH)
                chars[m] = glyph[m]
                np.maximum(ink, np.where(m, 0.9, 0.0).astype(F32), out=ink)

            f.custom(fix)
        # ----- caption rides in the plate subtitle
        D = DESIGNS[seg if (morph_p is None or morph_p < 0.5) else (seg + 1) % len(DESIGNS)]
        self.SUBTITLE = "fenestra rotunda  -  fig. %s  %s" % (D["fig"], D["name"].lower())
