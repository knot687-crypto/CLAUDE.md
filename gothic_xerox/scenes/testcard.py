"""Developer calibration plate: lit sphere, ramps, strokes and a callout."""
from __future__ import annotations

import math

import numpy as np

from ..engine import mathx as mx
from ..engine import raster as rs
from ..engine.scene import Scene


class Plate(Scene):
    NAME = "testcard"
    PLATE = "0"
    TITLE = "TABULA PROBATIONIS"
    SUBTITLE = "calibration"

    def render(self, f, t):
        h, w = f.h, f.w
        ys, xs = rs.grid(h, w)
        # left: horizontal ramp strip at the bottom
        ramp = np.clip((xs - w * 0.05) / (w * 0.9), 0, 1)
        f.lum[int(h * 0.86):int(h * 0.93)] = ramp[int(h * 0.86):int(h * 0.93)]
        # lit sphere (ray-sphere, analytic)
        cx, cy, R = w * 0.3, h * 0.42, h * 0.32
        u = (xs - cx) * f.aspect / R
        v = (ys - cy) / R
        r2 = u * u + v * v
        inside = r2 < 1
        z = np.sqrt(np.clip(1 - r2, 0, 1))
        L = mx.normalize(np.array([math.cos(t * 0.7) * 0.6, 0.55, 0.6]))
        lam = np.clip(u * L[0] - v * L[1] + z * L[2], 0, 1)
        spec = np.clip((u * L[0] - v * L[1] + z * L[2]), 0, 1) ** 40
        f.lum[inside] = (0.05 + 0.85 * lam + 0.6 * spec)[inside]
        # right: radiating strokes
        ox, oy = w * 0.72, h * 0.42
        ang = np.linspace(0, math.tau, 24, endpoint=False) + t * 0.2
        rs.lines(f.lum, ox + np.cos(ang) * 8, oy + np.sin(ang) * 8, ox + np.cos(ang) * h * 0.3 / f.aspect,
                 oy + np.sin(ang) * h * 0.3, 0.9, mode="max")
        rs.disc(f.lum, ox, oy, h * 0.06, 1.0, aspect=f.aspect)
        # callout
        ac, ar = f.cell_of_px(cx + R * 0.5 / f.aspect, cy - R * 0.6)
        f.leader(ac, ar, f.cols * 0.52, f.rows * 0.12, "SPHAERA LUCIDA", ink=0.95)
        f.text(f.cols * 0.72, f.rows * 0.80, "RADII  XXIV", ink=0.8, align="center")
