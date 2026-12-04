"""Anatomy of the right human eye for Plate I (OCULUS): geometry + baked assets.

Units are globe radii (R = 1 = 12 mm).  Object space: optical axis +z (the
cornea looks down +z), +y superior, +x nasal (medial).  Globe centre = origin.

Proportions (Gray / Hogan): corneal radius 7 mm here (a touch steeper than the
real 7.8 mm so the bulge reads in profile), limbus 12 mm across, central
cornea 0.55 mm, anterior chamber 3 mm, lens 4 mm thick / 10 mm wide with
anterior and posterior radii 10 and 6 mm, optic nerve 4 mm across leaving
3 mm nasal of the posterior pole (the fovea sits on the optical axis), rectus
insertions 5.5 / 6.5 / 6.9 / 7.7 mm behind the limbus (spiral of Tillaux).

Nothing in this module runs per frame: the scene builds these once and caches
them at class level.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import noise as nz
from ..engine import raster as rs

F32 = np.float32
MM = 1.0 / 12.0

# ----------------------------------------------------------------- outer coats
RC, ZC = 0.58, 0.58                              # cornea: anterior sphere radius, centre z
Z_LIM = (1.0 + ZC * ZC - RC * RC) / (2.0 * ZC)   # limbus plane          (0.862)
S_LIM = math.sqrt(1.0 - Z_LIM * Z_LIM)           # limbus radius         (0.507)
APEX = ZC + RC                                   # corneal apex          (1.160)
THETA_LIM = math.acos(Z_LIM)
COR_T = 0.046                                    # central corneal thickness
RC_IN = 0.53                                     # posterior corneal surface
ZC_IN = APEX - COR_T - RC_IN
R_SCL_IN = 0.935                                 # sclera   / choroid
R_CHO_IN = 0.905                                 # choroid  / retina
R_RET_IN = 0.872                                 # retina   / vitreous
Z_ORA = 0.50                                     # ora serrata (retina ends)

# ------------------------------------------------------------------------ lens
LENS_A, LENS_P = 0.862, 0.532                    # anterior / posterior pole z
LF_R = 0.83                                      # anterior radius
LF_C = LENS_A - LF_R
LB_R = 0.50                                      # posterior radius
LB_C = LENS_P + LB_R
_ze = ((LF_C ** 2 - LB_C ** 2) - (LF_R ** 2 - LB_R ** 2)) / (2.0 * (LF_C - LB_C))
LENS_EQ_Z = _ze
LENS_EQ_S = math.sqrt(max(LF_R ** 2 - (_ze - LF_C) ** 2, 0.0))

# ------------------------------------------------------------------------ iris
S_ROOT = 0.480                                   # iris root (angle of the chamber)
Z_ROOT = 0.806
IRIS_T = 0.034                                   # stroma thickness
PUPIL_DARK, PUPIL_BRIGHT = 0.205, 0.090          # pupil radius: dark adapted / bright light


def lens_front(s):
    s = np.asarray(s, F32)
    return (LF_C + np.sqrt(np.maximum(LF_R * LF_R - s * s, 0.0))).astype(F32)


def iris_front(s):
    """Anterior iris surface z(s): rides on the lens near the pupil, then
    slopes back to the root (a shallow cone, ~12 degrees)."""
    s = np.asarray(s, F32)
    q = np.clip((s - 0.16) / (S_ROOT - 0.16), 0.0, 1.0)
    z_in = lens_front(np.minimum(s, 0.16)) + IRIS_T
    return (z_in + (Z_ROOT - z_in) * (q ** 1.25)).astype(F32)


# ---------------------------------------------------------------- optic nerve
NERVE_EXIT = math.radians(15.0)                  # exit point: 15 deg nasal of the pole
NERVE_TILT = math.radians(21.0)                  # runs back and medially
NE = np.array([math.sin(NERVE_EXIT), 0.0, -math.cos(NERVE_EXIT)], F32)   # exit on the globe
NA = np.array([math.sin(NERVE_TILT), 0.0, -math.cos(NERVE_TILT)], F32)   # axis direction
RN = 0.170                                       # radius with dural sheath
RN_CORE = 0.122                                  # nerve proper (pia)
L_N = 0.90                                       # stump length beyond the exit point
T_N0 = -0.16                                     # axis start (buried in the wall)
N_END = (NE + L_N * NA).astype(F32)              # cut end centre (towards the annulus)
NB1 = np.array([0.0, 1.0, 0.0], F32)             # nerve cross-section basis: superior
NB2 = np.cross(NB1, NA).astype(F32)              # ... and nasal-ish

# ------------------------------------------------------------- rectus muscles
# (key, azimuth deg [0 = nasal, 90 = superior], insertion mm behind limbus, label)
MUSCLES = [
    ("medialis", 0.0, 5.5, "M. RECTUS MEDIALIS"),
    ("superior", 90.0, 7.7, "M. RECTUS SUPERIOR"),
    ("lateralis", 180.0, 6.9, "M. RECTUS LATERALIS"),
    ("inferior", 270.0, 6.5, "M. RECTUS INFERIOR"),
]
TENDON_MM = {"medialis": 3.7, "superior": 5.8, "lateralis": 8.8, "inferior": 5.5}
ANNULUS_R = 0.34                                 # muscle origins ring around the nerve end


# ============================================================================
# meridional section profile  P(s, z)   (rotationally symmetric part only)
# ============================================================================
PROF_DS = 0.0045
PROF_S1 = 1.03
PROF_Z0, PROF_Z1 = -1.03, APEX + 0.03


def build_profile(seed=0):
    """Light values of a meridional section, indexed ``[z_index, s_index]``.

    The iris (depends on the pupil) and the optic nerve / disc (not
    rotationally symmetric) are *not* baked in -- the scene draws them
    analytically on top.  The baked region they occupy is aqueous / wall.
    """
    ns = int(round(PROF_S1 / PROF_DS)) + 1
    nzz = int(round((PROF_Z1 - PROF_Z0) / PROF_DS)) + 1
    s = np.broadcast_to((np.arange(ns, dtype=F32) * PROF_DS)[None, :], (nzz, ns)).astype(F32)
    z = np.broadcast_to((PROF_Z0 + np.arange(nzz, dtype=F32) * PROF_DS)[:, None], (nzz, ns)).astype(F32)
    rho = np.sqrt(s * s + z * z)
    P = np.zeros((nzz, ns), F32)
    fine = nz.fbm2(s * 55.0, z * 55.0, octaves=3, seed=seed + 3)
    grain = nz.value2(s * 240.0, z * 240.0, seed=seed + 5)

    d_cor = np.sqrt(s * s + (z - ZC) ** 2)
    d_cin = np.sqrt(s * s + (z - ZC_IN) ** 2)
    in_globe = rho <= 1.0
    in_cor = (z > Z_LIM) & (d_cor <= RC)
    inside = in_globe | in_cor

    # corneoscleral junction: line from the outer limbus to the inner angle
    zi_j = (R_SCL_IN ** 2 - (RC_IN ** 2 - ZC_IN ** 2)) / (2.0 * ZC_IN)
    si_j = math.sqrt(max(R_SCL_IN ** 2 - zi_j ** 2, 0.0))
    jz = Z_LIM + (s - S_LIM) * ((zi_j - Z_LIM) / (si_j - S_LIM))
    cavity = (rho < R_SCL_IN) | (d_cin < RC_IN)
    wall = inside & ~cavity
    cornea = wall & (z > jz)
    sclera = wall & ~cornea

    # --- sclera: dense lamellar collagen (striae parallel to the surface)
    lam_s = 0.5 + 0.5 * np.sin(rho * (2 * math.pi * 70.0) + fine * 3.0)
    P[sclera] = (0.70 + 0.16 * lam_s + 0.06 * (grain - 0.5))[sclera]
    # canal of Schlemm: a small dark lumen at the angle
    sch = np.hypot(s - (si_j + 0.012), z - (zi_j + 0.03)) < 0.013
    P[sclera & sch] = 0.08
    # --- cornea: lamellae parallel to its surface, bright epithelium/endothelium
    lam_c = 0.5 + 0.5 * np.sin(d_cor * (2 * math.pi * 95.0))
    cv = 0.58 + 0.16 * lam_c + 0.04 * fine
    cv = np.where((RC - d_cor) < 0.007, 0.95, cv)
    cv = np.where((d_cin - RC_IN) < 0.005, 0.85, cv)
    P[cornea] = cv[cornea]

    P[cavity & inside] = 0.08                    # default: vitreous tone
    post = z < Z_ORA
    # fovea centralis: the retina thins to a pit on the posterior pole
    pit = 0.024 * np.exp(-(s / 0.045) ** 2) * (z < 0)
    r_ret_in = R_RET_IN + pit
    # --- choroid: pigmented, vascular -> dark with speckled vessels
    cho = cavity & post & (rho >= R_CHO_IN) & (rho < R_SCL_IN)
    P[cho] = (0.10 + 0.16 * (grain > 0.78) + 0.04 * fine)[cho]
    # --- retina: inner limiting line, nuclear layers, photoreceptors
    ret = cavity & post & (rho >= r_ret_in) & (rho < R_CHO_IN)
    rr = (rho - r_ret_in) / np.maximum(R_CHO_IN - r_ret_in, 1e-4)
    rv = 0.42 + 0.30 * (rr < 0.18) + 0.10 * ((rr > 0.40) & (rr < 0.55)) + 0.22 * (rr > 0.80) + 0.04 * fine
    P[ret] = rv[ret]
    # ora serrata: the retina ends in little teeth
    teeth = (np.abs(np.sin(s * 70.0)) > 0.55) * 0.028
    ora = cavity & (z >= Z_ORA) & (z < Z_ORA + teeth) & (rho >= R_RET_IN) & (rho < R_CHO_IN)
    P[ora] = 0.40

    # --- ciliary body: a wedge along the inner sclera between the ora serrata
    #     and the iris root (bounded by polar angle), processes toward the lens
    theta = np.arctan2(s, z)
    th_root = math.atan2(S_ROOT - 0.01, Z_ROOT)
    th_ora = math.acos(Z_ORA / R_SCL_IN)
    u = np.clip((th_ora - theta) / (th_ora - th_root), 0.0, 1.0)      # 0 at the ora, 1 at the root
    thick = 0.026 + 0.080 * u ** 1.6
    proc = (u > 0.50)
    folds = 0.5 + 0.5 * np.sin(theta * 260.0)
    thick_p = thick + proc * (0.050 * np.clip((u - 0.5) * 4.0, 0, 1)) * (0.4 + 0.6 * folds)
    cil_zone = cavity & (theta >= th_root) & (theta <= th_ora) & (rho < R_SCL_IN)
    cil = cil_zone & (rho >= R_SCL_IN - thick_p)
    fib = 0.5 + 0.5 * np.sin((rho * 2.0 + theta * 1.5) * 160.0)    # oblique muscle fibres
    cval = np.where(rho >= R_SCL_IN - thick, 0.34 + 0.18 * fib, 0.24 + 0.12 * folds)
    cval = np.where(rho < R_SCL_IN - thick_p + 0.008, 0.07, cval)      # pigmented epithelium
    P[cil] = cval[cil]

    # --- lens: inside both spheres; onion lamellae, nucleus, bright capsule
    dfl = np.sqrt(s * s + (z - LF_C) ** 2)
    dbl = np.sqrt(s * s + (z - LB_C) ** 2)
    lens = (dfl <= LF_R) & (dbl <= LB_R)
    zc_l = LENS_EQ_Z - 0.03
    q = np.sqrt((s / LENS_EQ_S) ** 2 + ((z - zc_l) / 0.17) ** 2)
    edge = np.minimum(LF_R - dfl, LB_R - dbl)
    lv = 0.50 + 0.16 * np.cos(q * 2 * math.pi * 5.5) + 0.22 * np.clip(1 - q * 1.4, 0, 1) + 0.03 * fine
    lv = np.where(edge < 0.009, 0.98, lv)
    P[lens] = lv[lens]

    # --- zonule fibres: lens equator -> ciliary processes (on dark aqueous)
    th_eq = math.atan2(LENS_EQ_S, LENS_EQ_Z)
    zon_zone = cavity & ~lens & ~cil & (theta > th_eq - 0.03) & (theta < th_root + 0.30) & (
        rho > LENS_EQ_S * 0.0 + 0.70) & (rho < R_SCL_IN) & (s > LENS_EQ_S - 0.01)
    ang = np.arctan2(z - LENS_EQ_Z, s - LENS_EQ_S)
    fibres = np.abs(np.sin(ang * 26.0)) > 0.84
    P[zon_zone] = np.where(fibres, 0.42, 0.07)[zon_zone]

    # --- aqueous: anterior + posterior chambers (the iris is drawn at run time)
    aq = cavity & ~lens & ~cil & ~zon_zone & (z > lens_front(np.minimum(s, LF_R)) - 0.002) & (z > LENS_EQ_Z - 0.02)
    P[aq] = 0.07
    # --- vitreous body: faint fibrils, Cloquet's canal, hyaloid face
    vit = cavity & ~lens & ~cil & ~zon_zone & ~aq & (rho < r_ret_in) & ~ret & ~cho
    wisp = nz.fbm2(s * 6.0, z * 2.2, octaves=4, seed=seed + 11)
    cloq = np.exp(-((s - 0.035 * (1 - z)) / 0.03) ** 2) * (z < LENS_P)
    vv = 0.07 + 0.18 * np.clip(wisp * 1.7 - 0.1, 0, 1) ** 2 + 0.08 * cloq + 0.05 * (grain > 0.92)
    P[vit] = vv[vit]
    P[~inside] = 0.0
    return P.astype(F32)


# ============================================================================
# sclera albedo (equirectangular: rows = theta from the anterior pole, cols = phi)
# ============================================================================
SCL_NT, SCL_NP = 256, 512


def build_sclera(seed=0):
    rng = np.random.default_rng(seed + 101)
    T = np.zeros((SCL_NT, SCL_NP), F32)          # vessel darkness
    th_px = SCL_NT / math.pi
    ph_px = SCL_NP / (2 * math.pi)

    def draw(th, ph, vals):
        x = (np.asarray(ph) % (2 * math.pi)) * ph_px
        y = np.asarray(th) * th_px
        cut = np.flatnonzero(np.abs(np.diff(x)) > SCL_NP / 2)
        for sg in np.split(np.arange(len(x)), cut + 1):
            if len(sg) >= 2:
                rs.lines(T, x[sg][:-1], y[sg][:-1], x[sg][1:], y[sg][1:], vals[sg][:-1], vals[sg][1:],
                         mode="max", aa=True)

    def vessel(th, ph, dth, n, strength, depth=0, step=0.011):
        heading = 0.0
        ths, phs, vs = [], [], []
        for i in range(n):
            ths.append(th)
            phs.append(ph)
            vs.append(strength * (1.0 - 0.6 * i / n))
            heading = float(np.clip(heading + rng.normal(0, 0.32), -1.2, 1.2))
            th += dth * step * math.cos(heading)
            ph += step * math.sin(heading) / max(math.sin(th), 0.2)
            if th < THETA_LIM + 0.015 or th > math.pi - 0.04:
                break
            if depth < 3 and rng.random() < 0.07:
                vessel(th, ph, dth, int(n * 0.5), strength * 0.75, depth + 1, step)
        if len(ths) > 1:
            draw(np.array(ths), np.array(phs), np.array(vs, F32))

    # conjunctival / episcleral vessels, thickest toward the canthi (nasal/temporal)
    for _ in range(46):
        side = 0.0 if rng.random() < 0.5 else math.pi
        ph0 = side + rng.normal(0, 0.55) if rng.random() < 0.7 else rng.random() * 2 * math.pi
        vessel(math.radians(rng.uniform(72, 100)), ph0, -1.0, int(rng.integers(28, 58)), rng.uniform(0.45, 0.85))
    # anterior ciliary arteries leaving each rectus tendon toward the limbus
    for (_, az, mm, _) in MUSCLES:
        for off in (-0.14, 0.0, 0.14):
            vessel(THETA_LIM + (mm + 0.6) * MM, math.radians(az) + off, -1.0, 22, 0.8)
    # long posterior ciliary arteries along the horizontal meridian
    for ph0 in (0.0, math.pi):
        ths = np.linspace(math.radians(160), math.radians(80), 60)
        phs = ph0 + 0.03 * np.sin(np.linspace(0, 9, 60))
        draw(ths, phs, np.linspace(0.75, 0.45, 60).astype(F32))
    # short posterior ciliary arteries around the nerve exit
    for k in range(14):
        vessel(math.radians(rng.uniform(150, 160)), k * 2 * math.pi / 14 + rng.normal(0, 0.12), -1.0,
               int(rng.integers(6, 12)), 0.6)
    # four vortex veins just behind the equator, oblique quadrants (star shaped)
    for az in (45, 135, 225, 315):
        for j in range(6):
            a = j * 2 * math.pi / 6 + rng.normal(0, 0.25)
            n = 10
            ths = math.radians(104) + 0.013 * np.arange(n) * math.cos(a)
            phs = math.radians(az) + 0.013 * np.arange(n) * math.sin(a) / 0.97
            draw(ths, phs, np.linspace(0.9, 0.3, n).astype(F32))
    th = (np.arange(SCL_NT, dtype=F32)[:, None] + 0.5) / th_px
    ph = (np.arange(SCL_NP, dtype=F32)[None, :] + 0.5) / ph_px
    # capillary haze near the limbus
    haze = np.clip(nz.ridged2(ph * 16.0, th * 24.0, octaves=3, seed=seed + 7) - 0.6, 0, 1) * 1.7
    near = np.clip(1.0 - (th - THETA_LIM) / 0.5, 0, 1) ** 2
    T = np.maximum(T, (haze * near).astype(F32) * 0.45)
    stip = nz.value2(ph * 70.0, th * 70.0, seed=seed + 9)
    alb = 1.0 - 0.62 * np.clip(T, 0, 1) - 0.07 * stip
    # greyish limbal zone (the sclera is thinner and translucent there)
    alb = alb * (0.72 + 0.28 * np.clip((th - THETA_LIM) / 0.14, 0, 1))
    return alb.astype(F32)


# ============================================================================
# iris albedo over (rho, angle):  rho 0 = pupil margin, 1 = iris root
# ============================================================================
IRIS_NR, IRIS_NA = 72, 720
COLLARETTE = 0.32


def build_iris(seed=0):
    rho = (np.arange(IRIS_NR, dtype=F32)[:, None] + 0.5) / IRIS_NR
    a = (np.arange(IRIS_NA, dtype=F32)[None, :] + 0.5) / IRIS_NA * 2 * math.pi
    rho = np.broadcast_to(rho, (IRIS_NR, IRIS_NA))
    a = np.broadcast_to(a, (IRIS_NR, IRIS_NA))
    # radial trabeculae: wavy spokes (fewer, bolder ones in the pupillary zone)
    warp = 0.07 * nz.perlin2(a * 3.0, rho * 2.5, seed=seed + 21) + 0.025 * np.sin(rho * 9.0 + a * 2.0)
    sp_out = 0.5 + 0.5 * np.cos((a + warp) * 24.0)
    sp_in = 0.5 + 0.5 * np.cos((a + warp * 0.6) * 16.0)
    spokes = np.where(rho < COLLARETTE, sp_in, sp_out) ** 1.3
    jitter = nz.value2(a * 22.0, rho * 5.0, seed=seed + 22)
    base = 0.24 + 0.70 * spokes * (0.60 + 0.40 * jitter)
    # collarette: raised zig-zag ring
    rc = COLLARETTE + 0.028 * np.sin(a * 11.0 + 1.3) + 0.012 * np.sin(a * 23.0)
    coll = np.exp(-((rho - rc) / 0.028) ** 2)
    base = np.maximum(base, 0.35 + 0.65 * coll)
    # pupillary zone darker and finer
    base = np.where(rho < rc - 0.03, base * 0.80, base)
    # crypts of Fuchs: dark radial lacunae either side of the collarette and at the periphery
    f1, _, cid = nz.worley2(a * 8.0, rho * 7.0, seed=seed + 24)
    zone = ((rho > rc + 0.03) & (rho < rc + 0.22)) | ((rho > 0.80) & (rho < 0.92))
    crypt = (f1 < 0.33) & zone & ((cid & np.uint32(3)) != 0)
    base = np.where(crypt, 0.05 + 0.10 * f1, base)
    # contraction furrows: broken concentric arcs in the ciliary zone
    brk = nz.value2(a * 2.5, rho * 1.5, seed=seed + 25) > 0.42
    for r0 in (0.62, 0.74, 0.86):
        base = base - 0.30 * np.exp(-((rho - r0) / 0.014) ** 2) * brk
    # pupillary ruff: beaded pigment rim at the margin
    ruff = rho < 0.06
    base = np.where(ruff, 0.55 + 0.40 * (np.sin(a * 60.0) > 0.0), base)
    # limbal darkening toward the root
    base = base * (1.0 - 0.92 * np.clip((rho - 0.80) / 0.20, 0, 1) ** 1.2)
    return np.clip(base, 0.02, 1.0).astype(F32)


# ============================================================================
# optic nerve cut end: fascicles, septa, central artery & vein, sheaths
# ============================================================================
def build_nerve_cap(n=128, seed=0):
    """Square map over [-RN, RN]^2 in the (NB2, NB1) basis."""
    u = (np.arange(n, dtype=F32) + 0.5) / n * 2 - 1
    x, y = np.meshgrid(u * RN, u * RN)
    s = np.sqrt(x * x + y * y)
    f1, f2, _ = nz.worley2(x * 60.0, y * 60.0, seed=seed + 31)
    fasc = np.where(f2 - f1 < 0.11, 0.16, 0.58 + 0.16 * (f1 < 0.22))
    img = np.where(s < RN_CORE, fasc, 0.0)
    img = np.where((s >= RN_CORE - 0.006) & (s < RN_CORE), 0.85, img)      # pia
    img = np.where((s >= RN_CORE) & (s < RN - 0.026), 0.06, img)           # subarachnoid space
    img = np.where((s >= RN - 0.026) & (s <= RN), 0.88, img)              # dura
    for cx, r_out, r_in in ((-0.017, 0.016, 0.010), (0.016, 0.019, 0.013)):   # artery, vein
        d = np.sqrt((x - cx) ** 2 + y * y)
        img = np.where(d < r_out, 0.92, img)
        img = np.where(d < r_in, 0.03, img)
    return img.astype(F32)


# ============================================================================
# rectus muscles: geodesic wrap around the globe, then a straight belly to the
# annulus of Zinn around the nerve; stored as point clouds of the outer surface
# ============================================================================
def _ring_point(az):
    return (N_END + ANNULUS_R * (math.cos(az) * NB2 + math.sin(az) * NB1)).astype(F32)


def muscle_path(az, ins_mm):
    """Spine of one rectus: returns (P_ins, e1, e2, b, phiT, O, rT).

    The spine runs along the great circle through the insertion and the
    origin O, wraps to the tangent point at angle ``phiT`` (radius ``rT``)
    and then leaves the globe in a straight line to O.
    """
    th = THETA_LIM + ins_mm * MM
    P = np.array([math.sin(th) * math.cos(az), math.sin(th) * math.sin(az), math.cos(th)], F32)
    O = _ring_point(az)
    e1 = P
    e2 = O - float(O @ e1) * e1
    e2 = e2 / float(np.linalg.norm(e2))
    b = np.cross(e1, e2).astype(F32)
    phiO = math.atan2(float(O @ e2), float(O @ e1))
    rT = 1.07
    phiT = max(phiO - math.acos(min(rT / float(np.linalg.norm(O)), 0.999)), 0.05)
    return P, e1, e2, b, phiT, O, rT


def build_muscles(spacing, seed=0):
    """Point clouds of the four recti.  Returns a dict of arrays:
    points, normals, albedo, ids, gloss (tendon sheen) and per-muscle label
    anchors {label: (point, normal)} in object space."""
    rng = np.random.default_rng(seed + 41)
    P_, N_, A_, I_, G_ = [], [], [], [], []
    anchors = {}
    for mid, (key, az_deg, ins_mm, label) in enumerate(MUSCLES):
        az = math.radians(az_deg)
        _, e1, e2, b, phiT, O, rT = muscle_path(az, ins_mm)
        tendon = TENDON_MM[key] * MM
        # ---------------------------------------------- wrapped part (dome band)
        L_wrap = phiT
        nu = max(int(L_wrap / spacing), 6)
        for i in range(nu):
            ph = (i + 0.5) / nu * phiT
            ten = float(np.clip(1.0 - ph / tendon, 0.0, 1.0))           # 1 at the insertion
            grow = float(np.clip(ph / max(tendon * 1.6, 1e-3), 0.0, 1.0))
            W = 0.84 * ten + 0.50 * (1 - ten)
            H = 0.025 + 0.19 * grow ** 0.8
            sdir = math.cos(ph) * e1 + math.sin(ph) * e2                 # spine (unit sphere)
            tdir = -math.sin(ph) * e1 + math.cos(ph) * e2
            nv = max(int(W / spacing * 1.15), 6)
            v = np.linspace(-1.0, 1.0, nv, dtype=F32)
            ang = v * (W * 0.5)
            dirs = sdir[None, :] * np.cos(ang)[:, None] + b[None, :] * np.sin(ang)[:, None]
            dome = np.sqrt(np.clip(1 - v * v, 0, 1))
            r = 1.004 + H * dome
            pts = dirs * r[:, None]
            slope = -v / np.maximum(dome, 0.2) * (H / max(W * 0.5, 1e-3))
            side = np.cross(tdir[None, :], dirs)
            nrm = dirs + side * slope[:, None]
            nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
            fib = 0.5 + 0.5 * np.sin(v * math.pi * 6.0 + 0.7 * mid + 0.3 * math.sin(ph * 9))
            alb = np.where(ten > 0.05, 0.62 + 0.14 * fib, 0.28 + 0.24 * fib)
            P_.append(pts.astype(F32))
            N_.append(nrm.astype(F32))
            A_.append(alb.astype(F32))
            G_.append(np.full(nv, 0.9 if ten > 0.05 else 0.25, F32))
            I_.append(np.full(nv, mid, np.int16))
        # ---------------------------------------------- free belly (elliptic tube)
        C0 = (math.cos(phiT) * e1 + math.sin(phiT) * e2) * rT
        L_free = float(np.linalg.norm(O - C0))
        tdir = (O - C0) / L_free
        hdir = np.cross(tdir, b)
        if float(hdir @ C0) < 0:
            hdir = -hdir
        nu = max(int(L_free / spacing), 6)
        for i in range(nu):
            u = (i + 0.5) / nu
            W = 0.50 * (1 - u) + 0.34 * u
            H = (0.24 * (1 - u) + 0.21 * u) * (1.0 + 0.30 * math.sin(u * math.pi))
            C = C0 + tdir * (L_free * u)
            per = math.pi * (W + H) * 0.5
            nw = max(int(per / spacing * 1.15), 10)
            om = np.linspace(0, 2 * math.pi, nw, endpoint=False, dtype=F32)
            ca, sa = np.cos(om)[:, None], np.sin(om)[:, None]
            pts = C[None, :] + ca * (W * 0.5) * b[None, :] + sa * (H * 0.5) * hdir[None, :]
            nrm = ca / (W * 0.5) * b[None, :] + sa / (H * 0.5) * hdir[None, :]
            nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
            fib = 0.5 + 0.5 * np.sin(np.cos(om) * math.pi * 6.0 + 0.7 * mid)
            P_.append(pts.astype(F32))
            N_.append(nrm.astype(F32))
            A_.append((0.28 + 0.24 * fib).astype(F32))
            G_.append(np.full(nw, 0.25, F32))
            I_.append(np.full(nw, mid, np.int16))
        # ---------------------------------------------- cut end of the belly
        Wc, Hc = 0.17, 0.105
        nr = max(int(Wc / spacing), 4)
        caps = []
        for j in range(nr + 1):
            rr = j / nr
            nw = max(int(2 * math.pi * rr * Wc / spacing), 1)
            om = np.linspace(0, 2 * math.pi, nw, endpoint=False, dtype=F32)
            caps.append(O[None, :] + rr * (np.cos(om)[:, None] * Wc * b[None, :]
                                           + np.sin(om)[:, None] * Hc * hdir[None, :]))
        cp = np.concatenate(caps).astype(F32)
        q = np.sqrt((((cp - O) @ b) / Wc) ** 2 + (((cp - O) @ hdir) / Hc) ** 2)
        speck = nz.value2(cp[:, 0] * 80 + mid * 7, cp[:, 1] * 80 + cp[:, 2] * 80, seed=seed + 43)
        P_.append(cp)
        N_.append(np.repeat(tdir[None, :], len(cp), 0).astype(F32))
        A_.append(np.where(q > 0.84, 0.92, 0.30 + 0.35 * (speck > 0.55)).astype(F32))
        G_.append(np.full(len(cp), 0.1, F32))
        I_.append(np.full(len(cp), mid, np.int16))
        # label anchor: crest of the belly a little behind the tangent point
        Ca = C0 + tdir * (L_free * 0.22)
        Ha = (0.24 * 0.78 + 0.21 * 0.22) * (1.0 + 0.30 * math.sin(0.22 * math.pi)) * 0.5
        anchors[label] = ((Ca + hdir * Ha).astype(F32), hdir.astype(F32))
        _ = rng  # (reserved for jitter; geometry is deterministic)
    pts = np.concatenate(P_).astype(F32)
    nrm = np.concatenate(N_).astype(F32)
    alb = np.concatenate(A_).astype(F32)
    gl = np.concatenate(G_).astype(F32)
    ids = np.concatenate(I_).astype(np.int16)
    keep = np.linalg.norm(pts, axis=1) > 1.0015
    return dict(points=pts[keep], normals=nrm[keep], albedo=alb[keep], gloss=gl[keep], ids=ids[keep],
                anchors=anchors)
