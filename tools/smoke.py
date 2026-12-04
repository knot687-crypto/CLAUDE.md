#!/usr/bin/env python3
"""Smoke test: render every plate at several sizes/times, report crashes and timing.

    python3 tools/smoke.py                 # all plates
    python3 tools/smoke.py oculus manus    # selected plates
"""
from __future__ import annotations

import os
import sys
import time
import traceback

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from gothic_xerox import scenes as registry  # noqa: E402
from gothic_xerox.engine.pipeline import Renderer  # noqa: E402
from gothic_xerox.engine.present import Presenter  # noqa: E402

SIZES = [(80, 24), (160, 48), (233, 67), (60, 18)]
TIMES = [0.0, 0.7, 5.3, 13.1, 27.9, 41.0, 77.7]
DT = 1.0 / 30.0


def check(name):
    ok = True
    worst = 0.0
    for (cols, rows) in SIZES:
        try:
            sc = registry.load_class(name)(seed=3)
            r = Renderer(seed=3)
            r.activate(sc)
            sc.reset()
            pres = Presenter(color="true")
            r.render(sc, cols, rows, 0.0)  # untimed: per-size setup is not a frame
            t = 0.0
            for target in TIMES:
                while t + DT <= target:
                    t += DT
                    r.copier.update(t, DT)
                    sc.update(t, DT)
                for scan in (None, 0.5):
                    r.copier.force_bar(scan)
                    a = time.perf_counter()
                    chars, ink = r.render(sc, cols, rows, t)
                    s = pres.encode(chars, ink, force=True)
                    dt_ms = (time.perf_counter() - a) * 1000
                    worst = max(worst, dt_ms if (cols, rows) == (160, 48) else 0)
                    assert chars.shape == (rows, cols), chars.shape
                    assert np.isfinite(ink).all(), "non-finite ink"
                    assert len(s) > 0
                    bad = [c for c in np.unique(chars) if len(c) != 1 or (0x1100 <= ord(c) <= 0x115F)
                           or (0x2E80 <= ord(c) <= 0xA4CF) or (0xAC00 <= ord(c) <= 0xD7A3)
                           or (0xF900 <= ord(c) <= 0xFAFF) or (0xFF00 <= ord(c) <= 0xFF60)]
                    assert not bad, "double-width glyphs in output: %r" % bad[:5]
        except Exception:
            ok = False
            print("  FAIL %s at %dx%d:\n%s" % (name, cols, rows, traceback.format_exc()))
            break
    return ok, worst


def main():
    names = sys.argv[1:] or registry.available()
    registry.report_errors()
    allok = True
    for n in names:
        a = time.perf_counter()
        ok, worst = check(n)
        allok &= ok
        print("%-11s %s  worst frame @160x48 (setup excluded): %5.1f ms   (%.1fs total)" % (
            n, "ok  " if ok else "FAIL", worst, time.perf_counter() - a))
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
