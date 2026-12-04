"""PLATE IX -- VIGILIA  (lux in tenebris)

A vigil of votive candles on a stone ledge, in the dark.

Storyboard (40 s loop, all times modulo LOOP)
--------------------------------------------
 0 - 12 s   Ten flames breathe and flicker.  Their light paints a warm halo on
            the ashlar wall; every candle throws long soft shadows up the wall
            and radial shadows across the ledge.  Faint wisps of smoke curl up
            from a few wicks now and then.
12 - 15 s   A draught arrives from the right: the flames lean over one after
            the other (the gust travels right -> left).  The weakest flame
            stretches, tears and is blown out.
14 - 26 s   Its wick glows as an ember while a thick white plume rises in a
            laminar thread, then breaks into curls that drift with the air.
            The left side of the wall is noticeably darker.
24 - 27 s   The ember brightens, sputters sparks and the flame is reborn,
            flaring before it settles -- the vigil endures.
30 - 33 s   A gentle counter-draught sways everything back to the left...
33 - 40 s   ...and the plume has dissipated: the loop closes on the opening.

Scan bar  : the copier lamp makes each flame it passes FLARE (taller, hotter)
            then GUTTER (shrinks, sputters) as it moves on -- a wave of
            flickering that crosses the cluster with the bar.

Technique
---------
* Static lighting is solved once per canvas size: for every flame i a
  response map R_i(pixel) is precomputed (wall/ledge/candle albedo x
  Lambert x soft inverse-square falloff x soft shadows cast by every candle
  onto the wall and across the ledge, plus translucent sub-surface glow of
  the wax under each flame).  A frame's lighting is then just
  ``tensordot(I(t), R)`` -- flicker, snuffing and flare re-light the whole
  room (shadows included) for the cost of one mat-vec.
* Flames are evaluated per pixel inside their boxes: a teardrop width
  profile around a bending, swaying centre line; hot core, dark inner cone
  at the wick, soft halo; hidden behind nearer candles via a depth map.
* Smoke is a particle *streakline* simulation: emitters spawn particles in
  sequence, a divergence-free sum-of-sines curl field (cheap, analytic)
  plus buoyancy and the draught advect them, and consecutive particles are
  joined by line segments -- 1 px threads that the shape mapper turns into
  ( ) / \\ ~ glyphs.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import mathx as mx
from ..engine import noise as nz
from ..engine import raster as rs
from ..engine.scene import Scene

F32 = np.float32
LOOP = 40.0
LEDGE_Y = 0.865      # world height of the ledge top (screen units, y down)
OBL = 0.12           # oblique factor: screen_y = world_y - OBL * depth
TOP_OBL = 0.24       # stronger obliquity for the small candle-top ellipses
Z_WALL = 0.62        # depth of the wall behind the candles

T_GUST = 12.6        # strong draught from the right
T_SNUFF = 13.75      # the weak flame tears and dies
T_EMBER_UP = 24.2    # ember brightens again
T_RELIGHT = 25.9     # flame reborn
T_GUST2 = 30.0       # gentle counter-draught

# x (units from centre), depth z (0 = front), height, radius, flame scale, kind
CANDLES = [
    (-0.52, 0.36, 0.25, 0.058, 0.92, "pillar"),
    (-0.34, 0.30, 0.36, 0.062, 0.98, "pillar"),   # the one the draught snuffs
    (-0.16, 0.46, 0.56, 0.070, 1.08, "pillar"),
    (0.04, 0.34, 0.45, 0.066, 1.02, "pillar"),
    (0.24, 0.44, 0.31, 0.062, 0.97, "pillar"),
    (0.43, 0.32, 0.19, 0.060, 0.90, "pillar"),
    (-0.25, 0.13, 0.17, 0.068, 0.90, "pillar"),
    (0.14, 0.12, 0.13, 0.076, 0.90, "pillar"),
    (-0.47, 0.05, 0.085, 0.047, 0.68, "votive"),
    (-0.05, 0.03, 0.085, 0.047, 0.68, "votive"),
    (0.35, 0.06, 0.085, 0.047, 0.68, "votive"),
]
CLUSTER_HALF = 0.60
WALL_GAIN = 0.55
LEDGE_GAIN = 0.75
BODY_GAIN = 0.55
SNUFF = 1
WISPY = (2, 4, 0)    # candles that occasionally smoke a little


# ------------------------------------------------------------------ helpers
def _h(i, seed):
    h = ((i * 0x8DA6B343) ^ (seed * 0x9E3779B1)) & 0xFFFFFFFF
    h ^= h >> 15
    h = (h * 0x2C1B3C6D) & 0xFFFFFFFF
    h ^= h >> 12
    h = (h * 0x297A2D39) & 0xFFFFFFFF
    h ^= h >> 15
    return (h >> 8) / 16777216.0


def _n(x, seed=0):
    """Smooth 1D value noise in [-1, 1] for python scalars."""
    i = math.floor(x)
    f = x - i
    u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0)
    a = _h(i, seed)
    b = _h(i + 1, seed)
    return (a + (b - a) * u) * 2.0 - 1.0


def _bump(t, t0, t1, rise, fall):
    return float(mx.envelope(t, t0, t1, rise, fall))


def wind(t):
    """Horizontal draught (units/s-ish, + = blowing to the right)."""
    tl = t % LOOP
    g1 = -1.0 * _bump(tl, T_GUST, T_GUST + 2.6, 0.7, 1.6)
    g2 = 0.5 * _bump(tl, T_GUST2, T_GUST2 + 2.8, 1.1, 1.6)
    breeze = 0.10 * _n(t * 0.31, 3) + 0.05 * _n(t * 1.3, 4)
    return g1 + g2 + breeze


_V = np.linspace(-0.1, 1.0, 512)
_PRAW = np.sqrt(np.clip(_V + 0.085, 0, None)) * np.clip(1.0 - _V, 0, None) ** 0.85
_PMAX = float(_PRAW.max())


def flame_profile(v):
    """Teardrop half-width (max 1) as a function of height v in [0, 1]."""
    p = np.sqrt(np.clip(v + 0.085, 0, None)) * np.clip(1.0 - v, 0, None) ** 0.85 / _PMAX
    return np.where((v > -0.085) & (v < 1.0), p, 0.0).astype(F32)


class Flow:
    """Divergence-free turbulence: curl of a sum of travelling sine waves."""

    def __init__(self, seed, n=12, kmin=5.0, kmax=34.0):
        rng = np.random.default_rng(seed)
        ang = rng.random(n) * math.tau
        mag = kmin * (kmax / kmin) ** rng.random(n)
        self.kx = (np.cos(ang) * mag).astype(F32)
        self.ky = (np.sin(ang) * mag).astype(F32)
        self.amp = (1.0 / mag / math.sqrt(n) * 2.2).astype(F32) * (mag ** 0.25).astype(F32)
        self.om = rng.uniform(0.4, 1.6, n).astype(F32)
        self.ph = (rng.random(n) * math.tau).astype(F32)

    def vel(self, x, y, t):
        a = x[:, None] * self.kx + y[:, None] * self.ky + self.om * t + self.ph
        c = np.cos(a) * self.amp
        return (c * self.ky).sum(1), -(c * self.kx).sum(1)


class Emitter:
    """Ring buffer of sequentially emitted smoke particles (a streakline)."""

    def __init__(self, cap, life, rise, bright, flow, wobble=1.0):
        self.cap = cap
        self.life = life
        self.rise = rise
        self.bright = bright
        self.flow = flow
        self.wobble = wobble
        self.reset()

    def reset(self):
        c = self.cap
        self.x = np.zeros(c, F32)
        self.y = np.zeros(c, F32)
        self.age = np.full(c, 1e9, F32)
        self.seq = np.full(c, -10, np.int64)
        self.head = 0
        self.acc = 0.0

    def emit(self, n, x, y, jitter=0.0012, rng=None):
        for k in range(n):
            i = self.head % self.cap
            jx = 0.0 if rng is None else float(rng.normal(0, jitter))
            self.x[i] = x + jx
            self.y[i] = y
            self.age[i] = 0.0
            self.seq[i] = self.head
            self.head += 1

    def step(self, dt, t, w):
        alive = self.age < self.life
        if not alive.any():
            return
        idx = np.flatnonzero(alive)
        a = self.age[idx]
        x = self.x[idx]
        y = self.y[idx]
        vx, vy = self.flow.vel(x, y + t * 0.05, t * 0.8)
        turb = (0.012 + 0.11 * mx.smoothstep(0.25, 2.2, a)) * self.wobble
        rise = self.rise * np.exp(-a / 2.2) + 0.032
        push = w * 0.24 * mx.smoothstep(0.0, 0.9, a)
        self.x[idx] = x + (vx * turb + push) * dt
        self.y[idx] = y + (-rise + vy * turb * 0.7) * dt
        self.age[idx] = a + dt

    def segments(self):
        """Line segments between consecutive live particles (units)."""
        order = (self.head + np.arange(self.cap)) % self.cap
        a = order[:-1]
        b = order[1:]
        ok = (self.age[a] < self.life) & (self.age[b] < self.life) & (self.seq[b] - self.seq[a] == 1)
        a = a[ok]
        b = b[ok]
        dx = self.x[b] - self.x[a]
        dy = self.y[b] - self.y[a]
        near = dx * dx + dy * dy < 0.05 ** 2
        a = a[near]
        b = b[near]
        age = 0.5 * (self.age[a] + self.age[b])
        return self.x[a], self.y[a], self.x[b], self.y[b], age


# -------------------------------------------------------------------- plate
class Plate(Scene):
    NAME = "vigilia"
    PLATE = "IX"
    TITLE = "VIGILIA"
    SUBTITLE = "lux in tenebris"
    DURATION = 40.0
    SX, SY = 2, 4
    XEROX = {"grain": 0.045, "vignette": 0.4, "streaks": 1}

    def __init__(self, seed=0):
        super().__init__(seed)
        self.flows = [Flow(seed * 31 + 17 + k) for k in range(5)]
        self._make_emitters()
        self._geom = None
        self._last_t = 0.0

    # ----------------------------------------------------------- simulation
    def _make_emitters(self):
        self.plume = [Emitter(720, 9.0, 0.13, 1.0, self.flows[k % 5], wobble=0.9 + 0.12 * k) for k in range(5)]
        self.wisps = {i: Emitter(220, 3.6, 0.10, 0.42, self.flows[3 + (j % 2)], wobble=0.8)
                      for j, i in enumerate(WISPY)}
        self.srng = np.random.default_rng(self.seed + 99)

    def reset(self):
        for e in self.plume:
            e.reset()
        for e in self.wisps.values():
            e.reset()
        self.srng = np.random.default_rng(self.seed + 99)
        self._last_t = 0.0

    def _layout(self, scale):
        cs = []
        for (x, z, hh, r, fs, kind) in CANDLES:
            c = dict(x=x * scale, z=z, h=hh * scale, r=r * scale, fs=fs * scale, kind=kind)
            c["top_w"] = LEDGE_Y - c["h"]                       # world y of the wax top
            c["top_y"] = c["top_w"] - OBL * z                   # screen y of the axis top
            c["base_y"] = LEDGE_Y - OBL * z                     # screen y of the foot
            c["Hf"] = 0.112 * c["fs"]
            c["Wf"] = 0.0205 * c["fs"]
            lift = 0.02 * scale if kind == "pillar" else -0.03 * scale  # votive flames sit in the cup
            c["fy"] = c["top_y"] - lift                          # flame base (wick top), screen
            c["P"] = np.array([c["x"], c["top_w"] - lift - 0.42 * c["Hf"], z], F32)
            cs.append(c)
        return cs

    def update(self, t, dt):
        if dt <= 0:
            return
        g = self._geom
        if g is None:  # simulate in canonical layout until the first render
            cs = self._layout(1.0)
        else:
            cs = g["cands"]
        tl = t % LOOP
        w = wind(t)
        # snuffed plume: three braided threads
        if T_SNUFF - 0.15 <= tl < T_RELIGHT:
            since = tl - T_SNUFF
            rate = 64.0 * math.exp(-max(since, 0) / 3.2) + 9.0
            rate *= mx.smoothstep(-0.15, 0.1, since)
            c = cs[SNUFF]
            for k, e in enumerate(self.plume):
                e.acc += rate * dt
                n = int(e.acc)
                e.acc -= n
                if n:
                    e.emit(n, c["x"] + (k - 2) * 0.0032, c["fy"] + 0.004, rng=self.srng)
        # occasional thin wisps from lit flames
        for i, e in self.wisps.items():
            gate = float(mx.smoothstep(0.16, 0.6, _n(t * 0.21 + i * 13.7, 11)))
            lit = 1.0 if i != SNUFF else 0.0
            e.acc += 26.0 * gate * lit * dt
            n = int(e.acc)
            e.acc -= n
            if n:
                c = cs[i]
                e.emit(n, c["x"], c["fy"] - c["Hf"] * 0.95, rng=self.srng)
        for e in self.plume:
            e.step(dt, t, w)
        for e in self.wisps.values():
            e.step(dt, t, w)
        self._last_t = t

    # ----------------------------------------------------------------- setup
    def setup(self, f):
        h, w, U, asp = f.h, f.w, float(f.h), f.aspect
        Wu = w * asp / U
        scale = float(np.clip((Wu * 0.5 - 0.04) / CLUSTER_HALF, 0.45, 1.0))
        cs = self._layout(scale)
        xs = ((np.arange(w) + 0.5 - w * 0.5) * asp / U).astype(F32)
        ys = ((np.arange(h) + 0.5) / U).astype(F32)
        X = np.broadcast_to(xs[None, :], (h, w))
        Y = np.broadcast_to(ys[:, None], (h, w))
        n = len(cs)
        R = np.zeros((n, h, w), F32)
        own = np.full((h, w), -1, np.int32)
        zmap = np.full((h, w), np.inf, F32)
        rng = np.random.default_rng(self.seed + 5)

        # ---- candle silhouettes, back to front ----------------------------
        order = sorted(range(n), key=lambda j: -cs[j]["z"])
        cand_px = {}
        for j in order:
            c = cs[j]
            r = c["r"]
            dx = X - c["x"]
            q = dx / r
            # far rim of the top ellipse with ragged melted lips
            lip = 0.006 * nz.value1(xs * 90.0 + j * 17.0, seed=j)[None, :] * (c["kind"] == "pillar")
            ell = TOP_OBL * r * np.sqrt(np.clip(1 - q * q, 0, 1))
            top_far = c["top_y"] - ell - lip
            # drips bulge the silhouette at the edges
            halfw = np.full((h, w), r, F32)
            yrel = (Y - c["top_y"]) / max(c["h"], 1e-3)
            if c["kind"] == "pillar":
                for side in (-1, 1):
                    L = 0.25 + 0.55 * rng.random()
                    bulge = 0.18 * r * mx.smoothstep(0.0, 0.05, yrel) * (1 - mx.smoothstep(L - 0.05, L, yrel))
                    bulb = 0.28 * r * np.exp(-((yrel - L) / 0.035) ** 2)
                    halfw = halfw + np.where(dx * side > 0, bulge + bulb, 0.0)
                # foot flare (melted wax pooled at the base)
                halfw = halfw + 0.22 * r * mx.smoothstep(c["base_y"] - 0.03, c["base_y"], Y)
            inside = (np.abs(dx) < halfw) & (Y > top_far) & (Y < c["base_y"] + 0.004)
            own[inside] = j
            zmap[inside] = c["z"]
            cand_px[j] = (top_far, halfw)

        # ---- per-pixel albedo / geometry, and response to each flame ----------
        ledge_back = LEDGE_Y - OBL * Z_WALL
        wall = (own < 0) & (Y < ledge_back)
        ledge = (own < 0) & (Y >= ledge_back) & (Y < LEDGE_Y)
        front = (own < 0) & (Y >= LEDGE_Y)

        # ashlar wall texture
        course = 0.088
        row = np.floor((Y + 0.02) / course)
        shift = (row % 2) * 0.13 + nz.rand2(row.astype(np.int64), 3, seed=2) * 0.05
        blen = 0.24
        col = np.floor((X + shift) / blen)
        fy_ = ((Y + 0.02) / course) % 1.0
        fx_ = ((X + shift) / blen) % 1.0
        mortar = np.minimum(np.minimum(fy_, 1 - fy_) * course, np.minimum(fx_, 1 - fx_) * blen)
        joint = mx.smoothstep(0.002, 0.0065, mortar)
        bid = nz.rand2(col.astype(np.int64), row.astype(np.int64), seed=9)
        tex = 0.82 + 0.18 * nz.fbm2(X * 22.0, Y * 22.0, octaves=3, seed=4)
        wall_alb = (0.30 + 0.10 * bid) * tex * (0.45 + 0.55 * joint)
        # a lighter bevel on the top of each course (lit from below by the flames)
        wall_alb = wall_alb * (1.0 + 0.25 * mx.smoothstep(0.85, 1.0, fy_) * joint)
        # a pointed-arch niche moulding framing the vigil (two-centred arch)
        a = (CLUSTER_HALF + 0.05) * scale
        spring = 0.58
        rad = a * 1.12
        cxo = rad - a
        dl = np.hypot(X + cxo, Y - spring)    # left arc centred right of axis? (mirror below)
        dr = np.hypot(X - cxo, Y - spring)
        arc = np.where(X < 0, np.hypot(X - cxo, Y - spring), np.hypot(X + cxo, Y - spring))
        above = Y < spring
        jamb = np.abs(np.abs(X) - a)
        dist = np.where(above, np.abs(arc - rad), np.where(Y < LEDGE_Y, jamb, 9.0))
        band = mx.smoothstep(0.03, 0.022, dist) * mx.smoothstep(0.0, 0.006, dist)
        groove = mx.smoothstep(0.006, 0.0, dist)
        wall_alb = wall_alb * (1.0 - 0.75 * groove) + 0.42 * band * (1.0 - groove)
        inside = np.where(above, arc < rad, np.abs(X) < a)
        wall_alb = np.where(inside & (dist > 0.03), wall_alb * 0.8, wall_alb)
        del dl, dr

        ledge_tex = 0.42 * (0.86 + 0.14 * nz.fbm2(X * 30.0, Y * 60.0, octaves=2, seed=6))
        # wax puddles on the ledge around some feet
        for j in (2, 3, 7, 6):
            c = cs[j]
            rx = c["r"] * 1.75
            ry = rx * OBL * 2.4
            e = ((X - c["x"]) / rx) ** 2 + ((Y - c["base_y"] - 0.002) / ry) ** 2
            edge = 1.0 + 0.25 * nz.value1(X * 60 + j * 7, seed=j + 30)
            ledge_tex = np.where(e < edge, 0.85, ledge_tex)

        Zw = np.full((h, w), Z_WALL, F32)
        Zl = np.clip((LEDGE_Y - Y) / OBL, 0, Z_WALL)
        for i, ci in enumerate(cs):
            P = ci["P"]
            lw = 1.0 if ci["kind"] == "pillar" else 0.7
            # wall: p = (X, Y + OBL*Zw, Zw), normal (0,0,-1)
            Yw = Y + OBL * Z_WALL
            Lx, Ly, Lz = P[0] - X, P[1] - Yw, P[2] - Zw
            d2 = Lx * Lx + Ly * Ly + Lz * Lz
            lam = np.clip(-Lz / np.sqrt(d2 + 1e-9), 0, 1)
            vis = np.ones((h, w), F32)
            for j, cj in enumerate(cs):
                zj = cj["z"] + cj["r"] * 0.5
                if zj <= P[2] + 1e-4:
                    continue
                s = (zj - P[2]) / (Z_WALL - P[2])
                qx = P[0] + s * (X - P[0])
                qy = P[1] + s * (Yw - P[1])
                pen = 0.006 + 0.04 * s
                inx = mx.smoothstep(cj["r"] + pen, cj["r"] - pen, np.abs(qx - cj["x"]))
                iny = mx.smoothstep(cj["top_w"] - pen, cj["top_w"] + pen, qy)
                vis = vis * (1.0 - inx * iny)
            R[i] += np.where(wall, wall_alb * WALL_GAIN * lam * lw * (1.0 + d2 / 0.2 ** 2) ** -1.6 * vis, 0.0)
            # ledge top: p = (X, LEDGE_Y, Zl), normal up (-y)
            Lx, Ly, Lz = P[0] - X, P[1] - LEDGE_Y, P[2] - Zl
            d2 = Lx * Lx + Ly * Ly + Lz * Lz
            lam = np.clip(-Ly / np.sqrt(d2 + 1e-9), 0, 1)
            vis = np.ones((h, w), F32)
            hx, hz = X - P[0], Zl - P[2]
            hh2 = hx * hx + hz * hz + 1e-9
            for j, cj in enumerate(cs):
                if j == i:
                    continue
                sj = np.clip(((cj["x"] - P[0]) * hx + (cj["z"] - P[2]) * hz) / hh2, 0, 1)
                dd = np.hypot(P[0] + sj * hx - cj["x"], P[2] + sj * hz - cj["z"])
                yy = P[1] + sj * (LEDGE_Y - P[1])
                occ = mx.smoothstep(cj["r"] + 0.012, cj["r"] - 0.004, dd) * mx.smoothstep(
                    cj["top_w"] - 0.01, cj["top_w"] + 0.01, yy)
                vis = vis * (1.0 - occ * (sj < 0.999))
            R[i] += np.where(ledge, ledge_tex * LEDGE_GAIN * lam * lw * (1.0 + d2 / 0.16 ** 2) ** -1.5 * vis, 0.0)
            # ledge front lip catches light along its rounded edge
            lip_row = (front & (Y < LEDGE_Y + 1.5 / U))
            Lx, Ly = P[0] - X, P[1] - LEDGE_Y
            d2 = Lx * Lx + Ly * Ly + P[2] ** 2
            R[i] += np.where(lip_row, 0.5 * lw * (1.0 + d2 / 0.16 ** 2) ** -1.5, 0.0)

        # ---- candle bodies ----------------------------------------------------
        for j in range(n):
            c = cs[j]
            m = own == j
            if not m.any():
                continue
            yy, xx = np.nonzero(m)
            Xc = X[yy, xx]
            Yc = Y[yy, xx]
            top_far, halfw = cand_px[j]
            q = np.clip((Xc - c["x"]) / np.maximum(halfw[yy, xx], 1e-6), -0.999, 0.999)
            nzc = -np.sqrt(1 - q * q)
            Ywc = Yc + OBL * c["z"]
            zc = c["z"] + c["r"] * nzc
            depth_below = np.maximum(Ywc - c["top_w"], 0.0)
            if c["kind"] == "pillar":
                streak = 0.94 + 0.06 * nz.value1(Xc * 140.0 + j * 9.0, seed=j + 50)
                alb = 0.86 * streak
                # drips: raised rivulets running down from the lip
                for k in range(4):
                    qd = rng.uniform(-0.85, 0.85)
                    L = rng.uniform(0.08, 0.6) * c["h"]
                    wd = rng.uniform(0.2, 0.34) * c["r"]
                    xd = c["x"] + qd * c["r"]
                    dxd = np.abs(Xc - xd) / wd
                    body = (dxd < 1) & (depth_below < L)
                    bulb = ((Xc - xd) / (wd * 1.35)) ** 2 + ((depth_below - L) / (wd * 1.6)) ** 2 < 1
                    rid = (body | bulb).astype(F32)
                    alb = alb + 0.09 * rid
            else:
                # moulded glass cup: vertical ribs
                ribs = 0.5 + 0.5 * np.cos((Xc - c["x"]) / c["r"] * math.pi * 2.6)
                alb = (0.55 + 0.35 * ribs).astype(F32)
            rim = (Yc - top_far[yy, xx]) * U < 2.2  # the visible top ellipse / lip
            for i, ci in enumerate(cs):
                P = ci["P"]
                lw = 1.0 if ci["kind"] == "pillar" else 0.7
                Lx, Ly, Lz = P[0] - Xc, P[1] - Ywc, P[2] - zc
                d2 = Lx * Lx + Ly * Ly + Lz * Lz
                inv = 1.0 / np.sqrt(d2 + 1e-9)
                lam = np.clip((q * Lx + nzc * Lz) * inv, 0, 1)
                val = alb * BODY_GAIN * lam * lw * (1.0 + d2 / 0.2 ** 2) ** -1.5
                if i == j:
                    if c["kind"] == "pillar":
                        sss = 0.85 * np.exp(-depth_below / 0.03) + 0.26 * np.exp(-depth_below / 0.15)
                        val = val + alb * sss
                        val = np.where(rim, np.maximum(val, 0.72), val)
                    else:
                        # the flame inside lights the whole glass, brightest at the lip
                        glow = 0.42 + 0.4 * np.exp(-depth_below / 0.03)
                        val = val + alb * glow
                        val = np.where(rim, np.maximum(val, 0.9), val)
                R[i][yy, xx] = val
        self._geom = dict(cands=cs, R=R, own=own, zmap=zmap, U=U, asp=asp, scale=scale)
        # replay smoke at the new scale: emitters hold units so they remain valid

    # ---------------------------------------------------------------- flames
    def _flame_state(self, i, c, t, bar_u_light, gut):
        tl = t % LOOP
        alive = 1.0
        flare = 0.0
        if i == SNUFF:
            if T_SNUFF - 0.6 <= tl < T_RELIGHT:
                alive = 1.0 - float(mx.smoothstep(T_SNUFF - 0.5, T_SNUFF, tl))
            elif T_RELIGHT <= tl < T_RELIGHT + 2.5:
                k = (tl - T_RELIGHT) / 1.1
                alive = float(mx.smoothstep(0.0, 1.0, k))
                flare = 0.45 * math.exp(-((tl - T_RELIGHT - 0.9) / 0.5) ** 2)
        hs = 1.0 + 0.11 * _n(t * 2.1 + i * 7.3, 21) + 0.05 * _n(t * 6.7 + i * 3.1, 22)
        ws = 1.0 + 0.07 * _n(t * 2.9 + i * 5.7, 23)
        inten = 0.93 + 0.07 * _n(t * 3.3 + i * 1.7, 24)
        # draught: travels right -> left, so the right flames lean first
        lag = (0.55 - c["x"]) * 0.55
        wv = wind(t - lag)
        bend = wv * (0.85 if i != SNUFF else 1.15)
        # a strong gust stretches & thins the flames; the doomed one tears
        g = min(abs(wv), 1.2)
        hs *= 1.0 + 0.25 * g
        ws *= 1.0 - 0.3 * g
        if i == SNUFF and T_SNUFF - 1.0 <= tl < T_SNUFF:
            ws *= 0.75 + 0.25 * _n(t * 30.0, 25)
        # copier lamp: flare under the bar, gutter just after it passed
        hs *= 1.0 + 0.55 * bar_u_light - 0.5 * gut + 0.3 * gut * _n(t * 23.0 + i, 26)
        ws *= 1.0 + 0.25 * bar_u_light - 0.25 * gut
        inten *= 1.0 + 0.35 * bar_u_light - 0.4 * gut
        hs *= 1.0 + flare
        inten *= 1.0 + flare * 0.6
        return alive, max(hs, 0.15), max(ws, 0.2), max(inten, 0.0), bend

    def _draw_flame(self, lum, zmap, c, i, alive, hs, ws, inten, bend, t, U, asp):
        if alive <= 0.02:
            return
        H = c["Hf"] * U * hs * (0.35 + 0.65 * alive)
        W = c["Wf"] * U / asp * ws * (0.5 + 0.5 * alive)
        fx = lum.shape[1] * 0.5 + c["x"] * U / asp
        fy = c["fy"] * U
        reach = abs(bend) * H * 0.9 + 3 * W + 3
        x0 = max(int(fx - reach), 0)
        x1 = min(int(fx + reach) + 2, lum.shape[1])
        y0 = max(int(fy - 1.25 * H) - 2, 0)
        y1 = min(int(fy + 0.3 * H) + 2, lum.shape[0])
        if x0 >= x1 or y0 >= y1:
            return
        Xp = np.arange(x0, x1, dtype=F32)[None, :] + 0.5
        Yp = np.arange(y0, y1, dtype=F32)[:, None] + 0.5
        v = (fy - Yp) / H
        sway = 0.22 * W * v * _n(t * 3.1 + i * 2.3, 31) + 0.12 * W * v * v * _n(t * 9.0 + i, 32)
        cl = bend * 0.95 * H * v * v + sway
        u = (Xp - fx - cl) / W
        prof = flame_profile(v)
        d = np.abs(u) / np.maximum(prof, 1e-3)
        body = np.clip((1.0 - d) / 0.28, 0.0, 1.0) * (prof > 0)
        core = mx.smoothstep(0.8, 0.3, d) * mx.smoothstep(0.1, 0.3, v) * mx.smoothstep(0.95, 0.5, v)
        dark = mx.smoothstep(0.3, 0.02, v) * mx.smoothstep(0.6, 0.12, d)
        base_dim = mx.smoothstep(-0.08, 0.1, v)
        val = body * (0.72 + 0.62 * core) * (1.0 - 0.72 * dark) * base_dim * inten * alive
        # tight halo
        hx = (Xp - fx - bend * 0.95 * H * 0.2) * asp
        hy = Yp - (fy - 0.42 * H)
        halo = 0.2 * inten * alive * np.exp(-(hx * hx / (2.2 * W * asp) ** 2 + hy * hy / (0.7 * H) ** 2))
        out = val + halo
        vis = (zmap[y0:y1, x0:x1] >= c["z"] - 1e-6)
        sub = lum[y0:y1, x0:x1]
        np.maximum(sub, np.where(vis, out, 0.0) + sub * 0.0, out=sub)
        sub += np.where(vis, halo * 0.6, 0.0)
        # wick: a dark curved stroke up into the flame's dark cone
        wy0, wy1 = fy + 0.06 * H, fy - 0.2 * H
        rs.lines(lum, np.array([fx]), np.array([wy0]), np.array([fx + bend * 0.15 * H + 0.4]),
                 np.array([wy1]), 0.0, mode="min", aa=False)

    # ---------------------------------------------------------------- render
    def render(self, f, t):
        g = self._geom
        cs = g["cands"]
        U, asp = g["U"], g["asp"]
        h, w = f.h, f.w
        tl = t % LOOP
        bar = f.bar
        states = []
        I = np.zeros(len(cs), F32)
        for i, c in enumerate(cs):
            fxp = w * 0.5 + c["x"] * U / asp
            u = fxp / w
            light = 0.0
            gut = 0.0
            if bar is not None and bar.active:
                light = float(bar.light_at(u))
                dxb = bar.x - u
                if dxb > 0:
                    gut = math.exp(-dxb / 0.09) * float(mx.smoothstep(0.0, 0.03, dxb)) * bar.strength
            st = self._flame_state(i, c, t, min(light, 1.5), gut)
            states.append(st)
            alive, hs, ws, inten, bend = st
            I[i] = alive * inten * (0.85 + 0.15 * hs)
        # ember light while the snuffed candle smoulders
        lum = np.tensordot(I, g["R"], axes=(0, 0)).astype(F32)
        f.lum[:] = lum
        # flames (back to front)
        for i in sorted(range(len(cs)), key=lambda k: -cs[k]["z"]):
            alive, hs, ws, inten, bend = states[i]
            self._draw_flame(f.lum, g["zmap"], cs[i], i, alive, hs, ws, inten, bend, t, U, asp)
        # ember + sparks on the snuffed wick
        c = cs[SNUFF]
        ex = w * 0.5 + c["x"] * U / asp
        ey = c["fy"] * U - 1.5
        if T_SNUFF - 0.2 <= tl < T_RELIGHT + 0.3:
            cool = math.exp(-max(tl - T_SNUFF, 0) / 3.5)
            warm = float(mx.smoothstep(T_EMBER_UP, T_RELIGHT, tl))
            e = (0.35 + 0.65 * max(cool, warm)) * (0.75 + 0.25 * _n(t * 9.0, 41))
            rs.glow(f.lum, ex, ey, 1.4, 0.9 * e, aspect=asp)
            rs.disc(f.lum, ex, ey, 0.9, 1.1 * e, aspect=asp)
            if T_EMBER_UP + 0.6 <= tl < T_RELIGHT + 0.3:
                # sputtering sparks
                k = np.arange(7)
                ph = (tl * 1.7 + k * 0.37) % 1.0
                sx = ex + np.sin(k * 2.3 + tl * 3) * 6 * ph
                sy = ey - 14 * ph + 9 * ph * ph
                rs.splat_aa(f.lum, sx, sy, 0.9 * (1 - ph), mode="max")
        # smoke threads
        self._draw_smoke(f, U, asp)

    def _draw_smoke(self, f, U, asp):
        w = f.w
        xs0, ys0, xs1, ys1, vals = [], [], [], [], []
        for e in self.plume + list(self.wisps.values()):
            x0, y0, x1, y1, age = e.segments()
            if x0.size == 0:
                continue
            fade = np.clip(1.0 - age / e.life, 0, 1) ** 1.1
            near = 0.55 + 0.45 * np.exp(-age / 1.8)
            xs0.append(w * 0.5 + x0 * U / asp)
            ys0.append(y0 * U)
            xs1.append(w * 0.5 + x1 * U / asp)
            ys1.append(y1 * U)
            vals.append(e.bright * fade * near)
        if xs0:
            rs.lines(f.lum, np.concatenate(xs0), np.concatenate(ys0), np.concatenate(xs1),
                     np.concatenate(ys1), np.concatenate(vals), mode="max")
