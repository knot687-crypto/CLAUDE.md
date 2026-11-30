"""``python -m dlbot check``: verify the installation and configuration."""

from __future__ import annotations

import os
import platform
import shutil
import sys
import urllib.error
import urllib.request

from . import __version__
from .config import ConfigError, load_settings, token_looks_valid
from .discord_api import DiscordAPIError, bot_info
from .tools import versions
from .utils import human_size

OK, WARN, BAD = "✔", "!", "✘"

HOSTS = {
    "Discord": "https://discord.com/api/v10/gateway",
    "MEGA": "https://g.api.mega.co.nz/cs",
    "Dropbox": "https://www.dropbox.com/",
    "cloud.mail.ru": "https://cloud.mail.ru/api/v2/dispatcher/",
    "Google Drive": "https://drive.usercontent.google.com/",
}


def _reachable(url: str) -> bool:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "dlbot-check"}),
                                    timeout=15):
            return True
    except urllib.error.HTTPError:
        return True  # the server answered, that's all we need
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def run_check() -> int:
    problems = 0

    def line(mark: str, text: str) -> None:
        nonlocal problems
        if mark == BAD:
            problems += 1
        print(f" {mark} {text}")

    print(f"Downloader bot v{__version__} - Python {platform.python_version()} on {platform.system()}")
    if sys.version_info < (3, 10):
        line(BAD, "Python 3.10 or newer is required")

    try:
        settings = load_settings(require_token=False)
    except ConfigError as exc:
        line(BAD, f"Configuration error: {exc}")
        return 1

    print("\nTools")
    for name, version in versions(settings).items():
        if version:
            line(OK, f"{name} {version}")
        elif name == "ffmpeg":
            line(WARN, "ffmpeg not found yet - the bot installs a bundled copy on its first start"
                       if settings.auto_install_ffmpeg else
                       "ffmpeg not found - large videos can't be compressed (see README)")
        else:
            line(BAD, f"{name} is not installed - run: pip install -r requirements.txt")

    print("\nStorage")
    try:
        settings.download_dir.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(settings.download_dir).free
        writable = os.access(settings.download_dir, os.W_OK)
        line(OK if writable else BAD, f"{settings.download_dir.resolve()} "
                                      f"({'writable' if writable else 'NOT writable'}, {human_size(free)} free)")
    except OSError as exc:
        line(BAD, f"Download folder problem: {exc}")

    print("\nNetwork")
    for name, url in HOSTS.items():
        reachable = _reachable(url)
        line(OK if reachable else BAD, f"{name} {'reachable' if reachable else 'NOT reachable'}")

    print("\nDiscord")
    token = settings.token
    if not token:
        line(BAD, "DISCORD_TOKEN is not set - run: python -m dlbot setup")
    elif not token_looks_valid(token):
        line(BAD, "DISCORD_TOKEN doesn't look like a bot token")
    else:
        try:
            info = bot_info(token)
        except DiscordAPIError as exc:
            line(BAD, str(exc))
        else:
            line(OK, f"Token works: bot '{info['username']}' (ID {info['id']})")
            if info["message_content"] is False:
                line(WARN, "MESSAGE CONTENT INTENT is off - only slash commands will work. Enable it at "
                           f"https://discord.com/developers/applications/{info['application_id']}/bot")
            elif info["message_content"]:
                line(OK, "Message content intent is enabled")
            from .discord_bot import invite_url

            print(f"\nInvite link:\n  {invite_url(info['application_id'])}")

    print()
    print("All good!" if not problems else f"{problems} problem(s) found.")
    return 1 if problems else 0
