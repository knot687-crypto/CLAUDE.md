"""Interactive first-time setup: ``python -m dlbot setup``.

Asks for the bot token and a few preferences, checks the token with Discord,
writes ``.env`` and prints the link to invite the bot to a server.
"""

from __future__ import annotations

import getpass
import re
import sys
from pathlib import Path
from typing import Optional

from dotenv import dotenv_values

from .config import clean_token, token_looks_valid
from .discord_api import DiscordAPIError, bot_info

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / ".env.example"
PORTAL = "https://discord.com/developers/applications"


def _ask(prompt: str, default: Optional[str] = None) -> str:
    suffix = f" [{default}]" if default else ""
    answer = input(f"{prompt}{suffix}: ").strip()
    return answer or (default or "")


def _ask_choice(prompt: str, choices: dict[str, str], default: str) -> str:
    print(prompt)
    keys = list(choices)
    for number, key in enumerate(keys, 1):
        marker = " (default)" if key == default else ""
        print(f"  {number}) {key:<10} {choices[key]}{marker}")
    while True:
        answer = input(f"Choose 1-{len(keys)} [{keys.index(default) + 1}]: ").strip()
        if not answer:
            return default
        if answer.isdigit() and 1 <= int(answer) <= len(keys):
            return keys[int(answer) - 1]
        if answer.lower() in choices:
            return answer.lower()
        print("  Please type one of the numbers above.")


def _ask_ids(prompt: str, default: str) -> str:
    while True:
        answer = _ask(prompt, default or None)
        if answer.lower() in ("-", "none", "clear"):
            return ""
        ids = [part for part in re.split(r"[\s,;]+", answer) if part]
        if all(part.isdigit() for part in ids):
            return ",".join(ids)
        print("  IDs are long numbers. In Discord enable Settings → Advanced → Developer Mode, "
              "then right-click → Copy ID.")


def render_env(values: dict[str, str], template: Optional[str]) -> str:
    """Fill ``values`` into the template, keeping all comments."""
    def fmt(key: str, value: str) -> str:
        if value and re.search(r"[\s#\"']", value):
            value = '"' + value.replace('"', '\\"') + '"'
        return f"{key}={value}"

    if not template:
        return "\n".join(fmt(k, v) for k, v in values.items()) + "\n"
    remaining = dict(values)
    lines = []
    for line in template.splitlines():
        match = re.match(r"^([A-Z][A-Z0-9_]*)=", line)
        if match and match.group(1) in remaining:
            key = match.group(1)
            lines.append(fmt(key, remaining.pop(key)))
        else:
            lines.append(line)
    if remaining:
        lines.append("")
        lines.extend(fmt(k, v) for k, v in remaining.items())
    return "\n".join(lines) + "\n"


def run_wizard(env_path: str = ".env") -> int:
    if not sys.stdin.isatty():
        print("The setup wizard needs an interactive terminal. Alternatively copy .env.example to "
              ".env and fill in DISCORD_TOKEN by hand.")
        return 1
    path = Path(env_path)
    current = {k: (v or "") for k, v in dotenv_values(path).items()} if path.exists() else {}

    print("=" * 64)
    print(" Discord downloader bot - setup")
    print("=" * 64)
    print(f"""
Before you start, create the bot in the Discord Developer Portal:
  1. Open {PORTAL} and click "New Application".
  2. Open the "Bot" page, click "Reset Token" and copy the token.
  3. On the same page enable "MESSAGE CONTENT INTENT" and save.
""")
    try:
        token = None
        info = None
        while True:
            existing = clean_token(current.get("DISCORD_TOKEN"))
            hint = " (press Enter to keep the saved one)" if existing else ""
            entered = clean_token(getpass.getpass(f"Paste your bot token{hint} (input is hidden): "))
            token = entered or existing
            if not token:
                print("  A token is required.")
                continue
            if not token_looks_valid(token):
                print("  That doesn't look like a bot token (it should have two dots). Try again.")
                continue
            print("  Checking the token with Discord…")
            try:
                info = bot_info(token)
            except DiscordAPIError as exc:
                print(f"  {exc}")
                if input("  Use this token anyway? [y/N]: ").strip().lower() != "y":
                    continue
            break

        if info:
            print(f"  ✔ Token works - the bot is called {info['username']}.")
            if info.get("message_content") is False:
                print(f"""  ⚠ MESSAGE CONTENT INTENT is OFF. Automatic link detection and the !dl
    command need it. Turn it on here (Bot page → Privileged Gateway Intents):
    {PORTAL}/{info['application_id']}/bot
    Slash commands like /download work either way.""")

        print("\nWho may use the bot? Enter Discord user IDs separated by commas, or leave it")
        print("empty to let everyone in your server use it. (The bot owner can always use it.)")
        users = _ask_ids("Allowed user IDs", current.get("ALLOWED_USER_IDS", ""))

        print()
        auto = _ask_choice("When should the bot download links on its own?", {
            "supported": "links from MEGA, Dropbox, cloud.mail.ru, Bunkr, Google Drive... ",
            "all": "any link anyone posts",
            "off": "never - only /download, !dl, or when the bot is @mentioned",
        }, current.get("AUTO_DOWNLOAD") or "supported")

        print()
        fallback = _ask_choice(
            "Files too big for Discord (even after compressing) can be uploaded to a public file "
            "host.\nThe bot posts the link and Discord plays the video / shows the picture in the "
            "channel.\nAnyone with the link can download the file. (Change it later with /settings.)",
            {
                "none": "don't upload anywhere, just report that the file was too big",
                "catbox": "catbox.moe - permanent, up to 200 MB (bigger files: Litterbox, 72h)",
                "litterbox": "litterbox.catbox.moe - deleted after 72 hours, up to 1 GB",
            }, current.get("OVERSIZE_FALLBACK") or "none")

        print("\nOptional: the ID of your server, so slash commands appear instantly instead of")
        print("after a few minutes. Leave empty to skip.")
        guild = _ask_ids("Server ID", current.get("GUILD_ID", ""))
    except (EOFError, KeyboardInterrupt):
        print("\nSetup cancelled, nothing was saved.")
        return 1

    values = {
        "DISCORD_TOKEN": token or "",
        "ALLOWED_USER_IDS": users,
        "AUTO_DOWNLOAD": auto,
        "OVERSIZE_FALLBACK": fallback,
        "GUILD_ID": guild,
    }
    template = path.read_text("utf-8") if path.exists() else (
        TEMPLATE.read_text("utf-8") if TEMPLATE.exists() else None)
    path.write_text(render_env(values, template), "utf-8")
    try:
        path.chmod(0o600)  # the token is a password
    except OSError:
        pass

    print(f"\n✔ Saved {path.resolve()}")
    if info:
        from .discord_bot import invite_url

        print("\nAdd the bot to your server with this link:")
        print(f"  {invite_url(info['application_id'])}")
    print("\nThen start the bot:")
    if sys.platform.startswith("win"):
        print("  start.bat        (or: .venv\\Scripts\\python -m dlbot)")
    else:
        print("  ./start.sh       (or: python -m dlbot)")
    print("\nIn Discord, paste a link in a channel or use /download. Use /help for all commands.")
    return 0
