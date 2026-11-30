"""Sends prepared files to Discord in batches."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Union

import discord

from . import media
from .config import MB
from .errors import FatalSourceError
from .models import LinkItem, LocalFile, ReadyFile
from .utils import code_safe, human_size, sanitize_filename, truncate

if TYPE_CHECKING:
    from .jobs import Job

log = logging.getLogger(__name__)

MAX_FILES_PER_MESSAGE = 10
FLUSH_AFTER_SECONDS = 4.0
DEFAULT_LIMIT = 10 * MB
# Discord's per-server upload limits, largest first (used when a 413 tells us
# our guess was too optimistic).
KNOWN_LIMITS = (500 * MB, 100 * MB, 50 * MB, 25 * MB, 10 * MB, 8 * MB)

DONE = object()  # end-of-queue marker


def _is_too_large(exc: discord.HTTPException) -> bool:
    return exc.status == 413 or getattr(exc, "code", 0) == 40005


class Uploader:
    def __init__(self, job: Job):
        self.job = job
        self.settings = job.settings
        self.bot = job.bot
        self.target: discord.abc.Messageable = job.origin_channel

    # ----------------------------------------------------------------- target

    async def setup_target(self) -> None:
        job, settings = self.job, self.settings
        if settings.output_channel_id:
            channel = self.bot.get_channel(settings.output_channel_id)
            if channel is None:
                try:
                    channel = await self.bot.fetch_channel(settings.output_channel_id)
                except discord.HTTPException as exc:
                    raise FatalSourceError(
                        f"I can't access OUTPUT_CHANNEL_ID {settings.output_channel_id} ({exc.text or exc})"
                    ) from exc
            self.target = channel  # type: ignore[assignment]
        elif (settings.use_threads and isinstance(self.target, discord.TextChannel)
              and job.status_message is not None):
            name = truncate(f"📥 {job.progress.title or job.host or 'download'}", 100)
            try:
                self.target = await job.status_message.create_thread(
                    name=name, auto_archive_duration=1440)
            except (discord.HTTPException, AttributeError, TypeError) as exc:
                log.info("Job %s: could not create a thread (%s), posting in the channel", job.id, exc)
        job.target = self.target

    @property
    def limit(self) -> int:
        if self.settings.max_upload_size:
            return self.settings.max_upload_size
        guild = getattr(self.target, "guild", None)
        limit = getattr(guild, "filesize_limit", None) or DEFAULT_LIMIT
        learned = self.bot.learned_limits.get(guild.id if guild else 0)
        return min(limit, learned) if learned else limit

    def _lower_limit(self, failed_size: int) -> bool:
        """After a 413, remember a smaller limit for this server. False if we can't go lower."""
        guild = getattr(self.target, "guild", None)
        key = guild.id if guild else 0
        current = min(self.limit, failed_size)
        lower = next((value for value in KNOWN_LIMITS if value < current), None)
        if lower is None:
            return False
        self.bot.learned_limits[key] = lower
        log.warning("Discord rejected a %s upload; using a %s limit for this server from now on",
                    human_size(failed_size), human_size(lower))
        return True

    # -------------------------------------------------------------- consuming

    async def consume(self, queue: asyncio.Queue, slots: asyncio.Semaphore) -> None:
        """Take prepared items from ``queue`` and post them until :data:`DONE`."""
        batch: list[ReadyFile] = []
        links: list[LinkItem] = []
        while True:
            timeout = FLUSH_AFTER_SECONDS if (batch or links) else None
            try:
                item = await asyncio.wait_for(queue.get(), timeout)
            except asyncio.TimeoutError:
                await self.flush(batch)
                batch = []
                await self.flush_links(links)
                links = []
                continue
            if item is DONE:
                break
            slots.release()
            if isinstance(item, LinkItem):
                links.append(item)
                if len(links) >= 8:
                    await self.flush_links(links)
                    links = []
                continue
            if batch and (len(batch) >= MAX_FILES_PER_MESSAGE
                          or sum(f.size for f in batch) + item.size > self.limit):
                await self.flush(batch)
                batch = []
            batch.append(item)
        await self.flush(batch)
        await self.flush_links(links)

    # ---------------------------------------------------------------- sending

    def _upload_name(self, item: ReadyFile) -> str:
        name = sanitize_filename(item.name, 120)
        path = Path(name)
        return path.stem + path.suffix.lower() if path.suffix else name

    def _caption(self, batch: list[ReadyFile]) -> Optional[str]:
        folders = {item.folder for item in batch}
        folder = next(iter(folders)) if len(folders) == 1 else ""
        lines = []
        if folder:
            lines.append(f"📁 {discord.utils.escape_markdown(folder)}")
        if self.settings.show_file_names:
            for item in batch:
                line = f"`{code_safe(item.name)}` · {human_size(item.size)}"
                if item.note:
                    line += f" · {item.note}"
                lines.append(line)
        text = "\n".join(lines)
        return truncate(text, 1990) if text else None

    async def _send(self, batch: list[ReadyFile]) -> None:
        files = [discord.File(item.path, filename=self._upload_name(item),
                              spoiler=self.job.options.spoiler) for item in batch]
        try:
            await self.target.send(content=self._caption(batch), files=files,
                                   allowed_mentions=discord.AllowedMentions.none())
        finally:
            for file in files:
                file.close()
        progress = self.job.progress
        progress.sent += len(batch)
        progress.sent_bytes += sum(item.size for item in batch)
        progress.dirty = True

    async def flush(self, batch: list[ReadyFile]) -> None:
        if not batch:
            return
        self.job.progress.set_stage(f"📤 Uploading {len(batch)} file(s) to Discord…")
        try:
            for attempt in range(3):
                try:
                    await self._send(batch)
                    return
                except discord.Forbidden as exc:
                    raise FatalSourceError(
                        "I'm not allowed to post files in that channel - give me the "
                        "'Send Messages' and 'Attach Files' permissions") from exc
                except discord.HTTPException as exc:
                    if _is_too_large(exc):
                        await self._too_large(batch)
                        return
                    if exc.status >= 500 and attempt < 2:
                        await asyncio.sleep(3 * (attempt + 1))
                        continue
                    for item in batch:
                        self.job.fail(item.name, f"Discord rejected the upload ({exc.status}: {exc.text or exc})")
                    return
                except (OSError, asyncio.TimeoutError) as exc:
                    if attempt < 2:
                        await asyncio.sleep(3 * (attempt + 1))
                        continue
                    for item in batch:
                        self.job.fail(item.name, f"upload to Discord failed ({exc})")
                    return
        finally:
            for item in batch:
                item.path.unlink(missing_ok=True)

    async def _too_large(self, batch: list[ReadyFile]) -> None:
        if len(batch) > 1:
            for item in batch:
                await self.flush([item])
            return
        item = batch[0]
        if not self._lower_limit(item.size):
            self.job.fail(item.name, "Discord says it's too large")
            return
        result = await media.prepare(LocalFile(path=item.path, name=item.name, folder=item.folder),
                                     self.limit, self.job)
        await self._post_result(result)

    async def _post_result(self, result: Union[ReadyFile, LinkItem, None]) -> None:
        if isinstance(result, ReadyFile):
            await self.flush([result])
        elif isinstance(result, LinkItem):
            await self.flush_links([result])

    def link_message(self, link: LinkItem) -> str:
        """One message per link, with the bare URL so Discord shows the video player
        or image preview (a URL in <angle brackets> would hide it)."""
        lasts = "permanent link" if link.expires is None else f"link expires in {link.expires}"
        caption = (f"📎 `{code_safe(link.name)}` · {human_size(link.size)} · too big for Discord, "
                   f"hosted on {link.host} ({lasts})")
        if link.folder:
            caption = f"📁 {discord.utils.escape_markdown(link.folder)}\n{caption}"
        url = f"||{link.url}||" if self.job.options.spoiler else link.url
        return truncate(caption, 2000 - len(url) - 1) + "\n" + url

    async def flush_links(self, links: list[LinkItem]) -> None:
        for link in links:
            try:
                await self.target.send(self.link_message(link),
                                       allowed_mentions=discord.AllowedMentions.none())
            except discord.Forbidden as exc:
                raise FatalSourceError("I'm not allowed to post messages in that channel") from exc
            except discord.HTTPException as exc:
                self.job.fail(link.name, f"could not post its link ({exc.text or exc})")
                continue
            self.job.progress.links += 1
            self.job.progress.dirty = True
