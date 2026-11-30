"""Command-line entry point.

    python -m dlbot           start the bot
    python -m dlbot setup     interactive setup (token, permissions, invite link)
    python -m dlbot check     check the installation and configuration
"""

from __future__ import annotations

import asyncio
import logging
import logging.handlers
import shutil
import sys
from pathlib import Path

USAGE = __doc__


def setup_logging(level: str, log_file: str | None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(
            log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"))
    logging.basicConfig(level=level, handlers=handlers,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")
    logging.getLogger("discord.gateway").setLevel(logging.WARNING)
    client_log = logging.getLogger("discord.client")
    client_log.setLevel(logging.WARNING if level != "DEBUG" else level)
    # This bot never joins voice channels, so the voice library warnings are just noise.
    client_log.addFilter(lambda record: "voice will NOT be supported" not in record.getMessage())


def clean_old_downloads(directory: Path) -> None:
    """Remove job folders left behind by a crash."""
    if not directory.is_dir():
        return
    for leftover in directory.glob("job-*"):
        shutil.rmtree(leftover, ignore_errors=True)


def run_bot() -> int:
    from .config import ConfigError, MissingTokenError, load_settings

    try:
        try:
            settings = load_settings()
        except MissingTokenError as exc:
            from .firstrun import ask_for_token

            if ask_for_token() is None:
                raise exc
            settings = load_settings()
    except ConfigError as exc:
        print(f"Configuration problem: {exc}", file=sys.stderr)
        return 1

    setup_logging(settings.log_level, settings.log_file)
    log = logging.getLogger("dlbot")
    settings.download_dir.mkdir(parents=True, exist_ok=True)
    clean_old_downloads(settings.download_dir)

    from .tools import ensure_ffmpeg, update_tools_sync

    if settings.auto_update_tools:
        update_tools_sync()
    ensure_ffmpeg(settings)
    if settings.low_resources:
        log.info("LOW_RESOURCES mode: %d download(s) at a time, files up to %d MB",
                 settings.max_concurrent_jobs, settings.max_file_size // (1024 * 1024))

    import discord

    from .discord_bot import DownloaderBot

    async def runner(message_content: bool) -> None:
        bot = DownloaderBot(settings, message_content=message_content)
        async with bot:
            await bot.start(settings.token)

    try:
        try:
            asyncio.run(runner(True))
        except discord.PrivilegedIntentsRequired:
            log.error(
                "The MESSAGE CONTENT INTENT is not enabled for this bot, so it can't see links in "
                "normal messages. Enable it in the Developer Portal (your app -> Bot -> Privileged "
                "Gateway Intents -> Message Content Intent). Starting with slash commands only…")
            asyncio.run(runner(False))
    except discord.LoginFailure:
        log.error("Discord rejected the bot token. Run `python -m dlbot setup` to enter a new one.")
        return 1
    except KeyboardInterrupt:
        log.info("Stopped.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    command = args[0].lower() if args else "run"
    if command in ("run", "start"):
        return run_bot()
    if command in ("setup", "configure", "config"):
        from .setup_wizard import run_wizard

        return run_wizard()
    if command in ("check", "doctor"):
        from .selfcheck import run_check

        return run_check()
    if command in ("version", "--version", "-V"):
        from . import __version__

        print(__version__)
        return 0
    print(USAGE)
    return 0 if command in ("help", "-h", "--help") else 2


if __name__ == "__main__":
    sys.exit(main())
