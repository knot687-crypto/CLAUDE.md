"""Flaky file servers (e.g. Bunkr dropping connections): retries, second pass, messages."""

import pytest

from dlbot.errors import SourceError
from dlbot.sources.external import ToolOutput, friendly_error
from dlbot.sources.gallerydl import GalleryDLSource

from .conftest import make_job

DROPPED = ("[downloader.http][warning] ('Connection broken: IncompleteRead(3915117 bytes read, "
           "10385584 more expected)', IncompleteRead(3915117 bytes read, 10385584 more expected)) "
           "(1/5)")


def test_friendly_messages():
    assert "kept dropping the connection" in friendly_error(DROPPED)
    assert "stopped responding" in friendly_error("[downloader.http][warning] Read timed out. (3/11)")
    assert "wasn't found" in friendly_error("[downloader.http][warning] '404 Not Found' for 'https://x'")
    assert friendly_error("[bunkr][error] Something odd (2/11)") == "Something odd"


def test_failed_files_are_collected_with_their_reason():
    output = ToolOutput()
    for line in (DROPPED, DROPPED.replace("(1/5)", "(2/5)"),
                 "[download][error] Failed to download clip-AbC123.mp4"):
        output.add(line)
    assert output.failed_files == [("clip-AbC123.mp4", DROPPED.replace("(1/5)", "(2/5)"))]
    assert "kept dropping" in friendly_error(output.failed_files[0][1])


def fake_runs(plan):
    """A stand-in for GalleryDLSource._run following ``plan[(start, end, attempt)]``."""
    calls = []

    async def run(self, job, url, out_dir, start, end, output):
        attempt = sum(1 for c in calls if c == (start, end)) + 1
        calls.append((start, end))
        files, failed = plan.get((start, end, attempt), ([], []))
        for name in files:
            path = out_dir / name
            path.write_bytes(b"data")
            output.items_reported += 1
            output.files += 1
            yield path
        for name in failed:
            output.add(DROPPED)
            output.add(f"[download][error] Failed to download {name}")

    return run, calls


async def collect(agen):
    return [item.name async for item in agen]


async def test_album_survives_a_failing_file(settings, http_session, tmp_path, monkeypatch):
    from dataclasses import replace

    plan = {
        (1, 2, 1): (["a.jpg"], ["b.mp4"]),  # b.mp4 keeps dropping the first time
        (3, 4, 1): (["c.jpg", "d.jpg"], []),
        (5, 6, 1): ([], []),                # past the end of the album
        (1, 2, 2): (["b.mp4"], []),         # second pass: works now
    }
    run, calls = fake_runs(plan)
    monkeypatch.setattr(GalleryDLSource, "_run", run)
    job = make_job(replace(settings, tool_chunk_size=2), http_session, workdir=tmp_path / "w")
    names = await collect(GalleryDLSource().fetch("https://bunkr.cr/a/test", job))
    assert names == ["a.jpg", "c.jpg", "d.jpg", "b.mp4"]
    assert calls == [(1, 2), (3, 4), (5, 6), (1, 2)]
    assert job.progress.failed == 0


async def test_failures_that_persist_are_reported(settings, http_session, tmp_path, monkeypatch):
    from dataclasses import replace

    plan = {(1, 2, 1): (["a.jpg"], ["b.mp4"]), (3, 4, 1): ([], []), (1, 2, 2): ([], ["b.mp4"])}
    run, _ = fake_runs(plan)
    monkeypatch.setattr(GalleryDLSource, "_run", run)
    job = make_job(replace(settings, tool_chunk_size=2), http_session, workdir=tmp_path / "w")
    assert await collect(GalleryDLSource().fetch("https://bunkr.cr/a/test", job)) == ["a.jpg"]
    assert job.progress.failed == 1
    assert "b.mp4" in job.progress.notes[0] and "kept dropping the connection" in job.progress.notes[0]


async def test_site_down_fails_fast_with_a_clear_message(settings, http_session, tmp_path, monkeypatch):
    from dataclasses import replace

    plan = {(1, 2, 1): ([], ["a.mp4", "b.mp4"])}
    run, calls = fake_runs(plan)
    monkeypatch.setattr(GalleryDLSource, "_run", run)
    job = make_job(replace(settings, tool_chunk_size=2), http_session, workdir=tmp_path / "w")
    with pytest.raises(SourceError, match="kept dropping the connection"):
        await collect(GalleryDLSource().fetch("https://bunkr.cr/a/test", job))
    assert calls == [(1, 2)]  # no endless retrying when nothing works at all
