"""NAVIS -- Plate VII.  An endless gothic nave, photocopied.

Storyboard (DURATION 36 s, seamless loop: the dolly travels exactly 9 bays)
  0-2.6 s  (first start only) the print develops out of the black.
  always   the camera glides down the nave of a cathedral that never ends:
           arcade of pointed arches on clustered piers, glazed clerestory
           (two lancets + oculus per bay), triforium, quadripartite rib
           vault; the far end dissolves into luminous haze.  Sunlight from
           the south clerestory slants across the nave in blades of light
           onto the north arcade; lancet-shaped pools of sun lie on the pier
           bases and the floor; dust motes glitter only inside the beams.
           Cloud shadows drift along the clerestory (12/18/36 s periods), so
           beams wax and wane bay by bay.
  20-28 s  TERRIBILIS EST LOCUS ISTE (Gen. 28:17, the dedication text) rises
           on the dark floor.
  scan bar the copier lamp is the sun breaking through: the beams ignite,
           tighten to hard blades, the dust flares; it settles over ~2 s.

Technique ("tunnel mapping", no ray marching)
  * The camera only translates along the axis, so every pixel's ray slope is
    static.  Hits on z-invariant surfaces (floor, aisle ceiling, wall planes,
    the pointed barrel of the vault) have static depths, precomputed in
    setup; per frame only zeta = camera + depth changes, and periodic
    features are looked up modulo the bay.
  * Rays toward the walls are resolved each frame in closed form: arcade
    opening test on the wall plane, then the jamb plane / arch soffit
    (2-D ray-circle exits) inside the wall thickness, else the static aisle
    hit.  Silhouettes come from an id buffer (kind + element index).
  * Engraved lines keep a constant screen width: per-pixel screen
    footprints of the hit coordinates (shader "fwidth", precomputed by
    finite differences of static quantities, or s * d(slope) on planes
    facing the camera) set the line width, and periodic lines fade out
    before they alias.
  * Sun shafts are exact single scattering: a view ray maps to a straight
    line in the window plane (project along the sun), so the lit path length
    is the difference of a cumulative, cloud-weighted window-coverage
    function -- a per-frame cumsum table over the 9-bay super-period --
    weighted analytically by extinction and a near-camera fade.  A
    smoothstep turns it into hard xerox beams.
  * Sun on surfaces and dust: project the point along the sun into the
    window plane and look up a pre-rasterised tracery texture.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import mathx as mx
from ..engine import raster as rs
from ..engine.scene import Scene

F32 = np.float32
INF = 1.0e9

# ------------------------------------------------------------------ the church
# units: nave half-width W = 1 (~7 m).  zeta = distance down the nave axis.
W = 1.0
L = 1.0                       # bay (pier to pier)
T = 0.30                      # arcade wall thickness
A = 1.10                      # aisle width
XB = W + T                    # back face of the arcade wall
XA = XB + A                   # aisle outer wall
PZ = 0.15                     # pier half-length along the axis
SA = 0.5 * L - PZ             # arcade opening half-span
RA = 2.0 * SA                 # equilateral arcade arch
Y_CAP = 1.90                  # arcade capitals (springing)
Y_ARC = Y_CAP + SA * math.sqrt(3.0)
SXD = 0.075                   # vaulting shaft: projection into the nave
SZ = 0.07                     # vaulting shaft: half-width
Y_SC1 = 2.70                  # string course under the triforium
Y_T0, Y_T1 = 2.76, 3.24       # triforium band
Y_SC2 = 3.34                  # clerestory sill course
YS = 4.10                     # vault springing
RV = 2.0 * W                  # equilateral pointed barrel
CV = RV - W
Y_APEX = YS + math.sqrt(RV * RV - CV * CV)
YA = 2.64                     # aisle vault (flat, ribbed)
# clerestory window: two lancets and an oculus under a pointed head
CW, Y_W0, Y_WS = 0.30, 3.44, 4.30          # half-span, sill, springing of the head
RW = 2.0 * CW
CLX, SL, RLW = 0.15, 0.112, 0.224         # sub-lancets
Y_OC, R_OC = 4.63, 0.105                   # oculus
Y_WT = Y_WS + 0.20                          # top of the lancets (shaft prisms)
RF = 1.25                                   # formeret (wall rib) radius
# aisle windows
AW_S, AW_0, AW_SP = 0.15, 0.80, 2.00
# sunlight: direction the light travels (x, y, zeta)
_LD = np.array([-0.40, -0.78, -0.48])
_LD = _LD / np.linalg.norm(_LD)
LX, LY, LZ = (float(v) for v in _LD)

K_FAR, K_FLOOR, K_VAULT, K_WALL, K_SHN, K_SHW, K_JAMB, K_SOFF, K_AFLOOR, K_ACEIL, K_AWALL = range(11)


def _arch_sdf(a, v, s, ys, r):
    """Approx. signed distance to a pointed-arch opening (negative inside).
    ``a`` = |offset from the arch axis|, half-span ``s``, springing ``ys``,
    arc radius ``r`` (>= s)."""
    arc = np.sqrt((a + (r - s)) ** 2 + np.maximum(v - ys, 0.0) ** 2) - r
    return np.where(v < ys, a - s, arc)


def _window_sdf(du, v):
    """(glass, head) signed distances of a clerestory window; du = offset from
    the bay centre, v = height."""
    a1 = np.abs(du - CLX)
    a2 = np.abs(du + CLX)
    lan = np.minimum(_arch_sdf(a1, v, SL, Y_WS, RLW), _arch_sdf(a2, v, SL, Y_WS, RLW))
    lan = np.maximum(lan, Y_W0 - v)
    oc = np.sqrt(du * du + (v - Y_OC) ** 2) - R_OC
    glass = np.minimum(lan, oc)
    head = np.maximum(_arch_sdf(np.abs(du), v, CW, Y_WS, RW), Y_W0 - 0.04 - v)
    return glass, head


def _fwidth(q):
    """Screen footprint of a quantity sampled on an (h+1, w+1) grid."""
    return (np.abs(q[:-1, 1:] - q[:-1, :-1]) + np.abs(q[1:, :-1] - q[:-1, :-1])).astype(F32)


def _ln(d, fw, k=0.85):
    """Engraved line: d = distance to the line (world), fw = world size of a pixel."""
    return np.clip(1.0 - d / (fw * k + 1e-7), 0.0, 1.0)


def _per(c, p):
    """Distance from c to the nearest multiple of p."""
    r = np.mod(c, p)
    return np.minimum(r, p - r)


def _fade(p, fw, lo=2.5, hi=7.0):
    """Fade periodic lines of spacing p before they alias."""
    return np.clip((p / (fw + 1e-7) - lo) / (hi - lo), 0.0, 1.0)


class Plate(Scene):
    NAME = "navis"
    PLATE = "VII"
    TITLE = "NAVIS"
    SUBTITLE = "ecclesia sine fine"
    DURATION = 36.0
    SX, SY = 2, 4
    XEROX = {"vignette": 0.36, "grain": 0.045, "contrast": 1.2}

    CY = 1.25          # eye height
    OX = 0.15         # camera offset from the axis (toward the north arcade)
    PITCH = 0.04       # camera pitch (rad)
    FOCAL = 0.66       # focal length / buffer height
    VPY = 0.60         # principal point (fraction of height from the top)
    BAYS = 9           # bays travelled per loop
    SHAFTS = False     # vaulting shafts as solid boxes (else engraved on the wall)
    FOG = 6.5

    # ------------------------------------------------------------------ setup
    def setup(self, f):
        w, h = f.w, f.h
        fpx = self.FOCAL * h
        self.fpx = fpx
        asp = f.aspect
        th = self.PITCH
        cp, sp = math.cos(th), math.sin(th)
        jj = (np.arange(w + 1, dtype=np.float64) + 0.5 - 0.5 * w) * asp / fpx
        ii = -(np.arange(h + 1, dtype=np.float64) + 0.5 - self.VPY * h) / fpx
        XC, YC = np.meshgrid(jj, ii)
        dX = XC
        dY = YC * cp + sp
        dZ = np.maximum(-YC * sp + cp, 1e-4)
        MX = dX / dZ
        MY = dY / dZ
        CY = self.CY
        OX = self.OX
        AMX = np.maximum(np.abs(MX), 1e-6)
        SG = np.where(MX >= 0, 1.0, -1.0)

        def crop(q):
            return np.ascontiguousarray(q[:-1, :-1]).reshape(-1).astype(F32)

        g = {}
        g["mx"] = crop(MX)
        g["my"] = crop(MY)
        g["nrm"] = crop(np.sqrt(dX * dX + dY * dY + dZ * dZ) / dZ)
        g["sg"] = np.where(g["mx"] >= 0, F32(1.0), F32(-1.0))
        # x-planes (|x| = X0): s = X0/|mx|, y = CY + X0*my/|mx|
        g["fwz_x"] = _fwidth(1.0 / AMX).reshape(-1)
        g["fwy_x"] = _fwidth(MY / AMX).reshape(-1)
        g["xoff"] = (-g["sg"] * OX).astype(F32)     # plane X0 lies X0 + xoff ahead of the eye
        # z-planes at forward distance s: x = s*mx, y = CY + s*my
        g["fw_mx"] = _fwidth(MX).reshape(-1)
        g["fw_my"] = _fwidth(MY).reshape(-1)
        # floor
        down = MY < -1e-6
        SF = np.where(down, CY / np.where(down, -MY, 1.0), INF)
        g["s_fl"] = crop(SF)
        g["x_fl"] = crop(np.where(down, OX + SF * MX, 0.0))
        g["fwx_fl"] = _fwidth(np.where(down, SF * MX, 0.0)).reshape(-1)
        g["fwz_fl"] = _fwidth(np.where(down, SF, 0.0)).reshape(-1)
        # vault: exit of the pointed barrel (two circles)
        a = MX * MX + MY * MY
        sv = np.full_like(MX, INF)
        for cxv in (CV, -CV):
            b = -(cxv - OX) * MX + (CY - YS) * MY
            c = (cxv - OX) ** 2 + (CY - YS) ** 2 - RV * RV
            disc = np.maximum(b * b - a * c, 0.0)
            sv = np.minimum(sv, (-b + np.sqrt(disc)) / a)
        up = MY > 1e-6
        sv = np.where(up, sv, INF)
        XV = OX + sv * MX
        YV = CY + sv * MY
        g["s_v"] = crop(sv)
        g["x_v"] = crop(XV)
        g["y_v"] = crop(YV)
        g["fwx_v"] = _fwidth(np.where(up, XV, 0.0)).reshape(-1)
        g["fwy_v"] = _fwidth(np.where(up, YV, 0.0)).reshape(-1)
        g["fwz_v"] = _fwidth(np.where(up, sv, 0.0)).reshape(-1)
        # aisle ceiling
        SAC = np.where(up, (YA - CY) / np.where(up, MY, 1.0), INF)
        g["fwx_ac"] = _fwidth(np.where(up, SAC * MX, 0.0)).reshape(-1)
        DX = lambda X0: crop((X0 - SG * OX) / AMX)
        g["fwz_ac"] = _fwidth(np.where(up, SAC, 0.0)).reshape(-1)
        # planes along the walls
        sa = DX(W - SXD)
        sb = DX(W)
        sc = DX(XB)
        saw = DX(XA)
        my = g["my"]
        g["sa"], g["sb"], g["sc"], g["saw"] = sa, sb, sc, saw
        g["ya"] = CY + sa * my
        g["yb"] = CY + sb * my
        # aisle: what a ray meets once it has passed the arcade (static)
        s_ac = crop(SAC)
        s_ai = saw.copy()
        k_ai = np.full(s_ai.shape, K_AWALL, dtype=np.int8)
        m = s_ac < s_ai
        s_ai[m] = s_ac[m]
        k_ai[m] = K_ACEIL
        m = g["s_fl"] < s_ai
        s_ai[m] = g["s_fl"][m]
        k_ai[m] = K_AFLOOR
        g["s_ai"], g["k_ai"] = s_ai, k_ai
        # static classes
        s_fl = g["s_fl"]
        floor0 = s_fl <= sa
        vault0 = (~floor0) & (g["ya"] > YS)
        side = ~(floor0 | vault0)
        g["side"] = np.nonzero(side)[0]
        s0 = np.where(floor0, s_fl, np.where(vault0, g["s_v"], F32(0.0))).astype(F32)
        k0 = np.where(floor0, K_FLOOR, np.where(vault0, K_VAULT, K_WALL)).astype(np.int8)
        g["s0"], g["k0"] = s0, k0
        # sun shafts: the view ray maps to a line in the window plane
        qy0 = CY - (OX - W) * LY / LX
        qyd = g["my"] - g["mx"] * (LY / LX)
        with np.errstate(divide="ignore", invalid="ignore"):
            s1 = (Y_W0 - qy0) / qyd
            s2 = (Y_WT - qy0) / qyd
        lo = np.where(np.abs(qyd) > 1e-6, np.minimum(s1, s2), 0.0)
        hi = np.where(np.abs(qyd) > 1e-6, np.maximum(s1, s2), INF)
        g["sh_a"] = np.maximum(lo, 0.0).astype(F32)
        g["sh_b"] = np.minimum(hi, sb).astype(F32)
        g["sh_qz0"] = F32(-(OX - W) * LZ / LX)
        g["sh_qzd"] = (1.0 - g["mx"] * (LZ / LX)).astype(F32)
        g["sh_idx"] = np.nonzero(g["sh_b"] > g["sh_a"] + 1e-4)[0]
        # luminous haze: brighter toward the vanishing point
        r2 = g["mx"] ** 2 + g["my"] ** 2
        g["haze"] = (0.04 + 0.34 * np.exp(-r2 / 0.010) + 0.07 * np.exp(-r2 / 0.12)).astype(F32)
        self.g = g
        # window-glass lookup texture over (du, v)
        nu, nv = 96, 192
        self.tex_v0, self.tex_v1 = Y_W0 - 0.05, Y_OC + R_OC + 0.05
        du = (np.arange(nu) + 0.5) / nu - 0.5
        vv = self.tex_v0 + (np.arange(nv) + 0.5) / nv * (self.tex_v1 - self.tex_v0)
        gl, _ = _window_sdf(du[None, :], vv[:, None])
        self.tex = np.clip(0.5 - gl / 0.012, 0.0, 1.0).astype(F32).reshape(-1)
        self.tex_n = (nu, nv)
        self.SUPER = float(self.BAYS * L)
        rng = np.random.default_rng(self.seed + 77)
        n = 1100
        self.mote = dict(
            x=rng.uniform(-0.95, 0.95, n).astype(F32), y=rng.uniform(0.15, 4.3, n).astype(F32),
            z=rng.uniform(0.0, self.SUPER, n).astype(F32),
            k1=rng.integers(1, 4, n).astype(F32), k2=rng.integers(1, 4, n).astype(F32),
            p1=rng.uniform(0, math.tau, n).astype(F32), p2=rng.uniform(0, math.tau, n).astype(F32),
            kt=rng.integers(18, 70, n).astype(F32), pt=rng.uniform(0, math.tau, n).astype(F32),
            b=rng.uniform(0.5, 1.0, n).astype(F32))
        self._flare_lvl, self._flare_t = 0.0, -1e9
        self.tab_z = ((np.arange(self.BAYS * 160) + 0.5) * (self.SUPER / (self.BAYS * 160))).astype(F32)

    # ------------------------------------------------------------ helpers
    def glass_at(self, qz, qy):
        """Window-glass coverage at window-plane coords (zeta, y)."""
        nu, nv = self.tex_n
        iu = (np.mod(qz, L) * (nu / L)).astype(np.int32)
        np.clip(iu, 0, nu - 1, out=iu)
        fv = (qy - self.tex_v0) * (nv / (self.tex_v1 - self.tex_v0))
        ok = (fv >= 0) & (fv < nv)
        iv = np.clip(fv, 0, nv - 1).astype(np.int32)
        return np.where(ok, self.tex[iv * nu + iu], F32(0.0))

    def sun_on(self, x, y, z):
        """Direct sun reaching surface points through the south clerestory."""
        sgm = (x - W) * (1.0 / LX)
        qy = y - sgm * LY
        qz = z - sgm * LZ
        return self.glass_at(qz, qy) * self.cloud(qz)

    def cloud(self, qz):
        """Sunlight let through by the passing clouds (periodic: 9 bays x 36 s)."""
        u = math.tau * self._t / self.DURATION
        c = (0.50 + 0.30 * np.sin(math.tau * qz / 4.5 + u) + 0.22 * np.sin(math.tau * qz / 3.0 - 2 * u + 1.7)
             + 0.14 * np.sin(math.tau * qz / 2.25 + 3 * u + 0.4))
        c = np.clip((c - 0.52) / 0.30, 0.0, 1.0)
        c = c * c * (3.0 - 2.0 * c) * 0.92 + 0.08
        fl = self._flare
        return (c + (1.0 - c) * (0.10 * fl)) * (self._sun * (1.0 + 0.35 * fl))

    def build_table(self):
        """Cumulative, cloud-weighted lancet cross-section along the window
        plane over one super-period (lets the shaft integral stay exact)."""
        n = self.tab_z.size
        wgt = self._inwin(self.tab_z) * self.cloud(self.tab_z).astype(F32)
        cum = np.empty(n + 1, dtype=np.float64)
        cum[0] = 0.0
        np.cumsum(wgt * (self.SUPER / n), out=cum[1:])
        self.tab_cum = cum.astype(F32)
        self.tab_x = np.linspace(0.0, self.SUPER, n + 1).astype(F32)

    def _cumw(self, z):
        P = self.SUPER
        k = np.floor(z / P)
        return k * self.tab_cum[-1] + np.interp(z - k * P, self.tab_x, self.tab_cum).astype(F32)

    # ------------------------------------------------------------------ cast
    def cast(self, zc):
        g = self.g
        s = g["s0"].copy()
        kind = g["k0"].copy()
        elem = np.zeros(s.shape, dtype=np.int32)
        i = g["side"]
        my = g["my"][i]
        sa, sb, sc = g["sa"][i], g["sb"][i], g["sc"][i]
        za = zc + sa
        e = np.mod(za + SZ, L)
        if self.SHAFTS:
            in_n = e < 2.0 * SZ
            sw = sa + (L - e)
            yw = self.CY + sw * my
            hit_w = (~in_n) & (sw < sb) & (yw <= YS)
        else:
            in_n = np.zeros(e.shape, dtype=bool)
            hit_w = in_n
            sw = sa
        yb = g["yb"][i]
        low = yb <= YS
        zb = zc + sb
        zj = np.mod(zb, L) - 0.5 * L
        aj = np.abs(zj)
        open_ = low & (aj < SA) & ((yb <= Y_CAP) | ((aj + SA) ** 2 + (yb - Y_CAP) ** 2 < RA * RA))
        open_ &= ~(in_n | hit_w)
        ss = np.where(in_n, sa, np.where(hit_w, sw, np.where(low, sb, g["s_v"][i])))
        kk = np.where(in_n, K_SHN, np.where(hit_w, K_SHW, np.where(low, K_WALL, K_VAULT))).astype(np.int8)
        el = np.floor((za + SZ) / L).astype(np.int32) + hit_w
        oi = np.nonzero(open_)[0]
        if oi.size:
            myo = my[oi]
            zjo = zj[oi]
            ybo = yb[oi]
            sbo = sb[oi]
            sj = sbo + (SA - zjo)
            jv = (self.CY + sj * myo) <= Y_CAP
            aq = 1.0 + myo * myo
            dyc = ybo - Y_CAP
            cc0 = dyc * dyc - RA * RA
            la = np.full(oi.size, INF, dtype=F32)
            for cz in (-SA, SA):
                dz_ = zjo - cz
                b = dz_ + myo * dyc
                c = dz_ * dz_ + cc0
                la = np.minimum(la, (-b + np.sqrt(np.maximum(b * b - aq * c, 0.0))) / aq)
            av = (ybo + la * myo) >= Y_CAP
            s_arc = np.where(av, sbo + la, INF)
            s_jb = np.where(jv, sj, INF)
            sx = np.minimum(s_jb, s_arc)
            inslab = sx < sc[oi]
            isj = inslab & (s_jb <= s_arc)
            ii = i[oi]
            ss[oi] = np.where(inslab, sx, g["s_ai"][ii])
            kk[oi] = np.where(isj, K_JAMB, np.where(inslab, K_SOFF, g["k_ai"][ii]))
            el[oi] = np.floor((zc + sx) / L + 0.5).astype(np.int32)
        # the floor wins wherever it is nearer
        sf = g["s_fl"][i]
        fl = sf < ss
        ss = np.where(fl, sf, ss)
        xf = np.abs(g["x_fl"][i])
        kk = np.where(fl, np.where(xf > W, K_AFLOOR, K_FLOOR), kk).astype(np.int8)
        s[i] = ss
        kind[i] = kk
        elem[i] = el
        s = np.minimum(s, F32(400.0))
        return s, kind, elem

    # ------------------------------------------------------------------ shade
    def shade(self, zc, s, kind):
        g = self.g
        CY = self.CY
        lum = np.zeros(s.shape, dtype=F32)
        mxa, mya = g["mx"], g["my"]

        def amb(y):
            return 0.022 + 0.035 * np.clip(y / Y_APEX, 0.0, 1.0)

        # --------------------------------------------------------- floors
        for kf in (K_FLOOR, K_AFLOOR):
            i = np.nonzero(kind == kf)[0]
            if not i.size:
                continue
            x = g["x_fl"][i]
            z = zc + g["s_fl"][i]
            fwx = g["fwx_fl"][i]
            fwz = g["fwz_fl"][i]
            jx = _ln(_per(x, 0.5), fwx) * _fade(0.5, fwx, 3.0, 8.0)
            jz = _ln(_per(z, 0.5), fwz) * _fade(0.5, fwz, 4.0, 12.0) * 0.30
            joint = np.maximum(jx, jz)
            if kf == K_FLOOR:
                sun = self.sun_on(x, F32(0.0), z)
                base = 0.02 + 0.72 * sun
                lum[i] = base + joint * (0.42 + 0.15 * sun)
            else:
                lum[i] = 0.01 + 0.10 * joint
        # --------------------------------------------------------- walls
        i = np.nonzero(kind == K_WALL)[0]
        if i.size:
            y = CY + g["sb"][i] * mya[i]
            z = zc + g["sb"][i]
            xo = W + g["xoff"][i]
            fwz = g["fwz_x"][i] * xo
            fwy = g["fwy_x"][i] * xo
            du = np.mod(z, L) - 0.5 * L
            adu = np.abs(du)
            stone = amb(y)
            v = stone.copy()
            # arcade: hood mould
            d_arc = _arch_sdf(adu, y, SA, Y_CAP, RA)
            hood = _ln(np.abs(d_arc - 0.07), np.maximum(fwz, fwy)) * (y > Y_CAP - 0.2)
            capl = _ln(np.abs(y - Y_CAP), fwy) * (adu > SA)
            lines = np.maximum(hood * 0.55, capl * 0.5)
            uu = np.mod(z + 0.5 * L, L) - 0.5 * L
            shf = np.maximum(_ln(np.abs(np.abs(uu) - SZ), fwz, 1.0), _ln(np.abs(uu), fwz, 0.8) * 0.5)
            lines = np.maximum(lines, shf * (y < YS) * _fade(2 * SZ, fwz, 2.0, 5.0))
            lines = np.maximum(lines, _ln(np.abs(y - Y_SC1), fwy, 1.3))
            lines = np.maximum(lines, _ln(np.abs(y - Y_SC2), fwy, 1.3))
            lines = np.maximum(lines, _ln(np.abs(y - YS), fwy, 1.1) * 0.8)
            # triforium: four small arches per bay
            tb = (y > Y_T0) & (y < Y_T1)
            q = (L - 2 * SZ) / 4.0
            ut = np.mod(np.mod(z, L) - SZ, q) - 0.5 * q
            st = 0.5 * q - 0.022
            d_tr = np.maximum(_arch_sdf(np.abs(ut), y, st, Y_T1 - 0.17, 2.0 * st), Y_T0 + 0.02 - y)
            hole = tb & (d_tr < 0.0) & (adu < 0.5 * L - SZ)
            v = np.where(hole, F32(0.0), v)
            lines = np.maximum(lines, _ln(np.abs(d_tr), np.maximum(fwz, fwy)) * tb * 0.45 * _fade(q, fwz, 5.0, 12.0))
            # clerestory
            cb = y > Y_SC2
            if np.any(cb):
                gl, hd = _window_sdf(du, y)
                glass = cb & (gl < 0.0)
                right = g["sg"][i] > 0
                win = np.where(right, 0.30 + 1.10 * self.cloud(z), F32(0.30))
                v = np.where(glass, win, v)
                lines = np.maximum(lines, _ln(np.abs(hd), np.maximum(fwz, fwy)) * cb * 0.8)
                lines = np.maximum(lines, _ln(np.abs(gl), np.maximum(fwz, fwy)) * cb * (~glass) * 0.6 * _fade(0.3, fwz, 4.0, 10.0))
            lum[i] = v + lines * 0.85
        # ----------------------------------------------- vaulting shafts
        i = np.nonzero(kind == K_SHN)[0]
        if i.size:
            y = CY + g["sa"][i] * mya[i]
            fwy = g["fwy_x"][i] * (W - SXD + g["xoff"][i])
            v = amb(y) + 0.42
            ring = np.maximum(_ln(np.abs(y - Y_CAP), fwy), _ln(np.abs(y - Y_SC1), fwy))
            ring = np.maximum(ring, _ln(np.abs(y - YS), fwy))
            lum[i] = v + 0.5 * ring
        i = np.nonzero(kind == K_SHW)[0]
        if i.size:
            si = s[i]
            y = CY + si * mya[i]
            fwy = si * g["fw_my"][i]
            v = amb(y) + 0.62
            ring = np.maximum(_ln(np.abs(y - Y_CAP), fwy), _ln(np.abs(y - Y_SC1), fwy))
            lum[i] = v + 0.4 * ring
        # ------------------------------------------------- pier fronts
        i = np.nonzero(kind == K_JAMB)[0]
        if i.size:
            si = s[i]
            y = CY + si * mya[i]
            X = np.abs(self.OX + si * mxa[i])
            fwx = si * g["fw_mx"][i]
            fwy = si * g["fw_my"][i]
            col = _ln(_per(X - W - 0.10, 0.20), fwx) * _fade(0.20, fwx, 4.0, 10.0)
            cap = np.maximum(_ln(np.abs(y - Y_CAP), fwy), _ln(np.abs(y - (Y_CAP - 0.09)), fwy) * 0.8)
            base = np.maximum(_ln(np.abs(y - 0.16), fwy), _ln(np.abs(y - 0.30), fwy) * 0.6)
            v = amb(y) + 0.025
            sun = self.sun_on(self.OX + si * mxa[i], y, zc + si) * (g["sg"][i] < 0)
            lum[i] = v + 0.9 * sun + 0.50 * np.maximum(cap, base)
        i = np.nonzero(kind == K_SOFF)[0]
        if i.size:
            lum[i] = 0.02
        # ------------------------------------------------------- aisles
        i = np.nonzero(kind == K_AWALL)[0]
        if i.size:
            y = CY + g["saw"][i] * mya[i]
            z = zc + g["saw"][i]
            du = np.abs(np.mod(z, L) - 0.5 * L)
            d = np.maximum(_arch_sdf(du, y, AW_S, AW_SP, 2 * AW_S), AW_0 - y)
            right = g["sg"][i] > 0
            glass = d < 0.0
            mull = np.abs(np.mod(z, L) - 0.5 * L) < 0.012
            fw = (g["fwz_x"][i] + g["fwy_x"][i]) * (XA + g["xoff"][i])
            fr = _ln(np.abs(d), fw) * (y > AW_0 - 0.1)
            far = np.clip((g["saw"][i] - 1.5) / 2.0, 0.0, 1.0)
            gv = np.where(right, F32(0.30), F32(0.16)) * (0.35 + 0.65 * far)
            lum[i] = np.where(glass & ~mull, gv, F32(0.015)) + 0.55 * fr
        i = np.nonzero(kind == K_ACEIL)[0]
        if i.size:
            sac = (YA - CY) / mya[i]
            z = zc + sac
            fwz = g["fwz_ac"][i]
            rib = _ln(_per(z, L), fwz)
            lum[i] = 0.015 + 0.18 * rib
        # -------------------------------------------------------- vault
        i = np.nonzero(kind == K_VAULT)[0]
        if i.size:
            x = g["x_v"][i]
            y = g["y_v"][i]
            z = zc + g["s_v"][i]
            fwx, fwy, fwz = g["fwx_v"][i], g["fwy_v"][i], g["fwz_v"][i]
            u = np.mod(z, L)
            du = u - 0.5 * L
            ax = np.abs(x)
            fw = fwx + fwy + fwz
            near = _fade(2.0 * W, fwx, 12.0, 40.0)
            tr = _ln(np.minimum(u, L - u), fwz, 2.2) * _fade(L, fwz, 5.0, 14.0)
            # diagonal ribs: straight in plan
            dg1 = np.abs((u - 0.0) * 2 * W - (x + W) * L) / math.hypot(2 * W, L)
            dg2 = np.abs((u - 0.0) * 2 * W - (W - x) * L) / math.hypot(2 * W, L)
            dg = _ln(np.minimum(dg1, dg2), fwx + fwz, 1.1)
            ridge = _ln(ax, fwx, 0.9) * 0.6
            # formeret + clerestory heads rising into the lunettes
            fo = _ln(np.abs(_arch_sdf(np.abs(du), y, 0.5 * L - SZ, YS, RF)), fw, 1.0)
            gl, hd = _window_sdf(du, y)
            glass = (gl < 0.0) & (ax > 0.5)
            right = x > 0
            win = np.where(right, 0.30 + 1.10 * self.cloud(z), F32(0.30))
            side_web = ax / W > np.abs(du) / (0.5 * L)
            web = 0.03 + 0.03 * np.clip((y - YS) / (Y_APEX - YS), 0, 1) + 0.02 * side_web
            boss = np.sqrt(x * x + du * du) < 0.05
            ribs = np.maximum.reduce([tr, dg * 0.55 * near, ridge * near, fo * 0.6 * near, _ln(np.abs(hd), fw) * 0.5 * near])
            v = web + ribs * 1.0 + boss * 0.8
            lum[i] = np.where(glass, win, v)
        return lum

    # ---------------------------------------------------------------- edges
    def edges(self, s, kind, elem, h, w):
        idv = (kind.astype(np.int32) * 4096 + (elem & 4095)).reshape(h, w)
        sd = s.reshape(h, w)
        e = np.zeros((h, w), dtype=bool)
        d = idv[:, 1:] != idv[:, :-1]
        fr = sd[:, :-1] <= sd[:, 1:]
        e[:, :-1] |= d & fr
        e[:, 1:] |= d & ~fr
        d = idv[1:, :] != idv[:-1, :]
        fr = sd[:-1, :] <= sd[1:, :]
        e[:-1, :] |= d & fr
        e[1:, :] |= d & ~fr
        return e.reshape(-1)

    # ---------------------------------------------------------------- shafts
    def shafts(self, zc, s):
        g = self.g
        i = g["sh_idx"]
        sa = g["sh_a"][i]
        sb = np.minimum(g["sh_b"][i], s[i])
        ok = sb > sa
        qd = g["sh_qzd"][i]
        q0 = zc + g["sh_qz0"]
        za = q0 + sa * qd
        zb = q0 + sb * qd
        cov = self._cumw(zb) - self._cumw(za)
        dz = zb - za
        big = np.abs(dz) > 1e-4
        frac = np.where(big, cov / np.where(big, dz, 1.0), self._inwin(za) * self.cloud(za))
        lam = self.FOG * 0.8
        nrm = g["nrm"][i]
        a1 = nrm / lam
        a2 = a1 + 1.0 / 0.6
        wgt = (np.exp(-sa * a1) - np.exp(-sb * a1)) / a1 - (np.exp(-sa * a2) - np.exp(-sb * a2)) / a2
        val = np.where(ok, frac * wgt, 0.0)
        out = np.zeros(s.shape, dtype=F32)
        out[i] = val
        return out

    @staticmethod
    def _inwin(z):
        r = np.mod(z, L)
        return (np.abs(r - (0.5 * L - CLX)) < SL) | (np.abs(r - (0.5 * L + CLX)) < SL)

    @staticmethod
    def _cum(z):
        """Cumulative length of lancet-shaft cross-sections along zeta."""
        tot = np.zeros(z.shape, dtype=F32)
        for c in (0.5 * L - CLX, 0.5 * L + CLX):
            a0 = c - SL
            r = z - a0
            tot += np.floor(r / L) * (2 * SL) + np.clip(np.mod(r, L), 0.0, 2 * SL)
        return tot

    # ---------------------------------------------------------------- render
    def flare(self, f, t):
        """Scan-bar reaction: the copier lamp is the sun breaking through."""
        b = f.bar
        if t < self._flare_t:
            self._flare_lvl, self._flare_t = 0.0, -1e9
        if b is not None and b.active and b.strength > 0:
            lvl = float(mx.smoothstep(-0.10, 0.55, b.x)) * float(b.strength)
            self._flare_lvl, self._flare_t = lvl, t
            return lvl
        return self._flare_lvl * math.exp(-max(t - self._flare_t, 0.0) / 2.2)

    def motes(self, f, zc, s, t):
        m = self.mote
        u = math.tau * (t % self.DURATION) / self.DURATION
        x = m["x"] + 0.05 * np.sin(m["k1"] * u + m["p1"])
        y = m["y"] + 0.08 * np.sin(m["k2"] * u + m["p2"])
        d = np.mod(m["z"] - zc, self.SUPER)
        ok = (d > 0.3) & (d < 8.0)
        x, y, d = x[ok], y[ok], d[ok]
        lit = self.sun_on(x, y, zc + d)
        tw = 0.5 + 0.5 * np.sin(m["kt"][ok] * u + m["pt"][ok])
        val = lit * (0.25 + 0.75 * tw * tw) * m["b"][ok] * np.exp(-d / self.FOG) * (1.0 + 2.5 * self._flare)
        on = val > 0.04
        if not np.any(on):
            return
        x, y, d, val = x[on], y[on], d[on], val[on]
        cp, sp = math.cos(self.PITCH), math.sin(self.PITCH)
        X = x - self.OX
        Y = y - self.CY
        zf = Y * sp + d * cp
        yc = Y * cp - d * sp
        px = 0.5 * f.w + X / zf * (self.fpx / f.aspect)
        py = self.VPY * f.h - yc / zf * self.fpx
        ins = (px >= 0) & (px < f.w) & (py >= 0) & (py < f.h)
        px, py, d, val = px[ins], py[ins], d[ins], val[ins]
        idx = py.astype(np.int64) * f.w + px.astype(np.int64)
        vis = d < s[idx] + 0.02
        rs.splat_aa(f.lum, px[vis], py[vis], 1.6 * val[vis], mode="add")

    def render(self, f, t):
        lt = t % self.DURATION
        self._t = lt
        self._sun = 1.0
        self._flare = self.flare(f, t)
        zc = (self.BAYS * L / self.DURATION) * lt
        self.build_table()
        s, kind, elem = self.cast(zc)
        lum = self.shade(zc, s, kind)
        lum *= 0.30 + 0.70 * np.clip((s - 0.7) / 3.0, 0.0, 1.0)
        e = self.edges(s, kind, elem, f.h, f.w)
        ef = np.clip((8.5 - s) / 4.5, 0.0, 1.0)
        lum = np.where(e, np.maximum(lum, ef), lum)
        g = self.g
        fog = np.exp(-s * g["nrm"] / self.FOG)
        lum = lum * fog + g["haze"] * (1.0 - fog)
        sh = self.shafts(zc, s)
        fl = self._flare
        bt = np.clip((sh - 0.06 - 0.10 * fl) / (0.27 - 0.13 * fl), 0.0, 1.0)
        lum += (0.38 + 0.30 * fl) * bt * bt * (3.0 - 2.0 * bt)
        f.lum[:] = lum.reshape(f.h, f.w)
        self.motes(f, zc, s, t)
        if t < 2.6:   # the print develops out of the black
            f.lum *= float(mx.smoothstep(0.0, 2.6, t))
        a = float(mx.envelope(lt, 20.0, 28.0, 1.8, 2.2))
        if a > 0.05 and f.rows >= 22 and f.cols >= 70:
            f.text(f.cols * 0.5, f.rows - 3, "T E R R I B I L I S   E S T   L O C U S   I S T E",
                   ink=0.25 + 0.6 * a, align="center")
