"""Terminal control: alternate screen, raw-ish keyboard input, size, output."""
from __future__ import annotations

import os
import shutil
import sys

IS_WIN = os.name == "nt"


def _enable_windows_vt():
    try:
        import ctypes

        k32 = ctypes.windll.kernel32
        for handle_id in (-11, -12):
            h = k32.GetStdHandle(handle_id)
            mode = ctypes.c_uint32()
            if k32.GetConsoleMode(h, ctypes.byref(mode)):
                k32.SetConsoleMode(h, mode.value | 0x0004 | 0x0008)  # VT processing, no auto CR
        k32.SetConsoleOutputCP(65001)
    except Exception:
        os.system("")


class Terminal:
    def __init__(self):
        self.out = getattr(sys.stdout, "buffer", None)
        self.is_tty = sys.stdout.isatty()
        self.in_tty = sys.stdin.isatty()
        self._fd = None
        self._saved = None

    # --------------------------------------------------------------- session
    def __enter__(self):
        self.enter()
        return self

    def __exit__(self, *exc):
        self.exit()
        return False

    def enter(self):
        if IS_WIN:
            _enable_windows_vt()
        if self.in_tty and not IS_WIN:
            import termios
            import tty

            self._fd = sys.stdin.fileno()
            self._saved = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)
        # alt screen, hide cursor, no autowrap, clear
        self.write("\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[0m\x1b[2J\x1b[H")

    def exit(self):
        self.write("\x1b[0m\x1b[2J\x1b[?7h\x1b[?25h\x1b[?1049l")
        if self._saved is not None:
            import termios

            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._saved)
            self._saved = None

    # ----------------------------------------------------------------- output
    def write(self, s):
        data = s.encode("utf-8", "replace")
        if self.out is not None:
            self.out.write(data)
            self.out.flush()
        else:
            sys.stdout.write(s)
            sys.stdout.flush()

    def size(self):
        s = shutil.get_terminal_size((120, 40))
        return max(s.columns, 20), max(s.lines, 10)

    # ------------------------------------------------------------------ input
    def keys(self):
        """Return a list of key names pressed since the last call (non-blocking)."""
        out = []
        if IS_WIN:
            try:
                import msvcrt
            except ImportError:
                return out
            while msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0"):
                    code = msvcrt.getwch()
                    out.append({"M": "right", "K": "left", "H": "up", "P": "down"}.get(code, ""))
                else:
                    out.append(_name(ch))
            return [k for k in out if k]
        if self._fd is None:
            return out
        import select

        data = b""
        while True:
            r, _, _ = select.select([self._fd], [], [], 0)
            if not r:
                break
            chunk = os.read(self._fd, 64)
            if not chunk:
                break
            data += chunk
        s = data.decode("utf-8", "ignore")
        i = 0
        while i < len(s):
            ch = s[i]
            if ch == "\x1b":
                if s[i + 1: i + 2] in ("[", "O") and i + 2 < len(s):
                    code = s[i + 2]
                    out.append({"C": "right", "D": "left", "A": "up", "B": "down"}.get(code, ""))
                    i += 3
                    continue
                out.append("esc")
                i += 1
                continue
            out.append(_name(ch))
            i += 1
        return [k for k in out if k]


def _name(ch):
    if ch in ("\r", "\n"):
        return "enter"
    if ch == " ":
        return "space"
    if ch == "\x03":
        return "ctrl-c"
    if ch in ("\x7f", "\x08"):
        return "backspace"
    return ch
