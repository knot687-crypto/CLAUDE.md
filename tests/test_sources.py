"""Link parsing for Dropbox, cloud.mail.ru and Google Drive, plus routing."""

import pytest

from dlbot.sources import (
    DIRECT,
    DROPBOX,
    GALLERY_DL,
    GDRIVE,
    MAILRU,
    MEGA,
    YTDLP,
    candidates,
    is_file_host_link,
    native_source,
)
from dlbot.sources.dropbox import parse_dropbox_url
from dlbot.sources.gdrive import download_url, parse_folder_page
from dlbot.sources.mailru import build_download_url, parse_weblink


def test_dropbox_file_links():
    link = parse_dropbox_url("https://www.dropbox.com/scl/fi/r2kd2skcy5ylbbta5y1pz/DJI_0003.MP4?dl=0&rlkey=wcdg")
    assert link.kind == "file" and link.name == "DJI_0003.MP4"
    assert link.download_url == "https://www.dropbox.com/scl/fi/r2kd2skcy5ylbbta5y1pz/DJI_0003.MP4?rlkey=wcdg&dl=1"

    old = parse_dropbox_url("https://www.dropbox.com/s/nelirfsxnmcfbfh/youtube-dl%20test%20video.mp4?dl=0")
    assert old.kind == "file" and old.name == "youtube-dl test video.mp4"
    assert old.download_url.endswith("?dl=1")

    embed = parse_dropbox_url("https://www.dropbox.com/e/scl/fi/abc/x.png?rlkey=k")
    assert embed.download_url == "https://www.dropbox.com/scl/fi/abc/x.png?rlkey=k&dl=1"

    raw = parse_dropbox_url("https://www.dropbox.com/s/abc/pic.jpg?raw=1")
    assert raw.download_url == "https://www.dropbox.com/s/abc/pic.jpg?dl=1"


def test_dropbox_folder_links():
    folder = parse_dropbox_url("https://www.dropbox.com/scl/fo/zjfq/AOfZ?rlkey=6tg&dl=0")
    assert folder.kind == "folder" and folder.only_name is None
    assert folder.download_url == "https://www.dropbox.com/scl/fo/zjfq/AOfZ?rlkey=6tg&dl=1"

    preview = parse_dropbox_url("https://www.dropbox.com/sh/2mgp/AABy?dl=0&preview=Drone+Shot.mp4")
    assert preview.kind == "folder" and preview.only_name == "Drone Shot.mp4"
    assert preview.download_url == "https://www.dropbox.com/sh/2mgp/AABy?dl=1"

    inner = parse_dropbox_url("https://www.dropbox.com/scl/fo/zjfq/AOfZ/A-BEAT%20C.mp4?rlkey=6tg&dl=0")
    assert inner.kind == "folder" and inner.only_name == "A-BEAT C.mp4"
    assert inner.download_url == "https://www.dropbox.com/scl/fo/zjfq/AOfZ?rlkey=6tg&dl=1"

    assert parse_dropbox_url("https://www.dropbox.com/home") is None
    assert parse_dropbox_url("https://example.com/s/abc") is None


def test_mailru_links():
    assert parse_weblink("https://cloud.mail.ru/public/VBJr/4Q785NxnM") == "VBJr/4Q785NxnM"
    assert parse_weblink("https://cloud.mail.ru/public/VBJr/4Q785NxnM/") == "VBJr/4Q785NxnM"
    assert parse_weblink("https://cloud.mail.ru/public/VBJr/4Q785NxnM/%D0%BF%D0%B0%D0%BF%D0%BA%D0%B0/a.jpg") \
        == "VBJr/4Q785NxnM/папка/a.jpg"
    assert parse_weblink("https://cloud.mail.ru/home/x") is None
    assert build_download_url("https://cloclo64.cloud.mail.ru/public/TOKEN/g/no/",
                              "VBJr/4Q785NxnM/благодарность & co.txt") == (
        "https://cloclo64.cloud.mail.ru/public/TOKEN/g/no/VBJr/4Q785NxnM/"
        "%D0%B1%D0%BB%D0%B0%D0%B3%D0%BE%D0%B4%D0%B0%D1%80%D0%BD%D0%BE%D1%81%D1%82%D1%8C%20%26%20co.txt")


FOLDER_PAGE = """<html><head><title>My Videos</title></head><body>
<div class="flip-entries">
<div class="flip-entry" id="entry-1eE-5jm2G8N5FL4HHeexrL0-Lg15bc0-D" tabindex="0" role="link">
<a href="https://drive.google.com/file/d/1eE-5jm2G8N5FL4HHeexrL0-Lg15bc0-D/view?usp=drive_web" target="_blank">
<div class="flip-entry-info"><div class="flip-entry-title">A Walk &amp; Talk.webm</div></div></a></div>
<div class="flip-entry" id="entry-1SubFolderIdAbcdefghij" tabindex="0" role="link">
<a href="https://drive.google.com/drive/folders/1SubFolderIdAbcdefghij" target="_blank">
<div class="flip-entry-info"><div class="flip-entry-title">Sub folder</div></div></a></div>
</div></body></html>"""


def test_gdrive_parsing():
    title, entries = parse_folder_page(FOLDER_PAGE)
    assert title == "My Videos"
    assert entries[0] == ("1eE-5jm2G8N5FL4HHeexrL0-Lg15bc0-D",
                          "https://drive.google.com/file/d/1eE-5jm2G8N5FL4HHeexrL0-Lg15bc0-D/view?usp=drive_web",
                          "A Walk & Talk.webm")
    assert "/folders/" in entries[1][1]
    assert download_url("abc").startswith("https://drive.usercontent.google.com/download?id=abc&")
    for url in ("https://drive.google.com/file/d/0ByeS4oOUV-49Zzh4R1J6R09zazQ/view?usp=sharing",
                "https://drive.google.com/open?id=0B2fjwgkl1A_CX083Tkowdmt6d28",
                "https://drive.google.com/uc?export=download&id=0B2fjwgkl1A_CX083Tkowdmt6d28",
                "https://drive.google.com/drive/folders/1dQ4sx0-__Nvg65rxTSgQrl7VyW_FZ9QI?usp=sharing",
                "https://drive.google.com/drive/u/0/folders/1dQ4sx0-__Nvg65rxTSgQrl7VyW_FZ9QI"):
        assert GDRIVE.handles(url), url


@pytest.mark.parametrize("url,source", [
    ("https://mega.nz/file/abc#def", MEGA),
    ("https://www.dropbox.com/scl/fi/abc/x.mp4?rlkey=1", DROPBOX),
    ("https://cloud.mail.ru/public/VBJr/4Q785NxnM", MAILRU),
    ("https://drive.google.com/file/d/0ByeS4oOUV-49Zzh4R1J6R09zazQ/view", GDRIVE),
    ("https://bunkr.cr/a/Lktg9Keq", None),
    ("https://example.com/video.mp4", None),
])
def test_native_routing(url, source):
    assert native_source(url) is source


@pytest.mark.parametrize("url,expected", [
    ("https://bunkr.cr/a/Lktg9Keq", True),
    ("https://bunkr.si/f/something", True),
    ("https://gofile.io/d/AbCdEf", True),
    ("https://pixeldrain.com/u/abc123", True),
    ("https://cdn.example.com/clip.MP4?x=1", True),
    ("https://cloud.mail.ru/public/VBJr/4Q785NxnM", True),
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", False),
    ("https://en.wikipedia.org/wiki/Discord", False),
])
def test_auto_detection(url, expected):
    assert is_file_host_link(url) is expected


async def test_candidates_order(settings):
    assert await candidates("https://bunkr.cr/a/Lktg9Keq", settings) == [GALLERY_DL, DIRECT, YTDLP]
    assert (await candidates("https://www.youtube.com/watch?v=dQw4w9WgXcQ", settings))[0] is YTDLP
    assert (await candidates("https://example.com/pic.jpg", settings))[0] is DIRECT
    assert await candidates("https://mega.nz/file/a#b", settings) == [MEGA]
    plain = await candidates("https://example.com/some/page", settings)
    assert plain == [DIRECT, YTDLP]
