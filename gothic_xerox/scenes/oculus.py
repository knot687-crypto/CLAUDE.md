"""PLATE I -- OCULUS.  Anatomia oculi humani: the right eye as a living specimen.

Storyboard (40 s loop; the emergence happens only on the first pass)
--------------------------------------------------------------------
 0.0 -  4  the globe develops out of black, facing the viewer, pupil wide
           (dark adapted); callouts fade in: CORNEA, IRIS, PUPILLA, SCLERA.
 0   -  6  it *stares*: saccades between fixations, slow hippus of the pupil.
 6.5 - 14  turntable to the lateral view: the optic nerve stump and the four
           recti (spiral of Tillaux insertions) swing into view, labelled.
14   - 18  creeps on toward the posterior pole (vortex veins, ciliary arteries).
18   - 23  swings round to a three-quarter view from above ...
23   - 26  ... and a wedge opens along the optical axis: the meridional section
           shows cornea, anterior chamber, iris, lens lamellae, zonules,
           ciliary body, retina / choroid / sclera, vitreous with Cloquet's
           canal, optic disc, lamina cribrosa, nerve with central vessels.
26   - 31  held open, slowly turning; the section is labelled.
31   - 34  the wedge closes; 34 - 37.5 returns to face the viewer; stare again.

Whenever the copier's scan bar crosses the eye the pupil snaps shut
(pupillary light reflex: ~0.1 s attack) and re-dilates over ~3 s.

Technique
---------
* Per-pixel *analytic* ray tracing in eye space (no marching): globe sphere,
  corneal cap sphere, optic-nerve cylinder + cut cap, and the two half-planes
  of the cutaway wedge.  The nearest valid candidate wins.
* The cornea refracts (n = 1.336) onto a conical iris; Fresnel reflection of
  a lancet window (gothic catchlight) on top.
* Cut faces sample a pre-baked rotationally-symmetric meridional section
  (``_oculus_anatomy.build_profile``); the iris band is added at run time
  because it depends on the pupil.  A bright cut-edge outlines the section.
* Sclera: equirectangular vessel map (conjunctival vessels, anterior
  ciliary arteries, vortex veins, short posterior ciliary arteries).
* The recti are point clouds (dome bands hugging the globe, then elliptical
  tubes to the annulus) z-splatted against the analytic depth buffer.
* Engraving callouts: anchors are tested for facing + occlusion against the
  final depth buffer, then laid out in margin columns without overlaps.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import mathx as mx
from ..engine import noise as nz
from ..engine import raster as rs
from ..engine.scene import Scene
from . import _oculus_anatomy as A

F32 = np.float32
D_CAM = 8.5
N_AQ = 1.336

M_NONE, M_SCL, M_COR, M_NERVE, M_CAP, M_FACE0, M_FACE1 = 0, 1, 2, 3, 4, 5, 6

# (time, yaw deg, tilt deg, wedge deg)
KEYS = [
    (0.0, 0.0, 4.0, 0.0),
    (6.5, 0.0, 4.0, 0.0),
    (14.0, -98.0, 10.0, 0.0),
    (18.0, -118.0, 16.0, 0.0),
    (23.0, -36.0, 20.0, 0.0),
    (26.0, -36.0, 20.0, 104.0),
    (31.0, -54.0, 15.0, 104.0),
    (34.0, -30.0, 8.0, 0.0),
    (37.5, 0.0, 4.0, 0.0),
    (40.0, 0.0, 4.0, 0.0),
]
LOOP = 40.0

L_KEY = mx.normalize(np.array([-0.58, 0.60, 0.55], F32))   # toward the window (upper left, front)
L_RIM = mx.normalize(np.array([0.80, 0.22, -0.56], F32))   # back light, right


def _keyframe(t):
    tt = t % LOOP
    for (t0, y0, p0, w0), (t1, y1, p1, w1) in zip(KEYS[:-1], KEYS[1:]):
        if t0 <= tt <= t1:
            u = (tt - t0) / (t1 - t0)
            e = u * u * u * (u * (u * 6 - 15) + 10)
            return y0 + (y1 - y0) * e, p0 + (p1 - p0) * e, w0 + (w1 - w0) * e
    return KEYS[-1][1:]


def _rot(yaw_deg, tilt_deg, gyaw=0.0, gpitch=0.0, roll=0.0):
    return (mx.rot_x(math.radians(tilt_deg)) @ mx.rot_y(math.radians(yaw_deg))
            @ mx.rot_y(math.radians(gyaw)) @ mx.rot_x(math.radians(-gpitch)) @ mx.rot_z(math.radians(roll)))


def _gaze(t):
    """Saccadic gaze offsets (deg): quick jumps between held fixations."""
    seg = 1.45
    k = math.floor(t / seg)

    def target(i):
        if mx.hash01("hold", i) < 0.3:
            i -= 1
        return ((mx.hash01("gy", i) * 2 - 1) * 15.0, (mx.hash01("gp", i) * 2 - 1) * 9.0)

    a = target(k - 1)
    b = target(k)
    u = (t - k * seg) / 0.11
    e = 1.0 if u >= 1 else (0.0 if u <= 0 else u * u * (3 - 2 * u))
    drift = (nz.value1(t * 0.7, seed=3) - 0.5) * 1.5
    return a[0] + (b[0] - a[0]) * e + drift, a[1] + (b[1] - a[1]) * e + drift * 0.6


def _stare_weight(t):
    tt = t % LOOP
    return float(1.0 - mx.envelope(tt, 6.0, 38.0, 1.2, 1.4))


# --------------------------------------------------------------------- lancet
def _window(a, b):
    """Two-light lancet window with an oculus, in gnomonic coords (a right, b up)."""
    ww, b0, sill = 0.30, 0.12, -0.50
    in_w = (np.abs(a) < ww) & (b > sill)
    arch = (np.hypot(a - ww, b - b0) < 2 * ww) & (np.hypot(a + ww, b - b0) < 2 * ww)
    in_w &= (b < b0) | arch
    mull = np.abs(a) < 0.028
    oc = np.hypot(a, b - (b0 + 0.25)) < 0.09
    in_w &= ~mull | oc
    in_w &= ~((np.abs(b - b0 - 0.10) < 0.02) & ~oc)  # transom under the oculus
    glow = np.exp(-((np.maximum(np.abs(a) - ww, 0) ** 2) + (np.maximum(sill - b, 0) ** 2)
                    + (np.maximum(b - b0 - 0.55, 0) ** 2)) / 0.02)
    return in_w.astype(F32), glow.astype(F32)


class Plate(Scene):
    NAME = "oculus"
    PLATE = "I"
    TITLE = "OCULUS"
    SUBTITLE = "anatomia oculi humani"
    DURATION = 40.0
    SX, SY = 2, 4
    HYSTERESIS = 0.05
    XEROX = {"grain": 0.035, "vignette": 0.2, "dust": 32, "specks": 0.003}

    _assets = {}

    def __init__(self, seed=0):
        super().__init__(seed)
        key = seed
        if key not in Plate._assets:
            P, inside = A.build_profile(seed)
            Plate._assets[key] = dict(profile=P, sclera=A.build_sclera(seed), iris=A.build_iris(seed),
                                      cap=A.build_nerve_cap(seed=seed), muscles={})
        self.assets = Plate._assets[key]
        self.constrict = 0.0
        self._stim = 0.0
        # wedge centre: faces the camera at the open keyframe
        Mo = _rot(KEYS[5][1], KEYS[5][2])
        cam_o = Mo.T @ np.array([0, 0, 1], F32)
        self.phi_c = math.atan2(float(cam_o[1]), float(cam_o[0]))

    # ------------------------------------------------------------------ setup
    def setup(self, f):
        w, h, asp = f.w, f.h, f.aspect
        r_px = min(0.255 * h, 0.165 * w * asp)
        self.r_px = r_px
        fpx = r_px * math.sqrt(D_CAM * D_CAM - 1.0)
        fov = math.degrees(2 * math.atan(0.5 * h / fpx))
        self.cam = mx.Camera(eye=(0.0, 0.0, D_CAM), target=(0.0, -0.06, 0.0), fov=fov)
        _, dirs = self.cam.rays(w, h, asp)
        self.dirs = dirs.astype(F32)
        self.cosf = (dirs @ self.cam.forward).astype(F32)
        self.fpx = self.cam.focal(h)
        spacing = 1.15 / r_px
        mkey = round(spacing, 4)
        mus = self.assets["muscles"].get(mkey)
        if mus is None:
            mus = A.build_muscles(spacing, self.seed)
            self.assets["muscles"] = {mkey: mus}
        self.mus = mus
        self.zbuf = np.full((h, w), np.inf, F32)

    def reset(self):
        self.constrict = 0.0
        self._stim = 0.0

    def update(self, t, dt):
        target = min(self._stim * 1.4, 1.0)
        if target > self.constrict:
            self.constrict += (target - self.constrict) * (1 - math.exp(-dt / 0.09))
        else:
            self.constrict += (target - self.constrict) * (1 - math.exp(-dt / 2.8))

    # ------------------------------------------------------------- the trace
    def _trace(self, o, d, alpha, phi_c):
        N = d.shape[0]
        tb = np.full(N, np.inf, F32)
        mat = np.zeros(N, np.int8)
        ox, oy, oz = (float(v) for v in o)
        dx, dy, dz = d[:, 0], d[:, 1], d[:, 2]
        wedge = alpha > 0.5
        if wedge:
            ca = math.cos(math.radians(alpha) * 0.5)
            ucx, ucy = math.cos(phi_c), math.sin(phi_c)

            def in_w(px, py):
                return (px * ucx + py * ucy) > ca * np.sqrt(px * px + py * py) + 1e-7
        else:
            def in_w(px, py):
                return False

        def take(t, valid, m):
            better = valid & (t < tb)
            tb[better] = t[better]
            mat[better] = m

        with np.errstate(invalid="ignore", divide="ignore"):
            # globe
            b = dx * ox + dy * oy + dz * oz
            c = ox * ox + oy * oy + oz * oz - 1.0
            disc = b * b - c
            ok = disc > 0
            tg = -b - np.sqrt(np.maximum(disc, 0))
            px, py, pz = ox + tg * dx, oy + tg * dy, oz + tg * dz
            take(tg, ok & (tg > 0) & (pz <= A.Z_LIM) & ~in_w(px, py), M_SCL)
            # cornea
            ocz = oz - A.ZC
            b = dx * ox + dy * oy + dz * ocz
            c = ox * ox + oy * oy + ocz * ocz - A.RC * A.RC
            disc = b * b - c
            ok = disc > 0
            tc = -b - np.sqrt(np.maximum(disc, 0))
            px, py, pz = ox + tc * dx, oy + tc * dy, oz + tc * dz
            take(tc, ok & (tc > 0) & (pz > A.Z_LIM) & ~in_w(px, py), M_COR)
            # optic nerve (cylinder along z) and its cut end
            a2 = dx * dx + dy * dy
            b2 = ox * dx + oy * dy
            c2 = ox * ox + oy * oy - A.RN * A.RN
            disc = b2 * b2 - a2 * c2
            ok = (disc > 0) & (a2 > 1e-9)
            tn = (-b2 - np.sqrt(np.maximum(disc, 0))) / np.where(a2 > 1e-9, a2, 1.0)
            px, py, pz = ox + tn * dx, oy + tn * dy, oz + tn * dz
            take(tn, ok & (tn > 0) & (pz >= A.ZN_END) & (pz <= A.ZN_JOIN) & ~in_w(px, py), M_NERVE)
            tcap = (A.ZN_END - oz) / np.where(np.abs(dz) > 1e-7, dz, 1e-7)
            px, py = ox + tcap * dx, oy + tcap * dy
            take(tcap, (dz > 1e-7) & (tcap > 0) & (px * px + py * py <= A.RN * A.RN) & ~in_w(px, py), M_CAP)
            # the cut faces
            if wedge:
                half = math.radians(alpha) * 0.5
                for k, phk in enumerate((phi_c - half, phi_c + half)):
                    nkx, nky = -math.sin(phk), math.cos(phk)
                    ukx, uky = math.cos(phk), math.sin(phk)
                    den = dx * nkx + dy * nky
                    tk = -(ox * nkx + oy * nky) / np.where(np.abs(den) > 1e-7, den, 1e-7)
                    px, py, pz = ox + tk * dx, oy + tk * dy, oz + tk * dz
                    s = px * ukx + py * uky
                    s2 = px * px + py * py
                    inside = ((s2 + pz * pz) <= 1.0) | ((s2 + (pz - A.ZC) ** 2) <= A.RC * A.RC) | (
                        (s2 <= A.RN * A.RN) & (pz >= A.ZN_END) & (pz <= 0.0))
                    take(tk, (tk > 0) & (s >= 0) & inside & (np.abs(den) > 1e-7), M_FACE0 + k)
        return tb, mat

    # -------------------------------------------------------------- shading
    def _shade(self, o, d, tb, mat, alpha, phi_c, r_pupil, Lk, Lr, win_axes, t):
        N = d.shape[0]
        out = np.zeros(N, F32)
        p = o[None, :] + d * tb[:, None]
        V = -d
        Hk = mx.normalize(Lk[None, :] + V)
        W0, Wu, Wr = win_axes

        def rim_of(n, strength, m):
            nv = np.clip((n * V[m]).sum(1), 0, 1)
            return strength * (1 - nv) ** 3 * np.clip(n @ Lr + 0.35, 0, 1)

        # ---- sclera
        m = mat == M_SCL
        if m.any():
            pp = p[m]
            n = pp
            th = np.arccos(np.clip(pp[:, 2], -1, 1))
            ph = np.arctan2(pp[:, 1], pp[:, 0])
            S = self.assets["sclera"]
            ti = np.clip((th / math.pi * A.SCL_NT).astype(np.int64), 0, A.SCL_NT - 1)
            pi_ = ((ph / (2 * math.pi)) % 1.0 * A.SCL_NP).astype(np.int64) % A.SCL_NP
            alb = S[ti, pi_] * 0.93
            diff = np.clip((n @ Lk + 0.2) / 1.2, 0, 1)
            spec = np.clip((n * Hk[m]).sum(1), 0, 1) ** 36 * 0.45
            out[m] = alb * (0.07 + 0.98 * diff) + spec + rim_of(n, 0.55, m)
        # ---- cornea: refraction onto the iris, fresnel, lancet catchlight
        m = mat == M_COR
        if m.any():
            pp = p[m]
            dd = d[m]
            n = (pp - np.array([0, 0, A.ZC], F32)) / A.RC
            cos_i = np.clip(-(dd * n).sum(1), 0, 1)
            eta = 1.0 / N_AQ
            k = 1 - eta * eta * (1 - cos_i * cos_i)
            r = eta * dd + (eta * cos_i - np.sqrt(np.maximum(k, 0)))[:, None] * n
            through = np.full(len(pp), 0.03, F32)
            rz = np.where(np.abs(r[:, 2]) > 1e-4, r[:, 2], -1e-4)
            tt = (A.Z_PM - pp[:, 2]) / rz
            for _ in range(2):
                qx = pp[:, 0] + tt * r[:, 0]
                qy = pp[:, 1] + tt * r[:, 1]
                sq = np.sqrt(qx * qx + qy * qy)
                tt = (A.iris_z(sq) - pp[:, 2]) / rz
            qx = pp[:, 0] + tt * r[:, 0]
            qy = pp[:, 1] + tt * r[:, 1]
            sq = np.sqrt(qx * qx + qy * qy)
            fwd = (r[:, 2] < -1e-3) & (tt > 0)
            pupil = fwd & (sq < r_pupil)
            irisr = fwd & (sq >= r_pupil) & (sq <= A.S_ROOT)
            if alpha > 0.5:
                ca = math.cos(math.radians(alpha) * 0.5)
                cut = (qx * math.cos(phi_c) + qy * math.sin(phi_c)) > ca * sq
                irisr &= ~cut
                pupil &= ~cut
            I = self.assets["iris"]
            rho = np.clip((sq - r_pupil) / (A.S_ROOT - r_pupil), 0, 0.999)
            ang = np.arctan2(qy, qx)
            ri = (rho * A.IRIS_NR).astype(np.int64)
            ai = ((ang / (2 * math.pi)) % 1.0 * A.IRIS_NA).astype(np.int64) % A.IRIS_NA
            lit = 0.30 + 0.70 * max(float(Lk[2]) * 0.8 + 0.25, 0.0)
            ilum = I[ri, ai] * lit * (0.82 + 0.18 * np.clip(-(qx * Lk[0] + qy * Lk[1]) / A.S_ROOT, -1, 1))
            through = np.where(irisr, ilum, through)
            through = np.where(pupil, 0.012, through)
            # fresnel reflection of the environment
            F = 0.025 + 0.975 * (1 - cos_i) ** 5
            R = dd + 2 * cos_i[:, None] * n
            c0 = R @ W0
            ga = (R @ Wr) / np.maximum(c0, 1e-3)
            gb = (R @ Wu) / np.maximum(c0, 1e-3)
            win, glow = _window(ga, gb)
            win = win * (c0 > 0.2)
            glow = glow * (c0 > 0.2)
            env = 0.9 + 46.0 * win + 3.0 * glow + 1.5 * np.clip(R @ Lr, 0, 1) ** 8
            val = through * (1 - F) + F * env
            # limbal shadow ring just inside the cornea's edge
            lim = np.clip((pp[:, 2] - A.Z_LIM) / 0.035, 0, 1)
            out[m] = val * (0.35 + 0.65 * lim) + rim_of(n, 0.25, m)
        # ---- nerve
        m = mat == M_NERVE
        if m.any():
            pp = p[m]
            n = np.stack([pp[:, 0], pp[:, 1], np.zeros(len(pp), F32)], 1) / A.RN
            ph = np.arctan2(pp[:, 1], pp[:, 0])
            stri = 0.80 + 0.12 * np.sin(ph * 15.0 + 2.0 * np.sin(pp[:, 2] * 6.0)) \
                + 0.06 * nz.perlin2(ph * 4.0, pp[:, 2] * 9.0, seed=4)
            diff = np.clip((n @ Lk + 0.25) / 1.25, 0, 1)
            spec = np.clip((n * Hk[m]).sum(1), 0, 1) ** 24 * 0.25
            out[m] = 0.80 * stri * (0.08 + 0.95 * diff) + spec + rim_of(n, 0.5, m)
        # ---- nerve cut end
        m = mat == M_CAP
        if m.any():
            pp = p[m]
            C = self.assets["cap"]
            nn = C.shape[0]
            ix = np.clip(((pp[:, 0] / A.RN) * 0.5 + 0.5) * nn, 0, nn - 1).astype(np.int64)
            iy = np.clip(((pp[:, 1] / A.RN) * 0.5 + 0.5) * nn, 0, nn - 1).astype(np.int64)
            diff = max(-float(Lk[2]), 0.0)
            out[m] = C[iy, ix] * (0.45 + 0.6 * diff)
        # ---- section faces
        for k in (0, 1):
            m = mat == (M_FACE0 + k)
            if not m.any():
                continue
            half = math.radians(alpha) * 0.5
            phk = phi_c - half if k == 0 else phi_c + half
            ukx, uky = math.cos(phk), math.sin(phk)
            nk = np.array([-math.sin(phk), math.cos(phk), 0.0], F32)
            pp = p[m]
            s = pp[:, 0] * ukx + pp[:, 1] * uky
            z = pp[:, 2]
            P = self.assets["profile"]
            si = np.clip((s / A.PROF_DS).astype(np.int64), 0, P.shape[1] - 1)
            zi = np.clip(((z - A.PROF_Z0) / A.PROF_DZ).astype(np.int64), 0, P.shape[0] - 1)
            val = P[zi, si].copy()
            # iris band (depends on the pupil)
            zi_top = A.iris_z(s)
            coll = 1.0 + 0.45 * np.exp(-((s - (r_pupil + 0.07)) / 0.03) ** 2)
            thick = A.IRIS_T * coll
            ib = (s >= r_pupil) & (s <= A.S_ROOT + 0.01) & (z <= zi_top) & (z >= zi_top - thick)
            q = (zi_top - z) / np.maximum(thick, 1e-4)
            ival = np.where(q < 0.3, 0.50, np.where(q > 0.75, 0.09, 0.30))
            val = np.where(ib, ival, val)
            # bright cut edge where the section meets the surface
            rho = np.sqrt(s * s + z * z)
            dcor = np.sqrt(s * s + (z - A.ZC) ** 2)
            dout = np.where(z > A.Z_LIM, A.RC - dcor, 1.0 - rho)
            dout = np.where((z < A.ZN_JOIN) & (s <= A.RN + 1e-3), np.minimum(A.RN - s, z - A.ZN_END), dout)
            val = np.where(dout < 0.016, np.maximum(val, 0.98), val)
            sgn = 1.0 if float(-(d[m] @ nk).mean()) >= 0 else -1.0
            nf = nk * sgn
            lam = max(float(nf @ Lk), 0.0)
            out[m] = val * (0.62 + 0.55 * lam)
        return out

    # ---------------------------------------------------------------- frame
    def render(self, f, t):
        w, h = f.w, f.h
        cam = self.cam
        yaw, tilt, alpha = _keyframe(t)
        sw = _stare_weight(t)
        gy, gp = _gaze(t)
        roll = 1.2 * math.sin(t * 0.37)
        M = _rot(yaw, tilt, gy * sw, gp * sw, roll).astype(F32)
        c = np.array([0.0, 0.035 * math.sin(t * 2 * math.pi / 7.0), 0.0], F32)
        first = t < LOOP
        expo = float(mx.smoothstep(0.15, 3.6, t)) if first else 1.0
        phi_c = self.phi_c

        # ---------------- pupil
        cx, cy, _, _ = cam.project(c[None, :], w, h, f.aspect)
        cx, cy = float(cx[0]), float(cy[0])
        stim = 0.0
        bar = f.bar
        if bar is not None and bar.active:
            us = np.linspace(cx - self.r_px / f.aspect, cx + self.r_px / f.aspect, 9) / w
            stim = float(np.max(bar.light_at(us)))
        self._stim = stim
        r_dark, r_bright = A.PUPIL_DARK, A.PUPIL_BRIGHT
        r_state = r_dark - (r_dark - r_bright) * self.constrict
        r_inst = r_dark - (r_dark - r_bright) * min(stim * 1.4, 1.0)
        hippus = 0.007 * math.sin(t * 2.3) + 0.006 * (float(nz.value1(t * 0.9, seed=8)) - 0.5)
        r_pupil = min(r_state, r_inst) + hippus

        # ---------------- candidate pixels: globe disc + nerve capsule
        fpx = self.fpx
        rg = fpx * 1.16 / math.sqrt(D_CAM * D_CAM - 1.35) + 2.0
        a_w = (M @ np.array([0, 0, -0.9], F32)) + c
        b_w = (M @ np.array([0, 0, A.ZN_END], F32)) + c
        ab = cam.project(np.stack([a_w, b_w]), w, h, f.aspect)
        ax_, ay_, bx_, by_ = float(ab[0][0]), float(ab[1][0]), float(ab[0][1]), float(ab[1][1])
        rn = fpx * (A.RN + 0.03) / (D_CAM - 2.0) + 2.0
        x0 = int(max(0, min(cx - rg / f.aspect, min(ax_, bx_) - rn / f.aspect)))
        x1 = int(min(w, max(cx + rg / f.aspect, max(ax_, bx_) + rn / f.aspect) + 1))
        y0 = int(max(0, min(cy - rg, min(ay_, by_) - rn)))
        y1 = int(min(h, max(cy + rg, max(ay_, by_) + rn) + 1))
        lum = f.lum
        zb = self.zbuf
        zb.fill(np.inf)
        if x1 > x0 and y1 > y0:
            ys = np.arange(y0, y1, dtype=F32)[:, None] + 0.5
            xs = np.arange(x0, x1, dtype=F32)[None, :] + 0.5
            ddx = (xs - cx) * f.aspect
            ddy = ys - cy
            mask = ddx * ddx + ddy * ddy < rg * rg
            sx_, sy_ = (bx_ - ax_), (by_ - ay_)
            L2 = sx_ * sx_ + sy_ * sy_
            if L2 > 1e-6:
                u = np.clip(((xs - ax_) * sx_ + (ys - ay_) * sy_) / L2, 0, 1)
                ex = (xs - (ax_ + u * sx_)) * f.aspect
                ey = ys - (ay_ + u * sy_)
                mask |= ex * ex + ey * ey < rn * rn
            yy, xx = np.nonzero(mask)
            idx = (yy + y0) * w + (xx + x0)
            o = (M.T @ (cam.eye - c)).astype(F32)
            d = self.dirs[idx] @ M
            tb, mat = self._trace(o, d, alpha, phi_c)
            hit = mat > 0
            if hit.any():
                Lk = (M.T @ L_KEY).astype(F32)
                Lr = (M.T @ L_RIM).astype(F32)
                up = np.array([0, 1, 0], F32)
                wu = mx.normalize(up - L_KEY * float(up @ L_KEY))
                wr = np.cross(wu, L_KEY)
                win_axes = ((M.T @ L_KEY).astype(F32), (M.T @ wu).astype(F32), (M.T @ wr).astype(F32))
                ih = idx[hit]
                vals = self._shade(o, d[hit], tb[hit], mat[hit], alpha, phi_c, r_pupil, Lk, Lr, win_axes, t)
                lum.reshape(-1)[ih] = vals
                zb.reshape(-1)[ih] = tb[hit] * self.cosf[ih]

        # ---------------- muscles (point cloud, depth tested)
        mus = self.mus
        P = mus["points"]
        keep = None
        if alpha > 0.5:
            ca = math.cos(math.radians(alpha) * 0.5)
            keep = ~((P[:, 0] * math.cos(phi_c) + P[:, 1] * math.sin(phi_c))
                     > ca * np.sqrt(P[:, 0] ** 2 + P[:, 1] ** 2))
        Pw = P @ M.T + c
        Nw = mus["normals"] @ M.T
        view = cam.eye[None, :] - Pw
        facing = (Nw * view).sum(1)
        sel = facing > -0.05 * np.linalg.norm(view, axis=1)
        if keep is not None:
            sel &= keep
        if sel.any():
            Pw_s = Pw[sel]
            Nw_s = Nw[sel]
            lam = np.clip((Nw_s @ L_KEY + 0.15) / 1.15, 0, 1)
            vdir = mx.normalize(view[sel])
            nv = np.clip((Nw_s * vdir).sum(1), 0, 1)
            rim = 0.5 * (1 - nv) ** 3 * np.clip(Nw_s @ L_RIM + 0.35, 0, 1)
            hv = mx.normalize(L_KEY[None, :] + vdir)
            spec = np.clip((Nw_s * hv).sum(1), 0, 1) ** 20 * 0.22
            val = mus["albedo"][sel] * (0.08 + 0.95 * lam) + rim + spec
            x, y, z, vis = cam.project(Pw_s, w, h, f.aspect)
            rs.zsplat(x[vis], y[vis], z[vis], val[vis], w, h, size=2, zbuf=zb, img=lum)

        if expo < 1.0:
            lum *= expo
        self._labels(f, t, M, c, alpha, phi_c, cx, cy, expo)

    # -------------------------------------------------------------- labels
    def _labels(self, f, t, M, c, alpha, phi_c, cx, cy, expo):
        cam = self.cam
        w, h = f.w, f.h
        zb = self.zbuf
        cand = []  # (label, p_obj, n_obj, weight_mult, priority)
        # surface anchors
        cdir = np.array([math.sin(math.radians(25)) * math.cos(math.radians(55)),
                         math.sin(math.radians(25)) * math.sin(math.radians(55)), math.cos(math.radians(25))], F32)
        cand.append(("CORNEA", np.array([0, 0, A.ZC], F32) + A.RC * cdir, cdir, 1.0, 3))
        s_i, a_i = 0.36, math.radians(212)
        ip = np.array([s_i * math.cos(a_i), s_i * math.sin(a_i), 0], F32)
        ip[2] = A.ZC + math.sqrt(A.RC ** 2 - s_i ** 2)
        cand.append(("IRIS", ip, mx.normalize(ip - np.array([0, 0, A.ZC], F32)), 1.0, 2))
        pp = np.array([0.04, -0.03, A.APEX - 0.002], F32)
        cand.append(("PUPILLA", pp, np.array([0, 0, 1], F32), 1.0, 4))
        th, ph = math.radians(72), math.radians(225)
        sp = np.array([math.sin(th) * math.cos(ph), math.sin(th) * math.sin(ph), math.cos(th)], F32)
        cand.append(("SCLERA", sp, sp, 1.0, 1))
        # nerve: the side facing the camera
        cam_o = M.T @ (cam.eye - c)
        phn = math.atan2(float(cam_o[1]), float(cam_o[0]))
        npn = np.array([math.cos(phn), math.sin(phn), 0], F32)
        cand.append(("NERVUS OPTICUS", np.array([A.RN * npn[0], A.RN * npn[1], -1.42], F32), npn, 1.0, 2))
        for label, (ap, mid) in self.mus["anchors"].items():
            cand.append((label, ap, mx.normalize(ap), 1.0, 1))
        # section anchors on the more visible face
        if alpha > 40:
            open_w = float(mx.smoothstep(50, 95, alpha))
            half = math.radians(alpha) * 0.5
            best = None
            for phk in (phi_c - half, phi_c + half):
                nk = np.array([-math.sin(phk), math.cos(phk), 0.0], F32)
                vis = float(abs(nk @ mx.normalize(cam_o)))
                if best is None or vis > best[0]:
                    best = (vis, phk, nk)
            _, phk, nk = best
            uk = np.array([math.cos(phk), math.sin(phk), 0.0], F32)
            if float(nk @ cam_o) < 0:
                nk = -nk
            sec = [("LENS", 0.20, 0.62, 4), ("CORPUS VITREUM", 0.42, -0.18, 3),
                   ("RETINA", 0.879 * math.sin(math.radians(118)), 0.879 * math.cos(math.radians(118)), 3),
                   ("CHOROIDEA", 0.913 * math.sin(math.radians(140)), 0.913 * math.cos(math.radians(140)), 2),
                   ("CORPUS CILIARE", 0.60, 0.62, 2), ("CAMERA ANTERIOR", 0.16, 0.95, 1),
                   ("DISCUS N. OPTICI", 0.035, -0.875, 1)]
            for (lab, s_, z_, pri) in sec:
                cand.append((lab, (s_ * uk + z_ * np.array([0, 0, 1], F32)).astype(F32), nk, open_w, pri + 3))
        # visibility
        items = []
        eye_w = cam.eye
        for (lab, p, n, wm, pri) in cand:
            pw = M @ p + c
            nw = M @ n
            v = eye_w - pw
            dist = float(np.linalg.norm(v))
            facing = float(nw @ v) / dist
            wt = float(mx.smoothstep(0.12, 0.42, facing)) * wm
            if wt < 0.08:
                continue
            x, y, z, vis = cam.project(pw[None, :], w, h, f.aspect)
            x, y, z = float(x[0]), float(y[0]), float(z[0])
            if not vis[0] or not (0 <= x < w and 0 <= y < h):
                continue
            xi, yi = int(x), int(y)
            y0_, y1_ = max(yi - 1, 0), min(yi + 2, h)
            x0_, x1_ = max(xi - 1, 0), min(xi + 2, w)
            zmin = float(zb[y0_:y1_, x0_:x1_].min())
            if z > zmin + 0.06:
                continue
            items.append((lab, x / f.sx, y / f.sy, wt, pri))
        if not items:
            return
        first_cycle_fade = float(mx.smoothstep(3.0, 5.0, t)) if t < LOOP else 1.0
        rows, cols = f.rows, f.cols
        ccol = cx / f.sx
        rcells = self.r_px * 1.12 / f.aspect / f.sx
        left_edge = int(ccol - rcells - 5)
        right_edge = int(ccol + rcells + 5)
        sides = {"left": [], "right": []}
        for it in items:
            side = "left" if it[1] < ccol - 1.5 else ("right" if it[1] > ccol + 1.5 else None)
            if side is None:
                side = "left" if len(sides["left"]) <= len(sides["right"]) else "right"
            sides[side].append(it)
        maxn = max(2, (rows - 8) // 2)
        for side, lst in sides.items():
            lst.sort(key=lambda it: -it[4])
            lst = lst[:maxn]
            lst.sort(key=lambda it: it[2])
            top, bot = 3, rows - 4
            placed = []
            prev = top - 2
            for it in lst:
                r = max(int(round(it[2])), prev + 2)
                placed.append(r)
                prev = r
            over = (placed[-1] - bot) if placed else 0
            if over > 0:
                placed = [p - over for p in placed]
                for i in range(len(placed) - 2, -1, -1):
                    placed[i] = min(placed[i], placed[i + 1] - 2)
            for it, r in zip(lst, placed):
                if r < top - 1:
                    continue
                lab, ac, ar, wt, _ = it
                ink = 0.95 * wt * first_cycle_fade * expo
                if ink < 0.12:
                    continue
                if side == "left":
                    tx = min(left_edge, int(ac) - 4)
                    if tx - len(lab) < 1:
                        tx = len(lab) + 1
                    if tx >= ac - 2:
                        continue
                else:
                    tx = max(right_edge, int(ac) + 4)
                    if tx + len(lab) > cols - 2:
                        tx = cols - 2 - len(lab)
                    if tx <= ac + 2:
                        continue
                f.leader(ac, ar, tx, r, lab, ink=ink, dot="o", side=side)
        # figure caption + scale bar
        self._caption(f, t, alpha, ccol, cy, first_cycle_fade * expo)

    def _caption(self, f, t, alpha, ccol, cy, fade):
        rows, cols = f.rows, f.cols
        if fade < 0.1:
            return
        yaw, _, _ = _keyframe(t)
        if alpha > 30:
            view = "SECTIO MERIDIONALIS"
        elif abs(yaw) < 25:
            view = "FACIES ANTERIOR"
        elif abs(yaw) < 108:
            view = "FACIES LATERALIS"
        else:
            view = "FACIES POSTERIOR"
        r = min(rows - 3, int((cy + self.r_px * 1.32) / f.sy) + 2)
        cap = "FIG. 1   BULBUS OCULI DEXTRI  --  %s" % view
        if len(cap) > cols - 6:
            cap = "FIG. 1  %s" % view
        f.text(ccol, r, cap, ink=0.72 * fade, align="center")
        # scale bar: 5 mm
        n = int(round(5.0 / 12.0 * self.r_px / f.aspect / f.sx))
        if n >= 4 and r + 1 < rows - 1:
            bar = "|" + "-" * (n - 2) + "|"
            c0 = int(ccol + len(cap) / 2.0 - len(bar) - 6)
            f.text(c0, r + 1, bar + " 5 mm", ink=0.6 * fade)
