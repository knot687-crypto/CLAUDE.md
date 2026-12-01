"""gallery-dl: Bunkr, Gofile, Pixeldrain, Cyberdrop, Imgur, Reddit, X/Twitter and
hundreds of other image/file hosts (https://github.com/mikf/gallery-dl).

gallery-dl is updated often when sites change, which is why Bunkr is handled
through it. It runs as a subprocess in chunks of a few files at a time.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING, AsyncIterator, Optional

from ..config import MB
from ..errors import NotHandled, SourceError
from ..models import LocalFile
from ..utils import ensure_extension
from .base import Source
from .external import (
    ToolOutput,
    clean_line,
    friendly_error,
    stop_process,
    tool_env,
    watch_partial_files,
)

if TYPE_CHECKING:
    from ..jobs import Job

log = logging.getLogger(__name__)

NICE_NAMES = {
    "bunkr": "Bunkr", "gofile": "Gofile", "pixeldrain": "Pixeldrain", "cyberdrop": "Cyberdrop",
    "imgur": "Imgur", "reddit": "Reddit", "twitter": "X / Twitter", "instagram": "Instagram",
    "erome": "Erome", "catbox": "Catbox", "imgbox": "imgbox", "redgifs": "RedGIFs",
    "tumblr": "Tumblr", "pixiv": "pixiv", "deviantart": "DeviantArt", "kemono": "Kemono",
    "coomer": "Coomer", "saint": "Saint", "wikimedia": "Wikimedia",
}
_IGNORED_CATEGORIES = {"directlink", "generic", "noop", "test"}


def find_extractor(url: str):
    try:
        from gallery_dl import extractor
    except ImportError:
        return None
    try:
        return extractor.find(url)
    except Exception:  # noqa: BLE001 - a broken extractor must not break routing
        log.debug("gallery-dl failed to inspect %s", url, exc_info=True)
        return None


class GalleryDLSource(Source):
    name = "gallery-dl"

    @staticmethod
    def supports(url: str) -> bool:
        found = find_extractor(url)
        return found is not None and getattr(found, "category", "") not in _IGNORED_CATEGORIES

    def handles(self, url: str) -> bool:
        return self.supports(url)

    def display_name(self, url: str) -> str:
        found = find_extractor(url)
        category = getattr(found, "category", None)
        if not category:
            return self.name
        return NICE_NAMES.get(category, category.replace("_", " ").title())

    def _command(self, job: Job, url: str, out_dir: Path, start: int, end: int) -> list[str]:
        settings = job.settings
        command = [
            sys.executable, "-m", "gallery_dl",
            "--directory", str(out_dir),
            "--range", f"{start}-{end}",
            "--filesize-max", f"{max(1, settings.max_file_size // MB)}M",
            # Flaky file servers (Bunkr!) often drop the connection mid-file. Each retry
            # resumes where the last one stopped, so many cheap retries finish the file.
            "--retries", "10",
            "--sleep-retries", "linear=1",
            "--http-timeout", str(settings.http_timeout),
            # Remembers finished files, so re-running a range never posts them twice.
            "--download-archive", str(job.subdir("state") / "gallery-dl-archive.sqlite3"),
            "--no-mtime",
        ]
        if settings.gallery_dl_config:
            command += ["--config", settings.gallery_dl_config]
        if settings.gallery_dl_cookies:
            command += ["--cookies", settings.gallery_dl_cookies]
        return command + ["--", url]

    async def fetch(self, url: str, job: Job) -> AsyncIterator[LocalFile]:
        out_dir = job.subdir("gallery-dl")
        start = 1
        yielded = 0
        empty_runs = 0
        message: Optional[str] = None
        retry_ranges: list[tuple[int, int]] = []
        failures: list[tuple[str, str]] = []
        while True:
            remaining = job.settings.max_files_per_job - job.files_seen
            if remaining <= 0:
                break
            end = start + min(job.settings.tool_chunk_size, remaining) - 1
            job.progress.set_stage(
                "⬇️ Downloading…" if start == 1 else f"⬇️ Downloading items {start}–{end}…")
            output = ToolOutput()
            async for path in self._run(job, url, out_dir, start, end, output):
                yielded += 1
                yield LocalFile(path=path, name=path.name)
            if yielded == 0 and any("no suitable extractor" in line.lower() for line in output.tail):
                raise NotHandled("")
            message = output.error_message() or message
            had_errors = bool(output.failed_files or output.errors)
            if had_errors:
                retry_ranges.append((start, end))
                failures.extend(output.failed_files)

            if output.files == 0:
                if output.items_reported == 0 and not output.errors and not output.warnings:
                    break  # past the end of the album
                empty_runs += 1
                # Nothing works at all (site down?) or several bad groups in a row: stop.
                if had_errors and (yielded == 0 or empty_runs >= 2):
                    if yielded:
                        job.progress.note("Stopped early: the site kept failing for several "
                                          "files in a row.")
                    break
            else:
                empty_runs = 0
            if output.items_reported + len(output.errors) + output.warnings < end - start + 1:
                break  # the last group wasn't full, so the album is complete
            start = end + 1

        # Second chance for the files that failed, if the site works at all. The download
        # archive makes gallery-dl skip everything that already worked (no duplicates).
        if retry_ranges and yielded and job.files_seen < job.settings.max_files_per_job:
            job.progress.set_stage("🔁 Retrying the files that failed…")
            failures = []
            for first, last in retry_ranges:
                output = ToolOutput()
                async for path in self._run(job, url, out_dir, first, last, output):
                    yielded += 1
                    yield LocalFile(path=path, name=path.name)
                failures.extend(output.failed_files)
                message = output.error_message() or message

        for name, reason in failures:
            job.fail(name, friendly_error(reason))
        if yielded == 0:
            raise SourceError(friendly_error(message) if message
                              else "gallery-dl found nothing to download at this link")

    async def _run(self, job: Job, url: str, out_dir: Path, start: int, end: int,
                   output: ToolOutput) -> AsyncIterator[Path]:
        command = self._command(job, url, out_dir, start, end)
        log.debug("Job %s: running %s", job.id, " ".join(command[:-1]))
        try:
            proc = await asyncio.create_subprocess_exec(
                *command, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, env=tool_env(), limit=1 << 20)
        except OSError as exc:
            raise SourceError(f"could not start gallery-dl ({exc})") from exc

        async def read_stderr() -> None:
            assert proc.stderr is not None
            async for raw in proc.stderr:
                output.add(clean_line(raw))

        stderr_task = asyncio.create_task(read_stderr())
        watcher = asyncio.create_task(watch_partial_files(out_dir, job))
        try:
            assert proc.stdout is not None
            async for raw in proc.stdout:
                line = clean_line(raw)
                if not line:
                    continue
                output.items_reported += 1
                if line.startswith("# "):  # already on disk (duplicate name)
                    continue
                path = Path(line)
                if not path.is_absolute():
                    path = out_dir / path
                if path.is_file():
                    output.files += 1
                    yield ensure_extension(path)
            await proc.wait()
            await stderr_task
        finally:
            watcher.cancel()
            await stop_process(proc)
            if not stderr_task.done():
                stderr_task.cancel()
            await asyncio.gather(watcher, stderr_task, return_exceptions=True)
            job.progress.clear_file()
        log.debug("Job %s: gallery-dl exited with %s (%d files)", job.id, proc.returncode, output.files)


def gallery_dl_version() -> Optional[str]:
    try:
        from gallery_dl import version
    except ImportError:
        return None
    return getattr(version, "__version__", None)
