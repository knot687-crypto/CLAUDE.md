"""Signed distance fields, a vectorised sphere tracer and surface sampling.

SDF functions take points ``p`` of shape (N, 3) and return distances (N,).
For heavy models prefer *sampling the surface once* (``sample_surface``) and
splatting the resulting point cloud every frame -- it is far cheaper than
ray marching in numpy.
"""
from __future__ import annotations

import numpy as np

F32 = np.float32


def _v(a):
    return np.asarray(a, dtype=F32)


# ----------------------------------------------------------------- primitives
def sd_sphere(p, c=(0, 0, 0), r=1.0):
    return np.sqrt(((p - _v(c)) ** 2).sum(-1)) - r


def sd_ellipsoid(p, c, radii):
    """Approximate ellipsoid distance (iq's bound)."""
    q = (p - _v(c)) / _v(radii)
    k0 = np.sqrt((q * q).sum(-1))
    k1 = np.sqrt(((q / _v(radii)) ** 2).sum(-1))
    return k0 * (k0 - 1.0) / np.maximum(k1, 1e-6)


def sd_box(p, c, half, round_r=0.0):
    q = np.abs(p - _v(c)) - (_v(half) - round_r)
    outside = np.sqrt((np.maximum(q, 0.0) ** 2).sum(-1))
    inside = np.minimum(q.max(-1), 0.0)
    return outside + inside - round_r


def sd_capsule(p, a, b, r):
    a = _v(a)
    ba = _v(b) - a
    pa = p - a
    h = np.clip((pa @ ba) / max(float(ba @ ba), 1e-12), 0.0, 1.0)
    return np.sqrt(((pa - h[:, None] * ba) ** 2).sum(-1)) - r


def sd_round_cone(p, a, b, r1, r2):
    """Capsule with different radii at each end (iq)."""
    a = _v(a)
    b = _v(b)
    ba = b - a
    l2 = float(ba @ ba)
    rr = r1 - r2
    a2 = l2 - rr * rr
    il2 = 1.0 / l2
    pa = p - a
    y = pa @ ba
    z = y - l2
    xv = pa * l2 - y[:, None] * ba
    x2 = (xv * xv).sum(-1)
    y2 = y * y * l2
    z2 = z * z * l2
    k = np.sign(rr) * rr * rr * x2
    d = np.where(
        np.sign(z) * a2 * z2 > k,
        np.sqrt(x2 + z2) * il2 - r2,
        np.where(
            np.sign(y) * a2 * y2 < k,
            np.sqrt(x2 + y2) * il2 - r1,
            (np.sqrt(x2 * a2 * il2) + y * rr) * il2 - r1,
        ),
    )
    return d


def sd_torus(p, c, R, r):
    q = p - _v(c)
    xz = np.sqrt(q[:, 0] ** 2 + q[:, 2] ** 2) - R
    return np.sqrt(xz * xz + q[:, 1] ** 2) - r


def sd_cylinder(p, a, b, r):
    """Capped cylinder between points a and b."""
    a = _v(a)
    ba = _v(b) - a
    pa = p - a
    baba = float(ba @ ba)
    paba = pa @ ba
    x = np.sqrt(np.maximum(((pa * baba) - paba[:, None] * ba) ** 2, 0).sum(-1)) - r * baba
    y = np.abs(paba - baba * 0.5) - baba * 0.5
    x2 = x * x
    y2 = y * y * baba
    d = np.where(np.maximum(x, y) < 0.0, -np.minimum(x2, y2), np.where(x > 0, x2, 0) + np.where(y > 0, y2, 0))
    return np.sign(d) * np.sqrt(np.abs(d)) / baba


def sd_plane(p, n=(0, 1, 0), h=0.0):
    return p @ _v(n) + h


# ------------------------------------------------------------------ operators
def op_union(*ds):
    out = ds[0]
    for d in ds[1:]:
        out = np.minimum(out, d)
    return out


def op_smooth_union(a, b, k=0.1):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b + (a - b) * h - k * h * (1.0 - h)


def op_subtract(a, b):
    """a minus b."""
    return np.maximum(a, -b)


def op_smooth_subtract(a, b, k=0.1):
    h = np.clip(0.5 - 0.5 * (a + b) / k, 0.0, 1.0)
    return a + (-b - a) * h + k * h * (1.0 - h)


def op_intersect(a, b):
    return np.maximum(a, b)


def smin_many(ds, k=0.1):
    out = ds[0]
    for d in ds[1:]:
        out = op_smooth_union(out, d, k)
    return out


# ----------------------------------------------------------------- marching
def raymarch(sdf, ro, rd, tmin=0.0, tmax=20.0, steps=64, eps=1e-3, relax=0.95):
    """Sphere-trace N rays.  Returns (t, hit) with t = inf where missed.

    Rays that converge or escape are dropped from the working set, so cost
    shrinks as the march proceeds.
    """
    rd = np.asarray(rd, dtype=F32)
    n = rd.shape[0]
    ro = np.broadcast_to(np.asarray(ro, dtype=F32), rd.shape)
    t = np.full(n, tmin, dtype=F32)
    hit = np.zeros(n, dtype=bool)
    act = np.arange(n)
    for _ in range(steps):
        if act.size == 0:
            break
        p = ro[act] + rd[act] * t[act, None]
        d = sdf(p).astype(F32)
        t[act] += d * relax
        ok = np.abs(d) < eps * np.maximum(t[act], 1.0)
        hit[act[ok]] = True
        keep = ~ok & (t[act] < tmax)
        act = act[keep]
    t[~hit] = np.inf
    return t, hit


def normals(sdf, p, eps=1e-3):
    """Tetrahedral gradient estimate -> unit normals (N, 3)."""
    k = np.array([[1, -1, -1], [-1, -1, 1], [-1, 1, -1], [1, 1, 1]], dtype=F32)
    n = np.zeros_like(p, dtype=F32)
    for kk in k:
        n += kk[None, :] * sdf(p + kk[None, :] * eps)[:, None]
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)


def ambient_occlusion(sdf, p, n, steps=4, dist=0.08):
    occ = np.zeros(p.shape[0], dtype=F32)
    w = 1.0
    for i in range(1, steps + 1):
        h = dist * i
        d = sdf(p + n * h)
        occ += (h - d) * w
        w *= 0.6
    return np.clip(1.0 - 2.5 * occ / dist / steps, 0.0, 1.0)


# ------------------------------------------------------------- point clouds
def sample_surface(sdf, lo, hi, spacing, rng=None, coarse=6, iters=5, max_points=400000):
    """Sample roughly uniform points on the zero level set of ``sdf``.

    1. coarse grid search for cells that straddle the surface,
    2. jittered fine samples inside those cells,
    3. Newton projection onto the surface,
    4. voxel thinning so the density is ~1 point per ``spacing``^2.

    Returns (points (N,3), normals (N,3)).
    """
    rng = np.random.default_rng(0) if rng is None else rng
    lo = _v(lo)
    hi = _v(hi)
    cs = spacing * coarse
    nx, ny, nz = [max(int(np.ceil((hi[i] - lo[i]) / cs)), 1) for i in range(3)]
    gx, gy, gz = np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz), indexing="ij")
    centres = lo + (np.stack([gx, gy, gz], -1).reshape(-1, 3).astype(F32) + 0.5) * cs
    d = np.abs(sdf(centres))
    near = centres[d < cs * 0.9]
    if near.size == 0:
        return np.zeros((0, 3), F32), np.zeros((0, 3), F32)
    per = coarse * coarse * 3
    pts = (np.repeat(near, per, axis=0) + (rng.random((near.shape[0] * per, 3), dtype=F32) - 0.5) * cs)
    d = sdf(pts)
    pts = pts[np.abs(d) < spacing * 2.5]
    for _ in range(iters):
        if pts.size == 0:
            break
        n = normals(sdf, pts, eps=spacing * 0.25)
        d = sdf(pts)
        pts = pts - n * d[:, None]
    d = np.abs(sdf(pts))
    pts = pts[d < spacing * 0.35]
    # voxel thinning
    key = np.floor((pts - lo) / spacing).astype(np.int64)
    kk = key[:, 0] * 73856093 ^ key[:, 1] * 19349663 ^ key[:, 2] * 83492791
    _, first = np.unique(kk, return_index=True)
    pts = pts[first]
    if pts.shape[0] > max_points:
        pts = pts[rng.choice(pts.shape[0], max_points, replace=False)]
    nrm = normals(sdf, pts, eps=spacing * 0.25)
    return pts.astype(F32), nrm.astype(F32)
