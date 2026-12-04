"""NAVIS -- Plate VII.  An endless gothic nave, photocopied.

Storyboard (DURATION 40 s; the dolly never stops, so the plate can run forever)
  0-4 s   darkness; the candle crowns kindle first, then the nave develops
          out of the black like a print in the tray.
  4-13    the camera glides down the nave toward the glowing rose window of
          the apse.  Sun shafts slant down from the south clerestory, swelling
          and dying as clouds cross; dust motes glint inside the beams.
  13-24   the gaze lifts into the quadripartite vaults: transverse ribs,
          diagonal ribs, bosses and the wall ribs over the clerestory lancets
          slide overhead.
  24-34   the camera turns to peer through the arcade into the south aisle,
          its lancets burning white.
  34-40   back to the axis; the great censer swings down the nave trailing
          smoke, the chandeliers sway.
  Every pass of the copier's scan bar is lightning: the windows flare white,
  the shafts blaze, the whole vessel is lit cold for an instant.

Technique
  Per-pixel *analytic* ray casting -- no ray marching:
  * floor plane, the two arcade-wall planes x = +-W;
  * two candidate pier cylinders and two vaulting-shaft cylinders per ray
    (the nearest pier to where the ray enters the pier band and the next one
    along the ray are the only ones it can hit);
  * an exact quadripartite groin vault: the air under the vault is the union
    of the longitudinal pointed tunnel and one transverse pointed tunnel per
    bay.  A ray leaves the longitudinal tunnel at t_L (two ray/circle exits);
    if that point lies inside its bay's transverse tunnel (a lunette) the ray
    continues to that tunnel's exit t_T or to the clerestory wall, whichever
    comes first.  Groins, transverse ribs, wall ribs and the ridge fall out
    of the same functions.
  * the wall elevation (arcade with hood moulds, string courses, triforium,
    clerestory lancets with plate tracery, aisle windows, apse rose) is
    evaluated as 2D signed-distance shapes on the wall planes.
  Architectural lines use a constant *screen-space* width
  (world width ~ t / focal / |n.d|) so the nave reads like an engraving at
  every distance.  Sun shafts are volumetric: a quarter-resolution march
  whose samples are tested against the lancet shapes along the sun
  direction (a planar projection -- a handful of flops per sample).
  Dust, chandeliers, censer and smoke are depth-tested splats.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import mathx as mx
from ..engine import noise as nz
from ..engine import raster as rs
from ..engine.scene import Scene

F32 = np.float32

# --------------------------------------------------------------- architecture
# units: the nave half-width W = 1 (about 7 m in a high-gothic cathedral)
W = 1.0              # nave half width
L = 1.05             # bay length (pier to pier)
A = 0.82             # aisle width -> aisle outer wall at x = +-(W + A)
WT = 0.22            # arcade wall thickness (soffits of the arches)
RP = 0.155           # pier radius
RS = 0.062           # vaulting-shaft radius
XS = W - RP * 0.66   # vaulting-shaft axis, just proud of the pier
Y_BASE = 0.11        # plinth
Y_CAP = 1.70         # capital top = arcade springing
SA = L * 0.5 - RP * 0.92        # arcade half-span
RA = 2.0 * SA                   # equilateral arcade arch
Y_SC1 = 2.50                    # string course under the triforium
Y_T0, Y_T1 = 2.56, 2.98         # triforium band
Y_SC2 = 3.03                    # string course under the clerestory
YS = 3.08                       # vault springing
RL = 2.0 * W                    # longitudinal vault: equilateral pointed tunnel
CL = RL - W
HV = math.sqrt(RL * RL - CL * CL)   # vault rise (sqrt 3)
Y_APEX = YS + HV
AT = L * 0.5                    # transverse tunnel half span ...
RT = (HV * HV + AT * AT) / (2.0 * AT)   # ... radius chosen for a level crown
CT = RT - AT
# clerestory window (plate tracery: two lancets and an oculus) in each lunette
SW, YWS, RW = 0.30, YS + 0.74, 0.51     # outer arch half-span / springing / radius
Y_SILL = YS + 0.05
SL, CLX, RLW = 0.122, 0.153, 0.21       # sub-lancets
Y_OC, R_OC = YS + 0.985, 0.104          # oculus
# aisle
XA = W + A
Y_AV = 2.36                     # aisle vault (kept flat, ribs drawn)
SAW, Y_AW0, Y_AWS, RAW = 0.21, 0.55, 1.62, 0.36   # aisle lancets
# floor
TILE = 0.5
# apse (end wall travelling ahead of the camera: the nave never ends)
D_END = 23.0
Y_ROSE, R_ROSE = 3.55, 1.12

FOG_L = 8.5
LINE_PX = 0.62       # half-width of engraved lines, in pixels
SUN = mx.normalize(np.array([0.62, 0.66, -0.42], dtype=F32))   # towards the sun

K_NONE, K_FLOOR, K_WALL, K_SOFFIT, K_TRIF, K_AFLOOR, K_ACEIL, K_AWALL, K_VAULTL, K_VAULTT, K_LUNETTE, \
    K_PIER, K_SHAFT, K_END = range(14)


# ----------------------------------------------------------------- 2D shapes
def arch_sdf(du, v, s, ys, R):
    """Signed distance (negative inside) to a pointed-arch opening of half-span
    ``s`` whose arcs (radius ``R`` >= s) spring at height ``ys``; ``du`` is the
    horizontal offset from the arch axis."""
    a = np.abs(du)
    jamb = a - s
    arc = np.sqrt((a + (R - s)) ** 2 + np.maximum(v - ys, 0.0) ** 2) - R
    return np.where(v < ys, jamb, arc)


def clerestory(dz, v):
    """(glass SDF, outer-frame SDF) for lunette-wall coords (dz from bay centre)."""
    d1 = arch_sdf(dz - CLX, v, SL, YWS, RLW)
    d2 = arch_sdf(dz + CLX, v, SL, YWS, RLW)
    lan = np.maximum(np.minimum(d1, d2), Y_SILL - v)
    oc = np.sqrt(dz * dz + (v - Y_OC) ** 2) - R_OC
    glass = np.minimum(lan, oc)
    frame = np.maximum(arch_sdf(dz, v, SW, YWS, RW), Y_SILL - 0.035 - v)
    return glass, frame


def lancet_mask(dz, v):
    """Cheap glass test for the sun-shaft march (no tracery details)."""
    g, _ = clerestory(dz, v)
    return g < 0.0


def h_trans(dzl):
    """Height of the transverse tunnel at offset dzl from the bay centre."""
    q = np.minimum(np.abs(dzl) + CT, RT)
    return YS + np.sqrt(np.maximum(RT * RT - q * q, 0.0))


def circle_exit(px, py, dx, dy, cx, cy, R):
    """Larger root of a 2D ray/circle intersection (ray starts inside)."""
    fx = px - cx
    fy = py - cy
    a = dx * dx + dy * dy
    b = 2.0 * (dx * fx + dy * fy)
    c = fx * fx + fy * fy - R * R
    disc = np.maximum(b * b - 4.0 * a * c, 0.0)
    return (-b + np.sqrt(disc)) / (2.0 * np.maximum(a, 1e-9))


def circle_entry(px, py, dx, dy, cx, cy, R):
    """Smaller root of a 2D ray/circle intersection; inf where missed."""
    fx = px - cx
    fy = py - cy
    a = dx * dx + dy * dy
    b = 2.0 * (dx * fx + dy * fy)
    c = fx * fx + fy * fy - R * R
    disc = b * b - 4.0 * a * c
    ok = disc > 0.0
    t = (-b - np.sqrt(np.maximum(disc, 0.0))) / (2.0 * np.maximum(a, 1e-9))
    return np.where(ok & (t > 1e-4), t, np.inf)


class Plate(Scene):
    NAME = "navis"
    PLATE = "VII"
    TITLE = "NAVIS"
    SUBTITLE = "ecclesia sine fine"
    DURATION = 40.0
    SX, SY = 2, 4
    XEROX = {"vignette": 0.40, "grain": 0.045, "contrast": 1.22}
    FOV = 64.0
    SPEED = 0.42

    # ------------------------------------------------------------------ setup
    def setup(self, f):
        w, h = f.w, f.h
        self.fpx = 0.5 * h / math.tan(math.radians(self.FOV) * 0.5)
        jj = (np.arange(w, dtype=F32) + 0.5 - 0.5 * w) * (f.aspect / self.fpx)
        ii = -(np.arange(h, dtype=F32) + 0.5 - 0.5 * h) / self.fpx
        cx = np.broadcast_to(jj[None, :], (h, w)).reshape(-1)
        cy = np.broadcast_to(ii[:, None], (h, w)).reshape(-1)
        inv = 1.0 / np.sqrt(cx * cx + cy * cy + 1.0)
        self.cdir = (cx * inv).astype(F32), (cy * inv).astype(F32), inv.astype(F32)
        # quarter-resolution grid for the sun-shaft march
        q = 4 if h >= 120 else 2
        gi = np.arange(q // 2, h, q)
        gj = np.arange(q // 2, w, q)
        self.gq = q
        self.gidx = (gi[:, None] * w + gj[None, :]).reshape(-1)
        self.gshape = (gi.size, gj.size)
        b = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=F32) / 16.0
        self.gjit = np.tile(b, (gi.size // 4 + 1, gj.size // 4 + 1))[: gi.size, : gj.size].reshape(-1)
        # dust motes (positions in a camera-following box, period ZP along the nave)
        rng = np.random.default_rng(self.seed + 77)
        n = 520
        self.dust = dict(
            x=rng.uniform(-0.95, 0.95, n).astype(F32),
            y=rng.uniform(0.25, 4.4, n).astype(F32),
            z=rng.uniform(0.0, 6.0, n).astype(F32),
            ph=rng.uniform(0, math.tau, n).astype(F32),
            sp=rng.uniform(0.6, 1.4, n).astype(F32),
        )
        self.buf_glow = np.zeros((h, w), dtype=F32)

    # ----------------------------------------------------------------- camera
    def camera(self, t):
        z = -self.SPEED * t
        x = 0.24 * math.sin(math.tau * t / 23.0) + 0.05 * math.sin(math.tau * t / 7.3)
        y = 1.02 + 0.05 * math.sin(math.tau * t / 11.0)
        lt = t % self.DURATION
        up = float(mx.envelope(lt, 13.0, 23.5, 3.5, 4.5))
        side = float(mx.envelope(lt, 24.5, 33.5, 2.8, 3.2))
        pitch = 0.055 + 0.50 * up + 0.025 * math.sin(math.tau * t / 13.0)
        yaw = 0.09 * math.sin(math.tau * t / 19.0) - 0.42 * side
        roll = 0.012 * math.sin(math.tau * t / 9.0)
        fwd = np.array([-math.sin(yaw) * math.cos(pitch), math.sin(pitch), -math.cos(yaw) * math.cos(pitch)], F32)
        right = mx.normalize(np.cross(fwd, np.array([0, 1, 0], F32)))
        upv = np.cross(right, fwd)
        cr, sr = math.cos(roll), math.sin(roll)
        right, upv = right * cr + upv * sr, upv * cr - right * sr
        return np.array([x, y, z], F32), right.astype(F32), upv.astype(F32), fwd

    # ------------------------------------------------------------------ light
    def sun_light(self, px, py, pz, t, flash=0.0):
        """Direct sun reaching points (px,py,pz) through the south clerestory."""
        s = (W - px) / SUN[0]
        qy = py + s * SUN[1]
        qz = pz + s * SUN[2]
        bay = np.floor(qz / L)
        dzl = qz - (bay + 0.5) * L
        ok = (s > 0.0) & (qy > Y_SILL) & (qy < YWS + 0.5)
        g = lancet_mask(dzl, qy) & ok
        cloud = nz.value2(qz * 0.21 + t * 0.055, t * 0.07 + 3.0, seed=self.seed + 5)
        sun = mx.smoothstep(0.30, 0.62, cloud)
        return g * (sun * 0.92 + 0.08 + flash)

    def flash(self, f, t):
        bar = f.bar
        if bar is None or not bar.active:
            return 0.0
        p = bar.progress
        strokes = 0.0
        for c, a in ((0.12, 1.0), (0.17, 0.55), (0.43, 0.8), (0.47, 1.0), (0.71, 0.6)):
            strokes += a * math.exp(-((p - c) / 0.018) ** 2)
        flick = 0.65 + 0.35 * float(nz.value1(t * 31.0, seed=9))
        return min(1.6, strokes * flick) * bar.strength

    # ------------------------------------------------------------------ trace
    def trace(self, o, dx, dy, dz, z_end):
        ox, oy, oz = (float(v) for v in o)
        N = dx.size
        BIG = F32(1e6)
        sgn = np.where(dx >= 0, F32(1.0), F32(-1.0))
        adx = np.maximum(np.abs(dx), F32(1e-5))
        sox = sgn * ox
        t_side = (W - sox) / adx
        y_side = oy + dy * t_side
        down = dy < -1e-5
        t_floor = np.where(down, -oy / np.where(down, dy, F32(-1.0)), BIG)
        th = np.full(N, BIG, dtype=F32)
        kind = np.zeros(N, dtype=np.int8)
        aux = np.zeros(N, dtype=np.int8)   # which circle / which side bits

        floor = down & (t_floor <= t_side)
        th[floor] = t_floor[floor]
        kind[floor] = K_FLOOR
        wall = ~floor & (y_side <= YS)
        th[wall] = t_side[wall]
        kind[wall] = K_WALL
        # ---------------------------------------------------------- vault
        vi = np.nonzero(~floor & ~wall)[0]
        if vi.size:
            vx, vy, vz = dx[vi], dy[vi], dz[vi]
            ta = circle_exit(ox, oy, vx, vy, CL, YS, RL)
            tb = circle_exit(ox, oy, vx, vy, -CL, YS, RL)
            tl = np.minimum(ta, tb)
            pz = oz + vz * tl
            py = oy + vy * tl
            bay = np.floor(pz / L)
            zc = (bay + 0.5) * L
            in_t = py < h_trans(pz - zc) - 1e-4
            tt1 = circle_exit(oz, oy, vz, vy, zc + CT, YS, RT)
            tt2 = circle_exit(oz, oy, vz, vy, zc - CT, YS, RT)
            ttr = np.minimum(tt1, tt2)
            ts = t_side[vi]
            lunette = in_t & (ts < ttr)
            trans = in_t & ~lunette
            tv = np.where(lunette, ts, np.where(trans, ttr, tl))
            kv = np.where(lunette, K_LUNETTE, np.where(trans, K_VAULTT, K_VAULTL)).astype(np.int8)
            av = np.where(trans, (tt1 < tt2), (ta < tb)).astype(np.int8)
            th[vi] = tv
            kind[vi] = kv
            aux[vi] = av
        # ------------------------------------------- piers & vaulting shafts
        band_t = (W - RP - sox) / adx
        pi_ = np.nonzero((oy + dy * band_t < YS) & (band_t < th))[0]
        self._pier_hits(pi_, ox, oy, oz, dx, dy, dz, sgn, th, kind, aux)
        # ------------------------------------------------- arcade openings
        wi = np.nonzero(kind == K_WALL)[0]
        if wi.size:
            tw = th[wi]
            u = np.mod(oz + dz[wi] * tw, L)
            v = oy + dy[wi] * tw
            d_arc = arch_sdf(u - 0.5 * L, v, SA, Y_CAP, RA)
            opening = d_arc < 0.0
            q = L * 0.25
            ut = np.mod(u, q) - 0.5 * q
            st = 0.5 * q - 0.028
            d_tri = np.maximum(arch_sdf(ut, v, st, Y_T0 + 0.20, 2.0 * st), Y_T0 + 0.03 - v)
            trif = (d_tri < 0.0) & (v > Y_T0) & (v < Y_T1) & (np.abs(u - 0.5 * L) < 0.5 * L - 0.07)
            kind[wi[trif]] = K_TRIF
            oi = wi[opening]
            if oi.size:
                self._through_arcade(oi, ox, oy, oz, dx, dy, dz, sgn, adx, sox, t_floor, th, kind)
        # ------------------------------------------------------- apse wall
        back = dz < -1e-5
        t_end = np.where(back, (z_end - oz) / np.where(back, dz, F32(-1.0)), BIG)
        e = back & (t_end < th)
        th[e] = t_end[e]
        kind[e] = K_END
        return th, kind, aux, sgn

    def _pier_hits(self, idx, ox, oy, oz, dx, dy, dz, sgn, th, kind, aux):
        if idx.size == 0:
            return
        px_, py_, pz_ = dx[idx], dy[idx], dz[idx]
        sg = sgn[idx]
        best = th[idx].copy()
        bk = kind[idx].copy()
        dirz = np.where(pz_ >= 0, 1.0, -1.0)
        for (xc_abs, r, y0, y1, kk) in ((W, RP, 0.0, Y_CAP, K_PIER), (XS, RS, 0.0, YS, K_SHAFT)):
            xc = sg * xc_abs
            tb = np.abs((xc_abs - r) - sg * ox) / np.maximum(np.abs(px_), 1e-5)
            zb = oz + pz_ * tb
            ka = np.round(zb / L)
            for k in (ka, ka + dirz):
                tc = circle_entry(ox, oz, px_, pz_, xc, k * L, r)
                yc = oy + py_ * tc
                ok = (tc < best) & (yc >= y0) & (yc <= y1)
                best = np.where(ok, tc, best)
                bk = np.where(ok, kk, bk)
        th[idx] = best
        kind[idx] = bk

    def _through_arcade(self, oi, ox, oy, oz, dx, dy, dz, sgn, adx, sox, t_floor, th, kind):
        """Rays entering an arcade opening: soffit of the thick wall, then the aisle."""
        tin = th[oi]
        a_ = adx[oi]
        t_back = (W + WT - sox[oi]) / a_
        # soffit: does the ray leave the opening prism inside the wall thickness?
        tb_ = t_back
        u_b = np.mod(oz + dz[oi] * tb_, L)
        # use the unwrapped position relative to the entry bay
        z_in = oz + dz[oi] * tin
        bay_in = np.floor(z_in / L)
        ub = (oz + dz[oi] * tb_) - bay_in * L
        vb = oy + dy[oi] * tb_
        d_b = arch_sdf(ub - 0.5 * L, vb, SA, Y_CAP, RA)
        soff = d_b > 0.0
        # approximate soffit hit: bisection on the segment [tin, t_back]
        si = np.nonzero(soff)[0]
        if si.size:
            lo = tin[si].copy()
            hi = tb_[si].copy()
            ii = oi[si]
            for _ in range(7):
                mid = 0.5 * (lo + hi)
                um = (oz + dz[ii] * mid) - bay_in[si] * L
                vm = oy + dy[ii] * mid
                inside = arch_sdf(um - 0.5 * L, vm, SA, Y_CAP, RA) < 0.0
                lo = np.where(inside, mid, lo)
                hi = np.where(inside, hi, mid)
            th[ii] = hi
            kind[ii] = K_SOFFIT
        ai = oi[~soff]
        if ai.size == 0:
            return
        t_out = (XA - sox[ai]) / adx[ai]
        tf = t_floor[ai]
        fl = tf < t_out
        upw = dy[ai] > 1e-5
        t_ac = np.where(upw, (Y_AV - oy) / np.where(upw, dy[ai], 1.0), np.inf)
        ce = ~fl & (t_ac < t_out)
        th[ai] = np.where(fl, tf, np.where(ce, t_ac, t_out))
        kind[ai] = np.where(fl, K_AFLOOR, np.where(ce, K_ACEIL, K_AWALL)).astype(np.int8)

    # ------------------------------------------------------------------ shade
    def shade(self, f, t, o, dx, dy, dz, th, kind, aux, sgn, z_end, flash):
        ox, oy, oz = (float(v) for v in o)
        N = dx.size
        lum = np.zeros(N, dtype=F32)
        px = ox + dx * th
        py = oy + dy * th
        pz = oz + dz * th
        k2 = self.fpx
        amb_flash = 0.32 * flash

        def lw(idx, cosv):
            """world half-width of a LINE_PX line at these pixels."""
            return LINE_PX * th[idx] / k2 / np.maximum(np.abs(cosv), 0.22)

        def line(d, hw):
            return np.clip(1.0 - np.abs(d) / hw, 0.0, 1.0)

        def amb(y):
            return 0.050 + 0.13 * mx.smoothstep(0.3, 4.6, y) + amb_flash

        # ------------------------------------------------------------ floors
        for kk in (K_FLOOR, K_AFLOOR):
            i = np.nonzero(kind == kk)[0]
            if not i.size:
                continue
            x, z = px[i], pz[i]
            ix = np.floor(x / TILE)
            iz = np.floor(z / TILE)
            chk = (ix + iz).astype(np.int64) & 1
            alb = np.where(chk == 1, 0.30, 0.075)
            vein = nz.fbm2(x * 2.3, z * 2.3, octaves=2, seed=3)
            alb = alb * (0.85 + 0.3 * vein)
            fx = x / TILE - ix
            fz = z / TILE - iz
            dj = np.minimum(np.minimum(fx, 1 - fx), np.minimum(fz, 1 - fz)) * TILE
            hw = lw(i, dy[i])
            sunl = self.sun_light(x, F32(0.0), z, t, flash)
            light = amb(F32(0.0)) * 1.4 + 0.95 * sunl * SUN[1] + self._pools(x, z, t)
            if kk == K_AFLOOR:
                light = light * 0.55 + self._aisle_glow(x, z, sgn[i]) * 0.5
            v = alb * light + 0.10 * line(dj, hw) * light
            lum[i] = v
        # ------------------------------------------------- lower walls
        i = np.nonzero(kind == K_WALL)[0]
        if i.size:
            u = np.mod(pz[i], L)
            v = py[i]
            hw = lw(i, dx[i])
            d_arc = arch_sdf(u - 0.5 * L, v, SA, Y_CAP, RA)
            q = L * 0.25
            ut = np.mod(u, q) - 0.5 * q
            st = 0.5 * q - 0.028
            d_tri = np.maximum(arch_sdf(ut, v, st, Y_T0 + 0.20, 2.0 * st), Y_T0 + 0.03 - v)
            in_band = (v > Y_T0 - 0.02) & (v < Y_T1 + 0.02)
            ln = np.maximum(line(d_arc, hw) * 1.0, line(d_arc - 0.055, hw) * 0.75 * (v > Y_CAP - 0.25))
            ln = np.maximum(ln, line(v - Y_SC1, hw) * 0.9)
            ln = np.maximum(ln, line(v - Y_SC2, hw) * 0.9)
            ln = np.maximum(ln, line(v - Y_BASE, hw) * 0.5)
            ln = np.maximum(ln, line(d_tri, hw) * 0.75 * in_band)
            nx = -sgn[i]
            side = np.where(nx > 0, 0.16, 0.07)
            sunl = self.sun_light(px[i], v, pz[i], t, flash) * np.maximum(nx * SUN[0], 0.0)
            base = 0.42 * (amb(v) + side * mx.smoothstep(1.0, 3.0, v) + 0.9 * sunl)
            lum[i] = base + ln * (0.30 + 0.9 * (amb(v) + side))
        # ---------------------------------------------------- soffits
        i = np.nonzero(kind == K_SOFFIT)[0]
        if i.size:
            v = py[i]
            lum[i] = 0.30 * amb(v) + 0.05
        # ------------------------------------------------- triforium
        i = np.nonzero(kind == K_TRIF)[0]
        if i.size:
            lum[i] = 0.018 + amb_flash * 0.5
        # ---------------------------------------------------- aisles
        i = np.nonzero(kind == K_ACEIL)[0]
        if i.size:
            u = np.mod(pz[i], L)
            hw = lw(i, dy[i])
            rib = line(np.minimum(u, L - u), hw)
            lum[i] = 0.05 + 0.16 * rib + amb_flash * 0.5
        i = np.nonzero(kind == K_AWALL)[0]
        if i.size:
            u = np.mod(pz[i], L) - 0.5 * L
            v = py[i]
            hw = lw(i, dx[i])
            d = np.maximum(arch_sdf(u, v, SAW, Y_AWS, RAW), Y_AW0 - v)
            glass = d < 0.0
            mull = np.abs(u) < 0.018
            sunny = np.where(sgn[i] > 0, 1.0, 0.55)
            pane = 0.75 + 0.25 * nz.value2(u * 14.0, v * 9.0, seed=4)
            g = (0.95 * sunny * pane + 1.2 * flash) * glass * ~mull
            frame = line(d, hw)
            lum[i] = np.maximum(g, 0.06 + 0.25 * frame)
        # ------------------------------------------------------ vaults
        for kk in (K_VAULTL, K_VAULTT):
            i = np.nonzero(kind == kk)[0]
            if not i.size:
                continue
            x, y, z = px[i], py[i], pz[i]
            if kk == K_VAULTL:
                cxx = np.where(aux[i] == 1, CL, -CL)
                nxv = (cxx - x) / RL
                nyv = (YS - y) / RL
                nzv = np.zeros_like(x)
            else:
                bay = np.floor(z / L)
                zc = (bay + 0.5) * L
                czz = np.where(aux[i] == 1, zc + CT, zc - CT)
                nxv = np.zeros_like(x)
                nyv = (YS - y) / RT
                nzv = (czz - z) / RT
            cosv = dx[i] * nxv + dy[i] * nyv + dz[i] * nzv
            hw = lw(i, cosv)
            bay = np.floor(z / L)
            dzl = z - (bay + 0.5) * L
            # rib distances
            d_tr = 0.5 * L - np.abs(dzl)                      # transverse rib at bay ends
            ht = h_trans(dzl)
            slope = (np.abs(dzl) + CT) / np.maximum(ht - YS, 0.05)
            d_gr = np.abs(y - ht) / np.sqrt(1.0 + slope * slope)   # groin (diagonal rib)
            d_ridge = np.abs(x)
            d_tridge = np.where(kk == K_VAULTT, np.abs(dzl), 9.0)
            d_wall = np.where(kk == K_VAULTT, W - np.abs(x), 9.0)  # wall rib (formeret)
            rib = np.maximum.reduce([
                line(d_tr, hw * 1.6), line(d_gr, hw * 1.35), line(d_ridge, hw) * 0.7,
                line(d_tridge, hw) * 0.6, line(d_wall, hw * 1.2) * 0.9,
            ])
            shadow = np.maximum(line(d_tr - hw * 2.2, hw), line(d_gr - hw * 2.0, hw))
            boss = np.sqrt(x * x + dzl * dzl) < 0.065
            light = amb(y) * 1.25 + 0.10 * np.abs(nxv) + 0.05 * flash
            web = 0.48 * light * (1.0 - 0.45 * shadow)
            lum[i] = web + rib * (0.28 + 1.6 * light) + boss * 0.6
        # ----------------------------------------------- clerestory wall
        i = np.nonzero(kind == K_LUNETTE)[0]
        if i.size:
            z, v = pz[i], py[i]
            bay = np.floor(z / L)
            dzl = z - (bay + 0.5) * L
            hw = lw(i, dx[i])
            dg, dfr = clerestory(dzl, v)
            glass = dg < 0.0
            sunny = sgn[i] > 0
            cloud = nz.value2(z * 0.21 + t * 0.055, t * 0.07 + 3.0, seed=self.seed + 5)
            sun = mx.smoothstep(0.30, 0.62, cloud)
            pane = 0.72 + 0.28 * nz.value2(dzl * 22.0 + bay * 7.1, v * 13.0, seed=11)
            lead = line(np.minimum(np.abs(np.mod(dzl * 9.0 + v * 9.0, 1.0) - 0.5),
                                   np.abs(np.mod(dzl * 9.0 - v * 9.0, 1.0) - 0.5)) / 9.0 - 0.055, hw)
            gl = np.where(sunny, 0.55 + 0.75 * sun, 0.42) * pane * (1.0 - 0.35 * lead) + 1.6 * flash
            stone = 0.07 + 0.32 * line(dfr, hw) + 0.20 * line(dg, hw)
            hwr = h_trans(dzl)
            wr = line(hwr - v, hw * 1.3)
            lum[i] = np.where(glass, gl, np.maximum(stone, 0.75 * wr * (0.3 + amb(v) * 3)))
        # ------------------------------------------------ piers & shafts
        for kk in (K_PIER, K_SHAFT):
            i = np.nonzero(kind == kk)[0]
            if not i.size:
                continue
            x, y, z = px[i], py[i], pz[i]
            xc = sgn[i] * (W if kk == K_PIER else XS)
            zc = np.round(z / L) * L
            r = RP if kk == K_PIER else RS
            nxv = (x - xc) / r
            nzv = (z - zc) / r
            cosv = dx[i] * nxv + dz[i] * nzv
            ang = np.arctan2(nzv, nxv)
            flute = 0.5 + 0.5 * np.cos(ang * 8.0) if kk == K_PIER else 1.0
            sunl = self.sun_light(x, y, z, t, flash) * np.maximum(nxv * SUN[0] + nzv * SUN[2], 0.0)
            key = np.maximum(-nxv * sgn[i] * 0.55 + 0.25, 0.0) * mx.smoothstep(0.0, 2.6, y)
            rim = (1.0 - np.abs(cosv)) ** 3
            light = amb(y) + 0.20 * key + 1.0 * sunl
            base = 0.52 * light * (0.78 + 0.22 * flute) + 0.45 * rim * (amb(y) + 0.06)
            if kk == K_PIER:
                hw = LINE_PX * th[i] / k2
                cap = np.maximum.reduce([line(y - Y_CAP, hw), line(y - (Y_CAP - 0.09), hw) * 0.8,
                                         line(y - Y_BASE, hw) * 0.7, line(y - 0.03, hw) * 0.5])
                base = base + cap * (0.35 + 1.4 * light)
            lum[i] = base
        # ----------------------------------------------------------- apse
        i = np.nonzero(kind == K_END)[0]
        if i.size:
            x, y = px[i] - 0.0, py[i]
            r = np.sqrt(x * x + (y - Y_ROSE) ** 2)
            ang = np.arctan2(y - Y_ROSE, x)
            sec = np.abs(np.mod(ang * 12.0 / math.tau, 1.0) - 0.5)   # 0 at spoke
            rose = r < R_ROSE
            spoke = (sec > 0.43) & (r > 0.26) & (r < 0.70)
            rings = (np.abs(r - 0.26) < 0.035) | (np.abs(r - 0.70) < 0.04) | (np.abs(r - R_ROSE) < 0.06)
            fa = (np.mod(ang * 12.0 / math.tau, 1.0) - 0.5) / 12.0 * math.tau
            fx = r * np.cos(fa) - 0.91
            fy = r * np.sin(fa)
            foil = np.sqrt(fx * fx + fy * fy) < 0.17
            rose_glass = rose & ~spoke & ~rings & ((r < 0.70) | foil)
            lanc = np.zeros(i.size, dtype=bool)
            for cxl in (-0.62, 0.0, 0.62):
                lanc |= (arch_sdf(x - cxl, y, 0.17, 2.35, 0.30) < 0.0) & (y > 0.75)
            glow = 1.0 + 0.4 * nz.value1(t * 0.5, seed=2) + 2.0 * flash
            lum[i] = np.where(rose_glass, 2.4 * glow, np.where(lanc, 1.5 * glow, 0.035 + amb_flash))
        # ----------------------------------------------------------- fog
        fog = np.exp(-th / FOG_L)
        lum = lum * fog + 0.022 * (1.0 - fog) * (1.0 + 3.0 * flash)
        return lum

    def _pools(self, x, z, t):
        """Candle-light pools under the chandeliers (every 3rd bay)."""
        k = np.round((z / L - 1.5) / 3.0)
        zc = (3.0 * k + 1.5) * L
        d2 = x * x + (z - zc) ** 2
        fl = 0.85 + 0.15 * nz.value1(t * 6.0 + k * 3.1, seed=21)
        return 0.16 * np.exp(-d2 / 0.55) * fl

    def _aisle_glow(self, x, z, sg):
        u = np.mod(z, L) - 0.5 * L
        dxw = XA - np.abs(x)
        return 0.35 * np.exp(-(u * u) / 0.08 - dxw / 0.45) * np.where(sg > 0, 1.0, 0.6)

    # ------------------------------------------------------------- sprites
    def _project(self, P, o, right, upv, fwd, f):
        rel = P - o
        cx = rel @ right
        cy = rel @ upv
        cz = rel @ fwd
        vis = cz > 0.06
        inv = 1.0 / np.where(vis, cz, 1.0)
        sx = 0.5 * f.w + cx * inv * self.fpx / f.aspect
        sy = 0.5 * f.h - cy * inv * self.fpx
        dist = np.sqrt((rel * rel).sum(-1))
        return sx, sy, dist, vis

    def _depth_ok(self, sx, sy, dist, vis, depth, f):
        xi = np.clip(sx.astype(np.int64), 0, f.w - 1)
        yi = np.clip(sy.astype(np.int64), 0, f.h - 1)
        inside = vis & (sx >= 0) & (sx < f.w) & (sy >= 0) & (sy < f.h)
        return inside & (dist < depth[yi, xi] + 0.02)

    def sprites(self, f, t, o, right, upv, fwd, depth, flash, expo):
        glow = self.buf_glow
        glow.fill(0.0)
        oz = float(o[2])
        # ----------------------------------------------------- dust motes
        d = self.dust
        zp = 6.0
        rel = np.mod(oz - 0.35 - d["z"], zp)
        zz = oz - 0.35 - rel
        xx = d["x"] + 0.05 * np.sin(t * 0.31 * d["sp"] + d["ph"])
        yy = d["y"] + 0.10 * np.sin(t * 0.19 * d["sp"] + d["ph"] * 1.7) - 0.03 * t % 4.4
        yy = np.mod(yy - 0.25, 4.2) + 0.25
        P = np.stack([xx, yy, zz], -1).astype(F32)
        sx, sy, dist, vis = self._project(P, o, right, upv, fwd, f)
        ok = self._depth_ok(sx, sy, dist, vis, depth, f)
        lit = self.sun_light(xx, yy, zz, t, flash)
        tw = 0.6 + 0.4 * np.sin(t * 3.0 * d["sp"] + d["ph"] * 5.0)
        val = (0.03 + 1.15 * lit * tw) * np.exp(-dist / 7.0) * expo
        rs.splat_aa(f.lum, sx[ok], sy[ok], val[ok], mode="add")
        # ------------------------------------------------- chandeliers
        pts, vals = [], []
        flames, fvals = [], []
        kc = np.floor((oz / L - 1.5) / 3.0)
        for m in range(-6, 2):
            k = kc + m
            zc = (3.0 * k + 1.5) * L
            if not (oz - 16.0 < zc < oz + 1.0):
                continue
            ph = math.sin(t * 1.05 + k * 1.7)
            sw = 0.055 * ph
            piv = np.array([0.0, Y_APEX - 0.02, zc], F32)
            hang = Y_APEX - 2.30
            ccen = piv + hang * np.array([0.0, -math.cos(sw), math.sin(sw)], F32)
            # chain
            s = np.linspace(0.0, 1.0, 46, dtype=F32)[:, None]
            chain = piv[None, :] * (1 - s) + ccen[None, :] * s
            pts.append(chain)
            vals.append(np.full(chain.shape[0], 0.22, F32))
            # corona ring (tilted with the swing)
            a = np.linspace(0, math.tau, 64, endpoint=False, dtype=F32)
            ring = np.stack([0.34 * np.cos(a), 0.034 * np.sin(a * 6.0), 0.34 * np.sin(a)], -1)
            ring[:, 1] += ring[:, 2] * math.sin(sw)
            pts.append(ring + ccen)
            vals.append(np.full(64, 0.38, F32))
            # candles
            ac = np.linspace(0, math.tau, 10, endpoint=False, dtype=F32) + 0.3
            cand = np.stack([0.34 * np.cos(ac), np.full(10, 0.09, F32), 0.34 * np.sin(ac)], -1) + ccen
            flicker = 0.75 + 0.25 * nz.value1(t * 7.0 + np.arange(10) * 3.7 + k * 11.0, seed=13)
            flames.append(cand)
            fvals.append(flicker.astype(F32))
        # ----------------------------------------------------- censer
        kz = np.floor((oz / L) / 9.0)
        for m in (-1, 0):
            zc = (9.0 * (kz + m) + 0.5) * L
            if not (oz - 15.0 < zc < oz + 2.0):
                continue
            piv = np.array([0.0, Y_APEX - 0.05, zc], F32)
            rope = 3.35
            hist = np.linspace(0.0, 2.2, 40, dtype=F32)
            th_ = 0.78 * np.sin(math.tau * (t - hist) / 6.4)
            cpos = np.stack([np.zeros_like(th_), piv[1] - rope * np.cos(th_), zc + rope * np.sin(th_)], -1)
            # rope (current)
            s = np.linspace(0.0, 1.0, 60, dtype=F32)[:, None]
            pts.append(piv[None, :] * (1 - s) + cpos[0][None, :] * s)
            vals.append(np.full(60, 0.26, F32))
            # smoke trail: older positions rise and spread
            age = hist[1:]
            sm = cpos[1:].copy()
            sm[:, 1] += 0.22 * age + 0.05 * np.sin(age * 5.0 + t)
            sm[:, 0] += 0.12 * age * np.sin(age * 3.0 + t * 0.7)
            pts.append(sm)
            vals.append((0.26 * (1.0 - age / 2.3)).astype(F32))
            flames.append(cpos[:1])
            fvals.append(np.array([1.6 + 0.3 * math.sin(t * 9.0)], F32))
        if pts:
            P = np.concatenate(pts).astype(F32)
            V = np.concatenate(vals).astype(F32)
            sx, sy, dist, vis = self._project(P, o, right, upv, fwd, f)
            ok = self._depth_ok(sx, sy, dist, vis, depth, f)
            V = V * np.exp(-dist / FOG_L) * expo
            rs.splat_aa(f.lum, sx[ok], sy[ok], V[ok], mode="max")
        if flames:
            P = np.concatenate(flames).astype(F32)
            V = np.concatenate(fvals).astype(F32)
            sx, sy, dist, vis = self._project(P, o, right, upv, fwd, f)
            ok = self._depth_ok(sx, sy, dist, vis, depth, f)
            V = V * np.exp(-dist / (FOG_L * 1.4)) * min(1.0, t / 0.8)
            rs.splat_aa(glow, sx[ok], sy[ok], V[ok] * 6.0, mode="add")
            rs.splat_aa(f.lum, sx[ok], sy[ok], V[ok] * 1.3, mode="add")
        g = rs.blur(glow, 1.6)
        f.lum += g * 0.55

    # ------------------------------------------------------------- render
    def render(self, f, t):
        o, right, upv, fwd = self.camera(t)
        cx, cy, cz = self.cdir
        dx = cx * right[0] + cy * upv[0] + cz * fwd[0]
        dy = cx * right[1] + cy * upv[1] + cz * fwd[1]
        dz = cx * right[2] + cy * upv[2] + cz * fwd[2]
        z_end = float(o[2]) - D_END
        flash = self.flash(f, t)
        th, kind, aux, sgn = self.trace(o, dx, dy, dz, z_end)
        lum = self.shade(f, t, o, dx, dy, dz, th, kind, aux, sgn, z_end, flash)
        # ------------------------------------------------- sun shafts
        gi = self.gidx
        gdx, gdy, gdz = dx[gi], dy[gi], dz[gi]
        tmax = np.minimum(th[gi], 13.0)
        K = 10
        acc = np.zeros(gi.size, dtype=F32)
        ox, oy, oz = (float(v) for v in o)
        for k in range(K):
            tk = tmax * ((k + self.gjit) / K)
            lit = self.sun_light(ox + gdx * tk, oy + gdy * tk, oz + gdz * tk, t, flash)
            acc += lit * np.exp(-tk / (FOG_L * 0.8))
        acc *= tmax / K
        gh, gw = self.gshape
        q = self.gq
        sh = acc.reshape(gh, gw)
        sh = np.repeat(np.repeat(sh, q, axis=0), q, axis=1)[: f.h, : f.w]
        if sh.shape != (f.h, f.w):
            sh = np.pad(sh, ((0, f.h - sh.shape[0]), (0, f.w - sh.shape[1])), mode="edge")
        sh = rs.box_blur(sh, q // 2 + 1)
        expo = float(mx.smoothstep(0.6, 3.8, t))
        img = lum.reshape(f.h, f.w) * expo + sh * (0.095 + 0.10 * flash) * expo
        f.lum[:] = img
        depth = th.reshape(f.h, f.w)
        self.sprites(f, t, o, right, upv, fwd, depth, flash, expo)
        # inscription over the door of heaven
        lt = t % self.DURATION
        a = float(mx.envelope(lt, 5.0, 11.5, 1.5, 2.0))
        if a > 0.05 and f.rows >= 20:
            f.text(f.cols / 2.0, f.rows - 3, "T E R R I B I L I S   E S T   L O C U S   I S T E",
                   ink=0.25 + 0.55 * a, align="center")
