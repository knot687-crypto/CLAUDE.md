"""GOTHIC XEROX -- photocopied nocturnes for the terminal.

    python -m gothic_xerox              autoplay every plate
    python -m gothic_xerox eye          start on one plate (no autoplay)
    python -m gothic_xerox --list       list plates
"""
from __future__ import annotations

import argparse
import sys


def _size(s):
    try:
        w, h = s.lower().split("x")
        return int(w), int(h)
    except Exception:
        raise argparse.ArgumentTypeError("size must look like 160x48")


def build_parser():
    p = argparse.ArgumentParser(prog="gothic_xerox", description="Gothic xerox ASCII animations.")
    p.add_argument("scene", nargs="?", help="plate to start on (name, alias or number)")
    p.add_argument("--list", action="store_true", help="list plates and exit")
    p.add_argument("--fps", type=float, default=30.0, help="frame-rate cap (default 30)")
    p.add_argument("--auto", dest="auto", action="store_true", default=None, help="autoplay through plates")
    p.add_argument("--no-auto", dest="auto", action="store_false", help="stay on one plate")
    p.add_argument("--paper", action="store_true", help="positive print: dark ink on paper")
    p.add_argument("--tint", default="bone", help="bone | neutral | sepia | blood | cyanotype")
    p.add_argument("--color", default="auto", choices=["auto", "true", "256", "mono"], help="colour mode")
    p.add_argument("--glyphs", default=None, choices=["shape", "ramp", "braille", "blocks"],
                   help="force a glyph mapper for every plate")
    p.add_argument("--wear", type=int, default=1, choices=[0, 1, 2, 3],
                   help="xerox wear: 0 pristine, 1 worn, 2 battered, 3 nth generation")
    p.add_argument("--cell-aspect", type=float, default=0.5, help="terminal cell width/height (default 0.5)")
    p.add_argument("--size", type=_size, default=None, help="force a canvas size, e.g. 160x48")
    p.add_argument("--seed", type=int, default=7, help="random seed")
    p.add_argument("--duration", type=float, default=0.0, help="quit after N seconds (0 = never)")
    p.add_argument("--hud", action="store_true", help="show fps / settings line")
    p.add_argument("--dev", action="store_true", help=argparse.SUPPRESS)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    from . import scenes as registry

    if args.list:
        for i, name in enumerate(registry.available(include_dev=args.dev), 1):
            cls = registry.load_class(name)
            print("%2d  %-11s TAB. %-5s %s  %s" % (i, name, cls.PLATE, cls.TITLE, cls.SUBTITLE))
        registry.report_errors()
        return 0
    if args.scene and args.scene.isdigit():
        names = registry.available(include_dev=args.dev)
        k = int(args.scene) - 1
        if 0 <= k < len(names):
            args.scene = names[k]
    from .engine.app import run

    if not sys.stdout.isatty():
        sys.stderr.write("gothic_xerox: stdout is not a terminal; use tools/snapshot.py for headless renders\n")
    run(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
