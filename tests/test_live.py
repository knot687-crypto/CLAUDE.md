"""Checks against the real file hosts. Skipped unless DLBOT_LIVE=1.

These only read metadata and the first bytes of files (or tiny files), so they
are quick. Public links can disappear at any time; update them if they 404.
"""

import os

import pytest

from dlbot.http import download
from dlbot.models import RemoteFile
from dlbot.sources import DROPBOX, GDRIVE, MAILRU, MEGA

from .conftest import make_job

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("DLBOT_LIVE") != "1", reason="set DLBOT_LIVE=1 to run"),
]

MEGA_FILE = "https://mega.nz/file/WpRjTaza#OZT51Kdvd6O1LFE5mm_bGlSodiaiLSmVn-45jbIkQFc"
MEGA_FOLDER = "https://mega.nz/folder/bYdCAAIR#uEXnFy8l4p97iVl_7RDPuQ"
MAILRU_FOLDER = "https://cloud.mail.ru/public/VBJr/4Q785NxnM"
MAILRU_FILE = "https://cloud.mail.ru/public/mdnR/BrMf2jJGv"
DROPBOX_FILE = ("https://www.dropbox.com/s/nelirfsxnmcfbfh/"
                "youtube-dl%20test%20video%20%27%C3%A4%22BaW_jenozKc.mp4?dl=0")
GDRIVE_FILE = "https://drive.google.com/file/d/0ByeS4oOUV-49Zzh4R1J6R09zazQ/edit?pli=1"
GDRIVE_FOLDER = "https://drive.google.com/drive/folders/1dQ4sx0-__Nvg65rxTSgQrl7VyW_FZ9QI"


@pytest.fixture
async def live_session():
    import aiohttp

    async with aiohttp.ClientSession(trust_env=True) as session:
        yield session


async def first_bytes(job, remote: RemoteFile, count=64) -> bytes:
    """Fetch just the first bytes of a remote file (decrypting if needed)."""
    url = remote.url or await remote.get_url()
    async with job.http.get(url, headers={**remote.headers, "Range": f"bytes=0-{count - 1}"}) as resp:
        assert resp.status in (200, 206), resp.status
        data = await resp.content.read(count)
    return remote.decryptor(0).decrypt(data) if remote.decryptor else data


async def test_mega_file(settings, live_session, tmp_path):
    job = make_job(settings, live_session, workdir=tmp_path / "w")
    resolved = await MEGA.resolve(MEGA_FILE, job)
    remote = resolved.files[0]
    assert remote.name == "Four Nations - Demo.apk" and remote.size > 1_000_000
    assert (await first_bytes(job, remote)).startswith(b"PK\x03\x04")


async def test_mega_folder(settings, live_session, tmp_path):
    job = make_job(settings, live_session, workdir=tmp_path / "w")
    resolved = await MEGA.resolve(MEGA_FOLDER, job)
    names = [f.name for f in resolved.files]
    assert len(names) >= 5 and all(name.endswith(".zip") for name in names)
    assert (await first_bytes(job, resolved.files[0])).startswith(b"PK\x03\x04")


async def test_mailru_folder_and_file(settings, live_session, tmp_path):
    job = make_job(settings, live_session, workdir=tmp_path / "w")
    folder = await MAILRU.resolve(MAILRU_FOLDER, job)
    assert folder.title == "библиотека"
    assert "благодарность.txt" in [f.name for f in folder.files]
    single = await MAILRU.resolve(MAILRU_FILE, job)
    assert [f.name for f in single.files] == ["gnfc-0.2.0.zip"]
    url = await single.files[0].get_url()
    assert "/public/" in url and url.endswith("/mdnR/BrMf2jJGv")


async def test_mailru_small_download(settings, live_session, tmp_path):
    """Downloads a 284-byte text file. Download tokens are tied to the client IP, so
    this can fail behind proxies that rotate exit IPs; the bot retries with new tokens."""
    job = make_job(settings, live_session, workdir=tmp_path / "w")
    folder = await MAILRU.resolve(MAILRU_FOLDER, job)
    remote = next(f for f in folder.files if f.name == "благодарность.txt")
    remote.url_retries = 12
    local = await download(job, remote)
    assert local.path.stat().st_size == 284


async def test_dropbox_file(settings, live_session, tmp_path):
    job = make_job(settings, live_session, workdir=tmp_path / "w")
    files = [f async for f in DROPBOX.fetch(DROPBOX_FILE, job)]
    assert files[0].name.endswith(".mp4") and files[0].size > 1_000_000


async def test_gdrive(settings, live_session, tmp_path):
    job = make_job(settings, live_session, workdir=tmp_path / "w")
    folder = await GDRIVE.resolve(GDRIVE_FOLDER, job)
    assert len(folder.files) >= 3 and all(f.name.endswith(".webm") for f in folder.files)
    single = await GDRIVE.resolve(GDRIVE_FILE, job)
    head = await first_bytes(job, single.files[0])
    assert head[4:8] == b"ftyp"
