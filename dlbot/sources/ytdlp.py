"""yt-dlp: YouTube, TikTok, X/Twitter, Reddit, Instagram, Vimeo and thousands of
other video sites (https://github.com/yt-dlp/yt-dlp). Also tried last on
unknown web pages, where its generic extractor looks for embedded videos.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING, AsyncIterator, Optional

from ..errors import NotHandled, SourceError
from ..media import ffmpeg_tools
from ..models import LocalFile
from ..utils import ensure_extension
from .base import Source
from .external import ToolOutput, clean_line, friendly_error, stop_process, tool_env

if TYPE_CHECKING:
    from ..jobs import Job

log = logging.getLogger(__name__)

_FILE = "[dlbot-file] "
_ITEM = "[dlbot-item] "
_PROGRESS = "[dlbot-progress] "


def _number(text: str) -> Optional[int]:
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def find_extractor_name(url: str) -> Optional[str]:
    """Name of the first specific (non-generic) yt-dlp extractor for ``url``."""
    try:
        from yt_dlp.extractor import gen_extractor_classes
    except ImportError:
        return None
    for extractor in gen_extractor_classes():
        try:
            if extractor.ie_key() == "Generic":
                continue
            if extractor.suitable(url):
                return extractor.IE_NAME if isinstance(getattr(extractor, "IE_NAME", None), str) \
                    else extractor.ie_key()
        except Exception:  # noqa: BLE001
            continue
    return None


class YtDlpSource(Source):
    name = "yt-dlp"

    @staticmethod
    def supports(url: str) -> bool:
        return find_extractor_name(url) is not None

    def handles(self, url: str) -> bool:
        return self.supports(url)

    def display_name(self, url: str) -> str:
        name = find_extractor_name(url)
        if not name:
            return "Video"
        return name.split(":")[0].replace("_", " ").title() if name.islower() else name.split(":")[0]

    def _command(self, job: Job, url: str, out_dir: Path, start: int, end: int) -> list[str]:
        settings = job.settings
        command = [
            sys.executable, "-m", "yt_dlp",
            "--ignore-config", "--newline", "--progress", "--no-simulate",
            "--progress-template",
            "download:" + _PROGRESS + "%(progress.downloaded_bytes)s %(progress.total_bytes)s "
                                      "%(progress.total_bytes_estimate)s",
            "--print", "before_dl:" + _ITEM + "%(playlist_index)s %(n_entries)s %(title).120s",
            "--print", "after_move:" + _FILE + "%(filepath)s",
            "--paths", str(out_dir),
            "--output", "%(title).80B [%(id)s].%(ext)s",
            "--format-sort", f"res:{settings.ytdlp_max_height},vcodec:h264,acodec:aac,ext:mp4:m4a",
            "--merge-output-format", "mp4",
            "--playlist-items", f"{start}:{end}",
            "--max-filesize", str(settings.max_file_size),
            "--retries", "10", "--fragment-retries", "20",
            "--socket-timeout", str(settings.http_timeout),
            "--concurrent-fragments", "4",
            "--no-mtime", "--windows-filenames", "--no-overwrites",
        ]
        ffmpeg_exe = ffmpeg_tools(settings)[0]
        if ffmpeg_exe:
            command += ["--ffmpeg-location", ffmpeg_exe]
        if settings.ytdlp_cookies:
            command += ["--cookies", settings.ytdlp_cookies]
        return command + ["--", url]

    async def fetch(self, url: str, job: Job) -> AsyncIterator[LocalFile]:
        out_dir = job.subdir("yt-dlp")
        start = 1
        yielded = 0
        while True:
            remaining = job.settings.max_files_per_job - job.files_seen
            if remaining <= 0:
                return
            end = start + min(job.settings.tool_chunk_size, remaining) - 1
            job.progress.set_stage("⬇️ Downloading…")
            output = ToolOutput()
            state = {"entries": None}
            async for path in self._run(job, url, out_dir, start, end, output, state):
                yielded += 1
                yield LocalFile(path=path, name=path.name)
            if output.files == 0 and yielded == 0:
                message = output.error_message()
                if message and "unsupported url" in message.lower():
                    raise NotHandled(message)
                raise SourceError(friendly_error(message) if message
                                  else "yt-dlp couldn't find anything to download")
            entries = state["entries"]
            if not entries or end >= entries:
                return
            start = end + 1

    async def _run(self, job: Job, url: str, out_dir: Path, start: int, end: int,
                   output: ToolOutput, state: dict) -> AsyncIterator[Path]:
        command = self._command(job, url, out_dir, start, end)
        log.debug("Job %s: running %s", job.id, " ".join(command[:-1]))
        try:
            proc = await asyncio.create_subprocess_exec(
                *command, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT, env=tool_env(), limit=1 << 20)
        except OSError as exc:
            raise SourceError(f"could not start yt-dlp ({exc})") from exc
        try:
            assert proc.stdout is not None
            async for raw in proc.stdout:
                line = clean_line(raw)
                if line.startswith(_PROGRESS):
                    values = line[len(_PROGRESS):].split()
                    done = _number(values[0]) if values else None
                    total = _number(values[1]) if len(values) > 1 else None
                    estimate = _number(values[2]) if len(values) > 2 else None
                    if done is not None:
                        job.progress.set_file_progress(done, total or estimate)
                elif line.startswith(_ITEM):
                    parts = line[len(_ITEM):].split(" ", 2)
                    index = _number(parts[0]) if parts else None
                    entries = _number(parts[1]) if len(parts) > 1 else None
                    title = parts[2] if len(parts) > 2 else None
                    if entries:
                        state["entries"] = entries
                        job.progress.total_files = entries
                    job.progress.start_file(title, index=index or 1)
                    job.progress.set_stage("⬇️ Downloading…")
                elif line.startswith(_FILE):
                    path = Path(line[len(_FILE):].strip())
                    if path.is_file():
                        output.files += 1
                        yield ensure_extension(path)
                else:
                    output.add(line)
                    if line.startswith("[Merger]") or line.startswith("[VideoConvertor]"):
                        job.progress.set_stage("🎞️ Merging video and audio…")
            await proc.wait()
        finally:
            await stop_process(proc)
            job.progress.clear_file()
        log.debug("Job %s: yt-dlp exited with %s (%d files)", job.id, proc.returncode, output.files)


def ytdlp_version() -> Optional[str]:
    try:
        from yt_dlp import version
    except ImportError:
        return None
    return getattr(version, "__version__", None)
