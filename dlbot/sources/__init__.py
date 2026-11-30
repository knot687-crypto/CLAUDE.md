"""Picks the right source(s) for a link."""

from __future__ import annotations

import asyncio
import re
from pathlib import PurePosixPath
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from ..utils import ARCHIVE_EXTS, AUDIO_EXTS, IMAGE_EXTS, VIDEO_EXTS, url_host
from .base import HttpSource, Source
from .direct import DirectSource
from .dropbox import DropboxSource
from .gallerydl import GalleryDLSource
from .gdrive import GoogleDriveSource
from .mailru import MailRuSource
from .mega import MegaSource
from .ytdlp import YtDlpSource

if TYPE_CHECKING:
    from ..config import Settings

MEGA = MegaSource()
DROPBOX = DropboxSource()
MAILRU = MailRuSource()
GDRIVE = GoogleDriveSource()
GALLERY_DL = GalleryDLSource()
YTDLP = YtDlpSource()
DIRECT = DirectSource()

NATIVE_SOURCES: tuple[Source, ...] = (MEGA, DROPBOX, MAILRU, GDRIVE)

# File/media hosts whose links are downloaded automatically in AUTO_DOWNLOAD=supported mode
# (they are handled by gallery-dl).
FILE_HOST_RE = re.compile(
    r"(?:^|\.)(?:"
    r"bunkrr?\.[a-z]{2,}|bunkr-albums\.io|"
    r"gofile\.io|pixeldrain\.(?:com|net)|cyberdrop\.(?:me|to|cc|cr)|"
    r"catbox\.moe|imgbox\.com|pixhost\.to|imagebam\.com|erome\.com|"
    r"saint2?\.(?:su|to|cr|pk)|turbo\.cr|redgifs\.com|imgur\.com"
    r")$",
    re.IGNORECASE,
)
DIRECT_EXTS = IMAGE_EXTS | VIDEO_EXTS | AUDIO_EXTS | ARCHIVE_EXTS | {".pdf", ".rar", ".7z"}

SUPPORTED_SITES = (
    ("MEGA", "files and folders"),
    ("Dropbox", "files and folders"),
    ("cloud.mail.ru", "files and folders"),
    ("Google Drive", "files and folders"),
    ("Bunkr", "albums and files (via gallery-dl)"),
    ("Gofile, Pixeldrain, Cyberdrop, Catbox, Imgur, Erome, RedGIFs, Reddit, X/Twitter…",
     "via gallery-dl"),
    ("YouTube, TikTok, Instagram, Vimeo and 1000s more video sites", "via yt-dlp"),
    ("Direct links", "any link that points straight to a file"),
)


def _path_ext(url: str) -> str:
    try:
        return PurePosixPath(urlsplit(url).path).suffix.lower()
    except ValueError:
        return ""


def native_source(url: str) -> Source | None:
    for source in NATIVE_SOURCES:
        if source.handles(url):
            return source
    return None


def is_file_host_link(url: str) -> bool:
    """True for links that AUTO_DOWNLOAD=supported should pick up on its own."""
    if native_source(url) is not None:
        return True
    if FILE_HOST_RE.search(url_host(url)):
        return True
    return _path_ext(url) in DIRECT_EXTS


async def candidates(url: str, settings: Settings) -> list[Source]:
    """Sources to try for ``url``, best first."""
    native = native_source(url)
    if native is not None:
        return [native]

    result: list[Source] = []
    if _path_ext(url) in DIRECT_EXTS:
        result.append(DIRECT)
    if settings.enable_gallery_dl and await asyncio.to_thread(GalleryDLSource.supports, url):
        result.append(GALLERY_DL)
    if settings.enable_ytdlp and await asyncio.to_thread(YtDlpSource.supports, url):
        result.append(YTDLP)
    if DIRECT not in result:
        result.append(DIRECT)
    if settings.enable_ytdlp and YTDLP not in result:
        result.append(YTDLP)  # its generic extractor may find an embedded video
    return result


__all__ = [
    "Source", "HttpSource", "candidates", "native_source", "is_file_host_link",
    "SUPPORTED_SITES", "MEGA", "DROPBOX", "MAILRU", "GDRIVE", "GALLERY_DL", "YTDLP", "DIRECT",
]
