"""Make downloaded files fit Discord: video compression/remuxing (ffmpeg),
image shrinking (Pillow) and the "too big" fallback."""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import logging
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Union

from . import hosts
from .errors import SourceError
from .models import LinkItem, LocalFile, ReadyFile
from .utils import ensure_extension, human_size, media_kind, unique_path

if TYPE_CHECKING:
    from .config import Settings
    from .jobs import Job

log = logging.getLogger(__name__)

PLAYABLE_VIDEO = {".mp4", ".webm", ".mov"}
TRANSCODE_VIDEO = {".avi", ".wmv", ".flv", ".mpg", ".mpeg", ".vob", ".ogv", ".3gp", ".f4v"}
CONVERT_IMAGE = {".bmp", ".tif", ".tiff", ".jfif", ".heic", ".heif"}
SIZE_MARGIN = 0.96  # aim slightly below the limit; containers add overhead


# ------------------------------------------------------------- finding ffmpeg

@functools.lru_cache(maxsize=8)
def _resolve_tools(ffmpeg: str, ffprobe: str) -> tuple[Optional[str], Optional[str]]:
    """Locate ffmpeg (system install first, then the pip package ``imageio-ffmpeg``)
    and ffprobe (optional - without it, video details are read from ffmpeg's output)."""
    ffmpeg_exe = shutil.which(ffmpeg)
    if ffmpeg_exe is None:
        try:
            import imageio_ffmpeg

            candidate = imageio_ffmpeg.get_ffmpeg_exe()
            if candidate and os.path.isfile(candidate):
                ffmpeg_exe = candidate
        except Exception:  # noqa: BLE001 - not installed or no binary for this platform
            ffmpeg_exe = None
    ffprobe_exe = shutil.which(ffprobe)
    if ffprobe_exe is None and ffmpeg_exe:
        sibling = Path(ffmpeg_exe).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
        if sibling.is_file():
            ffprobe_exe = str(sibling)
    return ffmpeg_exe, ffprobe_exe


def ffmpeg_tools(settings: Settings) -> tuple[Optional[str], Optional[str]]:
    """``(ffmpeg, ffprobe)`` executables; either can be ``None``."""
    return _resolve_tools(settings.ffmpeg_path, settings.ffprobe_path)


def ffmpeg_available(ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe") -> bool:
    return _resolve_tools(ffmpeg, ffprobe)[0] is not None


def has_ffmpeg(settings: Settings) -> bool:
    return ffmpeg_tools(settings)[0] is not None


def reset_tool_cache() -> None:
    _resolve_tools.cache_clear()


def _thread_args(settings: Settings) -> list[str]:
    return ["-threads", str(settings.ffmpeg_threads)] if settings.ffmpeg_threads > 0 else []


# ------------------------------------------------------------------ ffmpeg helpers

@dataclass
class MediaInfo:
    duration: float
    width: int
    height: int
    has_audio: bool
    fps: float


def info_from_ffprobe(data: dict) -> MediaInfo:
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), {})
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    duration = 0.0
    for candidate in ((data.get("format") or {}).get("duration"), video.get("duration")):
        try:
            duration = float(candidate)
            if duration > 0:
                break
        except (TypeError, ValueError):
            continue
    fps = 0.0
    rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
    with contextlib.suppress(ValueError, ZeroDivisionError):
        num, _, den = rate.partition("/")
        fps = float(num) / float(den or 1)
    return MediaInfo(duration, int(video.get("width") or 0), int(video.get("height") or 0),
                     has_audio, fps)


_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
_STREAM_RE = re.compile(r"^\s*Stream #\d+:\d+.*?:\s*(Video|Audio):\s*(.*)$", re.MULTILINE)
_SIZE_RE = re.compile(r"(?<!\w)(\d{2,5})x(\d{2,5})(?!\w)")
_FPS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:fps|tbr)")


def parse_ffmpeg_info(text: str) -> Optional[MediaInfo]:
    """Read duration/size/fps/audio from ``ffmpeg -i file`` output (when there's no ffprobe)."""
    duration = 0.0
    match = _DURATION_RE.search(text)
    if match:
        hours, minutes, seconds = match.groups()
        duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    width = height = 0
    fps = 0.0
    has_audio = False
    for kind, rest in _STREAM_RE.findall(text):
        if kind == "Audio":
            has_audio = True
        elif not width and "attached pic" not in rest:
            size = _SIZE_RE.search(rest)
            if size:
                width, height = int(size.group(1)), int(size.group(2))
            rate = _FPS_RE.search(rest)
            if rate:
                fps = float(rate.group(1))
    if not duration and not width:
        return None
    return MediaInfo(duration, width, height, has_audio, fps)


async def probe(settings: Settings, path: Path) -> Optional[MediaInfo]:
    ffmpeg_exe, ffprobe_exe = ffmpeg_tools(settings)
    try:
        if ffprobe_exe:
            proc = await asyncio.create_subprocess_exec(
                ffprobe_exe, "-v", "error", "-print_format", "json",
                "-show_format", "-show_streams", str(path),
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL)
            out, _ = await asyncio.wait_for(proc.communicate(), 120)
            if proc.returncode != 0:
                return None
            return info_from_ffprobe(json.loads(out))
        if ffmpeg_exe:
            proc = await asyncio.create_subprocess_exec(
                ffmpeg_exe, "-hide_banner", "-nostdin", "-i", str(path),
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE)
            _, err = await asyncio.wait_for(proc.communicate(), 120)
            # ffmpeg complains that no output file was given; the details are still printed.
            return parse_ffmpeg_info(err.decode("utf-8", "replace"))
    except (OSError, asyncio.TimeoutError, ValueError):
        return None
    return None


async def run_ffmpeg(job: Job, args: list[str], *, duration: float = 0.0, label: str = "",
                     timeout: Optional[float] = None) -> bool:
    """Run ffmpeg, reporting progress in the job's status. Returns success."""
    settings = job.settings
    ffmpeg_exe = ffmpeg_tools(settings)[0]
    if ffmpeg_exe is None:
        return False
    command = [ffmpeg_exe, "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
               "-progress", "pipe:1", "-nostats", *args]
    try:
        proc = await asyncio.create_subprocess_exec(
            *command, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
    except OSError as exc:
        log.warning("Could not start ffmpeg: %s", exc)
        return False

    errors: list[str] = []

    async def read_stderr() -> None:
        assert proc.stderr is not None
        async for raw in proc.stderr:
            if len(errors) < 20:
                errors.append(raw.decode("utf-8", "replace").strip())

    async def read_progress() -> None:
        assert proc.stdout is not None
        async for raw in proc.stdout:
            key, _, value = raw.decode("ascii", "replace").strip().partition("=")
            if key in ("out_time_us", "out_time_ms") and duration > 0 and value.isdigit():
                percent = min(100, int(value) / 1_000_000 / duration * 100)
                job.progress.set_stage(f"{label} {percent:.0f}%")

    stderr_task = asyncio.create_task(read_stderr())
    try:
        await asyncio.wait_for(read_progress(), timeout or settings.compress_timeout)
        await proc.wait()
    except asyncio.TimeoutError:
        log.warning("Job %s: ffmpeg took too long, giving up", job.id)
        return False
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
        await asyncio.gather(stderr_task, return_exceptions=True)
    if proc.returncode != 0:
        log.info("Job %s: ffmpeg failed: %s", job.id, " | ".join(errors[-3:]))
    return proc.returncode == 0


def _short_side_target(video_kbps: float) -> int:
    if video_kbps >= 4000:
        return 1080
    if video_kbps >= 2000:
        return 720
    if video_kbps >= 1000:
        return 540
    if video_kbps >= 500:
        return 480
    if video_kbps >= 250:
        return 360
    return 240


async def compress_video(job: Job, src: Path, limit: int) -> Optional[Path]:
    """Two-pass H.264/AAC encode that targets ``limit`` bytes. ``None`` if not possible."""
    settings = job.settings
    info = await probe(settings, src)
    if info is None:
        return None
    duration, width, height, has_audio, fps = (
        info.duration, info.width, info.height, info.has_audio, info.fps)
    if duration <= 0 or not width or not height:
        return None

    target_bytes = int(limit * SIZE_MARGIN) - 64 * 1024
    total_kbps = target_bytes * 8 / 1000 / duration
    if not has_audio:
        audio_kbps = 0
    elif total_kbps >= 1500:
        audio_kbps = 128
    elif total_kbps >= 600:
        audio_kbps = 96
    elif total_kbps >= 250:
        audio_kbps = 64
    else:
        audio_kbps = 32
    video_kbps = total_kbps - audio_kbps
    if video_kbps < settings.min_video_bitrate_kbps:
        log.info("Job %s: %s is too long to fit (%.0f kbps would be left for video)",
                 job.id, src.name, video_kbps)
        return None

    out = unique_path(src.parent, f"{src.stem}_discord.mp4")
    log_prefix = str(src.parent / f".ffpass-{os.getpid()}-{id(out)}")
    for attempt in range(3):
        short_side = min(width, height)
        factor = min(1.0, _short_side_target(video_kbps) / short_side) if short_side else 1.0
        filters = [f"scale=trunc(iw*{factor:.5f}/2)*2:trunc(ih*{factor:.5f}/2)*2"]
        if fps > 31 and video_kbps < 1500:
            filters.append("fps=30")
        video_args = ["-map", "0:v:0", "-c:v", "libx264", "-preset", settings.ffmpeg_preset,
                      "-b:v", f"{int(video_kbps)}k", "-maxrate", f"{int(video_kbps * 1.5)}k",
                      "-bufsize", f"{int(video_kbps * 2)}k", "-vf", ",".join(filters),
                      "-pix_fmt", "yuv420p", "-passlogfile", log_prefix, *_thread_args(settings)]
        label = "🗜️ Compressing video to fit Discord…"
        ok = await run_ffmpeg(job, ["-i", str(src), *video_args, "-pass", "1", "-an",
                                    "-f", "null", os.devnull],
                              duration=duration, label=label + " (pass 1/2)")
        if ok:
            audio_args = (["-map", "0:a:0?", "-c:a", "aac", "-b:a", f"{audio_kbps}k", "-ac", "2"]
                          if audio_kbps else ["-an"])
            ok = await run_ffmpeg(job, ["-i", str(src), *video_args, "-pass", "2", *audio_args,
                                        "-movflags", "+faststart", str(out)],
                                  duration=duration, label=label + " (pass 2/2)")
        for leftover in src.parent.glob(Path(log_prefix).name + "*"):
            leftover.unlink(missing_ok=True)
        if not ok or not out.exists():
            out.unlink(missing_ok=True)
            return None
        size = out.stat().st_size
        if size <= limit:
            return out
        log.info("Job %s: compressed file still too big (%s), retrying", job.id, human_size(size))
        video_kbps = video_kbps * (target_bytes / size) * 0.92
        if video_kbps < settings.min_video_bitrate_kbps:
            break
    out.unlink(missing_ok=True)
    return None


async def remux_to_mp4(job: Job, src: Path) -> Optional[Path]:
    """Copy the streams into an MP4 container (fast, no quality loss)."""
    out = unique_path(src.parent, f"{src.stem}.mp4")
    job.progress.set_stage("🎞️ Converting to MP4 so it plays in Discord…")
    ok = await run_ffmpeg(job, ["-i", str(src), "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
                                "-movflags", "+faststart", str(out)], timeout=600)
    if ok and out.exists() and out.stat().st_size > 0:
        return out
    out.unlink(missing_ok=True)
    return None


async def transcode_to_mp4(job: Job, src: Path) -> Optional[Path]:
    info = await probe(job.settings, src)
    duration = info.duration if info else 0.0
    out = unique_path(src.parent, f"{src.stem}.mp4")
    ok = await run_ffmpeg(job, ["-i", str(src), "-map", "0:v:0", "-map", "0:a:0?",
                                "-c:v", "libx264", "-preset", job.settings.ffmpeg_preset,
                                "-crf", "23", "-pix_fmt", "yuv420p",
                                "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                                *_thread_args(job.settings),
                                "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)],
                          duration=duration, label="🎞️ Converting to MP4…")
    if ok and out.exists() and out.stat().st_size > 0:
        return out
    out.unlink(missing_ok=True)
    return None


async def gif_to_mp4(job: Job, src: Path) -> Optional[Path]:
    out = unique_path(src.parent, f"{src.stem}.mp4")
    job.progress.set_stage("🎞️ Converting a large GIF to MP4…")
    ok = await run_ffmpeg(job, ["-i", str(src), "-movflags", "+faststart", "-pix_fmt", "yuv420p",
                                "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264",
                                "-preset", job.settings.ffmpeg_preset, "-crf", "23",
                                *_thread_args(job.settings), "-an", str(out)],
                          timeout=900)
    if ok and out.exists() and out.stat().st_size > 0:
        return out
    out.unlink(missing_ok=True)
    return None


# ------------------------------------------------------------------ image helpers

def _open_image(path: Path, max_pixels: int):
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = max_pixels  # bigger images raise instead of eating all the RAM
    if path.suffix.lower() in {".heic", ".heif"}:
        try:
            import pillow_heif  # optional dependency

            pillow_heif.register_heif_opener()
        except ImportError:
            return None
    return Image.open(path)


def convert_image(path: Path, max_pixels: int = 400_000_000) -> Optional[Path]:
    """Convert BMP/TIFF/HEIC/JFIF into PNG/JPEG so Discord shows a preview."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        image = _open_image(path, max_pixels)
        if image is None:
            return None
        with image:
            image = ImageOps.exif_transpose(image)
            has_alpha = image.mode in ("RGBA", "LA") or (
                image.mode == "P" and "transparency" in image.info)
            if has_alpha:
                out = unique_path(path.parent, f"{path.stem}.png")
                image.convert("RGBA").save(out, "PNG", optimize=True)
            else:
                out = unique_path(path.parent, f"{path.stem}.jpg")
                image.convert("RGB").save(out, "JPEG", quality=92, optimize=True)
            return out
    except (OSError, UnidentifiedImageError, ValueError, MemoryError,
            Image.DecompressionBombError) as exc:
        log.info("Could not convert %s: %s", path.name, exc)
        return None


def shrink_image(path: Path, limit: int, max_pixels: int = 400_000_000) -> Optional[Path]:
    """Re-encode/downscale a still image until it is under ``limit`` bytes."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        image = _open_image(path, max_pixels)
        if image is None:
            return None
        with image:
            if getattr(image, "is_animated", False) and getattr(image, "n_frames", 1) > 1:
                return None
            image = ImageOps.exif_transpose(image)
            has_alpha = image.mode in ("RGBA", "LA") or (
                image.mode == "P" and "transparency" in image.info)
            fmt, ext = ("WEBP", ".webp") if has_alpha else ("JPEG", ".jpg")
            base = image.convert("RGBA" if has_alpha else "RGB")
            out = unique_path(path.parent, f"{path.stem}_small{ext}")
            scale = 1.0
            for _ in range(10):
                if scale < 1.0:
                    size = (max(1, int(base.width * scale)), max(1, int(base.height * scale)))
                    candidate = base.resize(size, Image.LANCZOS)
                else:
                    candidate = base
                for quality in (90, 80, 70):
                    if fmt == "JPEG":
                        candidate.save(out, fmt, quality=quality, optimize=True, progressive=True)
                    else:
                        candidate.save(out, fmt, quality=quality, method=4)
                    if out.stat().st_size <= limit:
                        return out
                scale *= 0.75
            out.unlink(missing_ok=True)
            return None
    except (OSError, UnidentifiedImageError, ValueError, MemoryError,
            Image.DecompressionBombError) as exc:
        log.info("Could not shrink %s: %s", path.name, exc)
        return None


# ------------------------------------------------------------------------ prepare

def _replace(old: Path, new: Optional[Path]) -> Path:
    """Use ``new`` instead of ``old`` (deleting ``old``) when ``new`` exists."""
    if new is None or new == old:
        return old
    old.unlink(missing_ok=True)
    return new


async def prepare(item: LocalFile, limit: int, job: Job) -> Union[ReadyFile, LinkItem, None]:
    """Turn a downloaded file into something we can post.

    Takes ownership of ``item.path``: the returned item owns the final file and
    everything else is deleted. Returns ``None`` when the file was skipped.
    """
    settings = job.settings
    path = ensure_extension(item.path)
    name = path.name
    kind = media_kind(name)
    ext = path.suffix.lower()

    if job.options.media_only and kind not in ("image", "video"):
        job.skip(item.name, "not an image or video", quiet=True)
        path.unlink(missing_ok=True)
        return None

    ffmpeg = has_ffmpeg(settings)
    original_size = path.stat().st_size
    note = None

    # 1. Formats Discord can't preview
    if kind == "video" and ffmpeg and settings.convert_to_mp4 and ext not in PLAYABLE_VIDEO \
            and not (original_size > limit and settings.compress_videos):
        converted = await remux_to_mp4(job, path)
        if converted is None and ext in TRANSCODE_VIDEO:
            converted = await transcode_to_mp4(job, path)
        if converted is not None:
            path = _replace(path, converted)
            note = "converted to MP4"
    elif kind == "image" and ext in CONVERT_IMAGE and settings.compress_images:
        job.progress.set_stage("🖼️ Converting the image so Discord can show it…")
        path = _replace(path, await asyncio.to_thread(convert_image, path, settings.max_image_pixels))

    size = path.stat().st_size
    if size <= limit:
        return ReadyFile(path=path, name=path.name, size=size, folder=item.folder, note=note)

    # 2. Too big: try to make it smaller
    if kind == "video" and ffmpeg and settings.compress_videos:
        compressed = await compress_video(job, path, limit)
        if compressed is not None:
            path = _replace(path, compressed)
            size = path.stat().st_size
            return ReadyFile(path=path, name=path.name, size=size, folder=item.folder,
                             note=f"compressed from {human_size(original_size)}")
    elif kind == "image" and settings.compress_images:
        smaller: Optional[Path] = None
        if ext == ".gif" and ffmpeg:
            as_video = await gif_to_mp4(job, path)
            if as_video is not None and as_video.stat().st_size > limit and settings.compress_videos:
                as_video = _replace(as_video, await compress_video(job, as_video, limit))
            if as_video is not None and as_video.stat().st_size <= limit:
                smaller = as_video
            elif as_video is not None:
                as_video.unlink(missing_ok=True)
        else:
            job.progress.set_stage("🖼️ Shrinking a large image…")
            smaller = await asyncio.to_thread(shrink_image, path, limit, settings.max_image_pixels)
        if smaller is not None:
            path = _replace(path, smaller)
            size = path.stat().st_size
            return ReadyFile(path=path, name=path.name, size=size, folder=item.folder,
                             note=f"shrunk from {human_size(original_size)}")

    # 3. Still too big: upload it to a file host and post the link, or skip it
    if settings.oversize_fallback != "none":
        job.progress.start_file(path.name, size)
        try:
            uploaded = await hosts.upload(job, path)
        except SourceError as exc:
            job.fail(path.name, f"too big for Discord, and the upload to "
                                f"{hosts.label(settings)} failed ({exc})")
            return None
        finally:
            path.unlink(missing_ok=True)
        return LinkItem(name=path.name, url=uploaded.url, size=size, folder=item.folder,
                        host=uploaded.host, expires=uploaded.expires)

    hint = ""
    if kind == "video" and not ffmpeg:
        hint = " - install ffmpeg so the bot can compress videos"
    elif kind == "video" and settings.compress_videos:
        hint = " - it's too long to compress to that size"
    job.skip(path.name, f"too big for Discord ({human_size(size)}, the limit here is "
                        f"{human_size(limit)}){hint}. The owner can use /settings large_files "
                        f"to post big files as playable links instead")
    path.unlink(missing_ok=True)
    return None
