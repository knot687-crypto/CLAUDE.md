"""Helpers for running gallery-dl and yt-dlp as subprocesses."""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..jobs import Job

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def tool_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1",
                "NO_COLOR": "1"})
    return env


def clean_line(raw: bytes) -> str:
    return _ANSI.sub("", raw.decode("utf-8", "replace")).strip()


async def stop_process(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        proc.terminate()
    try:
        await asyncio.wait_for(proc.wait(), 5)
    except asyncio.TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()


async def watch_partial_files(directory: Path, job: Job, suffixes=(".part",)) -> None:
    """Show the size of the file currently being written by an external tool."""
    current: Optional[str] = None
    while True:
        await asyncio.sleep(1.5)
        try:
            partial = [p for p in directory.iterdir() if p.suffix in suffixes and p.is_file()]
        except OSError:
            continue
        if not partial:
            continue
        newest = max(partial, key=lambda p: p.stat().st_mtime)
        name = newest.name[: -len(newest.suffix)]
        if name != current:
            current = name
            job.progress.start_file(name)
        with contextlib.suppress(OSError):
            job.progress.set_file_progress(newest.stat().st_size, None)


def _strip_prefixes(message: str) -> str:
    message = re.sub(r"^\[[^\]]*\]\[(?:error|warning)\]\s*", "", message, flags=re.IGNORECASE)
    message = re.sub(r"^(?:ERROR|WARNING):\s*", "", message)
    message = re.sub(r"^\[[\w:.-]+\]\s*[\w-]*:\s*", "", message)  # yt-dlp "[site] id: "
    message = re.sub(r"\s*\(\d+/\d+\)\s*$", "", message)  # gallery-dl's "(attempt/total)"
    return message.strip()


_DROPPED = ("incompleteread", "connection broken", "connection reset", "connectionreseterror",
            "remotedisconnected", "connection aborted", "chunkedencodingerror", "eof occurred",
            "connection was forcibly closed", "file size mismatch")


def friendly_error(message: Optional[str]) -> str:
    """Turn a downloader's technical message into something readable."""
    if not message:
        return "unknown error"
    lowered = message.lower()
    if any(marker in lowered for marker in _DROPPED):
        return ("the file server kept dropping the connection - it's probably overloaded, "
                "try again later")
    if "timed out" in lowered or "timeout" in lowered:
        return "the file server stopped responding - try again later"
    if "maint" in lowered:
        return "the site's file server is under maintenance - try again later"
    if "404" in lowered or "not found" in lowered:
        return "the file wasn't found (it may have been deleted)"
    if "403" in lowered or "forbidden" in lowered:
        return "the site refused access to the file"
    if "429" in lowered or "too many requests" in lowered:
        return "the site is rate-limiting downloads - try again later"
    return _strip_prefixes(message)[:300] or "unknown error"


class ToolOutput:
    """Collects interesting lines from a tool's stderr/stdout."""

    def __init__(self) -> None:
        self.tail: deque[str] = deque(maxlen=40)
        self.errors: list[str] = []
        self.warning_lines: list[str] = []
        self.failed_files: list[tuple[str, str]] = []  # (file name, reason)
        self.files = 0
        self.items_reported = 0
        self._last_reason = ""

    @property
    def warnings(self) -> int:
        return len(self.warning_lines)

    def add(self, line: str) -> None:
        if not line:
            return
        self.tail.append(line)
        lowered = line.lower()
        failed = re.search(r"failed to download (.+)$", line, re.IGNORECASE)
        if failed:  # gallery-dl gives up on one file; the reason came just before
            self.failed_files.append((failed.group(1).strip(), self._last_reason or line))
        if "][error]" in lowered or lowered.startswith("error:") or lowered.startswith("traceback"):
            self.errors.append(line)
            if not failed:
                self._last_reason = line
        elif ("][warning]" in lowered or lowered.startswith("warning:")
              or "larger than max-filesize" in lowered):
            self.warning_lines.append(line)
            self._last_reason = line

    def error_message(self) -> Optional[str]:
        def specific(lines: list[str]) -> list[str]:
            # gallery-dl follows the real reason (often a warning such as
            # "'404 Not Found' for <url>") with a generic "Failed to download X" error.
            return [line for line in lines if "failed to download" not in line.lower()]

        candidates = specific(self.errors) or specific(self.warning_lines) or self.errors or self.warning_lines
        if not candidates:
            return None
        return _strip_prefixes(candidates[-1])[:300] or None
