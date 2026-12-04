"""NAVIS -- Plate VII.  An endless gothic nave, photocopied.

(storyboard + technique notes: see the end of development; placeholder)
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
_LD = np.array([-0.36, -0.92, 0.10])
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

    CY = 1.85          # eye height
    PITCH = 0.0        # camera pitch (rad)
    FOCAL = 0.50       # focal length / buffer height
    VPY = 0.56         # principal point (fraction of height from the top)
    BAYS = 9           # bays travelled per loop
    FOG = 9.0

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
        AMX = np.maximum(np.abs(MX), 1e-6)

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
        # z-planes at forward distance s: x = s*mx, y = CY + s*my
        g["fw_mx"] = _fwidth(MX).reshape(-1)
        g["fw_my"] = _fwidth(MY).reshape(-1)
        # floor
        down = MY < -1e-6
        SF = np.where(down, CY / np.where(down, -MY, 1.0), INF)
        g["s_fl"] = crop(SF)
        g["x_fl"] = crop(np.where(down, SF * MX, 0.0))
        g["fwx_fl"] = _fwidth(np.where(down, SF * MX, 0.0)).reshape(-1)
        g["fwz_fl"] = _fwidth(np.where(down, SF, 0.0)).reshape(-1)
        # vault: exit of the pointed barrel (two circles)
        a = MX * MX + MY * MY
        sv = np.full_like(MX, INF)
        for cxv in (CV, -CV):
            b = -cxv * MX + (CY - YS) * MY
            c = cxv * cxv + (CY - YS) ** 2 - RV * RV
            disc = np.maximum(b * b - a * c, 0.0)
            sv = np.minimum(sv, (-b + np.sqrt(disc)) / a)
        up = MY > 1e-6
        sv = np.where(up, sv, INF)
        XV = sv * MX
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
        g["fwz_ac"] = _fwidth(np.where(up, SAC, 0.0)).reshape(-1)
        # planes along the walls
        sa = crop((W - SXD) / AMX)
        sb = crop(W / AMX)
        sc = crop(XB / AMX)
        saw = crop(XA / AMX)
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
        qy0 = CY + W * LY / LX
        qyd = g["my"] - g["mx"] * (LY / LX)
        with np.errstate(divide="ignore", invalid="ignore"):
            s1 = (Y_W0 - qy0) / qyd
            s2 = (Y_WT - qy0) / qyd
        lo = np.where(np.abs(qyd) > 1e-6, np.minimum(s1, s2), 0.0)
        hi = np.where(np.abs(qyd) > 1e-6, np.maximum(s1, s2), INF)
        g["sh_a"] = np.maximum(lo, 0.0).astype(F32)
        g["sh_b"] = np.minimum(hi, sb).astype(F32)
        g["sh_qz0"] = F32(W * LZ / LX)
        g["sh_qzd"] = (1.0 - g["mx"] * (LZ / LX)).astype(F32)
        g["sh_idx"] = np.nonzero(g["sh_b"] > g["sh_a"] + 1e-4)[0]
        # luminous haze: brighter toward the vanishing point
        r2 = g["mx"] ** 2 + (g["my"] - 0.0) ** 2
        g["haze"] = (0.10 + 0.55 * np.exp(-r2 / 0.012) + 0.10 * np.exp(-r2 / 0.15)).astype(F32)
        self.g = g
        # window-glass lookup texture over (du, v)
        nu, nv = 96, 192
        self.tex_v0, self.tex_v1 = Y_W0 - 0.05, Y_OC + R_OC + 0.05
        du = (np.arange(nu) + 0.5) / nu - 0.5
        vv = self.tex_v0 + (np.arange(nv) + 0.5) / nv * (self.tex_v1 - self.tex_v0)
        gl, _ = _window_sdf(du[None, :], vv[:, None])
        self.tex = np.clip(0.5 - gl / 0.012, 0.0, 1.0).astype(F32).reshape(-1)
        self.tex_n = (nu, nv)
        self.depth = np.zeros(h * w, dtype=F32)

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
        t = self._t
        c = 0.62 + 0.22 * np.sin(math.tau * (qz / 3.0 + t / 12.0)) + 0.16 * np.sin(math.tau * (qz / 4.5 - t / 18.0) + 1.3)
        return np.clip(c, 0.15, 1.0) * self._sun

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
        in_n = e < 2.0 * SZ
        sw = sa + (L - e)
        yw = self.CY + sw * my
        hit_w = (~in_n) & (sw < sb) & (yw <= YS)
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
            return 0.085 + 0.07 * np.clip(y / Y_APEX, 0.0, 1.0)

        # --------------------------------------------------------- floors
        for kf in (K_FLOOR, K_AFLOOR):
            i = np.nonzero(kind == kf)[0]
            if not i.size:
                continue
            x = g["x_fl"][i]
            z = zc + g["s_fl"][i]
            fwx = g["fwx_fl"][i]
            fwz = g["fwz_fl"][i]
            jx = _ln(_per(x, 0.5), fwx) * _fade(0.5, fwx)
            jz = _ln(_per(z, 0.5), fwz) * _fade(0.5, fwz)
            joint = np.maximum(jx, jz)
            if kf == K_FLOOR:
                sun = self.sun_on(x, F32(0.0), z)
                base = 0.065 + 1.15 * sun
                lum[i] = base + joint * (0.16 + 0.25 * sun)
            else:
                lum[i] = 0.02 + 0.05 * joint
        # --------------------------------------------------------- walls
        i = np.nonzero(kind == K_WALL)[0]
        if i.size:
            y = CY + g["sb"][i] * mya[i]
            z = zc + g["sb"][i]
            fwz = g["fwz_x"][i] * W
            fwy = g["fwy_x"][i] * W
            du = np.mod(z, L) - 0.5 * L
            adu = np.abs(du)
            stone = amb(y)
            v = stone.copy()
            # arcade: hood mould
            d_arc = _arch_sdf(adu, y, SA, Y_CAP, RA)
            hood = _ln(np.abs(d_arc - 0.07), np.maximum(fwz, fwy)) * (y > Y_CAP - 0.2)
            capl = _ln(np.abs(y - Y_CAP), fwy) * (adu > SA)
            lines = np.maximum(hood * 0.8, capl * 0.7)
            lines = np.maximum(lines, _ln(np.abs(y - Y_SC1), fwy) * 0.9)
            lines = np.maximum(lines, _ln(np.abs(y - Y_SC2), fwy) * 0.9)
            # triforium: four small arches per bay
            tb = (y > Y_T0) & (y < Y_T1)
            q = (L - 2 * SZ) / 4.0
            ut = np.mod(np.mod(z, L) - SZ, q) - 0.5 * q
            st = 0.5 * q - 0.022
            d_tr = np.maximum(_arch_sdf(np.abs(ut), y, st, Y_T1 - 0.17, 2.0 * st), Y_T0 + 0.02 - y)
            hole = tb & (d_tr < 0.0) & (adu < 0.5 * L - SZ)
            v = np.where(hole, F32(0.012), v)
            lines = np.maximum(lines, _ln(np.abs(d_tr), np.maximum(fwz, fwy)) * tb * 0.75)
            # clerestory
            cb = y > Y_SC2
            if np.any(cb):
                gl, hd = _window_sdf(du, y)
                glass = cb & (gl < 0.0)
                right = g["sg"][i] > 0
                win = np.where(right, 1.25 * self.cloud(z) + 0.25, F32(0.42))
                v = np.where(glass, win, v)
                lines = np.maximum(lines, _ln(np.abs(hd), np.maximum(fwz, fwy)) * cb * 0.8)
                lines = np.maximum(lines, _ln(np.abs(gl), np.maximum(fwz, fwy)) * cb * (~glass) * 0.6)
            lum[i] = v + lines * 0.42
        # ----------------------------------------------- vaulting shafts
        i = np.nonzero(kind == K_SHN)[0]
        if i.size:
            y = CY + g["sa"][i] * mya[i]
            fwy = g["fwy_x"][i] * (W - SXD)
            v = amb(y) + 0.06
            ring = np.maximum(_ln(np.abs(y - Y_CAP), fwy), _ln(np.abs(y - Y_SC1), fwy))
            ring = np.maximum(ring, _ln(np.abs(y - YS), fwy))
            lum[i] = v + 0.45 * ring
        i = np.nonzero(kind == K_SHW)[0]
        if i.size:
            si = s[i]
            y = CY + si * mya[i]
            fwy = si * g["fw_my"][i]
            v = amb(y) + 0.10
            ring = np.maximum(_ln(np.abs(y - Y_CAP), fwy), _ln(np.abs(y - Y_SC1), fwy))
            lum[i] = v + 0.45 * ring
        # ------------------------------------------------- pier fronts
        i = np.nonzero(kind == K_JAMB)[0]
        if i.size:
            si = s[i]
            y = CY + si * mya[i]
            X = np.abs(si * mxa[i])
            fwx = si * g["fw_mx"][i]
            fwy = si * g["fw_my"][i]
            col = _ln(_per(X - W - 0.05, 0.10), fwx) * _fade(0.10, fwx)
            cap = np.maximum(_ln(np.abs(y - Y_CAP), fwy), _ln(np.abs(y - (Y_CAP - 0.09)), fwy) * 0.8)
            base = np.maximum(_ln(np.abs(y - 0.16), fwy), _ln(np.abs(y - 0.30), fwy) * 0.6)
            v = amb(y) + 0.11
            lum[i] = v + 0.38 * np.maximum(col * (y < Y_CAP - 0.09) * (y > 0.30), np.maximum(cap, base))
        i = np.nonzero(kind == K_SOFF)[0]
        if i.size:
            lum[i] = 0.05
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
            lum[i] = np.where(glass & ~mull, np.where(right, F32(0.95), F32(0.5)), F32(0.025))
        i = np.nonzero(kind == K_ACEIL)[0]
        if i.size:
            sac = (YA - CY) / mya[i]
            z = zc + sac
            fwz = g["fwz_ac"][i]
            rib = _ln(_per(z, L), fwz)
            lum[i] = 0.02 + 0.10 * rib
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
            tr = _ln(np.minimum(u, L - u), fwz, 1.3)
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
            win = np.where(right, 1.25 * self.cloud(z) + 0.25, F32(0.42))
            side_web = ax / W > np.abs(du) / (0.5 * L)
            web = 0.075 + 0.05 * np.clip((y - YS) / (Y_APEX - YS), 0, 1) + 0.03 * side_web
            boss = np.sqrt(x * x + du * du) < 0.05
            ribs = np.maximum.reduce([tr, dg * 0.9, ridge, fo * 0.8, _ln(np.abs(hd), fw) * 0.7])
            v = web + ribs * 0.45 + boss * 0.4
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
        cov = self._cum(zb) - self._cum(za)
        dz = zb - za
        frac = np.where(np.abs(dz) > 1e-4, cov / np.where(np.abs(dz) > 1e-4, dz, 1.0), 0.0)
        lam = self.FOG * 0.8
        nrm = g["nrm"][i]
        wgt = lam * (np.exp(-sa * nrm / lam) - np.exp(-sb * nrm / lam)) / nrm
        val = np.where(ok, frac * wgt, 0.0) * self.cloud(0.5 * (za + zb))
        out = np.zeros(s.shape, dtype=F32)
        out[i] = val
        return out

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
    def render(self, f, t):
        lt = t % self.DURATION
        self._t = lt
        self._sun = 1.0
        zc = (self.BAYS * L / self.DURATION) * lt
        s, kind, elem = self.cast(zc)
        lum = self.shade(zc, s, kind)
        e = self.edges(s, kind, elem, f.h, f.w)
        lum = np.where(e, np.maximum(lum, F32(0.55)), lum)
        g = self.g
        fog = np.exp(-s * g["nrm"] / self.FOG)
        lum = lum * fog + g["haze"] * (1.0 - fog)
        lum += 0.30 * self.shafts(zc, s)
        f.lum[:] = lum.reshape(f.h, f.w)
