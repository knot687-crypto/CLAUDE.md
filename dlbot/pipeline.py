"""Runs one job: link -> downloaded files -> prepared files -> Discord.

A producer task downloads and prepares files while a consumer task uploads the
previous ones. A semaphore limits how many prepared files may wait on disk.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
from pathlib import Path
from typing import TYPE_CHECKING, AsyncIterator

from . import media
from .archives import is_zip, iter_zip
from .errors import FatalSourceError, NotHandled, SourceError
from .models import LocalFile
from .sources import candidates
from .uploader import DONE, Uploader
from .utils import human_size, join_folder

if TYPE_CHECKING:
    from .jobs import Job
    from .sources import Source

log = logging.getLogger(__name__)

PREFETCH = 2  # prepared files allowed to wait for upload


def make_workdir(base: Path, job_id: int) -> Path:
    path = base / f"job-{job_id}-{secrets.token_hex(3)}"
    path.mkdir(parents=True, exist_ok=False)
    return path


async def run_pipeline(job: Job) -> None:
    job.workdir = await asyncio.to_thread(make_workdir, job.settings.download_dir, job.id)
    uploader = Uploader(job)
    await uploader.setup_target()

    job.progress.set_stage("🔎 Looking at the link…")
    sources = await candidates(job.url, job.settings)

    queue: asyncio.Queue = asyncio.Queue()
    slots = asyncio.Semaphore(PREFETCH)

    async def produce() -> None:
        try:
            await _produce(job, sources, uploader, queue, slots)
        finally:
            queue.put_nowait(DONE)

    producer = asyncio.create_task(produce(), name=f"dlbot-job-{job.id}-download")
    consumer = asyncio.create_task(uploader.consume(queue, slots), name=f"dlbot-job-{job.id}-upload")
    try:
        await asyncio.wait({producer, consumer}, return_when=asyncio.FIRST_EXCEPTION)
        if consumer.done() and not consumer.cancelled() and consumer.exception():
            producer.cancel()
            raise consumer.exception()  # type: ignore[misc]
        await consumer  # let it post everything that was already prepared
        if producer.cancelled():
            raise asyncio.CancelledError()
        exc = producer.exception()
        if exc is not None:
            raise exc
    finally:
        for task in (producer, consumer):
            if not task.done():
                task.cancel()
        await asyncio.gather(producer, consumer, return_exceptions=True)


async def _expand(item: LocalFile, job: Job) -> AsyncIterator[LocalFile]:
    """Yield the file itself, or the files inside it if it's a ZIP to extract."""
    if job.settings.extract_archives and await asyncio.to_thread(is_zip, item.path):
        folder = join_folder(item.folder, Path(item.name).stem)
        try:
            async with contextlib.aclosing(iter_zip(item.path, job, folder=folder)) as inner:
                async for extracted in inner:
                    yield extracted
        finally:
            item.path.unlink(missing_ok=True)
    else:
        yield item


async def _produce(job: Job, sources: list[Source], uploader: Uploader,
                   queue: asyncio.Queue, slots: asyncio.Semaphore) -> None:
    settings = job.settings
    errors: list[str] = []
    for source in sources:
        job.progress.source = source.display_name(job.url)
        job.progress.dirty = True
        before = (job.files_seen, job.progress.skipped, job.progress.failed)
        try:
            async with contextlib.aclosing(source.fetch(job.url, job)) as files:
                async for downloaded in files:
                    async with contextlib.aclosing(_expand(downloaded, job)) as expanded:
                        async for item in expanded:
                            if job.files_seen >= settings.max_files_per_job:
                                item.path.unlink(missing_ok=True)
                                job.progress.note(f"Stopped after {settings.max_files_per_job} files "
                                                  f"(MAX_FILES_PER_JOB).")
                                return
                            size = item.size
                            if job.bytes_seen + size > settings.max_job_size:
                                item.path.unlink(missing_ok=True)
                                job.progress.note(f"Stopped after {human_size(job.bytes_seen)} "
                                                  f"(MAX_JOB_SIZE_MB).")
                                return
                            job.files_seen += 1
                            job.bytes_seen += size
                            prepared = await media.prepare(item, uploader.limit, job)
                            job.progress.clear_file()
                            if prepared is not None:
                                await slots.acquire()
                                queue.put_nowait(prepared)
                            job.progress.set_stage("⬇️ Downloading…")
            handled = (job.files_seen, job.progress.skipped, job.progress.failed) != before
            if handled:
                return
            errors.append(f"{source.name} found nothing to download")
        except NotHandled as exc:
            if str(exc):
                errors.append(str(exc))
        except FatalSourceError:
            raise
        except SourceError as exc:
            if (job.files_seen, job.progress.skipped, job.progress.failed) != before:
                raise  # it partly worked; don't start over with another tool
            log.info("Job %s: %s failed: %s", job.id, source.name, exc)
            errors.append(str(exc))
    if errors:
        raise SourceError(errors[0])
    raise SourceError("this link isn't supported (it's a web page without any downloadable files)")
