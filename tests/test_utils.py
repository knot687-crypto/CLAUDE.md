from pathlib import Path

import pytest

from dlbot.config import ConfigError, clean_token, load_settings, token_looks_valid
from dlbot.utils import (
    extract_urls,
    filename_from_content_disposition,
    human_duration,
    human_size,
    sanitize_filename,
    sniff_extension,
    unique_path,
)

# A made-up token with the right shape. Built from parts so secret scanners
# don't mistake it for a real one.
FAKE_TOKEN = ".".join(["fake" + "0" * 20, "abcDEF", "x" * 38])


def test_extract_urls_handles_discord_formatting():
    text = (
        "look <https://mega.nz/file/WpRjTaza#OZT51Kdvd6O1LFE5mm_bGlSodiaiLSmVn-45jbIkQFc> and "
        "||https://bunkr.cr/a/abc123|| plus **https://www.dropbox.com/s/x/y.mp4?dl=0**, "
        "(https://example.com/wiki/Foo_(bar)) https://example.com/end."
    )
    assert extract_urls(text) == [
        "https://mega.nz/file/WpRjTaza#OZT51Kdvd6O1LFE5mm_bGlSodiaiLSmVn-45jbIkQFc",
        "https://bunkr.cr/a/abc123",
        "https://www.dropbox.com/s/x/y.mp4?dl=0",
        "https://example.com/wiki/Foo_(bar)",
        "https://example.com/end",
    ]


def test_extract_urls_keeps_legacy_mega_and_drive_ids():
    assert extract_urls("https://mega.nz/#F!abcDEF12!keyKEY_- done") == ["https://mega.nz/#F!abcDEF12!keyKEY_-"]
    assert extract_urls("x https://drive.google.com/file/d/1AbC_dEf-_/view y") == [
        "https://drive.google.com/file/d/1AbC_dEf-_/view"]
    assert extract_urls("dup https://a.com/x https://a.com/x") == ["https://a.com/x"]
    assert extract_urls(None) == []


@pytest.mark.parametrize("raw,expected", [
    ("normal.mp4", "normal.mp4"),
    ('bad:name?*.JPG', "bad_name__.JPG"),
    ("CON.txt", "_CON.txt"),
    ("   ", "file"),
    ("тест видео.mp4", "тест видео.mp4"),
])
def test_sanitize_filename(raw, expected):
    assert sanitize_filename(raw) == expected


@pytest.mark.parametrize("raw", ["../../etc/passwd", "..\\..\\win.ini", "/abs/path", "..", "a/../../b"])
def test_sanitize_filename_blocks_path_traversal(raw):
    name = sanitize_filename(raw)
    assert "/" not in name and "\\" not in name and not name.startswith(".")


def test_sanitize_filename_truncates_but_keeps_extension():
    name = sanitize_filename("x" * 500 + ".webm", max_bytes=100)
    assert name.endswith(".webm") and len(name.encode()) <= 100


def test_unique_path(tmp_path: Path):
    (tmp_path / "a.jpg").write_bytes(b"1")
    (tmp_path / "a (1).jpg").write_bytes(b"1")
    assert unique_path(tmp_path, "a.jpg").name == "a (2).jpg"
    assert unique_path(tmp_path, "b.jpg").name == "b.jpg"


@pytest.mark.parametrize("header,expected", [
    ('attachment; filename="Food Drive.zip"; filename*=UTF-8\'\'Food%20Drive.zip', "Food Drive.zip"),
    ("attachment; filename*=UTF-8''%D1%82%D0%B5%D1%81%D1%82.jpg", "тест.jpg"),
    ('attachment; filename="Big Buck Bunny.mp4"', "Big Buck Bunny.mp4"),
    ("attachment; filename=unspecified", "unspecified"),
    ("inline", None),
    (None, None),
])
def test_content_disposition(header, expected):
    assert filename_from_content_disposition(header) == expected


def test_sizes_and_durations():
    assert human_size(512) == "512 B"
    assert human_size(10 * 1024 * 1024) == "10.0 MB"
    assert human_duration(59) == "59s"
    assert human_duration(192) == "3m 12s"
    assert human_duration(3700) == "1h 01m"


@pytest.mark.parametrize("head,ext", [
    (b"\xff\xd8\xff\xe0" + b"\0" * 20, ".jpg"),
    (b"\x89PNG\r\n\x1a\n" + b"\0" * 20, ".png"),
    (b"\0\0\0\x18ftypmp42" + b"\0" * 20, ".mp4"),
    (b"\0\0\0\x14ftypqt  " + b"\0" * 20, ".mov"),
    (b"\x1aE\xdf\xa3\x01\0\0\0\0\0\0\x1fB\x86\x81\x01webm", ".webm"),
    (b"PK\x03\x04" + b"\0" * 20, ".zip"),
    (b"just text", None),
])
def test_sniff_extension(tmp_path, head, ext):
    path = tmp_path / "blob"
    path.write_bytes(head)
    assert sniff_extension(path) == ext


def test_token_helpers():
    token = FAKE_TOKEN
    assert clean_token(f'  "Bot {token}" ') == token
    assert token_looks_valid(token)
    assert not token_looks_valid("not-a-token")


def test_load_settings_parses_values(monkeypatch, tmp_path):
    monkeypatch.setenv("DISCORD_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("ALLOWED_USER_IDS", "123, 456;789")
    monkeypatch.setenv("AUTO_DOWNLOAD", "ALL")
    monkeypatch.setenv("MAX_UPLOAD_MB", "25")
    monkeypatch.setenv("USE_THREADS", "yes")
    settings = load_settings(env_file=None)
    assert settings.allowed_user_ids == {123, 456, 789}
    assert settings.auto_download == "all"
    assert settings.max_upload_size == 25 * 1024 * 1024
    assert settings.use_threads is True


def test_load_settings_reports_bad_values(monkeypatch):
    monkeypatch.setenv("DISCORD_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("ALLOWED_USER_IDS", "@someone")
    with pytest.raises(ConfigError, match="ALLOWED_USER_IDS"):
        load_settings(env_file=None)


def test_load_settings_requires_token(monkeypatch):
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    with pytest.raises(ConfigError, match="DISCORD_TOKEN"):
        load_settings(env_file=None)
