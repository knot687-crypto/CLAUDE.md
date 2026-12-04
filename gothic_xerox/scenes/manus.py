"""Plate II -- MANUS: kindred hands.

Two hands reach for each other across the dark, index fingertips almost
touching -- the Creation-of-Adam gesture.  They are mirror twins built from
one anatomical model: the left hand (MANUS SINISTRA, *caro*) is living flesh,
the right (MANUS DEXTRA, *ossa*) its skeletal kin.  Life and death as kin --
a quiet nod to the twin essences of "Kindred", without borrowing any art.

Storyboard (40 s loop, seamless through darkness)
    0 - 6 s   EMERGENCE.  Darkness.  The rim light draws both silhouettes
              first -- contours in light, like an engraver's outline -- then
              the volume develops in irregular patches, as toner coming up
              on a copy.  The hands start ~10 cm apart.
    1 - 16 s  APPROACH.  They glide together (ease in/out); every finger
              breathes on its own slow period; the index straightens as the
              gap closes.  MANUS SINISTRA / MANUS DEXTRA captions fade in.
   13 - 18 s  STREAMERS.  Short jagged sparks reach out from both fingertips.
   18 - 27 s  THE ARC.  A flickering, branching bolt (re-dealt at 15 Hz)
              jumps the ~3 cm gap; its light rakes the fingertips; around
              both tips the flesh turns translucent (transillumination): the
              living fingertip shows its phalanx, the bone its ghost of skin.
              "K I N D R E D" glows at the head of the plate.
   27 - 39 s  PARTING.  The arc sputters out; the hands drift apart and roll
              ~16 degrees to show their depth; engraving-style callouts name
              the anatomy (PHALANGES, OSSA CARPI, POLLEX, DIGITUS INDEX).
   34 - 40 s  FADE.  The volume sinks first, the rim lingers, then darkness.

Scan bar (every pass of the copier lamp)
    Under and just behind the bar the two natures swap: the flesh hand
    becomes a radiograph -- its bones drawn exactly like the skeletal twin
    inside a faint film of soft tissue -- and the skeleton is clothed in the
    same ghost of flesh.  Under the bar both hands are the same image.  The
    reveal has a soft leading edge and a phosphor-like trail (~0.4 s); the
    film is pre-divided by the lamp's gain so the radiograph stays legible
    next to the blown-out core.

Technique
    * _manus_anatomy: measured adult proportions; 17-bone kinematic skeleton
      (forearm, wrist, thumb CMC/MCP/IP, MCP/PIP/DIP per finger); flesh is a
      smooth union of round cones (fingers, metacarpal columns), ellipsoids
      (palm pad, thenar, hypothenar) and knuckle bumps; bones are separate
      SDFs (waisted shafts, bulbous epiphyses, 8 carpals, radius, ulna).
      Both are sampled once into shuffled point clouds with normals, baked
      AO and two-bone skinning weights (class-level cache, ~0.3 s).
    * The left hand is the mirror image (x -> -x) of a posed right hand:
      one model, two twins.  Joint angles drive the pose; the root is placed
      so the index tip lands exactly on its side of the gap.
    * Per frame: forward kinematics (17 bones/hand) folded with mirror and
      camera into per-bone 3x4 transforms; clouds are grouped by bone, so
      rigid (bones) and linear-blend (flesh) skinning are a few small
      matmuls.  Back faces are culled.
    * zsplat_fast: one np.minimum.at over packed (depth << 21 | id) keys does
      the depth test and the owner lookup (~8x raster.zsplat); 3x3 stamps
      for sparse flesh, 2x2 for bone; pinholes (empty or "far surface seen
      through a gap") are closed from the nearest neighbour.
    * Shading: top/back key light quantised into 4 toon bands (engraving
      bands), baked AO, fresnel rim; occlusion contours from depth jumps are
      inked bright on the near side and dark on the far side, which is what
      separates overlapping fingers at terminal resolution.
    * Arc: midpoint-displacement bolt + branches, rasterised in a small
      window with a box-blur glow; also a point light on the hands.
    * All image passes run on the subject's bounding box; X-ray work is
      limited to bones whose bounding spheres project into the reveal.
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


def zsplat_fast(layers, w, h):
    """Depth-tested point splat of several ``(x, y, z, size)`` layers.

    One ``np.minimum.at`` over packed (depth << 21 | point id) int64 keys does
    the depth test *and* the owner lookup (~8x faster than raster.zsplat);
    each layer stamps its points as ``size`` x ``size`` blocks.  Point ids
    run through the layers in order.  Returns ``(owner, depth)`` images
    (owner -1 / depth inf where empty)."""
    own = np.full(h * w, -1, dtype=np.int64)
    dep = np.full(h * w, np.inf, dtype=F32)
    idx_l, key_l = [], []
    base = 0
    for x, y, z, size in layers:
        n = x.size
        if n:
            ox, oy = _stamp_offsets(size)
            xs = (np.floor(x).astype(np.int64)[:, None] + ox[None, :]).reshape(-1)
            ys = (np.floor(y).astype(np.int64)[:, None] + oy[None, :]).reshape(-1)
            zq = (np.clip(z, 0.0, 250.0) * F32(1 << 24)).astype(np.int64)
            key = np.repeat((zq << IDBITS) | np.arange(base, base + n, dtype=np.int64), size * size)
            ok = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
            idx_l.append((ys * w + xs)[ok])
            key_l.append(key[ok])
        base += n
    if not idx_l:
        return own.reshape(h, w), dep.reshape(h, w)
    zb = np.full(h * w, MAXKEY, dtype=np.int64)
    np.minimum.at(zb, np.concatenate(idx_l), np.concatenate(key_l))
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


def fill_holes(own, dep, thr=0.7):
    """Close pinholes of a splatted layer in place: a pixel that is empty, or
    that shows a surface ``thr`` deeper than >= 3 of its 4 neighbours (a far
    surface seen through a gap in the near one), takes the nearest
    neighbour's point."""
    best_d = np.full(dep.shape, np.inf, F32)
    best_o = np.full(own.shape, -1, np.int64)
    cnt = np.zeros(own.shape, np.int8)
    lim = np.where(np.isfinite(dep), dep - thr, F32(1e30))
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        d = _shifted(dep, dx, dy, np.inf)
        cnt += d < lim
        b = d < best_d
        best_d[b] = d[b]
        best_o[b] = _shifted(own, dx, dy, -1)[b]
    hole = cnt >= 3
    own[hole] = best_o[hole]
    dep[hole] = best_d[hole]
    return own, dep


def depth_edges(dep, thr):
    """Occlusion contours inside the silhouette: ``(near, far)`` masks of the
    pixels on the near / far side of every depth jump larger than ``thr``.
    The near side is inked bright (an engraver's contour in negative), the
    far side dark (the gap that separates overlapping fingers)."""
    fin = np.isfinite(dep)
    d = np.where(fin, dep, F32(0))
    near = np.zeros(dep.shape, bool)
    far = np.zeros(dep.shape, bool)
    for a, b, fa, fb, sa, sb in (
            (d[:, :-1], d[:, 1:], fin[:, :-1], fin[:, 1:], np.s_[:, :-1], np.s_[:, 1:]),
            (d[:-1], d[1:], fin[:-1], fin[1:], np.s_[:-1], np.s_[1:])):
        j = fa & fb & (np.abs(a - b) > thr)
        ab = j & (a > b)
        ba = j & (b > a)
        far[sa] |= ab
        near[sb] |= ab
        far[sb] |= ba
        near[sa] |= ba
    return near, far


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
        # rest-space bounding sphere of every bone group (for screen-space culling)
        self.sph = np.zeros((NK, 4), F32)
        for k, a, e in groups:
            c = self.P[a:e].mean(0)
            self.sph[k, :3] = c
            self.sph[k, 3] = np.sqrt(((self.P[a:e] - c) ** 2).sum(1).max())
        self.blend = None
        if b2 is not None:
            b2, w2 = b2[sel], w2[sel]
            J = np.flatnonzero((w2 > 1e-3) & (b2 != self.b1))
            J = J[np.argsort(b2[J], kind="stable")]
            bj = b2[J]
            bb = np.searchsorted(bj, np.arange(NK + 1))
            g2 = [(k, int(bb[k]), int(bb[k + 1])) for k in range(NK) if bb[k + 1] > bb[k]]
            self.blend = (J, w2[J][:, None].astype(F32), np.ascontiguousarray(self.P[J]), g2)

    def subset(self, R, T, keep, normals=True):
        """Rigid transform of the groups whose bone is in ``keep`` only
        (no blending).  Returns (P, N, ao)."""
        gs = [g for g in self.groups if g[0] in keep]
        if not gs:
            z = np.zeros((0, 3), F32)
            return z, z, np.zeros(0, F32)
        P = np.concatenate([self.P[a:e] @ R[k].T + T[k] for k, a, e in gs])
        N = np.concatenate([self.N[a:e] @ R[k].T for k, a, e in gs]) if normals else None
        ao = np.concatenate([self.ao[a:e] for k, a, e in gs])
        return P.astype(F32), N, ao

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


def _dev_field(w, h, scale):
    """Low-frequency threshold field in [0, 1] for the emergence ("toner
    developing") reveal: interference of 1-D value noises along x, y and both
    diagonals -- organic enough, and ~50x cheaper than a 2-D fbm."""
    xs = np.arange(w)
    ys = np.arange(h)
    k = np.arange(w + h, dtype=F32)
    d1 = nz.value1(k / F32(scale * 0.9), seed=11)
    d2 = nz.value1(k / F32(scale * 0.7), seed=12)
    n = (d1[ys[:, None] + xs[None, :]] + d2[xs[None, :] - ys[:, None] + (h - 1)]
         + 0.6 * nz.value1(xs / F32(scale * 0.45), seed=13)[None, :]
         + 0.6 * nz.value1(ys / F32(scale * 0.45), seed=14)[:, None])
    n = n - n.min()
    return (n / max(float(n.max()), 1e-6)).astype(F32)


# ------------------------------------------------------------- the arc
def bolt(rng, a, b, depth=5, rough=0.16):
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


def _bbox(xs, ys, w, h, pad):
    """Integer pixel box covering all coordinates (+pad), clipped; None if empty."""
    xs = [x for x in xs if x.size]
    ys = [y for y in ys if y.size]
    if not xs:
        return None
    x0 = max(int(min(float(x.min()) for x in xs)) - pad, 0)
    x1 = min(int(max(float(x.max()) for x in xs)) + pad + 1, w)
    y0 = max(int(min(float(y.min()) for y in ys)) - pad, 0)
    y1 = min(int(max(float(y.max()) for y in ys)) + pad + 1, h)
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None
    return x0, y0, x1, y1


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

    ELEV = 0.42      # camera elevation (rad)
    TILT = 5.0       # forearms decline towards the touching fingertips (deg)
    _MODEL = None    # class-level cache of the anatomy point clouds

    @classmethod
    def model(cls):
        if cls._MODEL is None:
            cls._MODEL = A.HandModel()
        return cls._MODEL

    _CLOUDS = {}     # (kind, fraction) -> Cloud, shared by every instance / size

    @classmethod
    def cloud(cls, kind, frac):
        c = cls._CLOUDS.get((kind, frac))
        if c is None:
            m = cls.model()
            if kind == "f":
                c = Cloud(m.fP, m.fN, m.fao, m.fb1, m.fb2, m.fw2, frac=frac)
            else:
                c = Cloud(m.bP, m.bN, m.bao, m.bk, frac=frac)
            cls._CLOUDS[(kind, frac)] = c
        return c

    # ----------------------------------------------------------------- setup
    def setup(self, f):
        m = self.model()
        w, h = f.w, f.h
        self.rig = Rig(m.sk)
        s = min(w / 27.0, h / 12.0)          # px per cm at the subject plane
        self.s = s
        self.D = 75.0
        self.fpx = s * self.D
        self.cx, self.cy = w * 0.5, h * 0.62
        eye = self.D * np.array([0.0, math.sin(self.ELEV), math.cos(self.ELEV)])
        cam = mx.Camera(eye=eye, target=(0.0, 0.0, 0.0))
        self.V = cam.R.astype(np.float64)
        self.eye = eye
        self.Lkey = (self.V @ mx.normalize(np.array([0.0, 0.9, -0.12]))).astype(F32)
        # point budgets: aim for ~1 px between points on screen (fractions
        # rounded up to quarters so clouds are shared between sizes)
        sf, sb = s * m.f_spacing, s * m.b_spacing
        frac_f = math.ceil(min(max(sf * sf, 0.25), 1.0) * 4.0) / 4.0
        frac_b = math.ceil(min(max(sb * sb, 0.25), 1.0) * 4.0) / 4.0
        self.flesh = self.cloud("f", frac_f)
        self.bone = self.cloud("b", frac_b)
        ef, eb = sf / math.sqrt(frac_f), sb / math.sqrt(frac_b)
        self.size_f = 2 if ef < 1.15 else 3
        self.size_b = 2 if eb < 1.5 else 3
        # radiograph weights: face-on soft tissue ~0.25, bone ~0.9 film units
        self.w_soft = 0.08 * ef * ef
        self.w_bone = 0.22 * eb * eb
        # emergence ("developing toner") threshold field
        self.dev = _dev_field(w, h, w * 0.16)
        self.u = ((np.arange(w, dtype=F32) + 0.5) / w)

    # -------------------------------------------------------------- timeline
    def state(self, t):
        p = t % LOOP
        st = {"p": p, "t": t}
        st["light"] = _ss(0.8, 6.5, p) * (1.0 - _ss(34.5, 39.2, p))
        st["rim"] = _ss(0.0, 3.8, p) * (1.0 - _ss(36.0, 39.8, p))
        appr = _ease((p - 1.0) / 15.0)
        part = _ease((p - 27.5) / 12.0)
        breath = math.sin(p / LOOP * math.tau * 5.0)
        st["gap"] = 10.5 - 7.4 * appr + 7.4 * part + 0.22 * breath * appr * (1 - part)
        st["arc"] = _ss(13.5, 18.0, p) * (1.0 - _ss(26.0, 29.0, p))
        st["reach"] = appr * (1 - part)
        st["yaw"] = math.radians(9.0 + 3.0 * math.sin(p / LOOP * math.tau * 2.0))
        st["roll"] = math.radians(-28.0 + 16.0 * math.sin(math.pi * _ss(27.0, 39.0, p)))
        st["label"] = _ss(5.0, 8.0, p) * (1.0 - _ss(33.0, 36.0, p))
        st["anat"] = _ss(28.5, 30.0, p) * (1.0 - _ss(34.0, 35.5, p))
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
            "index_prox": (6.0 - 5.0 * r + 2.0 * b(6), -3.0),
            "index_mid": (8.0 - 6.0 * r + 2.0 * b(6), 0.0),
            "index_dist": (6.0 - 4.0 * r + 2.0 * b(6), 0.0),
            "middle_prox": (14.0 + 3.0 * b(5), 1.0),
            "middle_mid": (22.0 + 4.0 * b(5), 0.0),
            "middle_dist": (12.0 + 3.0 * b(5), 0.0),
            "ring_prox": (20.0 + 3.0 * b(4), 4.0),
            "ring_mid": (30.0 + 4.0 * b(4), 0.0),
            "ring_dist": (16.0 + 3.0 * b(4), 0.0),
            "pinky_prox": (26.0 + 3.0 * b(3), 8.0),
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

    def bones_in(self, X, cloud, x0, x1, y0=None, y1=None):
        """Kinematic bones whose bounding sphere projects into the box."""
        R, T = X
        c = np.einsum("kij,kj->ki", R, cloud.sph[:, :3]) + T
        z = np.maximum(c[:, 2], 1.0)
        px = self.cx + c[:, 0] * self.fpx / z
        py = self.cy - c[:, 1] * self.fpx / z
        r = cloud.sph[:, 3] * self.fpx / z + 2.0
        ok = (px + r > x0) & (px - r < x1) & (cloud.sph[:, 3] > 0)
        if y0 is not None:
            ok &= (py + r > y0) & (py - r < y1)
        return set(np.flatnonzero(ok).tolist())

    def project(self, P):
        z = np.maximum(P[:, 2], 1.0)
        iz = self.fpx / z
        return self.cx + P[:, 0] * iz, self.cy - P[:, 1] * iz, z

    def project1(self, p):
        iz = self.fpx / max(float(p[2]), 1.0)
        return self.cx + float(p[0]) * iz, self.cy - float(p[1]) * iz

    # ------------------------------------------------------------------ draw
    def shade(self, P, N, ao, alb, arc_c, arc_i):
        fac = -N[:, 2]
        keep = np.flatnonzero(fac > -0.08)
        P, N, ao, fac = P[keep], N[keep], ao[keep], fac[keep]
        ndl = np.clip(N @ self.Lkey, 0.0, 1.0)
        dif = 0.55 * ndl + 0.45 * (np.floor(ndl * 4.0 + 0.5) * 0.25)
        body = alb * (0.05 + 0.95 * dif) * (0.35 + 0.65 * ao)
        if arc_i > 0.0:
            l = arc_c[None, :] - P
            d2 = (l * l).sum(1) + 1e-3
            na = (N * l).sum(1) / np.sqrt(d2)
            body = body + arc_i * np.clip(na, 0.0, 1.0) / (1.0 + d2 * (1.0 / 9.0))
        rim = (1.0 - np.clip(fac, 0.0, 1.0)) ** 3
        x, y, z = self.project(P)
        return x, y, z, body.astype(F32), rim.astype(F32)

    def render(self, f, t):
        st = self.state(t)
        h, w = f.h, f.w
        sk = self.rig.sk
        HX = [self.hand_xform(st, 0), self.hand_xform(st, 1)]
        tipL = self.joint_cam(HX[0], "index_dist", sk.joint["index"]["tipf"])
        tipR = self.joint_cam(HX[1], "index_dist", sk.joint["index"]["tipb"])
        fl = self.arc_flicker(st)
        arc_i = 1.6 * st["arc"] * fl
        arc_c = (tipL + tipR) * 0.5
        PL, NL = self.flesh.transform(*HX[0])
        PR, NR = self.bone.transform(*HX[1])
        xL, yL, zL, bL, rL = self.shade(PL, NL, self.flesh.ao, 0.4, arc_c, arc_i)
        xR, yR, zR, bR, rR = self.shade(PR, NR, self.bone.ao, 0.6, arc_c, arc_i)
        self._rsh = (xR, yR, zR, bR, rR)
        self.arc_c, self.arc_i = arc_c, arc_i
        self.hand_x = ((float(xL.min(initial=w)), float(xL.max(initial=0))),
                       (float(xR.min(initial=w)), float(xR.max(initial=0))))
        box = _bbox((xL, xR), (yL, yR), w, h, 3)
        if box is not None:
            x0, y0, x1, y1 = box
            cw, ch = x1 - x0, y1 - y0
            own, dep = zsplat_fast([(xL - x0, yL - y0, zL, self.size_f), (xR - x0, yR - y0, zR, self.size_b)],
                                   cw, ch)
            own, dep = fill_holes(own, dep)
            body = np.concatenate([bL, bR])
            rim = np.concatenate([rL, rR])
            cov = own >= 0
            o = np.where(cov, own, 0)
            light = st["light"]
            rk = F32(0.95 * st["rim"])
            if light < 0.999:
                e = light * 1.35 - 0.05
                m = np.clip((e - self.dev[y0:y1, x0:x1]) * 4.0 + 0.5, 0.0, 1.0) * F32(light)
                img = body[o] * m + rim[o] * rk
            else:
                img = body[o] + rim[o] * rk
            img[~cov] = 0.0
            near, far = depth_edges(dep, 0.7)
            img[far] *= 0.1
            img[near] = np.maximum(img[near], 0.75 * st["rim"])
            f.lum[y0:y1, x0:x1] = img
        self._anchors = {}
        if st["anat"] > 0.05:
            J = sk.joint
            for key, X, bone, pt in (
                    ("PHALANGES", HX[1], "middle_mid", (J["middle"]["pip"] + J["middle"]["dip"]) * 0.5),
                    ("OSSA CARPI", HX[1], "hand", (2.05, 0.14, -0.20)),
                    ("POLLEX", HX[0], "thumb_prox", J["thumb"]["ip"]),
                    ("DIGITUS INDEX", HX[0], "index_prox", J["index"]["pip"])):
                x, y = self.project1(self.joint_cam(X, bone, pt))
                self._anchors[key] = (x / f.sx, y / f.sy)
        self.xray(f, st, HX, PL, PR, (tipL, tipR), fl)
        self.draw_arc(f, st, tipL, tipR, fl)
        self.captions(f, st)

    # ---------------------------------------------------------------- X-ray
    def xray(self, f, st, HX, PL, PR, tips, fl):
        """Radiograph revealed under (and just behind) the scan bar, and
        around the fingertips while the arc burns: soft tissue as a faint
        additive film (brightest where the skin is seen edge-on), bones bright
        -- the flesh shows its skeleton, the skeleton its ghost of flesh."""
        h, w = f.h, f.w
        col = None
        b = f.bar
        if b is not None and b.active and b.strength > 0.01:
            d = self.u - F32(b.x)
            dd = d + F32(0.02)
            col = np.where(dd >= 0, np.exp(-0.5 * (dd / 0.025) ** 2), np.exp(dd / 0.22)).astype(F32)
            col *= F32(min(1.0, b.strength))
            core, halo = b.profiles(self.u)
            comp = (1.0 / (1.0 + 1.1 * core + 0.45 * halo)).astype(F32)  # undo the lamp gain on the film
            nzc = np.flatnonzero(col > 0.01)
            if nzc.size == 0:
                col = None
        a = st["arc"] * fl
        blobs = []
        if a > 0.02:
            sig = 1.5 * self.s
            for p in tips:
                x, y = self.project1(p)
                blobs.append((x, y, sig, 0.9 * a))
        if col is None and not blobs:
            return
        # region of interest: bar columns + fingertip windows
        rx0, rx1 = w, 0
        if col is not None:
            rx0, rx1 = int(nzc[0]), int(nzc[-1]) + 1
        for x, y, sig, _ in blobs:
            rx0, rx1 = min(rx0, int(x - 3 * sig)), max(rx1, int(x + 3 * sig) + 1)
        rx0, rx1 = max(rx0, 0), min(rx1, w)
        (l0, l1), (r0, r1) = self.hand_x
        pad = 1.2 * self.s
        useL = l1 + pad > rx0 and l0 - pad < rx1
        useR = r1 + pad > rx0 and r0 - pad < rx1
        soft, bones = [], []
        if blobs and col is None:
            ry0 = max(int(min(b_[1] - 3 * b_[2] for b_ in blobs)), 0)
            ry1 = min(int(max(b_[1] + 3 * b_[2] for b_ in blobs)) + 1, h)
        else:
            ry0, ry1 = None, None
        if useL:
            keep = self.bones_in(HX[0], self.bone, rx0, rx1, ry0, ry1)
            PLb, NLb, aoLb = self.bone.subset(*HX[0], keep)
            bones.append(self.shade(PLb, NLb, aoLb, 0.6, self.arc_c, self.arc_i))
            soft.append(PL)
        if useR:
            keep = self.bones_in(HX[1], self.flesh, rx0, rx1, ry0, ry1)
            PRf, _, _ = self.flesh.subset(*HX[1], keep, normals=False)
            bones.append(self._rsh)
            soft.append(PRf)
        if not soft:
            return
        sp = [self.project(P) for P in soft]
        box = _bbox([q[0] for q in sp] + [q[0] for q in bones], [q[1] for q in sp] + [q[1] for q in bones],
                    w, h, 3)
        if box is None:
            return
        x0, y0, x1, y1 = box
        x0, x1 = max(x0, rx0), min(x1, rx1)
        if x1 - x0 < 2:
            return
        cw, ch = x1 - x0, y1 - y0
        # ghost flesh: additive film, brightest where the skin is seen edge-on
        acc = np.zeros((ch, cw), F32)
        for x, y, _z in sp:
            accumulate(acc, x - x0, y - y0, self.w_soft)
        from ..engine import raster as rs
        film = (1.0 - np.exp(-rs.box_blur(acc, 1))) * F32(0.6)
        # bones drawn exactly like the skeletal twin
        bsel = []
        for q in bones:
            m = (q[0] >= x0 - 2) & (q[0] < x1 + 2) & (q[1] >= y0 - 2) & (q[1] < y1 + 2)
            bsel.append(tuple(a[m] for a in q))
        own, dep = zsplat_fast([(q[0] - x0, q[1] - y0, q[2], self.size_b) for q in bsel], cw, ch)
        own, dep = fill_holes(own, dep)
        body = np.concatenate([q[3] for q in bsel])
        rim = np.concatenate([q[4] for q in bsel])
        cov = own >= 0
        o = np.where(cov, own, 0)
        img = body[o] + rim[o] * F32(0.95)
        img[~cov] = 0.0
        near, far = depth_edges(dep, 0.7)
        img[far] *= 0.1
        img[near] = np.maximum(img[near], 0.75)
        xr = img + film * (1.0 - 0.5 * cov)
        rv = np.zeros((ch, cw), F32)
        if col is not None:
            rv += col[None, x0:x1]
        for x, y, sig, amp in blobs:
            gx = np.exp(-((np.arange(x0, x1, dtype=F32) + 0.5 - x) ** 2) / (2 * sig * sig))
            gy = np.exp(-((np.arange(y0, y1, dtype=F32) + 0.5 - y) ** 2) / (2 * sig * sig))
            np.maximum(rv, gy[:, None] * gx[None, :] * F32(amp), out=rv)
        light = F32(max(st["light"], 0.35))
        sub = f.lum[y0:y1, x0:x1]
        sub *= 1.0 - rv
        if col is not None:
            xr *= comp[None, x0:x1]
        sub += xr * rv * light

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
        strokes = []
        if a < 0.55 or rng.random() > a + 0.15:
            # streamers reaching out from both fingertips
            reach = 0.18 + 0.4 * a
            for P0, P1 in ((A_, B_), (B_, A_)):
                end = P0 + (P1 - P0) * reach + rng.standard_normal(2).astype(F32) * 2.0
                strokes.append((bolt(rng, P0, end, depth=3, rough=0.35), 0.9 * fl))
        else:
            pts = bolt(rng, A_, B_, depth=5)
            strokes.append((pts, 1.5 * fl))
            L = float(np.hypot(*(B_ - A_)))
            for _ in range(int(rng.integers(1, 4))):
                i = int(rng.integers(5, len(pts) - 5))
                d = (B_ - A_) / max(L, 1e-3)
                ang = rng.uniform(0.4, 1.0) * (1 if rng.random() < 0.5 else -1)
                c, s_ = math.cos(ang), math.sin(ang)
                d = np.array([d[0] * c - d[1] * s_, d[0] * s_ + d[1] * c], F32)
                end = pts[i] + d * L * rng.uniform(0.15, 0.4)
                strokes.append((bolt(rng, pts[i], end, depth=3, rough=0.3), 0.7 * fl))
        allp = np.concatenate([p for p, _ in strokes])
        box = _bbox([allp[:, 0]], [allp[:, 1]], f.w, f.h, 4)
        if box is None:
            return
        x0, y0, x1, y1 = box
        img = np.zeros((y1 - y0, x1 - x0), F32)
        off = np.array([x0, y0], F32)
        for pts, v in strokes:
            rs.lines(img, *_segs(pts - off), v=v, mode="max")
        glow = rs.box_blur(img, 1)
        f.lum[y0:y1, x0:x1] += (img + glow * 0.8) * F32(min(1.0, a * 1.5))
        for P in (A_, B_):
            rs.glow(f.lum, float(P[0]), float(P[1]), 0.35 * self.s, v=0.35 * a * fl)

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
        an = st["anat"]
        if an > 0.05 and rows >= 24 and cols >= 90:
            # label offsets from the anchor (cells), into the empty space below the hands
            offs = {"PHALANGES": (8, 8), "OSSA CARPI": (6, 10), "POLLEX": (-12, 6), "DIGITUS INDEX": (-6, 9)}
            for key, (ax, ay) in self._anchors.items():
                if not (1 <= ax < cols - 1 and 2 <= ay < rows - 3):
                    continue
                dx, dy = offs[key]
                ty = int(min(max(ay + dy, 2), rows - 7))
                tx = ax + dx
                if dx > 0:
                    tx = min(tx, cols - len(key) - 2)
                else:
                    tx = max(tx, len(key) + 1)
                f.leader(ax, ay, tx, ty, key, ink=0.62 * an)
        if st["arc"] > 0.05 and rows >= 20:
            f.text(cols * 0.5, 2, "K I N D R E D", ink=0.7 * st["arc"], align="center")
