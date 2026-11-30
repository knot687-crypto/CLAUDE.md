"""cloud.mail.ru public links (files and folders).

Folder contents come from ``/api/v2/folder?weblink=...``. A file downloads from
``<weblink_get server>/<weblink>``, where the server URL (which embeds a
short-lived token tied to the requesting IP) comes from ``/api/v2/dispatcher/``.
A fresh token is fetched for every file.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import TYPE_CHECKING, Optional

import aiohttp

from ..errors import SourceError
from ..http import fetch_json
from ..models import RemoteFile, Resolved
from ..utils import join_folder, natural_key
from .base import HttpSource

if TYPE_CHECKING:
    from ..jobs import Job

API = "https://cloud.mail.ru/api/v2"
PAGE_SIZE = 500
MAX_DEPTH = 25
NO_KEEPALIVE = {"Connection": "close"}
_PATTERN = re.compile(r"^https?://(?:www\.)?cloud\.mail\.ru/public/([^/?#]+/[^/?#]+)((?:/[^?#]*)?)",
                      re.IGNORECASE)

STATUS_MESSAGES = {
    403: "cloud.mail.ru refused the download (HTTP 403) - the link may have reached its download limit",
    404: "cloud.mail.ru refused the download (HTTP 404) - the file may have been removed, or the "
         "link reached its download limit",
}


def parse_weblink(url: str) -> Optional[str]:
    match = _PATTERN.match(url)
    if not match:
        return None
    rest = urllib.parse.unquote(match.group(2) or "").strip("/")
    return match.group(1) + (f"/{rest}" if rest else "")


def build_download_url(base: str, weblink: str) -> str:
    return base.rstrip("/") + "/" + urllib.parse.quote(weblink, safe="/")


def _is_folder(item: dict) -> bool:
    return item.get("kind") == "folder" or item.get("type") == "folder"


class MailRuSource(HttpSource):
    name = "cloud.mail.ru"

    def handles(self, url: str) -> bool:
        return parse_weblink(url) is not None

    async def _list(self, http: aiohttp.ClientSession, weblink: str) -> tuple[dict, list[dict]]:
        items: list[dict] = []
        info: Optional[dict] = None
        offset = 0
        while True:
            data = await fetch_json(http, f"{API}/folder",
                                    params={"weblink": weblink, "offset": offset, "limit": PAGE_SIZE})
            body = data.get("body") if isinstance(data, dict) else None
            status = data.get("status") if isinstance(data, dict) else None
            if status != 200 or not isinstance(body, dict):
                error = None
                if isinstance(body, dict) and isinstance(body.get("weblink"), dict):
                    error = body["weblink"].get("error")
                if status == 404 or error == "not_exists":
                    raise SourceError("this cloud.mail.ru link doesn't exist (deleted or mistyped)")
                if status == 403:
                    raise SourceError("this cloud.mail.ru link is private")
                raise SourceError(f"cloud.mail.ru returned an error ({status}: {error or 'unknown'})")
            info = info or body
            page = [i for i in body.get("list") or [] if isinstance(i, dict)]
            items.extend(page)
            count = body.get("count") or {}
            total = int(count.get("files") or 0) + int(count.get("folders") or 0)
            if len(page) < PAGE_SIZE or len(items) >= total:
                break
            offset += len(page)
        return info or {}, items

    async def _download_url(self, http: aiohttp.ClientSession, weblink: str) -> str:
        # Download tokens are tied to the client's IP address. Fresh connections (no
        # keep-alive) make retries work even behind NAT pools/proxies with several IPs.
        data = await fetch_json(http, f"{API}/dispatcher/", headers=NO_KEEPALIVE)
        try:
            base = data["body"]["weblink_get"][0]["url"]
        except (KeyError, IndexError, TypeError):
            raise SourceError("cloud.mail.ru didn't provide a download server") from None
        return build_download_url(base, weblink)

    def _remote(self, http: aiohttp.ClientSession, item: dict, folder: str) -> RemoteFile:
        weblink = item["weblink"]

        async def get_url() -> str:
            return await self._download_url(http, weblink)

        return RemoteFile(
            name=item.get("name") or weblink.rsplit("/", 1)[-1],
            size=item.get("size"),
            folder=folder,
            headers=dict(NO_KEEPALIVE),
            get_url=get_url,
            url_retries=6,
            status_messages=STATUS_MESSAGES,
            html_error="cloud.mail.ru returned a web page instead of the file",
        )

    async def resolve(self, url: str, job: Job) -> Resolved:
        weblink = parse_weblink(url)
        if not weblink:
            raise SourceError("this doesn't look like a cloud.mail.ru public link")
        http = job.http
        info, items = await self._list(http, weblink)

        if not items and info.get("kind") == "file" and info.get("weblink"):
            return Resolved(files=[self._remote(http, info, "")])

        files: list[RemoteFile] = []
        limit = job.settings.max_files_per_job

        async def walk(entries: list[dict], folder: str, depth: int) -> None:
            for entry in sorted(entries, key=lambda e: natural_key(e.get("name") or "")):
                if len(files) >= limit:
                    return
                job.raise_if_cancelled()
                if not entry.get("weblink"):
                    continue
                if _is_folder(entry):
                    if depth >= MAX_DEPTH:
                        continue
                    _, children = await self._list(http, entry["weblink"])
                    await walk(children, join_folder(folder, entry.get("name") or ""), depth + 1)
                elif entry.get("virus_scan") == "fail":
                    job.skip(entry.get("name") or "file", "cloud.mail.ru flagged it as infected")
                else:
                    files.append(self._remote(http, entry, folder))

        await walk(items, "", 0)
        title = info.get("name") if info.get("kind") == "folder" else None
        return Resolved(files=files, title=title)
