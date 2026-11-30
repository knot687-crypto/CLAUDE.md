"""Safe, one-file-at-a-time ZIP extraction."""

from __future__ import annotations

import asyncio
import shutil
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, AsyncIterator, Optional

from .errors import SourceError
from .models import LocalFile
from .utils import ensure_extension, join_folder, natural_key, sanitize_filename, unique_path

if TYPE_CHECKING:
    from .jobs import Job


def is_zip(path: Path) -> bool:
    try:
        return path.suffix.lower() == ".zip" and zipfile.is_zipfile(path)
    except OSError:
        return False


def _member_name(info: zipfile.ZipInfo) -> str:
    """Zip names without the UTF-8 flag are decoded as cp437; try to fix them."""
    name = info.filename
    if not info.flag_bits & 0x800:
        try:
            raw = name.encode("cp437")
        except UnicodeEncodeError:
            return name
        for encoding in ("utf-8", "cp866", "cp1251"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
    return name


def _extract_one(archive: zipfile.ZipFile, info: zipfile.ZipInfo, target: Path) -> None:
    with archive.open(info) as src, open(target, "wb") as dst:
        shutil.copyfileobj(src, dst, 1 << 20)


async def iter_zip(path: Path, job: Job, *, folder: str = "",
                   only_name: Optional[str] = None) -> AsyncIterator[LocalFile]:
    """Extract members of ``path`` one by one, yielding each extracted file.

    Only the base name of each member is used for the output path, so a
    malicious archive cannot write outside the job's folder.
    """
    out_dir = job.subdir("extracted")
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise SourceError(f"the ZIP file {path.name} is damaged ({exc})") from exc

    with archive:
        members = [m for m in archive.infolist() if not m.is_dir()]
        members.sort(key=lambda m: natural_key(_member_name(m)))
        if only_name:
            members = [m for m in members
                       if _member_name(m).rsplit("/", 1)[-1] == only_name] or members
        job.progress.total_files = (job.progress.total_files or 0) + len(members)
        budget = job.settings.max_job_size

        for index, member in enumerate(members, 1):
            job.raise_if_cancelled()
            full_name = _member_name(member)
            directory, _, base = full_name.rpartition("/")
            if base.startswith("._") or "__MACOSX/" in full_name or base in {".DS_Store", "Thumbs.db"}:
                continue
            if not job.wants(base):
                job.skip(base, "not an image or video", quiet=True)
                continue
            if member.flag_bits & 0x1:
                job.skip(base, "the ZIP entry is password-protected")
                continue
            if member.file_size > job.settings.max_file_size:
                job.skip(base, "larger than MAX_FILE_SIZE_MB")
                continue
            budget -= member.file_size
            if budget < 0:
                job.progress.note("Stopped extracting: the archive is bigger than MAX_JOB_SIZE_MB")
                return
            target = unique_path(out_dir, sanitize_filename(base))
            job.progress.set_stage(f"📦 Extracting from {path.name}…")
            job.progress.start_file(base, member.file_size, index=index)
            try:
                await asyncio.to_thread(_extract_one, archive, member, target)
            except (zipfile.BadZipFile, OSError, RuntimeError, EOFError) as exc:
                target.unlink(missing_ok=True)
                job.fail(base, f"could not extract it ({exc})")
                continue
            job.progress.file_done = member.file_size
            target = ensure_extension(target)
            yield LocalFile(path=target, name=target.name, folder=join_folder(folder, directory))
