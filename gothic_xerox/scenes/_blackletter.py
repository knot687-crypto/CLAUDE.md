"""Blackletter (Fraktur) text for the light buffer -- numpy only, no font files.

The glyphs are the quadratic outlines of UnifrakturCook (OFL 1.1, see
``_blackletter_glyphs.py``) decoded once at first use, flattened to polygons
at the requested size and filled with a non-zero-winding scanline rasteriser
with 4x4 anti-aliasing.  Rendered strings are cached.

Typical use inside a scene::

    from . import _blackletter as bl

    w, asc, desc = bl.measure("Gothic Xerox", size=56, aspect=f.aspect)
    bl.draw(f.lum, "Gothic Xerox", f.w / 2, f.h / 2, size=56, aspect=f.aspect,
            align="center", valign="center")

``size`` is the em height in buffer pixels (rows of the light buffer); the
cap height is ~0.75 em and the x-height ~0.53 em.  ``aspect`` is the pixel
width/height ratio of the buffer (``Frame.aspect``) so letters keep their
true proportions.  Characters outside A-Z a-z 0-9 and ``.,;:!?&-'"()·``
advance like a space.

Grid hinting (``draw(..., hint=(f.sx, f.sy))`` / ``render_hinted``): the
glyph cells of a terminal are coarse (2 x 4 px), and a stem whose edge falls
mid-cell becomes a column of bracket glyphs.  The hinter finds the vertical
stems of the outlines (paired left/right near-vertical edge runs), rounds
each stem width to whole cells and snaps it to the cell columns, then warps
the whole line with one monotone piecewise-linear x map, so stems become
clean full-cell columns and the counters between them stay at least one cell
wide.  Put the baseline on a cell-row boundary and pick an em size whose
x-height is a whole number of rows (``xheight_size``) to snap the key
horizontals too.  ``embolden`` offsets the outlines outward (miter join, px)
before hinting, so hairlines survive small sizes.
"""
from __future__ import annotations

import base64
import math
import struct
import zlib
from functools import lru_cache

import numpy as np

F32 = np.float32

__all__ = ["font", "measure", "render", "render_hinted", "draw", "fit_size", "xheight_size", "outlines"]


# ----------------------------------------------------------------------------
# decoding
# ----------------------------------------------------------------------------
class _Font:
    def __init__(self, blob):
        raw = zlib.decompress(base64.b64decode(blob))
        if raw[:4] != b"BLK1":
            raise ValueError("bad blackletter data")
        off = 4
        (self.upm, self.ascent, self.descent, self.xheight, self.capheight, n) = struct.unpack_from("<HhhhhH", raw, off)
        off += struct.calcsize("<HhhhhH")
        self.glyphs = {}
        for _ in range(n):
            cp, adv, nc = struct.unpack_from("<IHH", raw, off)
            off += 8
            sizes = list(struct.unpack_from("<%dH" % nc, raw, off)) if nc else []
            off += 2 * nc
            npts = sum(sizes)
            on = np.frombuffer(raw, dtype=np.uint8, count=npts, offset=off).astype(bool)
            off += npts
            d = np.frombuffer(raw, dtype="<i2", count=2 * npts, offset=off).astype(np.int64).reshape(-1, 2)
            off += 4 * npts
            pts = np.cumsum(d, axis=0) if npts else d
            contours = []
            s = 0
            for k in sizes:
                contours.append((pts[s:s + k].astype(F32), on[s:s + k]))
                s += k
            self.glyphs[chr(cp)] = (adv, contours)
        (npairs,) = struct.unpack_from("<H", raw, off)
        off += 2
        self.kern = {}
        for _ in range(npairs):
            a, b, v = struct.unpack_from("<HHh", raw, off)
            off += 6
            self.kern[(chr(a), chr(b))] = v
        self.space = self.glyphs.get(" ", (int(self.upm * 0.3), []))[0]
        # true ink extents of the whole set (font units, y up)
        ys = [c[0][:, 1] for g in self.glyphs.values() for c in g[1]]
        allys = np.concatenate(ys) if ys else np.zeros(1)
        self.ink_top = float(allys.max())
        self.ink_bottom = float(allys.min())


_FONT = None


def font():
    """The decoded font (lazy, process-wide)."""
    global _FONT
    if _FONT is None:
        from ._blackletter_glyphs import DATA

        _FONT = _Font("".join(DATA))
    return _FONT


# ----------------------------------------------------------------------------
# geometry
# ----------------------------------------------------------------------------
def _contour_polyline(pts, on, scale_x, scale_y, ox, oy):
    """TrueType quadratic contour -> closed polyline in pixel coords (y down)."""
    n = len(pts)
    if n == 0:
        return None
    # expand implied on-curve points between consecutive off-curve points
    P = []
    O = []
    for i in range(n):
        j = (i + 1) % n
        P.append(pts[i])
        O.append(bool(on[i]))
        if not on[i] and not on[j]:
            P.append((pts[i] + pts[j]) * 0.5)
            O.append(True)
    P = np.asarray(P, dtype=F32)
    O = np.asarray(O, dtype=bool)
    if not O.any():  # all off-curve (circle-like): start at an implied midpoint
        P = np.vstack([(P[0] + P[1]) * 0.5, P[1:], P[:1]])
        O = np.concatenate([[True], O[1:], O[:1]])
    # rotate so the sequence starts on-curve
    k = int(np.argmax(O))
    P = np.roll(P, -k, axis=0)
    O = np.roll(O, -k)
    # to pixel space
    X = ox + P[:, 0] * scale_x
    Y = oy - P[:, 1] * scale_y
    Q = np.stack([X, Y], 1)
    out = [Q[0]]
    m = len(Q)
    i = 0
    while i < m:
        a = Q[i]
        b = Q[(i + 1) % m]
        if O[(i + 1) % m]:
            out.append(b)
            i += 1
        else:
            c = Q[(i + 2) % m]
            L = float(np.hypot(*(b - a)) + np.hypot(*(c - b)))
            steps = int(min(max(math.ceil(L / 1.2), 2), 32))
            t = np.linspace(0.0, 1.0, steps + 1, dtype=F32)[1:, None]
            seg = (1 - t) ** 2 * a + 2 * (1 - t) * t * b + t * t * c
            out.extend(seg)
            i += 2
    return np.asarray(out, dtype=F32)


def _layout(text, tracking):
    """Pen positions (font units) for each drawable glyph + total advance."""
    f = font()
    x = 0.0
    items = []
    prev = None
    for ch in text:
        g = f.glyphs.get(ch)
        if prev is not None:
            x += f.kern.get((prev, ch), 0)
        if g is None or ch == " ":
            x += f.space + tracking * f.upm
            prev = None
            continue
        adv, contours = g
        if contours:
            items.append((x, contours))
        x += adv + tracking * f.upm
        prev = ch
    if text and text[-1] != " ":
        x -= tracking * f.upm
    return items, x


def outlines(text, size, aspect=1.0, tracking=0.0, x=0.0, y=0.0):
    """Polylines (list of (N,2) arrays, pixel coords, y down) of ``text`` with the
    pen starting at (x, y) = left edge on the baseline.  Useful for stroke /
    engraving effects or for animating a pen along the outline."""
    f = font()
    sy = size / f.upm
    sx = sy / aspect
    items, _ = _layout(text, tracking)
    polys = []
    for (px, contours) in items:
        for (pts, on) in contours:
            pl = _contour_polyline(pts, on, sx, sy, x + px * sx, y)
            if pl is not None and len(pl) > 2:
                polys.append(pl)
    return polys


def _fill_nonzero(polys, H, W):
    """Non-zero winding fill of closed polylines -> bool mask (H, W), pixel centres."""
    if not polys:
        return np.zeros((H, W), dtype=bool)
    segs = []
    for p in polys:
        q = np.roll(p, -1, axis=0)
        segs.append(np.concatenate([p, q], axis=1))
    e = np.concatenate(segs, axis=0).astype(np.float64)
    x0, y0, x1, y1 = e[:, 0], e[:, 1], e[:, 2], e[:, 3]
    dy = y1 - y0
    keep = dy != 0
    x0, y0, x1, y1, dy = x0[keep], y0[keep], x1[keep], y1[keep], dy[keep]
    d = np.where(dy > 0, 1, -1)
    ya = np.minimum(y0, y1)
    yb = np.maximum(y0, y1)
    j0 = np.clip(np.ceil(ya - 0.5), 0, H).astype(np.int64)
    j1 = np.clip(np.ceil(yb - 0.5), 0, H).astype(np.int64)  # exclusive
    n = np.maximum(j1 - j0, 0)
    tot = int(n.sum())
    if tot == 0:
        return np.zeros((H, W), dtype=bool)
    seg = np.repeat(np.arange(n.size), n)
    starts = np.cumsum(n) - n
    j = j0[seg] + (np.arange(tot) - np.repeat(starts, n))
    yc = j + 0.5
    t = (yc - y0[seg]) / dy[seg]
    xc = x0[seg] + t * (x1 - x0)[seg]
    k = np.clip(np.floor(xc - 0.5).astype(np.int64) + 1, 0, W)
    acc = np.bincount(j * (W + 1) + k, weights=d[seg], minlength=H * (W + 1)).reshape(H, W + 1)
    wind = np.cumsum(acc, axis=1)[:, :W]
    return np.abs(wind) > 0.5


# ----------------------------------------------------------------------------
# emboldening and grid hinting (pixel space, y down)
# ----------------------------------------------------------------------------
# TrueType contours keep the filled side on the right of travel (y up).  In the
# y-down pixel space used here that makes (t_y, -t_x) the outward normal of an
# edge with unit direction t, and an edge travelling up the screen (dy < 0) the
# *left* side of a stem.
def _offset_polys(polys, d):
    """Embolden: move each vertex of the closed polylines ``d`` px outward (limited miter)."""
    if not d:
        return polys
    out = []
    for p in polys:
        e = np.roll(p, -1, axis=0) - p
        keep = np.hypot(e[:, 0], e[:, 1]) > 1e-4
        if keep.sum() < 3:
            out.append(p)
            continue
        p = p[keep].astype(np.float64)
        e = np.roll(p, -1, axis=0) - p
        t = e / np.hypot(e[:, 0], e[:, 1])[:, None]
        n = np.stack([t[:, 1], -t[:, 0]], 1)
        n_prev = np.roll(n, 1, axis=0)
        den = np.maximum(1.0 + (n_prev * n).sum(1), 0.45)  # miter limit ~2.1 d
        out.append((p + (n_prev + n) / den[:, None] * d).astype(F32))
    return out


def _vertical_runs(p, max_slope, min_len):
    """Near-vertical runs of a closed polyline: [(x, y0, y1, dir)], dir = sign(dy)."""
    e = np.roll(p, -1, axis=0) - p
    adx, ady = np.abs(e[:, 0]), np.abs(e[:, 1])
    sg = np.where((ady > 1e-6) & (adx <= max_slope * ady), np.sign(e[:, 1]), 0.0)
    if not sg.any():
        return []
    ch = np.flatnonzero(sg != np.roll(sg, 1))
    if ch.size == 0:
        return []
    k = int(ch[0])
    sg, P, E = np.roll(sg, -k), np.roll(p, -k, axis=0), np.roll(e, -k, axis=0)
    cuts = np.flatnonzero(np.diff(sg)) + 1
    out = []
    for a, b in zip(np.r_[0, cuts], np.r_[cuts, len(sg)]):
        if sg[a] == 0:
            continue
        ly = np.abs(E[a:b, 1])
        L = float(ly.sum())
        if L < min_len:
            continue
        xs = np.r_[P[a:b, 0], P[a:b, 0] + E[a:b, 0]]
        if xs.max() - xs.min() > max(1.0, 0.16 * L):  # a slow diagonal, not a stem side
            continue
        ys = np.r_[P[a:b, 1], P[a:b, 1] + E[a:b, 1]]
        x = float(((P[a:b, 0] + 0.5 * E[a:b, 0]) * ly).sum() / L)
        out.append((x, float(ys.min()), float(ys.max()), int(sg[a])))
    return out


def _find_stems(polys, max_stem, min_len, max_slope=0.22):
    """Pair left/right vertical edge runs into stems: sorted [(x_left, x_right, height)]."""
    runs = [r for p in polys for r in _vertical_runs(p, max_slope, min_len)]
    lefts = sorted((r for r in runs if r[3] < 0), key=lambda r: r[0])
    rights = [r for r in runs if r[3] > 0]
    used = set()
    stems = []
    for (xl, a0, a1, _) in lefts:
        best = None
        for j, (xr, b0, b1, _) in enumerate(rights):
            w = xr - xl
            if j in used or w <= 0.3 or w > max_stem:
                continue
            if min(a1, b1) - max(a0, b0) < 0.4 * min(a1 - a0, b1 - b0):
                continue
            if best is None or w < best[1]:
                best = (j, w)
        if best is not None:
            used.add(best[0])
            xr, b0, b1, _ = rights[best[0]]
            stems.append((xl, xr, min(a1 - a0, b1 - b0)))
    stems.sort()
    return stems


def _hint_controls(stems, g):
    """Snap stems to whole cells of width ``g`` (left to right, never closing a
    counter): returns the (x_old, x_new) control points of the x warp."""
    xo, xn = [], []
    pr_o, pr_n = -1e9, -1e9
    for (xl, xr, _h) in stems:
        if xl < pr_o + 0.25:  # overlaps the previous stem (overlapping contours)
            continue
        ws = max(g, math.floor((xr - xl) / g + 0.5) * g)
        nl = math.floor((0.5 * (xl + xr - ws)) / g + 0.5) * g
        min_gap = g if xl - pr_o >= 0.6 else 0.0
        nl = max(nl, pr_n + min_gap)
        xo += [xl, xr]
        xn += [nl, nl + ws]
        pr_o, pr_n = xr, nl + ws
    return np.asarray(xo, np.float64), np.asarray(xn, np.float64)


def _warp_x(polys, xo, xn):
    if xo.size == 0:
        return polys
    dn = xn - xo
    out = []
    for p in polys:
        q = p.astype(np.float64)
        q[:, 0] += np.interp(q[:, 0], xo, dn)  # constant shift beyond the end stems
        out.append(q.astype(F32))
    return out


def _raster(polys, ss, pad=2):
    """AA coverage of closed polylines (pixel coords) -> (mask, x0, y0) with mask[0, 0] at (x0, y0)."""
    allp = np.concatenate(polys)
    x0 = int(math.floor(float(allp[:, 0].min()))) - pad
    y0 = int(math.floor(float(allp[:, 1].min()))) - pad
    W = int(math.ceil(float(allp[:, 0].max()))) - x0 + pad + 1
    H = int(math.ceil(float(allp[:, 1].max()))) - y0 + pad + 1
    org = np.array([x0, y0], dtype=np.float64)
    m = _fill_nonzero([(p.astype(np.float64) - org) * ss for p in polys], H * ss, W * ss)
    cov = m.reshape(H, ss, W, ss).mean(axis=(1, 3)).astype(F32)
    cov.setflags(write=False)
    return cov, x0, y0


@lru_cache(maxsize=32)
def _render_hinted_cached(text, size_q, aspect_q, tracking_q, fx_q, fy_q, gx, gy, emb_q, ss):
    size, aspect, tracking = size_q / 8.0, aspect_q / 1000.0, tracking_q / 1000.0
    fx, fy, emb = fx_q / 8.0, fy_q / 8.0, emb_q / 100.0
    f = font()
    sy = size / f.upm
    sx = sy / aspect
    items, _ = _layout(text, tracking)
    polys = []
    for (px, contours) in items:
        for (pts, on) in contours:
            pl = _contour_polyline(pts, on, sx, sy, fx + px * sx, fy)
            if pl is not None and len(pl) > 2:
                polys.append(pl)
    if not polys:
        return np.zeros((1, 1), F32), 0, 0, ()
    polys = _offset_polys(polys, emb)
    stems = ()
    if gx > 1:
        xh = f.xheight * sy
        found = _find_stems(polys, max_stem=0.24 * size / aspect, min_len=max(3.0, 0.2 * xh))
        xo, xn = _hint_controls(found, gx)
        polys = _warp_x(polys, xo, xn)
        stems = tuple(zip(xn[0::2].tolist(), xn[1::2].tolist()))
    cov, x0, y0 = _raster(polys, ss)
    return cov, x0, y0, stems


def render_hinted(text, size, aspect=1.0, x=0.0, y=0.0, grid=(2, 4), embolden=0.0, tracking=0.0, ss=4):
    """Grid-hinted (and optionally emboldened) coverage mask of ``text`` with its
    pen (left edge, baseline) at absolute buffer pixel ``(x, y)``.

    ``grid`` = (cell width, cell height) in px, e.g. ``(f.sx, f.sy)``; None
    disables the stem snapping (``embolden`` still applies).  Returns
    ``(mask, x0, y0, stems)``: mask[0, 0] sits at absolute pixel (x0, y0) and
    ``stems`` lists the snapped stems as absolute (x_left, x_right) pairs.
    The mask is cached and read-only."""
    gx, gy = (int(grid[0]), int(grid[1])) if grid else (1, 1)
    bx = math.floor(x / gx) * gx
    by = math.floor(y / gy) * gy
    cov, x0, y0, stems = _render_hinted_cached(
        text, int(round(size * 8)), int(round(aspect * 1000)), int(round(tracking * 1000)),
        int(round((x - bx) * 8)), int(round((y - by) * 8)), gx, gy, int(round(embolden * 100)), int(ss),
    )
    return cov, bx + x0, by + y0, tuple((bx + a, bx + b) for (a, b) in stems)


def xheight_size(rows, cell_h):
    """Em size (px) whose x-height spans exactly ``rows`` cell rows of ``cell_h`` px."""
    return rows * cell_h * font().upm / float(font().xheight)


# ----------------------------------------------------------------------------
# public API
# ----------------------------------------------------------------------------
def measure(text, size, aspect=1.0, tracking=0.0):
    """(advance_width_px, ascent_px, descent_px) for ``text`` at em ``size``.

    Ascent/descent are the font's typographic extents (stable for layout);
    use ``render`` for exact ink bounds."""
    f = font()
    _, adv = _layout(text, tracking)
    sy = size / f.upm
    return adv * sy / aspect, f.ascent * sy, -f.descent * sy


def fit_size(text, max_w, max_h, aspect=1.0, tracking=0.0, lo=6.0, hi=400.0):
    """Largest em size whose advance fits ``max_w`` px and ascent+descent fits ``max_h`` px."""
    f = font()
    _, adv = _layout(text, tracking)
    if adv <= 0:
        return hi
    s_w = max_w * aspect * f.upm / adv
    s_h = max_h * f.upm / float(f.ascent - f.descent)
    return float(max(lo, min(hi, s_w, s_h)))


@lru_cache(maxsize=64)
def _render_cached(text, size_q, aspect_q, tracking_q, fx_q, fy_q, ss):
    size = size_q / 8.0
    aspect = aspect_q / 1000.0
    tracking = tracking_q / 1000.0
    fx = fx_q / 4.0
    fy = fy_q / 4.0
    f = font()
    sy = size / f.upm
    sx = sy / aspect
    items, adv = _layout(text, tracking)
    pad = 2
    # ink-ish bounds in pixels relative to pen (left, baseline)
    xmin, xmax = 0.0, adv * sx
    for (px, contours) in items:
        for (pts, _on) in contours:
            if len(pts):
                xmin = min(xmin, float((px + pts[:, 0].min()) * sx))
                xmax = max(xmax, float((px + pts[:, 0].max()) * sx))
    top = f.ink_top * sy
    bot = -f.ink_bottom * sy
    ox = int(math.floor(xmin)) - pad
    oy = -int(math.ceil(top)) - pad  # mask row 0 is this many px relative to baseline
    W = int(math.ceil(xmax)) - ox + pad + 1
    H = int(math.ceil(bot)) - oy + pad + 1
    polys = []
    for (px, contours) in items:
        for (pts, on) in contours:
            pl = _contour_polyline(pts, on, sx * ss, sy * ss, (px * sx - ox + fx) * ss, (-oy + fy) * ss)
            if pl is not None and len(pl) > 2:
                polys.append(pl)
    m = _fill_nonzero(polys, H * ss, W * ss)
    cov = m.reshape(H, ss, W, ss).mean(axis=(1, 3)).astype(F32)
    cov.setflags(write=False)
    return cov, ox, oy


def render(text, size, aspect=1.0, tracking=0.0, frac=(0.0, 0.0), ss=4):
    """Anti-aliased coverage mask for ``text``.

    Returns ``(mask, ox, oy)``: ``mask`` is float32 (H, W) in [0, 1] and the
    pen origin (left edge on the baseline) sits at mask pixel ``(-ox, -oy)``,
    i.e. mask[0, 0] is at (pen_x + ox, baseline_y + oy).  The returned array
    is cached and read-only -- copy before modifying."""
    return _render_cached(
        text, int(round(size * 8)), int(round(aspect * 1000)), int(round(tracking * 1000)),
        int(round(frac[0] * 4)) % 4, int(round(frac[1] * 4)) % 4, int(ss),
    )


def draw(lum, text, x, y, size, aspect=1.0, value=1.0, mode="max", align="left", valign="baseline",
         tracking=0.0, ss=4, hint=None, embolden=0.0):
    """Composite ``text`` into ``lum``.

    ``align``: 'left' | 'center' | 'right' -- x refers to the advance box.
    ``valign``: 'baseline' | 'center' (middle of cap height) | 'top' (cap line) -- y in pixels.
    ``mode``: 'max' | 'add' | 'set' | 'mul' (multiply-darken by 1 - mask*value).
    ``hint``: (cell w, cell h) px to snap stems to the cell grid; ``embolden``: outline offset px.
    Returns the pixel bbox ``(x0, y0, x1, y1)`` of the stamped mask.
    """
    f = font()
    adv, _, _ = measure(text, size, aspect, tracking)
    if align == "center":
        x = x - adv / 2.0
    elif align == "right":
        x = x - adv
    sy = size / f.upm
    if valign == "center":
        y = y + f.capheight * sy / 2.0
    elif valign == "top":
        y = y + f.capheight * sy
    if hint or embolden:
        mask, x0, y0, _ = render_hinted(text, size, aspect, x, y, hint, embolden, tracking, ss)
    else:
        ix, iy = int(math.floor(x)), int(math.floor(y))
        mask, ox, oy = render(text, size, aspect, tracking, (x - ix, y - iy), ss)
        x0, y0 = ix + ox, iy + oy
    h, w = lum.shape
    H, W = mask.shape
    a0, b0 = max(0, -y0), max(0, -x0)
    a1, b1 = min(H, h - y0), min(W, w - x0)
    if a0 >= a1 or b0 >= b1:
        return (x0, y0, x0 + W, y0 + H)
    sub = lum[y0 + a0:y0 + a1, x0 + b0:x0 + b1]
    m = mask[a0:a1, b0:b1] * value
    if mode == "max":
        np.maximum(sub, m, out=sub)
    elif mode == "add":
        sub += m
    elif mode == "set":
        sub[...] = np.where(mask[a0:a1, b0:b1] > 0, m, sub)
    elif mode == "mul":
        sub *= 1.0 - np.clip(m, 0.0, 1.0)
    return (x0, y0, x0 + W, y0 + H)
