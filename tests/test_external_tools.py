"""gallery-dl and yt-dlp run as real subprocesses against a local server."""

import subprocess

import pytest

from dlbot.errors import SourceError
from dlbot.media import ffmpeg_available
from dlbot.sources.gallerydl import GalleryDLSource
from dlbot.sources.ytdlp import YtDlpSource

from .conftest import make_job
from .test_pipeline import jpeg_bytes

pytest.importorskip("gallery_dl")
pytest.importorskip("yt_dlp")


async def collect(agen):
    return [item async for item in agen]


async def test_gallery_dl_downloads_files(settings, http_session, tmp_path, file_server):
    file_server.add("/img/photo.jpg", jpeg_bytes(), "image/jpeg")
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    files = await collect(GalleryDLSource().fetch(file_server.url("/img/photo.jpg"), job))
    assert len(files) == 1
    assert files[0].path.read_bytes() == jpeg_bytes()


async def test_gallery_dl_reports_errors(settings, http_session, tmp_path, file_server):
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    with pytest.raises(SourceError) as error:
        await collect(GalleryDLSource().fetch(file_server.url("/img/missing.jpg"), job))
    assert "wasn't found" in str(error.value)


async def test_gallery_dl_resumes_after_dropped_connection(settings, http_session, tmp_path, file_server):
    """Like Bunkr: the server cuts the connection mid-file. The retry must resume and
    the finished file must be complete and correct."""
    import os

    data = os.urandom(3 * 1024 * 1024)
    file_server.add("/media/video.mp4", data, "video/mp4")
    file_server.drop_once["/media/video.mp4"] = 1024 * 1024 + 123
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    files = await collect(GalleryDLSource().fetch(file_server.url("/media/video.mp4"), job))
    assert len(files) == 1 and files[0].path.read_bytes() == data
    ranges = [r for path, r in file_server.requests if path == "/media/video.mp4"]
    assert ranges[0] is None and ranges[-1] and ranges[-1].startswith("bytes=")  # resumed
    assert job.progress.failed == 0


@pytest.mark.skipif(not ffmpeg_available("ffmpeg", "ffprobe"), reason="ffmpeg not installed")
async def test_ytdlp_downloads_video(settings, http_session, tmp_path, file_server):
    video = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=320x240:rate=25:duration=2", "-c:v", "libx264", "-preset",
                    "ultrafast", str(video)], check=True)
    file_server.add("/media/clip.mp4", video.read_bytes(), "video/mp4")
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    files = await collect(YtDlpSource().fetch(file_server.url("/media/clip.mp4"), job))
    assert len(files) == 1 and files[0].path.suffix == ".mp4"
    assert files[0].path.stat().st_size == video.stat().st_size


async def test_ytdlp_reports_unsupported_pages(settings, http_session, tmp_path, file_server):
    file_server.add("/page.html", b"<html><body>nothing here</body></html>", "text/html")
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    with pytest.raises(Exception) as error:
        await collect(YtDlpSource().fetch(file_server.url("/page.html"), job))
    assert "unsupported" in str(error.value).lower()


def test_supports_checks():
    assert GalleryDLSource.supports("https://bunkr.cr/a/Lktg9Keq")
    assert GalleryDLSource.supports("https://gofile.io/d/AbCdEf")
    assert not GalleryDLSource.supports("https://example.com/x.jpg")  # plain direct link
    assert YtDlpSource.supports("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert not YtDlpSource.supports("https://example.com/some/page")
    assert GalleryDLSource().display_name("https://bunkr.cr/a/Lktg9Keq") == "Bunkr"
