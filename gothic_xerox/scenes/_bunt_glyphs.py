"""Original constructivist Cyrillic display letters for Plate III (БУНТ).

Designed for this project on a cap-height-100 grid (y up from the baseline).
Heavy condensed geometric forms in the spirit of 1920s constructivist
posters, with stencil cuts so the letters read as cut card / stencilled
paint rather than a stock typeface:

    Б  chamfered bowl, top bar cut free of the stem with a slanted flag end
    У  straight descender, symmetric arms meeting at 40% height, ink trap
    Н  crossbar welded to the left stem, stencil gap at the right
    Т  bar separated from the stem by a stencil gap
    !  tapered wedge over a square dot

Stems are 24 units, horizontals 20 (optical compensation), counters >= 16.
Each glyph is (advance, [filled polygons], [cut-out polygons]).
"""
from __future__ import annotations

import numpy as np

from ..engine import raster as rs

CAP = 100.0
TRACK = 9.0  # inter-letter space (units)

GLYPHS = {
    "Б": (62.0, [
        [(0, 0), (24, 0), (24, 100), (0, 100)],                        # stem
        [(28, 80), (55, 80), (62, 100), (28, 100)],                    # flag bar, stencil-cut from stem
        [(24, 0), (48, 0), (62, 14), (62, 44), (48, 58), (24, 58)],    # chamfered bowl
    ], [
        [(24, 20), (41, 20), (41, 38), (24, 38)],                      # bowl counter
    ]),
    "У": (64.0, [
        [(40, 100), (64, 100), (30, 0), (6, 0)],                       # long arm / descender
        [(0, 100), (24, 100), (43.6, 40), (19.6, 40)],                 # short arm, merges at y=40
    ], [
        [(29.2, 77.8), (34.4, 77.8), (31.8, 69.0)],                    # ink trap deepening the crotch
    ]),
    "Н": (72.0, [
        [(0, 0), (24, 0), (24, 100), (0, 100)],
        [(48, 0), (72, 0), (72, 100), (48, 100)],
        [(24, 41), (44.5, 41), (44.5, 61), (24, 61)],                  # crossbar, stencil gap at the right
    ], []),
    "Т": (66.0, [
        [(0, 80), (66, 80), (66, 100), (0, 100)],
        [(21, 0), (45, 0), (45, 76), (21, 76)],                        # stem, stencil gap under the bar
    ], []),
    "!": (24.0, [
        [(0, 100), (24, 100), (18, 31), (6, 31)],                      # tapered wedge
        [(2, 0), (22, 0), (22, 20), (2, 20)],                          # square dot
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
