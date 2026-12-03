"""The per-frame render target handed to scenes.

A scene draws *light* into ``frame.lum`` (float32, shape ``(h, w)`` =
``(rows*sy, cols*sx)``; 0 = black, 1 = full white, >1 = overexposed) and may
queue *overlay* operations that are stamped onto the character grid after
the ASCII conversion (crisp text, leader lines, labels...).

Overlay coordinates are terminal cells (col, row).  ``ink`` is the
character's strength in [0, 1] (1 = brightest in dark mode / blackest in
paper mode).
"""
from __future__ import annotations

import math

import numpy as np

F32 = np.float32
CELL_ASPECT = 0.5  # width / height of a terminal cell (tunable via --cell-aspect)


class Frame:
    def __init__(self, cols, rows, sx=2, sy=4, cell_aspect=CELL_ASPECT):
        self.cols = int(cols)
        self.rows = int(rows)
        self.sx = int(sx)
        self.sy = int(sy)
        self.w = self.cols * self.sx
        self.h = self.rows * self.sy
        self.cell_aspect = float(cell_aspect)
        #: pixel width / pixel height of ``lum`` (1.0 for 2x4 at 0.5 cells)
        self.aspect = self.cell_aspect * self.sy / self.sx
        self.lum = np.zeros((self.h, self.w), dtype=F32)
        self.ops = []
        self.fx = {}  # per-frame copier overrides, e.g. {"grain": 0.0}
        self.glyph_mode = None  # per-frame mapper override
        self.copier = None  # set by the engine (read-only for scenes)
        self.t = 0.0
        self.paper = False

    # ------------------------------------------------------------- housekeeping
    def clear(self, value=0.0):
        self.lum.fill(value)
        self.ops.clear()
        self.fx.clear()
        self.glyph_mode = None

    @property
    def bar(self):
        """The copier's scan bar (see xerox.Bar) or None."""
        return None if self.copier is None else self.copier.bar

    # coordinate helpers
    def cell_of_px(self, x, y):
        return x / self.sx, y / self.sy

    def px_of_cell(self, col, row):
        return (col + 0.5) * self.sx, (row + 0.5) * self.sy

    # ----------------------------------------------------------------- overlays
    def text(self, col, row, s, ink=1.0, align="left", transparent=True, lock=True, wear=True):
        """Write a string onto the character grid."""
        self.ops.append(("text", int(round(row)), float(col), str(s), float(ink), align, transparent, lock, wear))

    def put(self, col, row, ch, ink=1.0, lock=True):
        self.ops.append(("text", int(round(row)), float(col), ch, float(ink), "left", False, lock, False))

    def line(self, c0, r0, c1, r1, ink=0.8, char=None, lock=True, skip_start=0, skip_end=0):
        """ASCII line between two cell positions (chars chosen by slope)."""
        self.ops.append(("line", float(c0), float(r0), float(c1), float(r1), float(ink), char, lock,
                         int(skip_start), int(skip_end)))

    def leader(self, ax, ay, tx, ty, label, ink=0.9, dot="o", side=None, gap=1):
        """Engraving-style callout: anchor dot, diagonal, horizontal rule, label.

        ``(ax, ay)`` anchor cell, ``(tx, ty)`` where the label text starts
        (or ends when the label is on the left side).
        """
        self.ops.append(("leader", float(ax), float(ay), float(tx), float(ty), str(label), float(ink), dot,
                         side, int(gap)))

    def box(self, c0, r0, c1, r1, ink=0.7, style="single"):
        self.ops.append(("box", int(c0), int(r0), int(c1), int(r1), float(ink), style))

    def custom(self, fn):
        """``fn(chars, ink, lock)`` is called after conversion (advanced use)."""
        self.ops.append(("custom", fn))


# ---------------------------------------------------------------------------
# overlay rasterisation on the character grid
# ---------------------------------------------------------------------------
def _put(chars, ink, lock, r, c, ch, v, lk):
    rows, cols = chars.shape
    if 0 <= r < rows and 0 <= c < cols:
        chars[r, c] = ch
        ink[r, c] = v
        if lk:
            lock[r, c] = True


def _slope_char(dx, dy):
    """Glyph for a line direction (dy in cell rows, rows ~2x taller)."""
    ang = math.degrees(math.atan2(-dy * 2.0, dx)) % 180.0
    if ang < 22.5 or ang >= 157.5:
        return "-"
    if ang < 67.5:
        return "/"
    if ang < 112.5:
        return "|"
    return "\\"


def _draw_line(chars, ink, lock, c0, r0, c1, r1, v, char, lk, skip_start=0, skip_end=0):
    dx = c1 - c0
    dy = r1 - r0
    n = int(max(abs(dx), abs(dy) * 1.0, 1) + 1)
    ch = char or _slope_char(dx, dy)
    pts = []
    last = None
    for i in range(n + 1):
        t = i / n
        c = int(round(c0 + dx * t))
        r = int(round(r0 + dy * t))
        if (r, c) != last:
            pts.append((r, c))
            last = (r, c)
    end = len(pts) - skip_end
    for (r, c) in pts[skip_start:end]:
        _put(chars, ink, lock, r, c, ch, v, lk)


def _draw_text(chars, ink, lock, row, col, s, v, align, transparent, lk):
    rows, cols = chars.shape
    if not (0 <= row < rows):
        return
    n = len(s)
    if align == "center":
        c0 = int(round(col - n / 2.0))
    elif align == "right":
        c0 = int(round(col - n + 1))
    else:
        c0 = int(round(col))
    for i, ch in enumerate(s):
        c = c0 + i
        if 0 <= c < cols:
            if transparent and ch == " ":
                continue
            chars[row, c] = ch
            ink[row, c] = v
            if lk:
                lock[row, c] = True


def _draw_leader(chars, ink, lock, ax, ay, tx, ty, label, v, dot, side, gap):
    rows, cols = chars.shape
    ax_i, ay_i = int(round(ax)), int(round(ay))
    tx_i, ty_i = int(round(tx)), int(round(ty))
    if side is None:
        side = "right" if tx >= ax else "left"
    # elbow: go diagonally until reaching the label row, then horizontally
    dyr = ty_i - ay_i
    sgn = 1 if side == "right" else -1
    ex = ax_i + sgn * abs(dyr) * 2  # rows are ~2x taller -> 2 cols per row diagonal
    # clamp elbow so it does not overshoot the label
    if (sgn > 0 and ex > tx_i - gap - 1) or (sgn < 0 and ex < tx_i + gap + 1):
        ex = tx_i - sgn * (gap + 1)
    if dyr != 0:
        _draw_line(chars, ink, lock, ax_i, ay_i, ex, ty_i, v * 0.85, None, True, skip_start=1)
    hx0 = ex + (sgn if dyr != 0 else sgn)
    hx1 = tx_i - sgn * (gap + 1)
    if (hx1 - hx0) * sgn >= 0:
        lo, hi = min(hx0, hx1), max(hx0, hx1)
        for c in range(lo, hi + 1):
            _put(chars, ink, lock, ty_i, c, "_" if dyr < 0 else "-", v * 0.85, True)
    if dot:
        _put(chars, ink, lock, ay_i, ax_i, dot, v, True)
    if side == "right":
        _draw_text(chars, ink, lock, ty_i, tx_i, label, v, "left", False, True)
    else:
        _draw_text(chars, ink, lock, ty_i, tx_i, label, v, "right", False, True)


_BOX = {
    "single": ("+", "+", "+", "+", "-", "|"),
    "double": ("#", "#", "#", "#", "=", "|"),
    "round": (".", ".", "'", "'", "-", "|"),
}


def apply_overlays(ops, chars, ink, lock):
    for op in ops:
        kind = op[0]
        if kind == "text":
            _, row, col, s, v, align, transparent, lk, _wear = op
            _draw_text(chars, ink, lock, row, col, s, v, align, transparent, lk)
        elif kind == "line":
            _, c0, r0, c1, r1, v, ch, lk, s0, s1 = op
            _draw_line(chars, ink, lock, c0, r0, c1, r1, v, ch, lk, s0, s1)
        elif kind == "leader":
            _, ax, ay, tx, ty, label, v, dot, side, gap = op
            _draw_leader(chars, ink, lock, ax, ay, tx, ty, label, v, dot, side, gap)
        elif kind == "box":
            _, c0, r0, c1, r1, v, style = op
            tl, tr, bl, br, hz, vt = _BOX.get(style, _BOX["single"])
            for c in range(c0 + 1, c1):
                _put(chars, ink, lock, r0, c, hz, v, True)
                _put(chars, ink, lock, r1, c, hz, v, True)
            for r in range(r0 + 1, r1):
                _put(chars, ink, lock, r, c0, vt, v, True)
                _put(chars, ink, lock, r, c1, vt, v, True)
            _put(chars, ink, lock, r0, c0, tl, v, True)
            _put(chars, ink, lock, r0, c1, tr, v, True)
            _put(chars, ink, lock, r1, c0, bl, v, True)
            _put(chars, ink, lock, r1, c1, br, v, True)
        elif kind == "custom":
            op[1](chars, ink, lock)
