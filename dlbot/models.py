"""Small data classes passed between the download and upload stages."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional


@dataclass
class RemoteFile:
    """A file that can be fetched over HTTP(S) by :func:`dlbot.http.download`."""

    name: Optional[str]
    """File name. ``None`` means: take it from the server's response."""

    url: Optional[str] = None
    """Download URL. May be ``None`` when :attr:`get_url` is set."""

    size: Optional[int] = None
    folder: str = ""
    """Folder path inside a shared folder (shown in captions)."""

    headers: dict[str, str] = field(default_factory=dict)

    get_url: Optional[Callable[[], Awaitable[str]]] = None
    """Coroutine returning a fresh download URL (for expiring/one-time URLs)."""

    url_retries: int = 2
    """How many times to fetch a fresh URL when the server answers 401/403/404/410."""

    decryptor: Optional[Callable[[int], Any]] = None
    """``decryptor(offset)`` returns an object with ``.decrypt(bytes)`` positioned
    at ``offset`` (used for MEGA's client-side encryption)."""

    fallback_name: Optional[str] = None
    """Name used when neither :attr:`name` nor the server provide one."""

    allow_html: bool = False
    html_error: Optional[str] = None
    """Error shown when the server returns a web page instead of the file."""

    status_messages: dict[int, str] = field(default_factory=dict)
    fatal_statuses: frozenset[int] = frozenset()
    """HTTP statuses that should stop the whole job (e.g. MEGA's 509 quota error)."""


@dataclass
class Resolved:
    """Result of resolving a link into individual files."""

    files: list[RemoteFile]
    title: Optional[str] = None


@dataclass
class LocalFile:
    """A file that has been downloaded to disk."""

    path: Path
    name: str
    folder: str = ""

    @property
    def size(self) -> int:
        try:
            return self.path.stat().st_size
        except OSError:
            return 0


@dataclass
class ReadyFile:
    """A file that fits Discord's upload limit and is ready to be sent."""

    path: Path
    name: str
    size: int
    folder: str = ""
    note: Optional[str] = None


@dataclass
class LinkItem:
    """A file that was too big for Discord and was uploaded to a file host."""

    name: str
    url: str
    size: int
    folder: str = ""
    host: str = "a file host"
    expires: Optional[str] = None  # e.g. "72h"; None = permanent
