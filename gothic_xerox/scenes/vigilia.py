"""PLATE IX -- VIGILIA  (lux in tenebris)

A wrought-iron votive stand in a dark church: three staggered tiers of
ribbed glass cups, twenty small flames, smoke going up into the dark.

Storyboard (40 s loop; times modulo LOOP)
-----------------------------------------
 0 -  8 s  The bank burns.  Every flame breathes on its own (slow swell,
           quick tremor, now and then a fit of fluttering); the glass cups
           glow from inside -- ribs, lips and the wax meniscus catching the
           light; the iron (trays, holder rings, posts with lily finials, the
           scrolled apron) is drawn in thin lit edges; pale wax stalactites
           hang under the trays.  Threads of smoke leave the fluttering
           flames, rise straight, break into curls and dissolve into the
           haze above the stand.  One cup on the front tier is spent.
 8 - 11 s  A cup on the top tier runs out of wax: its flame shrinks,
           sputters, flares once and goes out.
11 - 22 s  Its wick glows as an ember while a thick braided plume climbs
           out of the cup -- a laminar thread that tears into curls and
           drifts up into the haze.  The top tier has a dark gap.
23 - 28 s  A lit taper comes down from the upper right (the hand is out of
           frame), its flame warming the glass it passes, dips into the dark
           cup and touches the wick ...
28 - 31 s  ... which catches: a bead of light, a flare, a new flame.  The
           taper lifts away.
31 - 40 s  The vigil settles; the loop closes on the opening.

Scan bar: the copier lamp is a draught.  Flames under the lamp lean over in
its direction of travel and flare taller and brighter, then sway back and
forth after it has passed (a damped wobble); the smoke threads bend with it.

Technique
---------
* Light is linear in the flame intensities, so all static lighting is solved
  once per canvas size: for every flame i a response map R_i holds its halo
  and atmospheric glow (blocked by the iron), the glow of its own cup, the
  light it throws on neighbouring glass, on the lit edges of the iron, on the
  wax stalactites and on the floor.  A frame's lighting is one tensordot
  I(t) . R (~0.5 ms), so flicker, death and relighting re-light everything.
* Flames are evaluated together in one batched (flame, y, x) array: a
  teardrop profile around a bending centre line (lean ~ v^2, sway ~ v(1-v)),
  hot core, dark cone at the wick, dimmed where seen through the glass; two
  bincounts splat them (body by max, local halo added).
* Smoke is a streakline simulation in one (emitter, slot) ring buffer:
  particles advected by an analytic curl-of-sines field whose strength
  grows with age (laminar thread -> curls), joined by 1 px segments; old
  particles are binned into a half-res density and blurred into haze.  A
  tileable noise haze scrolls up through the light above the stand by
  exactly one period per loop.  The sim is pre-rolled in reset() so the
  plate opens with smoke already in the air.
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

# ---------------------------------------------------------------- stand layout
# stand units: 1 = frame height at scale 1; origin at the floor line under the
# stand's centre; y grows downward (so everything on the stand has y < 0)
TRAYS = (-0.140, -0.290, -0.440)        # tray line of each tier, front -> back
TIER_PS = (1.0, 0.92, 0.85)              # perspective scale of each tier
NCUPS = (6, 5, 6)
PITCH = 0.165
CUP_AT, CUP_AB, CUP_H, CUP_E = 0.052, 0.044, 0.100, 0.015
WICK = 0.80                              # wick height / cup height
FLAME_H, FLAME_W = 0.165, 0.0215
TRAY_X, TRAY_UP, TRAY_DN = 0.470, 0.008, 0.013
RING_Y = 0.030                           # holder ring height above the tray line
POST_X, POST_W, POST_TOP = 0.505, 0.0075, -0.585
STRETCH_Y = -0.040
FLOOR_FRAC = 0.985                       # floor line, as a fraction of frame height
HALF_EXTENT = 0.56                       # for fitting narrow canvases
S_MAX = 1.12                             # stand scale on wide canvases
DYING = (2, 4)                           # (tier, index): gutters out, relit by the taper
EMPTY = ((0, 1), (1, 3))                 # spent cups, never lit

T_G0, T_OUT = 8.0, 11.2                  # guttering, flame out
T_TIN, T_CATCH, T_TOUT = 23.2, 27.9, 31.8
PRE_ROLL = 9.0                           # seconds of smoke simulated in reset()


# -------------------------------------------------------------------- helpers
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
    return (a + (_h(i + 1, seed) - a) * u) * 2.0 - 1.0


def _vn(x, seed):
    """Vectorised smooth noise in [-1, 1]."""
    return nz.value1(x, seed=seed) * F32(2.0) - F32(1.0)


def _ss(e0, e1, x):
    """Scalar smoothstep."""
    t = min(max((x - e0) / (e1 - e0), 0.0), 1.0)
    return t * t * (3.0 - 2.0 * t)


def _ease(a, b, t):
    """Scalar smooth 0..1 ramp between times a and b."""
    return _ss(a, b, t)


def wind(t):
    """Gentle draught in the church (stand units / s, + = to the right)."""
    return 0.06 * _n(t * 0.31, 3) + 0.03 * _n(t * 1.3, 4)


_PMAX = None


def flame_profile(v):
    """Teardrop half-width (max 1) as a function of height v in [0, 1]."""
    global _PMAX
    if _PMAX is None:
        vv = np.linspace(-0.08, 1.0, 1024)
        _PMAX = float((np.sqrt(np.clip(vv + 0.085, 0, None)) * np.clip(1.0 - vv, 0, None) ** 1.35).max())
    p = np.sqrt(np.clip(v + 0.085, 0, None)) * np.clip(1.0 - v, 0, None) ** 1.35 * F32(1.0 / _PMAX)
    return p.astype(F32)


def _pfbm(h, w, cell, octaves, seed):
    """Value-noise fbm on an h x w grid, tileable along both axes."""
    ys = np.arange(h, dtype=F32)[:, None]
    xs = np.arange(w, dtype=F32)[None, :]
    total = np.zeros((h, w), F32)
    amp, norm = 1.0, 0.0
    for o in range(octaves):
        c = cell / (2.0 ** o)
        px = max(int(round(w / c)), 1)
        py = max(int(round(h / c)), 1)
        fx = xs * (px / w)
        fy = ys * (py / h)
        x0 = np.floor(fx)
        y0 = np.floor(fy)
        u = fx - x0
        v = fy - y0
        u = u * u * (3 - 2 * u)
        v = v * v * (3 - 2 * v)
        ix = x0.astype(np.int64)
        iy = y0.astype(np.int64)
        s = seed + o * 31

        def r(a, b):
            return nz.rand2(a % px, b % py, s)

        a00, a10, a01, a11 = r(ix, iy), r(ix + 1, iy), r(ix, iy + 1), r(ix + 1, iy + 1)
        total += amp * (a00 + (a10 - a00) * u + (a01 - a00) * v + (a00 - a10 - a01 + a11) * u * v)
        norm += amp
        amp *= 0.5
    return total / norm


class Flow:
    """Divergence-free turbulence: curl of a sum of travelling sine waves."""

    def __init__(self, seed, n=12, kmin=5.0, kmax=34.0):
        rng = np.random.default_rng(seed)
        ang = rng.random(n) * math.tau
        mag = kmin * (kmax / kmin) ** rng.random(n)
        self.kx = (np.cos(ang) * mag).astype(F32)
        self.ky = (np.sin(ang) * mag).astype(F32)
        self.amp = (2.2 / mag / math.sqrt(n) * mag ** 0.25).astype(F32)
        self.om = rng.uniform(0.4, 1.6, n).astype(F32)
        self.ph = (rng.random(n) * math.tau).astype(F32)

    def vel(self, x, y, t):
        a = x[:, None] * self.kx + y[:, None] * self.ky + (self.om * t + self.ph)
        c = np.cos(a) * self.amp
        return c @ self.ky, -(c @ self.kx)


class Smoke:
    """Streaklines: one ring buffer of particles per emitter, all emitters in
    one (emitter, slot) array so stepping and segment extraction vectorise."""

    def __init__(self, life, rise, bright, wob, cap, seed):
        self.n = len(life)
        self.cap = cap
        self.life = np.asarray(life, F32)
        self.rise = np.asarray(rise, F32)
        self.bright = np.asarray(bright, F32)
        self.wob = np.asarray(wob, F32)
        self.flow = Flow(seed)
        self.reset()

    def reset(self):
        n, c = self.n, self.cap
        self.x = np.zeros((n, c), F32)
        self.y = np.zeros((n, c), F32)
        self.age = np.full((n, c), 1e9, F32)
        self.seq = np.full((n, c), -10, np.int64)
        self.head = np.zeros(n, np.int64)
        self.acc = np.zeros(n)

    def emit(self, e, rate, dt, x, y, rng, jit=0.0012):
        self.acc[e] += rate * dt
        k = int(self.acc[e])
        self.acc[e] -= k
        for _ in range(k):
            i = int(self.head[e] % self.cap)
            self.x[e, i] = x + rng.normal(0.0, jit)
            self.y[e, i] = y
            self.age[e, i] = 0.0
            self.seq[e, i] = self.head[e]
            self.head[e] += 1

    def step(self, dt, t, w):
        ei, ci = np.nonzero(self.age < self.life[:, None])
        if ei.size == 0:
            return
        a = self.age[ei, ci]
        x = self.x[ei, ci]
        y = self.y[ei, ci]
        vx, vy = self.flow.vel(x, y + t * 0.05 + ei * 0.37, t * 0.8)
        turb = (0.012 + 0.11 * mx.smoothstep(0.25, 2.2, a)) * self.wob[ei]
        rise = self.rise[ei] * np.exp(-a / 2.2) + 0.032
        push = w * 0.24 * mx.smoothstep(0.0, 0.9, a)
        self.x[ei, ci] = x + (vx * turb + push) * dt
        self.y[ei, ci] = y + (-rise + vy * turb * 0.7) * dt
        self.age[ei, ci] = a + dt

    def segments(self):
        """Segments between consecutive live particles of each emitter."""
        order = (self.head[:, None] + np.arange(self.cap)[None, :]) % self.cap
        rows = np.arange(self.n)[:, None]
        X = self.x[rows, order]
        Y = self.y[rows, order]
        A = self.age[rows, order]
        S = self.seq[rows, order]
        life = self.life[:, None]
        ok = (A[:, :-1] < life) & (A[:, 1:] < life) & (S[:, 1:] - S[:, :-1] == 1)
        dx = X[:, 1:] - X[:, :-1]
        dy = Y[:, 1:] - Y[:, :-1]
        ok &= dx * dx + dy * dy < 0.05 ** 2
        e, i = np.nonzero(ok)
        return X[e, i], Y[e, i], X[e, i + 1], Y[e, i + 1], 0.5 * (A[e, i] + A[e, i + 1]), e

    def old(self, a0):
        alive = (self.age > a0) & (self.age < self.life[:, None])
        e, i = np.nonzero(alive)
        return self.x[e, i], self.y[e, i], self.age[e, i], e


# ----------------------------------------------------------------- the cups
def _build_cups(seed):
    rng = np.random.default_rng(seed * 7 + 3)
    rows = []
    for k in (2, 1, 0):
        n = NCUPS[k]
        for j in range(n):
            rows.append((k, j, (j - (n - 1) / 2.0) * PITCH * TIER_PS[k]))
    n = len(rows)
    c = {"n": n}
    c["k"] = np.array([r[0] for r in rows])
    c["j"] = np.array([r[1] for r in rows])
    c["x"] = np.array([r[2] for r in rows], F32)
    c["yb"] = np.array([TRAYS[r[0]] for r in rows], F32)
    c["ps"] = np.array([TIER_PS[r[0]] for r in rows], F32)
    c["hc"] = (CUP_H * c["ps"] * rng.uniform(0.86, 1.14, n)).astype(F32)
    c["wl"] = rng.uniform(0.62, 0.88, n).astype(F32)
    c["fs"] = (rng.uniform(0.86, 1.08, n) * c["ps"]).astype(F32)
    c["pat"] = rng.integers(0, 3, n)
    c["ph"] = (rng.random(n) * 10.0).astype(F32)
    c["dying"] = int([i for i, r in enumerate(rows) if (r[0], r[1]) == DYING][0])
    c["empty"] = np.array([i for i, r in enumerate(rows) if (r[0], r[1]) in EMPTY])
    c["is_empty"] = np.isin(np.arange(n), c["empty"])
    c["wl"][c["dying"]] = 0.55
    c["wick"] = (c["yb"] - c["hc"] * c["wl"]).astype(F32)
    c["u"] = np.full(n, 0.5, F32)  # page fraction, set in setup
    return c


# -------------------------------------------------------------------- plate
class Plate(Scene):
    NAME = "vigilia"
    PLATE = "IX"
    TITLE = "VIGILIA"
    SUBTITLE = "lux in tenebris"
    DURATION = LOOP
    SX, SY = 2, 4
    XEROX = {"grain": 0.045, "vignette": 0.42, "streaks": 1}

    def __init__(self, seed=0):
        super().__init__(seed)
        self.cups = _build_cups(seed)
        c = self.cups
        # smoke: one wisp emitter per cup on the two upper tiers + a braided plume
        self.wisp_cups = [i for i in range(c["n"]) if c["k"][i] >= 1]
        nw = len(self.wisp_cups)
        life = [4.2] * nw + [9.0] * 3
        rise = [0.10] * nw + [0.14] * 3
        bright = [0.62] * nw + [1.05] * 3
        wob = [0.8] * nw + [0.9, 1.0, 1.1]
        self.smoke = Smoke(life, rise, bright, wob, 420, seed * 31 + 17)
        self.plume0 = nw
        self._g = None
        self._bar = None
        self.reset()

    # ------------------------------------------------------------- flame state
    def _state(self, t, bar):
        c = self.cups
        n = c["n"]
        ph = c["ph"]
        tl = t % LOOP
        gate = mx.smoothstep(0.55, 0.88, nz.value1(t * 0.19 + ph * 7.3, seed=11))
        hs = (1.0 + 0.085 * _vn(t * 1.9 + ph * 13.3, 21) + 0.05 * _vn(t * 5.3 + ph * 7.7, 22)
              + 0.17 * gate * _vn(t * 12.0 + ph * 3.1, 23))
        ws = 1.0 + 0.06 * _vn(t * 2.7 + ph * 5.3, 24) - 0.08 * gate
        inten = 0.93 + 0.06 * _vn(t * 3.1 + ph * 9.9, 25) + 0.05 * gate * _vn(t * 15.0 + ph, 29)
        sway = 0.09 * _vn(t * 2.3 + ph * 4.1, 26) + 0.28 * gate * _vn(t * 8.3 + ph * 2.9, 27)
        lean = 0.08 * _vn(t * 0.21 - c["x"] * 1.3, 28) + 0.04 * _vn(t * 0.9 + ph, 30)
        if bar is not None and bar.active and bar.strength > 0:
            u = c["u"]
            L = np.minimum(np.asarray(bar.light_at(u), F32), 1.3)
            d = bar.x - u
            wob = np.where(d > 0, np.exp(-d / 0.13) * np.sin(d / 0.045), 0.0).astype(F32) * F32(bar.strength)
            lean = lean + 0.5 * L + 0.3 * wob
            hs = hs * (1.0 + 0.55 * L)
            ws = ws * (1.0 + 0.12 * L)
            inten = inten * (1.0 + 0.35 * L)
            sway = sway + 0.12 * wob
        alive = np.ones(n, F32)
        alive[c["is_empty"]] = 0.0
        i = c["dying"]
        ember = 0.0
        if T_G0 <= tl < T_OUT + 0.05:
            g = (tl - T_G0) / (T_OUT - T_G0)
            hs[i] *= (1.0 - 0.5 * g) + 0.32 * g * _n(t * 17.0, 41)
            ws[i] *= 1.0 - 0.25 * g
            inten[i] *= 1.0 - 0.25 * g
            sway[i] += 0.35 * g * _n(t * 11.0, 42)
            hs[i] += 0.6 * math.exp(-((tl - (T_OUT - 0.5)) / 0.16) ** 2)
            alive[i] = 1.0 - _ss(T_OUT - 0.22, T_OUT, tl)
            ember = _ss(T_OUT - 0.3, T_OUT, tl)
        elif T_OUT <= tl < T_CATCH:
            alive[i] = 0.0
            ember = 0.25 + 0.75 * math.exp(-(tl - T_OUT) / 2.5)
            ember *= 0.8 + 0.2 * _n(t * 7.0, 43)
        elif T_CATCH <= tl < T_CATCH + 3.0:
            k = tl - T_CATCH
            alive[i] = _ss(0.0, 0.45, k)
            flare = math.exp(-((k - 1.0) / 0.35) ** 2)
            hs[i] *= 0.3 + 0.7 * _ss(0.0, 1.3, k) + 0.5 * flare
            inten[i] *= 0.75 + 0.25 * _ss(0.0, 1.0, k) + 0.25 * flare
            ember = 1.0 - _ss(0.0, 0.4, k)
        lean = np.clip(lean, -0.8, 0.8)
        return dict(alive=alive, hs=np.maximum(hs, 0.15), ws=np.maximum(ws, 0.3),
                    inten=np.maximum(inten, 0.0), lean=lean, sway=sway, gate=gate, ember=ember)

    def _taper(self, t):
        """Taper tip (stand units), visibility and flame strength, or None."""
        tl = t % LOOP
        if not (T_TIN <= tl < T_TOUT):
            return None
        c = self.cups
        i = c["dying"]
        tip = np.array([c["x"][i] + 0.021, c["wick"][i] + 0.004])
        near = tip + np.array([0.045, -0.075])
        p0 = np.array([1.15, -1.05])
        p1 = np.array([1.25, -1.10])
        t_arr = T_TIN + 3.1
        t_dip = t_arr + 0.7
        t_lift = T_CATCH + 0.6
        t_up = t_lift + 0.7
        if tl < t_arr:
            e = _ease(T_TIN, t_arr, tl)
            e = 1 - (1 - e) ** 2
            p = p0 + (near - p0) * e
            p = p + np.array([0.0, -0.05]) * math.sin(math.pi * e)
        elif tl < t_dip:
            p = near + (tip - near) * _ease(t_arr, t_dip, tl)
        elif tl < t_lift:
            p = tip + np.array([0.002 * math.sin(tl * 9.0), 0.0015 * math.sin(tl * 6.3)])
        elif tl < t_up:
            p = tip + (near - tip) * _ease(t_lift, t_up, tl)
        else:
            e = _ease(t_up, T_TOUT, tl)
            p = near + (p1 - near) * e * e
        return p

    # -------------------------------------------------------------- simulation
    def reset(self):
        self.smoke.reset()
        self.srng = np.random.default_rng(self.seed + 99)
        dt = 1.0 / 30.0
        t = -PRE_ROLL
        while t < -1e-6:
            t += dt
            self.update(t, dt)

    def update(self, t, dt):
        if dt <= 0:
            return
        c = self.cups
        st = self._state(t, self._bar)
        tl = t % LOOP
        sm = self.smoke
        # wisps: fluttering flames shed thin threads of soot
        for e, i in enumerate(self.wisp_cups):
            rate = 30.0 * float(st["gate"][i]) * float(st["alive"][i])
            if i == c["dying"] and T_G0 + 1.0 <= tl < T_OUT:
                rate = 34.0
            if rate > 0.01:
                H = FLAME_H * c["fs"][i] * st["hs"][i]
                x = c["x"][i] + float(st["lean"][i]) * H * 0.9
                sm.emit(e, rate, dt, x, c["wick"][i] - 0.95 * H, self.srng)
        # the plume of the snuffed wick: three braided threads
        if T_OUT - 0.1 <= tl < T_CATCH - 0.3:
            since = tl - T_OUT
            rate = (60.0 * math.exp(-max(since, 0.0) / 3.0) + 7.0) * _ss(-0.1, 0.15, since)
            rate *= 1.0 - _ss(T_CATCH - 3.0, T_CATCH - 0.3, tl)
            i = c["dying"]
            for k in range(3):
                sm.emit(self.plume0 + k, rate, dt, c["x"][i] + (k - 1) * 0.0035, c["wick"][i] - 0.006, self.srng)
        sm.step(dt, t, wind(t))

    # ------------------------------------------------------------------- setup
    def setup(self, f):
        h, w, U, asp = f.h, f.w, float(f.h), float(f.aspect)
        Wu = w * asp / U
        s = float(np.clip((Wu * 0.5 - 0.06) / HALF_EXTENT, 0.45, S_MAX))
        kx, ky = s * U / asp, s * U
        cx, yf = w * 0.5, FLOOR_FRAC * U
        X = ((np.arange(w, dtype=F32) + 0.5 - cx) / kx).astype(F32)  # stand units
        Y = ((np.arange(h, dtype=F32) + 0.5 - yf) / ky).astype(F32)
        pix = 1.0 / ky
        c = self.cups
        n = c["n"]
        c["u"] = ((cx + c["x"] * kx) / w).astype(F32)
        rng = np.random.default_rng(self.seed + 5)
        Xg = X[None, :]
        Yg = Y[:, None]

        def xr(a, b):
            return slice(int(np.searchsorted(X, a)), int(np.searchsorted(X, b)))

        def yr(a, b):
            return slice(int(np.searchsorted(Y, a)), int(np.searchsorted(Y, b)))

        # ---- iron ------------------------------------------------------------
        C = np.zeros((h, w), F32)       # thick iron coverage
        T = np.zeros((h, w), F32)       # thin strokes (rings, scrolls): lit along their length

        def rect(x0, x1, y0, y1, tgt=C):
            ax = np.clip((np.minimum(X + pix / 2, x1) - np.maximum(X - pix / 2, x0)) / pix, 0, 1)
            ay = np.clip((np.minimum(Y + pix / 2, y1) - np.maximum(Y - pix / 2, y0)) / pix, 0, 1)
            np.maximum(tgt, ay[:, None] * ax[None, :], out=tgt)

        def stroke(pts, r, tgt):
            pts = np.asarray(pts, np.float64)
            r = max(r, 0.6 * pix)
            pad = r + 2 * pix
            xs_ = xr(pts[:, 0].min() - pad, pts[:, 0].max() + pad)
            ys_ = yr(pts[:, 1].min() - pad, pts[:, 1].max() + pad)
            if xs_.start >= xs_.stop or ys_.start >= ys_.stop:
                return
            px_ = X[xs_][None, None, :]
            py_ = Y[ys_][None, :, None]
            a = pts[:-1, None, None, :]
            b = pts[1:, None, None, :]
            abx = b[..., 0] - a[..., 0]
            aby = b[..., 1] - a[..., 1]
            L2 = np.maximum(abx * abx + aby * aby, 1e-12)
            tt = np.clip(((px_ - a[..., 0]) * abx + (py_ - a[..., 1]) * aby) / L2, 0, 1)
            dx = px_ - (a[..., 0] + tt * abx)
            dy = py_ - (a[..., 1] + tt * aby)
            d = np.sqrt((dx * dx + dy * dy).min(0))
            cov = np.clip(0.5 + (r - d) / pix, 0, 1).astype(F32)
            np.maximum(tgt[ys_, xs_], cov, out=tgt[ys_, xs_])

        def spiral(cx_, cy_, r0, turns, sgn, a0, b=0.32):
            th = np.linspace(0, turns * math.tau, int(36 * turns) + 2)
            r = r0 * np.exp(-b * th)
            ang = a0 + sgn * th
            return np.stack([cx_ + r * np.cos(ang), cy_ + r * np.sin(ang)], 1)

        for k, ty in enumerate(TRAYS):
            ps = TIER_PS[k]
            rect(-TRAY_X * ps, TRAY_X * ps, ty - TRAY_UP * ps, ty + TRAY_DN * ps)
        for sx in (-1, 1):
            rect(sx * POST_X - POST_W, sx * POST_X + POST_W, POST_TOP, 0.0)
            # arms carrying the trays
            for k, ty in enumerate(TRAYS):
                tx = TRAY_X * TIER_PS[k]
                rect(min(sx * tx, sx * POST_X), max(sx * tx, sx * POST_X), ty - 0.004, ty + 0.005)
            # lily finial: a diamond bud and two petals curling out and down
            fx0, fy0 = sx * POST_X, POST_TOP
            stroke([(fx0, fy0), (fx0, fy0 - 0.012)], 0.006, C)
            stroke([(fx0 - 0.007, fy0 - 0.018), (fx0, fy0 - 0.046), (fx0 + 0.007, fy0 - 0.018),
                    (fx0, fy0 - 0.010), (fx0 - 0.007, fy0 - 0.018)], 0.0035, T)
            for side in (-1, 1):
                sp = spiral(fx0 + side * 0.018, fy0 - 0.020, 0.016, 1.1, -side, math.pi if side > 0 else 0.0)
                stroke(sp, 0.0028, T)
            # scrolled foot
            sp = spiral(sx * (POST_X + 0.022), -0.012, 0.016, 1.2, sx, math.pi if sx > 0 else 0.0)
            stroke(sp, 0.003, T)
        # stretcher and the scrolled apron under the front tray
        rect(-POST_X, POST_X, STRETCH_Y - 0.005, STRETCH_Y + 0.005)
        top = TRAYS[0] + TRAY_DN
        for m in range(5):
            xm = (m - 2) * 0.19
            for side in (-1, 1):
                # a C-scroll pair: spine from the tray down to the stretcher, curls facing out
                y0, y1 = top + 0.004, STRETCH_Y - 0.006
                ymid = 0.5 * (y0 + y1)
                cxs = xm + side * 0.030
                sp1 = spiral(cxs, y0 + 0.030, 0.026, 1.05, side, math.pi / 2 if side > 0 else math.pi / 2, b=0.35)
                sp2 = spiral(cxs, y1 - 0.030, 0.026, 1.05, -side, -math.pi / 2, b=0.35)
                spine = np.array([[xm + side * 0.004, ymid - 0.03], [xm + side * 0.004, ymid + 0.03]])
                stroke(sp1, 0.0032, T)
                stroke(sp2, 0.0032, T)
                stroke(spine, 0.0032, T)
        # holder rings: the front arc of an ellipse around each cup
        for i in range(n):
            x, yb, ps = float(c["x"][i]), float(c["yb"][i]), float(c["ps"][i])
            ry = yb - RING_Y * ps
            a = (CUP_AB + (CUP_AT - CUP_AB) * RING_Y / CUP_H + 0.004) * ps
            th = np.linspace(0, math.pi, 25)
            arc = np.stack([x + a * np.cos(th), ry + 0.55 * CUP_E * ps * np.sin(th)], 1)
            stroke(arc, 0.0034, T)
        # lit faces: tray tops, post inner faces, bright strokes
        above = rs.shift(C, 0, 1)
        lit = 0.42 * C * (1.0 - above)
        lit = lit + 0.7 * C * np.abs(rs.shift(C, 1, 0) - rs.shift(C, -1, 0))
        lit = np.maximum(lit, 0.75 * T)
        iron = np.maximum(C, T)

        # ---- wax stalactites under the trays -----------------------------------
        D = np.zeros((h, w), F32)
        for k, ty in enumerate(TRAYS):
            for _ in range(9):
                x = rng.uniform(-TRAY_X + 0.02, TRAY_X - 0.02) * TIER_PS[k]
                L = rng.uniform(0.008, 0.030)
                y0 = ty + TRAY_DN * TIER_PS[k]
                stroke([(x, y0), (x + rng.uniform(-0.002, 0.002), y0 + L)], 0.0042, D)
                stroke([(x, y0 + L), (x, y0 + L + 0.004)], 0.0055, D)

        # ---- glass -------------------------------------------------------------
        glass_amb = np.zeros((h, w), F32)
        gmask = np.zeros((h, w), F32)
        own = []
        for i in range(n):
            x, yb, yw = float(c["x"][i]), float(c["yb"][i]), float(c["wick"][i])
            ps = float(c["ps"][i])
            cat, cab, ch, ce = CUP_AT * ps, CUP_AB * ps, float(c["hc"][i]), CUP_E * ps
            emp = bool(c["is_empty"][i])
            ytop = yb - ch
            xs_ = xr(x - cat - 3 * pix, x + cat + 3 * pix)
            ys_ = yr(ytop - ce - 3 * pix, yb + pix)
            Xb = X[xs_][None, :]
            Yb = Y[ys_][:, None]
            a = cab + (cat - cab) * np.clip((yb - Yb) / ch, 0, 1)
            q = (Xb - x) / a
            aq = np.abs(q)
            qpix = pix / cat
            side = np.clip((1.0 - aq) / qpix + 0.5, 0, 1)
            body = side * (Yb > ytop) * (Yb < yb)
            re = np.sqrt(((Xb - x) / cat) ** 2 + ((Yb - ytop) / ce) ** 2)
            ell = np.clip((1.0 - re) * ce / pix + 0.5, 0, 1)
            mask = np.maximum(body, ell)
            lipd = np.abs(re - 1.0) * ce
            lip = np.clip(1.2 - lipd / pix, 0, 1)
            lip_f = lip * (Yb >= ytop)
            lip_b = lip * (Yb < ytop)
            pat = int(c["pat"][i])
            if pat == 0:      # vertical ribs
                ribs = 0.5 + 0.5 * np.cos(q * math.pi * 2.6)
            elif pat == 1:    # pressed diamonds
                zz = (Yb - yb) / ch * math.pi * 3.2
                ribs = 0.5 + 0.5 * np.cos(q * math.pi * 2.2 + zz) * np.cos(q * math.pi * 2.2 - zz)
            else:             # plain glass, heavier walls
                ribs = 0.35 + 0.3 * mx.smoothstep(0.4, 0.9, aq)
            edge = mx.smoothstep(0.6, 0.97, aq)
            dv = Yb - yw
            glow = np.where(dv < 0, 0.55 + 0.45 * np.exp(-(dv / 0.02) ** 2), 0.22 + 0.78 * np.exp(-dv / 0.022))
            men = yw + 0.55 * ce * np.sqrt(np.clip(1 - q * q, 0, 1))
            meniscus = np.clip(1.2 - np.abs(Yb - men) / pix, 0, 1) * body
            inner = (ell > 0.5) & (re < 0.8)
            G = body * glow * (0.04 + 0.10 * ribs + 0.28 * edge)
            G = np.where(inner, 0.16 * glow, G)
            G = np.maximum(G, 0.38 * meniscus * (not emp))
            G = np.maximum(G, 0.62 * lip_f + 0.28 * lip_b)
            # an occasional run of wax down the outside of the glass
            if rng.random() < 0.45 and not emp:
                qd = rng.uniform(-0.75, 0.75)
                Ld = rng.uniform(0.25, 0.7) * ch
                run = np.clip(1.0 - np.abs(q - qd) * cat / (0.9 * pix), 0, 1) * (Yb > ytop) * (Yb < ytop + Ld)
                G = np.maximum(G, 0.55 * run)
            occ = 1.0 - iron[ys_, xs_]
            Gi = (G * occ).astype(F32)
            amb = ((body * (0.06 + 0.08 * ribs + 0.22 * edge) + 0.45 * lip_f + 0.25 * lip_b) * occ).astype(F32)
            if emp:
                Gi = Gi * 0.0
                amb = amb * 1.3
            if c["k"][i] == 2:  # the far tier sits deeper in the gloom
                Gi = Gi * 0.82
            np.maximum(glass_amb[ys_, xs_], amb, out=glass_amb[ys_, xs_])
            np.maximum(gmask[ys_, xs_], mask.astype(F32), out=gmask[ys_, xs_])
            own.append((ys_, xs_, Gi))

        # ---- floor ---------------------------------------------------------------
        under = (np.abs(Xg) < POST_X + 0.03) & (Yg < 0.02)
        vp = 1.6
        zx = Xg * vp / np.maximum(Yg + vp, 1e-3)
        jx = np.abs(((zx / 0.17) + 0.5) % 1.0 - 0.5) * 0.17 * (Yg + vp) / vp
        course = np.abs(((np.log(np.maximum(Yg, 1e-4) + 0.012) * 2.2) + 0.5) % 1.0 - 0.5)
        joints = np.clip(jx / pix - 0.3, 0, 1) * np.clip(course * 6.0, 0, 1)
        floor = (Yg > 0.0) * (0.42 * (0.55 + 0.45 * joints)) * (1.0 - 0.55 * under)
        floor = floor.astype(F32)

        # ---- response maps ---------------------------------------------------------
        R = np.empty((n, h, w), F32)
        bg_occ = ((1.0 - iron) * (1.0 - 0.45 * gmask)).astype(F32)
        fx_u = c["x"]
        for i in range(n):
            hx = Xg - fx_u[i]
            fyc = float(c["wick"][i]) - 0.45 * FLAME_H * float(c["fs"][i])
            dy_ = Yg - fyc
            d2 = (hx * hx + dy_ * dy_).astype(F32)
            sig = 0.042 * float(c["fs"][i])
            halo = 0.11 * np.exp(-d2 / (2 * sig * sig))
            q1 = 1.0 / (1.0 + d2 / 0.12 ** 2)
            broad = 0.012 * q1 * np.sqrt(q1)
            q2 = 1.0 / (1.0 + d2 / 0.085 ** 2)
            near = q2 * np.sqrt(q2)
            q3 = 1.0 / (1.0 + d2 / 0.30 ** 2)
            far = q3 * np.sqrt(q3)
            # light reaching the iron / drips falls off with distance; flames light
            # things above them less (the cup rim shades them) -- a soft cut
            up = mx.smoothstep(0.06, -0.02, fyc - Yg)  # 1 below the flame centre .. fades above
            Ri = bg_occ * (halo + broad)
            Ri += lit * (0.62 * near + 0.10 * far) * (0.55 + 0.45 * up)
            Ri += glass_amb * (0.35 * near)
            Ri += D * (0.9 * near + 0.1 * far)
            Ri += floor * (0.10 * far)
            ys_, xs_, Gi = own[i]
            Ri[ys_, xs_] += Gi
            R[i] = Ri
        self._g = dict(R=R, s=s, kx=kx, ky=ky, cx=cx, yf=yf, U=U, asp=asp,
                       H=(FLAME_H * c["fs"] * ky).astype(F32), W=(FLAME_W * c["fs"] * kx).astype(F32),
                       fx=(cx + c["x"] * kx).astype(F32), fy=(yf + c["wick"] * ky).astype(F32),
                       rim=(yf + (c["yb"] - c["hc"] + 0.4 * CUP_E * c["ps"]) * ky).astype(F32),
                       iron=iron)
        # haze: tileable noise, lit from below by the bank; half resolution
        hh, wh = h // 2, w // 2
        self._g["haze_tex"] = _pfbm(hh, wh, max(hh / 3.0, 4.0), 3, self.seed + 71).astype(F32)
        Xh = X[::2][None, :]
        Yh = Y[::2][:, None]
        hl = np.exp(-(Xh / 0.62) ** 2) * mx.smoothstep(-0.30, -0.62, Yh) * np.exp((Yh + 0.62) / 0.55)
        hl = hl + 0.35 * np.exp(-(Xh / 0.9) ** 2) * mx.smoothstep(-0.2, -0.5, Yh)
        self._g["haze_light"] = (hl * 0.065).astype(F32)

    # ---------------------------------------------------------------- drawing
    def _flames(self, lum, fx, fy, H, W, lean, sway, inten, rim):
        """Draw n flames at once (pixel units).  ``lean``/``sway`` in units of H."""
        h, w = lum.shape
        n = fx.size
        if n == 0:
            return
        Hm = float(H.max())
        reach = float(np.max(np.abs(lean) * H + np.abs(sway) * H * 0.3 + 2.6 * W))
        BW = 2 * int(math.ceil(reach)) + 3
        below = int(math.ceil(0.22 * Hm)) + 2
        BH = int(math.ceil(1.08 * Hm)) + below + 2
        gx = np.arange(BW)
        gy = np.arange(BH)
        ox = np.round(fx).astype(np.int64) - BW // 2
        oy = np.round(fy).astype(np.int64) - (BH - below)
        Xp = (ox[:, None, None] + gx[None, None, :]).astype(F32) + F32(0.5)
        Yp = (oy[:, None, None] + gy[None, :, None]).astype(F32) + F32(0.5)
        fx3, fy3 = fx[:, None, None], fy[:, None, None]
        H3, W3 = H[:, None, None], W[:, None, None]
        v = (fy3 - Yp) / H3
        cl = (lean[:, None, None] * v * v + sway[:, None, None] * 1.2 * v * (1.0 - v)) * H3
        u = (Xp - fx3 - cl) / W3
        prof = flame_profile(v)
        d = np.abs(u) / np.maximum(prof, F32(1e-3))
        # engraved flame: a luminous envelope line, a dimmer body and a hot
        # core above the dark cone at the wick
        dpx = (np.abs(u) - prof) * W3          # signed distance to the outline, px (approx.)
        body = np.clip(0.5 - dpx / 0.9, 0.0, 1.0) * (prof > 0)
        core = mx.smoothstep(0.7, 0.15, d) * mx.smoothstep(0.1, 0.3, v) * mx.smoothstep(0.8, 0.4, v)
        dark = mx.smoothstep(0.22, 0.02, v) * mx.smoothstep(0.6, 0.1, d)
        I3 = inten[:, None, None]
        val = body * (0.80 + 0.6 * core) * (1.0 - 0.5 * dark) * I3
        val = val * np.where(Yp > rim[:, None, None], F32(0.62), F32(1.0))
        hx = Xp - fx3 - lean[:, None, None] * 0.3 * H3
        hy = Yp - (fy3 - 0.45 * H3)
        halo = 0.16 * I3 * np.exp(-(hx * hx / (2.6 * W3) ** 2 + hy * hy / (0.8 * H3) ** 2))
        xi = np.broadcast_to(ox[:, None, None] + gx[None, None, :], val.shape)
        yi = np.broadcast_to(oy[:, None, None] + gy[None, :, None], val.shape)
        ok = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h)
        idx = (yi * w + xi)[ok]
        bb = np.bincount(idx, weights=val[ok], minlength=h * w).astype(F32).reshape(h, w)
        hb = np.bincount(idx, weights=halo[ok], minlength=h * w).astype(F32).reshape(h, w)
        np.maximum(lum, bb, out=lum)
        lum += hb

    def render(self, f, t):
        g = self._g
        self._bar = f.bar
        c = self.cups
        h, w = f.h, f.w
        tl = t % LOOP
        bar = f.bar
        st = self._state(t, bar)
        alive, hs, inten = st["alive"], st["hs"], st["inten"]
        I = (alive * inten * (0.78 + 0.22 * hs)).astype(F32)
        lum = f.lum
        lum[:] = np.tensordot(I, g["R"], axes=(0, 0))

        # ---- haze: scrolling texture + old smoke --------------------------------
        tex = g["haze_tex"]
        hh, wh = tex.shape
        off = (tl / LOOP) * hh
        o0 = int(math.floor(off))
        fr = off - o0
        a = np.roll(tex, -o0, axis=0)
        b = np.roll(a, -1, axis=0)
        haze = mx.smoothstep(0.3, 0.8, a + (b - a) * F32(fr)) * g["haze_light"]
        sm = self.smoke
        kx, ky, cx, yf = g["kx"], g["ky"], g["cx"], g["yf"]
        ox_, oy_, oa, oe = sm.old(0.9)
        if ox_.size:
            wgt = sm.bright[oe] * mx.smoothstep(0.9, 3.0, oa) * np.clip(1.0 - oa / sm.life[oe], 0, 1)
            xi = ((cx + ox_ * kx) * 0.5).astype(np.int64)
            yi = ((yf + oy_ * ky) * 0.5).astype(np.int64)
            ok = (xi >= 0) & (xi < wh) & (yi >= 0) & (yi < hh)
            dens = np.bincount((yi * wh + xi)[ok], weights=wgt[ok], minlength=hh * wh).astype(F32)
            dens = rs.box_blur(rs.box_blur(dens.reshape(hh, wh), 2), 2)
            haze = haze + dens * F32(0.6)
        lum += np.repeat(np.repeat(haze, 2, axis=0), 2, axis=1)[:h, :w]

        # ---- smoke threads -------------------------------------------------------
        x0, y0, x1, y1, age, e = sm.segments()
        if x0.size:
            life = sm.life[e]
            fade = np.clip(1.0 - age / life, 0.0, 1.0) ** 1.3
            fresh = 0.45 + 0.55 * np.exp(-age / 1.6)
            vals = sm.bright[e] * fade * fresh
            X0 = cx + x0 * kx
            X1 = cx + x1 * kx
            Y0 = yf + y0 * ky
            Y1 = yf + y1 * ky
            if bar is not None and bar.active and bar.strength > 0:
                push = F32(0.045 * ky)
                X0 = X0 + push * np.minimum(bar.light_at(X0 / w), 1.2) * np.minimum(age, 1.5)
                X1 = X1 + push * np.minimum(bar.light_at(X1 / w), 1.2) * np.minimum(age, 1.5)
            rs.lines(lum, X0, Y0, X1, Y1, vals, mode="max")

        # ---- flames -----------------------------------------------------------------
        lit = alive > 0.02
        if lit.any():
            sc = 0.35 + 0.65 * alive[lit]
            self._flames(lum, g["fx"][lit], g["fy"][lit], g["H"][lit] * hs[lit] * sc,
                         g["W"][lit] * st["ws"][lit] * (0.5 + 0.5 * alive[lit]),
                         st["lean"][lit], st["sway"][lit], inten[lit] * alive[lit], g["rim"][lit])

        # ---- ember on the dead wick ---------------------------------------------------
        i = c["dying"]
        em = st["ember"]
        if em > 0.01:
            ex, ey = float(g["fx"][i]), float(g["fy"][i]) - 0.6
            rs.glow(lum, ex, ey, max(0.012 * ky, 1.2), 0.55 * em, aspect=g["asp"])
            rs.disc(lum, ex, ey, max(0.004 * ky, 0.7), 1.15 * em, aspect=g["asp"])

        # ---- the taper ------------------------------------------------------------------
        p = self._taper(t)
        if p is not None:
            dirv = np.array([0.56, -0.83])
            tip = np.array([cx + p[0] * kx, yf + p[1] * ky])
            hand = tip + dirv * np.array([kx, ky]) * 0.9
            rs.lines(lum, np.array([tip[0] + 1.0]), np.array([tip[1] - 1.5]), np.array([hand[0]]),
                     np.array([hand[1]]), 0.62, v1=0.22, mode="max", width=2)
            Ht = 0.085 * ky * (1.0 + 0.08 * _n(t * 6.0, 51))
            vx = (self._taper(t + 0.05) if self._taper(t + 0.05) is not None else p)[0] - p[0]
            lean_t = float(np.clip(-vx * 25.0 + 0.05 * _n(t * 3.0, 52), -0.6, 0.6))
            self._flames(lum, np.array([tip[0]], F32), np.array([tip[1] - 0.5], F32), np.array([Ht], F32),
                         np.array([0.017 * kx], F32), np.array([lean_t], F32),
                         np.array([0.12 * _n(t * 4.0, 53)], F32), np.array([1.0], F32), np.array([1e9], F32))
            rs.glow(lum, tip[0], tip[1] - 0.4 * Ht, 0.07 * ky, 0.16, aspect=g["asp"])
