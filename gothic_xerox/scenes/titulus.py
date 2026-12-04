"""TAB. 0 -- TITULUS: the frontispiece that opens GOTHIC XEROX.

Storyboard (one loop = 21 s; autoplay leaves at 17.5 s while the copy decays)
------------------------------------------------------------------------------
 0.0 - 1.5  Black platen.  Only toner grain.  (When the show arrives here from
            another plate the engine's scan-wipe lands on this blank page.)
 1.5 - 4.1  PRINT.  A copier lamp sweeps left -> right.  Behind it the page
            *develops out of grain*: pixels pop in at random over ~0.8 s and
            flash overexposed before settling; overlay text types itself in
            column by column as the lamp passes.
 4.1 - 13   The copy lives.  Ornaments flicker like gilding in candle light
            (each crocket / finial / rule has its own flicker) while the
            title holds steady; a paper-feed slip jolts the page at 7.7 s and
            leaves a faint misregistered ghost that thickens with decay, a toner-starved band drifts across at
            11 s.  Generation loss creeps in (grain, dropout, bleed, contrast,
            text wear rise via ``frame.fx``).
 13 - 17    Nth generation: posterised toner, heavier ghost, worn letters.
 17 - 20.2  The toner gives out: the image dissolves back into grain.
 20.2 - 21  Black again -> seamless loop.

Composition
-----------
A late-gothic retable frame drawn into the light buffer (so it is printed,
grained and flickers like everything else): twin buttress shafts crowned by
crocketed pinnacles, a top rule carrying an ogee *accolade* with crockets
and a fleuron finial, a bottom rule, and a divider with a quatrefoil.  Inside:
the blackletter title (UnifrakturCook outlines rasterised by
``_blackletter``), the letter-spaced subtitle,
"INDEX TABULARUM" and a two-column table of the plates (overlay text, so it
stays crisp), a key hint, and marginalia (TAB. 0 / copy number / FRONTISPICIUM
/ ANNO MMXXVI).  Everything adapts from 80x24 to 260x80: the gable, pinnacles
and the glossed two-column index drop out progressively as space shrinks;
when one line would give an x-height of 4 rows or less (80x24) the frame is
stripped and the title is set in two staggered lines, Gothic / Xerox.

Title legibility (the centrepiece must read at a glance)
---------------------------------------------------------
* Size: the em is chosen so the x-height is a whole number of cell rows (8
  at 160x48, 11 at 220x64, 5 at 100x30 and in the stacked 80x24 layout),
  the largest that fits the width, condensed by at most 8 %.  The baseline
  sits on a row boundary, so the baseline and x-height are both snapped.
* Grid hinting (``_blackletter``): stems are found in the outlines, widened
  or narrowed to whole cells and snapped to the cell columns by one
  monotone x-warp, so they map to clean full columns, not ']@@@['.
* Flat overexposed face (FACE = 1.3): the mapper's flat-cell ramp holds a
  steady '@' (its top levels flicker between '%&@' below ~0.95), with no
  sheen or texture inside the strokes.
* Keyline: a separable box blur of the coverage x 9 knocks everything out
  to pure black about one cell round the letters, so counters and the
  gaps between letters stay dark (ornaments, ghost, toner band included).
* GLYPH_SET = the engine symbol set minus '<' '>' '~'.  Without brackets,
  edges come out as clean '|' '(' ')' '/' '\\' '_' and quotes.

The copier's own periodic scans are disabled here (this plate owns its
lamp); a forced engine bar (``--scan`` or a manual scan) still makes the
ornaments flare as it passes.
"""
from __future__ import annotations

import importlib.util
import math
import unicodedata

import numpy as np

from ..engine import mathx as mx
from ..engine import raster as rs
from ..engine.noise import value1
from ..engine.scene import Scene
from . import _blackletter as bl

F32 = np.float32

LOOP = 21.0
PRINT_T0 = 1.5       # lamp starts
PRINT_DUR = 2.6      # lamp crossing time
DEVELOP = 0.85       # seconds for ink to develop behind the lamp
DISSOLVE = (17.0, 20.2)

TITLE_TEXT = "Gothic Xerox"
SUBTITLE_TEXT = "photocopied nocturnes"

# (module, numeral, title, gloss) -- canonical plate list
PLATES = [
    ("oculus", "I", "OCULUS", "the eye"),
    ("manus", "II", "MANUS", "kindred hands"),
    ("bunt", "III", "БУНТ", "riot, in russian"),
    ("bodo", "IV", "BODO", "riot, in japanese"),
    ("necropolis", "V", "NECROPOLIS", "city of light"),
    ("memento", "VI", "MEMENTO MORI", "the skull"),
    ("navis", "VII", "NAVIS", "the nave"),
    ("rosa", "VIII", "ROSA", "the rose window"),
    ("vigilia", "IX", "VIGILIA", "the vigil"),
    ("corvus", "X", "CORVUS", "the ravens"),
]

# Engine symbol set minus '<' '>' '~' (they win by a hair on thin horizontals and
# read as noise).  No brackets: a half-covered cell at a stem edge would become
# ']' / '[' and the stems would read as ']@@@['.
GLYPHS = " .,:;'`\"^-_=+*!|/\\()#%&@"

FACE = 1.3            # title face light: overexposed -> the flat-cell ramp holds a steady '@'
KEY_GAIN = 9.0        # keyline: blurred coverage x gain -> ~1 cell of pure black round letters
COND_MAX = 1.08       # max horizontal condensation to win one more x-height row


def _ink_extent(text):
    """(above, below) baseline ink extents of ``text`` in font units."""
    F = bl.font()
    ys = [c[0][:, 1] for ch in text if ch in F.glyphs for c in F.glyphs[ch][1] if len(c[0])]
    y = np.concatenate(ys)
    return float(y.max()), float(-y.min())


def _single_width(s):
    return all(unicodedata.east_asian_width(c) not in ("W", "F") for c in s)


def _plate_entries():
    """Canonical index, restricted to plates whose module exists in the package."""
    out = []
    for mod, num, title, gloss in PLATES:
        try:
            spec = importlib.util.find_spec("gothic_xerox.scenes." + mod)
        except Exception:
            spec = None
        if spec is None:
            continue
        out.append((num, title if _single_width(title) else mod.upper(), gloss))
    return out


def _lamp_x(t):
    """Page fraction of this plate's own print lamp at time t (loop time)."""
    p = (t - PRINT_T0) / PRINT_DUR
    if p < 0.0 or p > 1.0:
        return None
    e = p * p * (3 - 2 * p) * 0.35 + p * 0.65
    return -0.12 + 1.24 * e


def _pass_time(u):
    """Loop time at which the lamp core crosses page fraction u (inverse of _lamp_x)."""
    target = (np.asarray(u, dtype=np.float64) + 0.12) / 1.24
    # invert e(p) = 0.35*(3p^2-2p^3) + 0.65p numerically (monotone) with Newton steps
    p = np.clip(target, 0.0, 1.0)
    for _ in range(6):
        e = 0.35 * p * p * (3 - 2 * p) + 0.65 * p
        de = 0.35 * (6 * p - 6 * p * p) + 0.65
        p = np.clip(p - (e - target) / de, 0.0, 1.0)
    return PRINT_T0 + PRINT_DUR * p


class Plate(Scene):
    NAME = "titulus"
    PLATE = "0"
    TITLE = "GOTHIC XEROX"
    SUBTITLE = "photocopied nocturnes"
    DURATION = 17.5
    SX, SY = 2, 4
    GLYPH_SET = GLYPHS
    HYSTERESIS = 0.06
    PLATE_STYLE = "none"
    XEROX = {
        "scan_period": 0.0,   # this plate owns its lamp
        "grain": 0.04,
        "dropout": 0.010,
        "streaks": 2,
        "dust": 35,
        "hairs": 1,
        "vignette": 0.28,
        "text_wear": 0.006,
    }

    # ------------------------------------------------------------------ setup
    def setup(self, f):
        rng = np.random.default_rng(self.seed * 31 + 11)
        C, R, W, H, A = f.cols, f.rows, f.w, f.h, f.aspect
        self.C, self.R = C, R
        self.ys, self.xs = rs.grid(H, W)
        self.u_col = ((np.arange(W, dtype=F32) + 0.5) / W).astype(F32)
        self.t_pass = _pass_time(self.u_col).astype(F32)
        self.dev_noise = rng.random((H, W), dtype=F32)
        self.entries = _plate_entries()
        L = self._layout(f)
        self.L = L
        # ---------------------------------------------------------- layers
        self.orn = np.zeros((H, W), F32)        # ornament ink (max-composited)
        self.orn_id = np.zeros((H, W), np.int32)  # element id for flicker
        self._elem = 0
        self._draw_frame(f, L, rng)
        n_el = self._elem + 1
        self.el_seed = rng.integers(0, 10000, n_el)
        self.el_rate = (2.0 + rng.random(n_el) * 5.0).astype(F32)
        self.el_depth = (0.12 + rng.random(n_el) * 0.22).astype(F32)
        # title: grid-hinted outline (stems on whole cell columns, baseline and
        # x-height on cell-row boundaries), drawn as a flat overexposed face
        # inside a black keyline that keeps counters and letter gaps dark
        self.title = np.zeros((H, W), F32)
        for (txt, x, y, cond) in L["title_lines"]:
            bl.draw(self.title, txt, x, y, L["title_size"], aspect=A * cond, align="center", valign="baseline",
                    hint=(f.sx, f.sy), embolden=L["embolden"])
        k = rs.box_blur(self.title, max(3, int(round(1.25 * f.sy))), axis=0)
        k = rs.box_blur(k, max(2, int(round(1.5 * f.sx))), axis=1)
        self.key = np.minimum(k * KEY_GAIN, 1.0).astype(F32)
        self.face = (self.title * FACE).astype(F32)
        # misregistered ghost left by the paper-feed slip (2 cells right, half a row down)
        self.ghost = rs.shift(self.title, 2 * f.sx, f.sy // 2).astype(F32)
        # overlay text items: (row, col, text, ink, align, group)
        self.items = self._text_items(L)
        # per-character develop thresholds (stable hash)
        self.item_noise = [rng.random(len(it[2])).astype(F32) for it in self.items]
        self.item_noise2 = [rng.random(len(it[2])).astype(F32) for it in self.items]

    # ----------------------------------------------------------------- layout
    def _layout(self, f):
        C, R, W, H, A = f.cols, f.rows, f.w, f.h, f.aspect
        L = {}
        big = R >= 36 and C >= 110
        mid = R >= 26 and C >= 84
        L["big"], L["mid"] = big, mid
        side = 2 if C < 100 else 3
        L["fl"] = side                     # frame left column
        L["fr"] = C - 1 - side             # frame right column
        gable = 0
        if big:
            gable = max(4, min(9, R // 7))
        elif mid:
            gable = 3
        L["gable"] = gable
        L["ft"] = 1 + gable                # top rule row
        L["fb"] = R - 2                    # bottom rule row
        # block below the title (rows, top to bottom)
        n_idx = len(self.entries)
        if big and n_idx > 0:
            toc_rows = (n_idx + 1) // 2
            below = 1 + 1 + 1 + 1 + 1 + 1 + toc_rows + 1 + 1 + 1   # gap, subtitle, gap, divider, gap, header, toc, gap, hint, gap
            L["toc"] = "table"
        elif n_idx > 0 and R >= 22:
            toc_rows = 2
            below = 1 + 1 + 1 + 1 + toc_rows + 1 + (1 if R >= 26 else 0)
            L["toc"] = "lines"
        else:
            toc_rows = 0
            below = 3
            L["toc"] = "none"
        L["toc_rows"] = toc_rows
        inner_top = L["ft"] + 1
        inner_bot = L["fb"] - 1
        title_rows = inner_bot - inner_top + 1 - below
        # room between the inner shafts, one clear column each side
        shaft_gap = (2 if big else 1) if (big or mid) else 0
        avail_px = (L["fr"] - L["fl"] - 1 - 2 * (shaft_gap + 1)) * f.sx
        # em size from a whole number of x-height rows: the biggest that fits
        # (width may be condensed up to COND_MAX), so the baseline and the
        # x-height both sit on cell-row boundaries
        F = bl.font()
        up_u, dn_u = _ink_extent(TITLE_TEXT)
        pick = None
        for k in range(2, 64):
            size = bl.xheight_size(k, f.sy)
            sc = size / F.upm
            asc = int(math.ceil(up_u * sc / f.sy - 0.15))
            desc = int(math.ceil(dn_u * sc / f.sy - 0.15))
            adv = bl.measure(TITLE_TEXT, size, A)[0]
            if pick is not None and (adv > avail_px * COND_MAX or asc + desc > title_rows):
                break
            pick = (k, size, asc, desc, adv)
        k, size, asc, desc, adv = pick
        L["xh_rows"] = k
        L["title_size"] = size
        L["cond"] = max(1.0, adv / max(avail_px, 1.0))
        L["embolden"] = 0.0   # outline offset (px); >0 clogs the counters even at small sizes
        # vertical slack: some above the title, some opening the gaps below it
        slack = max(0, title_rows - asc - desc)
        n_gap = 3 if L["toc"] == "table" else 2
        e = min(2, slack // 5)
        row_b = inner_top + max(0, (slack - n_gap * e + 1) // 2) + asc  # baseline = top edge of this row
        sc = size / F.upm
        L["title_y"] = float(row_b * f.sy)
        L["title_x"] = W * 0.5
        L["title_top"] = row_b * f.sy - up_u * sc
        L["title_bottom"] = row_b * f.sy + dn_u * sc
        L["title_w_px"] = adv / L["cond"]
        L["title_lines"] = [(TITLE_TEXT, W * 0.5, L["title_y"], L["cond"])]
        L["frame"] = True
        L["sub_row"] = row_b + desc + 1 + e
        if L["toc"] == "table":
            L["div_row"] = L["sub_row"] + 2 + e
            L["hdr_row"] = L["div_row"] + 2
            L["toc_row"] = L["hdr_row"] + 1
            L["hint_row"] = L["toc_row"] + toc_rows + 1 + e
        elif L["toc"] == "lines":
            L["div_row"] = L["sub_row"] + 1
            L["hdr_row"] = None
            L["toc_row"] = L["div_row"] + 1
            L["hint_row"] = L["toc_row"] + toc_rows + e if R >= 26 else None
        else:
            L["div_row"] = None
            L["hdr_row"] = None
            L["toc_row"] = None
            L["hint_row"] = L["sub_row"] + 1 if L["sub_row"] + 1 < L["fb"] else None
        # keep the hint off the bottom rule
        if L["hint_row"] is not None and L["hint_row"] >= L["fb"]:
            L["hint_row"] = None
        if k <= 4:  # one line would be too small to read: try two
            self._layout_stacked(f, L)
        return L

    def _layout_stacked(self, f, L):
        """Small terminals: 'Gothic' over 'Xerox', staggered, with the frame
        stripped, when that buys a bigger x-height than the one-line title."""
        C, R, W = f.cols, f.rows, f.w
        F = bl.font()
        w1, w2 = TITLE_TEXT.split(" ")
        (u1, d1), (u2, d2) = _ink_extent(w1), _ink_extent(w2)
        n_toc = 2 if self.entries else 0
        avail_rows = R - 2 - (2 + n_toc)          # rows 1..R-2 minus gap, subtitle, index
        avail_px = (C - 4) * f.sx
        pick = None
        for k in range(L["xh_rows"] + 1, 64):
            size = bl.xheight_size(k, f.sy)
            sc = size / F.upm
            a1, e1, a2, e2 = (int(math.ceil(v * sc / f.sy - 0.15)) for v in (u1, d1, u2, d2))
            wide = max(bl.measure(w, size, f.aspect)[0] for w in (w1, w2))
            # line 2's cap starts under line 1's descenders: rows never shared
            if a1 + e1 + a2 + e2 > avail_rows or wide > avail_px:
                break
            pick = (k, size, a1, e1, a2, e2, wide)
        if pick is None:
            return
        k, size, a1, e1, a2, e2, wide = pick
        top = 1 + (avail_rows - (a1 + e1 + a2 + e2)) // 2
        b1 = top + a1
        b2 = b1 + e1 + a2
        stagger = min(6.0 * f.sx, (avail_px - wide) * 0.5)
        sc = size / F.upm
        L.update(xh_rows=k, title_size=size, cond=1.0, frame=False, gable=0, ft=0, fb=R - 1,
                 title_y=float(b2 * f.sy), title_top=b1 * f.sy - u1 * sc, title_bottom=b2 * f.sy + d2 * sc,
                 title_w_px=wide, toc="lines" if n_toc else "none", toc_rows=n_toc,
                 div_row=None, hdr_row=None)
        L["title_lines"] = [(w1, W * 0.5 - stagger, float(b1 * f.sy), 1.0),
                            (w2, W * 0.5 + stagger, float(b2 * f.sy), 1.0)]
        L["sub_row"] = b2 + e2 + 1
        L["toc_row"] = L["sub_row"] + 1 if n_toc else None
        nxt = L["sub_row"] + 1 + n_toc
        L["hint_row"] = nxt if nxt <= R - 2 else None

    # ------------------------------------------------------------ ornaments
    def _new_el(self):
        self._elem += 1
        return self._elem

    def _stroke(self, pts, v=1.0, el=None, width=1):
        """Draw a polyline into the ornament layer, tagging pixels with an element id."""
        el = self._new_el() if el is None else el
        tmp = np.zeros_like(self.orn)
        rs.polyline(tmp, np.asarray(pts, F32), v, mode="max", width=width)
        m = tmp > self.orn
        self.orn[m] = tmp[m]
        self.orn_id[m] = el
        return el

    def _disc(self, cx, cy, r, v=1.0, el=None, aspect=1.0):
        el = self._new_el() if el is None else el
        tmp = np.zeros_like(self.orn)
        rs.disc(tmp, cx, cy, r, v, soft=0.8, aspect=aspect)
        m = tmp > self.orn
        self.orn[m] = tmp[m]
        self.orn_id[m] = el
        return el

    def _arc(self, cx, cy, rx, ry, a0, a1, n=None):
        n = n or max(8, int(abs(a1 - a0) * max(rx, ry) / 1.5))
        a = np.linspace(a0, a1, n)
        return np.stack([cx + np.cos(a) * rx, cy + np.sin(a) * ry], 1)

    def _draw_frame(self, f, L, rng):
        sx, sy, A = f.sx, f.sy, f.aspect
        W, H = f.w, f.h
        xl = L["fl"] * sx + sx * 0.5          # shaft centre-lines (px)
        xr = L["fr"] * sx + sx * 0.5
        yt = L["ft"] * sy + sy * 0.5          # top rule
        yb = L["fb"] * sy + sy * 0.5          # bottom rule
        gap = 2.0 * sx if L["big"] else 1.0 * sx
        if L["frame"]:  # stripped on small terminals (stacked title)
            rule = self._new_el()
            # double rules: two hairlines 2 px apart inside one text row -> '='
            for dy in (-1.0, 1.0):
                self._stroke([(xl, yt + dy), (xr, yt + dy)], 0.95, rule)
                self._stroke([(xl, yb + dy), (xr, yb + dy)], 0.95, rule)
            shaft = self._new_el()
            for x in (xl, xr):
                self._stroke([(x, yt), (x, yb)], 0.95, shaft)
            if L["big"] or L["mid"]:
                for x in (xl + gap, xr - gap):
                    self._stroke([(x, yt + 1), (x, yb - 1)], 0.7, shaft)
            # corner bosses on the bottom rule
            for x in (xl, xr):
                self._disc(x, yb, 1.6, 1.0)
        # ---------------------------------------------------- pinnacles
        g = L["gable"]
        if g >= 3:
            top_y = 1 * sy + 1.0
            for x0, x1 in ((xl, xl + gap), (xr - gap, xr)):
                cx = (x0 + x1) * 0.5
                half = max((x1 - x0) * 0.5 + 2.0, 3.0)
                # shaft continues up to the gablet
                yg = yt - (yt - top_y) * 0.42
                self._stroke([(x0, yt), (x0, yg)], 0.95)
                self._stroke([(x1, yt), (x1, yg)], 0.95)
                # gablet (small pointed roof) then the spire
                ys_ = yg - (yt - top_y) * 0.12
                self._stroke([(x0 - 1.5, yg), (cx, ys_ - 1.0), (x1 + 1.5, yg)], 1.0)
                self._stroke([(cx - half * 0.55, yg), (cx, top_y + 3.0), (cx + half * 0.55, yg)], 0.95)
                # crockets along the spire edges
                for k in range(1, 4):
                    t = k / 4.0
                    py = yg + (top_y + 3.0 - yg) * t
                    w = half * 0.55 * (1 - t)
                    el = self._new_el()
                    self._stroke(self._arc(cx - w - 1.6, py, 1.6, 1.2, -0.2, math.pi * 1.3), 0.85, el)
                    self._stroke(self._arc(cx + w + 1.6, py, 1.6, 1.2, math.pi + 0.2, -math.pi * 0.3), 0.85, el)
                # finial knob
                self._disc(cx, top_y + 1.5, 1.4, 1.0)
            # ------------------------------------------------ accolade
            tw = L["title_w_px"]
            half_w = min(tw * 0.5 + 6.0 * sx, (xr - xl) * 0.5 - gap - 6.0)
            cx = W * 0.5
            h = (yt - top_y) - 4.0
            s = np.linspace(0.0, 1.0, 160)
            fs = np.where(s <= 0.5, 0.5 * np.sin(np.pi * s), 0.5 + 0.5 * (1 - np.cos(np.pi * (s - 0.5))))
            left = np.stack([cx - half_w + s * half_w, yt - h * fs], 1)
            right = np.stack([cx + half_w - s * half_w, yt - h * fs], 1)
            acc = self._new_el()
            self._stroke(left, 1.0, acc)
            self._stroke(right, 1.0, acc)
            # inner echo line (moulding)
            inner = 0.72
            fs2 = fs * inner
            self._stroke(np.stack([cx - half_w * 0.94 + s * half_w * 0.94, yt - 2.0 - (h - 2.0) * fs2], 1)[:150], 0.55, acc)
            self._stroke(np.stack([cx + half_w * 0.94 - s * half_w * 0.94, yt - 2.0 - (h - 2.0) * fs2], 1)[:150], 0.55, acc)
            # crockets: little curled leaves climbing the upper (concave) part
            ncr = 4 if L["big"] else 2
            for k in range(ncr):
                sk = 0.58 + 0.36 * (k + 0.5) / ncr
                fk = 0.5 + 0.5 * (1 - math.cos(math.pi * (sk - 0.5)))
                py = yt - h * fk
                for sgn in (-1, 1):
                    px = cx + sgn * (half_w - sk * half_w)
                    el = self._new_el()
                    r = 1.8
                    a0, a1 = (math.pi * 1.1, math.pi * 2.3) if sgn < 0 else (-math.pi * 0.1, -math.pi * 1.3)
                    self._stroke(self._arc(px + sgn * 0.5, py - 2.2, r * 1.2, r, a0, a1), 0.9, el)
            # finial: stem + fleuron (three lobes) at the apex
            ap = yt - h
            fin = self._new_el()
            self._stroke([(cx, ap), (cx, ap - 3.0)], 1.0, fin)
            self._disc(cx, ap - 4.2, 1.3, 1.0, fin)
            self._disc(cx - 2.6, ap - 2.6, 1.1, 0.9, fin)
            self._disc(cx + 2.6, ap - 2.6, 1.1, 0.9, fin)
            # cusped trefoil hanging under the apex (tracery)
            tre = self._new_el()
            ty = yt - h * 0.42
            rr = min(h * 0.22, 5.0)
            for ang in (math.pi / 2, math.pi / 2 + 2.094, math.pi / 2 - 2.094):
                ox = math.cos(ang) * rr * 0.9
                oy = -math.sin(ang) * rr * 0.9
                self._stroke(self._arc(cx + ox, ty + oy, rr * 0.62, rr * 0.62, 0, math.tau), 0.75, tre)
        # ---------------------------------------------------- divider
        if L.get("div_row") is not None:
            yd = L["div_row"] * sy + sy * 0.5
            half = min(L["title_w_px"] * 0.36, (xr - xl) * 0.38)
            cx = W * 0.5
            el = self._new_el()
            r = 3.2
            self._stroke([(cx - half, yd), (cx - r * 2.4, yd)], 0.8, el)
            self._stroke([(cx + r * 2.4, yd), (cx + half, yd)], 0.8, el)
            # tapering ends: small diamonds
            for x in (cx - half, cx + half):
                self._stroke([(x - 3, yd), (x, yd - 1.5), (x + 3, yd), (x, yd + 1.5), (x - 3, yd)], 0.85, el)
            q = self._new_el()
            for ang in (0.0, math.pi / 2, math.pi, 1.5 * math.pi):
                self._stroke(self._arc(cx + math.cos(ang) * r, yd - math.sin(ang) * r * 0.9, r * 0.95, r * 0.85, 0,
                                       math.tau), 0.9, q)

    # ------------------------------------------------------------------ text
    def _text_items(self, L):
        C = self.C
        items = []
        fl, fr = L["fl"], L["fr"]
        cx = (fl + fr) / 2.0
        # subtitle, letter-spaced
        sub = "   ".join(" ".join(w) for w in SUBTITLE_TEXT.split(" "))
        if len(sub) > fr - fl - 4:
            sub = SUBTITLE_TEXT
        if L["sub_row"] < L["fb"]:
            items.append((L["sub_row"], cx, sub, 0.92, "center", "sub"))
        if L["toc"] == "table":
            items.append((L["hdr_row"], cx, "I N D E X   T A B U L A R U M", 0.62, "center", "hdr"))
            ents = self.entries
            half = (len(ents) + 1) // 2
            cols = [ents[:half], ents[half:]]
            wnum = max(len(e[0]) for e in ents)
            wtit = max(len(e[1]) for e in ents)
            wgl = max(len(e[2]) for e in ents)
            colw = wnum + 3 + wtit + 3 + wgl
            gap = 6
            total = colw * 2 + gap
            if total > fr - fl - 6:  # drop glosses
                colw = wnum + 3 + wtit
                total = colw * 2 + gap
                show_gloss = False
            else:
                show_gloss = True
            x0 = int(round(cx - total / 2.0))
            for ci, col in enumerate(cols):
                xc = x0 + ci * (colw + gap)
                for ri, (num, tit, gl_) in enumerate(col):
                    row = L["toc_row"] + ri
                    items.append((row, xc + wnum, num, 0.58, "right", "toc"))
                    items.append((row, xc + wnum + 3, tit, 0.95, "left", "toc"))
                    if show_gloss:
                        items.append((row, xc + wnum + 3 + wtit + 3, gl_, 0.42, "left", "toc"))
        elif L["toc"] == "lines":
            ents = self.entries
            half = (len(ents) + 1) // 2
            for i, chunk in enumerate((ents[:half], ents[half:])):
                s = "  ·  ".join("%s %s" % (n, t) for (n, t, _) in chunk)
                if len(s) > fr - fl - 3:
                    s = " · ".join("%s %s" % (n, t) for (n, t, _) in chunk)
                if len(s) > fr - fl - 3:
                    s = " ".join(t for (_, t, _) in chunk)
                row = L["toc_row"] + i
                if row < L["fb"]:
                    items.append((row, cx, s, 0.85, "center", "toc"))
        if L["hint_row"] is not None:
            hint = "<- ->  plates      space  pause      q  quit"
            if len(hint) > fr - fl - 3:
                hint = "<- -> plates  space pause  q quit"
            items.append((L["hint_row"], cx, hint, 0.42, "center", "hint"))
        # marginalia
        R = self.R
        items.append((0, 2, "TAB. 0", 0.55, "left", "marg"))
        items.append((0, C - 3, "No. ####", 0.55, "right", "copyno"))
        items.append((R - 1, 2, "FRONTISPICIUM", 0.5, "left", "marg"))
        items.append((R - 1, C - 3, "ANNO MMXXVI", 0.5, "right", "marg"))
        return items

    # ----------------------------------------------------------------- render
    def render(self, f, t):
        tl = t % LOOP
        loop_i = int(t // LOOP)
        H, W = f.h, f.w
        # ------------------------------------------------ development (print)
        dev_col = mx.smoothstep(0.0, DEVELOP, tl - self.t_pass)            # (W,)
        flash_col = np.where(tl >= self.t_pass, np.exp(-(tl - self.t_pass) / 0.28), 0.0).astype(F32)
        printing = tl < PRINT_T0 + PRINT_DUR + DEVELOP + 0.2
        if printing:
            # pixels pop in at random (developing out of grain)
            vis = (self.dev_noise < (dev_col[None, :] * 1.35 - 0.1)).astype(F32)
            vis = vis * (0.55 + 0.45 * dev_col[None, :])
        else:
            vis = None
        # ------------------------------------------------ dissolve
        fade = float(mx.smoothstep(DISSOLVE[0], DISSOLVE[1], tl))
        decay = float(mx.smoothstep(5.0, 16.5, tl))
        # ------------------------------------------------ ornaments (flicker)
        el_t = tl * self.el_rate
        flick = 1.0 - self.el_depth * value1(el_t + self.el_seed * 0.37, seed=3)
        # rare deep dips (failing toner on one element)
        dips = value1(tl * 0.9 + self.el_seed * 1.7, seed=5)
        flick = flick * np.where(dips > 0.86, 0.35 + 3.0 * (1.0 - dips), 1.0)
        flick[0] = 0.0
        bar = f.bar
        orn_light = self.orn * flick[self.orn_id].astype(F32)
        if bar is not None and bar.active:
            lightc = bar.light_at(self.u_col).astype(F32)
            orn_light = orn_light * (1.0 + 0.8 * lightc[None, :])
        # ------------------------------------------------ title
        # flat overexposed face (steady '@') inside a pure-black keyline.
        # Paper-feed slip at 7.7 s: the page jolts one cell, then a faint
        # misregistered ghost lingers and thickens as the copy decays.
        jolt = 7.7 <= tl < 7.86
        face, key = self.face, self.key
        lum = f.lum
        if jolt:
            face = rs.shift(face, f.sx, 1)
            key = rs.shift(key, f.sx, 1)
            orn_light = rs.shift(orn_light, f.sx, 1)
        np.maximum(lum, orn_light, out=lum)
        lum *= 1.0 - key
        if tl >= 7.7:
            np.maximum(lum, self.ghost * (0.05 + 0.25 * decay * decay), out=lum)
        np.maximum(lum, face, out=lum)
        # toner-starved band drifting across the page (11 - 12.6 s)
        if 11.0 <= tl < 12.6:
            p = (tl - 11.0) / 1.6
            bx = (-0.15 + 1.3 * p) * W
            band = 1.0 - 0.55 * np.exp(-0.5 * ((np.arange(W, dtype=F32) - bx) / (W * 0.035)) ** 2)
            lum *= band[None, :]
        # development / dissolve masks
        if vis is not None:
            lum *= vis
            lum *= 1.0 + 1.6 * flash_col[None, :]
        if fade > 0:
            keep = (self.dev_noise > fade * 1.08 - 0.04).astype(F32)
            lum *= keep * (1.0 - 0.35 * fade)
        # ------------------------------------------------ the print lamp
        lx = _lamp_x(tl)
        if lx is not None:
            d = (self.u_col - lx) / 0.022
            core = np.exp(-0.5 * d * d)
            halo = np.exp(-0.5 * (d / 3.0) ** 2)
            ramp = min(1.0, (tl - PRINT_T0) * 5.0, (PRINT_T0 + PRINT_DUR - tl) * 5.0)
            core = (core * ramp).astype(F32)
            halo = (halo * ramp).astype(F32)
            lum *= (1.0 + 1.1 * core + 0.45 * halo)[None, :]
            lum += (0.42 * core + 0.035 * halo)[None, :]
        # ------------------------------------------------ generation loss
        f.fx["grain"] = 0.04 + 0.05 * decay
        f.fx["dropout"] = 0.010 + 0.05 * decay * decay
        f.fx["bleed"] = 0.35 * decay
        f.fx["contrast"] = 1.18 + 0.45 * decay
        f.fx["specks"] = 0.0035 + 0.006 * decay
        f.fx["text_wear"] = 0.006 + 0.05 * decay * decay
        if tl > 13.0:
            f.fx["posterize"] = 5 if tl < 15.0 else 4
        # ------------------------------------------------ overlay text
        self._overlay(f, tl, loop_i, dev_col, fade)

    def _overlay(self, f, tl, loop_i, dev_col, fade):
        C = self.C
        gen = 1
        if f.copier is not None:
            gen = f.copier.generation
        copyno = "No. %04d" % (gen + loop_i)
        W = f.w
        for (row, col, text, ink, align, group), n1, n2 in zip(self.items, self.item_noise, self.item_noise2):
            if group == "copyno":
                text = copyno
            n = len(text)
            if align == "center":
                c0 = int(round(col - n / 2.0))
            elif align == "right":
                c0 = int(round(col - n + 1))
            else:
                c0 = int(round(col))
            for i, ch in enumerate(text):
                if ch == " ":
                    continue
                c = c0 + i
                if not (0 <= c < C):
                    continue
                px = min(max(int((c + 0.5) * f.sx), 0), W - 1)
                d = float(dev_col[px])
                k = i % len(n1)
                if d < n1[k] * 0.7 + 0.05:
                    continue
                if fade > 0 and n2[k] < fade * 1.1:
                    continue
                since = tl - float(self.t_pass[px])
                fl = math.exp(-since / 0.3) if since > 0 else 0.0
                v = min(1.0, ink * (0.75 + 0.25 * d) + 0.5 * fl)
                f.put(c, row, ch, v)
