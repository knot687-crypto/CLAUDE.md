"""HTTP helpers: the shared session, JSON/text fetching and streaming downloads."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import aiohttp

from .errors import FatalSourceError, SkipFile, SourceError
from .models import LocalFile, RemoteFile
from .utils import (
    ensure_extension,
    filename_from_content_disposition,
    filename_from_url,
    guess_extension,
    human_size,
    sanitize_filename,
    unique_path,
    url_host,
)

if TYPE_CHECKING:
    from .config import Settings
    from .jobs import Job

log = logging.getLogger(__name__)

CHUNK_SIZE = 1 << 20
MAX_NETWORK_RETRIES = 4
DISK_HEADROOM = 256 * 1024 * 1024
REFRESHABLE_STATUSES = frozenset({401, 403, 404, 410})

STATUS_MESSAGES = {
    400: "the server rejected the request (HTTP 400)",
    401: "the file needs a login (HTTP 401)",
    403: "access denied (HTTP 403) - the link may be private or expired",
    404: "file not found (HTTP 404) - it may have been deleted",
    410: "the file is gone (HTTP 410)",
    429: "the site is rate-limiting downloads (HTTP 429) - try again later",
    451: "the file is unavailable for legal reasons (HTTP 451)",
    509: "the site's bandwidth limit was exceeded (HTTP 509) - try again later",
}

GENERIC_HTML_ERROR = (
    "the site returned a web page instead of the file - the link may be private, "
    "expired, password-protected or need a login"
)


class _TransientHTTPError(Exception):
    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.status = status


def create_session(settings: Settings) -> aiohttp.ClientSession:
    timeout = aiohttp.ClientTimeout(
        total=None, connect=30, sock_connect=30, sock_read=settings.http_timeout
    )
    return aiohttp.ClientSession(
        timeout=timeout,
        headers={"User-Agent": settings.user_agent},
        trust_env=True,  # honour HTTP(S)_PROXY and SSL_CERT_FILE
        connector=aiohttp.TCPConnector(limit=32, ttl_dns_cache=300),
    )


def describe_error(exc: BaseException) -> str:
    if isinstance(exc, asyncio.TimeoutError):
        return "the connection timed out"
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


async def fetch_text(
    http: aiohttp.ClientSession,
    url: str,
    *,
    method: str = "GET",
    params: Optional[dict] = None,
    headers: Optional[dict] = None,
    data: Any = None,
    retries: int = 3,
) -> tuple[int, str]:
    """Fetch ``url`` and return ``(status, body)``; retries network errors and 5xx/429."""
    delay = 1.5
    for attempt in range(retries + 1):
        try:
            async with http.request(method, url, params=params, headers=headers, data=data) as resp:
                body = await resp.text(errors="replace")
                if resp.status >= 500 or resp.status == 429:
                    raise _TransientHTTPError(resp.status)
                return resp.status, body
        except (aiohttp.ClientError, asyncio.TimeoutError, _TransientHTTPError) as exc:
            if attempt >= retries:
                raise SourceError(
                    f"could not reach {url_host(url) or 'the site'} ({describe_error(exc)})"
                ) from exc
            await asyncio.sleep(delay)
            delay = min(delay * 2, 20)
    raise AssertionError("unreachable")


async def fetch_json(http: aiohttp.ClientSession, url: str, **kwargs) -> Any:
    status, body = await fetch_text(http, url, **kwargs)
    try:
        return json.loads(body)
    except ValueError:
        raise SourceError(
            f"unexpected answer from {url_host(url) or 'the site'} (HTTP {status})"
        ) from None


_MEANINGLESS_NAMES = {"unspecified", "file", "download", "noname", "untitled"}


def _name_from_response(rf: RemoteFile, request_url: str, resp: aiohttp.ClientResponse) -> str:
    """Best file name: Content-Disposition, then a URL name with an extension, then the fallback."""
    from_header = filename_from_content_disposition(resp.headers.get("Content-Disposition"))
    if from_header and from_header.lower() not in _MEANINGLESS_NAMES:
        return from_header
    final_url = str(resp.url)
    for candidate in (filename_from_url(request_url), filename_from_url(final_url)):
        if candidate and Path(candidate).suffix and Path(candidate).stem.lower() not in _MEANINGLESS_NAMES:
            return candidate
    return rf.fallback_name or filename_from_url(final_url) or "download"


def check_disk_space(directory: Path, needed: int) -> None:
    try:
        free = shutil.disk_usage(directory).free
    except OSError:
        return
    if needed > 0 and free - needed < DISK_HEADROOM:
        raise FatalSourceError(
            f"not enough free disk space on the bot's server (need {human_size(needed)}, "
            f"{human_size(free)} free)"
        )


async def download(job: Job, rf: RemoteFile, dest_dir: Optional[Path] = None) -> LocalFile:
    """Stream ``rf`` to disk with resume, retries and progress reporting."""
    settings = job.settings
    dest_dir = dest_dir or job.subdir("files")
    url: Optional[str] = rf.url
    path: Optional[Path] = None
    received = 0
    total: Optional[int] = rf.size
    refreshes = 0
    network_failures = 0
    display = rf.name or rf.fallback_name or "file"
    job.progress.start_file(display, total)

    try:
        while True:
            job.raise_if_cancelled()
            if url is None:
                if rf.get_url is None:
                    raise SourceError("the site did not provide a download address")
                url = await rf.get_url()
            headers = {"Accept-Encoding": "identity", **rf.headers}
            if received and path is not None:
                headers["Range"] = f"bytes={received}-"
            try:
                async with job.http.get(url, headers=headers, allow_redirects=True) as resp:
                    status = resp.status
                    if (status in REFRESHABLE_STATUSES and rf.get_url is not None
                            and refreshes < rf.url_retries):
                        refreshes += 1
                        log.debug("Job %s: HTTP %s, refreshing download URL (%d)", job.id, status, refreshes)
                        url = None
                        await asyncio.sleep(min(2 * refreshes, 6))
                        continue
                    if status == 416 and received and total and received >= total:
                        break  # already complete
                    if status >= 400:
                        message = (rf.status_messages.get(status) or STATUS_MESSAGES.get(status)
                                   or f"the server answered HTTP {status}")
                        if status in rf.fatal_statuses:
                            raise FatalSourceError(message)
                        raise SourceError(message)

                    content_type = resp.headers.get("Content-Type", "").lower()
                    if (content_type.startswith(("text/html", "application/xhtml"))
                            and not rf.allow_html):
                        raise SourceError(rf.html_error or GENERIC_HTML_ERROR)

                    if path is None:
                        name = rf.name or _name_from_response(rf, url, resp)
                        if not Path(name).suffix:
                            ext = guess_extension(content_type)
                            if ext:
                                name += ext
                        path = unique_path(dest_dir, sanitize_filename(name))
                        display = path.name
                        job.progress.start_file(display, total)

                    resumed = received > 0 and status == 206
                    if received and not resumed:
                        received = 0  # the server ignored our Range header: start over
                        job.progress.start_file(display, total)
                    length = resp.content_length
                    if length is not None and (total is None or not rf.size):
                        total = received + length if resumed else length
                    if total and total > settings.max_file_size:
                        raise SkipFile(
                            f"it is {human_size(total)}, more than the "
                            f"{human_size(settings.max_file_size)} limit (MAX_FILE_SIZE_MB)")
                    check_disk_space(dest_dir, (total or 0) - received)
                    job.progress.file_total = total

                    decryptor = rf.decryptor(received) if rf.decryptor else None
                    with open(path, "ab" if received else "wb") as fh:
                        async for chunk in resp.content.iter_chunked(CHUNK_SIZE):
                            job.raise_if_cancelled()
                            if decryptor is not None:
                                chunk = decryptor.decrypt(chunk)
                            fh.write(chunk)
                            received += len(chunk)
                            job.progress.advance(len(chunk))
                            if received > settings.max_file_size:
                                raise SkipFile(
                                    f"it is bigger than the {human_size(settings.max_file_size)} "
                                    f"limit (MAX_FILE_SIZE_MB)")
                    if total is not None and received < total:
                        raise aiohttp.ClientPayloadError(
                            f"connection closed early ({human_size(received)} of {human_size(total)})")
                    break
            except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError) as exc:
                network_failures += 1
                if network_failures > MAX_NETWORK_RETRIES:
                    raise SourceError(f"download kept failing ({describe_error(exc)})") from exc
                log.info("Job %s: network problem (%s), retrying", job.id, describe_error(exc))
                await asyncio.sleep(min(2 ** network_failures, 30))
                if rf.get_url is not None and network_failures >= 2:
                    url = None  # the URL may have expired
    except BaseException:
        if path is not None:
            path.unlink(missing_ok=True)
        raise

    if path is None:  # pragma: no cover - defensive
        raise SourceError("nothing was downloaded")
    path = ensure_extension(path)
    return LocalFile(path=path, name=path.name, folder=rf.folder)
