"""Google Drive public files and folders (no API key needed)."""

from __future__ import annotations

import html
import re
from typing import TYPE_CHECKING, Optional

from ..errors import SourceError
from ..http import fetch_text
from ..models import RemoteFile, Resolved
from ..utils import join_folder
from .base import HttpSource

if TYPE_CHECKING:
    from ..jobs import Job

_ID = r"([A-Za-z0-9_-]{10,})"
FILE_PATTERNS = (
    re.compile(r"drive\.google\.com/file/(?:u/\d+/)?d/" + _ID),
    re.compile(r"drive\.google\.com/(?:open|uc)\?(?:[^#]*&)?id=" + _ID),
    re.compile(r"drive\.usercontent\.google\.com/(?:download|u/\d+/uc|uc)\?(?:[^#]*&)?id=" + _ID),
    re.compile(r"docs\.google\.com/uc\?(?:[^#]*&)?id=" + _ID),
)
FOLDER_PATTERNS = (
    re.compile(r"drive\.google\.com/drive/(?:u/\d+/)?(?:mobile/)?folders/" + _ID),
    re.compile(r"drive\.google\.com/(?:embedded)?folderview\?(?:[^#]*&)?id=" + _ID),
)
_ENTRY_RE = re.compile(
    r'<div class="flip-entry" id="entry-([\w-]+)".*?<a href="([^"]+)".*?'
    r'<div class="flip-entry-title">(.*?)</div>',
    re.DOTALL,
)
_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.DOTALL)
MAX_DEPTH = 10

HTML_ERROR = (
    "Google Drive returned a web page instead of the file - it may be private, deleted, a Google "
    "Docs file, or over its download quota ('too many users have downloaded this file')"
)


def download_url(file_id: str) -> str:
    return f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"


def parse_folder_page(page: str) -> tuple[Optional[str], list[tuple[str, str, str]]]:
    """Return ``(title, [(id, href, name), ...])`` from an embedded folder view page."""
    title_match = _TITLE_RE.search(page)
    title = html.unescape(title_match.group(1)).strip() if title_match else None
    entries = [(eid, html.unescape(href), html.unescape(name).strip())
               for eid, href, name in _ENTRY_RE.findall(page)]
    return title, entries


class GoogleDriveSource(HttpSource):
    name = "Google Drive"

    def handles(self, url: str) -> bool:
        return any(p.search(url) for p in FILE_PATTERNS + FOLDER_PATTERNS)

    def _remote(self, file_id: str, name: Optional[str], folder: str = "") -> RemoteFile:
        return RemoteFile(
            name=name,
            url=download_url(file_id),
            folder=folder,
            fallback_name=f"gdrive-{file_id}",
            html_error=HTML_ERROR,
            status_messages={404: "this Google Drive file doesn't exist or isn't shared publicly"},
        )

    async def resolve(self, url: str, job: Job) -> Resolved:
        for pattern in FOLDER_PATTERNS:
            match = pattern.search(url)
            if match:
                files: list[RemoteFile] = []
                title = await self._walk(job, match.group(1), "", files, 0, set())
                return Resolved(files=files, title=title)
        for pattern in FILE_PATTERNS:
            match = pattern.search(url)
            if match:
                return Resolved(files=[self._remote(match.group(1), None)])
        raise SourceError("this doesn't look like a Google Drive file or folder link")

    async def _walk(self, job: Job, folder_id: str, prefix: str, files: list[RemoteFile],
                    depth: int, seen: set[str]) -> Optional[str]:
        seen.add(folder_id)
        status, page = await fetch_text(
            job.http, f"https://drive.google.com/embeddedfolderview?id={folder_id}")
        if status >= 400:
            if depth == 0:
                raise SourceError("this Google Drive folder doesn't exist or isn't shared publicly")
            return None
        title, entries = parse_folder_page(page)
        for entry_id, href, name in entries:
            if len(files) >= job.settings.max_files_per_job:
                break
            job.raise_if_cancelled()
            if "/folders/" in href:
                if depth < MAX_DEPTH and entry_id not in seen:
                    await self._walk(job, entry_id, join_folder(prefix, name), files, depth + 1, seen)
            else:
                files.append(self._remote(entry_id, name or None, prefix))
        return title
