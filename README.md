# GOTHIC XEROX

*Photocopied nocturnes for the terminal.*

Animated ASCII plates — an anatomical eye, kindred hands, a riot in Russian and in
Japanese, a point-cloud necropolis, a skull, a cathedral — rendered in 3D with numpy
and run through a simulated dying photocopier: crushed blacks, toner grain, dust on
the glass, drum streaks, misregistered rows, and a scan lamp that sweeps the page
every few seconds. Every plate reacts to that light.

```
python -m gothic_xerox            # the whole cycle, autoplay
python -m gothic_xerox eye        # one plate
python -m gothic_xerox --list
```

## Install

Python ≥ 3.8 and numpy. Nothing else at runtime.

```
pip install numpy          # or: pip install -e .   (adds the `gothic-xerox` command)
python -m gothic_xerox
```

Use a terminal with a dark background, a monospace font, and ideally truecolor
(iTerm2, WezTerm, kitty, Alacritty, Windows Terminal, GNOME Terminal, VS Code). Bigger
is better: 160×48 or more, at a smaller font size, looks best. On Windows use Windows
Terminal.

## The plates

| key | plate | |
|---|---|---|
| 0 | **TITULUS** | blackletter title card |
| 1 | **I · OCULUS** | anatomical 3D eyeball: cornea, iris, lens, cutaway cross-section, optic nerve, rectus muscles, Latin callouts; the pupil contracts when the scan lamp passes |
| 2 | **II · MANUS** | kindred hands — a living hand and its skeletal twin reaching for each other; the scan lamp X-rays them |
| 3 | **III · БУНТ** | *riot*, in Russian — a constructivist xerox poster that slams, tilts and decays |
| 4 | **IV · 暴動** | *riot*, in Japanese — brush calligraphy written in true stroke order, stamped, copied, shattered |
| 5 | **V · NECROPOLIS** | a gothic city as a LiDAR point cloud, traffic light streams, scan waves, beacons, searchlights |
| 6 | **VI · MEMENTO MORI** | anatomical skull in candle light, chattering jaw |
| 7 | **VII · NAVIS** | an endless gothic nave, god rays and dust |
| 8 | **VIII · ROSA** | a rose window igniting |
| 9 | **IX · VIGILIA** | votive candles and smoke |
| – | **X · CORVUS** | ravens wheeling across the moon |

## Controls

| key | |
|---|---|
| `←` `→` (or `b` `n`) | previous / next plate |
| `0`–`9` | jump to a plate |
| `space` | pause |
| `a` | autoplay on/off |
| `i` | invert: negative (light on black) ↔ positive print (toner on paper) |
| `g` | xerox wear: pristine → worn → battered → nth generation |
| `c` | glyphs: plate default → shape → ramp → braille → blocks |
| `t` | tint: bone, neutral, sepia, blood, cyanotype (truecolor terminals) |
| `m` | colour mode: truecolor → 256 → mono |
| `x` | run the scan lamp now |
| `h` | HUD (fps, size, settings) |
| `r` | restart plate |
| `q` / `esc` | quit |

## Options

```
python -m gothic_xerox [plate] [--fps 30] [--auto | --no-auto] [--paper] [--tint bone]
                       [--color auto|true|256|mono] [--glyphs shape|ramp|braille|blocks]
                       [--wear 0-3] [--cell-aspect 0.5] [--size 160x48] [--seed 7]
                       [--duration SECONDS] [--hud]
```

If circles look squashed, your font's cell is not 1:2. Adjust `--cell-aspect`
(cell width ÷ height, e.g. 0.45 or 0.55).

## How it works

Each plate renders *light* into a supersampled float buffer (2×4 pixels per
character cell). It might ray-trace a sphere analytically, splat a skinned point
cloud through a z-buffer, accumulate a city's worth of points additively, or sweep a
brush along KanjiVG stroke paths. The buffer then goes through **the Copier**
(`engine/xerox.py`):

1. **light stage**: S-curve tone, the scan lamp, vignette
2. **ink stage**: drum streaks, dust and hairs on the glass (re-dealt every copy),
   toner grain, dropout, bleed, posterisation
3. **glyph mapping** (`engine/asciimap.py`): a hybrid mapper. Flat cells take a
   cross-hatch density ramp ` .,:;+=xX#%&@` with ordered dithering. Cells with internal
   structure are matched against the measured ink layout of every ASCII glyph
   (2×4 / 4×8 coverage tables taken from real monospace fonts), so edges and thin
   strokes become `/ \ | _ ( ) ' ,`.
4. **cell stage**: crisp overlay text and engraving callouts, toner specks,
   misregistration jitter, worn letters
5. **presenter**: minimal ANSI with per-row diffing and synchronized output.

```
gothic_xerox/
  engine/   mathx noise raster sdf asciimap xerox frame pipeline present term app scene
  scenes/   one module per plate (class Plate)
tools/
  snapshot.py   headless PNG / contact sheet / GIF / benchmark of any plate
  smoke.py      render every plate at several sizes and times
DESIGN.md       the design bible and the plate contract
```

Render a plate without a terminal:

```
python3 tools/snapshot.py oculus --t 3 12 25 --sheet      # contact sheet PNG
python3 tools/snapshot.py necropolis --gif 8 --fps 12     # animated GIF
python3 tools/snapshot.py manus --bench 60                # ms per frame
```

(These dev tools need Pillow and a monospace TTF; the show itself needs only numpy.)

## Credits

* Kanji and kana stroke data for plate IV come from **KanjiVG** © Ulrich Apel,
  licensed CC BY-SA 3.0 (https://kanjivg.tagaini.net). The derived data file
  `gothic_xerox/scenes/_bodo_strokes.py` is distributed under the same licence.
* The blackletter of the title card is drawn from outline data derived from
  **UnifrakturCook** © 2010 j. 'mach' wust, © 2009 Peter Wiegel, under the SIL Open
  Font License 1.1. The data file `gothic_xerox/scenes/_blackletter_glyphs.py` is a
  Modified Version under the same licence (full text inside the file); it is not
  offered as a font and does not use the Reserved Font Name.
* Glyph coverage tables were measured from DejaVu Sans Mono, Liberation Mono and
  JetBrains Mono (only numeric measurements are stored).
