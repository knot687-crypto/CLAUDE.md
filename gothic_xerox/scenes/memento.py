"""Plate VI -- MEMENTO MORI: a skull by candle light.

An anatomical human skull floats in the dark beside a single tallow candle.
The flame is the only key light -- at the height of the orbits, to the left
and in front -- so the bone is carved out of black by one warm, flickering source: orbits
and nasal cavity sink to pitch, the brow and cheekbones throw shadows, a
faint cool rim keeps the far side from vanishing entirely.  Below, a
banderole bears the vanitas inscription.

Storyboard (36 s loop; choreography is periodic, flicker/smoke run on)
     0 -  5 s  The skull, turned a little towards the candle, face fully
               lit; MEMENTO MORI rests centred on the banderole.
     5 -  9 s  It turns slowly past frontal; the inscription QVOD TV ES EGO
               FVI + QVOD EGO SVM TV ERIS begins to crawl along the ribbon.
     9 - 13 s  It speaks: the jaw opens and closes in irregular syllables
               (hinged at the TMJ, the condyle gliding forward as it opens).
    13 - 19 s  Contre-jour: it turns its face away from the light, into the
               dark; only the side of the vault and the rim light hold it.
    19 - 25 s  It turns back and laughs: head thrown back, the jaw chatters;
               a draught makes the flame gutter and every shadow dances.
    25 - 30 s  A slow nod towards the candle.
    30 - 34 s  A long, wide yawn that snaps shut; the loop closes.
    always     the candle flickers (intensity + position jitter, the flame
               leans and stretches with it), a smoke filament rises and
               curls, a moth circles the flame -- a dark silhouette when it
               crosses in front of the halo, lit when it passes behind.

Scan bar
    As the copier lamp passes over the skull the bone bleaches -- shading
    collapses to flat, overexposed white (sutures and foramina stay dark),
    with a short afterglow behind the lamp -- and two pinpoints of light
    kindle deep in the orbits, then fade slowly over several seconds
    (depth-tested: hidden when the rim of the orbit hides them).

Technique
    * _memento_skull: cranium and mandible as SDFs, sampled once into
      shuffled surface point clouds (octree-refined sampler + one Newton
      step, ~0.6 s, class-level cache) with normals, baked AO, cavity
      darkening and albedo (mottling, sutures, foramina, enamel).
    * Per frame: rigid transforms (cranium; mandible about the TMJ), a
      shuffled prefix of each cloud sized to the canvas (~1.35 px between
      points, 2x2 stamps), back faces culled.
    * Candle light: point light with distance falloff; cast shadows from a
      shadow map rendered *from the flame* (light-space perspective splat of
      the light-facing points with zsplat_fast, depth compare with bias);
      key quantised into engraving bands; cool fresnel rim, faint fill and
      a warm bounce from below; enamel glint.
    * Legibility passes in screen space: cavities (low baked cavity value)
      are filled solid black and ringed with bright bone rims; the
      silhouette gets a continuous bright keyline and a 1 px black moat;
      teeth carry baked interproximal / incisal darkening, so the row reads
      as separate strokes.
    * zsplat_fast + fill_holes; occlusion contours (depth_edges) inked
      bright on the near side in proportion to the light there, dark on the
      far side.
    * Flame: analytic teardrop with a dark wick notch, overexposed core,
      lean/stretch driven by the same noise as the light jitter; two-level
      halo.  Smoke: particles emitted at the flame tip, advected by an
      analytic curl field (stream function of travelling waves; laminar
      near the wick, turbulent higher up) and drawn as one filament in
      emission order (torn and faded where it stretches).
    * Banderole: a waving band with swallow-tailed ends drawn into the light
      buffer (edges catch the candle light, falling off to the right); the
      letter-spaced crawl is stamped as overlay glyphs following the band.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import noise as nz
from ..engine import raster as rs
from ..engine.scene import Scene
from . import _memento_skull as K

F32 = np.float32
LOOP = 36.0
TAU = 2.0 * math.pi
SPACING = 0.016

# choreography: (time s, yaw deg, pitch deg, roll deg) -- periodic Catmull-Rom
# yaw < 0 turns the face towards the candle (screen left); pitch > 0 nods down
KEYS = [
    (0.0, -13.0, 6.0, -3.0),
    (4.5, -16.0, 8.0, -4.0),
    (8.0, 5.0, 2.0, 2.0),
    (12.5, 9.0, 4.0, 3.0),
    (16.0, 53.0, 2.0, 5.0),       # contre-jour: the face turned away into the dark
    (18.5, 51.0, -1.0, 4.0),
    (21.0, 2.0, -7.0, 0.0),
    (23.0, -4.0, -11.0, -2.0),    # laughing, head thrown back
    (26.0, -20.0, 9.0, -3.0),     # a nod towards the candle
    (30.5, -12.0, 4.0, -2.0),
    (33.5, -8.0, -3.0, -3.0),
]

# banderole inscription (letter-spaced, ASCII only)
_PHRASES = ["MEMENTO MORI", "QVOD TV ES EGO FVI", "QVOD EGO SVM TV ERIS"]


def _spaced(s):
    return "   ".join(" ".join(word) for word in s.split())


CRAWL = "".join(_spaced(p) + "   +   " for p in _PHRASES)
_TITLE_LEN = len(_spaced(_PHRASES[0]))


def _ss(e0, e1, x):
    t = min(max((x - e0) / (e1 - e0), 0.0), 1.0)
    return t * t * (3.0 - 2.0 * t)


def _env(p, a, b, fi, fo):
    return _ss(a, a + fi, p) * (1.0 - _ss(b - fo, b, p))


def _rx(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=np.float64)


def _ry(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float64)


def _rz(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=np.float64)


def _spline(p):
    """Periodic Catmull-Rom through KEYS -> (yaw, pitch, roll) in degrees."""
    n = len(KEYS)
    ts = [k[0] for k in KEYS]
    i = 0
    while i + 1 < n and ts[i + 1] <= p:
        i += 1

    def key(j):
        q, r = divmod(j, n)
        k = KEYS[r]
        return k[0] + q * LOOP, np.array(k[1:], dtype=np.float64)

    t0, v0 = key(i - 1)
    t1, v1 = key(i)
    t2, v2 = key(i + 1)
    t3, v3 = key(i + 2)
    dt = t2 - t1
    u = (p - t1) / dt
    m1 = (v2 - v0) / (t2 - t0) * dt
    m2 = (v3 - v1) / (t3 - t1) * dt
    u2, u3 = u * u, u * u * u
    return (2 * u3 - 3 * u2 + 1) * v1 + (u3 - 2 * u2 + u) * m1 + (-2 * u3 + 3 * u2) * v2 + (u3 - u2) * m2


def _n1(x, seed):
    return float(nz.value1(np.float32(x), seed=seed)) - 0.5


class Plate(Scene):
    NAME = "memento"
    PLATE = "VI"
    TITLE = "MEMENTO MORI"
    SUBTITLE = "quod tu es, ego fui"
    DURATION = LOOP
    SX, SY = 2, 4
    HYSTERESIS = 0.05
    XEROX = {"grain": 0.04, "vignette": 0.34, "dust": 36, "specks": 0.003}

    D = 9.0                                   # camera distance (dm)
    FLAME = np.array([-1.45, 0.05, 2.00])     # flame centre, camera space (dm)
    PIVOT = np.array([0.0, -0.25, -0.05])     # nod / turn pivot (atlas), skull space
    CENTRE = np.array([0.0, 0.17, 0.02])      # skull space point placed at the origin
    RIM = np.array([0.62, 0.55, -0.56])       # cool rim light direction
    BOUNCE = np.array([-0.25, -1.0, 0.45])    # warm bounce from the table / banderole

    _MODEL = None

    @classmethod
    def model(cls):
        if cls._MODEL is None:
            cls._MODEL = K.build(spacing=SPACING, seed=3)
        return cls._MODEL

    # ----------------------------------------------------------------- setup
    def setup(self, f):
        m = self.model()
        w, h = f.w, f.h
        s = min(h * 0.32, w / 4.3)
        self.s = s
        self.fpx = s * self.D
        self.cx = w * 0.5 + 0.40 * s
        self.cy = h * 0.395
        # point budget: ~1.2 px between neighbouring points on screen
        e = s * SPACING
        frac = min(1.0, max(0.12, (e / 1.35) ** 2))
        self.size = 2 if e / math.sqrt(frac) < 1.5 else 3
        cr, md = m["cranium"], m["mandible"]
        nc = int(cr["p"].shape[0] * frac)
        nm = int(md["p"].shape[0] * frac)
        self.nc = nc
        self.Pc, self.Nc = cr["p"][:nc], cr["n"][:nc]
        self.Pm, self.Nm = md["p"][:nm], md["n"][:nm]
        cat = lambda k: np.concatenate([cr[k][:nc], md[k][:nm]])  # noqa: E731
        self.alb = cat("albedo")
        self.ao = cat("ao")
        self.cav = cat("cav")
        self.tooth = cat("tooth")
        self.flat = (0.72 * self.alb * (0.6 + 0.4 * self.ao) * self.cav ** 1.5).astype(F32)
        self.n = nc + nm
        self.P = np.empty((self.n, 3), F32)
        self.N = np.empty((self.n, 3), F32)
        # shadow map: occluders use every k-th point (~0.024 dm apart)
        self.SM = 112
        self.sstride = max(1, int(round(frac / 0.28)))
        self.rim_dir = (self.RIM / np.linalg.norm(self.RIM)).astype(F32)
        self.bounce_dir = (self.BOUNCE / np.linalg.norm(self.BOUNCE)).astype(F32)
        # candle drips (static), pixel units relative to the stick width
        rng = np.random.default_rng(self.seed + 61)
        self.drips = [(side, float(rng.uniform(0.15, 2.8)), float(rng.uniform(0.35, 1.3)),
                       float(rng.uniform(0.06, 0.16))) for side in (-1, 1) for _ in range(3)]
        self.runs = [(float(rng.uniform(-0.3, 0.3)), float(rng.uniform(0.8, 3.2))) for _ in range(3)]
        # banderole geometry (pixels)
        self.rib_xa, self.rib_xb = w * 0.15, w * 0.85
        self.rib_row = int(h * 0.885 / f.sy)
        self.rib_y = (self.rib_row + 0.5) * f.sy
        self.rib_hb = 2.0 * f.sy
        self.u = ((np.arange(w, dtype=F32) + 0.5) / w)

    def reset(self):
        self.kindle_on = -1e9
        self.kindle_off = -1e9
        n = 200
        self.sm_pos = np.zeros((n, 2), F32)
        self.sm_age = np.full(n, 1e9, F32)
        self.sm_k = -1

    # -------------------------------------------------------------- timeline
    def pose(self, p):
        yaw, pitch, roll = _spline(p)
        pitch += 1.3 * math.sin(TAU * p / LOOP * 3.0)
        # jaw: speech syllables, laughing chatter, a slow yawn that snaps shut
        jaw = 0.0
        e = _env(p, 8.8, 13.4, 0.4, 0.5)
        if e > 0:
            syl = 0.5 - 0.5 * math.cos(TAU * 2.1 * (p - 8.8))
            jaw += e * syl * (0.10 + 0.16 * (_n1(p * 1.7, 5) + 0.5))
        e = _env(p, 20.6, 24.6, 0.5, 0.6)
        if e > 0:
            jaw += e * (0.13 + 0.10 * abs(math.sin(TAU * 4.6 * (p - 20.6))))
        e = _env(p, 29.6, 33.6, 2.6, 0.18)
        if e > 0:
            jaw += 0.36 * e
        return math.radians(yaw), math.radians(pitch), math.radians(roll), jaw

    def flame(self, t, p):
        """Flicker: intensity, light jitter (dm), flame lean and stretch."""
        g = _env(p, 20.2, 25.6, 0.6, 1.5)          # the draught during the laugh
        a = _n1(t * 3.7, 11) + 0.35 * _n1(t * 8.3, 12)
        b = _n1(t * 1.3, 13)
        I = 1.0 + 0.16 * a + 0.10 * b - g * (0.22 + 0.25 * (_n1(t * 9.0, 14) + 0.5))
        lean = 0.9 * _n1(t * 2.2, 15) + 0.5 * _n1(t * 7.7, 16) + g * 1.6 * _n1(t * 4.0, 17)
        stretch = 1.0 + 0.22 * a - 0.25 * g
        jit = np.array([0.035 * lean, 0.03 * a, 0.0])
        return max(I, 0.25), lean, stretch, self.FLAME + jit

    # ------------------------------------------------------------ simulation
    def update(self, t, dt):
        if not hasattr(self, "sm_pos"):
            self.reset()
        dt = min(max(dt, 0.0), 0.1)
        rate = 50.0
        n = self.sm_pos.shape[0]
        _, lean, stretch, _ = self.flame(t, t % LOOP)
        F = self.FLAME
        tip = np.array([F[0] + 0.02 * lean, F[1] + 0.25 * stretch], F32)
        k1 = int(math.floor(t * rate))
        if k1 < self.sm_k - 1:                   # time ran backwards: start afresh
            self.reset()
        if k1 - self.sm_k > n:
            self.sm_k = k1 - n
        while self.sm_k < k1:
            self.sm_k += 1
            j = self.sm_k % n
            age = t - self.sm_k / rate
            self.sm_pos[j] = tip + np.array([0.0, 0.45 * age], F32)
            self.sm_age[j] = age
        live = self.sm_age < 5.0
        if np.any(live):
            P = self.sm_pos[live]
            A = self.sm_age[live]
            vx, vy = _curl(P[:, 0], P[:, 1], t)
            turb = 0.12 * np.clip((A - 0.12) / 0.9, 0.0, 1.0)
            P[:, 0] += (vx * turb + 0.05 * np.clip(A - 1.0, 0.0, 2.0)) * dt
            P[:, 1] += (vy * turb * 0.7 + 0.20 + 0.25 * np.exp(-A * 2.0)) * dt
            self.sm_pos[live] = P
        self.sm_age += dt

    # ------------------------------------------------------------ projection
    def proj(self, P):
        z = self.D - P[..., 2]
        iz = self.fpx / z
        return self.cx + P[..., 0] * iz, self.cy - P[..., 1] * iz, z

    # ------------------------------------------------------------------ draw
    def render(self, f, t):
        if not hasattr(self, "sm_pos"):
            self.reset()
        p = t % LOOP
        yaw, pitch, roll, jaw = self.pose(p)
        I, lean, stretch, F = self.flame(t, p)
        self.draw_skull(f, t, yaw, pitch, roll, jaw, I, F)
        fx, fy, _ = self.proj(self.FLAME)       # the candle stands still; the light jitters
        sc = self.fpx / (self.D - self.FLAME[2])
        self.draw_halo(f, fx, fy, sc, I)
        mz = self.moth_pos(t)
        if mz[2] < F[2]:
            self.draw_moth(f, t, mz, F, I)
        self.draw_candle(f, fx, fy, sc, I)
        self.draw_flame(f, fx, fy, sc, I, lean, stretch)
        if mz[2] >= F[2]:
            self.draw_moth(f, t, mz, F, I)
        self.draw_smoke(f, sc)
        self.draw_ribbon(f, t, p, fx, I)

    # ----------------------------------------------------------------- skull
    def draw_skull(self, f, t, yaw, pitch, roll, jaw, I, F):
        w, h = f.w, f.h
        R = _ry(yaw) @ _rx(pitch) @ _rz(roll)
        T = self.PIVOT - self.PIVOT @ R.T - self.CENTRE
        # mandible: hinge about the TMJ, condyle gliding forward as it opens
        RJ = _rx(jaw)
        tj = K.TMJ.astype(np.float64)
        TJ = tj - tj @ RJ.T + np.array([0.0, -0.02, 0.07]) * (jaw / 0.36)
        Rm = R @ RJ
        Tm = TJ @ R.T + T
        nc = self.nc
        P, N = self.P, self.N
        np.matmul(self.Pc, R.T.astype(F32), out=P[:nc])
        P[:nc] += T.astype(F32)
        np.matmul(self.Pm, Rm.T.astype(F32), out=P[nc:])
        P[nc:] += Tm.astype(F32)
        np.matmul(self.Nc, R.T.astype(F32), out=N[:nc])
        np.matmul(self.Nm, Rm.T.astype(F32), out=N[nc:])
        Ff = F.astype(F32)
        L = Ff[None, :] - P
        d2 = np.einsum("ij,ij->i", L, L)
        ndl = np.einsum("ij,ij->i", N, L) / np.sqrt(d2)
        # --- shadow map from the flame
        C = np.zeros(3)  # the skull centre sits at the origin
        fwd = C - F
        fwd = fwd / np.linalg.norm(fwd)
        rt = np.cross(fwd, [0.0, 1.0, 0.0])
        rt /= np.linalg.norm(rt)
        up = np.cross(rt, fwd)
        B = np.stack([rt, up, fwd]).astype(F32)
        dist = float(np.linalg.norm(C - F))
        half = math.asin(min(1.25 / dist, 0.95))
        SM = self.SM
        fs = (SM * 0.5 - 2.0) / math.tan(half)
        occ = np.flatnonzero(ndl[::self.sstride] > 0.0) * self.sstride
        Q = (P[occ] - Ff) @ B.T
        zq = np.maximum(Q[:, 2], 0.05)
        su = SM * 0.5 + Q[:, 0] / zq * fs
        sv = SM * 0.5 - Q[:, 1] / zq * fs
        sown, sdep = rs.zsplat_fast([(su, sv, zq, 2)], SM, SM)
        sown, sdep = rs.fill_holes(sown, sdep, 0.08)
        # --- camera: cull back faces
        E = np.array([0.0, 0.0, self.D], F32)
        V = E[None, :] - P
        vis = np.einsum("ij,ij->i", N, V) > -0.03 * np.sqrt(np.einsum("ij,ij->i", V, V))
        idx = np.flatnonzero(vis)
        Pv, Nv, Vv = P[idx], N[idx], V[idx]
        nl = ndl[idx]
        dv = d2[idx]
        Vn = Vv / np.sqrt(np.einsum("ij,ij->i", Vv, Vv))[:, None]
        # shadow lookup for lit, visible points
        lit = np.clip(nl, 0.0, 1.0)
        li = np.flatnonzero(nl > 0.0)
        if li.size:
            Q = (Pv[li] - Ff) @ B.T
            zq = np.maximum(Q[:, 2], 0.05)
            ui = np.clip((SM * 0.5 + Q[:, 0] / zq * fs).astype(np.int64), 0, SM - 1)
            vi = np.clip((SM * 0.5 - Q[:, 1] / zq * fs).astype(np.int64), 0, SM - 1)
            dm = sdep[vi, ui]
            sh = np.clip(1.0 - (zq - dm - 0.05) / 0.05, 0.0, 1.0)
            lit[li] *= sh
        band = 0.45 * lit + 0.55 * (np.floor(lit * 4.0 + 0.35) * 0.25)
        atten = I * 2.0 / (0.40 + 0.60 * dv)
        key = band * atten
        alb = self.alb[idx]
        ao = self.ao[idx]
        cav = self.cav[idx]
        fill = 0.09 * I * np.clip(0.55 + 0.45 * nl, 0.1, 1.0) * (0.5 + 0.5 * ao)
        bounce = 0.10 * I * np.clip(Nv @ self.bounce_dir, 0.0, 1.0) * ao
        val = alb * cav * (0.02 + fill + bounce + key * (0.4 + 0.6 * ao))
        fres = 1.0 - np.clip(np.einsum("ij,ij->i", Nv, Vn), 0.0, 1.0)
        rim = fres * fres * (0.25 + 0.75 * np.clip(Nv @ self.rim_dir + 0.25, 0.0, 1.0)) * 0.75 * cav
        val += rim
        tooth = self.tooth[idx]
        if np.any(tooth):
            ti = np.flatnonzero(tooth)
            Ln = (Ff[None, :] - Pv[ti])
            Ln /= np.sqrt(np.einsum("ij,ij->i", Ln, Ln))[:, None]
            H = Ln + Vn[ti]
            H /= np.sqrt(np.einsum("ij,ij->i", H, H))[:, None]
            spec = np.clip(np.einsum("ij,ij->i", Nv[ti], H), 0.0, 1.0) ** 24
            val[ti] += spec * 0.5 * atten[ti] * (lit[ti] > 0.05)
        edge = 0.10 + 0.75 * np.minimum(key * 1.6, 1.0)
        x, y, z = self.proj(Pv)
        self.skull_px = (float(x.min()), float(x.max()), float(y.min()), float(y.max()))
        pad = 3
        x0 = max(int(x.min()) - pad, 0)
        x1 = min(int(x.max()) + pad + 1, w)
        y0 = max(int(y.min()) - pad, 0)
        y1 = min(int(y.max()) + pad + 1, h)
        if x1 - x0 < 2 or y1 - y0 < 2:
            return
        cw, ch = x1 - x0, y1 - y0
        own, dep = rs.zsplat_fast([(x - x0, y - y0, z, self.size)], cw, ch)
        own, dep = rs.fill_holes(own, dep, 0.15)
        cov = own >= 0
        # close the rare 2x2 gaps of the random sampling (fill_holes needs 3
        # covered neighbours) -- else the keyline would ring them
        gaps = ~_dil(~_dil(cov)) & ~cov
        if gaps.any():
            own[gaps] = _dil(own)[gaps]
            dep[gaps] = -_dil(-dep)[gaps]
            cov = own >= 0
        o = np.where(cov, own, 0)
        img = val[o]
        near, far = rs.depth_edges(dep, 0.10)
        en = edge[o]
        img = np.where(near, np.maximum(img, en * 0.85), img)
        img[far] *= 0.12
        # orbits, nasal aperture, ear canals: solid black with bright bone rims
        lk = np.minimum(key[o] * 1.5, 1.0)
        hole = cov & (cav[o] < 0.45)
        hole = _dil(~_dil(~hole)) & cov     # opening: no specks
        ring = _dil(hole) & cov & ~hole
        img[hole] *= 0.03
        img[ring] = np.maximum(img[ring], 0.50 + 0.40 * lk[ring])
        # silhouette keyline: a continuous bright contour, a dark moat outside
        sil = cov & _dil(~cov)
        img[sil] = np.maximum(img[sil], 0.40 + 0.35 * lk[sil])
        moat = _dil(cov) & ~cov
        # scan bar: bleach the bone under (and just behind) the lamp
        bar = f.bar
        if bar is not None and bar.active and bar.strength > 0:
            u = self.u[x0:x1]
            core, halo = bar.profiles(u)
            trail = np.where(u < bar.x, np.exp(-(bar.x - u) / 0.035), 0.0) * bar.strength
            bl = np.clip(core * 1.2 + trail * 0.9, 0.0, 1.0).astype(F32)
            flat = self.flat[idx][o]
            img = img + bl[None, :] * (flat - img)
            self.track_bar(t, bar, x0 / w, x1 / w)
        img[~cov] = 0.0
        sub = f.lum[y0:y1, x0:x1]
        sub[cov] = img[cov]
        sub[moat] = 0.0
        self.depth_box = (x0, y0, dep)
        self.pose_R, self.pose_T = R, T
        self.pinpoints(f, t, I)

    def track_bar(self, t, bar, ua, ub):
        speed = 1.24 / 2.4
        if ua <= bar.x:
            t_on = t - (bar.x - ua) / speed
            if t_on > self.kindle_off + 0.5 or self.kindle_on < -1e8:
                self.kindle_on = t_on
            self.kindle_off = t - max(bar.x - ub, 0.0) / speed if bar.x > ub else t

    def pinpoints(self, f, t, I):
        """Two points of light deep in the orbits, kindled by the lamp."""
        k = _ss(self.kindle_on, self.kindle_on + 0.25, t) * math.exp(-max(t - self.kindle_off - 0.6, 0.0) / 2.6)
        if k < 0.02:
            return
        x0, y0, dep = self.depth_box
        R, T = self.pose_R, self.pose_T
        fl = 0.85 + 0.15 * (_n1(t * 3.1, 31) + 0.5)
        for side in (-1.0, 1.0):
            # deepest visible point along the orbit's axis (parallax hides
            # the deepest one behind the medial wall when the skull turns)
            for ox, oy, oz in ((0.245, 0.16, 0.58), (0.275, 0.163, 0.66), (0.30, 0.165, 0.74)):
                q = np.array([side * ox, oy, oz]) @ R.T + T
                x, y, z = self.proj(q)
                xi, yi = int(x) - x0, int(y) - y0
                if 0 <= yi < dep.shape[0] and 0 <= xi < dep.shape[1] and dep[yi, xi] > z - 0.06:
                    break
            else:
                continue
            r = max(0.03 * self.s, 1.7)
            rs.glow(f.lum, x, y, r, v=2.6 * k * fl)
            rs.glow(f.lum, x, y, 2.6 * r, v=0.35 * k * fl)

    # ---------------------------------------------------------------- candle
    def draw_halo(self, f, fx, fy, sc, I):
        rs.glow(f.lum, fx, fy - 0.08 * sc, 0.12 * sc, v=0.32 * I)
        rs.glow(f.lum, fx, fy - 0.05 * sc, 0.42 * sc, v=0.03 * I)

    def draw_candle(self, f, fx, fy, sc, I):
        w, h = f.w, f.h
        Wc = 0.21 * sc
        top = fy + 0.17 * sc
        bot = min(self.rib_y + self.rib_hb, h - 1.0)
        x0 = max(int(fx - Wc * 1.2), 0)
        x1 = min(int(fx + Wc * 1.2) + 1, w)
        y0 = max(int(top - Wc * 0.35), 0)
        y1 = min(int(bot) + 1, h)
        if x1 <= x0 or y1 <= y0:
            return
        ys = np.arange(y0, y1, dtype=F32)[:, None] + 0.5
        xs = np.arange(x0, x1, dtype=F32)[None, :] + 0.5
        dy = (ys - top) / Wc                     # stick widths below the rim
        hl = np.full(dy.shape, 0.5, F32)
        hr = np.full(dy.shape, 0.5, F32)
        for side, yc, ln, a in self.drips:
            bump = a * np.exp(-((dy - yc) / ln) ** 2) * (dy > 0)
            if side < 0:
                hl = hl + bump
            else:
                hr = hr + bump
        rel = (xs - fx) / Wc
        inside = (rel > -hl) & (rel < hr) & (dy > 0)
        # translucent wax: glow from the flame sinking down the stick
        glow = 0.10 + 0.85 * I * np.exp(-dy / 1.1) + 0.12 * I * np.exp(-dy / 5.0)
        across = 1.0 - 0.35 * (rel / 0.5) ** 2
        val = glow * across
        for rx, ln in self.runs:
            val = val + 0.25 * I * np.exp(-((rel - rx) / 0.06) ** 2) * np.exp(-dy / ln) * (dy > 0.1)
        edge = inside & ~((rel - 1.0 / Wc > -hl) & (rel + 1.0 / Wc < hr))
        val = np.where(edge, np.maximum(val * 1.6, 0.32 * I * np.exp(-dy / 4.0) + 0.10), val)
        # the melt pool / crater at the top
        ex = rel / 0.5
        ey = (ys - top) / (Wc * 0.17)
        rr = ex * ex + ey * ey
        pool = rr < 1.0
        val = np.where(pool, 0.62 * I, val)
        rim = (rr >= 1.0) & (rr < 1.9) & (ey < 0.3)
        val = np.where(rim, 0.55 * I, val)
        m = inside | pool | rim
        sub = f.lum[y0:y1, x0:x1]
        sub[m] = val[m] + 0.25 * sub[m]

    def draw_flame(self, f, fx, fy, sc, I, lean, stretch):
        w, h = f.w, f.h
        H = 0.38 * sc * stretch
        Wf = 0.085 * sc
        base = fy + 0.11 * sc
        x0 = max(int(fx - Wf * 2.5 - abs(lean) * H * 0.3), 0)
        x1 = min(int(fx + Wf * 2.5 + abs(lean) * H * 0.3) + 1, w)
        y0 = max(int(base - H - 2), 0)
        y1 = min(int(base + 2) + 1, h)
        if x1 <= x0 or y1 <= y0:
            return
        ys = np.arange(y0, y1, dtype=F32)[:, None] + 0.5
        xs = np.arange(x0, x1, dtype=F32)[None, :] + 0.5
        v = np.clip((base - ys) / H, 0.0, 1.2)             # 0 at the base, 1 at the tip
        axis = fx + lean * 0.22 * H * v * v
        prof = Wf * 1.9 * np.sqrt(np.clip(v, 0.0, 1.0) + 0.02) * np.clip(1.0 - v, 0.0, 1.0) ** 0.85
        dx = np.abs(xs - axis) / np.maximum(prof, 1e-3)
        body = np.clip(1.0 - dx, 0.0, 1.0)
        core = np.clip(1.0 - dx * 1.4, 0.0, 1.0) ** 0.6
        # dark blue zone round the wick
        wick = np.exp(-((xs - fx) / max(Wf * 0.45, 0.6)) ** 2) * np.exp(-((v - 0.07) / 0.14) ** 2)
        val = I * (1.7 * core + 0.6 * body) * (1.0 - 0.75 * wick)
        sub = f.lum[y0:y1, x0:x1]
        np.maximum(sub, val.astype(F32), out=sub)

    # ------------------------------------------------------------------ moth
    def moth_pos(self, t):
        th = TAU * 0.37 * t + 0.9 * math.sin(TAU * 0.11 * t) + 0.4 * math.sin(TAU * 0.83 * t)
        r = 0.40 + 0.14 * math.sin(TAU * 0.19 * t + 1.0) + 0.05 * math.sin(TAU * 1.1 * t)
        y = 0.30 + 0.13 * math.sin(TAU * 0.27 * t) + 0.05 * math.sin(TAU * 1.7 * t + 2.0)
        return self.FLAME + np.array([r * math.cos(th), y, 0.75 * r * math.sin(th)])

    def draw_moth(self, f, t, M, F, I):
        x, y, z = self.proj(M)
        sm = self.fpx / z
        M2 = self.moth_pos(t + 0.05)
        x2, y2, _ = self.proj(M2)
        hd = math.atan2(y2 - y, x2 - x)
        flap = abs(math.cos(TAU * 6.5 * t))
        span = 0.20 * sm * (0.30 + 0.70 * flap)
        ln = 0.12 * sm
        c, s = math.cos(hd), math.sin(hd)
        fwd = np.array([c, s])
        sd = np.array([-s, c])
        ctr = np.array([x, y])
        head = ctr + fwd * ln * 0.55
        tail = ctr - fwd * ln * 0.6
        polys = []
        for sg in (-1.0, 1.0):
            tipw = ctr + sd * sg * span - fwd * ln * 0.15
            back = ctr + sd * sg * span * 0.55 - fwd * ln * 0.75
            polys.append(np.array([head, tipw, back, tail]))
        d = float(np.linalg.norm(M - F))
        behind = (F[2] - M[2]) / max(d, 1e-3)
        lit = I * 0.95 / (1.0 + 6.0 * d * d)
        val = lit * (0.35 + 0.65 * max(behind, 0.0)) if behind > -0.2 else 0.015
        for poly in polys:
            mask = rs.poly_mask(f.h, f.w, poly)
            f.lum[mask] = val
        rs.lines(f.lum, tail[0], tail[1], head[0], head[1], v=max(val * 1.2, 0.05), mode="max")

    # ----------------------------------------------------------------- smoke
    def draw_smoke(self, f, sc):
        n = self.sm_pos.shape[0]
        if self.sm_k < 1:
            return
        order = (np.arange(self.sm_k - n + 1, self.sm_k + 1)) % n
        P = self.sm_pos[order]
        A = self.sm_age[order]
        ok = A < 4.6
        P3 = np.concatenate([P, np.full((n, 1), self.FLAME[2], F32)], 1)
        x, y, _ = self.proj(P3)
        seg_ok = ok[:-1] & ok[1:]
        dx = x[1:] - x[:-1]
        dy = y[1:] - y[:-1]
        L = np.sqrt(dx * dx + dy * dy)
        seg_ok &= L < 0.09 * sc
        a = A[:-1]
        v = 0.45 * _ss_arr(0.05, 0.3, a) * (1.0 - _ss_arr(0.9, 2.5, a)) / np.maximum(L / (0.012 * sc), 1.0) ** 0.5
        i = np.flatnonzero(seg_ok & (v > 0.01))
        if i.size:
            rs.lines(f.lum, x[:-1][i], y[:-1][i], x[1:][i], y[1:][i], v=v[i].astype(F32), mode="add")

    # -------------------------------------------------------------- banderole
    def draw_ribbon(self, f, t, p, fx, I):
        """Banderole: a straight panel aligned to the cell grid (crisp '_'
        and '-' edges, the text on one row), its ends folding under into
        swallow-tailed tails that flutter a little."""
        w, h, sy = f.w, f.h, f.sy
        xa, xb = self.rib_xa, self.rib_xb
        r = self.rib_row
        ytop = r * sy - 0.5                 # last pixel row of the cell above -> '_'
        ybot = (r + 1) * sy + 2.5           # middle of the cell below -> '-'
        yc = 0.5 * (ytop + ybot)
        hb = ybot - ytop
        lum = f.lum

        def light(x):
            return (0.55 + 0.45 * np.exp(-((x - fx) / (0.45 * w)) ** 2)) * (0.8 + 0.2 * I)

        for side in (-1, 1):
            xe = xa if side < 0 else xb
            out = xe + side * hb * 2.4
            inn = xe - side * hb * 0.6
            flap = 0.9 * math.sin(TAU * 0.21 * t + 1.7 * side)
            yt = yc + hb * 0.62
            top, btm = yt - hb * 0.5, yt + hb * 0.5
            lv = float(light(xe))
            poly = [(inn, top), (out, top + flap), (out - side * hb * 0.75, yt + flap), (out, btm + flap), (inn, btm)]
            lum[rs.poly_mask(h, w, poly)] = 0.10 * lv
            rs.polyline(lum, np.array(poly, F32), v=1.0 * lv, closed=True)
            fold = [(xe, ybot), (xe, btm), (xe - side * hb * 0.6, btm)]
            lum[rs.poly_mask(h, w, fold)] = 0.015
            rs.lines(lum, xe, ybot, xe - side * hb * 0.6, btm, v=0.7 * lv)
        x0, x1 = int(xa), int(xb) + 1
        lv = light(np.arange(x0, x1, dtype=F32) + 0.5).astype(F32)
        lum[int(ytop) + 1:int(ybot), x0:x1] = 0.04 * lv[None, :]
        lum[int(ytop), x0:x1] = 0.95 * lv
        lum[int(ybot), x0:x1] = 0.8 * lv
        for xe in (xa, xb):
            rs.lines(lum, xe, ytop, xe, ybot, v=0.8 * float(light(xe)))
        self.crawl(f, t, p, fx, I)

    def crawl(self, f, t, p, fx, I):
        sx, sy = f.sx, f.sy
        c0 = int(math.ceil(self.rib_xa / sx)) + 2
        c1 = int(self.rib_xb / sx) - 2
        if c1 - c0 < 8:
            return
        L = len(CRAWL)
        # rest with MEMENTO MORI centred, then crawl one full cycle per loop
        hold = 5.0
        prog = 0.0 if p < hold else (p - hold) / (LOOP - hold)
        mid = (c0 + c1) * 0.5
        start = mid - _TITLE_LEN * 0.5 - L * prog          # column of CRAWL[0]
        cols = np.arange(c0, c1 + 1)
        xs = (cols + 0.5) * sx
        r = self.rib_row
        w = f.w
        for c, x in zip(cols, xs):
            k = int(math.floor(c - start)) % L
            ch = CRAWL[k]
            if ch == " ":
                continue
            fade = min(1.0, (c - c0 + 1) / 4.0, (c1 - c + 1) / 4.0)
            lv = 0.62 + 0.38 * math.exp(-((x - fx) / (0.45 * w)) ** 2)
            f.text(int(c), int(r), ch, ink=float(min(1.0, lv * fade * (0.85 + 0.15 * I))))


# stream function psi = sum a sin(kx x + ky y + w t + phase); v = (dpsi/dy, -dpsi/dx)
_WAVES = np.array([(3.1, 2.3, 0.9, 0.0, 1.0), (-2.2, 3.7, -1.3, 1.7, 0.8), (4.3, -2.9, 1.7, 4.1, 0.55),
                   (-5.9, -4.4, 2.3, 2.6, 0.35)], dtype=F32)


def _curl(x, y, t):
    """Divergence-free swirl field (analytic 'curl noise', ~|v| <= 3)."""
    vx = np.zeros_like(x)
    vy = np.zeros_like(x)
    for kx, ky, om, ph, a in _WAVES:
        c = np.cos(kx * x + ky * y + om * t + ph) * a
        vx += c * ky
        vy -= c * kx
    return vx * F32(0.45), vy * F32(0.45)


def _dil(a):
    """3x3 max filter (separable, in place on two copies; bool or numeric)."""
    o = a.copy()
    np.maximum(o[1:], a[:-1], out=o[1:])
    np.maximum(o[:-1], a[1:], out=o[:-1])
    q = o.copy()
    np.maximum(q[:, 1:], o[:, :-1], out=q[:, 1:])
    np.maximum(q[:, :-1], o[:, 1:], out=q[:, :-1])
    return q


def _ss_arr(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)
