#!/usr/bin/env python3
"""Headless renders of a plate: PNG/TXT stills, contact sheets, GIFs, benchmarks.

Examples
    python3 tools/snapshot.py oculus --t 2 6 11 --sheet          # one contact-sheet PNG
    python3 tools/snapshot.py manus --t 4 --scan 0.45             # force the scan bar at 45%
    python3 tools/snapshot.py necropolis --gif 6 --fps 12         # 6 s animated GIF
    python3 tools/snapshot.py bunt --bench 60                     # ms/frame breakdown
    python3 tools/snapshot.py all --t 5 --sheet                   # every plate at t=5

Simulation always advances from t=0 with a fixed 1/30 s step, so results are
reproducible.  Output goes to --out (default ./_snapshots).
"""
from __future__ import annotations

import argparse
import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from gothic_xerox import scenes as registry  # noqa: E402
from gothic_xerox.engine.pipeline import Renderer  # noqa: E402
from gothic_xerox.engine.present import Presenter, to_image, to_text  # noqa: E402

DT = 1.0 / 30.0


def parse_size(s):
    w, h = s.lower().split("x")
    return int(w), int(h)


class Runner:
    def __init__(self, name, args):
        self.name = registry.resolve(name)
        self.args = args
        self.scene = registry.load_class(self.name)(seed=args.seed)
        self.r = Renderer(seed=args.seed, wear=args.wear, cell_aspect=args.cell_aspect, glyph_override=args.glyphs)
        self.r.activate(self.scene)
        # first natural scan pass at scene t=6 s, then every ~13 s (seeded);
        # use --scan X to pin the bar or --no-scan to suppress it
        self.r.copier._next_scan = 100.0 + 6.0
        self.scene.reset()
        self.t = 0.0
        self.cols, self.rows = args.size

    def advance_to(self, t):
        while self.t + DT <= t + 1e-9:
            self.t += DT
            self.r.copier.update(self.t + 100.0, DT)  # global time offset avoids the t~0 scan
            self.scene.update(self.t, DT)

    def render(self):
        if self.args.scan is not None:
            self.r.copier.force_bar(self.args.scan)
        elif self.args.no_scan:
            self.r.copier.force_bar(None)
            self.r.copier.bar.active = False
        return self.r.render(self.scene, self.cols, self.rows, self.t, paper=self.args.paper)


def label_image(img, text):
    from PIL import ImageDraw

    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 8 * len(text) + 10, 16], fill=(120, 0, 0))
    d.text((4, 2), text, fill=(255, 255, 255))
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scene", help="plate name / alias, or 'all'")
    ap.add_argument("--t", type=float, nargs="*", default=[3.0], help="scene times to capture")
    ap.add_argument("--size", type=parse_size, default=(160, 48))
    ap.add_argument("--out", default=os.path.join(os.getcwd(), "_snapshots"))
    ap.add_argument("--sheet", action="store_true", help="tile all captures into one PNG")
    ap.add_argument("--gif", type=float, default=0.0, help="record N seconds as GIF")
    ap.add_argument("--gif-start", type=float, default=0.0)
    ap.add_argument("--fps", type=float, default=12.0, help="GIF frame rate")
    ap.add_argument("--bench", type=int, default=0, help="benchmark N frames")
    ap.add_argument("--scan", type=float, default=None, help="force scan bar at page fraction")
    ap.add_argument("--no-scan", action="store_true", help="suppress the scan bar")
    ap.add_argument("--paper", action="store_true")
    ap.add_argument("--tint", default="bone")
    ap.add_argument("--glyphs", default=None)
    ap.add_argument("--wear", type=int, default=1)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--cell-aspect", type=float, default=0.5)
    ap.add_argument("--font-size", type=int, default=12)
    ap.add_argument("--txt", action="store_true", help="also write .txt frames")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    names = registry.available() if args.scene == "all" else [args.scene]
    registry.report_errors()
    sheet_imgs = []
    for name in names:
        run = Runner(name, args)
        if args.bench:
            bench(run, args.bench)
            continue
        if args.gif:
            gif(run, args)
            continue
        for t in sorted(args.t):
            run.advance_to(t)
            chars, ink = run.render()
            img = to_image(chars, ink, paper=args.paper, palette=args.tint, font_size=args.font_size,
                           cell_aspect=args.cell_aspect)
            tag = "%s_t%05.1f" % (run.name, t)
            if args.sheet:
                sheet_imgs.append(label_image(img, "%s  t=%.1f" % (run.name, t)))
            else:
                p = os.path.join(args.out, tag + ".png")
                img.save(p)
                print(p)
            if args.txt:
                with open(os.path.join(args.out, tag + ".txt"), "w", encoding="utf-8") as fh:
                    fh.write(to_text(chars))
    if sheet_imgs:
        from PIL import Image

        n = len(sheet_imgs)
        ncol = 1 if n == 1 else 2
        nrow = (n + ncol - 1) // ncol
        w, h = sheet_imgs[0].size
        sheet = Image.new("RGB", (w * ncol + 6 * (ncol - 1), h * nrow + 6 * (nrow - 1)), (90, 0, 0))
        for i, im in enumerate(sheet_imgs):
            sheet.paste(im, ((i % ncol) * (w + 6), (i // ncol) * (h + 6)))
        p = os.path.join(args.out, "%s_sheet.png" % (args.scene if args.scene != "all" else "all"))
        sheet.save(p)
        print(p)


def bench(run, n):
    pres = Presenter(color="true")
    run.advance_to(1.0)
    a = time.perf_counter()
    f = run.r.frame_for(run.scene, run.cols, run.rows)
    run.scene.ensure_setup(f)  # one-time setup is reported separately, not averaged in
    setup_ms = (time.perf_counter() - a) * 1000
    tr = tc = te = 0.0
    worst = 0.0
    for i in range(n):
        run.t += DT
        run.r.copier.update(run.t + 100.0, DT)
        run.scene.update(run.t, DT)
        a = time.perf_counter()
        f = run.r.frame_for(run.scene, run.cols, run.rows)
        run.scene.ensure_setup(f)
        run.scene.render(f, run.t)
        b = time.perf_counter()
        chars, ink = run.r.compose(run.scene, f)
        c = time.perf_counter()
        s = pres.encode(chars, ink, force=True)
        d = time.perf_counter()
        tr += b - a
        tc += c - b
        te += d - c
        worst = max(worst, (d - a) * 1000)
    tot = (tr + tc + te) / n * 1000
    print("%-11s %dx%d  scene %.1f ms  pipeline %.1f ms  encode %.1f ms  total %.1f ms (%.0f fps)  worst %.1f ms"
          "  setup %.0f ms  [%d bytes/frame]"
          % (run.name, run.cols, run.rows, tr / n * 1000, tc / n * 1000, te / n * 1000, tot, 1000 / tot, worst,
             setup_ms, len(s)))


def gif(run, args):
    from PIL import Image

    frames = []
    step = 1.0 / args.fps
    t = args.gif_start
    run.advance_to(t)
    while t < args.gif_start + args.gif - 1e-9:
        run.advance_to(t)
        chars, ink = run.render()
        im = to_image(chars, ink, paper=args.paper, palette=args.tint, font_size=args.font_size,
                      cell_aspect=args.cell_aspect)
        frames.append(im.convert("P", palette=Image.ADAPTIVE, colors=64))
        t += step
    p = os.path.join(args.out, "%s.gif" % run.name)
    frames[0].save(p, save_all=True, append_images=frames[1:], duration=int(1000 / args.fps), loop=0,
                   optimize=False, disposal=1)
    print(p)


if __name__ == "__main__":
    main()
