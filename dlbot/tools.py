"""Versions of the helper tools and keeping gallery-dl / yt-dlp up to date."""

from __future__ import annotations

import asyncio
import importlib
import importlib.metadata
import logging
import shutil
import site
import subprocess
import sys
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from .config import Settings

log = logging.getLogger(__name__)

UPDATE_PACKAGES = ("gallery-dl", "yt-dlp")
_PIP_INSTALL = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                "--no-input", "--quiet", "--no-cache-dir"]
_PIP = [*_PIP_INSTALL, "--upgrade", *UPDATE_PACKAGES]


def package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def ffmpeg_version(ffmpeg: str = "ffmpeg") -> str | None:
    if not shutil.which(ffmpeg):
        return None
    try:
        out = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    first = out.splitlines()[0] if out else ""
    parts = first.split()
    return parts[2] if len(parts) > 2 else (first or None)


def versions(settings: Optional[Settings] = None) -> dict[str, str | None]:
    ffmpeg_exe = None
    if settings is not None:
        from .media import ffmpeg_tools

        ffmpeg_exe = ffmpeg_tools(settings)[0]
    ffmpeg_info = ffmpeg_version(ffmpeg_exe or "ffmpeg")
    if ffmpeg_info and ffmpeg_exe and "imageio_ffmpeg" in ffmpeg_exe:
        ffmpeg_info += " (bundled)"
    return {
        "discord.py": package_version("discord.py"),
        "gallery-dl": package_version("gallery-dl") or package_version("gallery_dl"),
        "yt-dlp": package_version("yt-dlp") or package_version("yt_dlp"),
        "ffmpeg": ffmpeg_info,
    }


def ensure_ffmpeg(settings: Settings) -> Optional[str]:
    """Make sure ffmpeg is available. If it isn't installed, install the pip package
    ``imageio-ffmpeg``, which contains a complete ffmpeg (no admin rights needed - handy
    on Windows and on hosting panels). Returns the ffmpeg path, or ``None``."""
    from . import media

    found = media.ffmpeg_tools(settings)[0]
    if found or not settings.auto_install_ffmpeg:
        return found
    log.info("ffmpeg isn't installed - installing a bundled copy (imageio-ffmpeg, about "
             "165 MB on disk). This happens only once…")
    try:
        result = subprocess.run([*_PIP_INSTALL, "imageio-ffmpeg"], capture_output=True,
                                text=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Could not install imageio-ffmpeg: %s", exc)
        return None
    if result.returncode != 0:
        lines = (result.stderr or result.stdout).strip().splitlines()
        log.warning("Could not install imageio-ffmpeg: %s", lines[-1] if lines else "pip failed")
        return None
    importlib.invalidate_caches()
    try:
        importlib.import_module("imageio_ffmpeg")
    except ImportError:  # installed into the user site, which wasn't on sys.path yet
        site.addsitedir(site.getusersitepackages())
        importlib.invalidate_caches()
    media.reset_tool_cache()
    found = media.ffmpeg_tools(settings)[0]
    if found:
        log.info("Using the bundled ffmpeg: %s", found)
    else:
        log.warning("imageio-ffmpeg has no ffmpeg for this system - video compression is off")
    return found


def update_tools_sync(timeout: int = 240) -> bool:
    """Upgrade gallery-dl and yt-dlp before the bot starts (sites change often)."""
    before = {name: package_version(name) for name in UPDATE_PACKAGES}
    log.info("Checking for gallery-dl / yt-dlp updates (AUTO_UPDATE_TOOLS=true)…")
    try:
        result = subprocess.run(_PIP, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Could not update gallery-dl/yt-dlp: %s", exc)
        return False
    if result.returncode != 0:
        log.warning("Updating gallery-dl/yt-dlp failed: %s",
                    (result.stderr or result.stdout).strip().splitlines()[-1:] or "unknown error")
        return False
    for name in UPDATE_PACKAGES:
        after = package_version(name)
        if after != before[name]:
            log.info("Updated %s %s -> %s", name, before[name], after)
    return True


async def update_tools_async() -> str:
    before = {name: package_version(name) for name in UPDATE_PACKAGES}
    try:
        proc = await asyncio.create_subprocess_exec(
            *_PIP, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), 300)
    except (OSError, asyncio.TimeoutError) as exc:
        return f"❌ Update failed: {exc}"
    if proc.returncode != 0:
        text = (err or out).decode("utf-8", "replace").strip().splitlines()
        return "❌ Update failed: " + (text[-1] if text else f"pip exited with {proc.returncode}")
    lines = []
    for name in UPDATE_PACKAGES:
        after = package_version(name)
        if after != before[name]:
            lines.append(f"• {name}: {before[name]} → **{after}**")
        else:
            lines.append(f"• {name}: {after} (already up to date)")
    return "✅ Done. New versions are used from the next download.\n" + "\n".join(lines)
