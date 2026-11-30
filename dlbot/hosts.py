"""Upload files that are too big for Discord to a public file host and post the link.

Discord shows a direct link to a video as a playable video and a direct link to an
image as a picture, so the file still shows up for everyone in the channel. Off by
default (OVERSIZE_FALLBACK=none): anyone who has a link can download the file.

* ``catbox``    - catbox.moe, permanent, up to 200 MB. Bigger files (or files catbox
                  refuses) go to Litterbox instead.
* ``litterbox`` - litterbox.catbox.moe, temporary (1h-72h), up to 1 GB.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import aiohttp

from .config import MB
from .errors import SourceError
from .http import describe_error
from .utils import human_size

if TYPE_CHECKING:
    from .config import Settings
    from .jobs import Job

CATBOX_URL = "https://catbox.moe/user/api.php"
LITTERBOX_URL = "https://litterbox.catbox.moe/resources/internals/api.php"
CATBOX_MAX = 200 * MB
LITTERBOX_MAX = 1000 * MB


@dataclass(frozen=True)
class Host:
    key: str
    label: str
    url: str
    max_size: int
    expires: Optional[str]  # None = permanent


@dataclass(frozen=True)
class Uploaded:
    url: str
    host: str
    expires: Optional[str]


def catbox(settings: Settings) -> Host:
    return Host("catbox", "catbox.moe", CATBOX_URL, CATBOX_MAX, None)


def litterbox(settings: Settings) -> Host:
    return Host("litterbox", "Litterbox", LITTERBOX_URL, LITTERBOX_MAX, settings.litterbox_expiry)


def hosts_for(settings: Settings, size: int) -> list[Host]:
    """Hosts to try for a file of ``size`` bytes, best first."""
    if settings.oversize_fallback == "catbox":
        candidates = [catbox(settings), litterbox(settings)]
    elif settings.oversize_fallback == "litterbox":
        candidates = [litterbox(settings)]
    else:
        return []
    return [host for host in candidates if size <= host.max_size]


def label(settings: Settings) -> str:
    return {"catbox": "catbox.moe", "litterbox": "Litterbox"}.get(settings.oversize_fallback,
                                                                  "a file host")


async def _post(job: Job, host: Host, path: Path) -> str:
    settings = job.settings
    error = "unknown error"
    for attempt in range(3):
        with open(path, "rb") as fh:
            form = aiohttp.FormData()
            form.add_field("reqtype", "fileupload")
            if host.key == "litterbox":
                form.add_field("time", host.expires or "72h")
            elif settings.catbox_userhash:
                form.add_field("userhash", settings.catbox_userhash)
            form.add_field("fileToUpload", fh, filename=path.name,
                           content_type="application/octet-stream")
            try:
                async with job.http.post(host.url, data=form,
                                         timeout=aiohttp.ClientTimeout(total=None, sock_read=600)) as resp:
                    text = (await resp.text()).strip()
                    if resp.status == 200 and text.startswith("https://"):
                        return text
                    error = f"HTTP {resp.status}: {text[:120]}"
                    if 400 <= resp.status < 500 and resp.status != 429:
                        break  # refused (file type, size...) - retrying won't help
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                error = describe_error(exc)
        if attempt < 2:
            await asyncio.sleep(3 * (attempt + 1))
    raise SourceError(error)


async def upload(job: Job, path: Path) -> Uploaded:
    size = path.stat().st_size
    candidates = hosts_for(job.settings, size)
    if not candidates:
        raise SourceError(f"the file is {human_size(size)}, more than the file hosts accept "
                          f"({human_size(LITTERBOX_MAX)} max)")
    errors = []
    for host in candidates:
        job.progress.set_stage(f"☁️ Uploading a large file to {host.label}…")
        try:
            return Uploaded(url=await _post(job, host, path), host=host.label, expires=host.expires)
        except SourceError as exc:
            errors.append(f"{host.label}: {exc}")
    raise SourceError("; ".join(errors))
