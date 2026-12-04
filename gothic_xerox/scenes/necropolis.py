"""PLATE V -- NECROPOLIS: a gothic city surveyed as a LiDAR point cloud.

(storyboard and technique notes: see the end of development; placeholder)
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import mathx as mx
from ..engine.noise import hash2
from ..engine.scene import Scene
from ._necropolis_city import build_city, traffic

F32 = np.float32
TAU = math.tau
LOOP = 45.0


def _smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def wu_lines(acc, x0, y0, x1, y1, v0, v1):
    """Additive anti-aliased lines into ``acc``: one sample per pixel along the
    major axis, split between the two nearest pixels of the minor axis (Wu).
    Values are interpolated from ``v0`` to ``v1`` along each segment."""
    h, w = acc.shape
    flat = acc.reshape(-1)
    dx = x1 - x0
    dy = y1 - y0
    vert = np.abs(dy) >= np.abs(dx)
    for major_y in (True, False):
        sel = vert if major_y else ~vert
        if not np.any(sel):
            continue
        if major_y:
            a0, a1, b0, b1, na, nb = y0[sel], y1[sel], x0[sel], x1[sel], h, w
        else:
            a0, a1, b0, b1, na, nb = x0[sel], x1[sel], y0[sel], y1[sel], w, h
        va, vb = v0[sel], v1[sel]
        sw = a1 < a0
        a0, a1 = np.where(sw, a1, a0), np.where(sw, a0, a1)
        b0, b1 = np.where(sw, b1, b0), np.where(sw, b0, b1)
        va, vb = np.where(sw, vb, va), np.where(sw, va, vb)
        r0 = np.maximum(np.ceil(a0 - 0.5), 0.0)
        r1 = np.minimum(np.floor(a1 - 0.5), na - 1.0)
        n = (r1 - r0 + 1.0).astype(np.int64)
        ok = n > 0
        if not np.any(ok):
            continue
        a0, a1, b0, b1, va, vb, r0, n = a0[ok], a1[ok], b0[ok], b1[ok], va[ok], vb[ok], r0[ok], n[ok]
        span = np.maximum(a1 - a0, 1e-4)
        slope = (b1 - b0) / span
        dv = (vb - va) / span
        seg = np.repeat(np.arange(n.size), n)
        start = np.cumsum(n) - n
        r = (np.arange(int(n.sum())) - np.repeat(start, n)).astype(F32) + r0[seg]
        da = r + 0.5 - a0[seg]
        b = b0[seg] + da * slope[seg] - 0.5
        v = va[seg] + da * dv[seg]
        c = np.floor(b)
        fr = b - c
        c = c.astype(np.int64)
        ri = r.astype(np.int64)
        for cc, wt in ((c, 1.0 - fr), (c + 1, fr)):
            m = (cc >= 0) & (cc < nb)
            idx = ri[m] * w + cc[m] if major_y else cc[m] * w + ri[m]
            flat += np.bincount(idx, weights=(v * wt)[m], minlength=flat.size).astype(F32)
    return acc


class Plate(Scene):
    NAME = "necropolis"
    PLATE = "V"
    TITLE = "NECROPOLIS"
    SUBTITLE = "civitas in tenebris"
    DURATION = LOOP
    SX, SY = 2, 4
    XEROX = dict(grain=0.03, specks=0.002, scan_gain=0.6, vignette=0.36, contrast=1.1, dust=30)

    FOV = 50.0
    LINE_GAIN = 1.6        # line accumulation -> light (1 - exp(-g x))
    LINE_LEVEL = 0.85
    FACE_GAIN = 0.9        # cell speckle density -> light
    FACE_CAP = 0.27        # keep facades in the ' . , : ;' part of the ramp
    FACE_MODE = "cell"     # 'cell' (flat stipple) | 'dots' (sub-cell points)
    DOT_GAIN = 0.6
    FOG_Z0, FOG_ZF = 120.0, 170.0
    _cache = {}

    def __init__(self, seed=0):
        super().__init__(seed)
        self._a = None

    # ------------------------------------------------------------------ assets
    def _load(self):
        if self._a is None:
            key = self.seed
            if key not in Plate._cache:
                Plate._cache[key] = self._prepare(build_city(self.seed or 7), traffic(self.seed or 7))
            self._a = Plate._cache[key]
        return self._a

    @staticmethod
    def _prepare(city, cars):
        def hgain(y):
            return (0.72 + 0.4 * np.clip(y / 90.0, 0.0, 1.0)).astype(F32)

        a = {}
        P = city["P"]
        a["X"], a["Y"], a["Z"] = (np.ascontiguousarray(P[:, k]) for k in range(3))
        a["PW"] = (city["PW"] * hgain(P[:, 1])).astype(F32)
        a["PR"] = np.hypot(P[:, 0], P[:, 2]).astype(F32)
        A, B = city["SA"], city["SB"]
        for k, nm in enumerate("XYZ"):
            a["A" + nm] = np.ascontiguousarray(A[:, k])
            a["B" + nm] = np.ascontiguousarray(B[:, k])
        a["SW0"] = (city["SW"] * hgain(A[:, 1])).astype(F32)
        a["SW1"] = (city["SW"] * hgain(B[:, 1])).astype(F32)
        a["SR0"] = np.hypot(A[:, 0], A[:, 2]).astype(F32)
        a["SR1"] = np.hypot(B[:, 0], B[:, 2]).astype(F32)
        WP = city["WP"]
        a["WX"], a["WY"], a["WZ"] = (np.ascontiguousarray(WP[:, k]) for k in range(3))
        nw = WP.shape[0]
        rng = np.random.default_rng(1234)
        a["w_fl"] = rng.random(nw) < 0.12                      # windows that switch on and off
        a["w_period"] = rng.uniform(5.0, 16.0, nw).astype(F32)
        a["w_phase"] = rng.uniform(0.0, 40.0, nw).astype(F32)
        a["w_v"] = rng.uniform(0.45, 0.95, nw).astype(F32)
        a["beacons"] = city["beacons"]
        a["searchlights"] = city["searchlights"]
        a["pulses"] = city["pulses"]
        a["cars"] = cars
        a["bld"] = city["bld"]
        return a

    def setup(self, f):
        self._load()

    def reset(self):
        self._load()

    # ------------------------------------------------------------------ camera
    def camera(self, t):
        ph = TAU * (t - 15.0) / LOOP            # 0 at the first dive
        q = 0.5 + 0.5 * math.cos(2.0 * ph)       # 1 at both dives (t = 15, 37.5)
        d = q * q * q
        yaw = -0.5 * math.pi + ph - 0.2 * math.sin(2.0 * ph)
        rh = 150.0 - 58.0 * d                    # horizontal distance of the eye
        ey = 112.0 - 50.0 * d                    # eye height
        ty = 12.0 + 40.0 * d                     # look-at height
        eye = np.array([math.sin(yaw) * rh, ey, math.cos(yaw) * rh], F32)
        tgt = np.array([0.0, ty, 0.0], F32)
        return mx.Camera(eye, tgt, fov=self.FOV)

    # ------------------------------------------------------------------ render
    def render(self, f, t):
        a = self._load()
        cam = self.camera(t)
        w, h = f.w, f.h
        fy = cam.focal(h)
        fx = fy / f.aspect
        R = cam.R
        ex, ey, ez = (float(v) for v in cam.eye)
        self._cam = (R, ex, ey, ez, fx, fy, w, h)
        bar = f.bar
        scan = None
        if bar is not None and bar.active and bar.strength > 0.01:
            scan = (float(bar.x), min(bar.strength / 0.6, 1.0))

        lines = np.zeros((h, w), F32)
        light = np.zeros((h, w), F32)

        # ---- structural lines
        x0, y0, z0 = self._xf(a["AX"], a["AY"], a["AZ"])
        x1, y1, z1 = self._xf(a["BX"], a["BY"], a["BZ"])
        near = 3.0
        ok = (z0 > near) | (z1 > near)
        ok &= ~(((x0 < 0) & (x1 < 0)) | ((x0 >= w) & (x1 >= w)) | ((y0 < 0) & (y1 < 0)) | ((y0 >= h) & (y1 >= h))
                | ((z0 <= near) | (z1 <= near)))
        idx = np.flatnonzero(ok)
        v0 = a["SW0"][idx] * self._mod(t, z0[idx], a["SR0"][idx], x0[idx] / w, scan)
        v1 = a["SW1"][idx] * self._mod(t, z1[idx], a["SR1"][idx], x1[idx] / w, scan)
        wu_lines(lines, x0[idx], y0[idx], x1[idx], y1[idx], v0, v1)

        # ---- facade / roof speckle
        px, py, pz = self._xf(a["X"], a["Y"], a["Z"])
        ok = (pz > near) & (px >= 0) & (px < w) & (py >= 0) & (py < h)
        idx = np.flatnonzero(ok)
        wt = a["PW"][idx] * self._mod(t, pz[idx], a["PR"][idx], px[idx] / w, scan)
        xi = px[idx].astype(np.int64)
        yi = py[idx].astype(np.int64)
        if self.FACE_MODE == "cell":
            cols, rows = f.cols, f.rows
            cell = (yi // f.sy) * cols + xi // f.sx
            S = np.bincount(cell, weights=wt, minlength=rows * cols).astype(F32).reshape(rows, cols)
            # perspective: a cell covers more world area far away -> normalise by depth^2 roughly
            F = self.FACE_CAP * (1.0 - np.exp(-S * self.FACE_GAIN))
            face = np.broadcast_to(F[:, None, :, None], (rows, f.sy, cols, f.sx)).reshape(h, w)
        else:
            acc = np.bincount(yi * w + xi, weights=wt, minlength=w * h).astype(F32).reshape(h, w)
            face = 1.0 - np.exp(-acc * self.DOT_GAIN)

        f.lum[:] = self.LINE_LEVEL * (1.0 - np.exp(-lines * self.LINE_GAIN)) + face + light

    # ---------------------------------------------------------------- helpers
    def _xf(self, X, Y, Z):
        R, ex, ey, ez, fx, fy, w, h = self._cam
        dx = X - ex
        dy = Y - ey
        dz = Z - ez
        cz = dx * R[2, 0] + dy * R[2, 1] + dz * R[2, 2]
        cx = dx * R[0, 0] + dy * R[0, 1] + dz * R[0, 2]
        cy = dx * R[1, 0] + dy * R[1, 1] + dz * R[1, 2]
        inv = 1.0 / np.maximum(cz, 0.5)
        return 0.5 * w + cx * inv * fx, 0.5 * h - cy * inv * fy, cz

    def _mod(self, t, z, r, u, scan):
        """Per-element light: depth fog, near fade, survey rings, scan sheet."""
        m = np.exp(-np.maximum(z - self.FOG_Z0, 0.0) / self.FOG_ZF) * _smooth(8.0, 30.0, z)
        return m.astype(F32)
