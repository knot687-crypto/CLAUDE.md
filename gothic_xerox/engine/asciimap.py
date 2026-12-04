"""Ink buffer -> terminal characters.

The scene renders a supersampled float buffer (``rows*sy`` x ``cols*sx``).
Each terminal cell is summarised as a 2 (wide) x 4 (tall) descriptor of ink
coverage and then mapped to a glyph:

``shape``    nearest glyph by *where* its ink lies (measured from real
             monospace fonts, see tools/gen_glyph_table.py).  Edges pick
             glyphs such as ``/ \\ ( ) [ ] _ '`` automatically.
``ramp``     classic density ramp + Sobel-oriented edge strokes.
``braille``  2x4 Unicode braille dots (needs a font with U+2800 block).
``blocks``   2x2 quadrant block elements.

Every mapper returns ``(chars, strength)``: a ``<U1`` array of glyphs and a
float32 array in [0, 1] with the per-cell ink strength used for colour.
"""
from __future__ import annotations

import numpy as np

from .glyphdata import COVERAGE, COVERAGE_FINE

F32 = np.float32

# Glyphs used for shape matching: symbols only.  Letters were measurably
# better fits per cell but made plates read as garbled text; with symbols the
# structure reads as engraving (strokes, hatching, brackets of light).
SHAPE_GLYPHS = " .,:;'`\"^~-_=+*!|/\\()<>#%&@"

# Wider set (symbols + structural letters) a plate may opt into via GLYPH_SET.
SHAPE_GLYPHS_FULL = (
    " .,:;'`\"^~-_=+*<>!?|/\\()[]{}#%&@$"
    "ilIjJtfrcvxzunoaesmwYTVLCOQ0UXAHMWNB8bdpqgkhy7Z"
)

# Density ramp used for flat cells (both 'shape' and 'ramp' mappers); sorted by
# measured coverage at load.  x / X / # / % read like copper-plate hatching.
RAMP_GLYPHS = " .,:;+=xX#%&@"

EDGE_GLYPHS = np.array(["-", "/", "|", "\\"], dtype="<U1")

_BAYER4 = (
    np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=F32) + 0.5
) / 16.0 - 0.5
_BAYER8 = None


def bayer8():
    global _BAYER8
    if _BAYER8 is None:
        b = np.array([[0]])
        for _ in range(3):
            b = np.block([[4 * b + 0, 4 * b + 2], [4 * b + 3, 4 * b + 1]])
        _BAYER8 = ((b.astype(F32) + 0.5) / 64.0).astype(F32)
    return _BAYER8


def _coverage(chars, fine=False):
    table = COVERAGE_FINE if fine else COVERAGE
    return np.array([table[c] for c in chars], dtype=F32) / 255.0


def cell_descriptors(ink, rows, cols, gx=2, gy=4):
    """(rows*cols, gy*gx) sub-cell ink means, row-major inside each cell."""
    h, w = ink.shape
    sy = h // rows
    sx = w // cols
    if sy == gy and sx == gx:
        a = ink[: rows * sy, : cols * sx].reshape(rows, gy, cols, gx)
    elif sy % gy == 0 and sx % gx == 0:
        a = ink[: rows * sy, : cols * sx].reshape(rows, gy, sy // gy, cols, gx, sx // gx).mean(axis=(2, 5))
    else:
        ys = np.minimum(((np.arange(rows * gy) + 0.5) * sy / gy).astype(np.int64), h - 1)
        xs = np.minimum(((np.arange(cols * gx) + 0.5) * sx / gx).astype(np.int64), w - 1)
        a = ink[ys[:, None], xs[None, :]].reshape(rows, gy, cols, gx)
    return np.ascontiguousarray(a.transpose(0, 2, 1, 3)).reshape(rows * cols, gy * gx).astype(F32)


class AsciiMapper:
    """Stateful mapper (keeps the previous frame for temporal hysteresis)."""

    def __init__(self, glyphs=SHAPE_GLYPHS, ramp=RAMP_GLYPHS):
        self.set_glyphs(glyphs)
        self.set_ramp(ramp)
        self._prev = None
        self._prev_flat = None
        self.flat_abs = 0.10   # cell is "flat" if (max-min) < flat_abs + flat_rel * mean
        self.flat_rel = 0.45
        self._dither_cache = {}
        bits = np.arange(256)
        self._braille = np.array([chr(0x2800 + b) if b else " " for b in bits], dtype="<U1")
        quads = " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█"
        self._quads = np.array(list(quads), dtype="<U1")

    # -------------------------------------------------------------- config
    def set_glyphs(self, glyphs):
        glyphs = "".join(dict.fromkeys(glyphs))  # dedupe, keep order
        if " " not in glyphs:
            glyphs = " " + glyphs
        self.glyphs = glyphs
        self.G = _coverage(glyphs)  # (M, 8)  2x4 coverage
        self.GT = np.ascontiguousarray(self.G.T)
        self.GF = _coverage(glyphs, fine=True)  # (M, 32) 4x8 coverage
        self.GFT = np.ascontiguousarray(self.GF.T)
        # Self-energy measured on the fine grid: when the target is only known
        # at 2x4, sum_fine (T - G)^2 / 4 == sum_2x4 T^2 - 2 T.G + |G_fine|^2 / 4,
        # which correctly penalises glyphs whose ink is concentrated (e.g. '|').
        self.G2 = (self.GF * self.GF).sum(1) / 4.0
        self.G2c = (self.G * self.G).sum(1)
        self.GF2 = (self.GF * self.GF).sum(1)
        self.Gmean = self.G.mean(1)
        self.scale = float(self.Gmean.max())
        self.chars = np.array(list(glyphs), dtype="<U1")
        self._prev = None

    def set_ramp(self, ramp):
        ramp = "".join(dict.fromkeys(ramp))
        cov = _coverage(ramp).mean(1)
        order = np.argsort(cov, kind="stable")
        self.ramp = np.array([ramp[i] for i in order], dtype="<U1")
        c = cov[order]
        self.ramp_scale = float(c.max())
        self.ramp_levels = (c / c.max()).astype(F32)
        # decision boundaries halfway between successive levels
        self.ramp_mid = ((self.ramp_levels[1:] + self.ramp_levels[:-1]) * 0.5).astype(F32)

    def _cell_dither(self, rows, cols):
        key = (rows, cols)
        d = self._dither_cache.get(key)
        if d is None:
            d = np.tile(_BAYER4, (rows // 4 + 1, cols // 4 + 1))[:rows, :cols].reshape(-1).astype(F32)
            self._dither_cache[key] = d
        return d

    def _sub_thresholds(self, rows, cols):
        key = ("sub", rows, cols)
        d = self._dither_cache.get(key)
        if d is None:
            b = bayer8()
            t = np.tile(b, (rows * 4 // 8 + 1, cols * 2 // 8 + 1))[: rows * 4, : cols * 2]
            d = cell_descriptors(t, rows, cols)
            self._dither_cache[key] = d
        return d

    # ------------------------------------------------------------- mapping
    def map(self, ink, rows, cols, mode="shape", dither=0.05, hysteresis=0.0, gamma=1.0,
            color_mod=0.85, edge_threshold=0.18):
        h, w = ink.shape
        fine = mode == "shape" and (w // cols) >= 4 and (h // rows) >= 8
        D = cell_descriptors(ink, rows, cols, *((4, 8) if fine else (2, 4)))
        if gamma != 1.0:
            D = np.power(np.maximum(D, 0.0), gamma)
        if mode == "shape":
            return self._map_shape(D, rows, cols, dither, hysteresis, color_mod, fine)
        if mode == "ramp":
            return self._map_ramp(D, rows, cols, dither, edge_threshold)
        if mode == "braille":
            return self._map_braille(D, rows, cols)
        if mode == "blocks":
            return self._map_blocks(D, rows, cols, dither)
        raise ValueError("unknown glyph mode %r" % mode)

    def _map_shape(self, D, rows, cols, dither, hysteresis, color_mod, fine=False):
        """Hybrid: flat cells take the curated density ramp (controls the look),
        cells with internal structure take the best-matching glyph shape."""
        N = D.shape[0]
        T = np.minimum(D, 1.6) * self.scale
        dz = self._cell_dither(rows, cols) if dither else None
        if fine:
            cost = self.GF2[None, :] - 2.0 * (T @ self.GFT)
        else:
            cost = self.G2c[None, :] - 2.0 * (T @ self.GT)
        if hysteresis and self._prev is not None and self._prev.shape[0] == N:
            cost[np.arange(N), self._prev] -= hysteresis * self.scale * self.scale
        idx = cost.argmin(1)
        self._prev = idx
        # --- flatness test -------------------------------------------------
        m = D.mean(1)
        c = D.max(1) - D.min(1)
        thr = self.flat_abs + self.flat_rel * m
        if self._prev_flat is not None and self._prev_flat.shape[0] == N:
            thr = thr * np.where(self._prev_flat, 1.15, 0.87)  # hysteresis on the decision
        flat = c < thr
        self._prev_flat = flat
        # --- ramp for flat cells -------------------------------------------
        q = np.clip(m, 0.0, 1.25)
        if dz is not None:
            q = q + dz * dither * 1.6 * (m > 0.015)  # never dither true black
        L = len(self.ramp)
        ridx = np.searchsorted(self.ramp_mid, q)
        ridx = np.clip(ridx, 0, L - 1)
        rlev = self.ramp_levels[ridx]
        # --- assemble -------------------------------------------------------
        sh_chars = self.chars[idx]
        r_chars = self.ramp[ridx]
        chars = np.where(flat, r_chars, sh_chars)
        gm = np.where(flat, rlev * self.ramp_scale, self.Gmean[idx])
        tm = np.where(flat, m * self.scale, np.maximum(T.mean(1), 0.0))
        b = np.where(gm > 1e-4, tm / np.maximum(gm, 1e-4), 0.0)
        b = np.clip(b, 0.0, 1.0)
        b = np.where((gm > 1e-4) & (chars != " "), 1.0 - color_mod * (1.0 - b), 0.0).astype(F32)
        return chars.reshape(rows, cols), b.reshape(rows, cols)

    def _map_ramp(self, D, rows, cols, dither, edge_threshold):
        m = D.mean(1)
        L = len(self.ramp)
        q = m.copy()
        if dither:
            q = q + self._cell_dither(rows, cols) * dither
        idx = np.searchsorted(self.ramp_levels, np.clip(q, 0, 1) * 0.999 + 1e-6 - 0.5 / L)
        idx = np.clip(idx, 0, L - 1)
        chars = self.ramp[idx].reshape(rows, cols)
        b = np.clip(m / np.maximum(self.ramp_levels[idx], 0.05), 0.0, 1.0).reshape(rows, cols)
        b = np.where(chars == " ", 0.0, np.maximum(b, 0.35)).astype(F32)
        if edge_threshold:
            g = m.reshape(rows, cols)
            p = np.pad(g, 1, mode="edge")
            gx = (p[:-2, 2:] + 2 * p[1:-1, 2:] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[1:-1, :-2] + p[2:, :-2])
            gy = (p[2:, :-2] + 2 * p[2:, 1:-1] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[:-2, 1:-1] + p[:-2, 2:])
            gy = gy * 0.5  # cells are ~2x taller than wide
            mag = np.hypot(gx, gy)
            ang = (np.degrees(np.arctan2(gy, gx)) + 90.0) % 180.0  # edge direction
            bins = (((ang + 22.5) // 45) % 4).astype(np.int64)
            # map: 0 -> '-', 45 -> '\\' (y down), 90 -> '|', 135 -> '/'
            lut = np.array(["-", "\\", "|", "/"], dtype="<U1")
            edge = (mag > edge_threshold * 4) & (g > 0.06)
            chars = np.where(edge, lut[bins], chars)
            b = np.where(edge, np.maximum(b, np.clip(mag / 2.0, 0.5, 1.0)), b).astype(F32)
        return chars, b

    def _map_braille(self, D, rows, cols):
        thr = self._sub_thresholds(rows, cols)
        on = D > thr
        bits = np.array([0x01, 0x08, 0x02, 0x10, 0x04, 0x20, 0x40, 0x80], dtype=np.int64)
        code = (on * bits[None, :]).sum(1)
        cnt = on.sum(1)
        b = np.where(cnt > 0, (D * on).sum(1) / np.maximum(cnt, 1), 0.0)
        b = np.clip(0.35 + 0.65 * b, 0, 1).astype(F32)
        return self._braille[code].reshape(rows, cols), np.where(cnt > 0, b, 0.0).reshape(rows, cols).astype(F32)

    def _map_blocks(self, D, rows, cols, dither):
        q = np.stack(
            [D[:, [0, 2]].mean(1), D[:, [1, 3]].mean(1), D[:, [4, 6]].mean(1), D[:, [5, 7]].mean(1)], 1
        )
        thr = 0.5 + (self._cell_dither(rows, cols) * (dither * 4 if dither else 0))[:, None]
        on = q > thr * 0.6
        code = on[:, 0] * 1 + on[:, 1] * 2 + on[:, 2] * 4 + on[:, 3] * 8
        cnt = on.sum(1)
        b = np.where(cnt > 0, (q * on).sum(1) / np.maximum(cnt, 1), 0.0)
        b = np.clip(0.25 + 0.75 * b, 0, 1)
        return self._quads[code].reshape(rows, cols), np.where(cnt > 0, b, 0.0).reshape(rows, cols).astype(F32)
