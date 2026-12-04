"""The live terminal show: scene manager, scan-bar transitions, HUD, keys."""
from __future__ import annotations

import time
import traceback

import numpy as np

from .. import scenes as registry
from .pipeline import Renderer
from .present import PALETTES, Presenter
from .term import Terminal
from .xerox import WEAR

F32 = np.float32
GLYPH_MODES = [None, "shape", "ramp", "braille", "blocks"]
COLOR_MODES = ["true", "256", "mono"]
HELP = "<- -> plates   space pause   i invert   g wear   c glyphs   t tint   a auto   h hud   q quit"


class Show:
    def __init__(self, names, args):
        self.args = args
        self.names = names
        self.idx = 0
        self.seed = args.seed
        self.renderer = Renderer(seed=args.seed, wear=args.wear, cell_aspect=args.cell_aspect,
                                 glyph_override=args.glyphs)
        self.presenter = Presenter(color=args.color, paper=args.paper, palette=args.tint)
        self.instances = {}
        self.scene = None
        self.t = 0.0
        self.global_t = 0.0
        self.paused = False
        self.autoplay = args.auto
        self.hud = args.hud
        self.help_until = 6.0
        self.transition = None  # dict(old_chars, old_ink, t0, dur)
        self.fps = 0.0
        self.glyph_i = GLYPH_MODES.index(args.glyphs) if args.glyphs in GLYPH_MODES else 0
        self.palette_names = list(PALETTES)
        self.last = (None, None)
        self.error = None

    # ------------------------------------------------------------------ scenes
    def get(self, i):
        name = self.names[i % len(self.names)]
        sc = self.instances.get(name)
        if sc is None:
            sc = registry.load_class(name)(seed=self.seed)
            self.instances[name] = sc
        return sc

    def start(self, i, transition=True, manual=False):
        old = self.last
        self.idx = i % len(self.names)
        self.scene = self.get(self.idx)
        self.scene.reset()
        self.renderer.activate(self.scene)
        self.t = 0.0
        if manual:
            self.help_until = max(self.help_until, self.global_t + 3.0)
        if transition and old[0] is not None:
            self.transition = dict(chars=old[0].copy(), ink=old[1].copy(), t0=self.global_t, dur=1.4)
        else:
            self.transition = None
        self.presenter.invalidate()

    # ------------------------------------------------------------------- input
    def handle(self, key):
        if key in ("q", "esc", "ctrl-c", "Q"):
            return False
        if key in ("right", "n", "l", "enter"):
            self.start(self.idx + 1, manual=True)
        elif key in ("left", "b"):
            self.start(self.idx - 1, manual=True)
        elif key == "space":
            self.paused = not self.paused
        elif key == "r":
            self.start(self.idx, transition=False, manual=True)
        elif key.isdigit():
            k = int(key)  # 0 = title card, 1..9 = plates I..IX (when the title card is present)
            if self.names and self.names[0] != "titulus":
                k -= 1
            if 0 <= k < len(self.names):
                self.start(k, manual=True)
        elif key == "i":
            self.presenter.set(paper=not self.presenter.paper)
        elif key == "g":
            self.renderer.copier.set_wear(self.renderer.copier.wear + 1)
            self._flash("XEROX WEAR: %s" % self.renderer.copier.wear_name.upper())
        elif key == "c":
            self.glyph_i = (self.glyph_i + 1) % len(GLYPH_MODES)
            self.renderer.glyph_override = GLYPH_MODES[self.glyph_i]
            self._flash("GLYPHS: %s" % (GLYPH_MODES[self.glyph_i] or "scene default").upper())
        elif key == "t":
            i = self.palette_names.index(self.presenter.palette)
            self.presenter.set(palette=self.palette_names[(i + 1) % len(self.palette_names)])
            self._flash("TINT: %s" % self.presenter.palette.upper())
        elif key == "m":
            i = COLOR_MODES.index(self.presenter.color) if self.presenter.color in COLOR_MODES else 0
            self.presenter.set(color=COLOR_MODES[(i + 1) % len(COLOR_MODES)])
            self._flash("COLOUR: %s" % self.presenter.color.upper())
        elif key == "a":
            self.autoplay = not self.autoplay
            self._flash("AUTOPLAY %s" % ("ON" if self.autoplay else "OFF"))
        elif key == "h":
            self.hud = not self.hud
        elif key == "x":
            self.renderer.copier.scan_now()
        return True

    def _flash(self, msg):
        self.flash_msg = msg
        self.flash_until = self.global_t + 2.0

    # ------------------------------------------------------------------- frame
    def compose(self, cols, rows):
        sc = self.scene
        try:
            chars, ink = self.renderer.render(sc, cols, rows, self.t, paper=self.presenter.paper)
        except Exception:
            self.error = traceback.format_exc()
            chars = np.full((rows, cols), " ", dtype="<U1")
            ink = np.zeros((rows, cols), dtype=F32)
            lines = ["scene %r crashed:" % sc.NAME] + self.error.strip().splitlines()[-min(rows - 4, 12):]
            for r, line in enumerate(lines):
                for c, ch in enumerate(line[: cols - 4]):
                    chars[r + 2, c + 2] = ch
                    ink[r + 2, c + 2] = 0.8
        tr = self.transition
        if tr is not None:
            p = (self.global_t - tr["t0"]) / tr["dur"]
            if p >= 1.0 or tr["chars"].shape != chars.shape:
                self.transition = None
                self.renderer.copier.force_bar(None)
            else:
                e = p * p * (3 - 2 * p)
                xb = int(round(-2 + (cols + 4) * e))
                self.renderer.copier.force_bar((xb + 0.5) / cols)
                keep = np.arange(cols)[None, :] >= xb
                chars = np.where(keep, tr["chars"], chars)
                ink = np.where(keep, tr["ink"], ink)
                for dc, ch, v in ((-2, ":", 0.55), (-1, "#", 0.9), (0, "@", 1.0), (1, "|", 0.7)):
                    c = xb + dc
                    if 0 <= c < cols:
                        col = np.where(np.random.random(rows) < 0.85, ch, "!")
                        chars[:, c] = col
                        ink[:, c] = v
        self.last = (chars, ink)
        return self._hud(chars.copy(), ink.copy())

    def _hud(self, chars, ink):
        rows, cols = chars.shape

        def put(r, c, s, v=0.9, align="left"):
            if align == "center":
                c = (cols - len(s)) // 2
            elif align == "right":
                c = cols - len(s) - c
            for i, ch in enumerate(s):
                cc = c + i
                if 0 <= cc < cols and 0 <= r < rows:
                    chars[r, cc] = ch
                    ink[r, cc] = v

        if self.global_t < self.help_until and rows > 12:
            a = min(1.0, (self.help_until - self.global_t) / 1.5)
            msg = " %s " % HELP if len(HELP) + 2 < cols else " <- -> plates  q quit "
            put(rows - 3, 0, msg, 0.25 + 0.6 * a, "center")
        if getattr(self, "flash_until", 0) > self.global_t:
            put(2, 0, " %s " % self.flash_msg, 1.0, "center")
        if self.paused:
            put(1, 0, " || PAUSED ", 1.0, "center")
        if self.hud:
            info = " %s  %dx%d  %4.1f fps  t=%5.1fs  wear:%s  %s%s " % (
                self.scene.NAME, cols, rows, self.fps, self.t, self.renderer.copier.wear_name,
                self.presenter.color, "  AUTO" if self.autoplay else "",
            )
            put(1, 2, info, 0.8, "right")
        return chars, ink

    # -------------------------------------------------------------------- loop
    def run(self):
        term = Terminal()
        target = 1.0 / max(self.args.fps, 1)
        with term:
            cols, rows = self._size(term)
            self.start(self.idx, transition=False)
            last = time.perf_counter()
            t_start = last
            fps_acc, fps_n = 0.0, 0
            while True:
                now = time.perf_counter()
                dt = min(now - last, 0.1)
                last = now
                for k in term.keys():
                    if not self.handle(k):
                        return
                if self.args.duration and now - t_start > self.args.duration:
                    return
                size = self._size(term)
                if size != (cols, rows):
                    cols, rows = size
                    self.presenter.invalidate()
                    term.write("\x1b[0m\x1b[2J")
                    self.transition = None
                    self.renderer.copier.force_bar(None)
                self.global_t += dt
                if not self.paused:
                    self.t += dt
                    self.renderer.copier.update(self.global_t, dt)
                    try:
                        self.scene.update(self.t, dt)
                    except Exception:
                        self.error = traceback.format_exc()
                if self.autoplay and self.transition is None and self.t > self.scene.DURATION:
                    self.start(self.idx + 1)
                chars, ink = self.compose(cols, rows)
                term.write(self.presenter.encode(chars, ink))
                spent = time.perf_counter() - now
                fps_acc += max(spent, target)
                fps_n += 1
                if fps_acc > 0.5:
                    self.fps = fps_n / fps_acc
                    fps_acc, fps_n = 0.0, 0
                if spent < target:
                    time.sleep(target - spent)

    def _size(self, term):
        if self.args.size:
            return self.args.size
        return term.size()


def run(args):
    names = registry.available(include_dev=args.dev)
    if not names:
        registry.report_errors()
        raise SystemExit("no scenes could be loaded")
    show = Show(names, args)
    if args.scene:
        want = registry.resolve(args.scene)
        if want not in names:
            registry.report_errors()
            raise SystemExit("unknown or broken scene %r; available: %s" % (args.scene, ", ".join(names)))
        show.idx = names.index(want)
        if args.auto is None:
            show.autoplay = False
    elif args.auto is None:
        show.autoplay = True
    import warnings

    warnings.simplefilter("ignore")  # stderr output would scribble over the alternate screen
    np.seterr(all="ignore")
    try:
        show.run()
    except KeyboardInterrupt:
        pass
    finally:
        registry.report_errors()
        if show.error:
            import sys

            sys.stderr.write(show.error)
