"""Download jobs: queueing, cancellation and the live status message."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
import shutil
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import discord

from .errors import JobCancelled, SourceError
from .progress import Progress
from .ui import CancelView, build_status_embed
from .utils import media_kind, url_host

if TYPE_CHECKING:
    from .config import Settings

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobOptions:
    media_only: bool = False
    spoiler: bool = False


class Job:
    def __init__(self, job_id: int, url: str, requester: Any, origin_channel: Any,
                 options: JobOptions, manager: JobManager):
        self.id = job_id
        self.url = url
        self.requester = requester
        self.requester_id: int = getattr(requester, "id", 0)
        self.requester_name: str = (getattr(requester, "display_name", None)
                                    or getattr(requester, "name", None) or str(requester))
        self.origin_channel = origin_channel
        self.target = origin_channel
        self.options = options
        self.manager = manager
        self.bot = manager.bot
        self.settings: Settings = manager.settings
        self.progress = Progress()
        self.state = "queued"
        self.error: Optional[str] = None
        self.status_message: Optional[Any] = None
        self.interaction: Optional[discord.Interaction] = None
        self.view: Optional[CancelView] = None
        self.task: Optional[asyncio.Task] = None
        self.workdir: Optional[Path] = None
        self.cancelled = False
        self.cancelled_by: Optional[str] = None
        self.files_seen = 0
        self.bytes_seen = 0
        self.finished_at: Optional[float] = None

    # ----------------------------------------------------------------- basics

    @property
    def http(self):
        return self.bot.session

    @property
    def host(self) -> str:
        return url_host(self.url)

    @property
    def elapsed(self) -> float:
        end = self.finished_at or time.monotonic()
        return end - self.progress.started

    @property
    def finished(self) -> bool:
        return self.state in ("done", "partial", "failed", "cancelled")

    @property
    def target_mention(self) -> Optional[str]:
        target = self.target
        if target is None or target is self.origin_channel:
            return None
        return f"#{getattr(target, 'name', 'thread')}"

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise JobCancelled()

    def wants(self, name: Optional[str]) -> bool:
        """Should a file with this name be downloaded at all?"""
        if not self.options.media_only or not name:
            return True
        kind = media_kind(name)
        if kind in ("image", "video"):
            return True
        if self.settings.extract_archives and name.lower().endswith(".zip"):
            return True
        return "." not in name  # no extension: can't tell yet, check after download

    def skip(self, name: str, reason: str, *, quiet: bool = False) -> None:
        self.progress.skipped += 1
        if not quiet:
            self.progress.note(f"Skipped `{name}`: {reason}")
        self.progress.dirty = True

    def fail(self, name: str, reason: str) -> None:
        self.progress.failed += 1
        self.progress.note(f"Failed `{name}`: {reason}")

    def subdir(self, name: str) -> Path:
        if self.workdir is None:
            raise RuntimeError("job has no work directory yet")
        path = self.workdir / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    # ---------------------------------------------------------- status message

    async def update_status(self, *, final: bool = False) -> None:
        message = self.status_message
        if message is None:
            return
        position = self.manager.queue_position(self) if self.state == "queued" else None
        embed = build_status_embed(self, position)
        kwargs: dict[str, Any] = {"embed": embed}
        if final:
            kwargs["view"] = None
        self.progress.dirty = False
        try:
            await message.edit(**kwargs)
        except discord.NotFound:
            self.status_message = None  # someone deleted it
        except discord.HTTPException as exc:
            # Fall back to the interaction webhook (works for 15 minutes) if the
            # bot can't edit through the channel.
            if self.interaction is not None and not self.interaction.is_expired():
                with contextlib.suppress(discord.HTTPException):
                    await self.interaction.edit_original_response(**kwargs)
                    return
            log.debug("Job %s: could not update status message: %s", self.id, exc)


class JobManager:
    def __init__(self, bot: Any, settings: Settings):
        self.bot = bot
        self.settings = settings
        self._slots = asyncio.Semaphore(settings.max_concurrent_jobs)
        self._ids = itertools.count(1)
        self.active: dict[int, Job] = {}
        self.recent: deque[Job] = deque(maxlen=20)

    # ------------------------------------------------------------- inspection

    def queue_position(self, job: Job) -> int:
        return 1 + sum(1 for other in self.active.values()
                       if other.state == "queued" and other.id < job.id)

    def jobs_for_user(self, user_id: int) -> list[Job]:
        return [job for job in self.active.values() if job.requester_id == user_id]

    async def can_manage(self, user: Any, job: Job, channel: Any) -> bool:
        if getattr(user, "id", None) == job.requester_id:
            return True
        with contextlib.suppress(Exception):
            if await self.bot.is_owner(user):
                return True
        permissions = None
        if channel is not None and hasattr(channel, "permissions_for") and hasattr(user, "roles"):
            with contextlib.suppress(Exception):
                permissions = channel.permissions_for(user)
        return bool(permissions and (permissions.manage_messages or permissions.administrator))

    # --------------------------------------------------------------- lifecycle

    async def submit(self, url: str, requester: Any, channel: Any, options: JobOptions, *,
                     reply_to: Optional[discord.Message] = None,
                     interaction: Optional[discord.Interaction] = None) -> Job:
        job = Job(next(self._ids), url, requester, channel, options, self)
        self.active[job.id] = job
        job.view = CancelView(job, self)
        try:
            job.status_message = await self._post_status(job, reply_to, interaction)
        except Exception:
            self.active.pop(job.id, None)
            raise
        job.task = asyncio.create_task(self._run(job), name=f"dlbot-job-{job.id}")
        log.info("Job %s queued: %s (requested by %s)", job.id, job.host, job.requester_name)
        return job

    async def _post_status(self, job: Job, reply_to: Optional[discord.Message],
                           interaction: Optional[discord.Interaction]) -> Any:
        embed = build_status_embed(job, self.queue_position(job))
        view = job.view
        if interaction is not None:
            job.interaction = interaction
            if not interaction.response.is_done():
                await interaction.response.send_message(embed=embed, view=view)
                original = await interaction.original_response()
            else:
                original = await interaction.followup.send(embed=embed, view=view, wait=True)
            channel = interaction.channel
            if channel is not None and hasattr(channel, "get_partial_message"):
                # Edit through the channel so updates keep working after the
                # 15-minute interaction token expires.
                return channel.get_partial_message(original.id)
            return original
        if reply_to is not None:
            try:
                return await reply_to.reply(embed=embed, view=view, mention_author=False)
            except discord.HTTPException:
                pass
        return await job.origin_channel.send(embed=embed, view=view)

    def cancel(self, job_id: int, *, by: Any = None) -> bool:
        job = self.active.get(job_id)
        if job is None or job.finished:
            return False
        job.cancelled = True
        job.cancelled_by = getattr(by, "display_name", None) or (str(by) if by else None)
        if job.task is not None and not job.task.done():
            job.task.cancel()
        return True

    async def _status_loop(self, job: Job) -> None:
        while True:
            await asyncio.sleep(self.settings.progress_interval)
            if job.progress.dirty:
                await job.update_status()

    def _queue_changed(self) -> None:
        for other in self.active.values():
            if other.state == "queued":
                other.progress.dirty = True

    async def _run(self, job: Job) -> None:
        from .pipeline import run_pipeline  # local import: pipeline imports this module

        updater = asyncio.create_task(self._status_loop(job))
        try:
            async with self._slots:
                job.raise_if_cancelled()
                job.state = "running"
                job.progress.set_stage("Starting…")
                self._queue_changed()
                log.info("Job %s started", job.id)
                await run_pipeline(job)
            job.state = self._final_state(job, error=False)
        except (asyncio.CancelledError, JobCancelled):
            job.state = "cancelled"
            task = asyncio.current_task()
            if task is not None and hasattr(task, "uncancel"):
                task.uncancel()
        except SourceError as exc:
            job.error = _sentence(str(exc))
            job.state = self._final_state(job, error=True)
        except discord.Forbidden:
            job.error = "I'm missing permissions in that channel (Send Messages / Attach Files)."
            job.state = self._final_state(job, error=True)
        except Exception as exc:  # noqa: BLE001 - report anything unexpected to the user
            log.exception("Job %s crashed", job.id)
            job.error = f"Unexpected error: {type(exc).__name__}: {exc}"
            job.state = self._final_state(job, error=True)
        finally:
            job.finished_at = time.monotonic()
            updater.cancel()
            with contextlib.suppress(BaseException):
                await updater
            if job.workdir is not None:
                await asyncio.to_thread(shutil.rmtree, job.workdir, True)
            self.active.pop(job.id, None)
            self.recent.append(job)
            self._queue_changed()
            if job.view is not None:
                job.view.stop()
            with contextlib.suppress(Exception):
                await job.update_status(final=True)
            log.info("Job %s finished: %s (%d posted, %d skipped, %d failed)%s", job.id, job.state,
                     job.progress.sent, job.progress.skipped, job.progress.failed,
                     f" - {job.error}" if job.error else "")

    @staticmethod
    def _final_state(job: Job, *, error: bool) -> str:
        posted = job.progress.sent + job.progress.links
        if error:
            return "partial" if posted else "failed"
        if job.progress.failed or (not posted and job.progress.skipped):
            return "partial"
        return "done" if posted or not job.progress.skipped else "partial"

    async def shutdown(self) -> None:
        jobs = list(self.active.values())
        for job in jobs:
            job.cancelled = True
            job.cancelled_by = "bot shutdown"
            if job.task is not None:
                job.task.cancel()
        tasks = [job.task for job in jobs if job.task is not None]
        if tasks:
            await asyncio.wait(tasks, timeout=15)


def _sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return "Something went wrong."
    text = text[0].upper() + text[1:]
    return text if text.endswith((".", "!", "?")) else text + "."
