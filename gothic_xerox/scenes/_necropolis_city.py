"""Procedural gothic city for Plate V (NECROPOLIS), surveyed LiDAR-style.

World units: y is up, the city is centred on the origin.  An 11 x 11 grid of
13-unit blocks and 5-unit streets (pitch 18, city half-size 99).  The middle
block row is a boulevard along x that runs into the cathedral plaza at the
centre; the cathedral's west front (twin spires) faces down the boulevard.

The builder emits, once per seed:

``segments``  structural lines -- building corners, roof and setback outlines,
              gables, pinnacles, spire ribs, tracery, footprints, kerbs, street
              dashes.  Drawn every frame as anti-aliased lines: these become
              the clean ``| / \\ _ -`` strokes of the plate.
``points``    facade / roof speckle (the LiDAR returns), drawn as faint dots.
``windows``   lit-window points with ids (they flicker).

plus tables for aviation beacons, searchlights, tower light pulses and
traffic lanes.  Long segments are pre-split (``MAX_SEG``) so per-endpoint
effects (fog, scan sheet, survey rings) interpolate well along them.
"""
from __future__ import annotations

import math

import numpy as np

F32 = np.float32

# segment kinds
EDGE, ROOFLINE, SPIRE, TRACERY, FOOT, STREET, KERB = range(7)
# point kinds
FACADE, ROOF = 0, 1

NB = 11
BLOCK = 13.0
STREET_W = 5.0
PITCH = BLOCK + STREET_W
HALF = NB * PITCH / 2.0            # 99
PLAZA_I = (3, 7)                   # inclusive block ranges of the cathedral plaza
PLAZA_J = (4, 6)
BOULEVARD_J = 5
MAX_SEG = 6.0

D_FACE = 0.3                     # facade returns per unit^2
D_ROOF = 0.12


def block_bounds(i, j):
    x0 = -HALF + STREET_W / 2 + i * PITCH
    z0 = -HALF + STREET_W / 2 + j * PITCH
    return x0, x0 + BLOCK, z0, z0 + BLOCK


def street_coords():
    """Centre lines of the streets (same values along x and z)."""
    return np.array([-HALF + k * PITCH for k in range(NB + 1)], dtype=F32)


def plaza_rect():
    x0 = block_bounds(PLAZA_I[0], 0)[0]
    x1 = block_bounds(PLAZA_I[1], 0)[1]
    z0 = block_bounds(0, PLAZA_J[0])[2]
    z1 = block_bounds(0, PLAZA_J[1])[3]
    return x0, x1, z0, z1


def in_plaza(i, j):
    return PLAZA_I[0] <= i <= PLAZA_I[1] and PLAZA_J[0] <= j <= PLAZA_J[1]


def is_boulevard(i, j):
    return j == BOULEVARD_J and not in_plaza(i, j)


class CityBuilder:
    def __init__(self, seed=7):
        self.rng = np.random.default_rng(seed * 7717 + 31)
        self.SA, self.SB, self.SW, self.SK, self.SBID = [], [], [], [], []
        self.PP, self.PW, self.PK, self.PBID = [], [], [], []
        self.WP, self.WBID = [], []
        self.buildings = []
        self.beacons = []        # (x, y, z, period, phase, size)
        self.searchlights = []   # (x, y, z, side)
        self.pulses = []         # (cx, cz, hx, hz, y_top, apex, phase, speed)

    # ------------------------------------------------------------- raw adds
    def seg(self, a, b, w, kind, bid=-1):
        self.SA.append(tuple(a))
        self.SB.append(tuple(b))
        self.SW.append(float(w))
        self.SK.append(kind)
        self.SBID.append(bid)

    def poly(self, pts, w, kind, bid=-1, closed=False):
        pts = list(pts)
        if closed:
            pts = pts + [pts[0]]
        for a, b in zip(pts[:-1], pts[1:]):
            self.seg(a, b, w, kind, bid)

    def points(self, p, w, kind, bid=-1):
        p = np.asarray(p, dtype=F32).reshape(-1, 3)
        if p.shape[0]:
            self.PP.append(p)
            self.PW.append(np.broadcast_to(np.asarray(w, F32), (p.shape[0],)).copy())
            self.PK.append(np.full(p.shape[0], kind, np.uint8))
            self.PBID.append(np.full(p.shape[0], bid, np.int32))

    # --------------------------------------------------------- surfaces
    def facade(self, a, b, y0, y1, bid, dens=D_FACE, w=1.0, windows=0.0, floor_h=3.4, bay=2.8):
        """Vertical wall from (ax, az) to (bx, bz), outward normal on the right."""
        rng = self.rng
        ax, az = a
        bx, bz = b
        W = math.hypot(bx - ax, bz - az)
        H = y1 - y0
        if W < 0.3 or H < 0.3:
            return
        ux, uz = (bx - ax) / W, (bz - az) / W
        n = int(rng.poisson(W * H * dens))
        if n:
            u = rng.random(n) * W
            v = rng.random(n) * H
            # a third of the returns sit on floor lines -> faint banding
            fl = rng.random(n) < 0.35
            nfl = max(int(H / floor_h), 1)
            v = np.where(fl, (rng.integers(0, nfl + 1, n) * (H / nfl)).clip(0, H), v)
            p = np.stack([ax + ux * u, y0 + v, az + uz * u], 1)
            self.points(p, w, FACADE, bid)
        if windows > 0:
            nfl = int(H / floor_h)
            nbay = int(W / bay)
            if nfl >= 1 and nbay >= 1:
                fy, bx_ = np.meshgrid(np.arange(nfl), np.arange(nbay), indexing="ij")
                lit = rng.random(fy.shape) < windows
                fy, bx_ = fy[lit], bx_[lit]
                if fy.size:
                    cu = (bx_ + 0.5) * (W / nbay)
                    cv = y0 + (fy + 0.5) * (H / nfl)
                    p = np.stack([ax + ux * cu, cv, az + uz * cu], 1)
                    self.WP.append(p.astype(F32))
                    self.WBID.append(np.full(p.shape[0], bid, np.int32))

    def roof_pts(self, x0, x1, z0, z1, y, bid, dens=D_ROOF, w=0.8):
        n = int(self.rng.poisson((x1 - x0) * (z1 - z0) * dens))
        if n:
            p = np.stack([self.rng.uniform(x0, x1, n), np.full(n, y), self.rng.uniform(z0, z1, n)], 1)
            self.points(p, w, ROOF, bid)

    # ------------------------------------------------------- primitives
    def box(self, x0, x1, z0, z1, y0, y1, bid, we=0.62, face=1.0, roof=True, windows=0.0, top=True,
            foot=True):
        C = [(x0, z0), (x1, z0), (x1, z1), (x0, z1)]
        for (x, z) in C:
            self.seg((x, y0, z), (x, y1, z), we, EDGE, bid)
        if top:
            self.poly([(x, y1, z) for (x, z) in C], we * 0.85, ROOFLINE, bid, closed=True)
        if foot and y0 <= 0.01 and (x1 - x0) * (z1 - z0) > 60.0:
            self.poly([(x, 0.0, z) for (x, z) in C], we * 0.32, FOOT, bid, closed=True)
        if face > 0:
            for k in range(4):
                self.facade(C[k], C[(k + 1) % 4], y0, y1, bid, D_FACE * face, windows=windows)
        if roof:
            self.roof_pts(x0, x1, z0, z1, y1, bid)

    def courtyard_block(self, x0, x1, z0, z1, h, depth, bid, windows=0.05):
        """Perimeter block: a ring of wings around an open court."""
        self.box(x0, x1, z0, z1, 0.0, h, bid, roof=False, windows=windows)
        ix0, ix1, iz0, iz1 = x0 + depth, x1 - depth, z0 + depth, z1 - depth
        C = [(ix0, iz0), (ix0, iz1), (ix1, iz1), (ix1, iz0)]   # reversed: walls face the court
        for (x, z) in C:
            self.seg((x, 0.0, z), (x, h, z), 0.4, EDGE, bid)
        self.poly([(x, h, z) for (x, z) in C], 0.5, ROOFLINE, bid, closed=True)
        for k in range(4):
            self.facade(C[k], C[(k + 1) % 4], 0.0, h, bid, D_FACE * 0.6)
        for (a0, a1, b0, b1) in ((x0, x1, z0, iz0), (x0, x1, iz1, z1), (x0, ix0, iz0, iz1), (ix1, x1, iz0, iz1)):
            self.roof_pts(a0, a1, b0, b1, h, bid)

    def gable(self, x0, x1, z0, z1, y0, rise, bid, along_x=True, w=0.5, dens=0.06):
        rng = self.rng
        if along_x:
            zc = 0.5 * (z0 + z1)
            r0, r1 = (x0, y0 + rise, zc), (x1, y0 + rise, zc)
            self.seg(r0, r1, w, ROOFLINE, bid)
            for x in (x0, x1):
                self.seg((x, y0, z0), (x, y0 + rise, zc), w * 0.9, ROOFLINE, bid)
                self.seg((x, y0, z1), (x, y0 + rise, zc), w * 0.9, ROOFLINE, bid)
            L, S = x1 - x0, math.hypot(0.5 * (z1 - z0), rise)
            n = int(rng.poisson(2 * L * S * dens))
            if n:
                u = rng.uniform(x0, x1, n)
                s = rng.random(n)
                side = rng.random(n) < 0.5
                z = np.where(side, z0 + (zc - z0) * s, z1 + (zc - z1) * s)
                self.points(np.stack([u, y0 + rise * s, z], 1), 0.8, ROOF, bid)
        else:
            xc = 0.5 * (x0 + x1)
            r0, r1 = (xc, y0 + rise, z0), (xc, y0 + rise, z1)
            self.seg(r0, r1, w, ROOFLINE, bid)
            for z in (z0, z1):
                self.seg((x0, y0, z), (xc, y0 + rise, z), w * 0.9, ROOFLINE, bid)
                self.seg((x1, y0, z), (xc, y0 + rise, z), w * 0.9, ROOFLINE, bid)
            L, S = z1 - z0, math.hypot(0.5 * (x1 - x0), rise)
            n = int(rng.poisson(2 * L * S * dens))
            if n:
                u = rng.uniform(z0, z1, n)
                s = rng.random(n)
                side = rng.random(n) < 0.5
                x = np.where(side, x0 + (xc - x0) * s, x1 + (xc - x1) * s)
                self.points(np.stack([x, y0 + rise * s, u], 1), 0.8, ROOF, bid)

    def pinnacle(self, x, z, y0, h, bid, w=0.5, s=None):
        s = h * 0.12 if s is None else s
        yb = y0 + h * 0.55
        top = (x, y0 + h, z)
        self.seg((x, y0, z), (x, yb, z), w * 0.8, SPIRE, bid)
        for (dx, dz) in ((-s, -s), (s, -s), (s, s), (-s, s)):
            self.seg((x + dx, yb, z + dz), top, w, SPIRE, bid)

    def spire(self, cx, cz, r, y0, apex, bid, sides=8, w=0.7, bands=2, faces=0.05):
        ang = np.linspace(0, math.tau, sides, endpoint=False) + (math.pi / sides if sides == 4 else 0.0)
        ring = [(cx + r * math.cos(a), y0, cz + r * math.sin(a)) for a in ang]
        top = (cx, apex, cz)
        for c in ring:
            self.seg(c, top, w, SPIRE, bid)
        self.poly(ring, w * 0.8, SPIRE, bid, closed=True)
        for k in range(1, bands + 1):
            tt = k / (bands + 1.0)
            rr = r * (1 - tt)
            yy = y0 + (apex - y0) * tt
            self.poly([(cx + rr * math.cos(a), yy, cz + rr * math.sin(a)) for a in ang], w * 0.55, SPIRE, bid,
                      closed=True)
        # finial
        self.seg(top, (cx, apex + 2.5, cz), w, SPIRE, bid)
        # sparse returns on the spire faces
        n = int(self.rng.poisson(math.pi * r * (apex - y0) * faces))
        if n:
            s = self.rng.random(n) ** 0.7
            a = self.rng.random(n) * math.tau
            rr = r * (1 - s)
            self.points(np.stack([cx + rr * np.cos(a), y0 + (apex - y0) * s, cz + rr * np.sin(a)], 1), 0.9,
                        FACADE, bid)

    def lantern(self, cx, cz, r, y0, y1, bid, w=0.55):
        """Open octagonal crown (ribs + rings) under a spire."""
        ang = np.linspace(0, math.tau, 8, endpoint=False)
        lo = [(cx + r * math.cos(a), y0, cz + r * math.sin(a)) for a in ang]
        hi = [(cx + r * math.cos(a), y1, cz + r * math.sin(a)) for a in ang]
        for p, q in zip(lo, hi):
            self.seg(p, q, w, SPIRE, bid)
        self.poly(lo, w * 0.7, SPIRE, bid, closed=True)
        self.poly(hi, w * 0.8, SPIRE, bid, closed=True)

    def lancets(self, a, b, y_sill, height, k, bid, w=0.32):
        """Outlines of k pointed-arch windows across a wall (a -> b)."""
        ax, az = a
        bx, bz = b
        W = math.hypot(bx - ax, bz - az)
        ux, uz = (bx - ax) / W, (bz - az) / W
        span = W / k * 0.5
        rise = span * 0.866
        ys = y_sill + max(height - rise, 0.5)
        for i in range(k):
            uc = (i + 0.5) * W / k
            pts = [(uc - span / 2, y_sill), (uc - span / 2, ys)]
            for th in np.linspace(math.pi, 2 * math.pi / 3, 4)[1:]:
                pts.append((uc + span / 2 + span * math.cos(th), ys + span * math.sin(th)))
            for th in np.linspace(math.pi / 3, 0, 4)[1:]:
                pts.append((uc - span / 2 + span * math.cos(th), ys + span * math.sin(th)))
            pts.append((uc + span / 2, y_sill))
            self.poly([(ax + ux * u, v, az + uz * u) for (u, v) in pts], w, TRACERY, bid)

    def rose(self, c, axis, r, bid, spokes=12, w=0.6):
        n = 24
        a = np.linspace(0, math.tau, n, endpoint=False)
        if axis == "x":
            ring = [(c[0], c[1] + r * math.sin(t), c[2] + r * math.cos(t)) for t in a]
        else:
            ring = [(c[0] + r * math.cos(t), c[1] + r * math.sin(t), c[2]) for t in a]
        self.poly(ring, w, TRACERY, bid, closed=True)
        for k in range(spokes):
            p = ring[(k * n) // spokes]
            q = (c[0] + (p[0] - c[0]) * 0.25, c[1] + (p[1] - c[1]) * 0.25, c[2] + (p[2] - c[2]) * 0.25)
            self.seg(q, p, w * 0.7, TRACERY, bid)

    # ------------------------------------------------------------ buildings
    def new_building(self, cx, cz, roof, top, kind):
        self.buildings.append(dict(cx=cx, cz=cz, roof=roof, top=top, kind=kind))
        return len(self.buildings) - 1

    def house(self, x0, x1, z0, z1, h):
        bid = self.new_building(0.5 * (x0 + x1), 0.5 * (z0 + z1), h, h, 0)
        along_x = (x1 - x0) >= (z1 - z0)
        self.box(x0, x1, z0, z1, 0.0, h, bid, we=0.5, roof=False, windows=0.06, face=0.9)
        short = (z1 - z0) if along_x else (x1 - x0)
        rise = short * (0.45 + 0.35 * self.rng.random())
        self.gable(x0, x1, z0, z1, h, rise, bid, along_x=along_x, w=0.5)
        self.buildings[bid]["top"] = h + rise

    def hall(self, x0, x1, z0, z1, h):
        """Mid-rise block with a flat roof and a rooftop structure."""
        rng = self.rng
        bid = self.new_building(0.5 * (x0 + x1), 0.5 * (z0 + z1), h, h, 1)
        self.box(x0, x1, z0, z1, 0.0, h, bid, windows=0.07)
        r = rng.random()
        m = 0.22 * min(x1 - x0, z1 - z0)
        if r < 0.4:
            h2 = h + 3.0 + rng.random() * 5.0
            self.box(x0 + m, x1 - m, z0 + m, z1 - m, h, h2, bid, we=0.5, windows=0.05, face=0.8)
            self.buildings[bid]["top"] = h2
        elif r < 0.6:
            cx, cz = x0 + (x1 - x0) * rng.uniform(0.3, 0.7), z0 + (z1 - z0) * rng.uniform(0.3, 0.7)
            for (dx, dz) in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                self.seg((cx + dx, h, cz + dz), (cx + dx, h + 3.0, cz + dz), 0.35, EDGE, bid)
            self.spire(cx, cz, 1.5, h + 3.0, h + 6.0, bid, sides=4, w=0.4, bands=0, faces=0.0)
            self.buildings[bid]["top"] = h + 6.0

    def tower(self, x0, x1, z0, z1, h, gothic):
        """Setback tower.  Gothic towers carry pinnacles, lancets, a lantern
        and a spire with an aviation beacon; the others a mast."""
        rng = self.rng
        cx, cz = 0.5 * (x0 + x1), 0.5 * (z0 + z1)
        hx, hz = 0.5 * (x1 - x0), 0.5 * (z1 - z0)
        tiers = 2 if h < 45 else (3 if h < 75 else 4)
        cuts = np.sort(rng.uniform(0.5, 0.82, tiers - 1))
        bounds = [0.0] + [float(h * c) for c in cuts] + [h]
        bid = self.new_building(cx, cz, h, h, 2 + int(gothic))
        shrink = 1.0
        prev = 1.0
        for k in range(tiers):
            y0, y1 = bounds[k], bounds[k + 1]
            sx, sz = hx * shrink, hz * shrink
            last = k == tiers - 1
            self.box(cx - sx, cx + sx, cz - sz, cz + sz, y0, y1, bid, we=0.7, windows=0.09 if not last else 0.05,
                     roof=True)
            if gothic and k > 0:
                px, pz = hx * prev, hz * prev
                for (dx, dz) in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    self.pinnacle(cx + dx * (px - 0.5), cz + dz * (pz - 0.5), y0, 3.0 + 0.07 * h, bid)
            prev = shrink
            shrink *= rng.uniform(0.66, 0.8)
        sx, sz = hx * prev, hz * prev
        top = h
        if gothic:
            yl = bounds[-2]
            ht = h - yl
            C = [(cx - sx, cz - sz), (cx + sx, cz - sz), (cx + sx, cz + sz), (cx - sx, cz + sz)]
            for k in range(4):
                wd = 2 * (sx if k % 2 == 0 else sz)
                nl = max(int(wd / 4.0), 1)
                if wd > 5.0:
                    self.lancets(C[k], C[(k + 1) % 4], yl + ht * 0.3, ht * 0.55, nl, bid)
            for (dx, dz) in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                self.pinnacle(cx + dx * (sx - 0.3), cz + dz * (sz - 0.3), h, 4.0 + 0.07 * h, bid, w=0.6)
            r = min(sx, sz) * 0.72
            y = h
            if h > 60 and rng.random() < 0.7:
                self.lantern(cx, cz, r, h, h + 0.12 * h, bid)
                y = h + 0.12 * h
            apex = y + h * rng.uniform(0.28, 0.45)
            self.spire(cx, cz, r, y, apex, bid, sides=8 if rng.random() < 0.6 else 4, bands=2 + int(h > 70))
            top = apex + 2.5
            self.beacons.append((cx, top + 0.6, cz, 1.1 + 0.6 * rng.random(), rng.random(), 1.4))
            if h > 50:
                self.pulses.append((cx, cz, hx, hz, h, apex, rng.random() * 30.0, 9.0 + rng.random() * 7.0))
        else:
            if rng.random() < 0.65:
                ah = h + 7.0 + rng.random() * 12.0
                self.seg((cx, h, cz), (cx, ah, cz), 0.6, SPIRE, bid)
                top = ah
                self.beacons.append((cx, ah + 0.4, cz, 1.3 + rng.random(), rng.random(), 1.0))
        self.buildings[bid]["top"] = top

    def slab(self, x0, x1, z0, z1, h):
        bid = self.new_building(0.5 * (x0 + x1), 0.5 * (z0 + z1), h, h, 4)
        self.box(x0, x1, z0, z1, 0.0, h, bid, we=0.66, windows=0.10)
        # crenellated parapet: short posts along the long sides
        along_x = (x1 - x0) > (z1 - z0)
        L = (x1 - x0) if along_x else (z1 - z0)
        for u in np.linspace(0.0, L, max(int(L / 2.6), 2) + 1)[1:-1]:
            for side in (0, 1):
                if along_x:
                    x, z = x0 + u, (z0, z1)[side]
                else:
                    x, z = (x0, x1)[side], z0 + u
                self.seg((x, h, z), (x, h + 1.6, z), 0.4, ROOFLINE, bid)
        self.buildings[bid]["top"] = h + 1.6

    def cathedral(self):
        """Cruciform cathedral (nave along x, west front at -x facing the boulevard)."""
        bid = self.new_building(0.0, 0.0, 26.0, 116.0, 5)
        wall, ridge = 26.0, 38.0
        # nave + clerestory
        self.box(-21, 24, -6, 6, 0, wall, bid, roof=False, face=1.2)
        self.gable(-21, 24, -6, 6, wall, ridge - wall, bid, along_x=True, w=0.66, dens=0.08)
        # aisles (lean-to roofs)
        for (z0, z1, zo) in ((-11, -6, -11), (6, 11, 11)):
            for (x0, x1) in ((-21, 6), (16, 24)):
                self.box(x0, x1, z0, z1, 0, 14, bid, we=0.5, roof=False, face=1.0)
                zi = -6 if zo < 0 else 6
                self.seg((x0, 14, zo), (x0, 19, zi), 0.45, ROOFLINE, bid)
                self.seg((x1, 14, zo), (x1, 19, zi), 0.45, ROOFLINE, bid)
                self.seg((x0, 19, zi), (x1, 19, zi), 0.4, ROOFLINE, bid)
        # transept
        self.box(6, 16, -15, 15, 0, wall, bid, roof=False, face=1.2)
        self.gable(6, 16, -15, 15, wall, ridge - wall, bid, along_x=False, w=0.66, dens=0.08)
        for zz in (-15.05, 15.05):
            self.rose((11.0, 17.5, zz), "z", 3.4, bid)
            self.lancets((6, zz), (16, zz), 3.0, 9.0, 2, bid, w=0.45)
        # apse: half-octagon with ribs up to the ridge end
        ang = np.linspace(-math.pi / 2, math.pi / 2, 6)
        A = [(24 + 6 * math.cos(a), 6 * math.sin(a)) for a in ang]
        for (x, z) in A:
            self.seg((x, 0, z), (x, wall, z), 0.55, EDGE, bid)
            self.seg((x, wall, z), (24, ridge, 0), 0.45, ROOFLINE, bid)
        self.poly([(x, wall, z) for (x, z) in A], 0.5, ROOFLINE, bid)
        for p0, p1 in zip(A[:-1], A[1:]):
            self.facade(p0, p1, 0, wall, bid)
        # clerestory lancets
        self.lancets((-21, -6), (6, -6), 16.0, 8.5, 5, bid, w=0.42)
        self.lancets((6, 6), (-21, 6), 16.0, 8.5, 5, bid, w=0.42)
        # flying buttresses: piers, pinnacles, arcs to the clerestory
        for x in (-16.5, -10.5, -4.5, 1.5, 20.0):
            for sgn in (-1, 1):
                zo, zi = sgn * 14.0, sgn * 6.1
                self.seg((x, 0, zo), (x, 19, zo), 0.5, EDGE, bid)
                self.pinnacle(x, zo, 19, 6.5, bid, w=0.55)
                arc = [(x, 18 + 6.5 * math.sin(th), zo + (zi - zo) * (1 - math.cos(th)))
                       for th in np.linspace(0, math.pi / 2, 6)]
                self.poly(arc, 0.5, TRACERY, bid)
        # crossing fleche
        self.lantern(11, 0, 2.6, ridge - 1.0, ridge + 5.0, bid)
        self.spire(11, 0, 2.6, ridge + 5.0, 82.0, bid, sides=8, w=0.62, bands=3)
        self.beacons.append((11.0, 85.0, 0.0, 1.7, 0.3, 1.3))
        # west towers: two tiers, belfry lancets, pinnacles, open lanterns, spires
        for side, (z0, z1) in enumerate(((-15.0, -5.0), (5.0, 15.0))):
            cz = 0.5 * (z0 + z1)
            self.box(-32, -21, z0, z1, 0, 36, bid, we=0.75, roof=False, face=1.3)
            self.box(-31, -22, z0 + 1, z1 - 1, 36, 60, bid, we=0.75, roof=False, face=1.2)
            self.lancets((-32, z1), (-32, z0), 8.0, 20.0, 2, bid, w=0.5)
            self.lancets((-31, z1 - 1), (-31, z0 + 1), 40.0, 15.0, 2, bid, w=0.5)
            for (dx, dz) in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                self.pinnacle(-26.5 + dx * 5.4, cz + dz * 4.9, 36, 7.0, bid, w=0.6)
                self.pinnacle(-26.5 + dx * 4.4, cz + dz * 3.9, 60, 10.0, bid, w=0.65)
            self.lantern(-26.5, cz, 3.7, 60.0, 67.0, bid, w=0.6)
            self.spire(-26.5, cz, 3.7, 67.0, 112.0, bid, sides=8, w=0.8, bands=4)
            self.beacons.append((-26.5, 115.0, cz, 1.5, 0.0 if side == 0 else 0.5, 1.7))
            self.searchlights.append((-26.5, 62.0, cz, float(side)))
        # west front: portals + great rose between the towers
        self.lancets((-21, 5), (-21, -5), 1.0, 13.0, 3, bid, w=0.6)
        self.rose((-21.05, 21.0, 0.0), "x", 4.4, bid, spokes=16, w=0.7)
        self.rose((-21.05, 21.0, 0.0), "x", 1.9, bid, spokes=0, w=0.6)
        self.seg((-21, wall, -5), (-21, ridge, 0), 0.6, ROOFLINE, bid)
        self.seg((-21, wall, 5), (-21, ridge, 0), 0.6, ROOFLINE, bid)

    # -------------------------------------------------------------- ground
    def ground(self):
        s = street_coords()
        px0, px1, pz0, pz1 = plaza_rect()
        # dashed centre lines (skipped across the plaza)
        dash, gap = 2.4, 2.2
        for c in s:
            for along_x in (True, False):
                u = -HALF
                while u < HALF:
                    u1 = min(u + dash, HALF)
                    m = 0.5 * (u + u1)
                    if along_x:
                        a, b, x, z = (u, 0, c), (u1, 0, c), m, c
                    else:
                        a, b, x, z = (c, 0, u), (c, 0, u1), c, m
                    if not (px0 < x < px1 and pz0 < z < pz1):
                        self.seg(a, b, 0.22, STREET)
                    u += dash + gap
        # boulevard: twin centre lines
        for z in (-1.4, 1.4):
            for (u0, u1) in ((-HALF, px0), (px1, HALF)):
                self.seg((u0, 0, z), (u1, 0, z), 0.2, STREET)
        # kerbs (block outlines)
        for i in range(NB):
            for j in range(NB):
                if in_plaza(i, j) or is_boulevard(i, j):
                    continue
                x0, x1, z0, z1 = block_bounds(i, j)
                self.poly([(x0, 0, z0), (x1, 0, z0), (x1, 0, z1), (x0, 0, z1)], 0.16, KERB, closed=True)
        # plaza: outline + paving grid
        self.poly([(px0, 0, pz0), (px1, 0, pz0), (px1, 0, pz1), (px0, 0, pz1)], 0.25, KERB, closed=True)
        for x in np.arange(px0 + 6.0, px1 - 1.0, 6.0):
            self.seg((x, 0, pz0), (x, 0, pz1), 0.08, KERB)
        for z in np.arange(pz0 + 6.0, pz1 - 1.0, 6.0):
            self.seg((px0, 0, z), (px1, 0, z), 0.08, KERB)

    # ---------------------------------------------------------------- city
    def build(self):
        rng = self.rng
        self.ground()
        self.cathedral()
        R_city = HALF * 1.03
        for i in range(NB):
            for j in range(NB):
                if in_plaza(i, j) or is_boulevard(i, j):
                    continue
                x0, x1, z0, z1 = block_bounds(i, j)
                cx, cz = 0.5 * (x0 + x1), 0.5 * (z0 + z1)
                r = math.hypot(cx, cz)
                ang = math.atan2(cz, cx)
                edge = R_city * (0.9 + 0.1 * math.sin(3 * ang + 1.3) + 0.05 * math.sin(7 * ang))
                if r > edge:
                    continue
                # downtown: a ring of towers around the plaza, mid-rise beyond, low edges
                core = math.exp(-((r - 46.0) / 17.0) ** 2)
                if r < 64 and rng.random() < 0.15 + 0.75 * core:
                    pattern = "1" if rng.random() < 0.75 else rng.choice(["2x", "2z"])
                    for (lx0, lx1, lz0, lz1) in self.split(x0, x1, z0, z1, pattern):
                        m = 1.3
                        h = (46.0 + 50.0 * core) * math.exp(rng.normal(0, 0.16))
                        h = float(np.clip(h, 40.0, 98.0))
                        lx0, lx1, lz0, lz1 = lx0 + m, lx1 - m, lz0 + m, lz1 - m
                        if pattern != "1" and rng.random() < 0.4:
                            self.slab(lx0, lx1, lz0, lz1, h * 0.75)
                        else:
                            self.tower(lx0, lx1, lz0, lz1, h, gothic=rng.random() < 0.65)
                    continue
                base = 10.0 + 16.0 * math.exp(-((r - 50.0) / 30.0) ** 2)
                if r > 66:
                    pattern = rng.choice(["court", "4", "2x", "2z"], p=[0.5, 0.3, 0.1, 0.1])
                else:
                    pattern = rng.choice(["1", "2x", "2z", "court"], p=[0.35, 0.25, 0.25, 0.15])
                if pattern == "court":
                    h = float(np.clip(base * math.exp(rng.normal(0, 0.2)), 8.0, 20.0))
                    self.courtyard_block(x0 + 0.8, x1 - 0.8, z0 + 0.8, z1 - 0.8, h, 3.8,
                                         self.new_building(cx, cz, h, h, 6))
                    continue
                for (lx0, lx1, lz0, lz1) in self.split(x0, x1, z0, z1, pattern):
                    m = 0.8
                    lx0, lx1, lz0, lz1 = lx0 + m, lx1 - m, lz0 + m, lz1 - m
                    if lx1 - lx0 < 3.0 or lz1 - lz0 < 3.0:
                        continue
                    h = float(np.clip(base * math.exp(rng.normal(0, 0.3)), 6.0, 30.0))
                    if h < 12.0:
                        self.house(lx0, lx1, lz0, lz1, h * 0.85)
                    else:
                        self.hall(lx0, lx1, lz0, lz1, h)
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
        return [(x0, xm, z0, zm), (xm, x1, z0, zm), (x0, xm, zm, z1), (xm, x1, zm, z1)]

    # ------------------------------------------------------------ finish
    def finish(self):
        A = np.array(self.SA, F32)
        B = np.array(self.SB, F32)
        W = np.array(self.SW, F32)
        K = np.array(self.SK, np.uint8)
        BID = np.array(self.SBID, np.int32)
        # split long segments so per-endpoint effects interpolate well
        L = np.linalg.norm(B - A, axis=1)
        n = np.maximum(np.ceil(L / MAX_SEG).astype(np.int64), 1)
        idx = np.repeat(np.arange(A.shape[0]), n)
        start = np.cumsum(n) - n
        k = np.arange(idx.size) - np.repeat(start, n)
        t0 = (k / n[idx]).astype(F32)[:, None]
        t1 = ((k + 1) / n[idx]).astype(F32)[:, None]
        D = B[idx] - A[idx]
        A2 = A[idx] + D * t0
        B2 = A[idx] + D * t1
        P = np.concatenate(self.PP).astype(F32)
        WP = np.concatenate(self.WP).astype(F32) if self.WP else np.zeros((0, 3), F32)
        b = self.buildings
        info = dict(cx=np.array([d["cx"] for d in b], F32), cz=np.array([d["cz"] for d in b], F32),
                    roof=np.array([d["roof"] for d in b], F32), top=np.array([d["top"] for d in b], F32),
                    kind=np.array([d["kind"] for d in b], np.int32))
        return dict(
            SA=A2, SB=B2, SW=W[idx], SK=K[idx], SBID=BID[idx],
            P=P, PW=np.concatenate(self.PW).astype(F32), PK=np.concatenate(self.PK),
            PBID=np.concatenate(self.PBID),
            WP=WP, WBID=np.concatenate(self.WBID) if self.WBID else np.zeros(0, np.int32),
            bld=info,
            beacons=np.array(self.beacons, F32).reshape(-1, 6),
            searchlights=np.array(self.searchlights, F32).reshape(-1, 4),
            pulses=np.array(self.pulses, F32).reshape(-1, 8),
        )


def build_city(seed=7):
    return CityBuilder(seed).build()


def traffic(seed=7):
    """Cars on every street, both directions; the boulevard carries two lanes
    each way.  Returns per-car arrays (lane origin, direction, length, phase,
    speed, brightness)."""
    rng = np.random.default_rng(seed * 131 + 5)
    s = street_coords()
    px0, px1, pz0, pz1 = plaza_rect()
    lanes = []   # (ox, oz, dx, dz, length, cars, speed)
    ext = HALF * 1.06
    for c in s:
        for along_x in (True, False):
            for side in (-1, 1):
                off = 1.15 * side
                if along_x:
                    o = (-ext if side > 0 else ext, c + off)
                    d = (float(side), 0.0)
                else:
                    o = (c + off, -ext if side > 0 else ext)
                    d = (0.0, float(side))
                lanes.append((o[0], o[1], d[0], d[1], 2 * ext, int(rng.integers(4, 9)), rng.uniform(7.0, 12.0)))
    for zo in (-4.0, -2.4, 2.4, 4.0):
        side = 1 if zo > 0 else -1
        o = (-ext if side > 0 else ext, zo)
        lanes.append((o[0], o[1], float(side), 0.0, 2 * ext, int(rng.integers(10, 15)), rng.uniform(12.0, 16.0)))
    rows = []
    for li, (ox, oz, dx, dz, L, n, v) in enumerate(lanes):
        s0 = (np.arange(n) + rng.random(n) * 0.7) / n * L
        for k in range(n):
            rows.append((ox, oz, dx, dz, L, s0[k], v * rng.uniform(0.9, 1.1), 1.0 if dx + dz > 0 else 0.55))
    a = np.array(rows, np.float64)
    return dict(ox=a[:, 0], oz=a[:, 1], dx=a[:, 2], dz=a[:, 3], L=a[:, 4], s0=a[:, 5], v=a[:, 6],
                bright=a[:, 7].astype(F32), plaza=np.array([px0, px1, pz0, pz1], F32))
