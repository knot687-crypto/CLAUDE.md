"""Turning (chars, ink) grids into terminal escape sequences or images."""
from __future__ import annotations

import os

import numpy as np

F32 = np.float32

# (name, ink rgb at full strength, background rgb) for dark ("negative") prints
PALETTES = {
    "bone": ((236, 230, 216), (0, 0, 0)),
    "neutral": ((242, 242, 242), (0, 0, 0)),
    "sepia": ((226, 196, 150), (10, 7, 4)),
    "blood": ((214, 36, 30), (0, 0, 0)),
    "cyanotype": ((205, 228, 246), (6, 22, 44)),
}
PAPER = ((18, 16, 15), (234, 229, 218))  # ink, paper

# 256-colour palette entries that are pure greys: (code, level 0..255)
_GRAYS = [(16, 0)] + [(232 + i, 8 + 10 * i) for i in range(24)] + [(59, 95), (102, 135), (145, 175), (188, 215),
                                                                    (231, 255)]


def detect_color_mode():
    ct = os.environ.get("COLORTERM", "").lower()
    if "truecolor" in ct or "24bit" in ct:
        return "true"
    term = os.environ.get("TERM", "")
    if os.name == "nt" and os.environ.get("WT_SESSION"):
        return "true"
    if "256" in term or os.name == "nt":
        return "256"
    if term in ("dumb", ""):
        return "256" if os.name == "nt" else "mono"
    return "256"


def _nearest_gray256(level):
    best = min(_GRAYS, key=lambda cv: abs(cv[1] - level))
    return best[0]


def _nearest_256(rgb):
    """Nearest xterm-256 colour (cube or grey ramp)."""
    r, g, b = rgb
    steps = [0, 95, 135, 175, 215, 255]

    def idx(v):
        return min(range(6), key=lambda i: abs(steps[i] - v))

    ci = 16 + 36 * idx(r) + 6 * idx(g) + idx(b)
    cr = (steps[idx(r)], steps[idx(g)], steps[idx(b)])
    gl = int(round((r + g + b) / 3))
    gcode = _nearest_gray256(gl)
    glv = dict(_GRAYS)[gcode]
    dc = sum((a - c) ** 2 for a, c in zip(rgb, cr))
    dg = sum((a - glv) ** 2 for a in rgb)
    return ci if dc < dg else gcode


class Presenter:
    """Encodes frames as ANSI strings.  Each row is self-contained so rows that
    did not change since the previous frame can be skipped."""

    def __init__(self, color="auto", paper=False, palette="bone", levels=20, gamma=0.85):
        self.color = detect_color_mode() if color == "auto" else color
        self.paper = bool(paper)
        self.palette = palette if palette in PALETTES else "bone"
        self.levels = int(levels)
        self.gamma = gamma
        self._prev_rows = None
        self._build()

    # ------------------------------------------------------------------ setup
    def set(self, color=None, paper=None, palette=None):
        if color is not None:
            self.color = color
        if paper is not None:
            self.paper = bool(paper)
        if palette is not None and palette in PALETTES:
            self.palette = palette
        self._build()
        self.invalidate()

    def invalidate(self):
        self._prev_rows = None

    def rgb_for(self, s):
        """RGB tuple for ink strength s in [0, 1]."""
        ink, bg = PAPER if self.paper else PALETTES[self.palette]
        k = float(np.clip(s, 0, 1)) ** self.gamma
        return tuple(int(round(b + (i - b) * k)) for i, b in zip(ink, bg))

    def _build(self):
        L = self.levels
        ink, bg = PAPER if self.paper else PALETTES[self.palette]
        self.bg_rgb = bg
        codes = []
        for k in range(L):
            s = (k + 0.5) / L
            s = 0.12 + 0.88 * s  # keep the faintest level visible
            rgb = self.rgb_for(s)
            if self.color == "true":
                codes.append("\x1b[38;2;%d;%d;%dm" % rgb)
            elif self.color == "256":
                if self.paper or self.palette in ("bone", "neutral"):
                    lvl = int(round(sum(rgb) / 3))
                    codes.append("\x1b[38;5;%dm" % _nearest_gray256(lvl))
                else:
                    codes.append("\x1b[38;5;%dm" % _nearest_256(rgb))
            else:
                # monochrome: bold for strong ink, normal otherwise
                if self.paper:
                    codes.append("\x1b[22m" if k < L * 0.6 else "\x1b[1m")
                else:
                    codes.append("\x1b[2m" if k < L * 0.3 else ("\x1b[22m" if k < L * 0.8 else "\x1b[1m"))
        self.codes = codes
        if self.color == "true":
            self.bg_code = "\x1b[48;2;%d;%d;%dm" % bg
        elif self.color == "256":
            self.bg_code = "\x1b[48;5;%dm" % (
                _nearest_gray256(int(round(sum(bg) / 3))) if bg[0] == bg[1] == bg[2] or self.paper else _nearest_256(bg)
            )
            if not self.paper and bg == (0, 0, 0):
                self.bg_code = "\x1b[48;5;16m"
        else:
            self.bg_code = "\x1b[7m" if self.paper else ""
        if self.color == "mono" and self.paper:
            self.bg_code = ""  # cannot paint paper in mono; fall back to terminal colours

    # ----------------------------------------------------------------- encode
    def encode(self, chars, ink, force=False):
        rows, cols = chars.shape
        L = self.levels
        lv = np.clip((ink * L).astype(np.int64), 0, L - 1)
        sp = chars == " "
        # spaces take the colour of the previous glyph so they don't break runs
        idx = np.where(sp, 0, np.arange(cols)[None, :])
        np.maximum.accumulate(idx, axis=1, out=idx)
        lvf = np.take_along_axis(lv, idx, axis=1)
        prev = self._prev_rows if (not force and self._prev_rows is not None and len(self._prev_rows) == rows) else None
        out = ["\x1b[?2026h", self.bg_code]
        new_rows = []
        codes = self.codes
        chars = np.ascontiguousarray(chars)
        for r in range(rows):
            s = chars[r].view("<U%d" % cols)[0]
            if len(s) < cols:  # numpy strips trailing NULs only; pad defensively
                s = s.ljust(cols)
            row = lvf[r]
            cuts = (np.flatnonzero(row[1:] != row[:-1]) + 1).tolist()
            rl = row.tolist()
            parts = []
            a = 0
            for b in cuts + [cols]:
                parts.append(codes[rl[a]])
                parts.append(s[a:b])
                a = b
            rs = "".join(parts)
            new_rows.append(rs)
            if prev is not None and prev[r] == rs:
                continue
            out.append("\x1b[%d;1H" % (r + 1))
            out.append(rs)
        out.append("\x1b[?2026l")
        self._prev_rows = new_rows
        return "".join(out)


# ---------------------------------------------------------------------------
# images (snapshots, GIFs) -- PIL is only needed for these dev/export paths
# ---------------------------------------------------------------------------
_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/System/Library/Fonts/Menlo.ttc",
    "C:/Windows/Fonts/consola.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
]
_atlas_cache = {}


def _font(size):
    from PIL import ImageFont

    for p in _FONT_CANDIDATES:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def to_image(chars, ink, paper=False, palette="bone", font_size=14, gamma=0.85, cell_aspect=None):
    """Render a character grid to a PIL RGB image (approximating a terminal)."""
    from PIL import Image, ImageDraw

    font = _font(font_size)
    try:
        asc, desc = font.getmetrics()
        cw = int(round(font.getlength("M")))
    except Exception:  # bitmap default font
        asc, desc, cw = font_size, 2, font_size // 2
    chh = asc + desc
    if cell_aspect:
        chh = int(round(cw / cell_aspect))
    rows, cols = chars.shape
    uniq, inv = np.unique(chars, return_inverse=True)
    key = (font_size, cw, chh)
    cache = _atlas_cache.setdefault(key, {})
    masks = []
    for ch in uniq:
        m = cache.get(ch)
        if m is None:
            im = Image.new("L", (cw, chh), 0)
            if ch != " ":
                ImageDraw.Draw(im).text((0, (chh - asc - desc) // 2), str(ch), fill=255, font=font)
            m = np.asarray(im, dtype=F32) / 255.0
            cache[ch] = m
        masks.append(m)
    atlas = np.stack(masks)  # (U, chh, cw)
    m = atlas[inv.reshape(rows, cols)]  # (rows, cols, chh, cw)
    m = m.transpose(0, 2, 1, 3).reshape(rows * chh, cols * cw)
    inkc, bg = PAPER if paper else PALETTES.get(palette, PALETTES["bone"])
    s = np.clip(ink, 0, 1) ** gamma
    s = 0.12 + 0.88 * s
    s = np.where(chars == " ", 0.0, s)
    s_img = np.repeat(np.repeat(s, chh, axis=0), cw, axis=1)
    a = (m * s_img)[..., None]
    bg_a = np.array(bg, dtype=F32)[None, None, :]
    ink_a = np.array(inkc, dtype=F32)[None, None, :]
    img = bg_a + (ink_a - bg_a) * a
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")


def to_text(chars):
    return "\n".join("".join(r) for r in chars)
