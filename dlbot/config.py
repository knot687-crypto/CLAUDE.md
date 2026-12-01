"""Settings loaded from environment variables (and a ``.env`` file).

Every option is documented in ``.env.example``. Only ``DISCORD_TOKEN`` is
required; everything else has a sensible default.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

MB = 1024 * 1024
PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (compatible; DiscordDownloaderBot/1.0; +https://github.com/Rapptz/discord.py)"
)
AUTO_MODES = ("supported", "all", "off")
FALLBACK_HOSTS = ("none", "litterbox", "catbox")
LITTERBOX_EXPIRIES = ("1h", "12h", "24h", "72h")
FFMPEG_PRESETS = (
    "ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow",
)


class ConfigError(Exception):
    """The configuration is missing or invalid."""


class MissingTokenError(ConfigError):
    """No (valid-looking) bot token is configured."""


def env_file_path(env_file: str = ".env") -> Path:
    """The ``.env`` file in use: the current folder's, else the one next to the code."""
    for candidate in (Path(env_file), PROJECT_DIR / env_file):
        if candidate.is_file():
            return candidate
    return PROJECT_DIR / env_file


def detect_low_resources() -> bool:
    """True on small machines/containers (2 GB of RAM or less), e.g. free hosting panels."""
    limit_mb = None
    server_memory = os.environ.get("SERVER_MEMORY", "")  # set by Pterodactyl-based panels
    if server_memory.isdigit() and int(server_memory) > 0:
        limit_mb = int(server_memory)
    else:
        for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
            try:
                value = Path(path).read_text().strip()
            except OSError:
                continue
            if value.isdigit() and int(value) < (1 << 50):  # "max" or a huge number = no limit
                limit_mb = int(value) // MB
                break
    if limit_mb is None:
        try:
            limit_mb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // MB
        except (AttributeError, ValueError, OSError):
            return False
    return 0 < limit_mb <= 2048


def _raw(name: str) -> Optional[str]:
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    # Tolerate values wrapped in quotes when they come from the real environment.
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value or None


def _str(name: str, default: Optional[str]) -> Optional[str]:
    value = _raw(name)
    return default if value is None else value


def _bool(name: str, default: bool) -> bool:
    value = _raw(name)
    if value is None:
        return default
    lowered = value.lower()
    if lowered in {"1", "true", "yes", "y", "on"}:
        return True
    if lowered in {"0", "false", "no", "n", "off"}:
        return False
    raise ConfigError(f"{name} must be true or false (got {value!r}).")


def _number(name: str, default, *, minimum=None, cast=int):
    value = _raw(name)
    if value is None:
        return default
    try:
        number = cast(value)
    except ValueError:
        kind = "a whole number" if cast is int else "a number"
        raise ConfigError(f"{name} must be {kind} (got {value!r}).") from None
    if minimum is not None and number < minimum:
        raise ConfigError(f"{name} must be at least {minimum} (got {value}).")
    return number


def _megabytes(name: str, default_mb: Optional[float], *, minimum: float = 1) -> Optional[int]:
    value = _number(name, default_mb, minimum=minimum, cast=float)
    return None if value is None else int(value * MB)


def _ids(name: str) -> frozenset[int]:
    value = _raw(name)
    if not value:
        return frozenset()
    ids = set()
    for part in re.split(r"[\s,;]+", value):
        if not part:
            continue
        if not part.isdigit():
            raise ConfigError(
                f"{name} must be a comma-separated list of numeric Discord IDs "
                f"(bad value {part!r}). Enable Developer Mode in Discord, then "
                f"right-click a user/role/channel and choose 'Copy ID'."
            )
        ids.add(int(part))
    return frozenset(ids)


def _choice(name: str, default: str, choices: tuple[str, ...]) -> str:
    value = (_raw(name) or default).lower()
    if value not in choices:
        raise ConfigError(f"{name} must be one of: {', '.join(choices)} (got {value!r}).")
    return value


def clean_token(token: Optional[str]) -> Optional[str]:
    """Tidy up a pasted token: whitespace, quotes, a ``Bot `` or ``DISCORD_TOKEN=`` prefix,
    and stray characters some consoles add when pasting (e.g. Ctrl+V as ``^V``)."""
    if not token:
        return None
    token = re.sub(r"\x1b\[20[01]~", "", token)  # "bracketed paste" markers
    token = token.strip().strip("\"'").strip()
    if token.upper().startswith("DISCORD_TOKEN="):
        token = token.split("=", 1)[1].strip().strip("\"'")
    if token.lower().startswith("bot "):
        token = token[4:].strip()
    token = re.sub(r"[^A-Za-z0-9._-]", "", token)  # a bot token only contains these
    return token or None


def token_looks_valid(token: Optional[str]) -> bool:
    return bool(token) and re.fullmatch(r"[\w-]{20,}\.[\w-]{4,}\.[\w-]{20,}", token or "") is not None


@dataclass(frozen=True)
class Settings:
    token: Optional[str]

    # Who can use the bot and where
    allowed_user_ids: frozenset[int] = frozenset()
    allowed_role_ids: frozenset[int] = frozenset()
    allowed_channel_ids: frozenset[int] = frozenset()
    allow_dms: bool = True

    # How downloads are triggered
    command_prefix: str = "!"
    auto_download: str = "supported"
    guild_ids: frozenset[int] = frozenset()

    # Where and how files are posted
    output_channel_id: Optional[int] = None
    use_threads: bool = False
    spoiler_files: bool = False
    media_only: bool = False
    show_file_names: bool = True

    # Limits
    max_concurrent_jobs: int = 2
    max_jobs_per_user: int = 5
    max_links_per_message: int = 5
    max_files_per_job: int = 300
    max_file_size: int = 4096 * MB
    max_job_size: int = 20480 * MB
    max_upload_size: Optional[int] = None

    # Media processing
    compress_videos: bool = True
    compress_images: bool = True
    convert_to_mp4: bool = True
    extract_archives: bool = True
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    ffmpeg_preset: str = "veryfast"
    ffmpeg_threads: int = 0  # 0 = let ffmpeg decide
    min_video_bitrate_kbps: int = 150
    compress_timeout: int = 1800
    auto_install_ffmpeg: bool = True
    max_image_pixels: int = 400_000_000

    # Files too big for Discord
    oversize_fallback: str = "none"
    litterbox_expiry: str = "72h"
    catbox_userhash: Optional[str] = None

    # Extra downloaders
    tool_chunk_size: int = 10
    enable_gallery_dl: bool = True
    enable_ytdlp: bool = True
    auto_update_tools: bool = True
    gallery_dl_config: Optional[str] = None
    gallery_dl_cookies: Optional[str] = None
    ytdlp_cookies: Optional[str] = None
    ytdlp_max_height: int = 1080

    # Misc
    low_resources: bool = False
    download_dir: Path = Path("downloads")
    log_level: str = "INFO"
    log_file: Optional[str] = None
    progress_interval: float = 3.0
    http_timeout: int = 60
    user_agent: str = DEFAULT_USER_AGENT


def load_settings(env_file: Optional[str] = ".env", *, require_token: bool = True) -> Settings:
    """Read settings from the environment, after loading ``env_file`` if it exists.

    Variables that are already set in the real environment win over the file.
    """
    if env_file:
        from dotenv import load_dotenv

        # Look in the current folder first, then next to the bot's code (hosting panels
        # don't always start the bot from the project folder).
        path = env_file_path(env_file)
        if path.is_file():
            load_dotenv(path, override=False)

    token = clean_token(_raw("DISCORD_TOKEN"))
    if require_token:
        if not token:
            raise MissingTokenError(
                "DISCORD_TOKEN is not set. Run `python -m dlbot setup` (or copy .env.example "
                "to .env) and paste your bot token from the Discord Developer Portal."
            )
        if not token_looks_valid(token):
            raise MissingTokenError(
                "DISCORD_TOKEN does not look like a bot token. Copy it again from the Discord "
                "Developer Portal -> your application -> Bot -> Reset Token."
            )

    output_channel = _raw("OUTPUT_CHANNEL_ID")
    if output_channel is not None and not output_channel.isdigit():
        raise ConfigError("OUTPUT_CHANNEL_ID must be a numeric channel ID.")

    log_level = (_str("LOG_LEVEL", "INFO") or "INFO").upper()
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        raise ConfigError("LOG_LEVEL must be DEBUG, INFO, WARNING or ERROR.")

    max_upload = _megabytes("MAX_UPLOAD_MB", None, minimum=1)
    guild_ids = _ids("GUILD_IDS") | _ids("GUILD_ID")
    # Small free hosts (e.g. 512 MB RAM / 1 GB disk): gentler defaults. Detected
    # automatically unless LOW_RESOURCES is set; values set explicitly still win.
    low = _bool("LOW_RESOURCES", detect_low_resources())

    return Settings(
        token=token,
        allowed_user_ids=_ids("ALLOWED_USER_IDS"),
        allowed_role_ids=_ids("ALLOWED_ROLE_IDS"),
        allowed_channel_ids=_ids("ALLOWED_CHANNEL_IDS"),
        allow_dms=_bool("ALLOW_DMS", True),
        command_prefix=_str("COMMAND_PREFIX", "!") or "!",
        auto_download=_choice("AUTO_DOWNLOAD", "supported", AUTO_MODES),
        guild_ids=guild_ids,
        output_channel_id=int(output_channel) if output_channel else None,
        use_threads=_bool("USE_THREADS", False),
        spoiler_files=_bool("SPOILER_FILES", False),
        media_only=_bool("MEDIA_ONLY", False),
        show_file_names=_bool("SHOW_FILE_NAMES", True),
        max_concurrent_jobs=_number("MAX_CONCURRENT_JOBS", 1 if low else 2, minimum=1),
        max_jobs_per_user=_number("MAX_JOBS_PER_USER", 5, minimum=1),
        max_links_per_message=_number("MAX_LINKS_PER_MESSAGE", 5, minimum=1),
        max_files_per_job=_number("MAX_FILES_PER_JOB", 300, minimum=1),
        max_file_size=_megabytes("MAX_FILE_SIZE_MB", 250 if low else 4096),
        max_job_size=_megabytes("MAX_JOB_SIZE_MB", 20480),
        max_upload_size=max_upload,
        compress_videos=_bool("COMPRESS_VIDEOS", True),
        compress_images=_bool("COMPRESS_IMAGES", True),
        convert_to_mp4=_bool("CONVERT_TO_MP4", True),
        extract_archives=_bool("EXTRACT_ARCHIVES", True),
        ffmpeg_path=_str("FFMPEG_PATH", "ffmpeg") or "ffmpeg",
        ffprobe_path=_str("FFPROBE_PATH", "ffprobe") or "ffprobe",
        ffmpeg_preset=_choice("FFMPEG_PRESET", "superfast" if low else "veryfast", FFMPEG_PRESETS),
        ffmpeg_threads=_number("FFMPEG_THREADS", 2 if low else 0, minimum=0),
        auto_install_ffmpeg=_bool("AUTO_INSTALL_FFMPEG", True),
        max_image_pixels=_number("MAX_IMAGE_MEGAPIXELS", 60 if low else 400, minimum=1) * 1_000_000,
        min_video_bitrate_kbps=_number("MIN_VIDEO_BITRATE_KBPS", 150, minimum=50),
        compress_timeout=_number("COMPRESS_TIMEOUT_MINUTES", 30, minimum=1) * 60,
        oversize_fallback=_choice("OVERSIZE_FALLBACK", "none", FALLBACK_HOSTS),
        litterbox_expiry=_choice("LITTERBOX_EXPIRY", "72h", LITTERBOX_EXPIRIES),
        catbox_userhash=_raw("CATBOX_USERHASH"),
        tool_chunk_size=_number("TOOL_CHUNK_SIZE", 2 if low else 10, minimum=1),
        enable_gallery_dl=_bool("ENABLE_GALLERY_DL", True),
        enable_ytdlp=_bool("ENABLE_YTDLP", True),
        auto_update_tools=_bool("AUTO_UPDATE_TOOLS", True),
        gallery_dl_config=_raw("GALLERY_DL_CONFIG"),
        gallery_dl_cookies=_raw("GALLERY_DL_COOKIES"),
        ytdlp_cookies=_raw("YTDLP_COOKIES"),
        ytdlp_max_height=_number("YTDLP_MAX_HEIGHT", 1080, minimum=144),
        low_resources=low,
        download_dir=Path(_str("DOWNLOAD_DIR", "downloads") or "downloads"),
        log_level=log_level,
        log_file=_raw("LOG_FILE"),
        progress_interval=_number("PROGRESS_UPDATE_SECONDS", 3.0, minimum=1.0, cast=float),
        http_timeout=_number("HTTP_TIMEOUT_SECONDS", 60, minimum=5),
        user_agent=_str("USER_AGENT", DEFAULT_USER_AGENT) or DEFAULT_USER_AGENT,
    )
