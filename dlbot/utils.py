"""Generic helpers: URL extraction, file names, sizes and file types."""

from __future__ import annotations

import itertools
import mimetypes
import re
import unicodedata
import urllib.parse
from pathlib import Path
from typing import Iterable, Optional

# --------------------------------------------------------------------------- URLs

# Stops at whitespace, quotes, angle brackets (Discord's <url> syntax) and pipes
# (Discord's ||spoiler|| syntax).
_URL_RE = re.compile(r"""https?://[^\s<>"'`|\\^{}]+""", re.IGNORECASE)
_TRAILING = ".,;:!?*~'\""


def _trim_url(url: str) -> str:
    while url:
        last = url[-1]
        if last in _TRAILING:
            url = url[:-1]
            continue
        if last in ")]":
            opener = "(" if last == ")" else "["
            if url.count(opener) < url.count(last):
                url = url[:-1]
                continue
        break
    return url


def extract_urls(text: Optional[str]) -> list[str]:
    """Return the unique http(s) URLs in ``text``, in order of appearance."""
    urls: list[str] = []
    seen = set()
    for match in _URL_RE.finditer(text or ""):
        url = _trim_url(match.group(0))
        if len(url) > 10 and url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def url_host(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def short_url(url: str, limit: int = 60) -> str:
    """A shortened, human-readable version of ``url`` (without secrets after '#')."""
    parts = urllib.parse.urlsplit(url)
    text = (parts.hostname or "") + parts.path
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text


# --------------------------------------------------------------------- file names

_INVALID_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitize_filename(name: Optional[str], max_bytes: int = 180) -> str:
    """Make ``name`` safe on Windows/macOS/Linux, keeping the extension."""
    name = unicodedata.normalize("NFC", name or "")
    name = _INVALID_CHARS.sub("_", name).strip().strip(".").strip()
    if not name:
        name = "file"
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem or len(ext) > 12 or " " in ext:
        stem, ext = name, ""
    if stem.upper() in _RESERVED_NAMES:
        stem = "_" + stem
    suffix = f".{ext}" if ext else ""
    budget = max(8, max_bytes - len(suffix.encode("utf-8")))
    stem = stem.encode("utf-8")[:budget].decode("utf-8", "ignore").rstrip(" .") or "file"
    return stem + suffix


def unique_path(directory: Path, name: str) -> Path:
    """``directory / name``, adding `` (1)``, `` (2)``... if the file exists."""
    candidate = directory / name
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    for counter in itertools.count(1):
        candidate = directory / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
    raise AssertionError("unreachable")


def filename_from_content_disposition(value: Optional[str]) -> Optional[str]:
    """Extract the file name from a ``Content-Disposition`` header."""
    if not value:
        return None
    match = re.search(r"filename\*\s*=\s*([\w-]*)'[^']*'([^;]+)", value, re.IGNORECASE)
    if match:
        charset = match.group(1) or "utf-8"
        raw = match.group(2).strip().strip('"')
        try:
            name = urllib.parse.unquote(raw, encoding=charset, errors="replace")
        except LookupError:
            name = urllib.parse.unquote(raw)
        if name.strip():
            return name.strip()
    match = re.search(r'filename\s*=\s*"((?:[^"\\]|\\.)*)"', value, re.IGNORECASE) or re.search(
        r"filename\s*=\s*([^;]+)", value, re.IGNORECASE
    )
    if match:
        name = match.group(1).strip().replace('\\"', '"')
        try:  # servers sometimes send raw UTF-8 bytes that end up decoded as latin-1
            name = name.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
        name = urllib.parse.unquote(name) if "%" in name else name
        return name.strip() or None
    return None


def filename_from_url(url: str) -> Optional[str]:
    try:
        path = urllib.parse.urlsplit(url).path
    except ValueError:
        return None
    segment = path.rstrip("/").rsplit("/", 1)[-1]
    segment = urllib.parse.unquote(segment).strip()
    return segment or None


def natural_key(text: str) -> list:
    """Sort key so that 'file2' comes before 'file10'."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text)]


# ------------------------------------------------------------------- sizes & time


def human_size(num: Optional[float]) -> str:
    if num is None:
        return "?"
    num = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024 or unit == "TB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} TB"


def human_duration(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return "?"
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: max(0, limit - 1)] + "…"


def code_safe(text: str) -> str:
    """Text that can be wrapped in single backticks in Discord markdown."""
    return (text or "").replace("`", "ˋ").replace("\n", " ")


# --------------------------------------------------------------------- file types

IMAGE_EXTS = frozenset(
    {".jpg", ".jpeg", ".jfif", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff",
     ".heic", ".heif", ".avif"}
)
VIDEO_EXTS = frozenset(
    {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".flv", ".ts", ".m2ts",
     ".mts", ".3gp", ".mpg", ".mpeg", ".ogv", ".vob", ".f4v"}
)
AUDIO_EXTS = frozenset({".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".flac", ".wma"})
ARCHIVE_EXTS = frozenset({".zip"})


def media_kind(name: str) -> str:
    """'image', 'video', 'audio' or 'other', judged by the file extension."""
    ext = Path(name or "").suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    return "other"


def guess_extension(content_type: Optional[str]) -> Optional[str]:
    if not content_type:
        return None
    mime = content_type.split(";", 1)[0].strip().lower()
    if mime in ("application/octet-stream", "application/binary", "binary/octet-stream"):
        return None
    special = {"image/jpeg": ".jpg", "video/quicktime": ".mov", "audio/mpeg": ".mp3"}
    return special.get(mime) or mimetypes.guess_extension(mime)


def sniff_extension(path: Path) -> Optional[str]:
    """Guess a file extension from the first bytes of a file."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(64)
    except OSError:
        return None
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return ".avi"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return ".wav"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand == b"qt  ":
            return ".mov"
        if brand in (b"M4A ", b"M4B "):
            return ".m4a"
        if brand in (b"heic", b"heix", b"mif1", b"msf1"):
            return ".heic"
        if brand in (b"avif", b"avis"):
            return ".avif"
        return ".mp4"
    if head.startswith(b"\x1aE\xdf\xa3"):
        return ".webm" if b"webm" in head else ".mkv"
    if head.startswith(b"PK\x03\x04"):
        return ".zip"
    if head.startswith(b"%PDF"):
        return ".pdf"
    if head.startswith(b"ID3") or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return ".mp3"
    if head.startswith(b"OggS"):
        return ".ogg"
    if head.startswith(b"fLaC"):
        return ".flac"
    if head.startswith(b"Rar!"):
        return ".rar"
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return ".7z"
    if head.startswith(b"FLV"):
        return ".flv"
    return None


def ensure_extension(path: Path) -> Path:
    """Rename ``path`` so it has an extension matching its content, if it lacks one."""
    if path.suffix and len(path.suffix) <= 6:
        return path
    ext = sniff_extension(path)
    if not ext:
        return path
    target = unique_path(path.parent, path.name + ext)
    try:
        path.rename(target)
    except OSError:
        return path
    return target


def join_folder(*parts: Iterable[str] | str) -> str:
    cleaned = [str(p).strip("/") for p in parts if p and str(p).strip("/")]
    return "/".join(cleaned)
