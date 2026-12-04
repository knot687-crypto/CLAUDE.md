r"""PLATE V -- NECROPOLIS: a gothic city surveyed as a LiDAR point cloud.

Storyboard (45 s seamless loop: one orbit, two swoops; t keeps running after)
    0 - 5 s   the survey begins: a ring of light expands from the cathedral
              and the city condenses out of the dark behind its front.
    5 - 9 s   high aerial oblique (35 deg): a ring of gothic towers and slabs
              round the cathedral plaza, a stippled town of perimeter blocks
              and dark street gaps to the frame edges, black sky.
    9 - 21 s  the camera swoops in (to 24 deg, 2/3 of the distance) and arrives
              at t = 15 looking down the boulevard at the twin-spired west
              front, towers rising out of frame on both sides; then pulls out.
    21- 45 s  the orbit continues round the apse; second swoop at t = 37.5 from
              the east; back to the opening view at t = 45.
    always    light in motion: head/tail-light streams in both directions on
              every street (long-exposure streaks; a four-lane boulevard),
              packets of light climbing the corners and spire ribs of the tall
              gothic towers, aviation beacons flashing on spires and masts,
              windows switching on and off, two searchlights raking the sky
              from the west towers, an aircraft crossing once per loop, and a
              survey ring pinging out from the cathedral every 15 s.
    scan bar  the copier's lamp is the LiDAR sheet: ahead of it the city dims
              (unsurveyed), under it the surfaces flare into the hatch ramp,
              behind it a glowing wake fades back.

Technique
    ``_necropolis_city`` builds the city once per seed (~0.1 s, cached): ~9k
    structural segments, ~23k facade/roof returns, ~500 lit windows, plus
    beacons, searchlights, tower pulses and traffic lanes.  Per frame:
    * returns are projected and splatted into a per-cell depth buffer
      (np.minimum.at, 3x3 hole fill): hidden lines keep 10 %, hidden returns
      15 % -- translucent like LiDAR but the massing stays legible;
    * returns -> per-cell stipple (bilinear at cell resolution, weights ~1/z^2
      so the density is range-independent, capped so flat cells only use
      ' . , : ;'), suppressed in cells a line owns;
    * segments -> Wu-style lines (one sample per pixel along the major axis,
      minor axis snapped to a sub-pixel): every edge owns one sub-column/row,
      so the shape mapper draws | _ - ' / \ and never a grey (hatched) cell;
      short details fade with projected size (LOD);
    * height gain (towers luminous, town receding), depth fog, near fade;
    * lights are drawn on top and tested against the raw depth buffer.
    render ~10-12 ms at 160x48 (numpy only).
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


def wu_lines(acc, x0, y0, x1, y1, v0, v1, z0=None, z1=None, occ=None):
    """Additive anti-aliased lines into ``acc``: one sample per pixel along the
    major axis, snapped to the nearest pixel of the minor axis: a line always
    owns a single sub-column (or sub-row) of a cell, so the glyph mapper sees a
    stroke (``| _ - ' /``) and never a uniform grey cell (which would turn
    into hatching).  Values go from ``v0`` to ``v1``.
    With ``occ = (zcell, cols, sx, sy, ghost, scan)`` samples behind the
    per-cell depth buffer keep only ``ghost`` of their light, except under the
    LiDAR sheet (``scan``, unused here: the sheet lights surfaces, see render)."""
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
        za, zb = (z0[sel], z1[sel]) if occ is not None else (va, vb)
        sw = a1 < a0
        a0, a1 = np.where(sw, a1, a0), np.where(sw, a0, a1)
        b0, b1 = np.where(sw, b1, b0), np.where(sw, b0, b1)
        va, vb = np.where(sw, vb, va), np.where(sw, va, vb)
        za, zb = np.where(sw, zb, za), np.where(sw, za, zb)
        r0 = np.maximum(np.ceil(a0 - 0.5), 0.0)
        r1 = np.minimum(np.floor(a1 - 0.5), na - 1.0)
        n = (r1 - r0 + 1.0).astype(np.int64)
        ok = n > 0
        if not np.any(ok):
            continue
        a0, a1, b0, b1, va, vb, r0, n = a0[ok], a1[ok], b0[ok], b1[ok], va[ok], vb[ok], r0[ok], n[ok]
        za, zb = za[ok], zb[ok]
        span = np.maximum(a1 - a0, 1e-4)
        slope = (b1 - b0) / span
        dv = (vb - va) / span
        seg = np.repeat(np.arange(n.size), n)
        start = np.cumsum(n) - n
        r = (np.arange(int(n.sum())) - np.repeat(start, n)).astype(F32) + r0[seg]
        da = r + 0.5 - a0[seg]
        b = b0[seg] + da * slope[seg] - 0.5
        v = va[seg] + da * dv[seg]
        c = np.floor(b + 0.5).astype(np.int64)   # snap the minor axis: one sub-column/row per line
        ri = r.astype(np.int64)
        if occ is not None:
            zcell, cols, sx, sy, ghost, scan = occ
            z = za[seg] + da * ((zb - za) / span)[seg]
            cb = np.clip(c, 0, nb - 1)
            cell = (ri // sy) * cols + cb // sx if major_y else (cb // sy) * cols + ri // sx
            v = np.where(z > zcell[cell] * 1.01 + 1.2, v * ghost, v)
        m = (c >= 0) & (c < nb)
        idx = ri[m] * w + c[m] if major_y else c[m] * w + ri[m]
        flat += np.bincount(idx, weights=v[m], minlength=flat.size).astype(F32)
    return acc


class Plate(Scene):
    NAME = "necropolis"
    PLATE = "V"
    TITLE = "NECROPOLIS"
    SUBTITLE = "civitas in tenebris"
    DURATION = LOOP
    SX, SY = 2, 4
    XEROX = dict(grain=0.012, specks=0.002, scan_gain=0.6, vignette=0.3, contrast=1.1, dust=30)
    HYSTERESIS = 0.12      # sticky glyph choice: a slowly orbiting cloud should not shimmer

    FOV = 46.0
    LINE_GAIN = 2.0        # line accumulation -> light (1 - exp(-g x))
    LINE_LEVEL = 0.85
    FACE_GAIN = 0.6        # per-cell facade returns -> stipple light
    FACE_CAP = 0.26        # keep the stipple in the ' . , : ;' part of the hatch ramp
    FACE_MODE = "cell"     # 'cell' (flat stipple) | 'dots' (raw sub-cell returns)
    DOT_GAIN = 0.6
    GHOST_LINE = 0.1       # hidden structure keeps this much light (LiDAR translucency)
    GHOST_FACE = 0.15
    Z_REF = 190.0          # facade returns weighted ~ 1/z^2: constant stipple at any range
    FOG_Z0, FOG_ZF = 120.0, 170.0
    NEAR = 3.0
    _cache = {}

    def __init__(self, seed=0):
        super().__init__(seed)
        self._a = None
        self._scan = None
        self._t = 0.0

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
            return (0.5 + 0.95 * np.clip(y / 100.0, 0.0, 1.0)).astype(F32)

        def split3(P):
            return tuple(np.ascontiguousarray(P[:, k]) for k in range(3))

        a = {}
        P = city["P"]
        a["X"], a["Y"], a["Z"] = split3(P)
        a["PW"] = (city["PW"] * hgain(P[:, 1])).astype(F32)
        a["PR"] = np.hypot(P[:, 0], P[:, 2]).astype(F32)
        A, B = city["SA"], city["SB"]
        a["AX"], a["AY"], a["AZ"] = split3(A)
        a["BX"], a["BY"], a["BZ"] = split3(B)
        a["SW0"] = (city["SW"] * hgain(A[:, 1])).astype(F32)
        a["SW1"] = (city["SW"] * hgain(B[:, 1])).astype(F32)
        a["SR0"] = np.hypot(A[:, 0], A[:, 2]).astype(F32)
        a["SR1"] = np.hypot(B[:, 0], B[:, 2]).astype(F32)
        a["SL"] = city["SL"]
        # windows: most burn steadily, one in eight switches on and off
        WP = city["WP"]
        a["WX"], a["WY"], a["WZ"] = split3(WP)
        a["WR"] = np.hypot(WP[:, 0], WP[:, 2]).astype(F32)
        nw = WP.shape[0]
        rng = np.random.default_rng(1234)
        a["w_fl"] = np.flatnonzero(rng.random(nw) < 0.125)
        a["w_period"] = rng.uniform(4.0, 13.0, a["w_fl"].size).astype(F32)
        a["w_phase"] = rng.uniform(0.0, 40.0, a["w_fl"].size).astype(F32)
        a["w_v"] = rng.uniform(0.5, 1.0, nw).astype(F32)
        # light packets climbing the corners and spire ribs of tall gothic towers
        pulses = city["pulses"]
        sb = city["SBID"]
        D = B - A
        upright = np.abs(D[:, 1]) > 0.6 * np.linalg.norm(D, axis=1)
        sel, pid = [], []
        for k, row in enumerate(pulses):
            idx = np.flatnonzero((sb == int(row[8])) & upright)
            sel.append(idx)
            pid.append(np.full(idx.size, k))
        sel = np.concatenate(sel) if sel else np.zeros(0, np.int64)
        up = A[sel, 1] <= B[sel, 1]              # order endpoints bottom -> top
        a["pu_a"] = np.where(up[:, None], A[sel], B[sel]).astype(F32)
        a["pu_b"] = np.where(up[:, None], B[sel], A[sel]).astype(F32)
        a["pu_id"] = np.concatenate(pid) if pid else np.zeros(0, np.int64)
        a["pulses"] = pulses
        a["beacons"] = city["beacons"]
        # searchlight cone template (fixed offsets -> a stable, grain-free beam)
        n = 1100
        a["sl_u"] = (rng.random(n) ** 0.75).astype(F32)
        ang = rng.random(n) * TAU
        rad = np.sqrt(rng.random(n))
        a["sl_c"] = (np.cos(ang) * rad).astype(F32)
        a["sl_s"] = (np.sin(ang) * rad).astype(F32)
        a["searchlights"] = city["searchlights"]
        a["cars"] = cars
        return a

    def setup(self, f):
        self._load()

    def reset(self):
        self._load()

    # ------------------------------------------------------------------ camera
    def camera(self, t):
        ph = TAU * (t - 15.0) / LOOP            # 0 at the first swoop
        q = 0.5 + 0.5 * math.cos(2.0 * ph)       # 1 at both swoops (t = 15, 37.5)
        d = q * q * q
        yaw = -0.5 * math.pi + ph - 0.1 * math.sin(2.0 * ph)
        dist = 212.0 - 70.0 * d                  # eye distance to the look-at point
        elev = math.radians(35.0 - 11.0 * d)     # always an aerial oblique
        ty = 50.0 + 8.0 * d
        rh = dist * math.cos(elev)
        eye = np.array([math.sin(yaw) * rh, ty + dist * math.sin(elev), math.cos(yaw) * rh], F32)
        return mx.Camera(eye, np.array([0.0, ty, 0.0], F32), fov=self.FOV)

    # ------------------------------------------------------------------ render
    def render(self, f, t):
        a = self._load()
        cam = self.camera(t)
        w, h, cols, rows, sx, sy = f.w, f.h, f.cols, f.rows, f.sx, f.sy
        fy = cam.focal(h)
        self._cam = (cam.R, float(cam.eye[0]), float(cam.eye[1]), float(cam.eye[2]), fy / f.aspect, fy, w, h)
        self._grid = (cols, sx, sy)
        self._t = t
        bar = f.bar
        self._scan = None
        if bar is not None and bar.active and bar.strength > 0.01:
            self._scan = (float(bar.x), min(float(bar.strength) / self.XEROX["scan_gain"], 1.0))
        near = self.NEAR

        # ---- facade / roof returns -> per-cell depth buffer + stipple density
        px, py, pz = self._xf(a["X"], a["Y"], a["Z"])
        idx = np.flatnonzero((pz > near) & (px >= 0) & (px < w) & (py >= 0) & (py < h))
        px, py, pz = px[idx], py[idx], pz[idx]
        xi = px.astype(np.int64)
        yi = py.astype(np.int64)
        cell = (yi // sy) * cols + xi // sx
        zb = np.full(rows * cols, np.inf, F32)
        np.minimum.at(zb, cell, pz)
        zb = zb.reshape(rows, cols)
        zp = np.pad(zb, 1, mode="edge")
        fill = zb.copy()
        for oy in (0, 1, 2):
            for ox in (0, 1, 2):
                np.minimum(fill, zp[oy:oy + rows, ox:ox + cols], out=fill)
        self._zraw = zb.reshape(-1)          # lights test against the unfilled buffer
        zb = np.where(np.isinf(zb), fill, zb).reshape(-1)
        u = px / w
        wt = a["PW"][idx] * self._mod(pz, a["PR"][idx], u, 1.2) * np.minimum((self.Z_REF / pz) ** 2, 2.5)
        hidden = pz > zb[cell] * 1.01 + 1.2
        wt = np.where(hidden, wt * self._ghost(self.GHOST_FACE, u), wt)

        # ---- structural lines, ghosted behind the depth buffer, small details fade with range
        x0, y0, z0 = self._xf(a["AX"], a["AY"], a["AZ"])
        x1, y1, z1 = self._xf(a["BX"], a["BY"], a["BZ"])
        ok = (z0 > near) & (z1 > near)
        ok &= ~(((x0 < 0) & (x1 < 0)) | ((x0 >= w) & (x1 >= w)) | ((y0 < 0) & (y1 < 0)) | ((y0 >= h) & (y1 >= h)))
        k = np.flatnonzero(ok)
        x0, y0, z0, x1, y1, z1 = x0[k], y0[k], z0[k], x1[k], y1[k], z1[k]
        lod = _smooth(1.0, 3.5, a["SL"][k] * fy / (0.5 * (z0 + z1)))
        v0 = a["SW0"][k] * lod * self._mod(z0, a["SR0"][k], x0 / w, 0.3)
        v1 = a["SW1"][k] * lod * self._mod(z1, a["SR1"][k], x1 / w, 0.3)
        lines = np.zeros((h, w), F32)
        wu_lines(lines, x0, y0, x1, y1, v0, v1, z0, z1, occ=(zb, cols, sx, sy, self.GHOST_LINE, self._scan))
        L = self.LINE_LEVEL * (1.0 - np.exp(-lines * self.LINE_GAIN))

        # ---- stipple (+ searchlight haze), suppressed where a line owns the cell
        if self.FACE_MODE == "cell":
            # bilinear splat at cell resolution: a return drifting across a cell
            # boundary changes the stipple continuously (no popping glyphs)
            gx = px / sx - 0.5
            gy = py / sy - 0.5
            cx0 = np.floor(gx)
            cy0 = np.floor(gy)
            fx_ = gx - cx0
            fy_ = gy - cy0
            cx0 = cx0.astype(np.int64)
            cy0 = cy0.astype(np.int64)
            S = np.zeros(rows * cols, F32)
            for ox, oy, k in ((0, 0, (1 - fx_) * (1 - fy_)), (1, 0, fx_ * (1 - fy_)), (0, 1, (1 - fx_) * fy_),
                              (1, 1, fx_ * fy_)):
                xx = np.clip(cx0 + ox, 0, cols - 1)
                yy = np.clip(cy0 + oy, 0, rows - 1)
                S += np.bincount(yy * cols + xx, weights=wt * k, minlength=rows * cols).astype(F32)
            S += self._beams(a, f, t)
            cap = np.full(cols, self.FACE_CAP, F32)
            if self._scan is not None:
                uc = (np.arange(cols, dtype=F32) + 0.5) / cols
                cap += 0.2 * self._scan[1] * np.exp(-0.5 * ((uc - self._scan[0]) / 0.03) ** 2)
            F = cap[None, :] * (1.0 - np.exp(-S.reshape(rows, cols) * self.FACE_GAIN))
            F *= 1.0 - _smooth(0.08, 0.28, L.reshape(rows, sy, cols, sx).max(axis=(1, 3)))
            face = np.broadcast_to(F[:, None, :, None], (rows, sy, cols, sx)).reshape(h, w)
        else:
            acc = np.bincount(yi * w + xi, weights=wt, minlength=w * h).astype(F32).reshape(h, w)
            face = 1.0 - np.exp(-acc * self.DOT_GAIN)
            Hc = self._beams(a, f, t).reshape(rows, cols)
            face = face + np.broadcast_to((0.2 * (1.0 - np.exp(-Hc)))[:, None, :, None],
                                          (rows, sy, cols, sx)).reshape(h, w)

        # ---- lights in motion
        light = np.zeros((h, w), F32)
        self._windows(a, light, t)
        self._traffic(a, light, t)
        self._pulses(a, light, t)
        self._beacons(a, light, t)
        self._aircraft(light, t)
        f.lum[:] = L + face + light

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

    def _ghost(self, ghost, u):
        """Light kept by hidden returns; the LiDAR sheet sees through everything."""
        if self._scan is None:
            return ghost
        bx, s = self._scan
        return ghost + (0.5 - ghost) * s * np.exp(-0.5 * ((u - bx) / 0.03) ** 2)

    def _mod(self, z, r, u, flare=1.0):
        """Per-element light: depth fog, near fade, the opening survey, the
        survey pings from the cathedral, and the LiDAR sheet of the scan bar."""
        t = self._t
        m = np.exp(-np.maximum(z - self.FOG_Z0, 0.0) / self.FOG_ZF) * _smooth(8.0, 30.0, z)
        if t < 6.0:
            rr = 180.0 * mx.ease_out_cubic(min(t / 5.0, 1.0))
            m = m * np.clip((rr - r) / 14.0, 0.0, 1.0) + 2.2 * (1.0 - t / 6.0) * np.exp(-((r - rr) / 4.0) ** 2) * m
        tp = (t - 7.5) % 15.0
        if t > 7.5 and tp < 4.0:
            rr = 215.0 * tp / 4.0
            m = m * (1.0 + 1.5 * (1.0 - tp / 4.0) * np.exp(-((r - rr) / 5.0) ** 2))
        if self._scan is not None:
            bx, s = self._scan
            d = u - bx
            core = np.exp(-0.5 * (d / 0.02) ** 2)
            wake = np.where(d < 0, np.exp(d / 0.1), 0.0)
            m = m * (1.0 + s * (flare * core + 0.6 * wake - 0.3 * (d > 0)))
        return m.astype(F32)

    def _visible(self, x, y, z):
        _, _, _, _, _, _, w, h = self._cam
        return (z > self.NEAR) & (x >= 0) & (x < w) & (y >= 0) & (y < h)

    def _hidden(self, x, y, z):
        cols, sx, sy = self._grid
        cell = (y.astype(np.int64) // sy) * cols + x.astype(np.int64) // sx
        return z > self._zraw[cell] * 1.01 + 1.2

    def _splat(self, light, x, y, v, cross=0.0):
        h, w = light.shape
        xi = x.astype(np.int64)
        yi = y.astype(np.int64)
        flat = light.reshape(-1)
        flat += np.bincount(yi * w + xi, weights=v, minlength=flat.size).astype(F32)
        if cross > 0:
            for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                xx, yy = xi + ox, yi + oy
                m = (xx >= 0) & (xx < w) & (yy >= 0) & (yy < h)
                flat += np.bincount(yy[m] * w + xx[m], weights=v[m] * cross, minlength=flat.size).astype(F32)

    # ------------------------------------------------------------------ lights
    def _windows(self, a, light, t):
        x, y, z = self._xf(a["WX"], a["WY"], a["WZ"])
        v = a["w_v"].copy()
        fl = a["w_fl"]
        if fl.size:
            slot = np.floor((t + a["w_phase"]) / a["w_period"]).astype(np.int64)
            on = (hash2(fl, slot, 23) & np.uint32(0xFFFF)) < np.uint32(int(0.62 * 65536))
            v[fl] *= on
        k = np.flatnonzero(self._visible(x, y, z) & (v > 0))
        x, y, z = x[k], y[k], z[k]
        val = v[k] * 0.85 * self._mod(z, a["WR"][k], x / light.shape[1])
        val = np.where(self._hidden(x, y, z), val * self._ghost(0.08, x / light.shape[1]), val)
        self._splat(light, x, y, val)

    def _traffic(self, a, light, t):
        c = a["cars"]
        L = c["L"]
        s = np.mod(c["s0"] + c["v"] * t, L)
        trail = np.minimum(c["v"] * 1.1, s)
        hx = c["ox"] + c["dx"] * s
        hz = c["oz"] + c["dz"] * s
        tx = hx - c["dx"] * trail
        tz = hz - c["dz"] * trail
        px0, px1, pz0, pz1 = (float(v) for v in c["plaza"])
        inside = (hx > px0 - 1) & (hx < px1 + 1) & (hz > pz0 - 1) & (hz < pz1 + 1)
        alpha = np.clip(np.minimum(s, L - s) / 14.0, 0.0, 1.0) * (~inside) * c["bright"]
        n = hx.size
        yy = np.full(n, 0.5, F32)
        x0, y0, z0 = self._xf(hx.astype(F32), yy, hz.astype(F32))
        x1, y1, z1 = self._xf(tx.astype(F32), yy, tz.astype(F32))
        k = np.flatnonzero(self._visible(x0, y0, z0) & (z1 > self.NEAR) & (alpha > 0.02))
        if not k.size:
            return
        x0, y0, z0, x1, y1, z1 = x0[k], y0[k], z0[k], x1[k], y1[k], z1[k]
        u = x0 / light.shape[1]
        v = alpha[k].astype(F32) * self._mod(z0, np.hypot(hx[k], hz[k]).astype(F32), u)
        v = np.where(self._hidden(x0, y0, z0), v * self._ghost(0.2, u), v).astype(F32)
        wu_lines(light, x0, y0, x1, y1, v * 1.3, v * 0.08)
        self._splat(light, x0, y0, v * 0.8)

    def _pulses(self, a, light, t):
        P = a["pulses"]
        if not P.shape[0] or not a["pu_id"].size:
            return
        span = P[:, 5] + 26.0
        yp = np.mod(t * P[:, 7] + P[:, 6] * 7.0, span) - 6.0
        pid = a["pu_id"]
        A, B = a["pu_a"], a["pu_b"]
        y = yp[pid]
        lo = np.maximum(A[:, 1], y - 1.8)
        hi = np.minimum(B[:, 1], y + 1.8)
        k = np.flatnonzero(hi > lo)
        if not k.size:
            return
        dy = np.maximum(B[k, 1] - A[k, 1], 1e-3)
        p0 = A[k] + (B[k] - A[k]) * ((lo[k] - A[k, 1]) / dy)[:, None]
        p1 = A[k] + (B[k] - A[k]) * ((hi[k] - A[k, 1]) / dy)[:, None]
        x0, y0, z0 = self._xf(p0[:, 0], p0[:, 1], p0[:, 2])
        x1, y1, z1 = self._xf(p1[:, 0], p1[:, 1], p1[:, 2])
        ok = self._visible(x0, y0, z0) & self._visible(x1, y1, z1)
        if not np.any(ok):
            return
        x0, y0, z0, x1, y1, z1 = x0[ok], y0[ok], z0[ok], x1[ok], y1[ok], z1[ok]
        u = x0 / light.shape[1]
        v = 0.9 * self._mod(z0, np.hypot(p0[ok, 0], p0[ok, 2]), u)
        v = np.where(self._hidden(x0, y0, z0), v * self._ghost(0.15, u), v).astype(F32)
        wu_lines(light, x0, y0, x1, y1, v, v)

    def _beacons(self, a, light, t):
        b = a["beacons"]
        if not b.shape[0]:
            return
        x, y, z = self._xf(b[:, 0], b[:, 1], b[:, 2])
        ph = np.mod(t / b[:, 3] + b[:, 4], 1.0)
        flash = np.where(ph < 0.1, 1.0, 0.0) + 0.55 * np.exp(-ph * 14.0) + 0.16
        k = np.flatnonzero(self._visible(x, y, z))
        if not k.size:
            return
        x, y, z = x[k], y[k], z[k]
        v = (flash[k] * b[k, 5] * self._mod(z, np.hypot(b[k, 0], b[k, 2]), x / light.shape[1])).astype(F32)
        v = np.where(self._hidden(x, y, z), v * 0.4, v).astype(F32)
        self._splat(light, x, y, v * 1.2, cross=0.45)

    def _aircraft(self, light, t):
        u = (t % LOOP) / LOOP
        P = np.array([[-300.0 + 600.0 * u, 165.0 + 10.0 * math.sin(u * 3.0), -140.0 + 210.0 * u]], F32)
        x, y, z = self._xf(P[:, 0], P[:, 1], P[:, 2])
        if not self._visible(x, y, z)[0]:
            return
        ph = (t / 1.3) % 1.0
        strobe = 1.4 if (ph < 0.05 or 0.12 < ph < 0.17) else 0.0
        fog = float(np.exp(-max(float(z[0]) - 200.0, 0.0) / 250.0))
        self._splat(light, x, y, np.array([(0.35 + strobe) * fog], F32), cross=0.35 if strobe else 0.0)
        # the wingtip lights trail a faint pair of dots
        self._splat(light, x - 1.5, y + 0.5, np.array([0.2 * fog], F32))

    def _beams(self, a, f, t):
        """Two searchlights raking the sky from the cathedral's west towers,
        as a per-cell haze (they render as dotted shafts of hatching)."""
        rows, cols = f.rows, f.cols
        out = np.zeros(rows * cols, F32)
        src = a["searchlights"]
        if not src.shape[0]:
            return out
        w, h = f.w, f.h
        uu, cc, ss = a["sl_u"], a["sl_c"], a["sl_s"]
        length = 300.0
        for k, row in enumerate(src):
            p0 = row[:3]
            az = (0.35 if k == 0 else -0.35) + math.pi + 0.75 * math.sin(TAU * t / (LOOP / 2.0) + 2.1 * k)
            el = math.radians(60.0 + 13.0 * math.sin(TAU * t / (LOOP / 3.0) + 1.3 * k))
            d = np.array([math.cos(el) * math.cos(az), math.sin(el), math.cos(el) * math.sin(az)], F32)
            e1 = np.cross(d, np.array([0.0, 1.0, 0.0], F32))
            e1 /= max(float(np.linalg.norm(e1)), 1e-6)
            e2 = np.cross(d, e1)
            along = uu * length
            r = along * 0.045
            P = p0[None, :] + along[:, None] * d + (r * cc)[:, None] * e1 + (r * ss)[:, None] * e2
            x, y, z = self._xf(P[:, 0], P[:, 1], P[:, 2])
            m = self._visible(x, y, z)
            if not np.any(m):
                continue
            wt = (1.0 - uu[m]) ** 1.6 * 0.5 * np.minimum((self.Z_REF / z[m]) ** 2, 2.5) * self._intro()
            cell = (y[m].astype(np.int64) // f.sy) * cols + x[m].astype(np.int64) // f.sx
            out += np.bincount(cell, weights=wt, minlength=rows * cols).astype(F32)
        return out

    def _intro(self):
        return float(np.clip((self._t - 2.0) / 3.0, 0.0, 1.0))
