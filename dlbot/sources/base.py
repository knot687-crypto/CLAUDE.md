"""Base classes for link sources."""

from __future__ import annotations

from typing import TYPE_CHECKING, AsyncIterator

from ..errors import FatalSourceError, SkipFile, SourceError
from ..http import download
from ..models import LocalFile, Resolved

if TYPE_CHECKING:
    from ..jobs import Job


class Source:
    """Turns a link into downloaded files.

    Subclasses implement :meth:`handles` and :meth:`fetch`. ``fetch`` is an async
    generator that yields files one at a time as soon as each one is on disk, so
    the bot can upload while the next file downloads.
    """

    name = "source"

    def handles(self, url: str) -> bool:
        raise NotImplementedError

    def display_name(self, url: str) -> str:
        return self.name

    def fetch(self, url: str, job: Job) -> AsyncIterator[LocalFile]:
        raise NotImplementedError


class HttpSource(Source):
    """A source that resolves a link to a list of :class:`RemoteFile` objects
    which are then downloaded over HTTP."""

    async def resolve(self, url: str, job: Job) -> Resolved:
        raise NotImplementedError

    async def fetch(self, url: str, job: Job) -> AsyncIterator[LocalFile]:
        job.progress.set_stage("🔎 Reading the link…")
        resolved = await self.resolve(url, job)
        files = resolved.files
        if resolved.title:
            job.progress.title = resolved.title
        if not files:
            raise SourceError("there are no files behind this link (empty folder?)")
        job.progress.total_files = len(files)
        single = len(files) == 1

        for index, remote in enumerate(files, 1):
            job.raise_if_cancelled()
            label = remote.name or remote.fallback_name or "file"
            if not job.wants(remote.name):
                job.skip(label, "not an image or video", quiet=True)
                continue
            if remote.size and remote.size > job.settings.max_file_size:
                job.skip(label, "larger than MAX_FILE_SIZE_MB")
                continue
            job.progress.file_index = index
            job.progress.set_stage("⬇️ Downloading…")
            try:
                local = await download(job, remote)
            except SkipFile as exc:
                job.skip(label, str(exc))
                continue
            except FatalSourceError:
                raise
            except SourceError as exc:
                if single:
                    raise
                job.fail(label, str(exc))
                continue
            yield local
