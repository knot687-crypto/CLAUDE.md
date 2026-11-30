"""Dropbox shared links (files and folders).

* File links download directly when ``dl=1`` is set.
* Folder links with ``dl=1`` download the whole folder as a ZIP, which is then
  extracted one file at a time.
"""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass
from typing import TYPE_CHECKING, AsyncIterator, Optional

from ..archives import is_zip, iter_zip
from ..errors import SourceError
from ..http import download
from ..models import LocalFile, RemoteFile
from .base import Source

if TYPE_CHECKING:
    from ..jobs import Job

_SHARE_PATH = re.compile(r"^/(?:e/)?(?:scl/f[io]|s|sh)/", re.IGNORECASE)

HTML_ERROR = (
    "Dropbox returned a web page instead of the file - the link may be deleted, private, "
    "password-protected, or temporarily disabled for too much traffic"
)
STATUS_MESSAGES = {
    404: "this Dropbox link doesn't exist (deleted or mistyped)",
    409: "this Dropbox link is no longer valid",
    429: "this Dropbox link is temporarily disabled because of too much traffic",
    460: "this Dropbox link was restricted by Dropbox",
}


@dataclass
class DropboxLink:
    kind: str  # "file" or "folder"
    download_url: str
    name: Optional[str]
    link_id: str
    only_name: Optional[str] = None  # a single file inside a shared folder


def parse_dropbox_url(url: str) -> Optional[DropboxLink]:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)

    if host.endswith("dropboxusercontent.com"):
        name = urllib.parse.unquote(parts.path.rstrip("/").rsplit("/", 1)[-1]) or None
        return DropboxLink("file", url, name if name and name != "file" else None, "direct")

    if host not in ("dropbox.com", "www.dropbox.com") or not _SHARE_PATH.match(parts.path):
        return None

    path = parts.path
    if path.lower().startswith("/e/"):  # embed links
        path = path[2:]
    segments = [urllib.parse.unquote(s) for s in path.split("/") if s]
    preview = next((v for k, v in query if k == "preview"), None) or None
    kept = [(k, v) for k, v in query if k not in ("dl", "raw", "preview")]
    kept.append(("dl", "1"))

    kind = "folder" if segments[0] == "sh" or segments[:2] == ["scl", "fo"] else "file"
    name: Optional[str] = None
    only_name = preview
    if segments[0] == "scl":
        link_id = segments[2] if len(segments) > 2 else "dropbox"
        if kind == "file":
            name = segments[3] if len(segments) > 3 else None
        elif len(segments) > 4:  # /scl/fo/<id>/<key>/<file inside the folder>
            only_name = segments[-1]
            path = "/" + "/".join(urllib.parse.quote(s) for s in segments[:4])
    elif segments[0] == "s":
        link_id = segments[1] if len(segments) > 1 else "dropbox"
        name = segments[2] if len(segments) > 2 else None
    else:  # /sh/<id>/<key>[/<file>]
        link_id = segments[1] if len(segments) > 1 else "dropbox"
        if len(segments) > 3:
            only_name = segments[-1]
            path = "/" + "/".join(urllib.parse.quote(s) for s in segments[:3])

    download_url = urllib.parse.urlunsplit(
        ("https", "www.dropbox.com", path, urllib.parse.urlencode(kept), ""))
    return DropboxLink(kind, download_url, name, link_id, only_name)


class DropboxSource(Source):
    name = "Dropbox"

    def handles(self, url: str) -> bool:
        return parse_dropbox_url(url) is not None

    def display_name(self, url: str) -> str:
        link = parse_dropbox_url(url)
        return "Dropbox folder" if link and link.kind == "folder" else "Dropbox"

    async def fetch(self, url: str, job: Job) -> AsyncIterator[LocalFile]:
        link = parse_dropbox_url(url)
        if link is None:
            raise SourceError("this doesn't look like a Dropbox share link")

        if link.kind == "file":
            job.progress.total_files = 1
            job.progress.file_index = 1
            job.progress.set_stage("⬇️ Downloading…")
            yield await download(job, RemoteFile(
                name=link.name,
                url=link.download_url,
                fallback_name=f"dropbox-{link.link_id}",
                html_error=HTML_ERROR,
                status_messages=STATUS_MESSAGES,
            ))
            return

        job.progress.set_stage("⬇️ Downloading the folder as a ZIP from Dropbox…")
        archive = await download(job, RemoteFile(
            name=None,
            url=link.download_url,
            fallback_name=f"dropbox-{link.link_id}.zip",
            html_error=HTML_ERROR + " (very large folders can't be downloaded as a ZIP)",
            status_messages=STATUS_MESSAGES,
        ), job.subdir("archives"))
        try:
            if not is_zip(archive.path):
                raise SourceError("Dropbox didn't send a valid ZIP for this folder")
            title = archive.path.stem
            job.progress.title = title
            async for item in iter_zip(archive.path, job, only_name=link.only_name):
                yield item
        finally:
            archive.path.unlink(missing_ok=True)
