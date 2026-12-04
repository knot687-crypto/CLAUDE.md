"""PLATE I -- OCULUS.  Anatomia oculi humani: an excised left eye as a living specimen.

Storyboard (40 s loop; the plate develops out of black only on the first pass)
------------------------------------------------------------------------------
 0   -  4  Development.  Out of the black first the lancet-window catchlight,
           then the wet highlights, then the sclera's lit flank -- like a print
           coming up in the developer tray.  The eye faces us, pupil wide.
 4   -  8  It *stares*: saccades between fixations, micro-drift, hippus.
           Callouts: CORNEA, IRIS, PUPILLA, SCLERA.     FIG. 1  ... A FRONTE
 8   - 13  Turntable: the globe turns its cornea away; the optic nerve stump
           and the four recti (spiral of Tillaux) swing into view.
                                                         FIG. 2  ... A LATERE
13   - 18  Posterior view: the cut nerve end (fascicles, central artery and
           vein, dural sheath) ringed by the four muscle stumps -- a vault boss.
                                                         FIG. 3  ... A TERGO
18   - 21.6 the turn completes to a three-quarter view from above-nasal ...
21.6 - 24.6 ... and a knife sweeps round the optical axis: the supero-nasal
           quadrant falls away.  The horizontal face keeps the nerve leaving
           15 deg nasally; the sweeping face is a vertical meridian.
24.6 - 30  Held open, drifting: cornea, anterior chamber, iris, lens lamellae,
           zonule, ciliary body, retina / choroid / sclera, vitreous with
           Cloquet's canal, fovea on the axis, optic disc + lamina cribrosa,
           nerve with its central vessels.             FIG. 4  SECTIO BULBI
30   - 33  the quadrant closes; 33 - 36 the eye returns to face us; stare.

The whole loop is exactly one revolution of the turntable (0 -> -360 deg).

Scan bar (the copier's light)
    The retina sees the lamp at once: the still-wide pupil *glows* (fundus
    reflex, as in flash photography).  ~0.2 s later the sphincter answers
    (two cascaded lags: latency, then a ~90 ms attack), the pupil snaps from
    ~0.21 to ~0.09 globe radii, the glow dies with it, and it re-dilates over
    ~3 s.  While staring, the eye glances at the lamp as it appears and
    follows it across the page (pursuit); the iris flares under it.

Technique
---------
* Per-pixel *analytic* ray tracing in object space (no marching): globe
  sphere, corneal cap sphere, optic-nerve cylinder (off-axis, tilted) with
  its cut cap, and the two half-planes of the cutaway wedge.  The nearest
  valid candidate wins; the removed wedge is the intersection of two
  half-spaces, so validity is a pair of dot products.
* Cornea: Fresnel blend of (a) refraction (n = 1.376) onto a shallow conical
  iris -- texture in polar coordinates stretched by the live pupil (radial
  trabeculae, zig-zag collarette, crypts of Fuchs, contraction furrows,
  beaded pupillary ruff, dark limbal ring), lit by the corneal caustic on
  the side away from the lamp -- and (b) reflection of an environment
  holding a two-light lancet window with transom and oculus (the gothic
  catchlight) and a faint candle.  The iris is deliberately pale and
  luminous -- a rose window rhyme -- so it outshines the hatched sclera.
* Tone is set for the glyph mapper: the lit sclera sits in the hatch
  mid-range (x X #), only speculars and the window reach '@', the rim light
  draws the shadow-side limb.
* Cut faces sample a baked rotationally-symmetric meridional section
  (``_oculus_anatomy.build_profile``).  The iris band (depends on the pupil)
  and the optic nerve / disc / lamina cribrosa (off-axis) are evaluated
  analytically on top; a one-pixel bright cut edge outlines the section and
  the gel is *section-lined* (sparse diagonal hatch, opposite diagonals on
  the two faces) so the cut reads as a surface, not a hole.
* Sclera: equirectangular albedo with conjunctival vessels, anterior
  ciliary arteries off the tendons, long posterior ciliaries, vortex veins.
* Recti: point clouds (dome bands following the great circle to the tangent
  point, then elliptic bellies toward the annulus of Zinn) z-splatted
  against the analytic depth buffer and clipped by the wedge.
* Callouts: anchors are tested for facing + occlusion against the final
  depth buffer, faded by visibility, and stacked per margin by isotonic
  regression (pool-adjacent-violators): each label sits as close to its
  anchor's row as the spacing allows, so leaders stay short and labels
  glide instead of jumping.  Count capped by terminal height.
* Assets (section profile, sclera and iris maps, nerve cap, muscle clouds)
  are baked once per seed at class level (~0.3 s); muscles per pixel scale.
* The specimen is drawn in right-eye object space and mirrored to a left
  eye, so the upper-left key light falls into the opened quadrant.
"""
from __future__ import annotations

import bisect
import math

import numpy as np

from ..engine import mathx as mx
from ..engine import noise as nz
from ..engine import raster as rs
from ..engine.scene import Scene
from . import _oculus_anatomy as A

F32 = np.float32
D_CAM = 9.0
N_COR = 1.376
LOOP = 40.0
MIRROR = np.diag([-1.0, 1.0, 1.0]).astype(F32)       # right-eye object space -> left eye
PIVOT = np.array([0.10, 0.0, -0.30], F32)            # object point kept on the turntable axis
BASE_C = np.array([0.0, 0.16, 0.0], F32)             # world position of the pivot

M_SCL, M_COR, M_NRV, M_CAP, M_FA, M_FB = 1, 2, 3, 4, 5, 6

L_KEY = mx.normalize(np.array([-0.55, 0.62, 0.56], F32)).astype(F32)   # window: upper left, front
L_RIM = mx.normalize(np.array([0.78, 0.24, -0.58], F32)).astype(F32)   # candle: behind, right

# (time, turntable yaw deg, tilt deg, wedge deg, zoom)
KEYS = [
    (0.0, 0.0, 0.0, 0.0, 1.32),
    (8.0, 0.0, 0.0, 0.0, 1.32),
    (12.0, -86.0, 5.0, 0.0, 1.08),
    (13.4, -98.0, 8.0, 0.0, 1.06),
    (16.4, -170.0, 14.0, 0.0, 1.12),
    (17.6, -188.0, 16.0, 0.0, 1.14),
    (21.6, -316.0, 36.0, 0.0, 1.30),
    (24.6, -320.0, 44.0, 90.0, 1.45),
    (30.0, -332.0, 50.0, 90.0, 1.48),
    (32.8, -338.0, 34.0, 0.0, 1.40),
    (36.2, -360.0, 0.0, 0.0, 1.32),
    (40.0, -360.0, 0.0, 0.0, 1.32),
]


def _pchip_slopes(ts, vs):
    """Fritsch-Carlson monotone slopes (zero at the ends: the loop rests there)."""
    n = len(ts)
    h = [ts[i + 1] - ts[i] for i in range(n - 1)]
    d = [(vs[i + 1] - vs[i]) / h[i] for i in range(n - 1)]
    m = [0.0] * n
    for i in range(1, n - 1):
        if d[i - 1] * d[i] > 0:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])
    return m


_KT = [k[0] for k in KEYS]
_KCH = [[k[j] for k in KEYS] for j in range(1, 5)]
_KSL = [_pchip_slopes(_KT, ch) for ch in _KCH]


def _keys(t):
    tt = t % LOOP
    i = min(max(bisect.bisect_right(_KT, tt) - 1, 0), len(_KT) - 2)
    h = _KT[i + 1] - _KT[i]
    u = (tt - _KT[i]) / h
    h00, h10 = 2 * u ** 3 - 3 * u * u + 1, u ** 3 - 2 * u * u + u
    h01, h11 = -2 * u ** 3 + 3 * u * u, u ** 3 - u * u
    return [h00 * ch[i] + h10 * h * sl[i] + h01 * ch[i + 1] + h11 * h * sl[i + 1] for ch, sl in zip(_KCH, _KSL)]


def _gaze(t):
    """Saccades: quick jumps between held fixations, plus micro-drift (deg)."""
    seg = 1.55
    k = math.floor(t / seg)

    def target(i):
        if mx.hash01("oc-hold", i) < 0.3:
            i -= 1
        if mx.hash01("oc-home", i) < 0.35:          # back to the viewer
            return 0.0, 0.0
        return (mx.hash01("oc-gy", i) * 2 - 1) * 10.0, (mx.hash01("oc-gp", i) * 2 - 1) * 6.0

    a, b = target(k - 1), target(k)
    u = (t - k * seg) / 0.085
    e = 1.0 if u >= 1 else (0.0 if u <= 0 else u * u * (3 - 2 * u))
    dx = (float(nz.value1(t * 0.8, seed=3)) - 0.5) * 1.6
    dy = (float(nz.value1(t * 0.8 + 50.0, seed=4)) - 0.5) * 1.0
    return a[0] + (b[0] - a[0]) * e + dx, a[1] + (b[1] - a[1]) * e + dy


def _stare(t):
    return float(1.0 - mx.envelope(t % LOOP, 7.6, 36.6, 0.9, 1.2))


# --------------------------------------------------------------- catchlight
def _lancet(a, b):
    """Two-light lancet window with an oculus in gnomonic coords (a right, b up).
    Returns (glass, glow)."""
    ww, spring, sill = 0.36, 0.14, -0.74
    aa = np.abs(a)
    outer = (aa < ww) & (b > sill) & ((b < spring) | (np.hypot(aa + ww, b - spring) < 2 * ww))
    mul = 0.024
    ac, hs, sl = 0.5 * (mul + ww), 0.5 * (ww - mul), spring - 0.02
    a2 = np.abs(aa - ac)
    light = (aa > mul) & (aa < ww) & (b > sill) & ((b < sl) | (np.hypot(a2 + hs, b - sl) < 2 * hs))
    oc = np.hypot(a, b - (sl + 0.40)) < 0.09
    glass = (light | oc) & outer
    glass &= ~((np.abs(b + 0.26) < 0.022) & (aa < ww))      # transom
    dd = np.maximum(aa - ww, 0.0) ** 2 + np.maximum(sill - b, 0.0) ** 2 + np.maximum(b - spring - 0.5, 0.0) ** 2
    glow = np.exp(-dd / 0.03) * (1.0 - glass)
    return glass.astype(F32), glow.astype(F32)


def _stack(anchor_rows, gap, top, bot):
    """Label rows as close as possible to their anchors (least squares) while
    keeping ``gap`` rows apart: isotonic regression by pool-adjacent-violators."""
    blocks = []
    for i, a in enumerate(anchor_rows):
        blocks.append([a - i * gap, 1])
        while len(blocks) > 1 and blocks[-2][0] * blocks[-1][1] > blocks[-1][0] * blocks[-2][1]:
            s2, c2 = blocks.pop()
            blocks[-1][0] += s2
            blocks[-1][1] += c2
    fit = []
    for s_, c_ in blocks:
        fit += [s_ / c_] * c_
    r = [fit[i] + i * gap for i in range(len(fit))]
    if r and r[-1] > bot:
        r = [x - (r[-1] - bot) for x in r]
    if r and r[0] < top:
        r = [x + (top - r[0]) for x in r]
    return [int(math.floor(x + 0.5)) for x in r]


class Plate(Scene):
    NAME = "oculus"
    PLATE = "I"
    TITLE = "OCULUS"
    SUBTITLE = "anatomia oculi humani"
    DURATION = 40.0
    SX, SY = 2, 4
    HYSTERESIS = 0.05
    XEROX = {"grain": 0.035, "vignette": 0.22, "dust": 32, "specks": 0.003}

    _assets = {}

    def __init__(self, seed=0):
        super().__init__(seed)
        self.reset()

    # ------------------------------------------------------------------ setup
    def _load(self):
        a = Plate._assets.get(self.seed)
        if a is None:
            a = dict(profile=A.build_profile(self.seed), sclera=A.build_sclera(self.seed),
                     iris=A.build_iris(self.seed), cap=A.build_nerve_cap(seed=self.seed), muscles={})
            Plate._assets[self.seed] = a
        return a

    def setup(self, f):
        self.assets = self._load()
        w, h, asp = f.w, f.h, f.aspect
        self.r_px = r_px = max(min(0.25 * h, 0.155 * w * asp), 6.0)
        fpx = r_px * math.sqrt(D_CAM * D_CAM - 1.0)
        fov = math.degrees(2 * math.atan(0.5 * h / fpx))
        self.cam = mx.Camera(eye=(0.0, 0.0, D_CAM), target=(0.0, 0.0, 0.0), fov=fov)
        self.fpx = self.cam.focal(h)
        _, dirs = self.cam.rays(w, h, asp)
        self.dirs = dirs.astype(F32)
        self.cosf = (dirs @ self.cam.forward).astype(F32)
        self.zbuf = np.full((h, w), np.inf, F32)
        spacing = round(1.1 / r_px, 4)
        mus = self.assets["muscles"].get(spacing)
        if mus is None:
            mus = A.build_muscles(spacing, self.seed)
            self.assets["muscles"] = {spacing: mus}
        self.mus = mus

    def reset(self):
        self.constrict = 0.0
        self._stim = 0.0
        self._lat = 0.0
        self._pursuit = 0.0
        self._pursuit_tgt = 0.0

    def update(self, t, dt):
        # the retina sees the lamp at once; the sphincter answers ~0.2 s later
        self._lat += (self._stim - self._lat) * (1.0 - math.exp(-dt / 0.10))
        tgt = min(self._lat * 1.4, 1.0)
        tau = 0.09 if tgt > self.constrict else 2.8
        self.constrict += (tgt - self.constrict) * (1.0 - math.exp(-dt / tau))
        self._pursuit += (self._pursuit_tgt - self._pursuit) * (1.0 - math.exp(-dt / 0.14))

    # ------------------------------------------------------------- the trace
    @staticmethod
    def _wedge(alpha):
        """Removed region W = {phi in [0, alpha]} (object space, phi from +x nasal
        toward +y superior) as two inward half-space normals + face directions."""
        al = math.radians(alpha)
        n0 = np.array([0.0, 1.0, 0.0], F32)
        n1 = np.array([math.sin(al), -math.cos(al), 0.0], F32)
        u0 = np.array([1.0, 0.0, 0.0], F32)
        u1 = np.array([math.cos(al), math.sin(al), 0.0], F32)
        return n0, n1, u0, u1

    def _trace(self, o, d, alpha):
        N = d.shape[0]
        tb = np.full(N, np.inf, F32)
        mat = np.zeros(N, np.int8)
        ox, oy, oz = (float(v) for v in o)
        dx, dy, dz = d[:, 0], d[:, 1], d[:, 2]
        wedge = alpha > 0.25
        if wedge:
            n0, n1, u0, u1 = self._wedge(alpha)

            def outside_w(px, py):
                return ((px * n0[0] + py * n0[1]) < 0) | ((px * n1[0] + py * n1[1]) < 0)
        else:
            def outside_w(px, py):
                return True

        def take(t, valid, m):
            better = valid & (t < tb)
            tb[better] = t[better]
            mat[better] = m

        with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
            # globe (sclera)
            b = dx * ox + dy * oy + dz * oz
            disc = b * b - (ox * ox + oy * oy + oz * oz - 1.0)
            t = -b - np.sqrt(np.maximum(disc, 0.0))
            px, py, pz = ox + t * dx, oy + t * dy, oz + t * dz
            take(t, (disc > 0) & (pz <= A.Z_LIM) & outside_w(px, py), M_SCL)
            # corneal cap
            ozc = oz - A.ZC
            b = dx * ox + dy * oy + dz * ozc
            disc = b * b - (ox * ox + oy * oy + ozc * ozc - A.RC * A.RC)
            t = -b - np.sqrt(np.maximum(disc, 0.0))
            px, py, pz = ox + t * dx, oy + t * dy, oz + t * dz
            take(t, (disc > 0) & (pz > A.Z_LIM) & outside_w(px, py), M_COR)
            # optic nerve: cylinder about NE + s*NA
            na = A.NA
            wx, wy, wz = ox - A.NE[0], oy - A.NE[1], oz - A.NE[2]
            wa = wx * na[0] + wy * na[1] + wz * na[2]
            da = dx * na[0] + dy * na[1] + dz * na[2]
            qx, qy, qz = dx - da * na[0], dy - da * na[1], dz - da * na[2]
            rx, ry, rz = wx - wa * na[0], wy - wa * na[1], wz - wa * na[2]
            aa = qx * qx + qy * qy + qz * qz
            bb = qx * rx + qy * ry + qz * rz
            cc = rx * rx + ry * ry + rz * rz - A.RN * A.RN
            disc = bb * bb - aa * cc
            t = (-bb - np.sqrt(np.maximum(disc, 0.0))) / np.maximum(aa, 1e-9)
            px, py, pz = ox + t * dx, oy + t * dy, oz + t * dz
            ta = wa + t * da
            take(t, (disc > 0) & (ta > -0.12) & (ta < A.L_N) & (px * px + py * py + pz * pz >= 1.0)
                 & outside_w(px, py), M_NRV)
            # nerve cut end
            t = (A.L_N - wa) / np.where(np.abs(da) > 1e-6, da, 1e-6)
            px, py, pz = ox + t * dx, oy + t * dy, oz + t * dz
            ex, ey, ez = px - A.N_END[0], py - A.N_END[1], pz - A.N_END[2]
            take(t, (da < 0) & (ex * ex + ey * ey + ez * ez <= A.RN * A.RN) & outside_w(px, py), M_CAP)
            # the cut faces
            if wedge:
                for nk, uk, m in ((n0, u0, M_FA), (n1, u1, M_FB)):
                    den = dx * nk[0] + dy * nk[1]
                    t = -(ox * nk[0] + oy * nk[1]) / np.where(np.abs(den) > 1e-7, den, 1e-7)
                    px, py, pz = ox + t * dx, oy + t * dy, oz + t * dz
                    s = px * uk[0] + py * uk[1]
                    r2 = px * px + py * py + pz * pz
                    inside = (r2 <= 1.0) | ((pz > A.Z_LIM) & (r2 - 2 * A.ZC * pz + A.ZC * A.ZC <= A.RC * A.RC))
                    ex, ey, ez = px - A.NE[0], py - A.NE[1], pz - A.NE[2]
                    ta = ex * na[0] + ey * na[1] + ez * na[2]
                    q2 = ex * ex + ey * ey + ez * ez - ta * ta
                    inside |= (ta > A.T_N0) & (ta <= A.L_N) & (q2 <= A.RN * A.RN)
                    take(t, (t > 0) & (s >= 0) & inside & (np.abs(den) > 1e-7), m)
        return tb, mat

    # -------------------------------------------------------------- shading
    def _shade(self, o, d, tb, mat, st):
        out = np.zeros(tb.size, F32)
        p = o[None, :] + d * tb[:, None]
        Lk, Lr = st["Lk"], st["Lr"]

        def lit(n, dd, spec_k, spec_a, rim_a):
            ndl = n @ Lk
            ndv = np.clip(-(n * dd).sum(1), 0.0, 1.0)
            hv = Lk[None, :] - dd
            hv /= np.linalg.norm(hv, axis=1, keepdims=True)
            ndh = np.clip((n * hv).sum(1), 0.0, 1.0)
            rim = rim_a * (1.0 - ndv) ** 2 * np.clip(n @ Lr + 0.25, 0.0, 1.0)
            return np.clip(ndl, 0.0, 1.0), spec_a * ndh ** spec_k, rim

        # ---------------------------------------------------------- sclera
        m = mat == M_SCL
        if m.any():
            pp, dd = p[m], d[m]
            th = np.arccos(np.clip(pp[:, 2], -1.0, 1.0))
            ph = np.arctan2(pp[:, 1], pp[:, 0])
            S = self.assets["sclera"]
            ti = np.minimum((th * (A.SCL_NT / math.pi)).astype(np.int32), A.SCL_NT - 1)
            pj = ((ph * (A.SCL_NP / (2 * math.pi))).astype(np.int32)) % A.SCL_NP
            alb = S[ti, pj]
            diff, spec, rim = lit(pp, dd, 80.0, 0.5, 0.85)
            out[m] = alb * (0.035 + 0.66 * diff) + spec + rim
        # ---------------------------------------------------------- cornea
        m = mat == M_COR
        if m.any():
            out[m] = self._cornea(p[m], d[m], st)
        # ----------------------------------------------------------- nerve
        m = mat == M_NRV
        if m.any():
            pp, dd = p[m], d[m]
            rel = pp - A.NE
            ta = rel @ A.NA
            rv = rel - ta[:, None] * A.NA
            n = rv / A.RN
            psi = np.arctan2(rv @ A.NB1, rv @ A.NB2)
            stri = 0.5 + 0.5 * np.sin(psi * 18.0 + 1.4 * np.sin(ta * 6.0))
            vess = np.abs(np.sin(psi * 2.0 + 0.9 * np.sin(ta * 5.0 + 1.0))) < 0.07
            alb = (0.60 + 0.20 * stri) * np.where(vess, 0.45, 1.0)
            diff, spec, rim = lit(n, dd, 22.0, 0.25, 0.5)
            out[m] = alb * (0.05 + 0.92 * diff) + spec + rim
        # ------------------------------------------------------ nerve cap
        m = mat == M_CAP
        if m.any():
            rel = p[m] - A.N_END
            C = self.assets["cap"]
            nc = C.shape[0]
            ix = np.clip(((rel @ A.NB2) / A.RN * 0.5 + 0.5) * nc, 0, nc - 1).astype(np.int32)
            iy = np.clip(((rel @ A.NB1) / A.RN * 0.5 + 0.5) * nc, 0, nc - 1).astype(np.int32)
            lam = max(float(A.NA @ Lk), 0.0)
            out[m] = C[iy, ix] * (0.55 + 0.55 * lam)
        # ------------------------------------------------------ cut faces
        if st["alpha"] > 0.25:
            n0, n1, u0, u1 = self._wedge(st["alpha"])
            for nk, uk, mid in ((n0, u0, M_FA), (n1, u1, M_FB)):
                m = mat == mid
                if m.any():
                    st["hsign"] = 1.0 if mid == M_FA else -1.0
                    out[m] = self._face(p[m], nk, uk, st)
        return out

    def _cornea(self, pp, dd, st):
        Lk = st["Lk"]
        n = (pp - np.array([0.0, 0.0, A.ZC], F32)) / A.RC
        cos_i = np.clip(-(dd * n).sum(1), 0.0, 1.0)
        eta = 1.0 / N_COR
        k = 1.0 - eta * eta * (1.0 - cos_i * cos_i)
        r = eta * dd + (eta * cos_i - np.sqrt(np.maximum(k, 0.0)))[:, None] * n
        rz = np.where(r[:, 2] < -1e-4, r[:, 2], -1e-4)
        tt = (0.85 - pp[:, 2]) / rz
        for _ in range(2):
            qx = pp[:, 0] + tt * r[:, 0]
            qy = pp[:, 1] + tt * r[:, 1]
            tt = (A.iris_front(np.sqrt(qx * qx + qy * qy)) - pp[:, 2]) / rz
        qx = pp[:, 0] + tt * r[:, 0]
        qy = pp[:, 1] + tt * r[:, 1]
        sq = np.sqrt(qx * qx + qy * qy)
        rp = st["r_pupil"]
        pupil = sq < rp
        iris = (sq >= rp) & (sq <= A.S_ROOT)
        if st["alpha"] > 0.25:
            n0, n1, _, _ = self._wedge(st["alpha"])
            cut = ((qx * n0[0] + qy * n0[1]) >= 0) & ((qx * n1[0] + qy * n1[1]) >= 0)
            iris &= ~cut
            pupil &= ~cut
        I = self.assets["iris"]
        rho = np.clip((sq - rp) / (A.S_ROOT - rp), 0.0, 0.999)
        ang = np.arctan2(qy, qx)
        ri = (rho * A.IRIS_NR).astype(np.int32)
        ai = ((ang * (A.IRIS_NA / (2 * math.pi))).astype(np.int32)) % A.IRIS_NA
        lxy = math.hypot(float(Lk[0]), float(Lk[1])) + 1e-6
        caustic = mx.smoothstep(-0.2, 0.9, -(qx * Lk[0] + qy * Lk[1]) / (A.S_ROOT * lxy))
        lz = max(float(Lk[2]), 0.0)
        bar = st["stim"]
        ilit = 0.78 + 0.60 * lz + 0.60 * caustic * max(lz, 0.25) + 0.4 * bar
        through = np.full(pp.shape[0], 0.07, F32)                     # the angle, seen obliquely
        through = np.where(iris, I[ri, ai] * ilit, through)
        glow = st["glow"] * np.clip(1.0 - (sq / max(rp, 1e-3)) ** 2, 0.0, 1.0) ** 0.5
        through = np.where(pupil, 0.006 + glow, through)
        # reflection: dark room, a lancet window (key) and a candle (rim)
        F = 0.025 + 0.975 * (1.0 - cos_i) ** 5
        R = dd + 2.0 * cos_i[:, None] * n
        W0, Wu, Wr = st["win"]
        c0 = R @ W0
        cz = np.maximum(c0, 1e-3)
        glass, gl = _lancet((R @ Wr) / cz, (R @ Wu) / cz)
        front = c0 > 0.3
        env = 0.5 + (52.0 * glass + 3.0 * gl) * front + 7.0 * np.clip(R @ st["Lr"], 0.0, 1.0) ** 90
        val = through * (1.0 - F) + F * env
        # limbus: the clear cornea melts into grey sclera over ~1 mm
        lim = np.clip((pp[:, 2] - A.Z_LIM) / 0.05, 0.0, 1.0)
        diff = np.clip(n @ Lk, 0.0, 1.0)
        val = val * (0.25 + 0.75 * lim) + (1.0 - lim) * 0.45 * (0.06 + 0.9 * diff)
        ndv = cos_i
        rim = 0.30 * (1.0 - ndv) ** 3 * np.clip(n @ st["Lr"] + 0.25, 0.0, 1.0)
        return val + rim

    def _face(self, pp, nk, uk, st):
        s = pp[:, 0] * uk[0] + pp[:, 1] * uk[1]
        z = pp[:, 2]
        P = self.assets["profile"]
        si = np.clip((s * (1.0 / A.PROF_DS)).astype(np.int32), 0, P.shape[1] - 1)
        zi = np.clip(((z - A.PROF_Z0) * (1.0 / A.PROF_DS)).astype(np.int32), 0, P.shape[0] - 1)
        val = P[zi, si]
        # iris band (live pupil): anterior border layer, stroma, black pigment epithelium
        rp = st["r_pupil"]
        zf = A.iris_front(s)
        ccol = rp + 0.33 * (A.S_ROOT - rp)
        thick = A.IRIS_T * (1.0 + 0.55 * np.exp(-((s - ccol) / 0.035) ** 2))
        ib = (s >= rp) & (s <= A.S_ROOT) & (z <= zf) & (z >= zf - thick)
        q = (zf - z) / np.maximum(thick, 1e-4)
        stroma = 0.34 + 0.12 * (np.sin(s * 220.0) > 0.3)
        ival = np.where(q < 0.22, 0.66, np.where(q > 0.76, 0.04, stroma))
        ival = np.where((s - rp < 0.05) & (q > 0.35) & (q < 0.76), 0.16, ival)       # sphincter pupillae
        val = np.where(ib, ival, val)
        # optic nerve, lamina cribrosa and disc (off-axis, analytic)
        rel = pp - A.NE
        ta = rel @ A.NA
        q2 = np.sqrt(np.maximum((rel * rel).sum(1) - ta * ta, 0.0))
        out_n = (ta >= 0.0) & (ta <= A.L_N) & (q2 <= A.RN)
        in_n = (ta < 0.0) & (ta > A.T_N0 + 0.025) & (q2 <= A.RN_CORE)
        nv = 0.46 + 0.14 * np.sin(q2 * 260.0)                                     # nerve fibre bundles
        nv = np.where(q2 > A.RN - 0.026, 0.88, nv)                                # dura
        nv = np.where((q2 > A.RN_CORE) & (q2 <= A.RN - 0.026), 0.06, nv)          # subarachnoid space
        nv = np.where((q2 > A.RN_CORE - 0.007) & (q2 <= A.RN_CORE), 0.86, nv)     # pia
        nv = np.where(q2 < 0.013, 0.04, np.where(q2 < 0.021, 0.92, nv))           # central vessels
        lam = (ta > -0.07) & (ta < 0.0)
        nv = np.where(lam & (q2 < A.RN_CORE), np.where(np.sin(ta * 420.0) > 0.1, 0.80, 0.30), nv)
        head = ta <= -0.07
        nv = np.where(head, 0.58 + 0.10 * np.sin(q2 * 200.0), nv)
        nv = np.where(head & (q2 < 0.05) & (ta < -0.105), 0.05, nv)               # physiological cup
        val = np.where(out_n | in_n, nv, val)
        # section lining: sparse diagonal hatch on the cut gel / aqueous
        rho = np.sqrt((pp * pp).sum(1))
        gel = (rho < A.R_RET_IN - 0.012) & (val < 0.30) & ~ib & ~(out_n | in_n)
        hq = (s + st["hsign"] * z) * st["hatch_f"]
        val = np.where(gel & ((hq - np.floor(hq)) < 0.34), val + 0.20, val)
        # bright cut edge along the specimen's outline
        dcor = np.sqrt(s * s + (z - A.ZC) ** 2)
        dout = np.where(z > A.Z_LIM, A.RC - dcor, 1.0 - rho)
        dout = np.where(out_n | ((ta > -0.03) & (q2 < A.RN)), np.minimum(A.RN - q2, A.L_N - ta), dout)
        val = np.where(dout < st["edge"], 1.05, val)
        lamb = max(float(nk @ st["Lk"]), 0.0)
        return val * (0.80 + 0.30 * lamb)

    # ---------------------------------------------------------------- frame
    def render(self, f, t):
        w, h, asp = f.w, f.h, f.aspect
        cam = self.cam
        tt = t % LOOP
        yaw, tilt, alpha, zoom = _keys(t)
        alpha = max(alpha, 0.0)
        sw = _stare(t)
        gy, gp = _gaze(t)
        gy = (gy + self._pursuit) * sw
        gp = gp * sw
        roll = 1.2 * math.sin(t * 0.37)
        Rt = mx.rot_x(math.radians(tilt)) @ mx.rot_y(math.radians(yaw))
        R = Rt @ mx.rot_y(math.radians(gy)) @ mx.rot_x(math.radians(-gp)) @ mx.rot_z(math.radians(roll))
        M = (R @ MIRROR).astype(F32)
        k = float(zoom)
        bob = np.array([0.0, 0.025 * math.sin(t * 2 * math.pi / 7.0), 0.0], F32)
        c = (BASE_C + bob - k * (Rt @ MIRROR @ PIVOT)).astype(F32)
        first = t < LOOP
        dev = float(mx.smoothstep(0.2, 4.2, t)) if first else 1.0

        # ----------------------------------------------- pupil + bar reaction
        pc = cam.project(np.stack([c, c + k * (M @ np.array([0, 0, A.APEX], F32))]), w, h, asp)
        cx, cy = float(pc[0][0]), float(pc[1][0])
        u_eye, u_pup = cx / w, float(pc[0][1]) / w
        bar = f.bar
        stim = 0.0
        if bar is not None and bar.active:
            rr = self.r_px * k / (asp * w)
            stim = 0.6 * float(np.max(bar.light_at(np.linspace(u_eye - rr, u_eye + rr, 7)))) + 0.7 * float(
                bar.light_at(u_pup))
            self._pursuit_tgt = float(np.clip((bar.x - u_eye) * 95.0, -24.0, 24.0))
        else:
            self._pursuit_tgt = 0.0
        stim = min(stim, 1.2)
        self._stim = stim
        con = self.constrict
        hippus = 0.008 * math.sin(t * 2.1) + 0.007 * (float(nz.value1(t * 0.9, seed=8)) - 0.5)
        r_pupil = A.PUPIL_DARK + (A.PUPIL_BRIGHT - A.PUPIL_DARK) * con + hippus
        glow = 1.5 * min(stim, 1.0) * (1.0 - con) ** 2

        # ------------------------------------- candidate pixels (globe + nerve)
        lum = f.lum
        zb = self.zbuf
        ext = (float(w), 0.0)                                             # drawn x extent (px)
        zb.fill(np.inf)
        fpx = self.fpx
        dist = float(np.linalg.norm(cam.eye - c))
        sin_ax = math.sqrt(max(1.0 - float(M[2, 2]) ** 2, 0.0))       # optical axis vs. view
        r_sil = max(1.0, A.ZC * sin_ax + A.RC) + 0.02
        rg = fpx * k * r_sil / math.sqrt(max(dist * dist - (r_sil * k) ** 2, 1.0)) + 2.0
        ends = np.stack([c + k * (M @ A.NE), c + k * (M @ A.N_END)])
        ex_, ey_, ez_, _ = cam.project(ends, w, h, asp)
        rn = fpx * k * (A.RN + 0.02) / max(float(ez_.min()) - 0.3, 1.0) + 2.0
        x0 = int(max(0, min(cx - rg / asp, float(ex_.min()) - rn / asp)))
        x1 = int(min(w, max(cx + rg / asp, float(ex_.max()) + rn / asp) + 1))
        y0 = int(max(0, min(cy - rg, float(ey_.min()) - rn)))
        y1 = int(min(h, max(cy + rg, float(ey_.max()) + rn) + 1))
        Lk = (M.T @ L_KEY).astype(F32)
        Lr = (M.T @ L_RIM).astype(F32)
        if x1 > x0 and y1 > y0:
            ys = np.arange(y0, y1, dtype=F32)[:, None] + 0.5
            xs = np.arange(x0, x1, dtype=F32)[None, :] + 0.5
            ddx, ddy = (xs - cx) * asp, ys - cy
            mask = ddx * ddx + ddy * ddy < rg * rg
            sx_, sy_ = float(ex_[1] - ex_[0]), float(ey_[1] - ey_[0])
            L2 = sx_ * sx_ + sy_ * sy_
            if L2 > 1e-6:
                u = np.clip(((xs - ex_[0]) * sx_ + (ys - ey_[0]) * sy_) / L2, 0.0, 1.0)
                qx, qy = (xs - (ex_[0] + u * sx_)) * asp, ys - (ey_[0] + u * sy_)
                mask |= qx * qx + qy * qy < rn * rn
            yy, xx = np.nonzero(mask)
            idx = (yy + y0) * w + (xx + x0)
            o = (M.T @ (cam.eye - c) / k).astype(F32)
            d = self.dirs[idx] @ M
            tb, mat = self._trace(o, d, alpha)
            hit = mat > 0
            if hit.any():
                up = np.array([0.0, 1.0, 0.0], F32)
                wu = mx.normalize(up - L_KEY * float(up @ L_KEY))
                wr = np.cross(wu, L_KEY)
                st = dict(Lk=Lk, Lr=Lr, alpha=alpha, r_pupil=r_pupil, stim=stim, glow=glow,
                          win=(Lk, (M.T @ wu).astype(F32), (M.T @ wr).astype(F32)),
                          edge=1.25 / (self.r_px * k), hatch_f=self.r_px * k / 5.0)
                ih = idx[hit]
                lum.reshape(-1)[ih] = self._shade(o, d[hit], tb[hit], mat[hit], st)
                xh = ih % w
                ext = (min(ext[0], float(xh.min())), max(ext[1], float(xh.max())))
                zb.reshape(-1)[ih] = k * tb[hit] * self.cosf[ih]

        # ---------------------------------------- recti (depth-tested points)
        mus = self.mus
        P = mus["points"]
        o_cam = (M.T @ (cam.eye - c) / k).astype(F32)
        pn = mus.get("pn")
        if pn is None:
            pn = mus["pn"] = (P * mus["normals"]).sum(1)
        sel = (mus["normals"] @ o_cam) > pn
        if alpha > 0.25:
            n0, n1, _, _ = self._wedge(alpha)
            sel &= ((P[:, 0] * n0[0] + P[:, 1] * n0[1]) < 0) | ((P[:, 0] * n1[0] + P[:, 1] * n1[1]) < 0)
        if sel.any():
            Pw_s = k * (P[sel] @ M.T) + c
            Nw_s = mus["normals"][sel] @ M.T
            vd = mx.normalize(cam.eye[None, :] - Pw_s)
            lam = np.clip(Nw_s @ L_KEY, 0.0, 1.0)
            nv = np.clip((Nw_s * vd).sum(1), 0.0, 1.0)
            rim = 0.5 * (1.0 - nv) ** 3 * np.clip(Nw_s @ L_RIM + 0.3, 0.0, 1.0)
            hv = mx.normalize(L_KEY[None, :] + vd)
            spec = np.clip((Nw_s * hv).sum(1), 0.0, 1.0) ** 24 * 0.5 * mus["gloss"][sel]
            val = mus["albedo"][sel] * (0.05 + 0.95 * lam) + rim + spec
            x, y, z, vis = cam.project(Pw_s, w, h, asp)
            rs.zsplat(x[vis], y[vis], z[vis], val[vis], w, h, size=2, zbuf=zb, img=lum)
            if vis.any():
                xv = x[vis]
                ext = (min(ext[0], float(xv.min())), max(ext[1], float(xv.max())))

        # ------------------------------------------- development from black
        if dev < 1.0:
            thr = (1.0 - dev) * 1.15
            np.maximum(lum - thr, 0.0, out=lum)
            lum *= (0.35 + 0.65 * dev) / max(1.0 - min(thr, 0.85), 0.15)
        self._ext = ext
        self._labels(f, t, M, c, k, alpha, dev)

    # -------------------------------------------------------------- labels
    def _labels(self, f, t, M, c, k, alpha, dev):
        fade = float(mx.smoothstep(3.2, 5.2, t)) if t < LOOP else 1.0
        fade *= dev
        if fade < 0.05 or f.rows < 10 or f.cols < 40:
            return
        cam = self.cam
        w, h = f.w, f.h
        zb = self.zbuf
        o_cam = M.T @ (cam.eye - c) / k                       # camera in object space
        open_w = float(mx.smoothstep(45.0, 85.0, alpha))
        ext_w = 1.0 - open_w
        cand = []  # (label, p_obj, n_obj, weight, priority)

        def sph(th, ph):
            th, ph = math.radians(th), math.radians(ph)
            return np.array([math.sin(th) * math.cos(ph), math.sin(th) * math.sin(ph), math.cos(th)], F32)

        cdir = sph(40.0, 140.0)
        cand.append(("CORNEA", np.array([0, 0, A.ZC], F32) + A.RC * cdir, cdir, ext_w, 4))
        idir = sph(26.0, 320.0)
        cand.append(("IRIS", np.array([0, 0, A.ZC], F32) + A.RC * idir, idir, ext_w, 4))
        cand.append(("PUPILLA", np.array([0.0, 0.0, A.APEX], F32), np.array([0, 0, 1], F32), ext_w, 5))
        sd = sph(72.0, 225.0)
        cand.append(("SCLERA", sd, sd, ext_w, 3))
        vd = sph(104.0, 135.0)
        cand.append(("V. VORTICOSA", vd, vd, ext_w * 0.9, 1))
        # nerve: the generatrix facing the camera
        mid = A.NE + 0.55 * A.NA
        v = o_cam - mid
        v = v - float(v @ A.NA) * A.NA
        nn = (v / max(float(np.linalg.norm(v)), 1e-6)).astype(F32)
        cand.append(("NERVUS OPTICUS", (mid + A.RN * nn).astype(F32), nn, ext_w, 4))
        cand.append(("VASA CENTRALIA", A.N_END.copy(), A.NA, ext_w, 2))
        cand.append(("VAGINA DURALIS", (A.N_END + (A.RN - 0.012) * A.NB1).astype(F32), A.NA, ext_w, 1))
        for label, (ap, an) in self.mus["anchors"].items():
            cand.append((label, ap, an, ext_w, 2))
        if open_w > 0.02:
            n0 = np.array([0.0, 1.0, 0.0], F32)
            sec = [("CORNEA", 0.25, A.ZC + math.sqrt((A.RC - 0.022) ** 2 - 0.0625), 6),
                   ("CAMERA ANTERIOR", 0.10, 1.00, 3),
                   ("IRIS", 0.40, float(A.iris_front(0.40)) - 0.014, 5),
                   ("LENS", 0.16, 0.70, 7),
                   ("CORPUS CILIARE", 0.56, 0.69, 4),
                   ("CORPUS VITREUM", 0.42, -0.22, 6),
                   ("RETINA", 0.784, -0.417, 5),
                   ("CHOROIDEA", 0.639, -0.662, 4),
                   ("SCLERA", 0.952, -0.168, 4),
                   ("FOVEA CENTRALIS", 0.012, -0.885, 3),
                   ("DISCUS N. OPTICI", float(A.NE[0] - 0.10 * A.NA[0]), float(A.NE[2] - 0.10 * A.NA[2]), 3),
                   ("NERVUS OPTICUS", float(A.NE[0] + 0.5 * A.NA[0]), float(A.NE[2] + 0.5 * A.NA[2]), 5)]
            for (lab, s_, z_, pri) in sec:
                cand.append((lab, np.array([s_, 0.0, z_], F32), n0, open_w, pri + 3))
        items = []
        eye = cam.eye
        for (lab, p, n, wm, pri) in cand:
            if wm < 0.03:
                continue
            pw = c + k * (M @ p)
            nw = M @ n
            vv = eye - pw
            facing = float(nw @ vv) / float(np.linalg.norm(vv))
            wt = float(mx.smoothstep(0.10, 0.40, facing)) * wm
            if wt < 0.05:
                continue
            x, y, z, vis = cam.project(pw[None, :], w, h, f.aspect)
            x, y, z = float(x[0]), float(y[0]), float(z[0])
            if not vis[0] or not (0 <= x < w and 0 <= y < h):
                continue
            xi, yi = int(x), int(y)
            zmin = float(zb[max(yi - 1, 0):yi + 2, max(xi - 1, 0):xi + 2].min())
            if z > zmin + 0.10 * k:
                continue
            items.append((lab, x / f.sx, y / f.sy, wt, pri))
        if self._ext[1] > self._ext[0]:
            left_edge = int(self._ext[0] / f.sx) - 3
            right_edge = int(self._ext[1] / f.sx) + 3
        else:
            left_edge = right_edge = f.cols // 2
        ccol = 0.5 * (left_edge + right_edge)
        rows, cols = f.rows, f.cols
        gap = 2 if rows >= 34 else 1
        top, bot = 2, rows - 4
        maxn = max(1, (bot - top) // gap + 1)
        sides = {"left": [], "right": []}
        for it in items:
            sides["left" if it[1] < ccol else "right"].append(it)
        cap_n = min(maxn, 4 if rows < 30 else (7 if rows < 60 else 9))
        for side, lst in sides.items():
            lst.sort(key=lambda it: (-it[4], it[2]))
            lst = lst[:cap_n]
            lst.sort(key=lambda it: it[2])
            placed = _stack([it[2] for it in lst], gap, top, bot)
            for it, r in zip(lst, placed):
                if r < top:
                    continue
                lab, ac, ar, wt, _ = it
                ink = 0.95 * wt * fade
                if ink < 0.15:
                    continue
                if side == "left":
                    tx = min(left_edge, int(ac) - 4)
                    tx = max(tx, len(lab) + 1)
                    if tx >= ac - 2:
                        continue
                else:
                    tx = max(right_edge, int(ac) + 4)
                    tx = min(tx, cols - 2 - len(lab))
                    if tx <= ac + 2:
                        continue
                f.leader(ac, ar, tx, r, lab, ink=ink, dot="o", side=side)
        self._caption(f, t, alpha, ccol, fade, k)

    def _caption(self, f, t, alpha, ccol, fade, k):
        rows, cols = f.rows, f.cols
        if rows < 14:
            return
        yaw = _keys(t)[0] % 360.0
        figs = [
            (1, "BULBUS OCULI SINISTRI  A FRONTE", 1.0 - float(mx.smoothstep(18.0, 34.0, min(yaw, 360 - yaw)))),
            (2, "BULBUS OCULI SINISTRI  A LATERE", float(mx.smoothstep(42.0, 70.0, 360 - yaw) * (1 - mx.smoothstep(110.0, 135.0, 360 - yaw)))),
            (3, "BULBUS OCULI SINISTRI  A TERGO", float(mx.smoothstep(140.0, 160.0, 360 - yaw) * (1 - mx.smoothstep(200.0, 225.0, 360 - yaw)))),
        ]
        sec = float(mx.smoothstep(40.0, 80.0, alpha))
        figs = [(n, s_, wv * (1.0 - sec)) for (n, s_, wv) in figs] + [(4, "SECTIO BULBI  QUADRANS SUPERONASALIS", sec)]
        n, txt, wv = max(figs, key=lambda x: x[2])
        ink = 0.75 * wv * fade
        if ink < 0.12:
            return
        r = rows - 3
        cap = "FIG. %d.   %s" % (n, txt)
        if len(cap) > cols - 4:
            cap = "FIG. %d." % n
        f.text(ccol, r, cap, ink=ink, align="center")
        nb = int(round(5.0 * A.MM * self.r_px * k / f.aspect / f.sx))
        if nb >= 4 and rows >= 20:
            sbar = "|" + "-" * (nb - 2) + "|  5 mm"
            f.text(ccol, r + 1, sbar, ink=ink * 0.8, align="center")
