"""PLATE X -- CORVUS  (nuntii noctis)

Ravens wheeling across a huge low moon, above a hill with a dead tree and
a few leaning grave crosses.

Storyboard (36 s loop; the flight is a closed-form periodic function of t)
-------------------------------------------------------------------------
 0 -  6 s  The moon hangs low behind the hill: maria, rayed craters, limb
           darkening, a cold corona; banks of cloud drift across it, dark
           where they veil the disc, silver-lined at their edges.  Four
           ravens sit in the dead tree.  The flock wheels in from the right,
           far away, black against the disc.
 5 -  8 s  One raven drops off its branch and joins the flock.
 7 -  9 s  A raven passes right in front of the camera -- a huge black
           wing-beat sweeping across the moon.
 9 - 18 s  The flock streams across the moon to the left, swirls around the
           tree, loops back nearer and larger; birds alternate wing-beats and
           glides, bank into the turns.
15 - 16 s  The first raven comes back to its branch.
19 - 31 s  A second one leaves and returns.
24 - 27 s  Another close pass, the other way, low.
27 - 36 s  The flock wheels away to the right and comes round again.

Scan bar: the copier lamp is a fright.  When it sweeps over the tree the
perched ravens burst off the branches, circle and settle again; when it
crosses the flock the birds scatter outward with frantic wing-beats and then
regroup; the moon flares (brighter disc, wider corona) while the lamp is on
it.

Technique
---------
* Ravens are articulated 3D skeletons (body, head, heavy beak, wedge tail,
  arm + hand wings with three fingered primaries).  The flap cycle has a
  fast extended downstroke and an upstroke with the wrist folded and the
  hand swept back; birds alternate flapping and gliding, and bank with the
  lateral acceleration of their path.  Joints are projected with a pinhole
  camera and every bone becomes a 2D "round cone" (uneven capsule) whose
  radius scales with depth; all bones of all birds are rasterised in one
  batched numpy pass (each cone over its own bounding box, coverage summed
  with bincount).  Birds nearer than the tree are composited in front of it.
* Flight paths are closed-form: a flock anchor (a screen-space figure of
  eight with varying depth, period 36 s) plus per-bird harmonic offsets and
  lags; hero birds fly big circles around the camera that pass in front of
  the lens once per loop; perched birds blend between a perch and a flight
  path.  Flap frequencies are whole multiples of 1/36 Hz, so t = 36 s is
  exactly t = 0.  Only the scan-bar startles are stateful (trigger times).
* Moon, sky, tree, hill and crosses are rasterised once per canvas size;
  the clouds are tileable noise bands scrolled by exactly one period per
  loop.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import mathx as mx
from ..engine import noise as nz
from ..engine import raster as rs
from ..engine.scene import Scene

F32 = np.float32
LOOP = 36.0
OM = 2.0 * math.pi / LOOP
FOC = 1.0                 # focal length in frame heights
Z_TREE = 7.0              # depth of the tree / perches
MOON = (0.16, 0.55, 0.345)  # centre x (from frame centre), centre y, radius -- frame heights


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
    i = math.floor(x)
    f = x - i
    u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0)
    a = _h(i, seed)
    return (a + (_h(i + 1, seed) - a) * u) * 2.0 - 1.0


def _ss(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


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


def _norm(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


# --------------------------------------------------------------- round cones
def cone_cover(ax, ay, bx, by, ra, rb, w, h, alpha=None):
    """Coverage image of a batch of 2D uneven capsules (pixel units)."""
    ra = np.maximum(ra, 0.35)
    rb = np.maximum(rb, 0.35)
    x0 = np.floor(np.minimum(ax - ra, bx - rb) - 1).astype(np.int64)
    x1 = np.ceil(np.maximum(ax + ra, bx + rb) + 1).astype(np.int64)
    y0 = np.floor(np.minimum(ay - ra, by - rb) - 1).astype(np.int64)
    y1 = np.ceil(np.maximum(ay + ra, by + rb) + 1).astype(np.int64)
    x0 = np.clip(x0, 0, w)
    x1 = np.clip(x1, 0, w)
    y0 = np.clip(y0, 0, h)
    y1 = np.clip(y1, 0, h)
    bw = np.maximum(x1 - x0, 0)
    bh = np.maximum(y1 - y0, 0)
    area = bw * bh
    keep = area > 0
    out = np.zeros(h * w, F32)
    if not keep.any():
        return out.reshape(h, w)
    ax, ay, bx, by, ra, rb = ax[keep], ay[keep], bx[keep], by[keep], ra[keep], rb[keep]
    x0, y0, bw, area = x0[keep], y0[keep], bw[keep], area[keep]
    al = None if alpha is None else alpha[keep]
    total = int(area.sum())
    seg = np.repeat(np.arange(area.size), area)
    start = np.cumsum(area) - area
    loc = np.arange(total) - start[seg]
    bws = bw[seg]
    px = (x0[seg] + loc % bws).astype(F32) + F32(0.5)
    py = (y0[seg] + loc // bws).astype(F32) + F32(0.5)
    Ax, Ay = ax[seg], ay[seg]
    dx, dy = bx - ax, by - ay
    L = np.maximum(np.sqrt(dx * dx + dy * dy), 1e-4)
    ex, ey = (dx / L)[seg], (dy / L)[seg]
    qx, qy = px - Ax, py - Ay
    yl = qx * ex + qy * ey
    xl = np.abs(qx * ey - qy * ex)
    r1, r2, Ls = ra[seg], rb[seg], L[seg]
    b = np.clip((r1 - r2) / Ls, -0.999, 0.999)
    a = np.sqrt(1.0 - b * b)
    k = -b * xl + a * yl
    d_mid = xl * a + yl * b - r1
    d_a = np.sqrt(xl * xl + yl * yl) - r1
    d_b = np.sqrt(xl * xl + (yl - Ls) ** 2) - r2
    d = np.where(k < 0, d_a, np.where(k > a * Ls, d_b, d_mid))
    cov = np.clip(0.5 - d, 0.0, 1.0)
    if al is not None:
        cov = cov * al[seg]
    idx = (py.astype(np.int64)) * w + px.astype(np.int64)
    out += np.bincount(idx, weights=cov, minlength=h * w).astype(F32)
    return np.minimum(out, 1.0).reshape(h, w)


# ------------------------------------------------------------------- skeleton
# bones: (joint a, joint b, radius a, radius b) in wingspan units
J = {n: i for i, n in enumerate(
    "chest tail0 head beak0 beak1 tail1 tailp "
    "Sl Wl Tl Bl F0l F1l F2l Sr Wr Tr Br F0r F1r F2r".split())}
BONES = [
    ("chest", "tail0", 0.060, 0.036),
    ("head", "head", 0.046, 0.046),
    ("beak0", "beak1", 0.024, 0.004),
    ("tail0", "tail1", 0.026, 0.066),
    ("tail0", "tailp", 0.022, 0.006),
]
for s_ in "lr":
    BONES += [("S" + s_, "W" + s_, 0.072, 0.058), ("W" + s_, "T" + s_, 0.055, 0.020),
              ("B" + s_, "F0" + s_, 0.020, 0.007), ("B" + s_, "F1" + s_, 0.018, 0.006),
              ("B" + s_, "F2" + s_, 0.016, 0.006)]
BA = np.array([J[b[0]] for b in BONES])
BB = np.array([J[b[1]] for b in BONES])
BRA = np.array([b[2] for b in BONES], F32)
BRB = np.array([b[3] for b in BONES], F32)

# folded (perched) pose, local coords (x right, y up, z forward)
_PERCH = {
    "chest": (0, 0.0, 0.08), "tail0": (0, 0.0, -0.14), "head": (0, 0.06, 0.20),
    "beak0": (0, 0.055, 0.235), "beak1": (0, 0.045, 0.31), "tail1": (0, -0.01, -0.30),
    "tailp": (0, -0.01, -0.34),
    "Sl": (-0.03, 0.02, 0.05), "Wl": (-0.04, 0.03, -0.06), "Tl": (-0.02, 0.02, -0.26),
    "Bl": (-0.035, 0.025, -0.12), "F0l": (-0.02, 0.02, -0.27), "F1l": (-0.02, 0.015, -0.25),
    "F2l": (-0.02, 0.01, -0.23),
}
for k_, v_ in list(_PERCH.items()):
    if k_.endswith("l"):
        _PERCH[k_[:-1] + "r"] = (-v_[0], v_[1], v_[2])
PERCH_POSE = np.array([_PERCH[n] for n in sorted(J, key=J.get)], F32)


def flight_pose(phase, m, fold_boost):
    """Local joint positions (N, nJ, 3) for flap phase in [0,1) and flap weight m."""
    n = phase.size
    ph = phase % 1.0
    down = ph < 0.55
    e_d = _ss(0.0, 0.55, ph)
    e_u = _ss(0.55, 1.0, ph)
    th_up, th_dn = math.radians(52), math.radians(-38)
    th = np.where(down, th_up + (th_dn - th_up) * e_d, th_dn + (th_up - th_dn) * e_u)
    su = np.where(down, 0.0, np.sin(math.pi * np.clip((ph - 0.55) / 0.45, 0, 1)))
    beta = np.radians(4.0) + su * np.radians(62.0) * (1.0 + 0.3 * fold_boost)
    th2 = np.where(down, np.radians(12.0) * np.sin(math.pi * e_d), -np.radians(28.0) * su)
    # glide pose
    th = np.radians(7.0) + m * (th - np.radians(7.0))
    beta = np.radians(9.0) + m * (beta - np.radians(9.0))
    th2 = np.radians(-3.0) + m * (th2 - np.radians(-3.0))
    P = np.zeros((n, len(J), 3), F32)
    bob = 0.02 * m * np.cos(2 * math.pi * ph)
    P[:, J["chest"]] = np.stack([0 * th, bob, 0 * th + 0.10], 1)
    P[:, J["tail0"]] = np.stack([0 * th, bob, 0 * th - 0.15], 1)
    P[:, J["head"]] = np.stack([0 * th, bob + 0.012, 0 * th + 0.215], 1)
    P[:, J["beak0"]] = np.stack([0 * th, bob + 0.008, 0 * th + 0.245], 1)
    P[:, J["beak1"]] = np.stack([0 * th, bob - 0.004, 0 * th + 0.325], 1)
    P[:, J["tail1"]] = np.stack([0 * th, bob, 0 * th - 0.33], 1)
    P[:, J["tailp"]] = np.stack([0 * th, bob, 0 * th - 0.385], 1)
    for s_, sg in (("l", -1.0), ("r", 1.0)):
        S = np.stack([0 * th + sg * 0.04, bob + 0.012, 0 * th + 0.05], 1)
        arm = np.stack([sg * np.cos(th), np.sin(th), 0 * th - 0.05], 1)
        W = S + 0.21 * _norm(arm)
        thh = th + th2
        hand = np.stack([sg * np.cos(thh) * np.cos(beta), np.sin(thh), -np.sin(beta) * np.cos(thh)], 1)
        hand = _norm(hand)
        T = W + 0.27 * hand
        B = W + 0.13 * hand
        P[:, J["S" + s_]] = S
        P[:, J["W" + s_]] = W
        P[:, J["T" + s_]] = T
        P[:, J["B" + s_]] = B
        back = np.array([0.0, 0.0, -1.0], F32)
        for j in range(3):
            P[:, J["F%d%s" % (j, s_)]] = T + (0.045 * (j + 1)) * back - (0.028 * j) * hand
    return P


# -------------------------------------------------------------------- plate
class Plate(Scene):
    NAME = "corvus"
    PLATE = "X"
    TITLE = "CORVUS"
    SUBTITLE = "nuntii noctis"
    DURATION = LOOP
    SX, SY = 2, 4
    XEROX = {"grain": 0.045, "vignette": 0.36, "streaks": 2}

    NF = 16          # flock
    NH = 2           # hero close passes
    NP = 4           # perched

    def __init__(self, seed=0):
        super().__init__(seed)
        rng = np.random.default_rng(seed * 13 + 5)
        nf = self.NF
        self.lag = rng.uniform(0.0, 2.6, nf)
        self.kh = rng.integers(1, 4, (nf, 3, 2))                 # harmonics of OM
        self.amp = rng.uniform(0.3, 1.2, (nf, 3, 2)) * np.array([1.2, 0.6, 1.4])[None, :, None]
        self.pha = rng.uniform(0, math.tau, (nf, 3, 2))
        n = nf + self.NH + self.NP
        self.size = rng.uniform(1.35, 1.6, n)
        self.flapf = np.round(rng.uniform(2.6, 3.3, n) * LOOP) / LOOP   # whole cycles per loop
        self.flap0 = rng.random(n)
        self.glk = rng.integers(2, 6, n)
        self.glp = rng.uniform(0, math.tau, n)
        self.scat = _norm(rng.normal(size=(n, 3))) * np.array([1.0, 0.7, 0.6])
        self.esc = rng.uniform(0, math.tau, n)
        self._g = None
        self._bar = None
        self.reset()

    def reset(self):
        self.trig_flock = -1e9
        self.trig_tree = -1e9
        self._lastx = None

    # ---------------------------------------------------------------- paths
    @staticmethod
    def _to_world(sx, sy, z):
        return np.stack([sx * z / FOC, (sy - 0.5) * z / FOC, z], -1)

    def _anchor(self, t):
        a = OM * t
        sx = 0.16 + 0.80 * np.sin(a)
        sy = 0.42 + 0.14 * np.sin(2 * a + 0.6) - 0.05 * np.cos(a)
        z = 9.0 + 3.2 * np.cos(a + 0.5)
        return sx, sy, z

    def _flock(self, t, idx):
        """World positions of flock birds ``idx`` at time t (array)."""
        tt = t - self.lag[idx]
        sx, sy, z = self._anchor(tt)
        P = self._to_world(sx, sy, z)
        a = OM * t
        off = (self.amp[idx] * np.sin(self.kh[idx] * a + self.pha[idx])).sum(-1)
        return P + off

    def _hero(self, t, k):
        th = (1.0, -1.0)[k]
        tc = (8.0, 25.5)[k]
        a = OM * (t - tc)
        R = 7.0
        X = -th * R * np.sin(a)
        Z = -4.6 + 6.6 * np.cos(a)
        Y = (0.36 - 0.5 if k == 0 else 0.56 - 0.5) * np.maximum(Z, 0.5) + 0.6 * np.sin(a) * th
        return np.stack([X, Y, Z], -1)

    def _positions(self, t):
        """All bird positions (N,3), flight weight w (N,) (0 = perched)."""
        g = self._g
        nf, nh, npch = self.NF, self.NH, self.NP
        P = np.zeros((nf + nh + npch, 3))
        w = np.ones(nf + nh + npch)
        P[:nf] = self._flock(t, np.arange(nf))
        # scan-bar scatter of the flock
        s = t - self.trig_flock
        if 0 <= s < 9:
            D = 2.6 * (1 - math.exp(-s / 0.3)) * math.exp(-s / 2.6)
            P[:nf] += D * self.scat[:nf] * np.array([1.0, 1.0, 1.0])
        for k in range(nh):
            P[nf + k] = self._hero(t, k)
        tl = t % LOOP
        st = t - self.trig_tree
        for k in range(npch):
            i = nf + nh + k
            perch = g["perch_w"][k] if g is not None else np.array([-4.0, -1.0, Z_TREE])
            wk = 0.0
            target = None
            if k < 2:  # scheduled sorties: join the flock and come back
                t0, t1 = ((5.0, 15.5), (19.0, 31.0))[k]
                wk = float(_ss(t0, t0 + 2.2, tl) * (1 - _ss(t1 - 2.6, t1, tl)))
                if wk > 0:
                    target = self._flock(t, np.array([(3 + 7 * k) % nf]))[0] + np.array([0.0, 0.6, -1.0])
            if 0 <= st < 10:
                ws = float(_ss(0.0, 0.45, st) * (1 - _ss(7.0, 9.8, st)))
                if ws > wk:
                    ph = self.esc[i]
                    esc = perch + np.array([2.6 * math.sin(0.9 * st + ph) * (1 - math.exp(-st)),
                                            -2.2 * (1 - math.exp(-st / 0.6)) + 0.4 * math.sin(1.3 * st + ph),
                                            1.4 * math.sin(0.7 * st + ph)])
                    if target is None or ws > wk:
                        target = esc
                    wk = ws
            if target is None or wk <= 0:
                P[i] = perch
                w[i] = 0.0
            else:
                e = wk * wk * (3 - 2 * wk)
                P[i] = perch + (target - perch) * e
                w[i] = wk
        return P, w

    # ---------------------------------------------------------------- setup
    def setup(self, f):
        h, w, U, asp = f.h, f.w, float(f.h), float(f.aspect)
        Wu = w * asp / U
        kc = min(1.0, (Wu * 0.5) / 0.833)
        cx = w * 0.5
        X = ((np.arange(w, dtype=F32) + 0.5 - cx) * asp / U)[None, :]   # frame heights, x from centre
        Y = ((np.arange(h, dtype=F32) + 0.5) / U)[:, None]
        pix = 1.0 / U
        mxu, myu, mr = MOON[0] * kc, MOON[1], MOON[2]
        rng = np.random.default_rng(self.seed + 21)

        # ---- moon --------------------------------------------------------------
        dx = (X - mxu) / mr
        dy = (Y - myu) / mr
        r2 = dx * dx + dy * dy
        r = np.sqrt(r2)
        inside = np.clip((1.0 - r) * mr / pix + 0.5, 0, 1)
        nzc = np.sqrt(np.clip(1.0 - r2, 0.0, 1.0))
        lon = np.arctan2(dx, np.maximum(nzc, 1e-3))
        lat = np.arcsin(np.clip(dy, -1, 1))
        u_, v_ = lon * 1.15, lat * 1.15
        maria = mx.smoothstep(0.02, 0.32, nz.fbm2(u_ * 1.25 + 7.3, v_ * 1.25 - 2.1, octaves=4, seed=self.seed + 3))
        maria = maria * (0.75 + 0.25 * mx.smoothstep(-0.3, 0.4, nz.fbm2(u_ * 4 + 1, v_ * 4, octaves=2, seed=9)))
        alb = 0.64 - 0.32 * maria
        alb = alb * (0.93 + 0.07 * nz.fbm2(u_ * 14, v_ * 14, octaves=2, seed=self.seed + 4))
        # craters: cellular pits with a lit rim (light from upper left)
        F1, F2, cid = nz.worley2(u_ * 5.0 + 3.0, v_ * 5.0 + 1.0, seed=self.seed + 5)
        rc = 0.14 + 0.22 * ((cid & np.uint32(0xFF)).astype(F32) / 255.0)
        big = ((cid >> np.uint32(8)) & np.uint32(0xFF)).astype(F32) / 255.0 < 0.45
        pit = mx.smoothstep(rc, rc * 0.6, F1) * big
        ring = np.exp(-((F1 - rc) / 0.05) ** 2) * big
        alb = alb * (1.0 - 0.22 * pit) + 0.16 * ring
        # a rayed crater low on the disc (Tycho)
        tx_, ty_ = -0.18, 0.42
        ddx, ddy = dx - tx_, dy - ty_
        dd = np.sqrt(ddx * ddx + ddy * ddy)
        ang = np.arctan2(ddy, ddx)
        rays = np.clip(np.cos(ang * 9.0 + 2.0 * nz.value1(ang * 3.0, seed=3)), 0, 1) ** 14
        rays = rays * np.exp(-dd / 0.55) * mx.smoothstep(0.05, 0.1, dd)
        alb = alb + 0.20 * rays
        alb = alb * (1.0 - 0.35 * mx.smoothstep(0.045, 0.02, dd)) + 0.35 * np.exp(-((dd - 0.05) / 0.012) ** 2)
        limb = 0.70 + 0.30 * nzc ** 0.55
        moon = np.clip(alb * limb, 0, 1.05) * inside
        # engraver's line screen on the disc (diagonal hatching, faint)
        Xp = np.arange(w, dtype=F32)[None, :]
        Yp = np.arange(h, dtype=F32)[:, None]
        moon = moon * (0.94 + 0.06 * np.cos((Xp + Yp * 0.5) * (math.tau / 3.0)))
        rr = np.maximum(r - 1.0, 0.0)
        halo = (0.20 * np.exp(-rr / 0.10) + 0.07 * np.exp(-rr / 0.55)) * (1 - inside)
        sky = 0.0 * Y
        base = (sky + halo + moon).astype(F32)

        # ---- foreground: hill, crosses, dead tree ---------------------------------
        xs = X[0]
        hill = 0.815 + 0.04 * np.sin(xs * 2.3 + 2.2) + 0.018 * np.sin(xs * 5.1 + 2.0) \
            + 0.008 * nz.value1(xs * 40.0, seed=4)
        FG = np.clip((Y - hill[None, :]) / pix + 0.5, 0, 1).astype(F32)
        segs = []   # (ax, ay, bx, by, ra, rb) frame heights

        def seg(a, b, ra, rb):
            segs.append((a[0], a[1], b[0], b[1], ra, rb))

        def hill_y(x):
            return float(np.interp(x, xs, hill))

        for (x, hgt, lean, celt) in ((0.30 * kc, 0.085, 0.10, True), (0.47 * kc, 0.06, -0.18, False),
                                     (0.07 * kc, 0.055, 0.25, False), (0.62 * kc, 0.05, 0.05, False)):
            y0 = hill_y(x) + 0.01
            top = (x + math.sin(lean) * hgt, y0 - math.cos(lean) * hgt)
            seg((x, y0), top, 0.0065, 0.0055)
            arm_y = 0.72
            ax_, ay_ = x + math.sin(lean) * hgt * arm_y, y0 - math.cos(lean) * hgt * arm_y
            cl, sl = math.cos(lean), math.sin(lean)
            half = hgt * 0.30
            seg((ax_ - cl * half, ay_ - sl * half), (ax_ + cl * half, ay_ + sl * half), 0.0055, 0.0055)
            if celt:
                th = np.linspace(0, math.tau, 25)
                rr_ = hgt * 0.16
                pts = np.stack([ax_ + rr_ * np.cos(th), ay_ + rr_ * np.sin(th)], 1)
                for a, b in zip(pts[:-1], pts[1:]):
                    seg(a, b, 0.0028, 0.0028)
        # the dead tree: recursive gnarled branches
        perches = []
        tx0 = -0.06 * kc

        def branch(p, ang, L, r, depth):
            pts = [p]
            q = np.array(p, float)
            n = 3
            for k in range(n):
                ang_k = ang + rng.normal(0, 0.22)
                q = q + (L / n) * np.array([math.cos(ang_k), math.sin(ang_k)])
                pts.append(tuple(q))
            rads = np.linspace(r, r * 0.72, n + 1)
            for k in range(n):
                seg(pts[k], pts[k + 1], rads[k], rads[k + 1])
            end = pts[-1]
            if depth >= 5 or r < 0.0016:
                if depth >= 3 and abs(math.sin(ang)) < 0.75 and len(perches) < 40:
                    perches.append((end, ang))
                return
            nb = 2 if depth < 2 else (2 if rng.random() < 0.7 else 3)
            for j in range(nb):
                da = rng.uniform(0.25, 0.75) * (1 if j % 2 == 0 else -1)
                # pull branches toward the moon (right) and upward
                na = ang + da + 0.10
                na = max(min(na, math.radians(-8)), math.radians(-172))
                if depth >= 2 and len(perches) < 40 and abs(math.cos(ang)) > 0.6:
                    perches.append((pts[2], ang))
                branch(end, na, L * rng.uniform(0.62, 0.8), r * rng.uniform(0.58, 0.72), depth + 1)

        base_y = hill_y(tx0) + 0.02
        branch((tx0, base_y), math.radians(-78), 0.27, 0.024, 0)
        branch((tx0 + 0.012, base_y - 0.19), math.radians(-22), 0.22, 0.013, 2)
        branch((tx0 - 0.004, base_y - 0.23), math.radians(-155), 0.17, 0.011, 2)
        sg = np.array(segs, np.float64)
        to_px = lambda xv: cx + xv * U / asp  # noqa: E731
        cov = cone_cover(to_px(sg[:, 0]).astype(F32), (sg[:, 1] * U).astype(F32), to_px(sg[:, 2]).astype(F32),
                         (sg[:, 3] * U).astype(F32), (sg[:, 4] * U).astype(F32), (sg[:, 5] * U).astype(F32), w, h)
        FG = np.maximum(FG, cov)
        # rim light on the foreground: edges facing the moon, only near the disc
        mdx = mxu - X
        mdy = myu - Y
        ml = np.sqrt(mdx * mdx + mdy * mdy) + 1e-6
        ux, uy = mdx / ml, mdy / ml
        sxp = np.where(ux > 0, rs.shift(FG, -1, 0), rs.shift(FG, 1, 0))
        syp = np.where(uy > 0, rs.shift(FG, 0, -1), rs.shift(FG, 0, 1))
        edge = FG * np.clip(np.abs(ux) * (1 - sxp) + np.abs(uy) * (1 - syp), 0, 1)
        glow_near = np.exp(-np.maximum(ml - mr, 0) / 0.12)
        fg_rim = (edge * (0.10 + 0.45 * glow_near)).astype(F32)
        # perches: pick spread-out branch points
        pp = []
        cand = sorted(perches, key=lambda e: e[0][1])
        for (pt, ang) in cand:
            if pt[1] > base_y - 0.12:
                continue
            if all(abs(pt[0] - q[0]) > 0.06 or abs(pt[1] - q[1]) > 0.06 for q in pp):
                pp.append(pt)
            if len(pp) >= self.NP:
                break
        while len(pp) < self.NP:
            pp.append((tx0 + 0.05 * len(pp), base_y - 0.3))
        perch_w = [self._to_world(p[0], p[1] - 0.012, Z_TREE) for p in pp]
        facing = [1.0 if p[0] < tx0 + 0.02 else -1.0 for p in pp]
        facing = [(-fa if k % 2 else fa) for k, fa in enumerate(facing)]

        # ---- clouds: two tileable bands --------------------------------------------
        hh, wh = h // 2, w // 2
        bands = []
        for k, (yc, hw_, speed, sd) in enumerate(((0.30, 0.10, 1, 11), (0.62, 0.09, 2, 23))):
            tex = _pfbm(hh, wh, max(wh / 6.0, 4.0), 4, self.seed + sd)
            yy = (np.arange(hh, dtype=F32)[:, None] + 0.5) * 2.0 / U
            env = np.exp(-((yy - yc) / hw_) ** 2)
            bands.append((tex.astype(F32), env.astype(F32), speed))
        moon_near = (inside + 0.6 * np.exp(-rr / 0.08)).astype(F32)
        self._g = dict(base=base, inside=inside.astype(F32), moon=moon.astype(F32), halo=halo.astype(F32),
                       FG=FG.astype(F32), fg_rim=fg_rim, bands=bands, moon_near=moon_near,
                       perch_w=np.array(perch_w), facing=np.array(facing), U=U, asp=asp, cx=cx,
                       mu=(cx + mxu * U / asp) / w, mspan=(mr * U / asp) / w,
                       rimlight=(0.10 + 0.35 * glow_near).astype(F32), ux=ux, uy=uy,
                       tree_u=(cx + tx0 * U / asp) / w)

    # ---------------------------------------------------------------- update
    def update(self, t, dt):
        bar = self._bar
        g = self._g
        if bar is None or g is None or not bar.active:
            self._lastx = None
            return
        x = bar.x
        last = self._lastx
        self._lastx = x
        if last is None:
            return
        tu = g["tree_u"]
        if last < tu + 0.05 <= x and t - self.trig_tree > 8.0:
            self.trig_tree = t
        sx, sy, z = self._anchor(t - 1.3)
        fu = (g["cx"] + sx * g["U"] / g["asp"]) / (2 * g["cx"])
        if last < fu <= x and t - self.trig_flock > 5.0:
            self.trig_flock = t

    # ---------------------------------------------------------------- render
    def _birds(self, t, bar):
        """Primitive arrays for every bird: ax, ay, bx, by, ra, rb (px), depth."""
        g = self._g
        U, asp, cx = g["U"], g["asp"], g["cx"]
        h2 = 0.5 * U * 2.0 / 2.0
        eps = 0.04
        P0, w0 = self._positions(t - eps)
        P1, w1 = self._positions(t)
        P2, _ = self._positions(t + eps)
        n = P1.shape[0]
        vel = (P2 - P0) / (2 * eps)
        acc = (P2 - 2 * P1 + P0) / (eps * eps)
        speed = np.linalg.norm(vel, axis=1)
        f = _norm(vel)
        # perched / slow birds face along their branch
        slow = speed < 0.4
        npch = self.NP
        pi0 = self.NF + self.NH
        fac = np.zeros((n, 3))
        fac[pi0:, 0] = g["facing"]
        fac[:, 1] = -0.55
        fac = _norm(fac)
        f = np.where(slow[:, None], fac, f)
        up_w = np.array([0.0, -1.0, 0.0])
        r = _norm(np.cross(f, up_w))
        u = np.cross(r, f)
        alat = (acc * r).sum(1)
        bank = np.clip(-alat * 0.12, -1.0, 1.0)
        cb, sb = np.cos(bank)[:, None], np.sin(bank)[:, None]
        r, u = r * cb + u * sb, u * cb - r * sb
        # flap state
        s_f = t - self.trig_flock
        boost = np.zeros(n)
        if 0 <= s_f < 8:
            boost[:self.NF] = math.exp(-s_f / 2.2)
        s_t = t - self.trig_tree
        if 0 <= s_t < 10:
            boost[pi0:] = np.maximum(boost[pi0:], math.exp(-s_t / 3.0) * (w1[pi0:] > 0))
        if bar is not None and bar.active:
            sxp = (cx + P1[:, 0] / np.maximum(P1[:, 2], 0.3) * FOC * U / asp) / (2 * cx)
            boost = np.maximum(boost, 0.8 * np.minimum(np.asarray(bar.light_at(sxp)), 1.0))
        glide = _ss(-0.35, 0.35, np.sin(self.glk * OM * t + self.glp))
        m = np.clip(glide + boost, 0, 1)
        m[self.NF:pi0] = 1.0
        takeoff = (w1 > 0) & (w1 < 1)
        m[takeoff] = 1.0
        freq = self.flapf * (1.0 + 0.55 * boost)
        phase = self.flap0 + self.flapf * t + 0.55 * boost * (t % 7.0)
        pose = flight_pose(phase, m, boost)
        # perched blend
        pw = np.clip(1.0 - w1 * 4.0, 0, 1)
        if pw.any():
            hop = 0.012 * np.sin(t * 2.0 + np.arange(n))[:, None]
            pp = PERCH_POSE[None] + np.array([0, 1.0, 0])[None, None] * hop[:, :, None]
            pose = pose * (1 - pw)[:, None, None] + pp * pw[:, None, None]
        sz = self.size[:, None, None]
        Wp = (P1[:, None, :] + sz * (pose[..., 0:1] * r[:, None, :] + pose[..., 1:2] * u[:, None, :]
                                     + pose[..., 2:3] * f[:, None, :]))
        Z = np.maximum(Wp[..., 2], 0.05)
        px = cx + Wp[..., 0] / Z * FOC * U / asp
        py = 0.5 * U + Wp[..., 1] / Z * FOC * U
        scale = (self.size[:, None] / Z) * FOC * U
        vis = Z > 0.35
        ax, ay, bx, by = px[:, BA], py[:, BA], px[:, BB], py[:, BB]
        ra = BRA[None, :] * scale[:, BA]
        rb = BRB[None, :] * scale[:, BB]
        ok = vis[:, BA] & vis[:, BB]
        depth = np.repeat(P1[:, 2:3], len(BONES), 1)
        return ax[ok], ay[ok], bx[ok], by[ok], ra[ok], rb[ok], depth[ok], h2

    def render(self, f, t):
        g = self._g
        self._bar = f.bar
        bar = f.bar
        h, w = f.h, f.w
        lum = f.lum
        # ---- moon flare under the lamp --------------------------------------------
        flare = 0.0
        if bar is not None and bar.active and bar.strength > 0:
            us = g["mu"] + g["mspan"] * np.linspace(-1, 1, 7)
            flare = float(np.mean(np.minimum(bar.light_at(us), 1.2)))
        lum[:] = g["base"]
        if flare > 0:
            lum += g["moon"] * F32(0.45 * flare) + g["halo"] * F32(1.6 * flare)
        # ---- clouds -------------------------------------------------------------------
        tl = t % LOOP
        hh, wh = h // 2, w // 2
        cden = np.zeros((hh, wh), F32)
        for tex, env, speed in g["bands"]:
            off = (tl / LOOP) * wh * speed
            o0 = int(math.floor(off))
            fr = F32(off - o0)
            a = np.roll(tex, o0, axis=1)
            b = np.roll(a, 1, axis=1)
            c = a + (b - a) * fr
            cden = np.maximum(cden, mx.smoothstep(0.50, 0.72, c) * env)
        cd = np.repeat(np.repeat(cden, 2, axis=0), 2, axis=1)[:h, :w]
        mn = g["moon_near"]
        lining = cd * (1.0 - cd) * 4.0 * mn * F32(0.55)
        lum *= 1.0 - cd * (0.82 * mn + 0.3 * (1 - mn))
        lum += lining + cd * F32(0.05)
        # ---- birds --------------------------------------------------------------------
        ax, ay, bx, by, ra, rb, dep, _ = self._birds(t, bar)
        far = dep >= Z_TREE - 0.2
        alpha = np.clip(1.25 - (dep - 6.0) / 20.0, 0.75, 1.0).astype(F32)

        def comp(sel):
            if not sel.any():
                return
            cov = cone_cover(ax[sel].astype(F32), ay[sel].astype(F32), bx[sel].astype(F32), by[sel].astype(F32),
                             ra[sel].astype(F32), rb[sel].astype(F32), w, h, alpha[sel])
            ux, uy = g["ux"], g["uy"]
            sxp = np.where(ux > 0, rs.shift(cov, -1, 0), rs.shift(cov, 1, 0))
            syp = np.where(uy > 0, rs.shift(cov, 0, -1), rs.shift(cov, 0, 1))
            edge = cov * np.clip(np.abs(ux) * (1 - sxp) + np.abs(uy) * (1 - syp), 0, 1)
            lum[:] = lum * (1.0 - cov) + edge * g["rimlight"]

        comp(far)
        # ---- foreground -------------------------------------------------------------------
        lum[:] = lum * (1.0 - g["FG"]) + g["fg_rim"]
        comp(~far)
