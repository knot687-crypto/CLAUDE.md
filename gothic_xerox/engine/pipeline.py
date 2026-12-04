"""Scene -> (chars, ink) composition shared by the live app and the snapshot tool."""
from __future__ import annotations

import numpy as np

from .asciimap import AsciiMapper
from .frame import CELL_ASPECT, Frame, apply_overlays
from .xerox import Copier

F32 = np.float32


class Renderer:
    def __init__(self, seed=0, wear=1, cell_aspect=CELL_ASPECT, glyph_override=None):
        self.seed = seed
        self.copier = Copier(seed=seed, wear=wear)
        self.cell_aspect = cell_aspect
        self.glyph_override = glyph_override
        self._frames = {}
        self._mappers = {}
        self.plate_marks = True
        self.last_frame = None

    def mapper_for(self, scene):
        glyphs = getattr(scene, "GLYPH_SET", None) or None
        ramp = getattr(scene, "RAMP", None) or None
        key = (glyphs or "", ramp or "")
        m = self._mappers.get(key)
        if m is None:
            kw = {}
            if glyphs:
                kw["glyphs"] = glyphs
            if ramp:
                kw["ramp"] = ramp
            m = AsciiMapper(**kw)
            self._mappers[key] = m
        return m

    def frame_for(self, scene, cols, rows):
        key = (scene.NAME, cols, rows, scene.SX, scene.SY, self.cell_aspect)
        f = self._frames.get(key)
        if f is None:
            # drop stale frames of this scene
            for k in [k for k in self._frames if k[0] == scene.NAME]:
                del self._frames[k]
            f = Frame(cols, rows, scene.SX, scene.SY, self.cell_aspect)
            self._frames[key] = f
        f.clear()
        f.copier = self.copier
        return f

    def activate(self, scene):
        """Apply the scene's copier preferences (call when a scene starts)."""
        self.copier.configure(scene.XEROX)

    def render(self, scene, cols, rows, t, paper=False):
        f = self.frame_for(scene, cols, rows)
        f.paper = paper
        scene.ensure_setup(f)
        f.t = t
        scene.render(f, t)
        self.last_frame = f
        return self.compose(scene, f)

    def compose(self, scene, f):
        cp = self.copier
        light = cp.apply_light(f.lum, f)
        ink = cp.apply_ink(light, f)
        mode = self.glyph_override or f.glyph_mode or scene.GLYPHS
        mapper = self.mapper_for(scene)
        chars, strength = mapper.map(
            ink, f.rows, f.cols, mode=mode, dither=scene.DITHER, hysteresis=scene.HYSTERESIS,
            gamma=scene.MAP_GAMMA, color_mod=scene.COLOR_MOD,
        )
        chars = np.ascontiguousarray(chars).copy()
        strength = np.ascontiguousarray(strength, dtype=F32).copy()
        lock = np.zeros(chars.shape, dtype=bool)
        apply_overlays(f.ops, chars, strength, lock)
        if self.plate_marks and scene.PLATE_STYLE != "none":
            self._plate_marks(scene, chars, strength, lock)
        cp.apply_cells(chars, strength, lock, f)
        return chars, strength

    def _plate_marks(self, scene, chars, ink, lock):
        rows, cols = chars.shape
        if rows < 8 or cols < 30:
            return
        v = 0.55
        bottom = "%s  %s" % (scene.TITLE, scene.SUBTITLE) if scene.SUBTITLE else scene.TITLE
        items = [(rows - 1, 2, bottom, "left")]
        if scene.PLATE_STYLE == "full":
            items += [
                (0, 2, "TAB. %s" % scene.PLATE, "left"),
                (0, cols - 3, "No. %04d" % self.copier.generation, "right"),
                (rows - 1, cols - 3, "GOTHIC XEROX", "right"),
            ]
        for (r, c, s, align) in items:
            n = len(s)
            c0 = c if align == "left" else c - n + 1
            for i, ch in enumerate(s):
                cc = c0 + i
                if 0 <= cc < cols and ch != " ":
                    chars[r, cc] = ch
                    ink[r, cc] = v
                    lock[r, cc] = True
