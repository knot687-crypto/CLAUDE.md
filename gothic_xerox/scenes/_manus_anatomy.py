"""Anatomy for Plate II -- MANUS.

A right hand built from measured adult proportions (centimetres): a
kinematic skeleton, the flesh as a smooth-union signed distance field, the
bones as separate SDFs, and the code that turns both into point clouds with
normals, baked ambient occlusion and linear-blend-skinning weights.

Local frame of the right hand
    +X distal (towards the finger tips)
    +Y dorsal (back of the hand)
    +Z ulnar  (little-finger side) -- the thumb lies on the -Z (radial) side
    origin: centre of the radiocarpal (wrist) joint

The left hand of the plate is the mirror image (world x -> -x) of a posed
right hand, so one model serves both kindred twins.

Proportions (adult, ~19 cm hand length): metacarpals II-V 6.5/6.5/6.2/5.8,
proximal phalanges 4.0/4.5/4.2/3.3, middle 2.3/2.8/2.6/1.8, distal
1.8/1.9/1.9/1.6; thumb metacarpal 4.6, phalanges 3.2/2.3.  Eight carpals in
two rows, radius and ulna.  Joint spaces are slightly exaggerated (2 mm) so
the skeleton reads as articulated bones at terminal resolution.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import sdf as S

F32 = np.float32
BIG = F32(1e3)

FINGERS = ("index", "middle", "ring", "pinky")

# -------------------------------------------------------------- the skeleton
# metacarpal bases (CMC joints) and heads (knuckles, MCP joints)
META = {
    "index": ((2.95, 0.10, -1.05), (9.35, -0.05, -2.05)),
    "middle": ((3.05, 0.20, -0.15), (9.55, 0.15, -0.20)),
    "ring": ((2.90, 0.10, 0.75), (9.05, 0.00, 1.55)),
    "pinky": ((2.70, -0.10, 1.55), (8.30, -0.35, 3.15)),
}
PHALANX = {"index": (4.0, 2.3, 1.8), "middle": (4.5, 2.8, 1.9), "ring": (4.2, 2.6, 1.9), "pinky": (3.3, 1.8, 1.6)}
# rest-pose finger directions in the palm plane (deg, + = ulnar).  Spread a
# little wider than natural so neighbouring fingers stay separate in the SDF;
# the animation pose adducts them.
REST_SPREAD = {"index": -9.0, "middle": -1.5, "ring": 7.5, "pinky": 15.0}

THUMB_CMC = (2.05, -0.80, -2.05)
THUMB_DIR = (0.80, -0.36, -0.48)
THUMB_META_LEN = 4.6
THUMB_PHAL = (3.2, 2.3)
TIP_PAD = 0.38  # fingertip pulp beyond the distal phalanx (cm)

# flesh radii: (MCP, PIP, DIP, tip) per finger; thumb: (CMC, MCP, IP, tip)
FLESH_R = {
    "index": (0.94, 0.84, 0.74, 0.63),
    "middle": (0.97, 0.87, 0.77, 0.65),
    "ring": (0.91, 0.81, 0.72, 0.61),
    "pinky": (0.81, 0.71, 0.63, 0.54),
}
THUMB_FLESH_R = (1.18, 1.00, 0.90, 0.75)

# bone radii (base, waist, head) per phalanx row and metacarpal
BONE_R = {
    "meta": {"index": (0.50, 0.33, 0.54), "middle": (0.50, 0.33, 0.55), "ring": (0.44, 0.29, 0.48),
             "pinky": (0.42, 0.27, 0.44)},
    "prox": {"index": (0.42, 0.26, 0.34), "middle": (0.43, 0.27, 0.35), "ring": (0.41, 0.26, 0.33),
             "pinky": (0.36, 0.22, 0.29)},
    "mid": {"index": (0.33, 0.21, 0.27), "middle": (0.34, 0.22, 0.28), "ring": (0.33, 0.21, 0.27),
            "pinky": (0.28, 0.18, 0.23)},
    "dist": {"index": (0.29, 0.16, 0.22), "middle": (0.30, 0.17, 0.23), "ring": (0.29, 0.16, 0.22),
             "pinky": (0.25, 0.14, 0.19)},
}
THUMB_BONE_R = {"meta": (0.52, 0.34, 0.47), "prox": (0.45, 0.29, 0.36), "dist": (0.36, 0.21, 0.27)}
GAP = 0.11  # half joint-space per side (cm)

# kinematic bones -------------------------------------------------------------
KIN = ["forearm", "hand", "thumb_meta", "thumb_prox", "thumb_dist"]
for _f in FINGERS:
    KIN += [_f + "_prox", _f + "_mid", _f + "_dist"]
KID = {n: i for i, n in enumerate(KIN)}
NKIN = len(KIN)


def _a(v):
    return np.asarray(v, dtype=F32)


def _unit(v):
    v = _a(v)
    return v / np.float32(np.linalg.norm(v))


class Skeleton:
    """Rest-pose joints and the kinematic tree."""

    def __init__(self):
        Y = _a((0, 1, 0))
        self.joint = {}
        self.dir = {}
        for f in FINGERS:
            base, head = (_a(p) for p in META[f])
            ph = math.radians(REST_SPREAD[f])
            d = _unit((math.cos(ph), 0.0, math.sin(ph)))
            lp, lm, ld = PHALANX[f]
            mcp = head
            pip = mcp + d * lp
            dip = pip + d * lm
            tipb = dip + d * ld
            self.joint[f] = dict(cmc=base, mcp=mcp, pip=pip, dip=dip, tipb=tipb, tipf=tipb + d * TIP_PAD)
            self.dir[f] = d
        d1 = _unit(THUMB_DIR)
        cmc = _a(THUMB_CMC)
        mcp = cmc + d1 * THUMB_META_LEN
        ip = mcp + d1 * THUMB_PHAL[0]
        tipb = ip + d1 * THUMB_PHAL[1]
        self.joint["thumb"] = dict(cmc=cmc, mcp=mcp, ip=ip, tipb=tipb, tipf=tipb + d1 * TIP_PAD)
        self.dir["thumb"] = d1
        # thumb "dorsal" (nail) direction: mostly radial, a little dorsal
        td = _a((0.0, 0.42, -0.91))
        td = _unit(td - d1 * np.float32(td @ d1))
        self.thumb_dorsal = td

        # pivots, parents, flexion / spread axes for every kinematic bone
        self.pivot = np.zeros((NKIN, 3), F32)
        self.parent = np.full(NKIN, -1, np.int64)
        self.flex_axis = np.zeros((NKIN, 3), F32)
        self.spread_axis = np.zeros((NKIN, 3), F32)
        self.parent[KID["hand"]] = KID["forearm"]
        self.flex_axis[KID["hand"]] = _unit(np.cross(Y, _a((1, 0, 0))))  # wrist flexion -> palmar
        self.spread_axis[KID["hand"]] = -Y  # + = ulnar deviation
        j = self.joint["thumb"]
        tflex = _unit(np.cross(self.thumb_dorsal, d1))
        for name, piv, par in (("thumb_meta", j["cmc"], "hand"), ("thumb_prox", j["mcp"], "thumb_meta"),
                               ("thumb_dist", j["ip"], "thumb_prox")):
            k = KID[name]
            self.pivot[k] = piv
            self.parent[k] = KID[par]
            self.flex_axis[k] = tflex
            self.spread_axis[k] = self.thumb_dorsal
        for f in FINGERS:
            j = self.joint[f]
            d = self.dir[f]
            fa = _unit(np.cross(Y, d))
            for seg, piv, par in (("_prox", j["mcp"], "hand"), ("_mid", j["pip"], f + "_prox"),
                                  ("_dist", j["dip"], f + "_mid")):
                k = KID[f + seg]
                self.pivot[k] = piv
                self.parent[k] = KID[par]
                self.flex_axis[k] = fa
                self.spread_axis[k] = -Y


# ----------------------------------------------------------- SDF primitives
class Prim:
    __slots__ = ("fn", "lo", "hi", "k")

    def __init__(self, fn, lo, hi, k):
        self.fn = fn
        self.lo = _a(lo)
        self.hi = _a(hi)
        self.k = float(k)


def _cone(a, b, ra, rb, k, scale_y=1.0):
    """Round cone a->b (radii ra, rb).  ``scale_y`` < 1 flattens it dorso-palmarly."""
    a = _a(a)
    b = _a(b)
    r = max(ra, rb)
    if scale_y != 1.0:
        sy = np.float32(scale_y)
        inv = _a((1.0, 1.0 / sy, 1.0))
        a2, b2 = a * inv, b * inv
        lo = np.minimum(a2, b2) - r
        hi = np.maximum(a2, b2) + r
        lo[1] *= sy
        hi[1] *= sy
        corr = min(1.0, float(sy) * 1.15)

        def fn(p, a2=a2, b2=b2, ra=ra, rb=rb, inv=inv, corr=corr):
            return S.sd_round_cone(p * inv, a2, b2, ra, rb) * corr

        return Prim(fn, lo, hi, k)
    lo = np.minimum(a, b) - r
    hi = np.maximum(a, b) + r
    if abs(ra - rb) < 1e-4:
        return Prim(lambda p, a=a, b=b, r=ra: S.sd_capsule(p, a, b, r), lo, hi, k)
    return Prim(lambda p, a=a, b=b, ra=ra, rb=rb: S.sd_round_cone(p, a, b, ra, rb), lo, hi, k)


def _ellipsoid(c, radii, k):
    c = _a(c)
    radii = _a(radii)
    return Prim(lambda p, c=c, r=radii: S.sd_ellipsoid(p, c, r), c - radii, c + radii, k)


def _sphere(c, r, k):
    c = _a(c)
    return Prim(lambda p, c=c, r=r: S.sd_sphere(p, c, r), c - r, c + r, k)


class Field:
    """Smooth union of primitives with bounding-box culling (fast in numpy)."""

    def __init__(self, prims, margin=0.35):
        self.prims = prims
        self.margin = margin

    def __call__(self, p):
        p = np.asarray(p, dtype=F32)
        d = np.full(p.shape[0], BIG, dtype=F32)
        px, py, pz = p[:, 0], p[:, 1], p[:, 2]
        for pr in self.prims:
            m = self.margin + pr.k
            lo, hi = pr.lo - m, pr.hi + m
            # cheap separable bbox cull: x first (most selective), then y/z on the survivors
            sel = np.flatnonzero((px >= lo[0]) & (px <= hi[0]))
            if sel.size == 0:
                continue
            qy, qz = py[sel], pz[sel]
            sel = sel[(qy >= lo[1]) & (qy <= hi[1]) & (qz >= lo[2]) & (qz <= hi[2])]
            if sel.size == 0:
                continue
            q = p[sel]
            di = pr.fn(q).astype(F32)
            a = d[sel]
            if pr.k <= 0:
                d[sel] = np.minimum(a, di)
            else:
                h = np.clip(0.5 + 0.5 * (di - a) / pr.k, 0.0, 1.0)
                d[sel] = di + (a - di) * h - pr.k * h * (1.0 - h)
        return d


def flesh_field(sk):
    J = sk.joint
    P = []
    # forearm (flattened dorso-palmarly) fading off towards the elbow
    P.append(_cone((-21.0, 0.35, 0.25), (-1.2, 0.0, 0.20), 3.05, 2.55, 0.0, scale_y=0.74))
    # wrist bridge across the carpus
    P.append(_cone((0.9, -0.25, -2.05), (0.9, -0.25, 2.05), 1.55, 1.55, 1.1))
    # palm: metacarpal columns, palmar pad, thenar & hypothenar eminences
    for f in FINGERS:
        base, head = (_a(p) for p in META[f])
        r_head = FLESH_R[f][0] + 0.06
        P.append(_cone(base + _a((-0.3, -0.15, 0)), head, 0.98, r_head, 0.85))
    P.append(_ellipsoid((5.4, -0.80, 0.45), (3.7, 0.78, 2.85), 0.9))
    P.append(_ellipsoid((3.75, -1.05, -2.0), (2.15, 1.10, 1.30), 0.8))
    P.append(_ellipsoid((4.7, -0.85, 2.6), (2.75, 0.88, 0.98), 0.8))
    # thumb metacarpal flesh
    j = J["thumb"]
    tr = THUMB_FLESH_R
    P.append(_cone(j["cmc"], j["mcp"], tr[0], tr[1], 0.75))
    # dorsal knuckle bumps
    for f in FINGERS:
        P.append(_sphere(J[f]["mcp"] + _a((-0.05, 0.32, 0)), FLESH_R[f][0] * 0.80, 0.35))
    # fingers
    for f in FINGERS:
        j = J[f]
        r = FLESH_R[f]
        d = sk.dir[f]
        tipc = j["tipf"] - d * r[3]
        P.append(_cone(j["mcp"], j["pip"], r[0], r[1], 0.45))
        P.append(_cone(j["pip"], j["dip"], r[1], r[2], 0.22))
        P.append(_cone(j["dip"], tipc, r[2], r[3], 0.18))
    j = J["thumb"]
    d1 = sk.dir["thumb"]
    P.append(_cone(j["mcp"], j["ip"], tr[1], tr[2], 0.35))
    P.append(_cone(j["ip"], j["tipf"] - d1 * tr[3], tr[2], tr[3], 0.2))
    return Field(P)


def _long_bone(j0, j1, radii, k=0.06):
    """Bone between two joints: flared base, waisted shaft, rounded head."""
    j0 = _a(j0)
    j1 = _a(j1)
    rb, rw, rh = radii
    d = _unit(j1 - j0)
    A = j0 + d * (GAP + rb)
    B = j1 - d * (GAP + rh)
    M = A + (B - A) * 0.48
    return Field([_cone(A, M, rb, rw, 0.0), _cone(M, B, rw, rh, k)], margin=0.2)


def bone_fields(sk):
    """List of (name, kinematic id, field) for every bone of the hand."""
    J = sk.joint
    out = []
    H = KID["hand"]
    FA = KID["forearm"]
    # forearm bones
    radius = Field([
        _ellipsoid((-0.75, 0.0, -0.80), (0.68, 0.72, 1.32), 0.0),
        _cone((-0.35, -0.05, -1.95), (-1.0, -0.02, -1.6), 0.24, 0.42, 0.25),
        _cone((-1.25, 0.0, -0.85), (-6.0, 0.08, -0.62), 0.78, 0.55, 0.45),
        _cone((-6.0, 0.08, -0.62), (-19.0, 0.25, -0.15), 0.55, 0.62, 0.1),
    ], margin=0.2)
    ulna = Field([
        _sphere((-0.95, 0.05, 1.30), 0.52, 0.0),
        _cone((-0.55, 0.18, 1.70), (-0.95, 0.12, 1.45), 0.18, 0.3, 0.2),
        _cone((-1.3, 0.05, 1.32), (-6.0, 0.10, 1.45), 0.46, 0.48, 0.35),
        _cone((-6.0, 0.10, 1.45), (-19.0, 0.3, 1.75), 0.48, 0.68, 0.1),
    ], margin=0.2)
    out += [("radius", FA, radius), ("ulna", FA, ulna)]
    # carpals: proximal row then distal row (ellipsoids, slightly shrunk for joint spaces)
    carpals = [
        ("scaphoid", (0.95, 0.02, -1.35), (0.68, 0.48, 0.52)),
        ("lunate", (0.78, 0.12, -0.25), (0.55, 0.50, 0.48)),
        ("triquetrum", (0.98, 0.02, 0.72), (0.50, 0.45, 0.44)),
        ("pisiform", (1.05, -0.62, 1.15), (0.30, 0.30, 0.30)),
        ("trapezium", (1.98, -0.38, -2.02), (0.50, 0.45, 0.50)),
        ("trapezoid", (2.18, 0.08, -1.18), (0.42, 0.42, 0.36)),
        ("capitate", (2.05, 0.14, -0.20), (0.80, 0.50, 0.46)),
        ("hamate", (2.02, 0.0, 0.84), (0.66, 0.46, 0.45)),
    ]
    for name, c, r in carpals:
        out.append((name, H, Field([_ellipsoid(c, r, 0.0)], margin=0.2)))
    out.append(("hamulus", H, Field([_sphere((2.25, -0.58, 1.08), 0.22, 0.0)], margin=0.2)))
    # metacarpals II-V and the finger phalanges
    for f in FINGERS:
        j = J[f]
        out.append(("meta_" + f, H, _long_bone(j["cmc"], j["mcp"], BONE_R["meta"][f])))
        out.append((f + "_prox", KID[f + "_prox"], _long_bone(j["mcp"], j["pip"], BONE_R["prox"][f])))
        out.append((f + "_mid", KID[f + "_mid"], _long_bone(j["pip"], j["dip"], BONE_R["mid"][f])))
        out.append((f + "_dist", KID[f + "_dist"], _long_bone(j["dip"], j["tipb"] + sk.dir[f] * (GAP + 0.02),
                                                             BONE_R["dist"][f])))
    j = J["thumb"]
    d1 = sk.dir["thumb"]
    out.append(("meta_thumb", KID["thumb_meta"], _long_bone(j["cmc"], j["mcp"], THUMB_BONE_R["meta"])))
    out.append(("thumb_prox", KID["thumb_prox"], _long_bone(j["mcp"], j["ip"], THUMB_BONE_R["prox"])))
    out.append(("thumb_dist", KID["thumb_dist"], _long_bone(j["ip"], j["tipb"] + d1 * (GAP + 0.02),
                                                           THUMB_BONE_R["dist"])))
    return out


# ------------------------------------------------------------------ binding
def _segments(sk):
    """Binding segments: (a, b, r_a, r_b, bone, parent_for_blend, child_for_blend, tau)."""
    J = sk.joint
    segs = []
    FA, H = KID["forearm"], KID["hand"]
    segs.append(((-21.0, 0.3, 0.25), (0.0, 0.0, 0.2), 2.9, 2.4, FA, -1, H, 1.6))
    segs.append(((0.0, 0.0, 0.2), (2.6, 0.1, -0.1), 2.2, 2.2, H, FA, -1, 1.6))
    for f in FINGERS:
        j = J[f]
        r = FLESH_R[f]
        segs.append((j["cmc"], j["mcp"], 1.0, r[0], H, -1, KID[f + "_prox"], 1.0))
        segs.append((j["mcp"], j["pip"], r[0], r[1], KID[f + "_prox"], H, KID[f + "_mid"], 0.8))
        segs.append((j["pip"], j["dip"], r[1], r[2], KID[f + "_mid"], KID[f + "_prox"], KID[f + "_dist"], 0.6))
        segs.append((j["dip"], j["tipf"], r[2], r[3], KID[f + "_dist"], KID[f + "_mid"], -1, 0.55))
    j = J["thumb"]
    tr = THUMB_FLESH_R
    segs.append((j["cmc"], j["mcp"], tr[0], tr[1], KID["thumb_meta"], H, KID["thumb_prox"], 1.6))
    segs.append((j["mcp"], j["ip"], tr[1], tr[2], KID["thumb_prox"], KID["thumb_meta"], KID["thumb_dist"], 0.8))
    segs.append((j["ip"], j["tipf"], tr[2], tr[3], KID["thumb_dist"], KID["thumb_prox"], -1, 0.6))
    return segs


def bind(points, sk):
    """Two-bone linear-blend weights: returns (b1, b2, w2) with w2 the weight of b2."""
    segs = _segments(sk)
    n = points.shape[0]
    ns = len(segs)
    dist = np.empty((n, ns), F32)
    spos = np.empty((n, ns), F32)
    lens = np.empty(ns, F32)
    for i, (a, b, ra, rb, *_rest) in enumerate(segs):
        a = _a(a)
        b = _a(b)
        ab = b - a
        L = float(np.linalg.norm(ab))
        lens[i] = L
        u = ab / L
        s = (points - a) @ u
        h = np.clip(s / L, 0.0, 1.0)
        q = a + (h[:, None] * ab)
        r = ra + (rb - ra) * h
        dist[:, i] = np.linalg.norm(points - q, axis=1) - r
        spos[:, i] = s
    prim = dist.argmin(1)
    b1 = np.array([segs[i][4] for i in range(ns)], np.int64)[prim]
    par = np.array([segs[i][5] for i in range(ns)], np.int64)[prim]
    chi = np.array([segs[i][6] for i in range(ns)], np.int64)[prim]
    tau = np.array([segs[i][7] for i in range(ns)], F32)[prim]
    s = spos[np.arange(n), prim]
    L = lens[prim]
    wp = np.where(par >= 0, np.clip(0.5 - 0.5 * s / tau, 0.0, 0.5), 0.0)
    wc = np.where(chi >= 0, np.clip(0.5 + 0.5 * (s - L) / tau, 0.0, 0.5), 0.0)
    use_p = wp >= wc
    b2 = np.where(use_p, par, chi)
    w2 = np.where(use_p, wp, wc).astype(F32)
    b2 = np.where(w2 > 0, b2, b1)
    return b1.astype(np.int64), b2.astype(np.int64), w2


# ---------------------------------------------------------------- sampling
def sample(field, lo, hi, spacing, rng, coarse=5, cand=2.0):
    """Fast surface sampler (fewer SDF evaluations than engine.sdf.sample_surface):
    coarse cell search, jittered candidates, Newton projection reusing normals,
    voxel thinning.  Returns (points, normals)."""
    lo = _a(lo)
    hi = _a(hi)
    cs = spacing * coarse
    n = [max(int(np.ceil((hi[i] - lo[i]) / cs)), 1) for i in range(3)]
    g = np.stack(np.meshgrid(*[np.arange(k) for k in n], indexing="ij"), -1).reshape(-1, 3)
    centres = lo + (g.astype(F32) + 0.5) * cs
    near = centres[np.abs(field(centres)) < cs * 0.87]
    if near.size == 0:
        return np.zeros((0, 3), F32), np.zeros((0, 3), F32)
    per = max(int(cand * coarse * coarse), 8)
    pts = np.repeat(near, per, axis=0) + (rng.random((near.shape[0] * per, 3), dtype=F32) - 0.5) * cs
    d = field(pts)
    pts = pts[np.abs(d) < spacing * 1.8]
    eps = spacing * 0.25
    nrm = S.normals(field, pts, eps=eps)
    for _ in range(3):
        pts = pts - nrm * field(pts)[:, None]
    nrm = S.normals(field, pts, eps=eps)
    pts = pts - nrm * field(pts)[:, None]
    ok = np.abs(field(pts)) < spacing * 0.3
    pts, nrm = pts[ok], nrm[ok]
    key = np.floor((pts - lo) / spacing).astype(np.int64)
    kk = key[:, 0] * 73856093 ^ key[:, 1] * 19349663 ^ key[:, 2] * 83492791
    _, first = np.unique(kk, return_index=True)
    return pts[first].astype(F32), nrm[first].astype(F32)


# ---------------------------------------------------------------- the model
class HandModel:
    """Point clouds of one right hand in its rest pose (shuffled, so any
    prefix is a uniform subsample)."""

    def __init__(self, flesh_spacing=0.16, bone_spacing=0.115, seed=11):
        rng = np.random.default_rng(seed)
        sk = Skeleton()
        self.sk = sk
        # flesh ------------------------------------------------------------
        field = flesh_field(sk)
        lo = (-20.5, -4.0, -6.8)
        hi = (21.5, 3.0, 5.5)
        P, N = sample(field, lo, hi, flesh_spacing, rng)
        keep = P[:, 0] > -20.0
        P, N = P[keep], N[keep]
        ao = S.ambient_occlusion(field, P, N, steps=4, dist=0.45)
        b1, b2, w2 = bind(P, sk)
        order = rng.permutation(P.shape[0])
        self.fP, self.fN, self.fao = P[order], N[order], ao[order].astype(F32)
        self.fb1, self.fb2, self.fw2 = b1[order], b2[order], w2[order]
        self.f_spacing = flesh_spacing
        # bones -----------------------------------------------------------
        bp, bn, bk, bid, bao = [], [], [], [], []
        self.bone_names = []
        fields = bone_fields(sk)
        union = Field([pr for _n, _k, fl in fields for pr in fl.prims], margin=0.2)
        for i, (name, kid, fl) in enumerate(fields):
            los = np.min([pr.lo for pr in fl.prims], axis=0) - 0.3
            his = np.max([pr.hi for pr in fl.prims], axis=0) + 0.3
            if name in ("radius", "ulna"):
                los[0] = max(los[0], -19.5)
            p, nrm = sample(fl, los, his, bone_spacing, rng)
            if p.shape[0] == 0:
                continue
            bp.append(p)
            bn.append(nrm)
            bk.append(np.full(p.shape[0], kid, np.int64))
            bid.append(np.full(p.shape[0], i, np.int64))
            self.bone_names.append(name)
        P = np.concatenate(bp)
        N = np.concatenate(bn)
        ao = S.ambient_occlusion(union, P, N, steps=3, dist=0.25)
        order = rng.permutation(P.shape[0])
        self.bP, self.bN = P[order], N[order]
        self.bao = ao[order].astype(F32)
        self.bk = np.concatenate(bk)[order]
        self.bid = np.concatenate(bid)[order]
        self.b_spacing = bone_spacing
