"""Small-host support: LOW_RESOURCES defaults, bundled ffmpeg, ffprobe-less probing."""

import os
import subprocess
import sys
import types
from dataclasses import replace

import pytest

from dlbot import config, media
from dlbot.config import MB, load_settings

from .conftest import make_job

FFMPEG_OUTPUT = """\
Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'big.mp4':
  Metadata:
    major_brand     : isom
  Duration: 00:01:05.50, start: 0.000000, bitrate: 6142 kb/s
  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(progressive), 1280x720 [SAR 1:1 DAR 16:9], 5990 kb/s, 29.97 fps, 29.97 tbr, 30k tbn (default)
  Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), 44100 Hz, stereo, fltp, 128 kb/s (default)
At least one output file must be specified
"""

COVER_ART_OUTPUT = """\
Input #0, matroska,webm, from 'song.mkv':
  Duration: 00:00:03.00, start: 0.000000, bitrate: 400 kb/s
  Stream #0:0: Video: mjpeg (Baseline), yuvj420p(pc, bt470bg/unknown/unknown), 600x600 [SAR 1:1 DAR 1:1], 90k tbr, 90k tbn (attached pic)
  Stream #0:1: Video: vp9 (Profile 0), yuv420p(tv), 1920x1080, SAR 1:1 DAR 16:9, 60 fps, 60 tbr, 1k tbn
"""


def test_parse_ffmpeg_info():
    info = media.parse_ffmpeg_info(FFMPEG_OUTPUT)
    assert info == media.MediaInfo(duration=65.5, width=1280, height=720, has_audio=True, fps=29.97)
    cover = media.parse_ffmpeg_info(COVER_ART_OUTPUT)
    assert (cover.width, cover.height, cover.fps, cover.has_audio) == (1920, 1080, 60.0, False)
    assert media.parse_ffmpeg_info("garbage") is None


@pytest.mark.skipif(not media.ffmpeg_available(), reason="ffmpeg not installed")
async def test_compression_works_without_ffprobe(settings, http_session, tmp_path, monkeypatch):
    src = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=8", "-f", "lavfi", "-i",
                    "sine=duration=8", "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "3M",
                    "-c:a", "aac", "-shortest", str(src)], check=True)
    ffmpeg_exe = media.ffmpeg_tools(settings)[0]
    monkeypatch.setattr(media, "ffmpeg_tools", lambda s: (ffmpeg_exe, None))
    info = await media.probe(settings, src)
    assert info.width == 640 and info.has_audio and abs(info.duration - 8) < 0.5
    low = replace(settings, ffmpeg_threads=2, ffmpeg_preset="superfast")
    job = make_job(low, http_session, workdir=tmp_path / "w")
    out = await media.compress_video(job, src, 1 * MB)
    assert out is not None and out.stat().st_size <= 1 * MB


def test_bundled_ffmpeg_is_used_when_none_installed(monkeypatch, tmp_path):
    fake_binary = tmp_path / "ffmpeg-linux-x86_64-v9"
    fake_binary.write_bytes(b"")
    monkeypatch.setitem(sys.modules, "imageio_ffmpeg",
                        types.SimpleNamespace(get_ffmpeg_exe=lambda: str(fake_binary)))
    monkeypatch.setattr(media.shutil, "which", lambda name: None)
    media.reset_tool_cache()
    try:
        assert media._resolve_tools("ffmpeg", "ffprobe") == (str(fake_binary), None)
    finally:
        media.reset_tool_cache()


def test_low_resource_defaults(monkeypatch):
    monkeypatch.setenv("DISCORD_TOKEN", ".".join(["fake" + "0" * 20, "abcDEF", "x" * 38]))
    monkeypatch.setenv("LOW_RESOURCES", "true")
    settings = load_settings(env_file=None)
    assert settings.low_resources
    assert settings.max_concurrent_jobs == 1
    assert settings.max_file_size == 250 * MB
    assert settings.tool_chunk_size == 2
    assert settings.ffmpeg_threads == 2 and settings.ffmpeg_preset == "superfast"
    assert settings.max_image_pixels == 60_000_000
    # explicit values still win
    monkeypatch.setenv("MAX_FILE_SIZE_MB", "100")
    monkeypatch.setenv("MAX_CONCURRENT_JOBS", "3")
    settings = load_settings(env_file=None)
    assert settings.max_file_size == 100 * MB and settings.max_concurrent_jobs == 3


def test_normal_defaults_unchanged(monkeypatch):
    monkeypatch.setenv("DISCORD_TOKEN", ".".join(["fake" + "0" * 20, "abcDEF", "x" * 38]))
    monkeypatch.delenv("LOW_RESOURCES", raising=False)
    monkeypatch.setattr(config, "detect_low_resources", lambda: False)
    settings = load_settings(env_file=None)
    assert (settings.max_concurrent_jobs, settings.tool_chunk_size, settings.ffmpeg_threads) == (2, 10, 0)


def test_env_file_found_next_to_the_code(monkeypatch, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / ".env").write_text("DISCORD_TOKEN=" + ".".join(["fake" + "0" * 20, "abcDEF", "x" * 38])
                                  + "\nLOW_RESOURCES=true\n")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    monkeypatch.setattr(config, "PROJECT_DIR", project)
    for key in ("DISCORD_TOKEN", "LOW_RESOURCES"):
        monkeypatch.delenv(key, raising=False)
    try:
        settings = load_settings()
        assert settings.token and settings.low_resources
    finally:
        os.environ.pop("DISCORD_TOKEN", None)
        os.environ.pop("LOW_RESOURCES", None)


def test_low_resources_detected_on_small_panels(monkeypatch):
    monkeypatch.setenv("SERVER_MEMORY", "512")  # what Pterodactyl/WispByte set
    assert config.detect_low_resources()
    monkeypatch.setenv("SERVER_MEMORY", "8192")
    assert not config.detect_low_resources()


def test_token_is_asked_in_the_console_and_saved(monkeypatch, tmp_path):
    import io

    from dlbot import firstrun

    token = ".".join(["fake" + "0" * 20, "abcDEF", "x" * 38])
    env_path = tmp_path / ".env"
    env_path.write_text("# my settings\nDISCORD_TOKEN=\nLOW_RESOURCES=true\n")
    monkeypatch.setattr("sys.stdin", io.StringIO("not a token\n  Bot " + token + "  \n"))
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    try:
        assert firstrun.ask_for_token(env_path) == token
        assert env_path.read_text() == f"# my settings\nDISCORD_TOKEN={token}\nLOW_RESOURCES=true\n"
        assert oct(env_path.stat().st_mode & 0o777) == "0o600"
    finally:
        os.environ.pop("DISCORD_TOKEN", None)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))  # nobody can type (e.g. a service)
    assert firstrun.ask_for_token(tmp_path / "other.env") is None


def test_pasted_tokens_are_cleaned():
    from dlbot.config import clean_token

    token = ".".join(["fake" + "0" * 20, "abcDEF", "x" * 38])
    assert clean_token("\x16" + token + "\r\n") == token             # Ctrl+V arriving as ^V
    assert clean_token("\x1b[200~" + token + "\x1b[201~") == token   # bracketed paste
    assert clean_token(f'DISCORD_TOKEN="{token}"') == token          # whole .env line pasted
    assert clean_token(f"  Bot {token}​ ") == token              # prefix + zero-width space


def test_visible_token_prompt(monkeypatch):
    from dlbot import firstrun

    token = ".".join(["fake" + "0" * 20, "abcDEF", "x" * 38])
    answers = iter(["oops", "  " + token + "  "])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert firstrun.read_token_interactive() == token
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert firstrun.read_token_interactive(existing="kept") == "kept"  # Enter keeps the saved one
