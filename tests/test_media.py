"""Video/image processing with real ffmpeg and Pillow."""

import json
import random
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from dlbot import media
from dlbot.config import MB
from dlbot.models import LinkItem, LocalFile, ReadyFile

from .conftest import make_job

needs_ffmpeg = pytest.mark.skipif(not media.ffmpeg_available("ffmpeg", "ffprobe"),
                                  reason="ffmpeg not installed")


def make_video(path: Path, seconds=20, size="1280x720", rate=30, bitrate="4M", fmt=None):
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={rate}:duration={seconds}",
           "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
           "-c:v", "libx264", "-preset", "ultrafast", "-b:v", bitrate, "-c:a", "aac", "-shortest"]
    if fmt:
        cmd += ["-f", fmt]
    subprocess.run(cmd + [str(path)], check=True)
    return path


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams",
                          "-show_format", str(path)], capture_output=True, check=True).stdout
    return json.loads(out)


@needs_ffmpeg
async def test_compress_video_fits_limit(settings, http_session, tmp_path):
    src = make_video(tmp_path / "big.mp4", seconds=20, bitrate="6M")
    limit = 2 * MB
    assert src.stat().st_size > limit
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    out = await media.compress_video(job, src, limit)
    assert out is not None and out.stat().st_size <= limit
    info = probe(out)
    kinds = {s["codec_type"]: s["codec_name"] for s in info["streams"]}
    assert kinds == {"video": "h264", "audio": "aac"}
    assert abs(float(info["format"]["duration"]) - 20) < 1.0
    assert not list(tmp_path.glob(".ffpass-*"))  # two-pass logs cleaned up


@needs_ffmpeg
async def test_compress_refuses_when_quality_would_be_awful(settings, http_session, tmp_path):
    src = make_video(tmp_path / "long.mp4", seconds=60, size="320x240", bitrate="300k")
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    assert await media.compress_video(job, src, 300 * 1024) is None


@needs_ffmpeg
async def test_prepare_remuxes_mkv(settings, http_session, tmp_path):
    src = make_video(tmp_path / "clip.mkv", seconds=3, size="320x240", bitrate="500k", fmt="matroska")
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    result = await media.prepare(LocalFile(src, src.name), 10 * MB, job)
    assert isinstance(result, ReadyFile)
    assert result.path.suffix == ".mp4" and result.note == "converted to MP4"
    assert not src.exists()


@needs_ffmpeg
async def test_prepare_compresses_big_video(settings, http_session, tmp_path):
    src = make_video(tmp_path / "movie.mp4", seconds=15, bitrate="5M")
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    result = await media.prepare(LocalFile(src, src.name), 3 * MB, job)
    assert isinstance(result, ReadyFile) and result.size <= 3 * MB
    assert result.note.startswith("compressed from")


@needs_ffmpeg
async def test_gif_becomes_mp4_when_too_big(settings, http_session, tmp_path):
    gif = tmp_path / "anim.gif"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=480x360:rate=15:duration=4", str(gif)], check=True)
    limit = gif.stat().st_size // 3
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    result = await media.prepare(LocalFile(gif, gif.name), limit, job)
    assert isinstance(result, ReadyFile) and result.path.suffix == ".mp4" and result.size <= limit


def noisy_png(path: Path, size=(2400, 1800)) -> Path:
    rng = random.Random(1)
    image = Image.frombytes("RGB", size, bytes(rng.getrandbits(8) for _ in range(size[0] * size[1] * 3)))
    image.save(path, "PNG")
    return path


async def test_prepare_shrinks_big_image(settings, http_session, tmp_path):
    src = noisy_png(tmp_path / "huge.png")
    limit = 1 * MB
    assert src.stat().st_size > limit
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    result = await media.prepare(LocalFile(src, src.name), limit, job)
    assert isinstance(result, ReadyFile) and result.size <= limit and result.path.suffix == ".jpg"
    with Image.open(result.path) as image:
        assert image.width > 100


async def test_prepare_converts_bmp(settings, http_session, tmp_path):
    src = tmp_path / "old.bmp"
    Image.new("RGB", (64, 64), "red").save(src)
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    result = await media.prepare(LocalFile(src, src.name), 10 * MB, job)
    assert isinstance(result, ReadyFile) and result.path.suffix == ".jpg"


async def test_prepare_skips_when_too_big_without_fallback(settings, http_session, tmp_path):
    src = tmp_path / "archive.bin"
    src.write_bytes(b"\0" * (2 * MB))
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    assert await media.prepare(LocalFile(src, src.name), 1 * MB, job) is None
    assert job.progress.skipped == 1 and "/settings large_files" in job.progress.notes[0]
    assert not src.exists()


async def test_prepare_uses_fallback_host(settings, http_session, tmp_path, monkeypatch):
    src = tmp_path / "data.bin"
    src.write_bytes(b"\0" * (2 * MB))

    async def fake_upload(job, path):
        assert path.exists()
        return media.hosts.Uploaded("https://litter.catbox.moe/abc123.bin", "Litterbox", "72h")

    monkeypatch.setattr(media.hosts, "upload", fake_upload)
    job = make_job(replace(settings, oversize_fallback="litterbox"), http_session, workdir=tmp_path / "w")
    result = await media.prepare(LocalFile(src, src.name), 1 * MB, job)
    assert isinstance(result, LinkItem) and result.url.endswith("abc123.bin")
    assert (result.host, result.expires) == ("Litterbox", "72h")
    assert not src.exists()


async def test_media_only_filter(settings, http_session, tmp_path):
    from dlbot.jobs import JobOptions

    src = tmp_path / "readme.txt"
    src.write_text("hi")
    job = make_job(settings, http_session, workdir=tmp_path / "w", options=JobOptions(media_only=True))
    assert await media.prepare(LocalFile(src, src.name), 10 * MB, job) is None
    assert job.progress.skipped == 1 and not job.progress.notes  # quiet skip
