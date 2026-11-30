"""Direct links to files (anything that isn't a web page)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, AsyncIterator

import aiohttp

from ..errors import NotHandled
from ..http import STATUS_MESSAGES, describe_error, download
from ..models import LocalFile, RemoteFile
from .base import Source

if TYPE_CHECKING:
    from ..jobs import Job


class DirectSource(Source):
    name = "Direct link"

    def handles(self, url: str) -> bool:
        return url.lower().startswith(("http://", "https://"))

    async def fetch(self, url: str, job: Job) -> AsyncIterator[LocalFile]:
        job.progress.set_stage("🔎 Checking the link…")
        try:
            async with job.http.get(url, headers={"Accept-Encoding": "identity"},
                                    allow_redirects=True) as resp:
                content_type = resp.headers.get("Content-Type", "").lower()
                if resp.status >= 400:
                    raise NotHandled(STATUS_MESSAGES.get(resp.status, f"the link answered HTTP {resp.status}"))
                if content_type.startswith(("text/html", "application/xhtml")):
                    raise NotHandled("")
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise NotHandled(f"could not open the link ({describe_error(exc)})") from exc

        job.progress.total_files = 1
        job.progress.file_index = 1
        job.progress.set_stage("⬇️ Downloading…")
        yield await download(job, RemoteFile(name=None, url=url, fallback_name="download"))
