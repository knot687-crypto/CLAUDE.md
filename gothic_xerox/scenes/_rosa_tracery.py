"""Tracery of the great rose (Plate VIII, ROSA) -- built once per canvas size.

All geometry lives in polar coordinates around the window centre, in units of
the glass radius (``u`` right, ``v`` up, angle ``a`` measured clockwise from
the top).  Every member is a 2D distance function evaluated after folding the
angle by the member's own symmetry; the union of members is a single *stone
SDF* ``S`` (R units, negative = stone).  Stone is anti-aliased from ``S``.

Cell-grid hinting: a stroke's half-width is never less than half the extent of
one terminal cell measured along the stroke's normal
(``0.5 * (|n_u| * cell_w + |n_v| * cell_h)``), so every lead / mullion leaves
at least one cell of dark between two panes whatever its orientation -- a
horizontal saddle bar is 4 px tall, a vertical one 2 px wide.

Panes are labelled analytically (which ring, which sector, which band, which
quadrant) rather than by flood fill, so labels are exact, stable across
sizes and carry their own metadata (zone, ring, angle) for the ignition
sequence.
"""
from __future__ import annotations

import math

import numpy as np

TAU = 2.0 * math.pi
F32 = np.float32
BIG = F32(1.0e3)

# radii in units of the glass radius
RA = 0.22           # oculus ring (centre line)
RS = 0.56           # springing radius of the petal heads
KA = 1.6            # arch radius / half-span (2 = equilateral)
RB = 0.9            # ring between the petals / cusped circles and the beads
RO = 1.04           # outer edge of the glass (the ring of beads)
RF = 1.2            # outer edge of the frame mouldings
N_PET = 12
N_RND = 36

# pane zones
Z_OC, Z_LOBE, Z_BODY, Z_HEAD, Z_SPAN, Z_RND, Z_CORNER = range(7)


def fold(a, n, off=0.0):
    """Angle relative to the nearest of ``n`` axes at ``off + k*TAU/n``: (phi, k)."""
    s = TAU / n
    k = np.floor((a - off) / s + 0.5)
    return (a - off - k * s).astype(F32), (k.astype(np.int64) % n)


def arch():
    al = TAU / N_PET
    xs, ys = RS * math.cos(al / 2), RS * math.sin(al / 2)
    ra = KA * ys
    cy = ys - ra
    apex = xs + math.sqrt(ra * ra - cy * cy)
    return xs, ys, ra, cy, apex


def build(u, v, R, cw, ch):
    """Stone SDF, pane labels and metadata for pixel coords ``u, v`` (R units).

    ``R`` = pixels per unit (pixel height), ``cw, ch`` = one cell in R units.
    """
    px = 1.0 / R
    rho = np.hypot(u, v).astype(F32)
    a = np.arctan2(u, v).astype(F32)
    rr = np.maximum(rho, 1e-6)
    ru, rv = u / rr, v / rr          # radial unit vector
    tu, tv = rv, -ru                 # tangential (clockwise)

    def hw(nu, nv, hw_px, k=1.0):
        return np.maximum(hw_px * px, 0.5 * k * (np.abs(nu) * cw + np.abs(nv) * ch))

    S = np.full(rho.shape, BIG, F32)
    pid = np.full(rho.shape, -1, np.int64)
    big = R >= 118.0       # level of detail: extra leading on large canvases
    mid = R >= 96.0
    w_main = 1.2 + 0.008 * R
    w_mull = 0.7 + 0.004 * R
    w_lead = 0.5
    k_lead = 0.4

    def un(x):
        np.minimum(S, x.astype(F32), out=S)

    # ---------------------------------------------------------------- rings
    hwA = hw(ru, rv, w_main)
    hwB = hw(ru, rv, w_main)
    un(np.abs(rho - RA) - hwA)
    un(np.abs(rho - RB) - hwB)
    un(RO - rho)

    # -------------------------------------------------------------- oculus
    ri = RA - (w_main + 0.5) * px
    rl, pl, rc = 0.56 * ri, 0.40 * ri, 0.40 * ri
    phi6, k6 = fold(a, 6)
    X6, Y6 = rho * np.cos(phi6), rho * np.sin(phi6)
    sd_foil = np.hypot(X6 - rl, Y6) - pl
    inner = rho < RA
    un(np.where(inner, -sd_foil - 0.45 * px, BIG))
    if mid:  # leaded centre and lobes
        un(np.abs(rho - rc) - hw(ru, rv, w_lead, k_lead))
        phi6e, _ = fold(a, 6, TAU / 12)
        d6 = np.where((rho > rc) & inner, np.abs(rho * np.sin(phi6e)), BIG)
        un(d6 - hw(tu, tv, w_lead, k_lead))
        pid = np.where(inner, np.where(rho < rc, 0, 10 + k6), pid)
    else:   # one glass with a dark boss
        un(rho - (1.2 + 0.02 * R) * px)
        pid = np.where(inner, 0, pid)

    # -------------------------------------------------------------- petals
    xs, _ys, ra, cy, apex = arch()
    al = TAU / N_PET
    phiP, kP = fold(a, N_PET)
    XP = rho * np.cos(phiP)
    YPs = rho * np.sin(phiP)
    YP = np.abs(YPs)
    zone_p = (rho >= RA) & (rho < RB)
    # mullions on the sector edges, tapering out like the spokes of a wheel
    w_in, w_out = w_mull, w_mull + 0.5 + 0.01 * R
    phiE, kE = fold(a, N_PET, al / 2)
    XE = rho * np.cos(phiE)
    YE = rho * np.sin(phiE)
    dm = np.hypot(YE, XE - np.clip(XE, RA, RS))
    taper = w_in + (w_out - w_in) * np.clip((XE - RA) / (RS - RA), 0.0, 1.0)
    un(dm - np.maximum(taper * px, 0.5 * (np.abs(tu) * cw + np.abs(tv) * ch)))
    # pointed heads: the arch is offset inwards by the mullion's top half-width
    off = w_out * px
    dc = np.hypot(XP - xs, YP - cy)
    above = XP >= xs
    head = above & (dc < ra - off)
    S_arch = np.where(above, ra - off - dc, BIG)
    # cusped circles between the heads: the largest circle keeping a cell of stone
    ce = (math.cos(al / 2), math.sin(al / 2))
    best = (0.0, RS)
    for r in np.linspace(RS, RB, 300):
        g_arch = math.hypot(r * ce[0] - xs, r * ce[1] - cy) - (ra - off)
        g_ring = (RB - (w_main + 0.5) * px) - r
        rad = min(g_arch - 2.2 * px, g_ring - 2.5 * px)
        if rad > best[0]:
            best = (rad, r)
    r_sr, r_sc = best
    qs = np.hypot(XE - r_sc, YE)
    un(np.where(zone_p, np.maximum(S_arch, r_sr - qs), BIG))
    if r_sr * R > 9.5:  # quatrefoil cusping inside the circles
        psi = np.arctan2(YE, XE - r_sc)
        psi = psi - (TAU / 4) * np.floor(psi / (TAU / 4) + 0.5)
        sd4 = np.hypot(qs * np.cos(psi) - 0.52 * r_sr, qs * np.sin(psi)) - 0.5 * r_sr
        un(np.where(zone_p & (qs < 1.06 * r_sr), -sd4 - 0.45 * px, BIG))
    # saddle bars (concentric irons) across the petal bodies
    nb = 2 if big else (1 if mid else 0)
    bars = [RA + (RS - RA) * (j + 1) / (nb + 1) for j in range(nb)]
    band = np.zeros(rho.shape, np.int64)
    for rb_ in bars:
        sel = (XP < xs) & zone_p
        un(np.where(sel, np.abs(rho - rb_), BIG) - hw(ru, rv, w_lead, k_lead))
        band += rho > rb_
    side = np.zeros(rho.shape, np.int64)
    if big:  # a central lead down each petal
        sel = zone_p & (XP < apex)
        un(np.where(sel, np.abs(YPs), BIG) - hw(tu, tv, w_lead, k_lead))
        side = (YPs > 0).astype(np.int64)
    p_body = 100 + kP * 20 + band + 5 * side
    p_head = 100 + kP * 20 + 15
    p_span = 400 + kE
    pid = np.where(zone_p & ~above, p_body, pid)
    pid = np.where(zone_p & head, p_head, pid)
    pid = np.where(zone_p & above & ~head & (qs < r_sr), p_span, pid)

    # --------------------------------------------------- ring of beads
    zin = RB + (w_main + 0.5) * px
    r_c = 0.5 * (zin + RO)
    mt = 0.5 * max(cw, ch) + 0.8 * px
    r_r = min(0.5 * (RO - zin) - 0.3 * px, r_c * math.sin(TAU / N_RND / 2) - mt)
    phiR, kR = fold(a, N_RND, TAU / N_RND / 2)
    XR = rho * np.cos(phiR)
    YR = rho * np.sin(phiR)
    q = np.hypot(XR - r_c, YR)
    zone_r = (rho >= RB) & (rho < 1.2)
    un(np.where(zone_r, r_r - q, BIG))
    pid = np.where(zone_r & (q < r_r), 600 + kR * 4, pid)

    # -------------------------------------------------------- labels/meta
    cov = np.clip(0.5 - S * R, 0.0, 1.0).astype(F32)
    glass = (S > 0) & (pid >= 0)
    keys = np.unique(pid[glass])
    pos = np.clip(np.searchsorted(keys, pid), 0, len(keys) - 1)
    lab = np.where((pid >= 0) & (keys[pos] == pid), pos, -1).astype(np.int32)
    n = len(keys)
    g = glass.reshape(-1)
    lf = lab.reshape(-1)
    wsel = np.flatnonzero(g & (lf >= 0))
    area = np.bincount(lf[wsel], minlength=n).astype(F32)
    cu = np.bincount(lf[wsel], weights=u.reshape(-1)[wsel], minlength=n) / np.maximum(area, 1)
    cv = np.bincount(lf[wsel], weights=v.reshape(-1)[wsel], minlength=n) / np.maximum(area, 1)
    zone = np.zeros(n, np.int64)
    sub = np.zeros(n, np.int64)
    kk = np.zeros(n, np.int64)
    for i, p in enumerate(keys):
        p = int(p)
        if p == 0:
            zone[i] = Z_OC
        elif p < 100:
            zone[i], kk[i] = Z_LOBE, p - 10
        elif p < 400:
            k_, r_ = divmod(p - 100, 20)
            kk[i] = k_
            if r_ == 15:
                zone[i] = Z_HEAD
            else:
                zone[i], sub[i] = Z_BODY, r_ % 5
        elif p < 600:
            zone[i], kk[i] = Z_SPAN, p - 400
        else:
            k_, qd = divmod(p - 600, 4)
            zone[i], kk[i], sub[i] = Z_RND, k_, qd
    # glints: lead junctions that catch the lamp
    gl = []
    for k in range(N_PET):
        ax = k * al
        ex = ax + al / 2
        gl.append((RA * math.sin(ex), RA * math.cos(ex)))
        gl.append((RS * math.sin(ex), RS * math.cos(ex)))
        gl.append((apex * math.sin(ax), apex * math.cos(ax)))
        gl.append((r_sc * math.sin(ex), r_sc * math.cos(ex)))
    for k in range(N_RND):
        ax = k * TAU / N_RND + TAU / N_RND / 2
        gl.append((r_c * math.sin(ax), r_c * math.cos(ax)))
    return dict(
        cov=cov, S=S, lab=lab, n=n, area=area, cu=cu.astype(F32), cv=cv.astype(F32),
        zone=zone, sub=sub, k=kk, nbars=nb, glints=np.array(gl, F32),
        r_sr=r_sr, r_sc=r_sc, r_r=r_r, r_c=r_c, apex=apex,
    )


def mouldings(u, v, R):
    """Faint stone lines of the frame: roll mouldings, voussoir joints, bay."""
    px = 1.0 / R
    rho = np.hypot(u, v)
    a = np.arctan2(u, v)
    img = np.zeros(rho.shape, F32)

    def line(d, wpx, val):
        c = np.clip((wpx * px - d) * R + 0.5, 0.0, 1.0) * val
        np.maximum(img, c.astype(F32), out=img)

    for r_, val in ((1.07, 0.9), (1.11, 0.55), (1.15, 0.8), (1.19, 0.45)):
        line(np.abs(rho - r_), 0.5, val)
    phi, _ = fold(a, 40, TAU / 80)
    band = (rho > 1.07) & (rho < 1.19)
    line(np.where(band, np.abs(rho * np.sin(phi)), BIG), 0.45, 0.4)
    # the square bay and its jamb shafts
    box = np.maximum(np.abs(u), np.abs(v))
    line(np.abs(box - 1.25), 0.5, 0.55)
    for x_ in (1.32, 1.38):
        line(np.where(np.abs(v) < 5.0, np.abs(np.abs(u) - x_), BIG), 0.5, 0.35)
    return img
