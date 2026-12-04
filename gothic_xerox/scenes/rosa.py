"""ROSA -- Plate VIII: the great rose window, igniting.

Storyboard (36 s, loops seamlessly)
-----------------------------------
 0-2 s    NOX.  The rose is a wheel of black stone; the glass holds only a
          little starlight (a dotted ghost of the tracery) and the oculus
          smoulders with the last ember of the previous cycle.
 2-12.5   IGNITIO.  Light catches pane by pane along an Archimedean spiral
          (3 turns, accelerating): the oculus, the twelve lancet petals and
          their pointed heads, the twelve cusped circles between the heads,
          the ring of 36 beads.  Each pane strikes like a candle wick -- a
          white flash with a small 4-point spark -- then settles to its own
          glass tone (petals alternate light / dark glass).  Engraved callouts
          (LANCEOLAE, ROTULAE, MARGARITAE) are lettered as their zone lights.
 12.5-18  FLAGRATIO.  The whole rose blazes: the glass overexposes to white,
          a star bursts in the oculus, shafts of light fan out sideways and
          down through the dusty nave.
 18-24    The light breathes; cloud shadows drift across the glass so panes
          brighten and dim in slow travelling patches; dust motes glitter
          where they cross the beams.
 24-33    EXTINCTIO.  The panes go out from the rim inwards (the spiral
          reversed), each falling to a flickering ember, then to starlight.
 33-36    The oculus smoulders last -- and is the first to strike again.
 Scan bar: every pane the copier lamp crosses flares white, the lead
 junctions under it throw sparks (twinkling star glints), the panes it has
 passed keep a short afterglow -- in the dark phase the lamp lights a
 travelling band of the rose.

Technique
---------
Tracery (``_rosa_tracery``): a polar distance-function model -- rings,
tapering radial mullions, pointed arch heads (offset arcs), a cusped
sexfoil, saddle bars, quatrefoil-cusped circles, a ring of beads -- folded by
each member's own symmetry and unioned into one stone SDF, anti-aliased.
Stroke widths are *cell-hinted*: never thinner than one terminal cell
measured along the stroke's normal, so every lead line survives the 2x4
sub-cell raster as a clean dark separation.  Detail is level-of-detail
gated by the window radius (leaded oculus, saddle bars, central leads and
quatrefoil cusps appear only when they can be resolved).  Panes are
labelled analytically (ring / sector / band), ~70-140 panes with exact
centroids, extents and zones; stone stays black, so pane outlines come out
as shape glyphs and pane bodies as hatching.  The plate's hatch ramp drops
the letters (`` .,:;=+*#%&@``) so mid-tone glass reads as leading, not text.

Light is computed **per pane** (a few hundred floats per frame): ignition /
extinction times from the spiral order, flash and ember curves, a periodic
cloud field sampled at the pane centroids (noise sampled on a circle in
time, so t and t+36 s agree exactly), a global blaze / breath gain and the
scan-bar flare.  One gather paints the panes over a static per-pixel glass
texture (anisotropic value-noise streaks, a different grain per pane).

God rays: pane emission (excluding the lamp flare) is gathered at half
resolution and radially blurred towards a point just above the oculus
(14 precomputed gather indices -- screen-space light scattering), then
masked by a 1D angular beam profile (eleven drifting Gaussian shafts,
mostly sideways and down, plus fine striations) and outward-travelling dust
puffs, soft-saturated, and laid over the dark wall beyond the frame.  Dust
motes ride periodic orbits; their brightness is the ray field under them
times a sharp twinkle.  Sparks are small 4-point star stamps.
"""
from __future__ import annotations

import math

import numpy as np

from ..engine import noise as nz
from ..engine.scene import Scene
from . import _rosa_tracery as tr

TAU = 2.0 * math.pi
F32 = np.float32
T_LOOP = 36.0
IGN0, IGN1 = 1.9, 12.4      # spiral ignition window
EXT0, EXT1 = 24.0, 33.0     # extinction window (rim first, oculus last)
NBIN = 720                  # angular bins of the beam profile
K_RAY = 14                  # radial-blur taps
RAY_S = 0.925               # scale per tap
RAY_DECAY = 0.93
NIGHT = 0.3                # starlight in the glass when the rose is dark


def _ss(e0, e1, x):
    t = np.clip((np.asarray(x, dtype=F32) - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _h01(i, seed):
    i = np.asarray(i, dtype=np.int64)
    return ((nz.hash2(i, np.full_like(i, seed), 7) >> np.uint32(8)).astype(F32) * F32(1.0 / 16777216.0))


def gain(tau):
    """Global light level of the glass (scalar or array of loop times)."""
    tau = np.asarray(tau, dtype=F32)
    surge = _ss(12.4, 14.2, tau) * (1.0 - _ss(15.0, 18.6, tau))
    breath = 0.07 * np.sin(TAU * tau / 4.5) * _ss(15.5, 18.0, tau) * (1.0 - _ss(23.0, 25.0, tau))
    dim = 0.16 * _ss(20.0, 25.0, tau)
    return 1.0 + 0.8 * surge + breath - dim


def _star(size, ratio=0.55):
    """Offsets and weights of a 4-point star with short diagonal rays."""
    oy, ox, wt = [0], [0], [1.0]
    L = int(size)
    for d in range(1, L + 1):
        fall = (1.0 - d / (L + 1.0)) ** 1.6
        for sx_ in (-1, 1):
            oy.append(0), ox.append(sx_ * d), wt.append(fall)
        if d <= int(round(L * ratio)):
            for sy_ in (-1, 1):
                oy.append(sy_ * d), ox.append(0), wt.append(fall)
        if d <= max(1, L // 3):
            for sx_ in (-1, 1):
                for sy_ in (-1, 1):
                    oy.append(sy_ * d), ox.append(sx_ * d), wt.append(0.5 * fall)
    return np.array(oy, np.int64), np.array(ox, np.int64), np.array(wt, F32)


class Plate(Scene):
    NAME = "rosa"
    PLATE = "VIII"
    TITLE = "ROSA"
    SUBTITLE = "rosa mystica"
    DURATION = T_LOOP
    SX, SY = 2, 4
    RAMP = " .,:;=+*#%&@"          # no letters: mid-tone glass hatches like leading
    XEROX = {"grain": 0.04, "vignette": 0.2, "dropout": 0.008}

    _cache = {}

    # ------------------------------------------------------------------ setup
    def setup(self, f):
        key = (f.h, f.w, round(f.aspect, 4), self.seed)
        st = Plate._cache.get(key)
        if st is None:
            st = self._build(f)
            Plate._cache[key] = st
        self.__dict__.update(st)

    def _build(self, f):
        h, w, asp = f.h, f.w, f.aspect
        R = min((0.5 * h - 2.5) / tr.RF, 0.36 * w * asp)
        cx, cy = 0.5 * w, 0.5 * h
        ys, xs = np.mgrid[0:h, 0:w].astype(F32)
        u = ((xs + 0.5 - cx) * asp / R).astype(F32)
        v = (-(ys + 0.5 - cy) / R).astype(F32)
        cw, ch = f.sx * asp / R, f.sy / R
        G = tr.build(u, v, R, cw, ch)
        n = G["n"]
        zone, sub, kk = G["zone"], G["sub"], G["k"]
        seed = self.seed
        hs = _h01(np.arange(n), seed + 1)
        # ---- glass tone per pane (kept mid-tone: blaze overexposes them)
        tone = np.zeros(n, F32)
        hk = _h01(kk, seed + 11)                      # one hash per petal / sector
        tone[zone == tr.Z_OC] = 0.78
        sel = zone == tr.Z_LOBE
        tone[sel] = 0.6 + 0.06 * hs[sel]
        sel = (zone == tr.Z_BODY) | (zone == tr.Z_HEAD)
        tone[sel] = np.where(kk[sel] % 2 == 0, 0.68, 0.46) + 0.06 * (hk[sel] - 0.5) \
            + 0.05 * (zone[sel] == tr.Z_HEAD) - 0.05 * (sub[sel] % 5 == 0) * (G["nbars"] > 0) \
            + 0.04 * (hs[sel] - 0.5) * (G["nbars"] > 0)
        tone[zone == tr.Z_SPAN] = 0.74
        sel = zone == tr.Z_RND
        tone[sel] = np.where(kk[sel] % 3 == 0, 0.74, 0.5) + 0.04 * (hs[sel] - 0.5)
        # ---- spiral ignition order
        cu, cv = G["cu"], G["cv"]
        rp = np.hypot(cu, cv)
        ap = (np.arctan2(cu, cv) % TAU) / TAU
        sig = 3.0 * rp / tr.RO + ap
        sig[zone == tr.Z_OC] = 0.0
        rank = np.empty(n, F32)
        rank[np.argsort(sig, kind="stable")] = np.arange(n, dtype=F32) / max(n - 1, 1)
        s = 0.5 * sig / max(float(sig.max()), 1e-6) + 0.5 * rank
        h2_ = _h01(np.arange(n), seed + 2)
        t_on = (IGN0 + (IGN1 - IGN0) * s + 0.12 * (h2_ - 0.5)).astype(F32)
        t_off = (EXT0 + (EXT1 - EXT0) * (1.0 - s) ** 0.85 + 0.3 * (hs - 0.5)).astype(F32)
        fl_k = (7 + np.floor(_h01(np.arange(n), seed + 3) * 17)).astype(F32)
        fl_ph = (_h01(np.arange(n), seed + 4) * TAU).astype(F32)
        # ---- per-pixel glass texture
        lab = G["lab"]
        tex = 1.0
        lab0 = np.maximum(lab, 0)
        th = (_h01(np.arange(n), seed + 5) * math.pi)[lab0]
        X, Y = xs * asp, ys
        along = X * np.cos(th) + Y * np.sin(th)
        across = -X * np.sin(th) + Y * np.cos(th)
        streak = nz.value2(along * 0.035, across * 0.22, seed + 6)
        tex = tex * (0.93 + 0.14 * streak)
        gtex = np.where(lab >= 0, (1.0 - G["cov"]) * tex, 0.0).astype(F32)
        lab_idx = np.where(lab >= 0, lab, n).astype(np.int32)
        # pane extents on the page (for the scan bar)
        gl = np.flatnonzero((lab.reshape(-1) >= 0) & (G["S"].reshape(-1) > 0))
        lg = lab.reshape(-1)[gl]
        xpg = (xs.reshape(-1)[gl] + 0.5) / w
        pxmin = np.full(n, 2.0, F32)
        pxmax = np.full(n, -1.0, F32)
        np.minimum.at(pxmin, lg, xpg)
        np.maximum.at(pxmax, lg, xpg)
        # ---- frame mouldings (static faint stone lines)
        mold = tr.mouldings(u, v, R)
        mold *= (1.0 - G["cov"] * (np.hypot(u, v) < tr.RO))
        # ---- god rays at half resolution
        h2, w2 = h // 2, w // 2
        lab2 = lab_idx[1::2, 1::2].reshape(-1)
        alpha2 = gtex.reshape(h2, 2, w2, 2).mean((1, 3)).reshape(-1).astype(F32)
        vx, vy = 0.5 * cx, 0.5 * (cy - 0.1 * R)
        Y2, X2 = np.mgrid[0:h2, 0:w2].astype(F32) + 0.5
        idx = []
        for k in range(1, K_RAY + 1):
            sk = RAY_S ** k
            xk = np.clip((vx + (X2 - vx) * sk).astype(np.int64), 0, w2 - 1)
            yk = np.clip((vy + (Y2 - vy) * sk).astype(np.int64), 0, h2 - 1)
            idx.append((yk * w2 + xk).reshape(-1).astype(np.int32))
        wk = RAY_DECAY ** np.arange(1, K_RAY + 1, dtype=F32)
        wk = (wk / wk.sum()).astype(F32)
        du, dv = (X2 - vx) * 2.0 * asp / R, -(Y2 - vy) * 2.0 / R
        r2 = np.hypot(du, dv)
        rw = np.hypot((X2 - 0.5 * cx) * 2.0 * asp / R, (Y2 - 0.5 * cy) * 2.0 / R)
        raymask = (0.03 + 0.97 * _ss(tr.RF - 0.04, tr.RF + 0.3, rw)) * np.exp(-np.maximum(rw - tr.RF, 0.0) / 1.2)
        th2 = np.arctan2(du, dv).reshape(-1)
        bin2 = (np.floor((th2 + math.pi) / TAU * NBIN).astype(np.int64) % NBIN).astype(np.int32)
        rphase = nz.value2(np.cos(th2) * 2.2 + 7.0, np.sin(th2) * 2.2 - 3.0, seed + 8).astype(F32)
        # beams: a few shafts of light, mostly falling sideways and down
        rngb = np.random.default_rng(seed + 31)
        nbm = 11
        beam = dict(
            th=(math.pi + rngb.uniform(-0.62, 0.62, nbm) * math.pi).astype(F32),
            sg=np.radians(rngb.uniform(2.5, 8.0, nbm)).astype(F32),
            dr=np.radians(rngb.uniform(2.0, 7.0, nbm)).astype(F32),
            ph=(rngb.random(nbm) * TAU).astype(F32),
            m=rngb.integers(1, 4, nbm).astype(F32),
            pa=(rngb.random(nbm) * TAU).astype(F32),
        )
        thb = ((np.arange(NBIN) + 0.5) / NBIN * TAU - math.pi).astype(F32)
        stri = (0.7 + 0.3 * nz.value1(np.arange(NBIN) * 0.35, seed + 12)).astype(F32)
        up = ((ys.astype(np.int64) // 2) * w2 + xs.astype(np.int64) // 2).reshape(-1).astype(np.int32)
        # ---- dust motes (periodic orbits)
        rng = np.random.default_rng(seed + 77)
        nm = int(w * h * 0.0045)
        mote = dict(
            x=rng.random(nm) * w, y=rng.random(nm) * h,
            ax=2.0 + rng.random(nm) * 7.0, ay=2.0 + rng.random(nm) * 9.0,
            kx=rng.integers(1, 4, nm).astype(F32), ky=rng.integers(1, 4, nm).astype(F32),
            px=rng.random(nm) * TAU, py=rng.random(nm) * TAU,
            kt=rng.integers(25, 70, nm).astype(F32), pt=rng.random(nm) * TAU,
            g=0.5 + rng.random(nm),
        )
        # ---- sparks
        gpts = G["glints"]
        gx = (cx + gpts[:, 0] * R / asp - 0.5).astype(F32)
        gy = (cy - gpts[:, 1] * R - 0.5).astype(F32)
        gxp = ((gx + 0.5) / w).astype(F32)
        pcx = (cx + cu * R / asp - 0.5).astype(F32)
        pcy = (cy - cv * R - 0.5).astype(F32)
        star_s = _star(max(2, int(R * 0.05)))
        star_m = _star(max(3, int(R * 0.09)))
        star_l = _star(max(6, int(R * 0.3)), 0.6)
        # ---- engraved callouts: (zone, anchor u, v, side, row offset, label)
        Rc, Rr = R / asp / f.sx, R / f.sy
        ccol, crow = cx / f.sx, cy / f.sy
        fl, fr = ccol - tr.RF * Rc - 3.0, ccol + tr.RF * Rc + 3.0
        e_ = TAU / tr.N_PET / 2
        specs = []
        for zid, ang_, rad, side, text in (
                (tr.Z_HEAD, -6 * e_, 0.66, -1, "LANCEOLAE"),
                (tr.Z_SPAN, 5 * e_, G["r_sc"], 1, "ROTULAE"),
                (tr.Z_RND, 7 * e_, G["r_c"], 1, "MARGARITAE")):
            specs.append((zid, rad * math.sin(ang_), rad * math.cos(ang_), side, text))
        labels = []
        for zid, au, av, side, text in specs:
            sel = zone == zid
            if not sel.any():
                continue
            tx = fl if side < 0 else fr
            if (side < 0 and tx - len(text) < 1) or (side > 0 and tx + len(text) > f.cols - 2):
                continue
            ay = crow - av * Rr - 0.5
            labels.append((ccol + au * Rc - 0.5, ay, tx, round(ay), text,
                           float(t_on[sel].min()) + 0.5, float(t_off[sel].max())))
        return dict(
            labels=labels,
            R=R, cx=cx, cy=cy, h=h, w=w, n=n, sy_=f.sy, zone=zone, area=G["area"], tone=tone,
            t_on=t_on, t_off=t_off, fl_k=fl_k, fl_ph=fl_ph, cu=cu, cv=cv,
            gtex=gtex, lab_idx=lab_idx, pxmin=pxmin, pxmax=pxmax, mold=mold,
            lab2=lab2, alpha2=alpha2, ray_idx=idx, ray_w=wk, raymask=raymask.reshape(-1).astype(F32),
            r2=r2.reshape(-1).astype(F32), bin2=bin2, beam=beam, thb=thb, stri=stri, rphase=rphase,
            up=up, mote=mote, gx=gx, gy=gy, gxp=gxp, pcx=pcx, pcy=pcy,
            star_s=star_s, star_m=star_m, star_l=star_l,
        )

    # ------------------------------------------------------------ pane light
    def _pane_light(self, tau):
        dti = (tau - self.t_on) % T_LOOP
        dte = (tau - self.t_off) % T_LOOP
        lit = dti < dte
        ang = TAU * tau / T_LOOP
        cloud = 0.74 + 0.46 * nz.value2(self.cu * 1.3 + 1.6 * math.cos(ang),
                                       self.cv * 1.3 + 1.6 * math.sin(ang), self.seed + 3)
        g = float(gain(tau))
        catch = np.clip(dti / 0.08, 0.0, 1.0)
        flash = 1.2 * (1.0 - np.exp(-dti / 0.03)) * np.exp(-dti / 0.3)
        L_lit = self.tone * cloud * g * catch + flash
        emb = 0.75 * np.exp(-dte / 0.35) + 0.25 * np.exp(-dte / 2.4) * (
            0.7 + 0.3 * np.sin(TAU * self.fl_k * tau / T_LOOP + self.fl_ph))
        L_emb = self.tone * cloud * gain(self.t_off) * emb
        L = np.maximum(np.where(lit, L_lit, L_emb), NIGHT * self.tone)
        return L.astype(F32), dti

    # ------------------------------------------------------------------ stars
    def _stamp(self, lum, x, y, val, star):
        oy, ox, wt = star
        h, w = lum.shape
        xi = np.rint(x).astype(np.int64)[:, None] + ox[None, :]
        yi = np.rint(y).astype(np.int64)[:, None] + oy[None, :]
        vv = np.asarray(val, F32)[:, None] * wt[None, :]
        m = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h)
        np.add.at(lum.reshape(-1), (yi * w + xi)[m], vv[m])

    # ----------------------------------------------------------------- render
    def render(self, f, t):
        tau = t % T_LOOP
        L, dti = self._pane_light(tau)
        Lr = np.append(L, F32(0.0))          # ray emission ignores the lamp
        b = f.bar
        ig = 0.0
        bar_on = b is not None and b.active and b.strength > 0
        if bar_on:
            bx = float(b.x)
            dist = np.maximum(np.maximum(self.pxmin - bx, bx - self.pxmax), 0.0)
            cross = np.exp(-0.5 * (dist / (1.3 * b.width)) ** 2)
            after = np.where(self.pxmax < bx, np.exp(-(bx - self.pxmax) / 0.05), 0.0)
            L = L + b.strength * (1.25 * cross + 0.25 * after)
            ig = float(b.strength * math.exp(-((bx - 0.5) / 0.3) ** 2))
        Lx = np.append(L, F32(0.0))
        lum = f.lum
        np.multiply(Lx[self.lab_idx], self.gtex, out=lum)
        mean_l = float((L * self.area).sum() / max(float(self.area.sum()), 1.0))
        lum += self.mold * (0.12 + 0.45 * min(mean_l, 1.2))
        # ---- god rays
        E = np.maximum(Lr[self.lab2] * self.alpha2 - 0.25, 0.0)
        acc = np.zeros_like(E)
        for wk, ix in zip(self.ray_w, self.ray_idx):
            acc += wk * E[ix]
        ang = TAU * tau / T_LOOP
        bm = self.beam
        prof = np.full(NBIN, 0.07, F32)
        amp = 0.55 + 0.45 * np.sin(bm["m"] * ang + bm["pa"])
        cen = bm["th"] + bm["dr"] * np.sin(ang + bm["ph"])
        for j in range(cen.size):
            d = (self.thb - cen[j] + math.pi) % TAU - math.pi
            prof += amp[j] * np.exp(-(d / bm["sg"][j]) ** 2)
        prof *= self.stri
        puff = 0.5 + 0.5 * np.sin(TAU * (self.r2 * 1.3 - 4.0 * tau / T_LOOP) + 6.0 * self.rphase)
        rays2 = acc * prof[self.bin2] * (0.7 + 0.3 * puff) * self.raymask * (10.0 * (1.0 + 0.35 * ig))
        rays2 = 0.95 * (1.0 - np.exp(-rays2))
        rays = rays2[self.up].reshape(lum.shape)
        lum += rays
        # ---- dust motes glittering in the beams
        m = self.mote
        mx_ = m["x"] + m["ax"] * np.sin(m["kx"] * ang + m["px"])
        my_ = m["y"] + m["ay"] * np.sin(m["ky"] * ang + m["py"])
        xi = np.clip(mx_.astype(np.int64), 0, self.w - 1)
        yi = np.clip(my_.astype(np.int64), 0, self.h - 1)
        tw = (0.5 + 0.5 * np.sin(m["kt"] * ang + m["pt"])) ** 8
        mv = rays[yi, xi] * m["g"] * (1.2 + 4.5 * tw)
        np.maximum.at(lum, (yi, xi), mv.astype(F32))
        # ---- sparks: candles struck, blaze star, lamp glints
        new = np.flatnonzero(dti < 0.45)
        if new.size:
            val = 1.4 * np.exp(-dti[new] / 0.12)
            self._stamp(lum, self.pcx[new], self.pcy[new], val, self.star_s)
        bl = math.exp(-((tau - 14.4) / 0.7) ** 2)
        if bl > 0.02:
            self._stamp(lum, np.array([self.cx - 0.5]), np.array([self.cy - 0.5]), np.array([1.6 * bl]), self.star_l)
        if bar_on:
            gi = b.strength * np.exp(-0.5 * ((self.gxp - b.x) / (3.5 * b.width)) ** 2)
            ph = nz.hash2(np.arange(gi.size), np.full(gi.size, int(t * 12.0)), self.seed + 10)
            tw = (ph >> np.uint32(24)).astype(F32) / 255.0
            gi = gi * (0.15 + 1.6 * tw ** 3)
            sel = np.flatnonzero(gi > 0.12)
            if sel.size:
                self._stamp(lum, self.gx[sel], self.gy[sel], 1.8 * gi[sel], self.star_m)
        for ax, ay, tx, ty, text, t0, t1 in self.labels:
            if t0 <= tau < t1:
                f.leader(ax, ay, tx, ty, text, ink=0.8, dot="o")
        lum[: self.sy_] *= 0.15
        lum[-self.sy_:] *= 0.15
