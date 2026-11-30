"""First start without a token: ask for it in the console and save it to ``.env``.

On hosting panels (WispByte, Pterodactyl...) whatever you type in the panel's console
box is sent to the bot, so you never have to create the ``.env`` file yourself.
"""

from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path
from typing import Optional

from .config import clean_token, env_file_path, token_looks_valid

PORTAL = "https://discord.com/developers/applications"


def _read_line(prompt: str) -> Optional[str]:
    """A line from the console, or ``None`` when nobody can type (service, no stdin)."""
    try:
        if sys.stdin is None or sys.stdin.closed:
            return None
        if sys.stdin.isatty():
            return getpass.getpass(prompt)
        print(prompt, flush=True)
        line = sys.stdin.readline()
        return line if line else None
    except (EOFError, KeyboardInterrupt, OSError, ValueError):
        return None


def save_token(env_path: Path, token: str) -> None:
    from .setup_wizard import TEMPLATE, render_env

    if env_path.exists():
        template = env_path.read_text("utf-8")
    else:
        template = TEMPLATE.read_text("utf-8") if TEMPLATE.exists() else None
    env_path.write_text(render_env({"DISCORD_TOKEN": token}, template), "utf-8")
    try:
        env_path.chmod(0o600)  # the token is a password
    except OSError:
        pass
    os.environ["DISCORD_TOKEN"] = token


def ask_for_token(env_path: Optional[Path] = None) -> Optional[str]:
    """Ask for the bot token, save it, and return it (``None`` if nobody answered)."""
    env_path = env_path or env_file_path()
    print("\n" + "=" * 72, flush=True)
    print(" The bot needs its token. Get it here:", flush=True)
    print(f"   {PORTAL} -> your app -> Bot -> Reset Token", flush=True)
    print(" Then paste it in THIS console (the command box) and press Enter.", flush=True)
    print("=" * 72, flush=True)
    for _ in range(5):
        raw = _read_line("Bot token: ")
        if raw is None:
            return None
        token = clean_token(raw)
        if token and token_looks_valid(token):
            save_token(env_path, token)
            print(f"✔ Token saved in {env_path} - starting the bot…", flush=True)
            return token
        print("That doesn't look like a bot token (it is long and has two dots in it). "
              "Paste it again:", flush=True)
    return None
