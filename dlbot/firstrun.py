"""Asking for the bot token: in the setup wizard, and on a first start without one.

* In a normal terminal the token is typed/pasted visibly (hidden input breaks
  pasting in some Windows consoles). On Windows, pressing Enter on an empty line
  opens Notepad to paste into instead.
* On hosting panels (WispByte, Pterodactyl...) whatever you type in the panel's
  console box is sent to the bot, so you never have to create ``.env`` yourself.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from .config import PROJECT_DIR, clean_token, env_file_path, token_looks_valid

PORTAL = "https://discord.com/developers/applications"
NOT_A_TOKEN = ("That doesn't look like a bot token (it's long and has two dots in it). "
               "Copy it again from the Developer Portal and paste it:")


def _input(prompt: str) -> Optional[str]:
    try:
        return input(prompt)
    except (EOFError, KeyboardInterrupt, OSError):
        return None


def token_via_notepad() -> Optional[str]:
    """Windows: let the user paste the token into Notepad. ``None`` if that isn't possible."""
    if os.name != "nt":
        return None
    path = PROJECT_DIR / "paste-your-token-here.txt"
    try:
        path.write_text("", "utf-8")
        subprocess.Popen(["notepad.exe", str(path)])
    except OSError:
        return None
    print("Notepad opened. Paste your token there (Ctrl+V), save it (Ctrl+S) and close Notepad.")
    try:
        if _input("Then come back to this window and press Enter... ") is None:
            return None
        return path.read_text("utf-8", errors="ignore")
    except OSError:
        return None
    finally:
        try:
            path.unlink()
        except OSError:
            pass


def read_token_interactive(existing: Optional[str] = None) -> Optional[str]:
    """Ask for the token in a terminal. Returns a valid-looking token, ``existing`` if the
    user keeps it, or ``None`` if they gave up."""
    print("Paste your bot token here and press Enter.")
    print("  To paste: press Ctrl+V or right-click inside this window. You'll see the token")
    print("  on screen - that's fine on your own computer.")
    if existing:
        print("  Press Enter without pasting anything to keep the token that's already saved.")
    elif os.name == "nt":
        print("  If pasting doesn't work, just press Enter and Notepad will open for you.")
    for _ in range(6):
        raw = _input("Bot token: ")
        if raw is None:
            return None
        if not raw.strip():
            if existing:
                return existing
            raw = token_via_notepad()
            if raw is None:
                print("Paste the token first, then press Enter.")
                continue
        token = clean_token(raw)
        if token and token_looks_valid(token):
            return token
        print(NOT_A_TOKEN)
    return None


def _read_panel_line(prompt: str) -> Optional[str]:
    """A line sent through a hosting panel's console (stdin isn't a terminal there)."""
    try:
        if sys.stdin is None or sys.stdin.closed:
            return None
        print(prompt, flush=True)
        line = sys.stdin.readline()
        return line if line else None
    except (EOFError, KeyboardInterrupt, OSError, ValueError):
        return None


def save_token(env_path: Path, token: str) -> None:
    from .envfile import update_env

    update_env({"DISCORD_TOKEN": token}, env_path)


def ask_for_token(env_path: Optional[Path] = None) -> Optional[str]:
    """First start without a token: ask for it, save it, and return it (``None`` if
    nobody can answer, e.g. when running as a background service)."""
    env_path = env_path or env_file_path()
    print("\n" + "=" * 72, flush=True)
    print(" The bot needs its token. Get it here:", flush=True)
    print(f"   {PORTAL} -> your app -> Bot -> Reset Token", flush=True)
    print("=" * 72, flush=True)
    interactive = sys.stdin is not None and not sys.stdin.closed and sys.stdin.isatty()
    token = None
    if interactive:
        token = read_token_interactive()
    else:
        print(" Paste it in THIS console (the command box) and press Enter.", flush=True)
        for _ in range(5):
            raw = _read_panel_line("Bot token: ")
            if raw is None:
                return None
            token = clean_token(raw)
            if token and token_looks_valid(token):
                break
            token = None
            print(NOT_A_TOKEN, flush=True)
    if not token:
        return None
    save_token(env_path, token)
    print(f"✔ Token saved in {env_path} - starting the bot…", flush=True)
    return token
