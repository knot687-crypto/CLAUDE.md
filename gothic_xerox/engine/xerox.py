"""The Copier: everything that makes a frame look photocopied.

Light-space stage (before ink inversion)
    tone curve (crushed blacks, blown whites), scan light bar, vignette.
Ink-space stage (what the drum lays down)
    drum streaks, dust & hairs on the platen glass, toner grain, toner
    dropout, toner bleed, posterisation.
Cell stage (after glyph mapping)
    toner specks, misregistration / paper-feed jitter, worn overlay text.

The copier runs on *global* time; every ``scan_period`` seconds the scan bar
sweeps the page (left -> right), the copy generation counter increments and
a fresh set of dust is dealt.  Scenes can read ``frame.bar`` to react to the
light (the eye's pupil contracts, the hands turn to x-ray...).
"""
from __future__ import annotations

import math

import numpy as np

from . import raster
from .noise import value1

F32 = np.float32

BASE = dict(
    contrast=1.18,     # S-curve strength (1 = linear)
    black=0.03,        # light below this -> black
    white=1.0,         # light above this -> full white
    gamma=1.0,
    grain=0.05,        # ink-space noise amplitude
    specks=0.0035,     # fraction of empty cells receiving a toner speck per frame
    dropout=0.012,     # fraction of inked pixels losing toner
    streaks=2,         # vertical drum streaks
    streak_ink=0.16,
    dust=45,           # specks of dust on the glass (per page)
    hairs=2,           # hairs / fibres on the glass (per page)
    vignette=0.32,
    jitter=1.0,        # misregistration event rate multiplier
    scan_period=13.0,  # seconds between scan passes (0 = never)
    scan_dur=2.4,      # seconds for the bar to cross the page
    scan_gain=1.0,     # brightness of the bar
    scan_width=0.022,  # half-width of the bar core (fraction of page width)
    bleed=0.0,         # toner bleed (blur) 0..1
    posterize=0,       # >0: quantise ink into this many levels
    text_wear=0.015,   # probability an overlay glyph is degraded
)

# global wear presets: multipliers / overrides on top of BASE + scene values
WEAR = [
    ("pristine", dict(grain=0.25, specks=0.15, dropout=0.2, streaks=0.0, dust=0.2, hairs=0.0, jitter=0.0,
                      text_wear=0.0)),
    ("worn", {}),
    ("battered", dict(grain=1.8, specks=2.2, dropout=2.0, streaks=1.5, dust=2.0, hairs=1.5, jitter=2.0,
                      text_wear=2.5, bleed_add=0.35, contrast_add=0.15)),
    ("nth generation", dict(grain=2.8, specks=4.0, dropout=4.0, streaks=2.5, dust=3.5, hairs=2.5, jitter=3.5,
                            text_wear=5.0, bleed_add=0.7, contrast_add=0.45, posterize_set=5)),
]

_WORN_TEXT = {
    "E": "F", "B": "P", "O": "C", "R": "P", "Q": "O", "H": "|", "M": "N", "W": "V", "A": "/",
    "e": "c", "o": "c", "a": "c", "m": "n", "#": "+", "@": "o", "%": "/", "8": "3", "0": "C",
}


class Bar:
    """State of the scan light bar."""

    __slots__ = ("active", "x", "width", "strength", "progress")

    def __init__(self):
        self.active = False
        self.x = -1.0          # centre, as a fraction of page width (may be <0 or >1)
        self.width = 0.022     # half-width of the hot core (fraction of width)
        self.strength = 0.0
        self.progress = 0.0    # 0..1 through the current pass

    def light_at(self, u):
        """Bar light falling on normalised page coordinate ``u`` (0..1)."""
        if not self.active:
            return 0.0 if np.ndim(u) == 0 else np.zeros_like(np.asarray(u, dtype=F32))
        d = (np.asarray(u, dtype=F32) - self.x) / max(self.width, 1e-4)
        core = np.exp(-0.5 * d * d)
        halo = 0.3 * np.exp(-0.5 * (d / 3.0) ** 2)
        return (core + halo) * self.strength

    def profiles(self, u):
        """(core, halo) light profiles over page coordinate array ``u``."""
        d = (np.asarray(u, dtype=F32) - self.x) / max(self.width, 1e-4)
        core = np.exp(-0.5 * d * d) * self.strength
        halo = np.exp(-0.5 * (d / 3.0) ** 2) * self.strength
        return core.astype(F32), halo.astype(F32)


class Copier:
    def __init__(self, seed=0, wear=1):
        self.rng = np.random.default_rng(seed + 7919)
        self.seed = seed
        self.wear = int(wear)
        self.scene_params = {}
        self.p = dict(BASE)
        self.t = 0.0
        self.generation = 1
        self.bar = Bar()
        self._scan_t0 = None
        self._scan_dur = BASE["scan_dur"]
        self._next_scan = 4.0
        self._jitter_until = -1.0
        self._cells_t = 0.0
        self._jitter_bands = []
        self._page_key = None
        self._dust = None
        self._streaks = []
        self._vignette = None
        self._forced_bar = None
        self.recompute()

    # ------------------------------------------------------------ parameters
    def configure(self, scene_params=None):
        self.scene_params = dict(scene_params or {})
        self.recompute()

    def set_wear(self, wear):
        self.wear = int(wear) % len(WEAR)
        self.recompute()
        self._page_key = None

    @property
    def wear_name(self):
        return WEAR[self.wear][0]

    def recompute(self):
        p = dict(BASE)
        p.update(self.scene_params)
        mult = WEAR[self.wear][1]
        for k, m in mult.items():
            if k.endswith("_add"):
                key = k[:-4]
                p[key] = p[key] + m
            elif k.endswith("_set"):
                key = k[:-4]
                p[key] = max(p[key], m)
            else:
                p[k] = p[k] * m
        self.p = p

    # ----------------------------------------------------------------- time
    def update(self, t, dt):
        self.t = t
        p = self.p
        # scheduled scan passes
        if self._scan_t0 is None and p["scan_period"] > 0 and t >= self._next_scan:
            self.scan_now()
        b = self.bar
        if self._forced_bar is not None:
            b.active = True
            b.x = self._forced_bar
            b.strength = p["scan_gain"]
            b.width = p["scan_width"]
        elif self._scan_t0 is not None:
            prog = (t - self._scan_t0) / self._scan_dur
            if prog >= 1.0:
                self._scan_t0 = None
                b.active = False
                b.x = -1.0
                b.strength = 0.0
                period = p["scan_period"] if p["scan_period"] > 0 else 1e9
                self._next_scan = t + period * (0.8 + 0.4 * self.rng.random())
            else:
                b.active = True
                b.progress = prog
                b.width = p["scan_width"]
                # constant-speed lamp with soft start/stop, travelling past both edges
                e = prog * prog * (3 - 2 * prog) * 0.35 + prog * 0.65
                b.x = -0.12 + 1.24 * e
                b.strength = p["scan_gain"] * min(1.0, prog * 12.0, (1.0 - prog) * 12.0)
        # misregistration events
        rate = 0.11 * p["jitter"]
        if t > self._jitter_until and rate > 0 and self.rng.random() < rate * max(dt, 0.0):
            self._start_jitter()

    def scan_now(self, dur=None):
        """Start a scan pass immediately."""
        self._scan_t0 = self.t
        self._scan_dur = float(dur or self.p["scan_dur"])
        self.generation += 1
        self._page_key = None  # new dust etc. for the new copy

    def force_bar(self, x):
        """Pin the bar at page fraction ``x`` (None releases it).  Used by transitions."""
        self._forced_bar = x
        if x is None:
            self.bar.active = self._scan_t0 is not None
        else:
            self.bar.active = True
            self.bar.x = x
            self.bar.progress = min(1.0, max(0.0, float(x)))  # a left-to-right pass at x
            self.bar.strength = self.p["scan_gain"]
            self.bar.width = self.p["scan_width"]

    def _start_jitter(self):
        dur = 0.05 + self.rng.random() * 0.22
        self._jitter_until = self.t + dur
        n = 1 + int(self.rng.integers(0, 3))
        bands = []
        for _ in range(n):
            y0 = self.rng.random()
            hgt = 0.01 + self.rng.random() * 0.12
            shift = int(self.rng.choice([-3, -2, -1, 1, 2, 3]))
            bands.append((y0, hgt, shift))
        if self.rng.random() < 0.15:  # whole-page slip
            bands = [(0.0, 1.0, int(self.rng.choice([-1, 1])))]
        self._jitter_bands = bands

    # ---------------------------------------------------------------- pages
    def _ensure_page(self, w, h):
        key = (w, h, self.generation, self.wear, tuple(sorted(self.scene_params.items())))
        if key == self._page_key:
            return
        self._page_key = key
        rng = np.random.default_rng((self.seed * 1000003 + self.generation * 7907 + w * 31 + h) & 0x7FFFFFFF)
        p = self.p
        dust = np.zeros((h, w), dtype=F32)
        nd = int(p["dust"] * (w * h) / (320 * 200))
        if nd > 0:
            xs = rng.random(nd) * w
            ys = rng.random(nd) * h
            vs = 0.35 + rng.random(nd) * 0.6
            raster.splat_aa(dust, xs, ys, vs, mode="max")
            big = rng.random(nd) < 0.18
            raster.splat_aa(dust, xs[big] + 1.0, ys[big] + 0.5, vs[big] * 0.8, mode="max")
        nh = int(round(p["hairs"] * rng.uniform(0.5, 1.5)))
        for _ in range(nh):
            n = int(rng.integers(12, 40))
            ang = rng.random() * math.tau
            x, y = rng.random() * w, rng.random() * h
            pts = []
            for i in range(n):
                ang += rng.normal(0, 0.25)
                x += math.cos(ang) * 2.0
                y += math.sin(ang) * 2.0
                pts.append((x, y))
            raster.polyline(dust, pts, 0.28 + rng.random() * 0.3, mode="max")
        self._dust = dust
        # drum streaks: persistent per wear/scene, re-rolled slowly
        ns = int(round(p["streaks"]))
        self._streaks = [
            (rng.random() * w, (0.5 + rng.random() * 0.5) * p["streak_ink"], rng.random() * 100.0,
             1 if rng.random() < 0.75 else 2)
            for _ in range(ns)
        ]
        # vignette
        ys, xs = np.mgrid[0:h, 0:w].astype(F32)
        u = (xs + 0.5) / w * 2 - 1
        v = (ys + 0.5) / h * 2 - 1
        r = np.sqrt(u * u * 0.85 + v * v)
        vig = 1.0 - p["vignette"] * np.clip((r - 0.62) / 0.75, 0.0, 1.0) ** 1.6
        self._vignette = vig.astype(F32)

    # ------------------------------------------------------------ light stage
    def apply_light(self, lum, frame):
        p = dict(self.p)
        p.update(frame.fx)
        h, w = lum.shape
        self._ensure_page(w, h)
        black, white = p["black"], p["white"]
        x = (lum - black) * (1.0 / max(white - black, 1e-3))
        x = np.maximum(x, 0.0)
        c = p["contrast"]
        if c != 1.0:
            xc = np.minimum(x, 1.0)
            s = xc * xc * (3.0 - 2.0 * xc)
            x = np.where(x <= 1.0, xc + (s - xc) * (c - 1.0) * 1.6, x)
            x = np.maximum(x, 0.0)
        if p["gamma"] != 1.0:
            x = np.power(x, p["gamma"])
        b = self.bar
        if b.active and b.strength > 0:
            u = (np.arange(w, dtype=F32) + 0.5) / w
            core, halo = b.profiles(u)
            # overexpose what is under the lamp, add a hot narrow band of light
            x = x * (1.0 + 1.1 * core + 0.45 * halo)[None, :] + (0.42 * core + 0.035 * halo)[None, :]
        if p["vignette"] > 0:
            x = x * self._vignette
        return x.astype(F32)

    # -------------------------------------------------------------- ink stage
    def apply_ink(self, ink, frame):
        p = dict(self.p)
        p.update(frame.fx)
        h, w = ink.shape
        rng = self.rng
        if p["bleed"] > 0:
            ink = ink + (raster.box_blur(ink, 1) - ink) * min(p["bleed"], 1.0)
        # drum streaks
        if self._streaks:
            yy = np.arange(h, dtype=F32)
            for (sx_, amp, phase, width) in self._streaks:
                xi = int(sx_ + 3.0 * math.sin(self.t * 0.05 + phase)) % w
                prof = amp * (0.35 + 0.65 * value1(yy * 0.035 + phase + self.t * 0.15, seed=int(phase)))
                ink[:, xi] += prof
                if width > 1 and xi + 1 < w:
                    ink[:, xi + 1] += prof * 0.6
        if self._dust is not None and self._dust.shape == ink.shape:
            np.maximum(ink, self._dust * (0.6 + 0.4 * (ink < 0.5)), out=ink)
        g = p["grain"]
        if g > 0:
            noise = rng.random((h, w), dtype=F32)
            ink += (noise - 0.62) * (2.0 * g)
            ink += (noise > 0.9985) * 0.55  # bright toner pops
        d = p["dropout"]
        if d > 0:
            m = rng.random((h, w), dtype=F32) < d
            ink[m & (ink > 0.4)] *= 0.35
        if p["posterize"]:
            n = float(p["posterize"])
            ink = np.floor(ink * n + rng.random((h, w), dtype=F32) * 0.5) / n
        return np.maximum(ink, 0.0).astype(F32)

    # ------------------------------------------------------------- cell stage
    def apply_cells(self, chars, ink, lock, frame):
        p = dict(self.p)
        p.update(frame.fx)
        rows, cols = chars.shape
        rng = self.rng
        # worn overlay text
        tw = p["text_wear"]
        if tw > 0 and lock.any():
            r, c = np.nonzero(lock)
            hit = rng.random(r.size) < tw
            for rr, cc in zip(r[hit], c[hit]):
                ch = chars[rr, cc]
                rep = _WORN_TEXT.get(ch)
                if rep is None or rng.random() < 0.35:
                    ink[rr, cc] *= 0.45
                else:
                    chars[rr, cc] = rep
        # toner specks on empty paper
        sp = p["specks"]
        if sp > 0:
            n = int(sp * rows * cols)
            if n > 0:
                rr = rng.integers(0, rows, n)
                cc = rng.integers(0, cols, n)
                ok = (chars[rr, cc] == " ") & ~lock[rr, cc]
                rr, cc = rr[ok], cc[ok]
                glyphs = np.array(list(".,'`.:.."), dtype="<U1")
                chars[rr, cc] = glyphs[rng.integers(0, len(glyphs), rr.size)]
                ink[rr, cc] = 0.25 + rng.random(rr.size).astype(F32) * 0.5
        # misregistration (a scene may raise the rate per frame via f.fx["jitter"])
        fxj = frame.fx.get("jitter")
        if fxj is not None:
            extra = float(fxj) - float(self.p["jitter"])
            dtc = min(0.1, max(0.0, self.t - self._cells_t))
            if extra > 0 and self.t > self._jitter_until and rng.random() < 0.11 * extra * dtc:
                self._start_jitter()
        self._cells_t = self.t
        if self.t <= self._jitter_until and self._jitter_bands:
            for (y0, hgt, shift) in self._jitter_bands:
                r0 = int(y0 * rows)
                r1 = min(rows, max(r0 + 1, int((y0 + hgt) * rows)))
                chars[r0:r1] = np.roll(chars[r0:r1], shift, axis=1)
                ink[r0:r1] = np.roll(ink[r0:r1], shift, axis=1)
                lock[r0:r1] = np.roll(lock[r0:r1], shift, axis=1)
        return chars, ink
