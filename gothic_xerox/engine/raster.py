"""Pixel-buffer drawing primitives (numpy, vectorised).

Every function draws into a float32 ``img[y, x]`` luminance buffer.  Coordinates
are in *pixels* of that buffer (x right, y down, pixel centres at +0.5).
``mode`` is one of ``"add"`` (accumulate), ``"max"`` (keep brightest) or
``"set"`` (overwrite).
"""
from __future__ import annotations

import numpy as np

F32 = np.float32


def _apply(flat, idx, vals, mode):
    if mode == "add":
        flat += np.bincount(idx, weights=vals, minlength=flat.size).astype(F32)
    elif mode == "max":
        np.maximum.at(flat, idx, vals.astype(F32))
    elif mode == "min":
        np.minimum.at(flat, idx, vals.astype(F32))
    elif mode == "set":
        flat[idx] = vals
    else:
        raise ValueError(mode)


# --------------------------------------------------------------------- points
def splat(img, x, y, v=1.0, mode="add"):
    """Nearest-pixel point splat."""
    h, w = img.shape
    x = np.asarray(x, dtype=F32)
    y = np.asarray(y, dtype=F32)
    xi = np.floor(x).astype(np.int64)
    yi = np.floor(y).astype(np.int64)
    ok = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h)
    if not np.any(ok):
        return img
    v = np.broadcast_to(np.asarray(v, dtype=F32), x.shape)[ok]
    _apply(img.reshape(-1), yi[ok] * w + xi[ok], v, mode)
    return img


def splat_aa(img, x, y, v=1.0, mode="add"):
    """Bilinear (anti-aliased) point splat: each point spreads over 4 pixels."""
    h, w = img.shape
    x = np.asarray(x, dtype=F32) - 0.5
    y = np.asarray(y, dtype=F32) - 0.5
    v = np.broadcast_to(np.asarray(v, dtype=F32), x.shape)
    x0 = np.floor(x)
    y0 = np.floor(y)
    fx = x - x0
    fy = y - y0
    x0 = x0.astype(np.int64)
    y0 = y0.astype(np.int64)
    flat = img.reshape(-1)
    for ox, oy, wt in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)), (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
        xi = x0 + ox
        yi = y0 + oy
        ok = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h)
        if np.any(ok):
            _apply(flat, yi[ok] * w + xi[ok], (v * wt)[ok], mode)
    return img


def zsplat(x, y, z, v, w, h, size=1, zbuf=None, img=None, background=0.0):
    """Depth-tested point splat (nearest point wins).

    ``size`` > 1 stamps each point as a size x size block (fills holes in
    sparse point clouds).  Pass existing ``zbuf``/``img`` to composite over a
    previously rendered layer.  Returns ``(img, zbuf, winner_index_img)``
    where the last array holds, per pixel, the index of the winning point
    (or -1).
    """
    x = np.asarray(x, dtype=F32)
    y = np.asarray(y, dtype=F32)
    z = np.asarray(z, dtype=F32)
    v = np.broadcast_to(np.asarray(v, dtype=F32), x.shape)
    if zbuf is None:
        zbuf = np.full((h, w), np.inf, dtype=F32)
    if img is None:
        img = np.full((h, w), background, dtype=F32)
    owner = np.full(h * w, -1, dtype=np.int64)
    pid = np.arange(x.size, dtype=np.int64)
    xs = np.floor(x).astype(np.int64)
    ys = np.floor(y).astype(np.int64)
    if size > 1:
        o = np.arange(size) - (size - 1) // 2
        ox, oy = np.meshgrid(o, o)
        xs = (xs[:, None] + ox.reshape(1, -1)).reshape(-1)
        ys = (ys[:, None] + oy.reshape(1, -1)).reshape(-1)
        pid = np.repeat(pid, size * size)
    zz = z[pid]
    ok = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h) & np.isfinite(zz)
    if not np.any(ok):
        return img, zbuf, owner.reshape(h, w)
    idx = ys[ok] * w + xs[ok]
    zz = zz[ok]
    pid = pid[ok]
    zf = zbuf.reshape(-1)
    before = zf.copy()
    np.minimum.at(zf, idx, zz)
    win = (zz <= zf[idx]) & (zz < before[idx])
    # resolve exact ties deterministically: last write wins among equals
    owner[idx[win]] = pid[win]
    hit = owner >= 0
    img.reshape(-1)[hit] = v[owner[hit]]
    return img, zbuf, owner.reshape(h, w)


# ---------------------------------------------------------------------- lines
def _segment_samples(x0, y0, x1, y1, step=0.7):
    x0 = np.atleast_1d(np.asarray(x0, dtype=F32))
    y0 = np.atleast_1d(np.asarray(y0, dtype=F32))
    x1 = np.atleast_1d(np.asarray(x1, dtype=F32))
    y1 = np.atleast_1d(np.asarray(y1, dtype=F32))
    x0, y0, x1, y1 = np.broadcast_arrays(x0, y0, x1, y1)
    L = np.hypot(x1 - x0, y1 - y0)
    k = np.maximum(np.ceil(L / step).astype(np.int64), 1) + 1
    total = int(k.sum())
    seg = np.repeat(np.arange(k.size), k)
    starts = np.cumsum(k) - k
    local = np.arange(total) - np.repeat(starts, k)
    t = (local / np.maximum(k[seg] - 1, 1)).astype(F32)
    xs = x0[seg] + (x1 - x0)[seg] * t
    ys = y0[seg] + (y1 - y0)[seg] * t
    return xs, ys, seg, t, L


def lines(img, x0, y0, x1, y1, v=1.0, v1=None, mode="max", aa=True, width=1):
    """Draw a batch of line segments.  ``v`` may be scalar or per segment;
    give ``v1`` to interpolate the value from start to end of each segment."""
    xs, ys, seg, t, L = _segment_samples(x0, y0, x1, y1)
    va = np.broadcast_to(np.atleast_1d(np.asarray(v, dtype=F32)), L.shape)
    if v1 is None:
        vals = va[seg]
    else:
        vb = np.broadcast_to(np.atleast_1d(np.asarray(v1, dtype=F32)), L.shape)
        vals = va[seg] + (vb[seg] - va[seg]) * t
    if width > 1:
        o = np.arange(width, dtype=F32) - (width - 1) / 2.0
        ox, oy = np.meshgrid(o, o)
        xs = (xs[:, None] + ox.reshape(1, -1)).reshape(-1)
        ys = (ys[:, None] + oy.reshape(1, -1)).reshape(-1)
        vals = np.repeat(vals, width * width)
    if mode == "add":
        # normalise by sample density so 'add' lines have ~constant weight per px
        vals = vals * 0.7
    (splat_aa if aa else splat)(img, xs, ys, vals, mode)
    return img


def polyline(img, pts, v=1.0, closed=False, mode="max", aa=True, width=1):
    pts = np.asarray(pts, dtype=F32)
    if len(pts) < 2:
        return img
    a = pts[:-1]
    b = pts[1:]
    if closed:
        a = np.vstack([a, pts[-1:]])
        b = np.vstack([b, pts[:1]])
    return lines(img, a[:, 0], a[:, 1], b[:, 0], b[:, 1], v, mode=mode, aa=aa, width=width)


# ------------------------------------------------------------------- polygons
def poly_mask(h, w, poly, bbox=None):
    """Boolean mask of pixels whose centres are inside ``poly`` (even-odd)."""
    poly = np.asarray(poly, dtype=np.float64)
    mask = np.zeros((h, w), dtype=bool)
    if len(poly) < 3:
        return mask
    x0 = max(int(np.floor(poly[:, 0].min())), 0)
    x1 = min(int(np.ceil(poly[:, 0].max())) + 1, w)
    y0 = max(int(np.floor(poly[:, 1].min())), 0)
    y1 = min(int(np.ceil(poly[:, 1].max())) + 1, h)
    if x0 >= x1 or y0 >= y1:
        return mask
    px = np.arange(x0, x1) + 0.5
    py = (np.arange(y0, y1) + 0.5)[:, None]
    inside = np.zeros((y1 - y0, x1 - x0), dtype=bool)
    xa, ya = poly[:, 0], poly[:, 1]
    xb, yb = np.roll(xa, -1), np.roll(ya, -1)
    for i in range(len(poly)):
        if ya[i] == yb[i]:
            continue
        cond = (ya[i] > py) != (yb[i] > py)
        xint = (xb[i] - xa[i]) * (py - ya[i]) / (yb[i] - ya[i]) + xa[i]
        inside ^= cond & (px[None, :] < xint)
    mask[y0:y1, x0:x1] = inside
    return mask


def fill_poly(img, poly, v=1.0, mode="set"):
    m = poly_mask(img.shape[0], img.shape[1], poly)
    if mode == "set":
        img[m] = v
    elif mode == "add":
        img[m] += v
    elif mode == "max":
        img[m] = np.maximum(img[m], v)
    elif mode == "min":
        img[m] = np.minimum(img[m], v)
    return img


# ---------------------------------------------------------------- soft shapes
def disc(img, cx, cy, r, v=1.0, soft=1.0, mode="max", aspect=1.0):
    """Soft-edged filled circle (``aspect`` = pixel w/h so circles stay round)."""
    h, w = img.shape
    rx = r / aspect
    x0 = max(int(cx - rx - soft - 1), 0)
    x1 = min(int(cx + rx + soft + 2), w)
    y0 = max(int(cy - r - soft - 1), 0)
    y1 = min(int(cy + r + soft + 2), h)
    if x0 >= x1 or y0 >= y1:
        return img
    xs = (np.arange(x0, x1, dtype=F32) + 0.5 - cx) * aspect
    ys = np.arange(y0, y1, dtype=F32) + 0.5 - cy
    d = np.sqrt(xs[None, :] ** 2 + ys[:, None] ** 2)
    a = np.clip((r - d) / max(soft, 1e-3) + 0.5, 0.0, 1.0) * v
    sub = img[y0:y1, x0:x1]
    if mode == "max":
        np.maximum(sub, a, out=sub)
    elif mode == "add":
        sub += a
    elif mode == "set":
        sub[a > 0] = a[a > 0]
    return img


def glow(img, cx, cy, radius, v=1.0, aspect=1.0, mode="add"):
    """Gaussian blob, ``radius`` ~ 1 sigma (in pixel-height units)."""
    h, w = img.shape
    R = radius * 3.0
    x0 = max(int(cx - R / aspect), 0)
    x1 = min(int(cx + R / aspect) + 1, w)
    y0 = max(int(cy - R), 0)
    y1 = min(int(cy + R) + 1, h)
    if x0 >= x1 or y0 >= y1:
        return img
    xs = (np.arange(x0, x1, dtype=F32) + 0.5 - cx) * aspect
    ys = np.arange(y0, y1, dtype=F32) + 0.5 - cy
    g = np.exp(-(xs[None, :] ** 2 + ys[:, None] ** 2) / (2 * radius * radius)) * v
    sub = img[y0:y1, x0:x1]
    if mode == "add":
        sub += g
    else:
        np.maximum(sub, g, out=sub)
    return img


# --------------------------------------------------------------------- blurs
def box_blur(img, r=1, axis=None):
    """Separable box blur of radius r via cumulative sums (edge-clamped)."""
    if r <= 0:
        return img
    out = img.astype(F32, copy=True)
    axes = (0, 1) if axis is None else (axis,)
    for ax in axes:
        pad = [(0, 0), (0, 0)]
        pad[ax] = (r + 1, r)
        p = np.pad(out, pad, mode="edge")
        c = np.cumsum(p, axis=ax, dtype=np.float64)
        n = out.shape[ax]
        if ax == 0:
            out = ((c[2 * r + 1: 2 * r + 1 + n] - c[0:n]) / (2 * r + 1)).astype(F32)
        else:
            out = ((c[:, 2 * r + 1: 2 * r + 1 + n] - c[:, 0:n]) / (2 * r + 1)).astype(F32)
    return out


def blur(img, sigma=1.0):
    """Approximate gaussian blur with three box passes."""
    if sigma <= 0.3:
        return img
    r = max(int(round(sigma * 0.9)), 1)
    out = img
    for _ in range(3):
        out = box_blur(out, r)
    return out


def dilate(mask_or_img, r=1):
    """Grey-scale dilation (max filter) with a (2r+1)^2 square."""
    a = mask_or_img
    out = a.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx == 0 and dy == 0:
                continue
            np.maximum(out, shift(a, dx, dy), out=out)
    return out


def shift(img, dx, dy, fill=0):
    """Integer shift without wrap-around."""
    out = np.full_like(img, fill)
    h, w = img.shape
    xs0, xs1 = max(dx, 0), min(w + dx, w)
    ys0, ys1 = max(dy, 0), min(h + dy, h)
    if xs0 < xs1 and ys0 < ys1:
        out[ys0:ys1, xs0:xs1] = img[ys0 - dy: ys1 - dy, xs0 - dx: xs1 - dx]
    return out


def resize_nearest(img, h, w):
    ys = (np.arange(h) * img.shape[0] / h).astype(np.int64)
    xs = (np.arange(w) * img.shape[1] / w).astype(np.int64)
    return img[ys[:, None], xs[None, :]]


def sample_bilinear(img, x, y):
    """Sample ``img`` at float pixel coords (clamped)."""
    h, w = img.shape[:2]
    x = np.clip(np.asarray(x, dtype=F32) - 0.5, 0, w - 1.001)
    y = np.clip(np.asarray(y, dtype=F32) - 0.5, 0, h - 1.001)
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    fx = x - x0
    fy = y - y0
    a = img[y0, x0]
    b = img[y0, x0 + 1]
    c = img[y0 + 1, x0]
    d = img[y0 + 1, x0 + 1]
    if img.ndim == 3:
        fx = fx[..., None]
        fy = fy[..., None]
    return a + (b - a) * fx + (c - a) * fy + (a - b - c + d) * fx * fy


def grid(h, w):
    """Pixel-centre coordinate grids (ys, xs) of shape (h, w)."""
    ys, xs = np.mgrid[0:h, 0:w].astype(F32)
    return ys + 0.5, xs + 0.5

# ----------------------------------------------------------------------------
# Fast depth-tested splatting (promoted from plate II; see zsplat_fast)

_MAXKEY = np.iinfo(np.int64).max
_IDBITS = 21
_IDMASK = (1 << _IDBITS) - 1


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
            key = np.repeat((zq << _IDBITS) | np.arange(base, base + n, dtype=np.int64), size * size)
            ok = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
            idx_l.append((ys * w + xs)[ok])
            key_l.append(key[ok])
        base += n
    if not idx_l:
        return own.reshape(h, w), dep.reshape(h, w)
    zb = np.full(h * w, _MAXKEY, dtype=np.int64)
    np.minimum.at(zb, np.concatenate(idx_l), np.concatenate(key_l))
    cov = zb != _MAXKEY
    kk = zb[cov]
    own[cov] = kk & _IDMASK
    dep[cov] = (kk >> _IDBITS).astype(F32) * F32(1.0 / (1 << 24))
    return own.reshape(h, w), dep.reshape(h, w)


def _shifted_fill(a, dx, dy, fill):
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
        d = _shifted_fill(dep, dx, dy, np.inf)
        cnt += d < lim
        b = d < best_d
        best_d[b] = d[b]
        best_o[b] = _shifted_fill(own, dx, dy, -1)[b]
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
