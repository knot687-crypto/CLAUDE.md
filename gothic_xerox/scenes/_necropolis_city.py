"""Procedural gothic city, sampled as a LiDAR-style point cloud (for Plate V).

World units: y is up, the city is centred on the origin, one block pitch is
17 units (12-unit blocks, 5-unit streets).  Everything is generated once per
seed and cached by the plate.

Point attributes
    P      (N, 3) float32  positions
    W      (N,)   float32  base brightness weight
    K      (N,)   uint8    kind (FACADE, EDGE, ROOF, GROUND, WINDOW, SPIRE, TRACERY)
    WIN    (N,)   int32    lit-window id (-1 if not a window point)
    BID    (N,)   int32    building id (-1 for ground)

Building table (per building id): centre x/z, roof height, top (incl. spire),
pulse flag (tall gothic towers carry rising light pulses), phase.
"""
from __future__ import annotations

import math

import numpy as np

F32 = np.float32

FACADE, EDGE, ROOF, GROUND, WINDOW, SPIRE, TRACERY = range(7)

NB = 12             # blocks per side
BLOCK = 12.0
STREET = 5.0
PITCH = BLOCK + STREET
HALF = NB * PITCH / 2.0          # 102
PLAZA_X = (4, 7)                 # inclusive block range of the cathedral plaza
PLAZA_Z = (5, 6)


# sampling densities (points per unit / unit^2) -- tuned for the ASCII look
D_FACE = 0.26
D_EDGE = 1.7
D_SPIRE = 2.4
D_TRACERY = 3.2


def block_bounds(i, j):
    x0 = -HALF + STREET / 2 + i * PITCH
    z0 = -HALF + STREET / 2 + j * PITCH
    return x0, x0 + BLOCK, z0, z0 + BLOCK


def street_coords():
    """Centre lines of the streets (same values for x and z)."""
    return np.array([-HALF + k * PITCH for k in range(NB + 1)], dtype=F32)


class CityBuilder:
    def __init__(self, seed=7):
        self.rng = np.random.default_rng(seed * 7717 + 31)
        self.P, self.W, self.K, self.WIN, self.BID = [], [], [], [], []
        self.n_win = 0
        self.buildings = []   # dicts
        self.beacons = []     # (x, y, z, period, phase, size)
        self.searchlights = []

    # ------------------------------------------------------------- raw adds
    def add(self, pts, w, kind, bid=-1, win=None):
        pts = np.asarray(pts, dtype=F32).reshape(-1, 3)
        if pts.shape[0] == 0:
            return
        n = pts.shape[0]
        self.P.append(pts)
        self.W.append(np.broadcast_to(np.asarray(w, dtype=F32), (n,)).copy())
        self.K.append(np.full(n, kind, dtype=np.uint8))
        self.BID.append(np.full(n, bid, dtype=np.int32))
        self.WIN.append(np.full(n, -1, dtype=np.int32) if win is None else np.asarray(win, dtype=np.int32))

    # --------------------------------------------------------- primitives
    def seg(self, a, b, density, w, kind, bid=-1, jitter=0.05):
        a = np.asarray(a, dtype=F32)
        b = np.asarray(b, dtype=F32)
        L = float(np.linalg.norm(b - a))
        n = max(int(L * density), 2)
        t = ((np.arange(n) + self.rng.random(n)) / n).astype(F32)
        p = a + (b - a) * t[:, None] + self.rng.normal(0.0, jitter, (n, 3)).astype(F32)
        self.add(p, w, kind, bid)

    def polyline(self, pts, density, w, kind, bid=-1, jitter=0.05, closed=False):
        pts = [np.asarray(p, dtype=F32) for p in pts]
        if closed:
            pts = pts + [pts[0]]
        for a, b in zip(pts[:-1], pts[1:]):
            self.seg(a, b, density, w, kind, bid, jitter)

    def tri(self, a, b, c, density, w, kind, bid=-1):
        a, b, c = (np.asarray(v, dtype=F32) for v in (a, b, c))
        area = 0.5 * float(np.linalg.norm(np.cross(b - a, c - a)))
        n = int(area * density)
        if n <= 0:
            return
        r1 = np.sqrt(self.rng.random(n)).astype(F32)
        r2 = self.rng.random(n).astype(F32)
        p = (1 - r1)[:, None] * a + (r1 * (1 - r2))[:, None] * b + (r1 * r2)[:, None] * c
        self.add(p, w, kind, bid)

    def face(self, o, udir, W, y0, H, density, w, bid, floor_h=3.2, bay=2.6, windows=0.0,
             win_w=1.0, structure=(0.64, 0.21, 0.15), lit_bias=1.0):
        """Vertical facade: origin ``o`` (x, z at u=0), horizontal unit ``udir``."""
        if W <= 0.2 or H <= 0.2:
            return
        rng = self.rng
        o = np.array([o[0], 0.0, o[1]], dtype=F32)
        ud = np.array([udir[0], 0.0, udir[1]], dtype=F32)
        nrm = np.array([udir[1], 0.0, -udir[0]], dtype=F32)
        n = int(W * H * density)
        if n > 0:
            kinds = rng.choice(3, size=n, p=structure)
            u = rng.random(n).astype(F32) * W
            v = rng.random(n).astype(F32) * H
            nfl = max(int(H / floor_h), 1)
            nbay = max(int(W / bay), 1)
            fl = (rng.integers(1, nfl + 1, n) * (H / (nfl + 0.001))).astype(F32)
            by = (rng.integers(1, nbay + 1, n) * (W / (nbay + 0.001))).astype(F32)
            v = np.where(kinds == 1, np.minimum(fl, H - 0.05) + rng.normal(0, 0.06, n).astype(F32), v)
            u = np.where(kinds == 2, np.minimum(by, W - 0.05) + rng.normal(0, 0.06, n).astype(F32), u)
            jit = rng.normal(0.0, 0.07, n).astype(F32)
            p = o + u[:, None] * ud + (y0 + v)[:, None] * np.array([0, 1, 0], F32) + jit[:, None] * nrm
            self.add(p, w, FACADE, bid)
        if windows > 0:
            nfl = int(H / floor_h)
            nbay = int(W / bay)
            if nfl >= 1 and nbay >= 1:
                fy, bx = np.meshgrid(np.arange(nfl), np.arange(nbay), indexing="ij")
                lit = rng.random(fy.shape) < windows * lit_bias
                fy = fy[lit]
                bx = bx[lit]
                m = fy.size
                if m:
                    ids = self.n_win + np.arange(m)
                    self.n_win += m
                    cu = (bx + 0.5) * (W / nbay)
                    cv = (fy + 0.45) * (H / nfl)
                    # 2x2 points inside each lit window
                    du = np.array([-0.3, 0.3, -0.3, 0.3], F32) * win_w
                    dv = np.array([-0.45, -0.45, 0.45, 0.45], F32) * win_w
                    uu = (cu[:, None] + du[None, :]).reshape(-1)
                    vv = (cv[:, None] + dv[None, :]).reshape(-1)
                    p = o + uu[:, None].astype(F32) * ud + (y0 + vv)[:, None].astype(F32) * np.array([0, 1, 0], F32)
                    p = p + nrm * 0.05
                    self.add(p, 1.0, WINDOW, bid, win=np.repeat(ids, 4))

    def box(self, x0, x1, z0, z1, y0, y1, bid, dens=D_FACE, edge=D_EDGE, w_face=0.11, w_edge=0.42,
            windows=0.10, roof=True, top_edge=True, lit_bias=1.0, bottom=True):
        H = y1 - y0
        # faces (counter-clockwise, outward normals)
        self.face((x0, z0), (1, 0), x1 - x0, y0, H, dens, w_face, bid, windows=windows, lit_bias=lit_bias)
        self.face((x1, z0), (0, 1), z1 - z0, y0, H, dens, w_face, bid, windows=windows, lit_bias=lit_bias)
        self.face((x1, z1), (-1, 0), x1 - x0, y0, H, dens, w_face, bid, windows=windows, lit_bias=lit_bias)
        self.face((x0, z1), (0, -1), z1 - z0, y0, H, dens, w_face, bid, windows=windows, lit_bias=lit_bias)
        for (x, z) in ((x0, z0), (x1, z0), (x1, z1), (x0, z1)):
            self.seg((x, y0, z), (x, y1, z), edge, w_edge, EDGE, bid, jitter=0.04)
        if top_edge:
            self.polyline([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], edge, w_edge * 0.9, EDGE,
                          bid, jitter=0.04, closed=True)
        if bottom and y0 <= 0.01:
            self.polyline([(x0, 0, z0), (x1, 0, z0), (x1, 0, z1), (x0, 0, z1)], edge * 0.5, w_edge * 0.5, EDGE,
                          bid, jitter=0.04, closed=True)
        if roof:
            n = int((x1 - x0) * (z1 - z0) * dens * 0.45)
            if n > 0:
                p = np.stack([self.rng.uniform(x0, x1, n), np.full(n, y1) + self.rng.normal(0, 0.05, n),
                              self.rng.uniform(z0, z1, n)], 1)
                self.add(p, w_face * 0.8, ROOF, bid)

    def pyramid(self, cx, cz, hx, hz, y0, apex, bid, edge=D_SPIRE, w=0.5, faces=0.18, crockets=False):
        top = (cx, apex, cz)
        corners = [(cx - hx, y0, cz - hz), (cx + hx, y0, cz - hz), (cx + hx, y0, cz + hz), (cx - hx, y0, cz + hz)]
        for c in corners:
            self.seg(c, top, edge, w, SPIRE, bid, jitter=0.03)
        for a, b in zip(corners, corners[1:] + corners[:1]):
            self.tri(a, b, top, faces, w * 0.25, SPIRE, bid)
        if crockets:
            for c in corners:
                for k in range(1, 6):
                    tt = k / 6.5
                    p = np.array(c, F32) + (np.array(top, F32) - np.array(c, F32)) * tt
                    self.add(p + self.rng.normal(0, 0.25, (3, 3)), w * 0.9, SPIRE, bid)

    def octa_spire(self, cx, cz, r, y0, apex, bid, edge=D_SPIRE, w=0.55, faces=0.15, bands=3):
        top = (cx, apex, cz)
        ring = [(cx + r * math.cos(a), y0, cz + r * math.sin(a)) for a in np.linspace(0, math.tau, 8, endpoint=False)]
        for c in ring:
            self.seg(c, top, edge, w, SPIRE, bid, jitter=0.03)
        for a, b in zip(ring, ring[1:] + ring[:1]):
            self.tri(a, b, top, faces, w * 0.22, SPIRE, bid)
        self.polyline(ring, edge, w * 0.8, SPIRE, bid, closed=True)
        # decorative bands around the spire
        for k in range(1, bands + 1):
            tt = k / (bands + 1.0)
            rr = r * (1 - tt)
            yy = y0 + (apex - y0) * tt
            pts = [(cx + rr * math.cos(a), yy, cz + rr * math.sin(a)) for a in np.linspace(0, math.tau, 8,
                                                                                            endpoint=False)]
            self.polyline(pts, edge * 0.8, w * 0.6, SPIRE, bid, closed=True)
        # finial cross
        self.seg((cx, apex, cz), (cx, apex + 3.0, cz), 5.0, w, SPIRE, bid, jitter=0.02)

    def pinnacle(self, x, z, y0, h, bid, w=0.5):
        self.seg((x, y0, z), (x, y0 + h, z), D_SPIRE * 1.3, w, SPIRE, bid, jitter=0.03)
        s = h * 0.18
        top = (x, y0 + h, z)
        base_y = y0 + h * 0.55
        for (dx, dz) in ((-s, -s), (s, -s), (s, s), (-s, s)):
            self.seg((x + dx, base_y, z + dz), top, D_SPIRE, w * 0.8, SPIRE, bid, jitter=0.02)

    def gable(self, x0, x1, z0, z1, y0, rise, bid, along_x=True, w=0.34, dens=0.2, edge=D_EDGE):
        if along_x:
            zc = 0.5 * (z0 + z1)
            r0 = (x0, y0 + rise, zc)
            r1 = (x1, y0 + rise, zc)
            self.seg(r0, r1, edge, w, EDGE, bid)
            for x in (x0, x1):
                self.seg((x, y0, z0), (x, y0 + rise, zc), edge, w, EDGE, bid)
                self.seg((x, y0, z1), (x, y0 + rise, zc), edge, w, EDGE, bid)
                self.tri((x, y0, z0), (x, y0, z1), (x, y0 + rise, zc), dens, w * 0.25, ROOF, bid)
            self.tri((x0, y0, z0), (x1, y0, z0), r1, dens, w * 0.25, ROOF, bid)
            self.tri((x0, y0, z0), r1, r0, dens, w * 0.25, ROOF, bid)
            self.tri((x0, y0, z1), (x1, y0, z1), r1, dens, w * 0.25, ROOF, bid)
            self.tri((x0, y0, z1), r1, r0, dens, w * 0.25, ROOF, bid)
        else:
            xc = 0.5 * (x0 + x1)
            r0 = (xc, y0 + rise, z0)
            r1 = (xc, y0 + rise, z1)
            self.seg(r0, r1, edge, w, EDGE, bid)
            for z in (z0, z1):
                self.seg((x0, y0, z), (xc, y0 + rise, z), edge, w, EDGE, bid)
                self.seg((x1, y0, z), (xc, y0 + rise, z), edge, w, EDGE, bid)
                self.tri((x0, y0, z), (x1, y0, z), (xc, y0 + rise, z), dens, w * 0.25, ROOF, bid)
            self.tri((x0, y0, z0), (x0, y0, z1), r1, dens, w * 0.25, ROOF, bid)
            self.tri((x0, y0, z0), r1, r0, dens, w * 0.25, ROOF, bid)
            self.tri((x1, y0, z0), (x1, y0, z1), r1, dens, w * 0.25, ROOF, bid)
            self.tri((x1, y0, z0), r1, r0, dens, w * 0.25, ROOF, bid)

    def lancets(self, o, udir, W, y_sill, height, k, bid, w=0.5, dens=D_TRACERY):
        """Outlines of k equilateral pointed-arch windows across a facade."""
        o = np.array([o[0], 0.0, o[1]], F32)
        ud = np.array([udir[0], 0.0, udir[1]], F32)
        nrm = np.array([udir[1], 0.0, -udir[0]], F32) * 0.08
        span = W / k * 0.56
        rise = span * 0.866
        ys = y_sill + max(height - rise, 0.5)
        for i in range(k):
            uc = (i + 0.5) * W / k
            pts = []
            # left jamb up, arcs over the top, right jamb down
            pts.append((uc - span / 2, y_sill))
            pts.append((uc - span / 2, ys))
            for th in np.linspace(math.pi, 2 * math.pi / 3, 6)[1:]:
                pts.append((uc + span / 2 + span * math.cos(th), ys + span * math.sin(th)))
            for th in np.linspace(math.pi / 3, 0, 6)[1:]:
                pts.append((uc - span / 2 + span * math.cos(th), ys + span * math.sin(th)))
            pts.append((uc + span / 2, y_sill))
            world = [o + u * ud + np.array([0, v, 0], F32) + nrm for (u, v) in pts]
            self.polyline(world, dens, w, TRACERY, bid, jitter=0.03)

    def circle_v(self, c, normal_axis, r, density, w, kind, bid, spokes=0):
        """Circle in a vertical plane (normal along x if normal_axis == 'x')."""
        n = max(int(math.tau * r * density), 8)
        a = np.linspace(0, math.tau, n, endpoint=False)
        if normal_axis == "x":
            p = np.stack([np.full(n, c[0]), c[1] + r * np.sin(a), c[2] + r * np.cos(a)], 1)
        else:
            p = np.stack([c[0] + r * np.cos(a), c[1] + r * np.sin(a), np.full(n, c[2])], 1)
        self.add(p + self.rng.normal(0, 0.03, p.shape), w, kind, bid)
        for k in range(spokes):
            th = math.tau * k / spokes
            if normal_axis == "x":
                e = (c[0], c[1] + r * math.sin(th), c[2] + r * math.cos(th))
            else:
                e = (c[0] + r * math.cos(th), c[1] + r * math.sin(th), c[2])
            self.seg(c, e, density, w * 0.8, kind, bid, jitter=0.02)

    # ------------------------------------------------------------ buildings
    def new_building(self, cx, cz, roof_y, top_y, pulse=False, beacon=None):
        bid = len(self.buildings)
        self.buildings.append(dict(cx=cx, cz=cz, roof=roof_y, top=top_y, pulse=pulse,
                                   phase=float(self.rng.random() * 20.0),
                                   speed=float(10.0 + self.rng.random() * 14.0)))
        if beacon is not None:
            self.beacons.append((beacon[0], beacon[1], beacon[2], 1.2 + self.rng.random() * 0.9,
                                 self.rng.random(), 1.0))
        return bid

    def house(self, x0, x1, z0, z1, h):
        along_x = (x1 - x0) >= (z1 - z0)
        bid = self.new_building(0.5 * (x0 + x1), 0.5 * (z0 + z1), h, h)
        self.box(x0, x1, z0, z1, 0.0, h, bid, dens=0.5, windows=0.08, roof=False, top_edge=True)
        short = (z1 - z0) if along_x else (x1 - x0)
        self.gable(x0, x1, z0, z1, h, short * (0.55 + self.rng.random() * 0.35), bid, along_x=along_x)
        if self.rng.random() < 0.3:  # chimney
            cx = self.rng.uniform(x0 + 1, x1 - 1)
            cz = self.rng.uniform(z0 + 1, z1 - 1)
            self.seg((cx, h, cz), (cx, h + short * 0.8, cz), 4.0, 0.3, EDGE, bid)

    def block_building(self, x0, x1, z0, z1, h):
        bid = self.new_building(0.5 * (x0 + x1), 0.5 * (z0 + z1), h, h)
        self.box(x0, x1, z0, z1, 0.0, h, bid, windows=0.11)
        r = self.rng.random()
        if r < 0.35:  # setback penthouse
            m = 0.18 * min(x1 - x0, z1 - z0)
            h2 = h + 3 + self.rng.random() * 6
            self.box(x0 + m, x1 - m, z0 + m, z1 - m, h, h2, bid, windows=0.08)
            self.buildings[bid]["top"] = h2
        elif r < 0.55:  # water tower / cupola
            cx, cz = self.rng.uniform(x0 + 1.5, x1 - 1.5), self.rng.uniform(z0 + 1.5, z1 - 1.5)
            self.pyramid(cx, cz, 1.0, 1.0, h + 2.5, h + 5.0, bid, w=0.3, faces=0.0)
            for (dx, dz) in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                self.seg((cx + dx, h, cz + dz), (cx + dx, h + 2.5, cz + dz), 3.0, 0.25, EDGE, bid)

    def tower(self, x0, x1, z0, z1, h, gothic, spire_factor=0.0):
        """Setback tower; gothic towers get pinnacles, lancets and a spire."""
        cx, cz = 0.5 * (x0 + x1), 0.5 * (z0 + z1)
        tiers = 2 if h < 42 else (3 if h < 64 else 4)
        fr = np.sort(self.rng.uniform(0.45, 0.8, tiers - 1))[::-1]
        bounds = [0.0] + list(h * fr[::-1]) + [h]
        bounds = sorted(bounds)
        hx, hz = 0.5 * (x1 - x0), 0.5 * (z1 - z0)
        shrink = 1.0
        bid = self.new_building(cx, cz, h, h, pulse=gothic and h > 44)
        top_y = h
        for k in range(tiers):
            y0, y1 = bounds[k], bounds[k + 1]
            sx, sz = hx * shrink, hz * shrink
            self.box(cx - sx, cx + sx, cz - sz, cz + sz, y0, y1, bid, windows=0.12 if k < tiers - 1 else 0.07,
                     roof=(k == tiers - 1), lit_bias=1.2)
            if gothic and k > 0:
                # pinnacles on the corners of the lower tier's roof
                px, pz = hx * prev, hz * prev
                for (dx, dz) in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    self.pinnacle(cx + dx * (px - 0.6), cz + dz * (pz - 0.6), y0, 3.0 + 0.09 * h, bid)
            prev = shrink
            shrink *= self.rng.uniform(0.68, 0.84)
        sx, sz = hx * prev, hz * prev
        if gothic:
            yl = bounds[-2]
            ht = bounds[-1] - yl
            k = max(int((2 * sx) / 3.2), 1)
            for (o, ud, wd) in (((cx - sx, cz - sz), (1, 0), 2 * sx), ((cx + sx, cz - sz), (0, 1), 2 * sz),
                                ((cx + sx, cz + sz), (-1, 0), 2 * sx), ((cx - sx, cz + sz), (0, -1), 2 * sz)):
                self.lancets(o, ud, wd, yl + ht * 0.25, ht * 0.62, max(int(wd / 3.2), 1), bid)
            for (dx, dz) in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                self.pinnacle(cx + dx * (sx - 0.4), cz + dz * (sz - 0.4), h, 4.0 + 0.08 * h, bid)
            if spire_factor > 0:
                apex = h + h * spire_factor
                if self.rng.random() < 0.5:
                    self.octa_spire(cx, cz, min(sx, sz) * 0.8, h, apex, bid, bands=2)
                else:
                    self.pyramid(cx, cz, sx * 0.8, sz * 0.8, h, apex, bid, crockets=True)
                top_y = apex + 3
                self.beacons.append((cx, apex + 3.2, cz, 1.0 + self.rng.random() * 1.2, self.rng.random(), 1.4))
        else:
            if self.rng.random() < 0.5:  # antenna mast
                ah = h + 6 + self.rng.random() * 14
                self.seg((cx, h, cz), (cx, ah, cz), 5.0, 0.45, SPIRE, bid, jitter=0.02)
                top_y = ah
                if h > 40:
                    self.beacons.append((cx, ah, cz, 1.3 + self.rng.random(), self.rng.random(), 1.0))
        self.buildings[bid]["top"] = top_y

    def cathedral(self):
        """Cruciform cathedral on the central plaza (nave along x, west front at -x)."""
        bid = self.new_building(0.0, 0.0, 26.0, 108.0, pulse=True)
        b = self
        wall, ridge = 26.0, 37.0
        # nave
        b.box(-21, 24, -6, 6, 0, wall, bid, dens=0.5, windows=0.0, roof=False)
        b.gable(-21, 24, -6, 6, wall, ridge - wall, bid, along_x=True, w=0.42)
        # aisles with lean-to roofs
        for (z0, z1, zo) in ((-11, -6, -11), (6, 11, 11)):
            b.box(-21, 6, z0, z1, 0, 14, bid, dens=0.45, windows=0.0, roof=False)
            b.box(16, 24, z0, z1, 0, 14, bid, dens=0.45, windows=0.0, roof=False)
            b.seg((-21, 14, zo), (-21, 19, -6 if zo < 0 else 6), 3.4, 0.4, EDGE, bid)
            b.seg((24, 14, zo), (24, 19, -6 if zo < 0 else 6), 3.4, 0.4, EDGE, bid)
        # transept
        b.box(6, 16, -15, 15, 0, wall, bid, dens=0.5, windows=0.0, roof=False)
        b.gable(6, 16, -15, 15, wall, ridge - wall, bid, along_x=False, w=0.42)
        # rose windows on the transept ends
        for zz in (-15.1, 15.1):
            b.circle_v((11.0, 19.0, zz), "z", 3.6, 6.0, 0.6, TRACERY, bid, spokes=12)
        # apse: half-octagon
        ang = np.linspace(-math.pi / 2, math.pi / 2, 6)
        pts = [(24 + 6 * math.cos(a), 0.0, 6 * math.sin(a)) for a in ang]
        for (x, _, z) in pts:
            b.seg((x, 0, z), (x, wall, z), 3.4, 0.45, EDGE, bid)
            b.seg((x, wall, z), (24, ridge, 0), 3.4, 0.4, EDGE, bid)
        b.polyline([(x, wall, z) for (x, _, z) in pts], 3.4, 0.4, EDGE, bid)
        for (p0, p1) in zip(pts[:-1], pts[1:]):
            b.face((p0[0], p0[2]), ((p1[0] - p0[0]) / 6.2, (p1[2] - p0[2]) / 6.2),
                   math.hypot(p1[0] - p0[0], p1[2] - p0[2]), 0, wall, 0.45, 0.1, bid)
        # lancets along the clerestory and aisles
        for side_z, ud in ((-6, (1, 0)), (6, (-1, 0))):
            o = (-21, side_z) if ud[0] > 0 else (6, side_z)
            b.lancets(o, ud, 27, 16.5, 8.0, 6, bid, w=0.55)
        # flying buttresses: piers with pinnacles and arcs to the clerestory
        for x in (-16.5, -11.0, -5.5, 0.5, 20.0):
            for sgn in (-1, 1):
                zo, zi = sgn * 13.5, sgn * 6.2
                b.seg((x, 0, zo), (x, 19, zo), 3.4, 0.45, EDGE, bid)
                b.pinnacle(x, zo, 19, 6.0, bid, w=0.5)
                arc = [(x, 19 + 6.5 * math.sin(th), zo + (zi - zo) * (1 - math.cos(th)))
                       for th in np.linspace(0, math.pi / 2, 9)]
                b.polyline(arc, 5.0, 0.55, TRACERY, bid)
                b.seg((x, 21.0, zo), (x, 26.0, zi), 4.0, 0.4, TRACERY, bid)
        # crossing fleche
        b.octa_spire(11, 0, 2.6, ridge - 2, 84.0, bid, bands=3)
        b.beacons.append((11.0, 87.5, 0.0, 1.7, 0.3, 1.3))
        # west towers with spires
        for (z0, z1) in ((-14.5, -5.5), (5.5, 14.5)):
            cz = 0.5 * (z0 + z1)
            b.box(-31, -21, z0, z1, 0, 34, bid, dens=0.55, windows=0.0, roof=False)
            b.box(-30.2, -21.8, z0 + 0.8, z1 - 0.8, 34, 58, bid, dens=0.55, windows=0.0, roof=False)
            b.lancets((-31, z1), (0, -1), z1 - z0, 6.0, 20.0, 2, bid, w=0.55)
            b.lancets((-30.2, z1 - 0.8), (0, -1), z1 - z0 - 1.6, 38.0, 16.0, 2, bid, w=0.55)
            for (dx, dz) in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                b.pinnacle(-26 + dx * 4.6, cz + dz * 3.9, 58, 9.0, bid, w=0.55)
                b.pinnacle(-26 + dx * 5.0, cz + dz * 4.5, 34, 6.0, bid, w=0.5)
            b.octa_spire(-26, cz, 4.2, 58, 106.0, bid, bands=4)
            b.beacons.append((-26.0, 109.5, cz, 1.5, 0.0 if cz < 0 else 0.5, 1.6))
            b.searchlights.append((-26.0, 60.0, cz))
        # west front: portal arches + great rose between the towers
        b.lancets((-21, 5.5), (0, -1), 11, 1.0, 13.0, 3, bid, w=0.6)
        b.circle_v((-21.1, 21.0, 0.0), "x", 4.6, 6.0, 0.7, TRACERY, bid, spokes=16)
        b.circle_v((-21.1, 21.0, 0.0), "x", 2.0, 6.0, 0.6, TRACERY, bid)
        return bid

    # -------------------------------------------------------------- ground
    def ground(self):
        rng = self.rng
        s = street_coords()
        for k, c in enumerate(s):
            major = (k % 3 == 0)
            for along_x in (True, False):
                # dashed centre line
                n = int(2 * HALF * 1.3)
                tt = rng.uniform(-HALF, HALF, n)
                keep = (np.floor(tt / 2.2) % 2) == 0
                tt = tt[keep]
                m = tt.size
                if along_x:
                    p = np.stack([tt, np.zeros(m), np.full(m, c)], 1)
                else:
                    p = np.stack([np.full(m, c), np.zeros(m), tt], 1)
                self.add(p + rng.normal(0, 0.05, p.shape), 0.09 if major else 0.05, GROUND)
        # kerbs: block outlines
        for i in range(NB):
            for j in range(NB):
                x0, x1, z0, z1 = block_bounds(i, j)
                self.polyline([(x0 - 0.4, 0, z0 - 0.4), (x1 + 0.4, 0, z0 - 0.4), (x1 + 0.4, 0, z1 + 0.4),
                               (x0 - 0.4, 0, z1 + 0.4)], 1.0, 0.05, GROUND, closed=True, jitter=0.06)
        # plaza paving grid around the cathedral
        px0 = block_bounds(PLAZA_X[0], 0)[0]
        px1 = block_bounds(PLAZA_X[1], 0)[1]
        pz0 = block_bounds(0, PLAZA_Z[0])[2]
        pz1 = block_bounds(0, PLAZA_Z[1])[3]
        for x in np.arange(px0, px1 + 0.1, 4.0):
            self.seg((x, 0, pz0), (x, 0, pz1), 1.0, 0.045, GROUND)
        for z in np.arange(pz0, pz1 + 0.1, 4.0):
            self.seg((px0, 0, z), (px1, 0, z), 1.0, 0.045, GROUND)

    # ---------------------------------------------------------------- city
    def build(self):
        rng = self.rng
        self.ground()
        self.cathedral()
        R_city = HALF * 1.02
        for i in range(NB):
            for j in range(NB):
                if PLAZA_X[0] <= i <= PLAZA_X[1] and PLAZA_Z[0] <= j <= PLAZA_Z[1]:
                    continue
                x0, x1, z0, z1 = block_bounds(i, j)
                cx, cz = 0.5 * (x0 + x1), 0.5 * (z0 + z1)
                r = math.hypot(cx, cz)
                ang = math.atan2(cz, cx)
                edge = R_city * (0.86 + 0.14 * math.sin(3 * ang + 1.3) + 0.06 * math.sin(7 * ang))
                if r > edge:
                    continue
                # downtown height field (peak slightly off the cathedral)
                core = math.exp(-((cx - 8) ** 2 + (cz + 4) ** 2) / (2 * 34.0 ** 2))
                ring = math.exp(-((r - 34.0) ** 2) / (2 * 22.0 ** 2))
                base = 6.0 + 40.0 * core + 11.0 * ring + 8.0 * (1 - r / R_city)
                # lots
                periphery = r > R_city * 0.62
                pattern = rng.choice(["1", "2x", "2z", "4", "3"],
                                     p=[0.3, 0.2, 0.2, 0.2, 0.1] if not periphery else [0.05, 0.15, 0.15, 0.45, 0.2])
                lots = self.split(x0, x1, z0, z1, pattern)
                for (lx0, lx1, lz0, lz1) in lots:
                    m = 0.7
                    lx0, lx1, lz0, lz1 = lx0 + m, lx1 - m, lz0 + m, lz1 - m
                    if lx1 - lx0 < 2.0 or lz1 - lz0 < 2.0:
                        continue
                    h = base * math.exp(rng.normal(0, 0.33))
                    if periphery:
                        h = min(h, 14.0)
                    h = float(np.clip(h, 5.0, 82.0))
                    if h < 15.0:
                        self.house(lx0, lx1, lz0, lz1, h * 0.75)
                    elif h < 30.0:
                        self.block_building(lx0, lx1, lz0, lz1, h)
                    else:
                        gothic = rng.random() < (0.6 if h > 48 else 0.35)
                        sf = (0.2 + rng.random() * 0.25) if (gothic and (h > 45 or rng.random() < 0.4)) else 0.0
                        self.tower(lx0, lx1, lz0, lz1, h, gothic, sf)
        return self.finish()

    def split(self, x0, x1, z0, z1, pattern):
        xm = 0.5 * (x0 + x1) + self.rng.uniform(-1.5, 1.5)
        zm = 0.5 * (z0 + z1) + self.rng.uniform(-1.5, 1.5)
        if pattern == "1":
            return [(x0, x1, z0, z1)]
        if pattern == "2x":
            return [(x0, xm, z0, z1), (xm, x1, z0, z1)]
        if pattern == "2z":
            return [(x0, x1, z0, zm), (x0, x1, zm, z1)]
        if pattern == "4":
            return [(x0, xm, z0, zm), (xm, x1, z0, zm), (x0, xm, zm, z1), (xm, x1, zm, z1)]
        return [(x0, xm, z0, z1), (xm, x1, z0, zm), (xm, x1, zm, z1)]

    def finish(self):
        P = np.concatenate(self.P).astype(F32)
        W = np.concatenate(self.W).astype(F32)
        K = np.concatenate(self.K)
        WIN = np.concatenate(self.WIN)
        BID = np.concatenate(self.BID)
        # sort points by building so per-building effects can use slices if needed
        b = self.buildings
        info = dict(
            cx=np.array([d["cx"] for d in b], F32), cz=np.array([d["cz"] for d in b], F32),
            roof=np.array([d["roof"] for d in b], F32), top=np.array([d["top"] for d in b], F32),
            pulse=np.array([d["pulse"] for d in b], bool), phase=np.array([d["phase"] for d in b], F32),
            speed=np.array([d["speed"] for d in b], F32),
        )
        bea = np.array(self.beacons, F32).reshape(-1, 6)
        return dict(P=P, W=W, K=K, WIN=WIN, BID=BID, n_win=self.n_win, bld=info, beacons=bea,
                    searchlights=np.array(self.searchlights, F32).reshape(-1, 3))


def build_city(seed=7):
    return CityBuilder(seed).build()


def traffic(seed=7):
    """Lanes and cars.  Returns dict of arrays describing every car."""
    rng = np.random.default_rng(seed * 131 + 5)
    s = street_coords()
    lanes = []   # (ox, oz, dx, dz, length)
    for k, c in enumerate(s):
        major = (k % 3 == 0)
        for along_x in (True, False):
            for side in (-1, 1):
                off = 1.1 * side
                if along_x:
                    o = (-HALF * 1.08 if side > 0 else HALF * 1.08, c + off)
                    d = (1.0, 0.0) if side > 0 else (-1.0, 0.0)
                    o = (o[0], o[1])
                    lanes.append((o[0], o[1], d[0], d[1], HALF * 2.16, major))
                else:
                    o = (c + off, -HALF * 1.08 if side > 0 else HALF * 1.08)
                    d = (0.0, 1.0) if side > 0 else (0.0, -1.0)
                    lanes.append((o[0], o[1], d[0], d[1], HALF * 2.16, major))
    cars = []
    for li, (ox, oz, dx, dz, L, major) in enumerate(lanes):
        n = int(rng.integers(9, 17) if major else rng.integers(3, 8))
        base_v = rng.uniform(11.0, 17.0) if major else rng.uniform(6.0, 11.0)
        for _ in range(n):
            cars.append((li, rng.uniform(0, L), base_v * rng.uniform(0.85, 1.15), 1.0 if dx + dz > 0 else 0.62))
    cars = np.array(cars, dtype=np.float64)
    lanes = np.array([l[:5] for l in lanes], dtype=np.float64)
    li = cars[:, 0].astype(np.int64)
    return dict(ox=lanes[li, 0], oz=lanes[li, 1], dx=lanes[li, 2], dz=lanes[li, 3], L=lanes[li, 4],
                s0=cars[:, 1], v=cars[:, 2], bright=cars[:, 3].astype(F32))
