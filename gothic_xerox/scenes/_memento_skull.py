"""Anatomical human skull for plate VI (MEMENTO MORI).

The skull is described as signed distance fields (units: decimetres) and is
turned *once* into dense surface point clouds with normals and baked
materials; the plate then splats those clouds every frame.

Frame of reference (Frankfurt horizontal):
    origin  midway between the ear canals (porion), on the Frankfurt plane
    +y      up            (vertex ~ +1.23, menton ~ -0.90)
    +z      forward       (face; glabella ~ +0.94, opisthocranion ~ -0.95)
    +x      to the skull's left (the model is bilaterally symmetric)

Two solids:
    cranium   vault, frontal & brow, orbits, nasal aperture & septum,
              zygomatic bodies & free-standing arches, temporal fossae,
              ear canals, mastoids, occipital protuberance, maxilla,
              16 individual upper teeth
    mandible  U-shaped body with chin, rami, coronoid processes, mandibular
              notches, condyles, 14 lower teeth -- hinged at the TMJ

Per point we bake: normal, ambient occlusion, cavity darkening (orbits and
nasal cavity read as voids), albedo (aged-bone mottling, cranial sutures,
foramina, enamel) and a tooth flag.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import noise as nz

F32 = np.float32

# temporomandibular joint hinge (skull-local); the jaw rotates about +x here
TMJ = np.array([0.0, -0.065, 0.075], dtype=F32)


# ----------------------------------------------------------------- primitives
def _ell(x, y, z, c, r):
    """Ellipsoid (iq's distance bound)."""
    qx = (x - c[0]) * (1.0 / r[0])
    qy = (y - c[1]) * (1.0 / r[1])
    qz = (z - c[2]) * (1.0 / r[2])
    k0 = np.sqrt(qx * qx + qy * qy + qz * qz)
    k1 = np.sqrt((qx * (1.0 / r[0])) ** 2 + (qy * (1.0 / r[1])) ** 2 + (qz * (1.0 / r[2])) ** 2)
    return k0 * (k0 - 1.0) / np.maximum(k1, 1e-6)


def _cap(x, y, z, a, b, r0, r1=None):
    """Capsule a->b; with r1 the radius tapers linearly from r0 to r1."""
    bax, bay, baz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    inv = 1.0 / (bax * bax + bay * bay + baz * baz)
    pax = x - a[0]
    pay = y - a[1]
    paz = z - a[2]
    h = np.clip((pax * bax + pay * bay + paz * baz) * inv, 0.0, 1.0)
    dx = pax - bax * h
    dy = pay - bay * h
    dz = paz - baz * h
    d = np.sqrt(dx * dx + dy * dy + dz * dz)
    if r1 is None:
        return d - r0
    return d - (r0 + (r1 - r0) * h)


def _chain(x, y, z, pts, r0, r1=None, k=0.02):
    """Smooth chain of capsules through ``pts`` (radius tapering r0->r1)."""
    n = len(pts) - 1
    out = None
    for i in range(n):
        ra = r0 if r1 is None else r0 + (r1 - r0) * i / n
        rb = r0 if r1 is None else r0 + (r1 - r0) * (i + 1) / n
        d = _cap(x, y, z, pts[i], pts[i + 1], ra, rb)
        out = d if out is None else _smin(out, d, k)
    return out


def _rbox(x, y, z, c, half, r):
    qx = np.abs(x - c[0]) - (half[0] - r)
    qy = np.abs(y - c[1]) - (half[1] - r)
    qz = np.abs(z - c[2]) - (half[2] - r)
    out = np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2 + np.maximum(qz, 0) ** 2)
    return out + np.minimum(np.maximum(np.maximum(qx, qy), qz), 0.0) - r


def _smin(a, b, k):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b + (a - b) * h - k * h * (1.0 - h)


def _smax(a, b, k):
    h = np.clip(0.5 - 0.5 * (b - a) / k, 0.0, 1.0)
    return b + (a - b) * h + k * h * (1.0 - h)


def _ssub(a, b, k):
    """a minus b, smoothly."""
    return _smax(a, -b, k)


def _ellipse2(u, v, a, b):
    """Approximate signed distance to an axis-aligned ellipse (u/a)^2+(v/b)^2=1."""
    k0 = np.sqrt((u / a) ** 2 + (v / b) ** 2)
    k1 = np.sqrt((u / (a * a)) ** 2 + (v / (b * b)) ** 2)
    return k0 * (k0 - 1.0) / np.maximum(k1, 1e-6)


def _poly2(u, v, verts):
    """Exact signed distance to a 2D polygon (iq), vectorised over points."""
    n = len(verts)
    d = None
    sgn = np.ones(u.shape, dtype=F32)
    for i in range(n):
        ax_, ay_ = verts[i]
        bx_, by_ = verts[i - 1]
        ex, ey = bx_ - ax_, by_ - ay_
        wx = u - ax_
        wy = v - ay_
        h = np.clip((wx * ex + wy * ey) / (ex * ex + ey * ey), 0.0, 1.0)
        qx = wx - ex * h
        qy = wy - ey * h
        dd = qx * qx + qy * qy
        d = dd if d is None else np.minimum(d, dd)
        c1 = v >= ay_
        c2 = v < by_
        c3 = ex * wy > ey * wx
        flip = (c1 & c2 & c3) | (~c1 & ~c2 & ~c3)
        sgn = np.where(flip, -sgn, sgn)
    return sgn * np.sqrt(d)


# ------------------------------------------------------------- dental arches
class Arch:
    """A row of teeth set along a half-ellipse x = a sin(phi), z = zc + b cos(phi).

    ``teeth``: list of (mesiodistal width, labio-lingual half thickness,
    crown height, taper) from the midline backwards (one side; mirrored).
    The SDF evaluates only the tooth whose slot contains the point (domain
    repetition along the arch), so 16 teeth cost about one rounded box.
    """

    def __init__(self, a, b, zc, y_gum, teeth, upper, gap=0.008):
        self.a, self.b, self.zc, self.y_gum, self.upper = a, b, zc, y_gum, upper
        phi = np.linspace(0.0, math.pi * 0.75, 600)
        dx = a * np.cos(phi)
        dz = -b * np.sin(phi)
        seg = np.sqrt(dx * dx + dz * dz)
        s = np.concatenate([[0.0], np.cumsum(0.5 * (seg[1:] + seg[:-1]) * np.diff(phi))])
        self.phi_tab = phi.astype(F32)
        self.s_tab = s.astype(F32)
        widths = np.array([t[0] for t in teeth], dtype=F32)
        ends = np.cumsum(widths)
        starts = ends - widths
        centres = (starts + ends) * 0.5
        self.bounds = ends[:-1].astype(F32)
        n = len(teeth)
        self.half_w = (widths * 0.5 - gap * 0.5).astype(F32)
        self.half_t = np.array([t[1] for t in teeth], dtype=F32)
        self.height = np.array([t[2] for t in teeth], dtype=F32)
        self.taper = np.array([t[3] for t in teeth], dtype=F32)
        pc = np.interp(centres, s, phi)
        self.cx = (a * np.sin(pc)).astype(F32)
        self.cz = (zc + b * np.cos(pc)).astype(F32)
        tx = a * np.cos(pc)
        tz = -b * np.sin(pc)
        tl = np.sqrt(tx * tx + tz * tz)
        self.tx = (tx / tl).astype(F32)  # tangent (backwards along the arch)
        self.tz = (tz / tl).astype(F32)
        # outward (labial / buccal) normal
        self.nx = self.tz * -1.0
        self.nz = self.tx * 1.0
        flip = (self.nx * self.cx + self.nz * (self.cz - zc)) < 0
        self.nx[flip] *= -1
        self.nz[flip] *= -1
        self.n = n
        self.s_end = float(ends[-1])

    def slot(self, x, y, z):
        """(|across| / half width, 0 at the gum .. 1 at the edge) of each
        point within its tooth -- for interproximal / incisal darkening."""
        ax = np.abs(x)
        phi = np.arctan2(ax / self.a, (z - self.zc) / self.b)
        s = np.interp(phi, self.phi_tab, self.s_tab).astype(F32)
        k = np.minimum(np.searchsorted(self.bounds, s), self.n - 1)
        du = (ax - self.cx[k]) * self.tx[k] + (z - self.cz[k]) * self.tz[k]
        if self.upper:
            s01 = np.clip((self.y_gum - y) / self.height[k], 0.0, 1.0)
        else:
            s01 = np.clip((y - self.y_gum) / self.height[k], 0.0, 1.0)
        return np.abs(du) / self.half_w[k], s01

    def sdf(self, x, y, z):
        ax = np.abs(x)
        phi = np.arctan2(ax / self.a, (z - self.zc) / self.b)
        s = np.interp(phi, self.phi_tab, self.s_tab).astype(F32)
        k = np.searchsorted(self.bounds, s)
        k = np.minimum(k, self.n - 1)
        px = ax - self.cx[k]
        pz = z - self.cz[k]
        du = px * self.tx[k] + pz * self.tz[k]
        dv = px * self.nx[k] + pz * self.nz[k]
        hgt = self.height[k]
        if self.upper:
            # crown hangs below the gum line: y in [y_gum - hgt, y_gum + 0.03]
            yc = self.y_gum - hgt * 0.5 + 0.015
            s01 = np.clip((self.y_gum - y) / hgt, 0.0, 1.0)  # 0 at gum, 1 at edge
        else:
            yc = self.y_gum + hgt * 0.5 - 0.015
            s01 = np.clip((y - self.y_gum) / hgt, 0.0, 1.0)
        tap = self.taper[k]
        sw = 1.0 - tap * s01 * s01 * 0.55          # narrower toward the edge / cusp
        st = 1.0 - 0.45 * s01 * (tap > 0.2)        # incisors/canines thin to an edge
        dy = y - yc
        d = _rbox(du / sw, dy, dv / st, (0.0, 0.0, 0.0),
                  (self.half_w[k], hgt * 0.5 + 0.015, self.half_t[k]), 0.018)
        # beyond the last tooth: nothing
        d = np.where(s > self.s_end + 0.02, np.maximum(d, s - self.s_end), d)
        return d * 0.8  # scaled coordinates -> conservative distance


# upper: central incisor, lateral incisor, canine, PM1, PM2, M1, M2, M3
UPPER = Arch(a=0.300, b=0.530, zc=0.405, y_gum=-0.425, upper=True, teeth=[
    (0.086, 0.036, 0.105, 0.30), (0.066, 0.032, 0.092, 0.30), (0.078, 0.040, 0.110, 0.85),
    (0.070, 0.046, 0.085, 0.15), (0.066, 0.046, 0.080, 0.15), (0.100, 0.052, 0.072, 0.05),
    (0.090, 0.050, 0.068, 0.05), (0.080, 0.046, 0.060, 0.05),
])
# lower: central incisor, lateral incisor, canine, PM1, PM2, M1, M2
LOWER = Arch(a=0.275, b=0.480, zc=0.410, y_gum=-0.585, upper=False, teeth=[
    (0.054, 0.030, 0.092, 0.30), (0.060, 0.031, 0.092, 0.30), (0.072, 0.038, 0.102, 0.85),
    (0.070, 0.042, 0.082, 0.15), (0.070, 0.044, 0.078, 0.15), (0.110, 0.050, 0.070, 0.05),
    (0.104, 0.048, 0.066, 0.05),
])


# --------------------------------------------------------------- the cranium
def _orbit(ax, y, z):
    """Orbital cavity (deep, cone-like, opening forward and a little laterally)."""
    front = _ell(ax, y, z, (0.315, 0.165, 0.69), (0.185, 0.160, 0.24))
    deep = _ell(ax, y, z, (0.235, 0.165, 0.46), (0.115, 0.105, 0.20))
    return _smin(front, deep, 0.06)


def _nasal(x, y, z):
    """Pear-shaped (piriform) aperture extruded into the nasal cavity."""
    lower = _ellipse2(x, y + 0.120, 0.118, 0.100)
    upper = _ellipse2(x, y - 0.000, 0.064, 0.105)
    d2 = _smin(lower, upper, 0.05)
    dz = np.maximum(0.50 - z, z - 1.30)
    return np.maximum(d2, dz)


def cranium(p):
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    ax = np.abs(x)
    # -- neurocranium: egg-shaped vault, broadest behind the ears
    taper = 1.0 + 0.10 * np.clip(z / 0.93, -1.0, 1.0)
    vault = _ell(ax * taper, y, z, (0.0, 0.45, -0.02), (0.705, 0.785, 0.935)) * 0.93
    # frontal bossing: a steeper, fuller forehead
    vault = _smin(vault, _ell(ax, y, z, (0.0, 0.66, 0.42), (0.50, 0.50, 0.50)), 0.12)
    # flatten the base
    vault = _smax(vault, -0.335 - y, 0.10)
    # temporal fossae (temples pinched in behind the orbits)
    vault = _ssub(vault, _ell(ax, y, z, (0.95, 0.22, 0.30), (0.33, 0.42, 0.44)), 0.12)
    # temporal / mastoid block around the ear, mastoid processes, occipital knob
    vault = _smin(vault, _ell(ax, y, z, (0.555, -0.03, -0.05), (0.13, 0.15, 0.19)), 0.07)
    vault = _smin(vault, _cap(ax, y, z, (0.585, -0.10, -0.11), (0.555, -0.315, -0.075), 0.072, 0.030), 0.05)
    vault = _smin(vault, _ell(ax, y, z, (0.0, 0.07, -0.835), (0.075, 0.045, 0.05)), 0.05)
    # -- face: U-shaped maxillary block (elliptic in plan, slab in height)
    d2 = _ellipse2(ax, z - 0.48, 0.44, 0.445)
    dy = np.abs(y + 0.07) - 0.335
    face = np.sqrt(np.maximum(d2 + 0.07, 0) ** 2 + np.maximum(dy + 0.07, 0) ** 2) \
        + np.minimum(np.maximum(d2 + 0.07, dy + 0.07), 0) - 0.07
    # maxillary alveolar process narrows toward the teeth
    face = _smax(face, _ellipse2(ax, z - 0.40, 0.335, 0.555) - 0.02 - np.clip(y + 0.20, 0, 1) * 0.6, 0.05)
    # the maxilla ends just behind the last molar (tuberosity); open space
    # behind it is the infratemporal fossa where the coronoid process sits
    face = _smax(face, 0.31 - z - 0.9 * np.clip(y + 0.02, 0.0, 1.0), 0.06)
    # glabella, nasal bones, frontal process of maxilla
    face = _smin(face, _ell(ax, y, z, (0.0, 0.385, 0.885), (0.13, 0.085, 0.07)), 0.05)
    face = _smin(face, _cap(ax, y, z, (0.012, 0.29, 0.885), (0.03, 0.05, 0.965), 0.032, 0.026), 0.04)
    # orbital rims: supraorbital (brow), lateral, infraorbital, medial
    rims = _chain(ax, y, z, [(0.10, 0.345, 0.905), (0.30, 0.375, 0.850), (0.485, 0.318, 0.700)], 0.050, 0.045, 0.03)
    rims = _smin(rims, _cap(ax, y, z, (0.495, 0.33, 0.690), (0.515, 0.03, 0.665), 0.046, 0.042), 0.03)
    rims = _smin(rims, _chain(ax, y, z, [(0.505, 0.0, 0.672), (0.33, -0.035, 0.790), (0.155, 0.020, 0.872)],
                              0.040, 0.034, 0.03), 0.03)
    rims = _smin(rims, _cap(ax, y, z, (0.135, 0.33, 0.865), (0.150, 0.025, 0.885), 0.036), 0.03)
    face = _smin(face, rims, 0.045)
    # zygomatic bodies (cheekbones) and zygomaticoalveolar buttresses
    face = _smin(face, _ell(ax, y, z, (0.505, -0.045, 0.625), (0.105, 0.115, 0.105)), 0.06)
    face = _smin(face, _cap(ax, y, z, (0.47, -0.10, 0.62), (0.31, -0.31, 0.655), 0.050, 0.040), 0.06)
    skull = _smin(vault, face, 0.11)
    # free-standing zygomatic arches
    arch = _chain(ax, y, z, [(0.545, -0.045, 0.570), (0.640, -0.030, 0.380), (0.660, -0.010, 0.120)], 0.038, 0.033,
                  0.02)
    skull = _smin(skull, arch, 0.035)
    # -- voids
    skull = _ssub(skull, _orbit(ax, y, z), 0.03)
    skull = _ssub(skull, _nasal(x, y, z), 0.02)
    skull = _ssub(skull, _cap(ax, y, z, (0.80, -0.015, -0.02), (0.50, -0.01, -0.01), 0.037), 0.02)  # ear canal
    # nasal septum (recessed), inferior conchae, anterior nasal spine
    sep = _rbox(x, y, z, (0.0, -0.085, 0.70), (0.011, 0.135, 0.14), 0.008)
    con = _cap(ax, y, z, (0.075, -0.135, 0.58), (0.072, -0.150, 0.815), 0.032)
    spine = _cap(x, y, z, (0.0, -0.205, 0.87), (0.0, -0.215, 0.975), 0.014, 0.006)
    skull = np.minimum(skull, _smin(sep, con, 0.02))
    skull = _smin(skull, spine, 0.015)
    # -- upper teeth
    skull = np.minimum(skull, UPPER.sdf(x, y, z))
    return skull


# ------------------------------------------------------------- the mandible
# ramus outline in the (z, y) plane, counter-clockwise from the angle (gonion)
_RAMUS = [
    (0.100, -0.725), (0.062, -0.675), (0.048, -0.600),                    # rounded angle (gonion)
    (0.044, -0.450), (0.040, -0.280), (0.050, -0.160),                    # posterior border
    (0.034, -0.105), (0.040, -0.052), (0.075, -0.030), (0.112, -0.050),   # condylar head
    (0.120, -0.098),                                                      # condylar neck (front)
    (0.142, -0.152), (0.185, -0.196), (0.228, -0.196), (0.262, -0.150),   # mandibular notch
    (0.288, -0.085), (0.302, -0.040), (0.322, -0.072),                    # coronoid process
    (0.336, -0.200), (0.356, -0.380), (0.410, -0.560),                    # anterior border / oblique line
    (0.360, -0.700), (0.240, -0.722), (0.160, -0.730),                    # lower border
]


def mandible(p):
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    ax = np.abs(x)
    # body: a wall swept between the alveolar arch (top, carries the teeth)
    # and the wider basal arch (lower border), lower border rising backwards
    top = -0.585
    phi = np.arctan2(ax / 0.42, (z - 0.20) / 0.70)  # rough position along the arch
    fr = np.clip(phi / (math.pi * 0.5), 0.0, 1.2)
    bottom = -0.925 + 0.215 * fr ** 1.35
    s01 = np.clip((top - y) / np.maximum(top - bottom, 0.05), 0.0, 1.0)
    a_c = 0.285 + (0.445 - 0.285) * s01
    b_c = 0.465 + (0.700 - 0.465) * s01
    zc = 0.410 + (0.110 - 0.410) * s01
    th = 0.047 + 0.012 * s01
    outer = _ellipse2(ax, z - zc, a_c + th, b_c + th)
    inner = _ellipse2(ax, z - zc, a_c - th, b_c - th)
    ring = np.maximum(outer, -inner) * 0.85
    slab = np.maximum(y - top, bottom - y)
    body = np.sqrt(np.maximum(ring + 0.03, 0) ** 2 + np.maximum(slab + 0.03, 0) ** 2) \
        + np.minimum(np.maximum(ring + 0.03, slab + 0.03), 0) - 0.03
    body = _smax(body, 0.10 - z - 0.25 * np.clip(-0.70 - y, 0, 1), 0.04)  # rami take over behind
    # chin: mental protuberance & tubercles
    body = _smin(body, _ell(ax, y, z, (0.0, -0.835, 0.870), (0.125, 0.080, 0.060)), 0.05)
    body = _smin(body, _ell(ax, y, z, (0.080, -0.870, 0.840), (0.060, 0.045, 0.050)), 0.04)
    # rami: thin plates with a real outline, flaring slightly at the angle
    x0 = 0.468 + 0.032 * np.clip((y + 0.70) / 0.65, 0.0, 1.0) - 0.035 * np.clip((z - 0.20) / 0.13, 0.0, 1.0)
    d2 = _poly2(z, y, _RAMUS)
    dx = np.abs(ax - x0) - 0.020
    ramus = np.sqrt(np.maximum(d2 + 0.012, 0) ** 2 + np.maximum(dx, 0) ** 2) \
        + np.minimum(np.maximum(d2 + 0.012, dx), 0) - 0.012
    jaw = _smin(body, ramus, 0.06)
    # condyles (elongated mediolaterally)
    jaw = _smin(jaw, _ell(ax, y, z, (0.505, -0.060, 0.075), (0.090, 0.043, 0.050)), 0.025)
    # lower teeth
    jaw = np.minimum(jaw, LOWER.sdf(x, y, z))
    return jaw


# --------------------------------------------------------------- sampling
_TET = np.array([[1, -1, -1], [-1, -1, 1], [-1, 1, -1], [1, 1, 1]], dtype=F32)


def _grad(fn, p, eps):
    """Tetrahedral gradient (unnormalised) and the mean value (~ fn(p))."""
    g = np.zeros_like(p)
    m = np.zeros(p.shape[0], F32)
    for k in _TET:
        d = fn(p + k * eps)
        g += k[None, :] * d[:, None]
        m += d
    return g, m * 0.25


def _sample_surface(fn, lo, hi, spacing, rng, levels=3):
    """Roughly uniform points on the zero set of ``fn`` (~1 per spacing^2).

    Octree-style: a coarse grid of cell size ``spacing * 2**levels`` is
    refined level by level, children kept only where the field says the
    surface may pass (|d| < cell size); every surviving finest cell gets one
    jittered sample, a Newton step projects it onto the surface, and a voxel
    hash thins the result.  ~3x fewer field evaluations than
    sdf.sample_surface for the same density.
    """
    lo = np.asarray(lo, F32)
    hi = np.asarray(hi, F32)
    cs = spacing * (1 << levels)
    n = np.maximum(np.ceil((hi - lo) / cs).astype(np.int64), 1)
    g = np.stack(np.meshgrid(*[np.arange(k) for k in n], indexing="ij"), -1).reshape(-1, 3)
    c = lo + (g.astype(F32) + 0.5) * cs
    kids = (np.stack(np.meshgrid([-1, 1], [-1, 1], [-1, 1], indexing="ij"), -1).reshape(-1, 3)).astype(F32)
    for lev in range(levels + 1):
        d = fn(c)
        c = c[np.abs(d) < cs * 1.0]
        if lev == levels:
            break
        cs *= 0.5
        c = (c[:, None, :] + kids[None, :, :] * (cs * 0.5)).reshape(-1, 3)
    p = c + (rng.random(c.shape, dtype=F32) - 0.5) * cs
    eps = spacing * 0.25
    gr, d = _grad(fn, p, eps)
    gl = np.maximum(np.sqrt((gr * gr).sum(1)), 1e-9)
    p = p - gr * (d / gl)[:, None]
    gr, d = _grad(fn, p, eps)
    p = p[np.abs(d) < spacing * 0.35]
    gr = gr[np.abs(d) < spacing * 0.35]
    key = np.floor((p - lo) / spacing).astype(np.int64)
    kk = (key[:, 0] * 73856093) ^ (key[:, 1] * 19349663) ^ (key[:, 2] * 83492791)
    _, first = np.unique(kk, return_index=True)
    p, gr = p[first], gr[first]
    nrm = gr / np.maximum(np.sqrt((gr * gr).sum(1)), 1e-9)[:, None]
    return p.astype(F32), nrm.astype(F32)


def _ao(fn, p, n):
    """SDF ambient occlusion with long probes (orbits / nasal cavity are big)."""
    occ = np.zeros(p.shape[0], dtype=F32)
    tot = 0.0
    for h, w in ((0.02, 1.0), (0.05, 0.9), (0.10, 0.75), (0.17, 0.6), (0.27, 0.45)):
        d = fn(p + n * h)
        occ += w * np.clip((h - d) / h, 0.0, 1.0)
        tot += w
    return np.clip(1.0 - 1.35 * occ / tot, 0.0, 1.0).astype(F32)


def _suture_dark(p):
    """Zig-zag cranial sutures (coronal, sagittal, lambdoid) as dark lines."""
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    wig = 0.018 * nz.perlin3(x * 38.0, y * 38.0, z * 38.0, seed=11) + 0.008 * nz.perlin3(x * 90, y * 90, z * 90, 3)
    coronal = np.abs(z + 0.20 * y - 0.36 + wig)
    sagittal = np.where((z < 0.13) & (z > -0.74), np.abs(x + wig), 9.0)
    lambdoid = np.where(y > 0.04, np.abs(z + 0.17 * (y - 0.95) + 0.72 + 0.10 * np.abs(x) + wig), 9.0)
    d = np.minimum(np.minimum(coronal, sagittal), lambdoid)
    on_vault = (y > 0.12) | ((z < -0.35) & (y > -0.20))
    line = np.where(on_vault, np.clip(1.0 - d / 0.013, 0.0, 1.0), 0.0)
    return line.astype(F32)


def _foramina(p, spots):
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    ax = np.abs(x)
    dark = np.zeros(p.shape[0], dtype=F32)
    for (c, r) in spots:
        d = np.sqrt((ax - c[0]) ** 2 + (y - c[1]) ** 2 + (z - c[2]) ** 2)
        dark = np.maximum(dark, np.clip(1.0 - d / r, 0.0, 1.0))
    return dark


def _bake(fn, pts, nrm, arch, kind):
    ao = _ao(fn, pts, nrm)
    x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]
    tooth = np.abs(arch.sdf(x, y, z)) < 0.012
    mott = nz.fbm3(x * 5.0, y * 5.0, z * 5.0, octaves=3, seed=5)
    stain = np.clip(nz.fbm3(x * 2.2 + 7, y * 2.2, z * 2.2, octaves=2, seed=9) * 1.6, 0.0, 1.0)
    albedo = 0.84 + 0.10 * mott - 0.16 * stain
    cav = np.ones(pts.shape[0], dtype=F32)
    if kind == "cranium":
        ax = np.abs(x)
        orb = np.abs(_orbit(ax, y, z)) < 0.02
        depth_o = np.clip((0.80 - z) / 0.30, 0.0, 1.0)
        cav = np.where(orb, 1.0 - 0.92 * depth_o ** 0.8, cav)
        nas = (np.abs(_nasal(x, y, z)) < 0.025) | ((np.abs(x) < 0.13) & (y < 0.06) & (y > -0.24) & (z < 0.86)
                                                    & (z > 0.45))
        depth_n = np.clip((0.95 - z) / 0.13, 0.0, 1.0)
        cav = np.where(nas, np.minimum(cav, 1.0 - 0.95 * depth_n ** 0.8), cav)
        canal = (np.abs(x) > 0.5) & (np.abs(y + 0.012) < 0.045) & (np.abs(z + 0.015) < 0.045)
        cav = np.where(canal, cav * 0.25, cav)
        albedo = albedo * (1.0 - 0.62 * _suture_dark(pts))
        albedo = albedo * (1.0 - 0.75 * _foramina(pts, [((0.255, -0.085, 0.80), 0.022),
                                                          ((0.18, 0.36, 0.875), 0.016)]))
    else:
        albedo = albedo * (1.0 - 0.75 * _foramina(pts, [((0.225, -0.715, 0.765), 0.02)]))
    # enamel; dark interproximal gaps and biting edges so the row reads as strokes
    across, s01 = arch.slot(x, y, z)
    gap = np.clip((across - 0.55) / 0.35, 0.0, 1.0)
    edge = np.clip((s01 - 0.82) / 0.18, 0.0, 1.0)
    enamel = (0.97 + 0.03 * mott) * (1.0 - 0.88 * gap * gap * (3 - 2 * gap)) * (1.0 - 0.55 * edge)
    albedo = np.where(tooth, enamel, albedo)
    return dict(p=pts.astype(F32), n=nrm.astype(F32), ao=ao, cav=cav.astype(F32),
                albedo=np.clip(albedo, 0.25, 1.0).astype(F32), tooth=tooth)


def build(spacing=0.016, seed=3):
    """Sample both bones.  Returns {'cranium': {...}, 'mandible': {...}}."""
    rng = np.random.default_rng(seed)
    out = {}
    for name, fn, lo, hi, teeth in (
        ("cranium", cranium, (-0.82, -0.60, -1.06), (0.82, 1.32, 1.10), UPPER),
        ("mandible", mandible, (-0.66, -1.00, -0.12), (0.66, 0.06, 1.02), LOWER),
    ):
        pts, nrm = _sample_surface(fn, lo, hi, spacing, rng)
        # random order so any prefix is an even subsample
        order = rng.permutation(pts.shape[0])
        out[name] = _bake(fn, pts[order], nrm[order], teeth, name)
    return out
