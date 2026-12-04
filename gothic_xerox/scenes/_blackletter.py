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
"""
from __future__ import annotations

import base64
import math
import struct
import zlib
from functools import lru_cache

import numpy as np

F32 = np.float32

__all__ = ["font", "measure", "render", "draw", "fit_size", "outlines"]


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
         tracking=0.0, ss=4):
    """Composite ``text`` into ``lum``.

    ``align``: 'left' | 'center' | 'right' -- x refers to the advance box.
    ``valign``: 'baseline' | 'center' (middle of cap height) | 'top' (cap line) -- y in pixels.
    ``mode``: 'max' | 'add' | 'set' | 'mul' (multiply-darken by 1 - mask*value).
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
