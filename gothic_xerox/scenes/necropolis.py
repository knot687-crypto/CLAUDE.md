"""PLATE V -- NECROPOLIS: a gothic city surveyed as a LiDAR point cloud.

Storyboard (camera cycle 90 s, dive every 45 s; autoplay shows one half)
    0 - 5 s   the survey begins: a scan ring expands from the cathedral and
              the city condenses out of the dark behind its leading edge.
    5 - 21 s  high oblique orbit over the old town's steep gables toward the
              downtown cluster of setback towers, pinnacles and spires.  Light
              moves everywhere: traffic streams along the avenues, aviation
              beacons blink on the spires, lit windows flicker on and off,
              light pulses climb the gothic towers, two searchlights rake the
              sky from the cathedral's twin spires.
    21- 39 s  the camera dives toward the core, the towers rise around it,
              then it pulls back up.
    any time  when the copier's scan bar crosses the page a LiDAR wall of
              light sweeps through the city in the same direction, slicing
              the buildings and leaving a decaying afterglow behind it.
              A fainter survey ring pings out from the cathedral every 17 s.

Technique
    The city (``_necropolis_city``) is generated once per seed: ~180k points
    on facades (window-grid structure), corners, roof lines, gables, spires,
    lancet tracery, flying buttresses, street dashes and kerbs, plus a table
    of buildings, beacons, searchlights and traffic lanes.  Each frame every
    point is transformed by a pinhole camera and *added* into the light
    buffer with ``np.bincount`` -- additive accumulation gives the
    translucent, see-through LiDAR look.  Weights carry depth fog and a
    perspective compensation; a soft exponential tone curve maps density to
    light.  Moving lights (cars with long-exposure trails, beacons,
    searchlight cones) are drawn on top.  Everything is an analytic function
    of ``t``, so any frame can be rendered directly.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import mathx as mx
from ..engine import raster as rs
from ..engine.noise import hash2, value1
from ..engine.scene import Scene
from ._necropolis_city import EDGE, FACADE, GROUND, ROOF, SPIRE, TRACERY, WINDOW, build_city, traffic

F32 = np.float32
TAU = math.tau


def _bump(u, a, b):
    """Smooth 0 -> 1 -> 0 bump over [a, b] (C1 at the ends)."""
    x = min(max((u - a) / (b - a), 0.0), 1.0)
    return 0.5 - 0.5 * math.cos(TAU * x)


class Plate(Scene):
    NAME = "necropolis"
    PLATE = "V"
    TITLE = "NECROPOLIS"
    SUBTITLE = "civitas in tenebris"
    DURATION = 45.0
    SX, SY = 2, 4
    XEROX = dict(grain=0.03, specks=0.003, scan_gain=0.55, vignette=0.42, contrast=1.08, dust=35)

    FOV = 58.0
    GAIN_LINES = 2.0
    GHOST = 0.16
    GAIN_SPECK = 2.6
    ORBIT = 90.0          # seconds per revolution
    _cache = {}

    # ------------------------------------------------------------------ setup
    def __init__(self, seed=0):
        super().__init__(seed)
        self._assets = None

    def _load(self):
        if self._assets is not None:
            return
        key = self.seed
        if key not in Plate._cache:
            city = build_city(self.seed or 7)
            cars = traffic(self.seed or 7)
            Plate._cache[key] = self._prepare(city, cars)
        self._assets = Plate._cache[key]

    @staticmethod
    def _prepare(city, cars):
        P = city["P"]
        a = dict(
            X=np.ascontiguousarray(P[:, 0]), Y=np.ascontiguousarray(P[:, 1]), Z=np.ascontiguousarray(P[:, 2]),
            W=city["W"], K=city["K"], R=np.hypot(P[:, 0], P[:, 2]).astype(F32),
        )
        # layer 0: line work (edges, spires, tracery, windows, street marks); layer 1: facade speckle
        a["layer"] = np.isin(city["K"], (FACADE, ROOF)).astype(np.int64)
        win = city["WIN"]
        a["win_idx"] = np.flatnonzero(win >= 0)
        a["win_id"] = win[a["win_idx"]]
        a["n_win"] = int(city["n_win"])
        rng = np.random.default_rng(99)
        a["win_period"] = rng.uniform(2.5, 9.0, a["n_win"]).astype(F32)
        a["win_phase"] = rng.uniform(0, 50, a["n_win"]).astype(F32)
        a["win_pon"] = np.where(rng.random(a["n_win"]) < 0.25, 0.45, 0.88).astype(F32)
        # light pulses climbing the edges of tall gothic towers
        bld = city["bld"]
        bid = city["BID"]
        K = city["K"]
        pulse_pts = np.flatnonzero((bid >= 0) & np.isin(K, (EDGE, SPIRE, TRACERY)))
        pulse_pts = pulse_pts[bld["pulse"][bid[pulse_pts]]]
        a["pulse_idx"] = pulse_pts
        a["pulse_y"] = P[pulse_pts, 1]
        b = bid[pulse_pts]
        a["pulse_speed"] = bld["speed"][b]
        a["pulse_phase"] = bld["phase"][b]
        a["pulse_top"] = bld["top"][b]
        a["beacons"] = city["beacons"]
        # searchlight cone templates (fixed random offsets -> stable beams)
        n = 2600
        u = rng.random(n).astype(F32) ** 0.8
        ang = rng.random(n).astype(F32) * TAU
        rad = np.sqrt(rng.random(n)).astype(F32)
        a["sl_u"], a["sl_ca"], a["sl_sa"], a["sl_r"] = u, np.cos(ang), np.sin(ang), rad
        a["searchlights"] = city["searchlights"]
        a["cars"] = cars
        return a

    def setup(self, f):
        self._load()

    def reset(self):
        self._load()

    # ----------------------------------------------------------------- camera
    def camera(self, t):
        u = t % 45.0
        d = _bump(u, 19.0, 41.0)
        d = d * d * (3 - 2 * d)
        yaw = 0.55 + TAU * (t / self.ORBIT)
        elev = math.radians(47.0 - 27.0 * d)
        radius = 178.0 - 62.0 * d
        tgt = np.array([4.0 * math.sin(t * 0.05), 2.0 + 22.0 * d, 2.0], F32)
        ce = math.cos(elev)
        eye = tgt + radius * np.array([math.sin(yaw) * ce, math.sin(elev), math.cos(yaw) * ce], F32)
        # slight hand-held drift
        eye = eye + np.array([math.sin(t * 0.31) * 1.5, math.sin(t * 0.23) * 1.2, math.cos(t * 0.27) * 1.5], F32)
        return mx.Camera(eye, tgt, fov=self.FOV)

    # ----------------------------------------------------------------- render
    def render(self, f, t):
        self._load()
        cam = self.camera(t)
        fpx = cam.focal(f.h)
        acc = self.accumulate(f, t, cam, fpx)
        lines = 1.0 - np.exp(-acc[0] * self.GAIN_LINES)
        speck = 1.0 - np.exp(-acc[1] * self.GAIN_SPECK)
        f.lum[:] = lines * 0.92 + speck * 0.55
        self._traffic(f, cam, fpx, t)
        self._beacons(f, cam, fpx, t)

    def accumulate(self, f, t, cam, fpx):
        a = self._assets
        w, h = f.w, f.h
        R = cam.R
        ex, ey, ez = (float(v) for v in cam.eye)

        X, Y, Z = a["X"], a["Y"], a["Z"]
        dx = X - ex
        dy = Y - ey
        dz = Z - ez
        cz = dx * R[2, 0] + dy * R[2, 1] + dz * R[2, 2]
        cx = dx * R[0, 0] + dy * R[0, 1] + dz * R[0, 2]
        cy = dx * R[1, 0] + dy * R[1, 1] + dz * R[1, 2]
        vis = cz > 2.0
        inv = 1.0 / np.where(vis, cz, 1.0)
        px = 0.5 * w + cx * inv * (fpx / f.aspect)
        py = 0.5 * h - cy * inv * fpx
        sel = vis & (px >= 0) & (px < w) & (py >= 0) & (py < h)

        # ---- per-point light modulation
        mod = np.ones(X.shape[0], dtype=F32)
        # flickering windows
        n_win = a["n_win"]
        if n_win:
            wid = np.arange(n_win)
            slot = np.floor((t + a["win_phase"]) / a["win_period"]).astype(np.int64)
            r = (hash2(wid, slot, 17) >> np.uint32(8)).astype(F32) * (1.0 / 16777216.0)
            on = (r < a["win_pon"]).astype(F32)
            mod[a["win_idx"]] = on[a["win_id"]] * 1.0 + 0.05
        # light pulses climbing gothic towers
        if a["pulse_idx"].size:
            top = a["pulse_top"]
            span = top + 40.0
            yp = np.mod(t * a["pulse_speed"] + a["pulse_phase"] * 7.0, span) - 8.0
            dd = (a["pulse_y"] - yp) / (1.6 + 0.02 * top)
            mod[a["pulse_idx"]] += 3.2 * np.exp(-dd * dd)
        # intro survey: the city condenses behind an expanding ring
        Rr = a["R"]
        if t < 7.0:
            rr = 175.0 * mx.ease_out_cubic(t / 5.5)
            front = np.exp(-((Rr - rr) / 3.0) ** 2)
            reveal = np.clip((rr - Rr) / 18.0, 0.0, 1.0)
            mod *= reveal * (0.35 + 0.65 * reveal)
            mod += front * 4.0 * (1.0 - t / 7.0)
        # periodic survey ping from the cathedral
        tp = (t - 9.0) % 17.0
        if t > 9.0 and tp < 4.5:
            rr = 190.0 * (tp / 4.5)
            fade = 1.0 - tp / 4.5
            dd = (Rr - rr) / 2.2
            mod += 2.2 * fade * np.exp(-dd * dd)
        # LiDAR wall tied to the copier's scan bar
        bar = f.bar
        if bar is not None and bar.active and bar.strength > 0.01:
            right = cam.right
            nx, nz = float(right[0]), float(right[2])
            nn = math.hypot(nx, nz) or 1.0
            nx, nz = nx / nn, nz / nn
            s = X * nx + Z * nz
            sp = -150.0 + 300.0 * (bar.x + 0.12) / 1.24
            dd = s - sp
            wall = np.exp(-(dd / 2.4) ** 2) * 5.0
            glow = np.where(dd < 0, np.exp(dd / 22.0), 0.0) * 1.4
            mod = mod * (1.0 + glow * bar.strength) + wall * bar.strength
        # ---- soft occlusion: per-cell depth buffer from the points themselves
        z = cz[sel]
        pxs = px[sel].astype(np.int64)
        pys = py[sel].astype(np.int64)
        cols, rows = f.cols, f.rows
        cell = (pys // f.sy) * cols + (pxs // f.sx)
        zb = np.full(rows * cols, np.inf, dtype=F32)
        np.minimum.at(zb, cell, z)
        zb = zb.reshape(rows, cols)
        zp = np.pad(zb, 1, mode="constant", constant_values=np.inf)
        ero = zb.copy()
        for oy in (0, 1, 2):
            for ox in (0, 1, 2):
                np.minimum(ero, zp[oy:oy + rows, ox:ox + cols], out=ero)
        self._zcell = ero  # reused for traffic / beacons occlusion
        occ = z > ero.reshape(-1)[cell] * 1.012 + 2.5
        ghost = np.where(occ, self.GHOST, 1.0).astype(F32)
        norm = (fpx / 177.0) ** 2 * 1.0
        fog = np.exp(-np.maximum(z - 130.0, 0.0) / 190.0) * (150.0 / np.maximum(z, 40.0)) ** 0.55
        wgt = a["W"][sel] * mod[sel] * fog * norm * ghost
        idx = pys * w + pxs + a["layer"][sel] * (w * h)
        acc = np.bincount(idx, weights=wgt, minlength=2 * w * h).astype(F32).reshape(2, h, w)
        self._searchlights(acc[1], cam, fpx, f, t, w, h)
        return acc

    # --------------------------------------------------------------- lights
    def _project(self, cam, P, fpx, f):
        C = (np.asarray(P, F32) - cam.eye) @ cam.R.T
        z = C[:, 2]
        ok = z > 2.0
        zi = 1.0 / np.where(ok, z, 1.0)
        x = 0.5 * f.w + C[:, 0] * zi * (fpx / f.aspect)
        y = 0.5 * f.h - C[:, 1] * zi * fpx
        return x, y, z, ok

    def _traffic(self, f, cam, fpx, t):
        c = self._assets["cars"]
        L = c["L"]
        s = np.mod(c["s0"] + c["v"] * t, L)
        trail = np.minimum(c["v"] * 0.55, s)
        hx = c["ox"] + c["dx"] * s
        hz = c["oz"] + c["dz"] * s
        tx = hx - c["dx"] * trail
        tz = hz - c["dz"] * trail
        # fade at the ends of the lane and under the cathedral plaza
        edge = np.clip(np.minimum(s, L - s) / 14.0, 0.0, 1.0)
        plaza = (np.abs(hx) < 32.0) & (np.abs(hz) < 15.5)
        alpha = (edge * (~plaza)).astype(F32) * c["bright"]
        n = hx.size
        H = np.stack([hx, np.full(n, 0.35), hz], 1)
        T = np.stack([tx, np.full(n, 0.35), tz], 1)
        x0, y0, z0, ok0 = self._project(cam, H, fpx, f)
        x1, y1, z1, ok1 = self._project(cam, T, fpx, f)
        fog = np.exp(-np.maximum(z0 - 130.0, 0.0) / 230.0)
        v = alpha * fog
        ok = ok0 & ok1 & (v > 0.02)
        if not np.any(ok):
            return
        rs.lines(f.lum, x0[ok], y0[ok], x1[ok], y1[ok], v[ok] * 1.1, v1=v[ok] * 0.08, mode="max")
        rs.splat_aa(f.lum, x0[ok], y0[ok], v[ok] * 1.3, mode="add")

    def _beacons(self, f, cam, fpx, t):
        b = self._assets["beacons"]
        if b.size == 0:
            return
        x, y, z, ok = self._project(cam, b[:, :3], fpx, f)
        period, phase, size = b[:, 3], b[:, 4], b[:, 5]
        ph = np.mod(t / period + phase, 1.0)
        flash = np.where(ph < 0.16, 1.0, 0.0) + np.exp(-ph * 9.0) * 0.4
        fog = np.exp(-np.maximum(z - 160.0, 0.0) / 260.0)
        for i in np.flatnonzero(ok):
            v = float(flash[i] * fog[i])
            if v < 0.02:
                rs.splat(f.lum, [x[i]], [y[i]], 0.35 * float(fog[i]), mode="max")
                continue
            rs.glow(f.lum, float(x[i]), float(y[i]), 1.1 * float(size[i]) * (fpx / 177.0) ** 0.5, v * 0.9,
                    aspect=f.aspect)
            rs.splat_aa(f.lum, [x[i]], [y[i]], v * 1.5, mode="add")

    def _searchlights(self, acc, cam, fpx, f, t, w, h):
        a = self._assets
        src = a["searchlights"]
        if src.size == 0:
            return
        u, ca, sa, rad = a["sl_u"], a["sl_ca"], a["sl_sa"], a["sl_r"]
        length = 230.0
        for k, p0 in enumerate(src):
            az = 0.9 * math.sin(t * 0.21 + k * 2.4) + (0.5 if k == 0 else -0.5) + math.pi * k
            el = math.radians(62.0 + 14.0 * math.sin(t * 0.17 + k * 1.3))
            d = np.array([math.cos(el) * math.cos(az), math.sin(el), math.cos(el) * math.sin(az)], F32)
            e1 = np.cross(d, np.array([0, 1, 0], F32))
            e1 /= max(float(np.linalg.norm(e1)), 1e-6)
            e2 = np.cross(d, e1)
            spread = 0.035
            along = u * length
            r = rad * along * spread
            P = (p0[None, :] + along[:, None] * d[None, :] + (r * ca)[:, None] * e1[None, :]
                 + (r * sa)[:, None] * e2[None, :])
            x, y, z, ok = self._project(cam, P, fpx, f)
            ok &= (x >= 0) & (x < w) & (y >= 0) & (y < h)
            if not np.any(ok):
                continue
            flick = 0.88 + 0.12 * math.sin(t * 7.3 + k * 2.1) * math.sin(t * 3.1 + k)
            wt = (1.0 - u[ok]) ** 1.6 * 0.006 * flick * (fpx / 177.0) ** 2 * (150.0 / np.maximum(z[ok], 40.0))
            idx = y[ok].astype(np.int64) * w + x[ok].astype(np.int64)
            acc += np.bincount(idx, weights=wt, minlength=w * h).astype(F32).reshape(h, w)
