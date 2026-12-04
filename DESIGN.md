# GOTHIC XEROX — design bible

> *Photocopied nocturnes.* A cycle of animated ASCII plates — anatomical,
> architectural, typographic — that look as if they were run through a dying
> office copier at 3 a.m. and pinned to a cathedral door.

This document is the contract every plate is built against. Read it whole
before touching a scene.

---

## 1. Art direction

**Medium.** Light-on-black terminal ASCII (a *negative* photostat). `i` flips
to a positive print (dark toner on warm paper). Black & white only: tone
is carried by glyph density first and grey level second.

**Gothic.** Anatomy-plate engravings (Vesalius, Gray's), cathedral
architecture (lancets, rose windows, ribbed vaults), memento mori,
nocturnal nature (ravens, moths, candles), blackletter. Mood: reverent,
cold, candle-lit, a little violent. Chiaroscuro: one hard key light, deep
shadow, thin rim light. Never cute.

**Xerox.** Everything passes through the *Copier* (engine/xerox.py):

* crushed blacks / blown whites (S-curve tone),
* toner grain, specks, dropout, bleed,
* persistent dust and hairs on the platen glass, re-dealt every copy,
* vertical drum streaks,
* misregistration (bands of rows slip sideways for a few frames),
* **the scan bar** — a hot vertical band of light that sweeps the page left
  to right every ~13 s. It's the signature motif. **Every plate must react
  to it in a scene-appropriate way** (the pupil contracts, the hands turn to
  X-ray, the city's scan plane fires, the rose window ignites, lightning...).
* the copy-generation counter (top right, `No. 0042`) increments per pass.

**Typography in overlays.** Plate marks are engine-drawn: `TAB. IV`
top-left, `No. 0007` top-right, `TITLE  subtitle` bottom-left,
`GOTHIC XEROX` bottom-right. Labels use Latin anatomical / liturgical
names in capitals, letter-spaced when they're titles (`O C U L U S`).
Overlay text must be single-width: ASCII, Latin-1 and Cyrillic are fine.
**Never print CJK characters as text** (they're double-width and break the
grid). Japanese is always drawn *into the light buffer* as ASCII art.

**Glyph look.** The default `shape` mapper is a hybrid:
* flat cells use the hatch ramp ` .,:;+=xX#%&@` (copper-plate
  cross-hatching), ordered-dithered,
* cells with internal structure use the best-matching glyph *shape*
  (measured from real fonts), so edges, thin strokes and silhouettes come
  out as `/ \ | _ ( ) [ ] ' ,` etc.

Thin bright lines (1–2 px wide) render beautifully. Large flat fills read as
hatching. Use both on purpose.

---

## 2. Engine contract (what a scene gets)

```
gothic_xerox/
  engine/  mathx, noise, raster, sdf, asciimap, xerox, frame, pipeline, present, term, app, scene
  scenes/  one module per plate, each defining  class Plate(Scene)
tools/snapshot.py   headless PNG/GIF/benchmark of any plate
```

### Scene class

```python
from ..engine.scene import Scene
from ..engine import mathx as mx, raster as rs, noise as nz, sdf

class Plate(Scene):
    NAME = "oculus"          # module name / registry key
    PLATE = "I"              # roman numeral
    TITLE = "OCULUS"         # bottom-left caption (Cyrillic ok)
    SUBTITLE = "anatomia oculi humani"
    DURATION = 40.0          # autoplay seconds; must also loop forever gracefully
    SX, SY = 2, 4            # supersampling per cell (keep SY == 2*SX => square pixels)
    XEROX = {"grain": 0.04}  # copier overrides (see engine/xerox.py BASE)
    # optional mapper tuning: GLYPHS ('shape'|'ramp'|'braille'|'blocks'), GLYPH_SET
    # (shape glyphs), RAMP (hatch ramp for flat cells), DITHER, HYSTERESIS,
    # MAP_GAMMA, COLOR_MOD -- see engine/scene.py for defaults
    def setup(self, f): ...  # per canvas size (precompute grids, point clouds)
    def reset(self): ...     # back to t = 0
    def update(self, t, dt): ...   # simulations only
    def render(self, f, t): ...    # draw the frame
```

### Frame `f`

| attribute | meaning |
|---|---|
| `f.lum` | float32 `(f.h, f.w)` light buffer, 0 = black, 1 = white, >1 overexposed |
| `f.cols, f.rows` | terminal cells |
| `f.sx, f.sy, f.w, f.h` | supersampling and pixel size |
| `f.aspect` | pixel width / height (≈1.0 by default) — divide x by it for round shapes |
| `f.bar` | scan bar: `.active`, `.x` (page fraction, may be <0 or >1), `.width`, `.strength`, `.progress`, `.light_at(u)` |
| `f.copier.generation` | copy counter |
| `f.fx` | per-frame copier overrides, e.g. `f.fx["posterize"] = 4`, `f.fx["jitter"] = 6` |
| `f.glyph_mode` | per-frame mapper override (`"braille"` etc.) |

Overlays (stamped after glyph mapping, crisp, coordinates in **cells**):
`f.text(col,row,s,ink=1,align=...)`, `f.put`, `f.line(c0,r0,c1,r1)`,
`f.leader(ax,ay,tx,ty,label)` (engraving callout), `f.box`, `f.custom(fn)`.

### Helpers
* `mathx`: easing (`smoothstep`, `ease_*`, `envelope`), rotations, `Camera(eye,target,fov)` with
  `.project(P,w,h,aspect)` and `.rays(w,h,aspect)`; camera on +z looking at origin sees +x right.
* `raster`: `splat`, `splat_aa` (bincount accumulate), `zsplat` (depth-tested points, `size=2` fills holes),
  `lines`, `polyline`, `poly_mask`, `fill_poly`, `disc`, `glow`, `box_blur`, `blur`, `dilate`, `shift`,
  `sample_bilinear`, `grid`.
* `noise`: `perlin2/3`, `value1/2`, `fbm2/3`, `ridged2`, `worley2`, `curl2`, lattice hashes.
* `sdf`: primitives, smooth ops, `raymarch` (active-set), `normals`, `ambient_occlusion`,
  **`sample_surface`** (turn an SDF model into a point cloud once; splat it every frame).

### Budgets
* `render()` ≤ ~15 ms at 160×48 on one core (`python3 tools/snapshot.py NAME --bench 60`).
  Engine overhead is ~8 ms; target total ≥ 30 fps at 160×48, ≥ 20 fps at 220×65.
* `setup()` ≤ ~1.5 s (cache heavy assets at class level so revisits are instant).
* Must look right from 80×24 to 260×80 and survive resizes.
* numpy only (no scipy, no PIL at runtime). Python ≥ 3.8.
* Deterministic: `render` depends on state + `t` only; randomness from `self.rng`/hashes.

---

## 3. Rules for plate builders (parallel agents)

1. **Only create/modify your own files:** `gothic_xerox/scenes/<name>.py` and, if
   needed, private helpers `gothic_xerox/scenes/_<name>_*.py` / data modules.
   Do **not** edit engine files, other scenes, the registry, README or DESIGN.
   If the engine needs a change, work around it locally and describe the
   proposal in your final report.
2. **No git commands.** The coordinator commits.
3. Write scratch scripts / renders only under your scratchpad, never in the repo
   (snapshots: `--out <scratchpad>/...`).
4. **Look at your work.** Render contact sheets at several times (and with
   `--scan 0.5` to test the bar reaction), at 160×48 and also 100×30 and
   220×64, open the PNGs, critique them like an art director, iterate.
   A plate is done when it is *striking* in still frames and alive in motion
   (make a short `--gif` and check frame-to-frame coherence: no shimmer,
   no popping).
5. Benchmark and stay in budget.
6. Final report: what you built (storyboard + techniques), file list,
   bench numbers at 160×48 and 220×64, known issues, engine suggestions.

---

## 4. The plates

| # | module | title | subject |
|---|---|---|---|
| 0 | `titulus` | GOTHIC XEROX | blackletter title card, plate index, ornament |
| I | `oculus` | OCULUS | anatomical 3D eyeball with cutaway, labels, pupil reflex |
| II | `manus` | MANUS | kindred hands — living & skeletal twins, X-ray under the scan bar |
| III | `bunt` | БУНТ | riot, in Russian — constructivist xerox poster |
| IV | `bodo` | 暴動 (drawn) / BODO (caption) | riot, in Japanese — brush calligraphy, stroke order |
| V | `necropolis` | NECROPOLIS | 3D point-cloud city, light in motion |
| VI | `memento` | MEMENTO MORI | anatomical skull, chattering jaw, candle light |
| VII | `navis` | NAVIS | endless gothic nave flythrough, god rays |
| VIII | `rosa` | ROSA | rose window tracery, light through glass |
| IX | `vigilia` | VIGILIA | votive candles, flames, smoke |
| X | `corvus` | CORVUS | ravens wheeling across a full moon |

Detailed storyboards live in each plate's module docstring (written by
its builder) — keep them up to date.
