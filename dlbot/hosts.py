"""Optional upload of files that are too big for Discord to a public file host.

Disabled by default (OVERSIZE_FALLBACK=none). Anyone who has the returned link
can download the file, so only enable this if that's acceptable for your files.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

import aiohttp

from .config import MB
from .errors import SourceError
from .http import describe_error
from .utils import human_size

if TYPE_CHECKING:
    from .config import Settings
    from .jobs import Job

HOSTS = {
    # name: (upload URL, max size, label)
    "litterbox": ("https://litterbox.catbox.moe/resources/internals/api.php", 1000 * MB,
                  "Litterbox (temporary)"),
    "catbox": ("https://catbox.moe/user/api.php", 200 * MB, "Catbox"),
}


def label(settings: Settings) -> str:
    entry = HOSTS.get(settings.oversize_fallback)
    return entry[2] if entry else "a file host"


async def upload(job: Job, path: Path) -> str:
    settings = job.settings
    entry = HOSTS.get(settings.oversize_fallback)
    if entry is None:
        raise SourceError("no file host configured")
    url, max_size, _ = entry
    size = path.stat().st_size
    if size > max_size:
        raise SourceError(f"the file is {human_size(size)}, the host accepts up to {human_size(max_size)}")

    for attempt in range(3):
        with open(path, "rb") as fh:
            form = aiohttp.FormData()
            form.add_field("reqtype", "fileupload")
            if settings.oversize_fallback == "litterbox":
                form.add_field("time", settings.litterbox_expiry)
            elif settings.catbox_userhash:
                form.add_field("userhash", settings.catbox_userhash)
            form.add_field("fileToUpload", fh, filename=path.name,
                           content_type="application/octet-stream")
            try:
                async with job.http.post(url, data=form,
                                         timeout=aiohttp.ClientTimeout(total=None, sock_read=600)) as resp:
                    text = (await resp.text()).strip()
                    if resp.status == 200 and text.startswith("https://"):
                        return text
                    error = f"HTTP {resp.status}: {text[:120]}"
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                error = describe_error(exc)
        if attempt < 2:
            await asyncio.sleep(3 * (attempt + 1))
    raise SourceError(error)
