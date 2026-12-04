"""Original constructivist Cyrillic display letters for Plate III (БУНТ).

Drawn for this project on a cap-height-100 grid (y up from the baseline).
Heavy, condensed, strictly geometric forms in the spirit of 1920s
constructivist poster lettering: uniform stems, square counters, 45-degree
chamfers, one stencil cut per letter so they read as cut card / stencilled
paint rather than a stock typeface:

    Б  flag bar with a slanted end, stencil-cut free of the stem;
       chamfered bowl with a large square counter
    У  symmetric V whose right arm runs on to the baseline as the
       descender; deep crotch with an ink trap
    Н  crossbar welded to the left stem, stencil gap at the right
    Т  bar separated from the stem by a stencil gap
    !  tapered wedge over a square dot

Stems 23-24 units, horizontals 19-20 (optical compensation), counters
>= 21 units so they survive at 10 terminal rows.  Each glyph is
(advance, [filled polygons], [cut-out polygons]).
"""
from __future__ import annotations

import numpy as np

from ..engine import raster as rs

CAP = 100.0
TRACK = 9.0  # inter-letter space (units)

GLYPHS = {
    "Б": (66.0, [
        [(0, 0), (24, 0), (24, 100), (0, 100)],                         # stem
        [(29, 80), (58, 80), (66, 100), (29, 100)],                     # flag, stencil gap 24..29
        [(24, 0), (52, 0), (66, 14), (66, 46), (52, 60), (24, 60)],     # chamfered bowl
    ], [
        [(24, 19), (45, 19), (45, 41), (24, 41)],                       # counter
    ]),
    "У": (66.0, [
        [(44, 100), (66, 100), (32, 0), (10, 0)],                       # right arm + descender
        [(0, 100), (22, 100), (44.2, 36), (22.2, 36)],                  # left arm, ends inside it
    ], [
        [(30.4, 71.5), (35.8, 71.5), (33.1, 59.0)],                     # ink trap under the crotch
    ]),
    "Н": (70.0, [
        [(0, 0), (23, 0), (23, 100), (0, 100)],
        [(47, 0), (70, 0), (70, 100), (47, 100)],
        [(23, 40), (42, 40), (42, 60), (23, 60)],                       # crossbar, stencil gap 42..47
    ], []),
    "Т": (68.0, [
        [(0, 80), (68, 80), (68, 100), (0, 100)],
        [(22, 0), (46, 0), (46, 75), (22, 75)],                         # stem, stencil gap 75..80
    ], []),
    "!": (26.0, [
        [(0, 100), (26, 100), (19, 30), (7, 30)],                       # tapered wedge
        [(3, 0), (23, 0), (23, 20), (3, 20)],                           # square dot
    ], []),
}


def layout(word, track=TRACK):
    """Left x of every glyph and the total advance of ``word`` (units)."""
    xs = []
    x = 0.0
    for i, ch in enumerate(word):
        xs.append(x)
        x += GLYPHS[ch][0] + (track if i < len(word) - 1 else 0.0)
    return xs, x


def polygons(word, track=TRACK):
    """All (adds, subs) polygons of ``word`` placed on one baseline."""
    xs, total = layout(word, track)
    adds, subs = [], []
    for ch, x0 in zip(word, xs):
        _, a, s = GLYPHS[ch]
        adds += [[(x + x0, y) for (x, y) in p] for p in a]
        subs += [[(x + x0, y) for (x, y) in p] for p in s]
    return adds, subs, total


def rasterize(adds, subs, to_px, h, w, ss=4):
    """Anti-aliased coverage of polygons on an (h, w) pixel grid.

    ``to_px(poly_units) -> (N, 2)`` maps unit coordinates to *supersampled*
    pixel coordinates of an (h*ss, w*ss) grid.
    """
    H, W = h * ss, w * ss
    m = np.zeros((H, W), dtype=bool)
    for p in adds:
        m |= rs.poly_mask(H, W, to_px(p))
    for p in subs:
        m &= ~rs.poly_mask(H, W, to_px(p))
    return m.reshape(h, ss, w, ss).mean(axis=(1, 3)).astype(np.float32)


def glyph_bitmap(word, ppu, pad=6.0, ss=4, track=TRACK):
    """Bitmap of ``word`` at ``ppu`` pixels per unit.

    Pixel (i, j) centre <-> units u = (j+0.5)/ppu - pad, v = CAP + pad - (i+0.5)/ppu.
    """
    adds, subs, total = polygons(word, track)
    w = int(np.ceil((total + 2 * pad) * ppu))
    h = int(np.ceil((CAP + 2 * pad) * ppu))

    def to_px(poly):
        p = np.asarray(poly, dtype=np.float64)
        return np.stack([(p[:, 0] + pad) * ppu * ss, (CAP + pad - p[:, 1]) * ppu * ss], 1)

    return rasterize(adds, subs, to_px, h, w, ss), total
