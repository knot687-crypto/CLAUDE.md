"""Plate II -- MANUS: kindred hands.

(work in progress -- storyboard written at the end)
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import mathx as mx
from ..engine import noise as nz
from ..engine.scene import Scene
from . import _manus_anatomy as A

F32 = np.float32
LOOP = 40.0
NK = A.NKIN
KID = A.KID
MAXKEY = np.iinfo(np.int64).max
IDBITS = 21
IDMASK = (1 << IDBITS) - 1


# ---------------------------------------------------------------- utilities
def _rot(axis, a):
    """Rodrigues rotation matrix (float64) about a unit axis."""
    x, y, z = float(axis[0]), float(axis[1]), float(axis[2])
    c, s = math.cos(a), math.sin(a)
    C = 1.0 - c
    return np.array([[c + x * x * C, x * y * C - z * s, x * z * C + y * s],
                     [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
                     [z * x * C - y * s, z * y * C + x * s, c + z * z * C]])


def _ss(e0, e1, x):
    t = min(max((x - e0) / (e1 - e0), 0.0), 1.0)
    return t * t * (3.0 - 2.0 * t)


def _ease(t):
    t = min(max(t, 0.0), 1.0)
    return 4 * t * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def _stamp_offsets(size):
    o = np.arange(size) - (size - 1) // 2
    oy, ox = np.meshgrid(o, o, indexing="ij")
    return ox.reshape(-1), oy.reshape(-1)


def zsplat_fast(x, y, z, w, h, size=2):
    """Depth-tested point splat: one ``np.minimum.at`` over packed
    (depth << 21 | point id) int64 keys does the depth test *and* the owner
    lookup (~8x faster than raster.zsplat).

    Returns ``(owner, depth)`` images: index of the winning point (-1 = empty)
    and its depth (inf = empty)."""
    n = x.size
    own = np.full(h * w, -1, dtype=np.int64)
    dep = np.full(h * w, np.inf, dtype=F32)
    if n == 0:
        return own.reshape(h, w), dep.reshape(h, w)
    ox, oy = _stamp_offsets(size)
    xi = np.floor(x).astype(np.int64)
    yi = np.floor(y).astype(np.int64)
    xs = (xi[:, None] + ox[None, :]).reshape(-1)
    ys = (yi[:, None] + oy[None, :]).reshape(-1)
    zq = (np.clip(z, 0.0, 250.0) * F32(1 << 24)).astype(np.int64)
    key = np.repeat((zq << IDBITS) | np.arange(n, dtype=np.int64), size * size)
    ok = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
    zb = np.full(h * w, MAXKEY, dtype=np.int64)
    np.minimum.at(zb, (ys * w + xs)[ok], key[ok])
    cov = zb != MAXKEY
    kk = zb[cov]
    own[cov] = kk & IDMASK
    dep[cov] = (kk >> IDBITS).astype(F32) * F32(1.0 / (1 << 24))
    return own.reshape(h, w), dep.reshape(h, w)


def _shifted(a, dx, dy, fill):
    """a[y - dy, x - dx] with ``fill`` outside (views + one copy)."""
    out = np.full_like(a, fill)
    h, w = a.shape
    out[max(dy, 0):h + min(dy, 0), max(dx, 0):w + min(dx, 0)] = \
        a[max(-dy, 0):h + min(-dy, 0), max(-dx, 0):w + min(-dx, 0)]
    return out


def fill_holes(own, dep):
    """Close 1-px pinholes of a splatted layer: an empty pixel with >= 3 of
    its 4 neighbours covered takes the nearest neighbour's point."""
    hole0 = own < 0
    best_d = np.full(dep.shape, np.inf, F32)
    best_o = np.full(own.shape, -1, np.int64)
    cnt = np.zeros(own.shape, np.int8)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        d = _shifted(dep, dx, dy, np.inf)
        o = _shifted(own, dx, dy, -1)
        cnt += o >= 0
        b = d < best_d
        best_d[b] = d[b]
        best_o[b] = o[b]
    hole = hole0 & (cnt >= 3)
    own[hole] = best_o[hole]
    dep[hole] = best_d[hole]
    return own, dep


def depth_edges(dep, thr):
    """Pixels on the *far* side of a depth discontinuity (occlusion contours
    inside the silhouette) -- inked dark like an engraver's outline."""
    fin = np.isfinite(dep)
    d = np.where(fin, dep, F32(0))
    e = np.zeros(dep.shape, bool)
    a, b = d[:, :-1], d[:, 1:]
    both = fin[:, :-1] & fin[:, 1:]
    j = both & (np.abs(a - b) > thr)
    e[:, :-1] |= j & (a > b)
    e[:, 1:] |= j & (b > a)
    a, b = d[:-1], d[1:]
    both = fin[:-1] & fin[1:]
    j = both & (np.abs(a - b) > thr)
    e[:-1] |= j & (a > b)
    e[1:] |= j & (b > a)
    return e


def accumulate(img, x, y, wt):
    """Additive nearest-pixel splat (bincount) of constant weight ``wt``."""
    h, w = img.shape
    xi = x.astype(np.int64)
    yi = y.astype(np.int64)
    ok = (x >= 0) & (xi < w) & (y >= 0) & (yi < h)
    img += np.bincount((yi * w + xi)[ok], minlength=h * w).reshape(h, w).astype(F32) * F32(wt)
    return img


# ------------------------------------------------------------ point clouds
class Cloud:
    """A point cloud grouped by kinematic bone for fast rigid / 2-bone LBS
    transforms.  ``frac`` keeps a uniform prefix of every group (the
    anatomy clouds are shuffled)."""

    def __init__(self, P, N, ao, b1, b2=None, w2=None, frac=1.0):
        order = np.argsort(b1, kind="stable")
        P, N, ao, b1 = P[order], N[order], ao[order], b1[order]
        if b2 is not None:
            b2, w2 = b2[order], w2[order]
        bounds = np.searchsorted(b1, np.arange(NK + 1))
        sel, groups, n = [], [], 0
        for k in range(NK):
            s, e = int(bounds[k]), int(bounds[k + 1])
            m = int(math.ceil((e - s) * frac))
            if m <= 0:
                continue
            sel.append(np.arange(s, s + m))
            groups.append((k, n, n + m))
            n += m
        sel = np.concatenate(sel)
        self.P = np.ascontiguousarray(P[sel], dtype=F32)
        self.N = np.ascontiguousarray(N[sel], dtype=F32)
        self.ao = ao[sel].astype(F32)
        self.b1 = b1[sel]
        self.groups = groups
        self.n = n
        self.blend = None
        if b2 is not None:
            b2, w2 = b2[sel], w2[sel]
            J = np.flatnonzero((w2 > 1e-3) & (b2 != self.b1))
            J = J[np.argsort(b2[J], kind="stable")]
            bj = b2[J]
            bb = np.searchsorted(bj, np.arange(NK + 1))
            g2 = [(k, int(bb[k]), int(bb[k + 1])) for k in range(NK) if bb[k + 1] > bb[k]]
            self.blend = (J, w2[J][:, None].astype(F32), np.ascontiguousarray(self.P[J]), g2)

    def transform(self, R, T, normals=True):
        P = np.empty((self.n, 3), F32)
        N = np.empty((self.n, 3), F32) if normals else None
        for k, s, e in self.groups:
            Rk = R[k].T
            np.matmul(self.P[s:e], Rk, out=P[s:e])
            P[s:e] += T[k]
            if normals:
                np.matmul(self.N[s:e], Rk, out=N[s:e])
        if self.blend is not None:
            J, w, PJ, g2 = self.blend
            Q = np.empty((J.size, 3), F32)
            for k, s, e in g2:
                np.matmul(PJ[s:e], R[k].T, out=Q[s:e])
                Q[s:e] += T[k]
            PJ0 = P[J]
            P[J] = PJ0 + w * (Q - PJ0)
        return P, N


# ------------------------------------------------------------- kinematics
class Rig:
    def __init__(self, sk):
        self.sk = sk
        self.piv = sk.pivot.astype(np.float64)
        self.fax = sk.flex_axis.astype(np.float64)
        self.sax = sk.spread_axis.astype(np.float64)
        self.par = sk.parent

    def solve(self, ang, R0, T0):
        """Forward kinematics.  ``ang`` (NK, 2) = (flex, spread) radians."""
        R = np.empty((NK, 3, 3))
        T = np.empty((NK, 3))
        R[0] = R0
        T[0] = T0
        for k in range(1, NK):
            fl, sp = ang[k]
            Rl = _rot(self.fax[k], fl)
            if sp:
                Rl = _rot(self.sax[k], sp) @ Rl
            p = self.piv[k]
            q = self.par[k]
            R[k] = R[q] @ Rl
            T[k] = R[q] @ (p - Rl @ p) + T[q]
        return R, T


def _pose(d):
    """Build an (NK, 2) angle array from {bone: (flex_deg, spread_deg)}."""
    a = np.zeros((NK, 2))
    for name, (fl, sp) in d.items():
        a[KID[name]] = (math.radians(fl), math.radians(sp))
    return a


# ------------------------------------------------------------- the arc
def bolt(rng, a, b, depth=5, rough=0.26):
    """Jagged lightning polyline a -> b by midpoint displacement (px)."""
    pts = np.array([a, b], dtype=F32)
    L = float(np.hypot(*(pts[1] - pts[0])))
    amp = rough * L
    for _ in range(depth):
        dv = pts[1:] - pts[:-1]
        ln = np.maximum(np.hypot(dv[:, 0], dv[:, 1]), 1e-6)[:, None]
        nrm = np.stack([-dv[:, 1], dv[:, 0]], 1) / ln
        mid = (pts[1:] + pts[:-1]) * 0.5 + nrm * (rng.standard_normal(len(dv))[:, None] * amp)
        new = np.empty((len(pts) * 2 - 1, 2), F32)
        new[0::2] = pts
        new[1::2] = mid
        pts = new
        amp *= 0.5
    return pts


def _segs(pts):
    return pts[:-1, 0], pts[:-1, 1], pts[1:, 0], pts[1:, 1]


# ------------------------------------------------------------------ plate
class Plate(Scene):
    NAME = "manus"
    PLATE = "II"
    TITLE = "MANUS"
    SUBTITLE = "kindred hands"
    DURATION = LOOP
    SX, SY = 2, 4
    HYSTERESIS = 0.05
    XEROX = {"grain": 0.04, "vignette": 0.3, "dust": 36, "specks": 0.003}

    ELEV = 0.20      # camera elevation (rad)
    TILT = 5.0       # forearms decline towards the touching fingertips (deg)
    _MODEL = None    # class-level cache of the anatomy point clouds

    @classmethod
    def model(cls):
        if cls._MODEL is None:
            cls._MODEL = A.HandModel()
        return cls._MODEL

    # ----------------------------------------------------------------- setup
    def setup(self, f):
        m = self.model()
        w, h = f.w, f.h
        self.rig = Rig(m.sk)
        s = min(w / 38.0, h / 15.5)          # px per cm at the subject plane
        self.s = s
        self.D = 75.0
        self.fpx = s * self.D
        self.cx, self.cy = w * 0.5, h * 0.44
        eye = self.D * np.array([0.0, math.sin(self.ELEV), math.cos(self.ELEV)])
        cam = mx.Camera(eye=eye, target=(0.0, 0.0, 0.0))
        self.V = cam.R.astype(np.float64)
        self.eye = eye
        self.Lkey = (self.V @ mx.normalize(np.array([0.0, 0.9, 0.42]))).astype(F32)
        # point budgets: aim for ~1 px between points on screen
        sf, sb = s * m.f_spacing, s * m.b_spacing
        frac_f = float(np.clip(sf * sf, 0.25, 1.0))
        frac_b = float(np.clip(sb * sb, 0.25, 1.0))
        self.flesh = Cloud(m.fP, m.fN, m.fao, m.fb1, m.fb2, m.fw2, frac=frac_f)
        self.bone = Cloud(m.bP, m.bN, m.bao, m.bk, frac=frac_b)
        ef, eb = sf / math.sqrt(frac_f), sb / math.sqrt(frac_b)
        self.size_f = 2 if ef < 1.55 else 3
        self.size_b = 2 if eb < 1.55 else 3
        self.size = max(self.size_f, self.size_b)
        # radiograph weights: face-on soft tissue ~0.25, bone ~0.9 film units
        self.w_soft = 0.125 * ef * ef
        self.w_bone = 0.42 * eb * eb
        # emergence ("developing toner") threshold field
        ys, xs = np.mgrid[0:h, 0:w].astype(F32)
        n = nz.fbm2(xs / (w * 0.16), ys / (w * 0.16), octaves=3, seed=5)
        n = (n - n.min()) / max(float(n.max() - n.min()), 1e-6)
        self.dev = n.astype(F32)
        self.u = ((np.arange(w, dtype=F32) + 0.5) / w)
        self.ys, self.xs = ys, xs

    # -------------------------------------------------------------- timeline
    def state(self, t):
        p = t % LOOP
        st = {"p": p, "t": t}
        st["light"] = _ss(0.8, 6.5, p) * (1.0 - _ss(34.5, 39.2, p))
        st["rim"] = _ss(0.0, 3.8, p) * (1.0 - _ss(36.0, 39.8, p))
        appr = _ease((p - 1.0) / 15.0)
        part = _ease((p - 27.5) / 12.0)
        breath = math.sin(p / LOOP * math.tau * 5.0)
        st["gap"] = 10.0 - 7.9 * appr + 7.9 * part + 0.22 * breath * appr * (1 - part)
        st["arc"] = _ss(13.5, 18.0, p) * (1.0 - _ss(26.0, 29.0, p))
        st["reach"] = appr * (1 - part)
        st["yaw"] = math.radians(9.0 + 3.0 * math.sin(p / LOOP * math.tau * 2.0))
        st["roll"] = math.radians(-12.0 + 16.0 * math.sin(math.pi * _ss(27.0, 39.0, p)))
        st["label"] = _ss(5.0, 8.0, p) * (1.0 - _ss(33.0, 36.0, p))
        return st

    def hand_pose(self, st, which):
        p = st["p"]
        r = st["reach"]
        ph = 0.0 if which == 0 else 2.1

        def b(k):
            return math.sin(p / LOOP * math.tau * k + ph + k)

        d = {
            "hand": (6.0 - 9.0 * r + 3.0 * b(3), 0.0),
            "thumb_meta": (-5.0 + 3.0 * b(4), -20.0),
            "thumb_prox": (15.0 + 3.0 * b(5), 0.0),
            "thumb_dist": (20.0 + 4.0 * b(5), 0.0),
            "index_prox": (6.0 - 5.0 * r + 2.0 * b(6), 3.0),
            "index_mid": (8.0 - 6.0 * r + 2.0 * b(6), 0.0),
            "index_dist": (6.0 - 4.0 * r + 2.0 * b(6), 0.0),
            "middle_prox": (14.0 + 3.0 * b(5), 1.0),
            "middle_mid": (22.0 + 4.0 * b(5), 0.0),
            "middle_dist": (12.0 + 3.0 * b(5), 0.0),
            "ring_prox": (20.0 + 3.0 * b(4), -2.0),
            "ring_mid": (30.0 + 4.0 * b(4), 0.0),
            "ring_dist": (16.0 + 3.0 * b(4), 0.0),
            "pinky_prox": (26.0 + 3.0 * b(3), -5.0),
            "pinky_mid": (36.0 + 4.0 * b(3), 0.0),
            "pinky_dist": (18.0 + 3.0 * b(3), 0.0),
        }
        return _pose(d)

    def hand_xform(self, st, which):
        """Camera-space bone transforms of hand 0 (left: the mirror image of a
        right hand) or hand 1 (right)."""
        sk = self.rig.sk
        R0 = (mx.rot_y(st["yaw"]).astype(np.float64) @ mx.rot_z(math.radians(self.TILT)).astype(np.float64)
              @ mx.rot_y(math.pi).astype(np.float64) @ mx.rot_x(st["roll"]).astype(np.float64))
        R, T = self.rig.solve(self.hand_pose(st, which), R0, np.zeros(3))
        k = KID["index_dist"]
        tip = R[k] @ sk.joint["index"]["tipf"].astype(np.float64) + T[k]
        T += np.array([st["gap"] * 0.5, 0.0, 0.0]) - tip
        if which == 0:
            S = np.diag([-1.0, 1.0, 1.0])
            R = S @ R
            T = T @ S
        return (self.V @ R).astype(F32), ((T - self.eye) @ self.V.T).astype(F32)

    def joint_cam(self, X, bone, point):
        R, T = X
        k = KID[bone]
        return R[k] @ np.asarray(point, F32) + T[k]

    def project(self, P):
        z = np.maximum(P[:, 2], 1.0)
        iz = self.fpx / z
        return self.cx + P[:, 0] * iz, self.cy - P[:, 1] * iz, z

    def project1(self, p):
        iz = self.fpx / max(float(p[2]), 1.0)
        return self.cx + float(p[0]) * iz, self.cy - float(p[1]) * iz

    # ------------------------------------------------------------------ draw
    def shade(self, P, N, ao, alb, st, arc_c, arc_i):
        fac = -N[:, 2]
        keep = np.flatnonzero(fac > -0.08)
        P, N, ao, fac = P[keep], N[keep], ao[keep], fac[keep]
        ndl = np.clip(N @ self.Lkey, 0.0, 1.0)
        dif = 0.55 * ndl + 0.45 * (np.floor(ndl * 4.0 + 0.5) * 0.25)
        body = alb * (0.07 + 0.93 * dif) * (0.4 + 0.6 * ao)
        if arc_i > 0.0:
            l = arc_c[None, :] - P
            d2 = (l * l).sum(1) + 1e-3
            na = (N * l).sum(1) / np.sqrt(d2)
            body = body + arc_i * np.clip(na, 0.0, 1.0) / (1.0 + d2 * (1.0 / 9.0))
        rim = (1.0 - np.clip(fac, 0.0, 1.0)) ** 2.5
        x, y, z = self.project(P)
        return x, y, z, body.astype(F32), rim.astype(F32)

    def render(self, f, t):
        st = self.state(t)
        h, w = f.h, f.w
        HX = [self.hand_xform(st, 0), self.hand_xform(st, 1)]
        tipL = self.joint_cam(HX[0], "index_dist", self.rig.sk.joint["index"]["tipf"])
        tipR = self.joint_cam(HX[1], "index_dist", self.rig.sk.joint["index"]["tipb"])
        arc_c = (tipL + tipR) * 0.5
        fl = self.arc_flicker(st)
        arc_i = 1.6 * st["arc"] * fl
        PL, NL = self.flesh.transform(*HX[0])
        PR, NR = self.bone.transform(*HX[1])
        xL, yL, zL, bL, rL = self.shade(PL, NL, self.flesh.ao, 0.62, st, arc_c, arc_i)
        xR, yR, zR, bR, rR = self.shade(PR, NR, self.bone.ao, 0.80, st, arc_c, arc_i)
        own, dep = zsplat_fast(np.concatenate([xL, xR]), np.concatenate([yL, yR]),
                               np.concatenate([zL, zR]), w, h, size=self.size)
        own, dep = fill_holes(own, dep)
        body = np.concatenate([bL, bR])
        rim = np.concatenate([rL, rR])
        cov = own >= 0
        o = np.where(cov, own, 0)
        light = st["light"]
        if light < 0.999:
            e = light * 1.35 - 0.05
            m = np.clip((e - self.dev) * 4.0 + 0.5, 0.0, 1.0) * light
            img = body[o] * m + rim[o] * (0.6 * st["rim"])
        else:
            img = body[o] + rim[o] * (0.6 * st["rim"])
        img[~cov] = 0.0
        img[depth_edges(dep, 0.7)] *= 0.12
        f.lum[:] = img
        # X-ray under the scan bar (and around the arc)
        rv = self.reveal(f, st, (tipL, tipR), fl)
        if rv is not None:
            film = self.radiograph(f, HX, PL, PR, rv)
            f.lum[:] = f.lum * (1.0 - rv) + film * rv
        self.draw_arc(f, st, tipL, tipR, fl)
        self.captions(f, st)

    # ------------------------------------------------------------- reveals
    def reveal(self, f, st, tips, fl):
        h, w = f.h, f.w
        rv = None
        b = f.bar
        if b is not None and b.active and b.strength > 0.01:
            d = self.u - F32(b.x)
            col = np.where(d >= 0, np.exp(-0.5 * (d / 0.03) ** 2), np.exp(d / 0.17)).astype(F32)
            col *= F32(min(1.0, b.strength))
            if col.max() > 0.02:
                rv = np.broadcast_to(col[None, :], (h, w)).copy()
        a = st["arc"] * fl
        if a > 0.02:
            sig = 1.5 * self.s
            if rv is None:
                rv = np.zeros((h, w), F32)
            for p in tips:
                x, y = self.project1(p)
                g = np.exp(-((self.xs + 0.5 - x) ** 2 + (self.ys + 0.5 - y) ** 2) / (2 * sig * sig))
                np.maximum(rv, g * F32(0.9 * a), out=rv)
        return rv

    def radiograph(self, f, HX, PL, PR, rv):
        """Additive 'film' of both hands: soft tissue glows faintly (brighter
        at silhouettes, where the skin is seen edge-on), bones bright."""
        h, w = f.h, f.w
        soft = np.zeros((h, w), F32)
        bone = np.zeros((h, w), F32)
        PLb, _ = self.bone.transform(*HX[0], normals=False)
        PRf, _ = self.flesh.transform(*HX[1], normals=False)
        for P, img, wt in ((PL, soft, self.w_soft), (PRf, soft, self.w_soft),
                           (PLb, bone, self.w_bone), (PR, bone, self.w_bone)):
            x, y, _z = self.project(P)
            accumulate(img, x, y, wt)
        from ..engine import raster as rs
        soft = rs.box_blur(soft, 1)
        bone = rs.box_blur(bone, 1) * 0.5 + bone * 0.5
        return (1.0 - np.exp(-(soft + bone))).astype(F32) * F32(0.95)

    # ----------------------------------------------------------------- arc
    def arc_flicker(self, st):
        k = int(math.floor(st["t"] * 15.0))
        return 0.55 + 0.45 * mx.hash01("manus-arc", k)

    def draw_arc(self, f, st, tipL, tipR, fl):
        a = st["arc"]
        if a < 0.02:
            return
        from ..engine import raster as rs
        k = int(math.floor(st["t"] * 15.0))
        rng = np.random.default_rng(k * 7919 + 13)
        A_ = np.array(self.project1(tipL), F32)
        B_ = np.array(self.project1(tipR), F32)
        img = np.zeros_like(f.lum)
        if a < 0.55 or rng.random() > a + 0.15:
            # streamers reaching out from both fingertips
            reach = 0.18 + 0.4 * a
            for P0, P1 in ((A_, B_), (B_, A_)):
                end = P0 + (P1 - P0) * reach + rng.standard_normal(2).astype(F32) * 2.0
                pts = bolt(rng, P0, end, depth=3, rough=0.35)
                rs.lines(img, *_segs(pts), v=0.9 * fl, mode="max")
        else:
            pts = bolt(rng, A_, B_, depth=5)
            rs.lines(img, *_segs(pts), v=1.5 * fl, mode="max")
            L = float(np.hypot(*(B_ - A_)))
            for _ in range(int(rng.integers(1, 4))):
                i = int(rng.integers(5, len(pts) - 5))
                d = (B_ - A_) / max(L, 1e-3)
                ang = rng.uniform(0.4, 1.0) * (1 if rng.random() < 0.5 else -1)
                c, s_ = math.cos(ang), math.sin(ang)
                d = np.array([d[0] * c - d[1] * s_, d[0] * s_ + d[1] * c], F32)
                end = pts[i] + d * L * rng.uniform(0.15, 0.4)
                br = bolt(rng, pts[i], end, depth=3, rough=0.3)
                rs.lines(img, *_segs(br), v=0.7 * fl, mode="max")
        glow = rs.blur(img, 2.0)
        f.lum += (img + glow * 1.6) * F32(min(1.0, a * 1.5))
        for P in (A_, B_):
            rs.glow(f.lum, float(P[0]), float(P[1]), 1.2 * self.s * 0.5, v=0.5 * a * fl)

    # ------------------------------------------------------------- captions
    def captions(self, f, st):
        cols, rows = f.cols, f.rows
        a = st["label"]
        if a < 0.05 or rows < 14 or cols < 40:
            return
        ink = 0.62 * a
        left, right = "MANUS SINISTRA", "MANUS DEXTRA"
        if cols >= 96:
            left, right = " ".join(left), " ".join(right)
        row = rows - 5
        f.text(cols * 0.25, row, left, ink=ink, align="center")
        f.text(cols * 0.75, row, right, ink=ink, align="center")
        f.text(cols * 0.25, row + 1, "caro", ink=ink * 0.7, align="center")
        f.text(cols * 0.75, row + 1, "ossa", ink=ink * 0.7, align="center")
        if st["arc"] > 0.05 and rows >= 20:
            f.text(cols * 0.5, 2, "K I N D R E D", ink=0.7 * st["arc"], align="center")
