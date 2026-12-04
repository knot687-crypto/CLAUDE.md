"""Scene base class -- subclass this to make a plate.

Minimal scene::

    from ..engine.scene import Scene

    class Plate(Scene):
        NAME = "demo"           # registry key, ascii, lowercase
        PLATE = "0"             # roman numeral shown in the corner
        TITLE = "DEMO"          # shown bottom-left (may contain unicode)
        SUBTITLE = "a test"
        def render(self, f, t):
            f.lum[:] = 0.5      # draw light into the supersampled buffer

Lifecycle (driven by engine.app / tools/snapshot.py):

``__init__(seed)``      cheap; heavy assets belong in ``setup``.
``setup(f)``            once per buffer size (called again after a resize).
``reset()``             each time the scene (re)starts at t = 0.
``update(t, dt)``       advance simulations (particles, boids...).
``render(f, t)``        draw the frame for scene time ``t`` (seconds).

Rendering must depend only on state + ``t`` so snapshots are reproducible.
"""
from __future__ import annotations

import numpy as np


class Scene:
    NAME = "base"
    PLATE = "0"
    TITLE = "UNTITLED"
    SUBTITLE = ""
    DURATION = 32.0          # seconds in autoplay
    SX, SY = 2, 4            # supersampling per cell (keep SY == 2*SX for square pixels)
    GLYPHS = "shape"         # 'shape' | 'ramp' | 'braille' | 'blocks'
    GLYPH_SET = None         # optional custom glyph string for 'shape'
    RAMP = None              # optional custom hatch ramp for flat cells (default " .,:;+=xX#%&@")
    DITHER = 0.05            # ordered dither amplitude for glyph mapping
    HYSTERESIS = 0.04        # temporal stickiness of glyph choice (reduces shimmer)
    MAP_GAMMA = 1.0          # gamma applied to ink before glyph mapping
    COLOR_MOD = 0.85         # how much colour (vs. glyph density) carries tone
    XEROX = {}               # copier overrides, see engine.xerox.BASE
    PLATE_STYLE = "full"     # 'full' | 'minimal' | 'none'  (engine-drawn plate marks)

    def __init__(self, seed=0):
        self.seed = int(seed)
        self.rng = np.random.default_rng(self.seed)
        self._setup_key = None

    # hooks ---------------------------------------------------------------
    def setup(self, f):
        pass

    def reset(self):
        pass

    def update(self, t, dt):
        pass

    def render(self, f, t):
        raise NotImplementedError

    # helpers -------------------------------------------------------------
    def ensure_setup(self, f):
        key = (f.cols, f.rows, f.sx, f.sy, round(f.cell_aspect, 3))
        if key != self._setup_key:
            self.setup(f)
            self._setup_key = key
