"""Full jobs from link to (fake) Discord channel, using a local HTTP server."""

import asyncio
import io
import zipfile
from dataclasses import replace
from types import SimpleNamespace

import discord
from PIL import Image

from dlbot.config import MB
from dlbot.jobs import JobManager, JobOptions
from dlbot.pipeline import run_pipeline
from dlbot.uploader import Uploader

from .conftest import FakeBot, FakeChannel, make_job


def jpeg_bytes(color="blue", size=(32, 32)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "JPEG")
    return buffer.getvalue()


def zip_bytes(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


async def test_direct_image_link(settings, http_session, tmp_path, file_server):
    file_server.add("/photos/cat.jpg", jpeg_bytes(), "image/jpeg")
    channel = FakeChannel()
    job = make_job(settings, http_session, channel, url=file_server.url("/photos/cat.jpg"))
    await run_pipeline(job)
    assert len(channel.file_messages) == 1
    (name, data), = channel.file_messages[0]["files"]
    assert name == "cat.jpg" and data == jpeg_bytes()
    assert job.progress.sent == 1
    assert not any(job.workdir.rglob("*.jpg"))  # posted files are deleted right away


async def test_zip_is_extracted_and_batched(settings, http_session, tmp_path, file_server):
    images = {f"album/pic{i:02d}.jpg": jpeg_bytes(size=(16 + i, 16)) for i in range(1, 13)}
    images["album/notes.txt"] = b"hello"
    images["__MACOSX/album/._pic01.jpg"] = b"junk"
    file_server.add("/stuff.zip", zip_bytes(images), "application/zip")
    channel = FakeChannel()
    job = make_job(settings, http_session, channel, url=file_server.url("/stuff.zip"),
                   options=JobOptions(media_only=True))
    await run_pipeline(job)
    sent = [name for message in channel.file_messages for name, _ in message["files"]]
    assert sent == [f"pic{i:02d}.jpg" for i in range(1, 13)]  # natural order, txt skipped
    assert all(len(m["files"]) <= 10 for m in channel.file_messages)
    assert "📁 stuff/album" in channel.file_messages[0]["content"]
    assert job.progress.skipped == 1


async def test_html_page_is_not_a_file(settings, http_session, tmp_path, file_server, monkeypatch):
    file_server.add("/page", b"<html>hi</html>", "text/html")
    monkeypatch.setattr("dlbot.sources.YtDlpSource.supports", staticmethod(lambda url: False))
    job = make_job(replace(settings, enable_ytdlp=False), http_session, FakeChannel(),
                   url=file_server.url("/page"))
    try:
        await run_pipeline(job)
    except Exception as exc:  # noqa: BLE001
        assert "isn't supported" in str(exc)
    else:
        raise AssertionError("expected an error")


async def test_413_lowers_limit_and_recovers(settings, http_session, tmp_path):
    """We think the server allows 25 MB but Discord only accepts 10 MB: the batch is
    split, the limit is lowered for that server and the big file is re-processed."""
    guild = SimpleNamespace(id=99, filesize_limit=25 * MB)
    channel = FakeChannel(guild=guild, fail_over=10 * MB)
    job = make_job(settings, http_session, channel, workdir=tmp_path / "w")
    uploader = Uploader(job)
    assert uploader.limit == 25 * MB
    small = []
    for i in range(3):
        path = job.subdir("files") / f"s{i}.jpg"
        path.write_bytes(jpeg_bytes())
        small.append(path)
    big = job.subdir("files") / "big.bin"
    big.write_bytes(b"\0" * (12 * MB))
    from dlbot.models import ReadyFile

    batch = [ReadyFile(p, p.name, p.stat().st_size) for p in small] + [ReadyFile(big, big.name, big.stat().st_size)]
    await uploader.flush(batch)
    sent = [name for message in channel.file_messages for name, _ in message["files"]]
    assert sorted(sent) == ["s0.jpg", "s1.jpg", "s2.jpg"]
    assert job.bot.learned_limits[99] == 10 * MB and uploader.limit == 10 * MB
    # the 12 MB file can't be shrunk (not media, no fallback host) so it's skipped with a note
    assert job.progress.skipped == 1 and "too big for Discord" in job.progress.notes[0]
    assert not big.exists()


async def test_job_manager_runs_and_cancels(settings, http_session, tmp_path, file_server):
    file_server.add("/a.jpg", jpeg_bytes(), "image/jpeg")
    file_server.add("/slow.bin", b"\0" * (8 * MB), "application/octet-stream")
    file_server.slow["/slow.bin"] = 0.05  # ~6 seconds in total
    bot = FakeBot(http_session)
    manager = JobManager(bot, replace(settings, max_concurrent_jobs=1, progress_interval=1.0))
    channel = FakeChannel()
    user = SimpleNamespace(id=1, display_name="me")

    slow = await manager.submit(file_server.url("/slow.bin"), user, channel, JobOptions())
    quick = await manager.submit(file_server.url("/a.jpg"), user, channel, JobOptions())
    await asyncio.sleep(0.1)  # let the first job grab the only slot
    assert slow.state == "running"
    assert quick.state == "queued" and manager.queue_position(quick) == 1
    await asyncio.sleep(0.5)
    assert manager.cancel(slow.id, by=SimpleNamespace(display_name="me"))
    await asyncio.wait_for(asyncio.gather(slow.task, quick.task), 30)

    assert slow.state == "cancelled" and quick.state == "done"
    assert not slow.workdir.exists() and not quick.workdir.exists()
    slow_status, quick_status = channel.messages[0], channel.messages[1]
    assert slow_status.embed.title.startswith("⏳ Queued")
    final = slow_status.edits[-1]
    assert final["embed"].title.startswith("🛑 Cancelled") and final["view"] is None
    assert quick_status.edits[-1]["embed"].title.startswith("✅ Done")
    assert [n for m in channel.file_messages for n, _ in m["files"]] == ["a.jpg"]
    assert not manager.active and len(manager.recent) == 2


async def test_status_embed_rendering(settings, http_session, tmp_path):
    from dlbot.ui import build_status_embed

    job = make_job(settings, http_session, url="https://mega.nz/folder/abc#def")
    job.state = "running"
    p = job.progress
    p.source, p.title, p.total_files, p.file_index = "MEGA folder", "Holiday *pics*", 24, 3
    p.start_file("clip `one`.mp4", 100 * MB)
    p.advance(42 * MB)
    embed = build_status_embed(job)
    assert embed.title == "📥 Working · MEGA folder"
    assert "**3/24**" in embed.description and "42%" in embed.description
    assert "Holiday \\*pics\\*" in embed.description
    job.state, job.error = "failed", "this MEGA file doesn't exist."
    assert "Error:" in build_status_embed(job).description
    assert isinstance(build_status_embed(job).color, discord.Color)
    assert build_status_embed(job).url == "https://mega.nz/folder/abc#def"
    cyrillic = make_job(settings, http_session, url="https://cloud.mail.ru/public/VBJr/4Q785NxnM/папка")
    assert build_status_embed(cyrillic).url == (
        "https://cloud.mail.ru/public/VBJr/4Q785NxnM/%D0%BF%D0%B0%D0%BF%D0%BA%D0%B0")
