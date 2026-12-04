"""Anatomy of the right human eye for Plate I (OCULUS).

Units: globe radii (R = 12 mm).  Object space: optical axis +z (cornea at +z),
+y up, +x toward the medial (nasal) side.  The globe centre is the origin.

Everything here is built once (textures, profile, point clouds) and cached by
the scene; nothing in this module runs per frame.

References for proportions: axial length ~25 mm, corneal radius of curvature
7.8 mm, limbus diameter 11.7 mm, anterior chamber depth ~3.1 mm, lens 4 mm
thick / 9.9 mm wide, optic nerve ~4.5 mm wide with sheaths, rectus insertions
5.5 / 6.5 / 6.9 / 7.7 mm behind the limbus (spiral of Tillaux).
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import noise as nz
from ..engine import raster as rs

F32 = np.float32

# ------------------------------------------------------------------ geometry
RC = 0.65                                   # cornea outer sphere radius
ZC = 0.443                                  # cornea outer sphere centre (z)
Z_LIM = (1.0 + ZC * ZC - RC * RC) / (2 * ZC)  # limbus plane  (~0.873)
S_LIM = math.sqrt(1.0 - Z_LIM * Z_LIM)        # limbus radius (~0.488)
APEX = ZC + RC                              # corneal apex (~1.093)
RC_IN = 0.60                                # cornea inner sphere radius
ZC_IN = APEX - 0.048 - RC_IN                # cornea inner sphere centre
R_SCL_IN = 0.93                             # sclera / choroid boundary
R_CHO_IN = 0.897                            # choroid / retina boundary
R_RET_IN = 0.862                            # retina / vitreous boundary
Z_ORA = 0.56                                # ora serrata
S_ROOT, Z_ROOT = 0.462, 0.748               # iris root (angle of the chamber)
Z_PM = 0.792                                # pupil margin rests on the lens
IRIS_T = 0.030                              # iris thickness
LENS_F_R, LENS_F_C = 0.83, 0.80 - 0.83      # lens anterior surface: radius, centre z
LENS_B_R, LENS_B_C = 0.50, 0.47 + 0.50      # lens posterior surface
RN = 0.175                                  # optic nerve radius (with sheaths)
ZN_JOIN = -math.sqrt(1.0 - RN * RN)         # nerve meets the globe
ZN_END = -1.92                              # cut end of the nerve stump
PUPIL_DARK, PUPIL_BRIGHT = 0.255, 0.105     # pupil radii (dark-adapted / bright light)

# lens equator (intersection of the two lens spheres)
_ze = ((LENS_F_C ** 2 - LENS_B_C ** 2) - (LENS_F_R ** 2 - LENS_B_R ** 2)) / (2 * (LENS_F_C - LENS_B_C))
LENS_EQ_Z = _ze
LENS_EQ_S = math.sqrt(max(LENS_B_R ** 2 - (_ze - LENS_B_C) ** 2, 0.0))

# rectus muscles: (name, azimuth deg, insertion mm behind limbus, label)
MUSCLES = [
    ("medialis", 0.0, 5.5, "M. RECTUS MEDIALIS"),
    ("superior", 90.0, 7.7, "M. RECTUS SUPERIOR"),
    ("lateralis", 180.0, 6.9, "M. RECTUS LATERALIS"),
    ("inferior", 270.0, 6.5, "M. RECTUS INFERIOR"),
]
THETA_LIM = math.acos(Z_LIM)


def iris_z(s):
    """Anterior iris surface height above the equatorial plane (slight cone)."""
    q = np.clip((np.asarray(s, F32) - 0.12) / (S_ROOT - 0.12), 0.0, 1.0)
    return (Z_PM - (Z_PM - Z_ROOT) * q ** 1.6).astype(F32)


def lens_front_z(s):
    return LENS_F_C + np.sqrt(np.maximum(LENS_F_R ** 2 - np.asarray(s, F32) ** 2, 0.0))


# ------------------------------------------------------- cross-section profile
PROF_S1 = 1.02
PROF_Z0, PROF_Z1 = ZN_END - 0.02, APEX + 0.02
PROF_DS = 0.0035
PROF_DZ = 0.0035


def build_profile(seed=0):
    """Meridional section (s, z) -> light value; s = distance from the axis.

    The iris is *not* baked in (it depends on the pupil) -- the region is left
    as aqueous and drawn at run time.  Returns (P, inside) arrays indexed
    [z_index, s_index].
    """
    ns = int(PROF_S1 / PROF_DS) + 1
    nzz = int((PROF_Z1 - PROF_Z0) / PROF_DZ) + 1
    s = (np.arange(ns, dtype=F32) * PROF_DS)[None, :]
    z = (PROF_Z0 + np.arange(nzz, dtype=F32) * PROF_DZ)[:, None]
    s = np.broadcast_to(s, (nzz, ns)).astype(F32)
    z = np.broadcast_to(z, (nzz, ns)).astype(F32)
    rho = np.sqrt(s * s + z * z)
    P = np.zeros((nzz, ns), F32)

    in_globe = rho <= 1.0
    d_cor = np.sqrt(s * s + (z - ZC) ** 2)
    in_cornea_sph = d_cor <= RC
    in_nerve = (s <= RN) & (z >= ZN_END) & (z <= 0.0)
    inside = in_globe | in_cornea_sph | in_nerve

    fine = nz.fbm2(s * 60.0, z * 60.0, octaves=3, seed=seed + 3)
    grain = nz.value2(s * 260.0, z * 260.0, seed=seed + 5)

    # --- cavity: everything inside the wall
    d_cor_in = np.sqrt(s * s + (z - ZC_IN) ** 2)
    cavity = (rho < R_SCL_IN) | (d_cor_in < RC_IN)

    # --- wall: sclera + cornea
    wall = inside & ~cavity & (in_globe | in_cornea_sph)
    junction = 0.80 + (s - 0.462) * ((Z_LIM - 0.80) / (S_LIM - 0.462))
    cornea = wall & (z > junction)
    sclera = wall & ~cornea
    P[sclera] = (0.80 + 0.07 * fine + 0.05 * (grain - 0.5))[sclera]
    lam = np.sin(d_cor * 2 * math.pi * 75.0)
    P[cornea] = (0.70 + 0.10 * lam + 0.04 * fine)[cornea]

    # --- choroid & retina (posterior to the ora serrata)
    post = z < Z_ORA
    disc = (s < 0.078) & (z < -0.80)
    cho = cavity & post & (rho >= R_CHO_IN) & (rho < R_SCL_IN) & ~disc
    P[cho] = (0.16 + 0.06 * (grain > 0.82))[cho]
    ret = cavity & post & (rho >= R_RET_IN) & (rho < R_CHO_IN) & ~disc
    # layered retina: bright ganglion-cell line inside, photoreceptor band outside
    rr = (rho - R_RET_IN) / (R_CHO_IN - R_RET_IN)
    P[ret] = (0.50 + 0.22 * (rr < 0.22) + 0.14 * (rr > 0.72) + 0.05 * fine)[ret]
    # ora serrata: retina ends in little teeth
    ora = cavity & (z >= Z_ORA) & (z < Z_ORA + 0.03 * (np.abs(np.sin(s * 90.0)) > 0.6)) & (rho >= R_RET_IN) & (
        rho < R_SCL_IN)
    P[ora] = 0.42

    # --- ciliary body (from the ora serrata to the iris root)
    zc_ = np.clip((z - Z_ORA) / (Z_ROOT + 0.04 - Z_ORA), 0.0, 1.0)
    thick = 0.035 + 0.075 * zc_ ** 1.3
    proc = (z > 0.64) & (z < Z_ROOT + 0.03)
    thick = thick + proc * 0.028 * np.abs(np.sin(z * 170.0))
    cil = cavity & (z >= Z_ORA) & (z <= Z_ROOT + 0.045) & (rho >= R_SCL_IN - thick) & (rho < R_SCL_IN)
    P[cil] = (0.30 + 0.10 * fine + 0.10 * (proc & (np.abs(np.sin(z * 170.0)) > 0.7)))[cil]

    # --- lens: inside both spheres, onion lamellae, bright capsule
    dfl = np.sqrt(s * s + (z - LENS_F_C) ** 2)
    dbl = np.sqrt(s * s + (z - LENS_B_C) ** 2)
    lens = (dfl <= LENS_F_R) & (dbl <= LENS_B_R)
    lc = 0.5 * (LENS_EQ_Z + 0.5 * (Z_PM + LENS_B_C - LENS_B_R))
    q = np.sqrt((s / LENS_EQ_S) ** 2 + ((z - lc) / 0.17) ** 2)
    edge = np.minimum(LENS_F_R - dfl, LENS_B_R - dbl)
    lv = 0.55 + 0.12 * np.cos(q * 2 * math.pi * 6.0) + 0.16 * np.clip(1 - q, 0, 1) + 0.03 * fine
    lv = np.where(edge < 0.011, 0.97, lv)
    P[lens] = lv[lens]

    # --- zonules: fibres from the lens equator to the ciliary processes
    gap = cavity & ~lens & ~cil & (z > 0.55) & (z < Z_ROOT + 0.02) & (s > LENS_EQ_S * 0.55) & (rho < R_SCL_IN)
    ang = np.arctan2(z - LENS_EQ_Z, s - LENS_EQ_S)
    fib = (np.abs(np.sin(ang * 34.0)) > 0.9) & (s > LENS_EQ_S - 0.02)
    P[gap] = np.where(fib, 0.38, 0.05)[gap]

    # --- aqueous (anterior & posterior chamber) -- iris drawn at run time
    front = cavity & ~lens & (z > lens_front_z(np.minimum(s, LENS_F_R)) - 0.001) & (z > 0.55) & ~cil
    P[front & (d_cor_in < RC_IN)] = 0.035
    post_ch = cavity & ~lens & ~cil & ~gap & (z > LENS_EQ_Z - 0.05) & (z <= Z_PM + 0.01) & (s < S_ROOT)
    P[post_ch & ~front] = 0.045

    # --- vitreous body with faint fibres and Cloquet's canal
    vit = cavity & (rho < R_RET_IN) & ~lens & ~gap & ~cil & ~(front | post_ch) & (z < LENS_EQ_Z + 0.02)
    wisp = nz.fbm2(s * 7.0, z * 2.5, octaves=4, seed=seed + 11)
    vv = 0.055 + 0.07 * np.clip(wisp * 1.6, 0, 1) ** 2 + 0.04 * (s < 0.045)
    P[vit] = vv[vit]

    # --- optic nerve head, lamina cribrosa and nerve
    head = cavity & disc & (rho >= R_RET_IN - 0.025 + 0.03 * (s < 0.035))
    P[head] = (0.55 + 0.06 * np.sin(s * 300.0))[head]
    nerve = in_nerve & ~in_globe | (in_nerve & (rho >= R_SCL_IN - 0.002) & (s < RN))
    nerve = nerve & (z < -0.85)
    dura = nerve & (s >= RN - 0.024)
    sub = nerve & (s >= RN - 0.036) & (s < RN - 0.024)
    core = nerve & (s < RN - 0.036)
    lam_cr = core & (rho <= 1.0) & (rho >= R_SCL_IN - 0.01)
    stripes = 0.48 + 0.10 * np.sin(s * 2 * math.pi * 38.0) + 0.06 * fine
    vessel = core & (s < 0.016)
    vwall = core & (s >= 0.016) & (s < 0.024)
    P[core] = stripes[core]
    P[lam_cr] = np.where(np.sin(z * 520.0) > 0.0, 0.70, 0.28)[lam_cr]
    P[vessel & ~lam_cr] = 0.10
    P[vwall & ~lam_cr] = 0.74
    P[sub] = 0.14
    P[dura] = (0.84 + 0.05 * fine)[dura]

    P[~inside] = 0.0
    return P.astype(F32), inside


# ----------------------------------------------------------------- textures
SCL_NT, SCL_NP = 256, 512   # sclera map: theta rows (0 = anterior pole), phi cols


def build_sclera(seed=0):
    """Equirectangular albedo of the sclera (1 = white, vessels darker)."""
    rng = np.random.default_rng(seed + 101)
    T = np.zeros((SCL_NT, SCL_NP), F32)  # vessel darkness accumulator
    th_px = SCL_NT / math.pi
    ph_px = SCL_NP / (2 * math.pi)

    def draw(path, width_v):
        th = np.array([p[0] for p in path])
        ph = np.array([p[1] for p in path])
        x = (ph % (2 * math.pi)) * ph_px
        y = th * th_px
        # split where phi wraps
        cut = np.flatnonzero(np.abs(np.diff(x)) > SCL_NP / 2)
        segs = np.split(np.arange(len(x)), cut + 1)
        for sg in segs:
            if len(sg) < 2:
                continue
            rs.lines(T, x[sg][:-1], y[sg][:-1], x[sg][1:], y[sg][1:], width_v[sg][:-1], width_v[sg][1:],
                     mode="max", aa=True)

    def vessel(th0, ph0, dth, n, strength, depth=0):
        th, ph = th0, ph0
        heading = 0.0
        pts = []
        vals = []
        for i in range(n):
            pts.append((th, ph))
            vals.append(strength * (1.0 - 0.55 * i / n))
            heading += rng.normal(0, 0.35)
            heading = float(np.clip(heading, -1.1, 1.1))
            step = 0.012
            th += dth * step * math.cos(heading)
            ph += step * math.sin(heading) / max(math.sin(th), 0.25)
            if th < THETA_LIM + 0.02 or th > math.pi - 0.05:
                break
            if depth < 2 and rng.random() < 0.06:
                vessel(th, ph, dth, int(n * 0.45), strength * 0.7, depth + 1)
        if len(pts) > 1:
            draw(pts, np.array(vals, F32))

    # conjunctival / episcleral vessels: from the equator toward the limbus
    for k in range(34):
        ph0 = rng.random() * 2 * math.pi
        th0 = math.radians(rng.uniform(70, 98))
        vessel(th0, ph0, -1.0, int(rng.integers(30, 60)), rng.uniform(0.35, 0.65))
    # anterior ciliary arteries leaving the rectus tendons
    for (_, az, mm, _) in MUSCLES:
        for off in (-0.16, 0.16):
            vessel(THETA_LIM + (mm + 1.0) / 12.0, math.radians(az) + off, -1.0, 26, 0.7)
    # posterior: short ciliary arteries around the nerve, vortex veins
    for k in range(16):
        ph0 = k * 2 * math.pi / 16 + rng.normal(0, 0.1)
        vessel(math.radians(rng.uniform(158, 166)), ph0, -1.0, int(rng.integers(8, 16)), 0.55)
    for az in (45, 135, 225, 315):
        for j in range(5):
            ang = j * 2 * math.pi / 5 + rng.normal(0, 0.2)
            th0 = math.radians(103)
            pts = [(th0 + 0.012 * i * math.cos(ang), math.radians(az) + 0.012 * i * math.sin(ang) / 0.97)
                   for i in range(9)]
            draw(pts, np.linspace(0.75, 0.25, len(pts)).astype(F32))
    # capillary haze near the limbus
    th = (np.arange(SCL_NT, dtype=F32)[:, None] + 0.5) / th_px
    ph = (np.arange(SCL_NP, dtype=F32)[None, :] + 0.5) / ph_px
    haze = np.clip(nz.ridged2(ph * 14.0, th * 22.0, octaves=3, seed=seed + 7) - 0.62, 0, 1) * 1.6
    near = np.clip(1.0 - (th - THETA_LIM) / 0.45, 0, 1) ** 2
    T = np.maximum(T, (haze * near).astype(F32) * 0.5)
    stip = nz.value2(ph * 80.0, th * 80.0, seed=seed + 9)
    alb = 1.0 - 0.55 * np.clip(T, 0, 1) - 0.06 * stip
    # greyish limbal zone
    alb = alb * (0.78 + 0.22 * np.clip((th - THETA_LIM) / 0.12, 0, 1))
    return alb.astype(F32)


IRIS_NR, IRIS_NA = 96, 720


def build_iris(seed=0):
    """Iris albedo over (rho, angle); rho 0 = pupil margin, 1 = iris root."""
    rho = (np.arange(IRIS_NR, dtype=F32)[:, None] + 0.5) / IRIS_NR
    a = (np.arange(IRIS_NA, dtype=F32)[None, :] + 0.5) / IRIS_NA * 2 * math.pi
    ai = a / (2 * math.pi) * 180.0  # angular coordinate for noise (180 units around)
    fib = nz.fbm2(ai * 1.3, rho * 2.2, octaves=3, seed=seed + 21)
    fib2 = nz.perlin2(ai * 3.1, rho * 5.0, seed=seed + 22)
    base = 0.50 + 0.20 * fib + 0.10 * fib2
    # collarette: wavy raised ring
    rc = 0.33 + 0.035 * np.sin(a * 7.0 + 1.3) + 0.02 * nz.perlin2(ai * 0.2, 0.5, seed=seed + 23)
    coll = np.exp(-((rho - rc) / 0.03) ** 2)
    base = base + 0.30 * coll
    # pupillary zone darker and finer
    base = np.where(rho < rc, base * 0.80, base)
    # crypts of Fuchs
    f1, f2, cid = nz.worley2(ai * 0.9, rho * 9.0, seed=seed + 24)
    crypt = (f1 < 0.30) & (((rho > rc - 0.08) & (rho < rc + 0.16)) | ((rho > 0.78) & (rho < 0.9))) & (
        (cid & np.uint32(3)) != 0)
    base = np.where(crypt, 0.10 + 0.08 * f1, base)
    # contraction furrows (broken concentric arcs)
    brk = nz.value2(ai * 0.08, rho * 2.0, seed=seed + 25) > 0.45
    for r0 in (0.60, 0.72, 0.84):
        base = base - 0.25 * np.exp(-((rho - r0) / 0.012) ** 2) * brk
    # pupillary ruff and limbal darkening
    ruff = rho < 0.045
    base = np.where(ruff, 0.18 + 0.35 * (np.sin(a * 140.0) > 0.2), base)
    base = base * (1.0 - 0.75 * np.clip((rho - 0.86) / 0.14, 0, 1) ** 1.5)
    return np.clip(base, 0.02, 1.0).astype(F32)


def build_nerve_cap(n=96, seed=0):
    """Cross-section of the cut optic nerve, square map over [-RN, RN]^2."""
    u = (np.arange(n, dtype=F32) + 0.5) / n * 2 - 1
    x, y = np.meshgrid(u * RN, u * RN)
    s = np.sqrt(x * x + y * y)
    f1, f2, _ = nz.worley2(x * 55.0, y * 55.0, seed=seed + 31)
    fasc = np.where(f2 - f1 < 0.12, 0.22, 0.62 + 0.1 * (f1 < 0.2))
    img = np.where(s < RN - 0.036, fasc, 0.0)
    img = np.where((s >= RN - 0.036) & (s < RN - 0.024), 0.14, img)
    img = np.where((s >= RN - 0.024) & (s <= RN), 0.86, img)
    for cx in (-0.016, 0.016):
        d = np.sqrt((x - cx) ** 2 + y * y)
        img = np.where(d < 0.013, 0.78, img)
        img = np.where(d < 0.008, 0.08, img)
    return img.astype(F32)


# --------------------------------------------------------------- muscles
def build_muscles(spacing, seed=0):
    """Point clouds of the four recti.

    Returns dict with points (N,3), normals (N,3), albedo (N,), muscle id (N,)
    and per-muscle label anchors (object space).
    """
    rng = np.random.default_rng(seed + 41)
    P, Nn, A, I = [], [], [], []
    anchors = {}
    end_s, end_z = 0.36, ZN_END + 0.08
    for mid, (name, az_deg, ins_mm, label) in enumerate(MUSCLES):
        az = math.radians(az_deg)
        e = np.array([math.cos(az), math.sin(az), 0.0], F32)
        wdir = np.array([-math.sin(az), math.cos(az), 0.0], F32)
        zax = np.array([0.0, 0.0, 1.0], F32)
        th_ins = THETA_LIM + ins_mm / 12.0
        # tangent departure on the circle of radius rdep toward the cut end
        rdep = 1.10
        Rp = math.hypot(end_s, end_z)
        gam = math.atan2(end_s, -end_z)
        th_dep = math.pi / 2 + (math.asin(min(rdep / Rp, 0.999)) - gam)

        # ---- wrapped part: dome band hugging the globe
        L_wrap = (th_dep - th_ins) * 1.05
        nu = max(int(L_wrap / spacing), 8)
        u = np.linspace(0.0, 1.0, nu, dtype=F32)
        th = th_ins + (th_dep - th_ins) * u
        tendon = np.clip(1.0 - (th - th_ins) / 0.22, 0, 1)
        Wd = (0.84 * tendon + 0.56 * (1 - tendon))
        Hd = (0.025 * tendon + 0.21 * (1 - tendon) * np.clip((th - th_ins) / 0.5, 0.25, 1.0))
        rows = []
        for i in range(nu):
            sth = math.sin(th[i])
            nv = max(int(Wd[i] / spacing * 1.1), 6)
            v = np.linspace(-1.0, 1.0, nv, dtype=F32)
            dphi = v * (Wd[i] * 0.5) / max(sth, 0.3)
            ph = az + dphi
            dome = np.sqrt(np.clip(1 - v * v, 0, 1))
            r = 1.004 + Hd[i] * dome
            pts = np.stack([r * sth * np.cos(ph), r * sth * np.sin(ph), r * math.cos(th[i])], -1)
            # normal: radial tilted by the dome slope across the width
            radial = pts / np.linalg.norm(pts, axis=1, keepdims=True)
            side = np.stack([-np.sin(ph), np.cos(ph), np.zeros_like(ph)], -1)
            slope = -v / np.maximum(dome, 0.15) * (Hd[i] / max(Wd[i] * 0.5, 1e-3))
            nrm = radial + side * slope[:, None]
            nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
            fibre = 0.78 + 0.22 * np.sin(v * math.pi * 7.0 + rng.normal(0, 0.15))
            alb = np.where(tendon[i] > 0.3, 0.92 + 0.0 * v, 0.56 * fibre + 0.04)
            rows.append((pts, nrm, alb))
        for pts, nrm, alb in rows:
            P.append(pts)
            Nn.append(nrm)
            A.append(alb)
            I.append(np.full(len(pts), mid))
        # ---- free part: elliptical tube from the departure point to the cut end
        D = rdep * (math.sin(th_dep) * e + math.cos(th_dep) * zax)
        E = end_s * e + end_z * zax
        L_free = float(np.linalg.norm(E - D))
        tdir = (E - D) / L_free
        ndir = np.cross(wdir, tdir)
        ndir /= np.linalg.norm(ndir)
        if np.dot(ndir, D) < 0:
            ndir = -ndir
        nu = max(int(L_free / spacing), 8)
        u = np.linspace(0.0, 1.0, nu, dtype=F32)
        W = 0.56 * (1 - u) + 0.36 * u
        H = 0.21 * (1 - u) + 0.17 * u
        H = H * (1.0 + 0.25 * np.sin(u * math.pi))  # belly
        for i in range(nu):
            C = D + tdir * (L_free * u[i])
            per = math.pi * (W[i] + H[i]) * 0.5
            nw = max(int(per / spacing * 1.1), 10)
            om = np.linspace(0, 2 * math.pi, nw, endpoint=False, dtype=F32)
            a_ = np.cos(om)[:, None]
            b_ = np.sin(om)[:, None]
            pts = C[None, :] + a_ * (W[i] * 0.5) * wdir[None, :] + b_ * (H[i] * 0.5) * ndir[None, :]
            nrm = a_ / (W[i] * 0.5) * wdir[None, :] + b_ / (H[i] * 0.5) * ndir[None, :]
            nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
            fibre = 0.78 + 0.22 * np.sin(np.cos(om) * math.pi * 6.0)
            P.append(pts.astype(F32))
            Nn.append(nrm.astype(F32))
            A.append((0.54 * fibre + 0.04).astype(F32))
            I.append(np.full(len(pts), mid))
        # cut end cap (cross-section of the belly: perimysium rim, fascicles)
        Wc, Hc = W[-1] * 0.5, H[-1] * 0.5
        nr = max(int(max(Wc, Hc) / spacing), 4)
        caps = []
        for j in range(nr + 1):
            rr = j / max(nr, 1)
            nw = max(int(2 * math.pi * rr * Wc / spacing), 1)
            om = np.linspace(0, 2 * math.pi, nw, endpoint=False, dtype=F32)
            pts = E[None, :] + rr * (np.cos(om)[:, None] * Wc * wdir[None, :] + np.sin(om)[:, None] * Hc * ndir[None, :])
            caps.append(pts)
        cp = np.concatenate(caps).astype(F32)
        rr = np.sqrt(((cp - E) @ wdir / Wc) ** 2 + ((cp - E) @ ndir / Hc) ** 2)
        speck = nz.value2(cp[:, 0] * 90 + mid * 7, cp[:, 1] * 90 + cp[:, 2] * 90, seed=seed + 43)
        P.append(cp)
        Nn.append(np.repeat(tdir[None, :], len(cp), 0).astype(F32))
        A.append(np.where(rr > 0.86, 0.9, 0.45 + 0.3 * (speck > 0.6)).astype(F32))
        I.append(np.full(len(cp), mid))
        # anchor on top of the belly, on the globe just behind the equator
        tha = math.radians(100.0)
        r_top = 1.004 + 0.21
        anchors[label] = (np.array([r_top * math.sin(tha) * math.cos(az), r_top * math.sin(tha) * math.sin(az),
                                    r_top * math.cos(tha)], F32), mid)
    pts = np.concatenate(P).astype(F32)
    nrm = np.concatenate(Nn).astype(F32)
    alb = np.concatenate(A).astype(F32)
    ids = np.concatenate(I).astype(np.int16)
    # nothing inside the globe (the dome's underside is hidden by the sclera)
    keep = np.linalg.norm(pts, axis=1) > 1.0015
    return dict(points=pts[keep], normals=nrm[keep], albedo=alb[keep], ids=ids[keep], anchors=anchors)
