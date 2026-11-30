"""MEGA crypto and parsing, checked against an encryption done the way MEGA does it."""

import json
import os
import struct

import pytest
from Crypto.Cipher import AES

from dlbot.http import download
from dlbot.sources import mega
from dlbot.sources.mega import (
    FILE_PATTERNS,
    FOLDER_PATTERNS,
    MegaSource,
    b64url_decode,
    b64url_encode,
    ctr_decryptor,
    decrypt_attributes,
    file_key_parts,
)

from .conftest import make_job


def encrypt_attributes(attrs: dict, key: bytes) -> str:
    raw = b"MEGA" + json.dumps(attrs).encode()
    raw += b"\0" * (-len(raw) % 16)
    return b64url_encode(AES.new(key, AES.MODE_CBC, b"\0" * 16).encrypt(raw))


def mega_encrypt(data: bytes, file_key: bytes) -> bytes:
    aes_key, iv = file_key_parts(file_key)
    return AES.new(aes_key, AES.MODE_CTR, nonce=b"", initial_value=iv).encrypt(data)


@pytest.mark.parametrize("url,kind,groups", [
    ("https://mega.nz/file/WpRjTaza#OZT51Kdvd6O1LFE5mm_bGlSodiaiLSmVn-45jbIkQFc", "file",
     ("WpRjTaza", "OZT51Kdvd6O1LFE5mm_bGlSodiaiLSmVn-45jbIkQFc")),
    ("https://mega.nz/#!WpRjTaza!OZT51Kdvd6O1LFE5mm_bGlSodiaiLSmVn-45jbIkQFc", "file",
     ("WpRjTaza", "OZT51Kdvd6O1LFE5mm_bGlSodiaiLSmVn-45jbIkQFc")),
    ("https://mega.co.nz/embed/WpRjTaza#OZT51Kdv", "file", ("WpRjTaza", "OZT51Kdv")),
    ("https://mega.nz/folder/bYdCAAIR#uEXnFy8l4p97iVl_7RDPuQ", "folder",
     ("bYdCAAIR", "uEXnFy8l4p97iVl_7RDPuQ", None)),
    ("https://mega.nz/folder/bYdCAAIR#uEXnFy8l4p97iVl_7RDPuQ/file/vFUSQRRK", "folder",
     ("bYdCAAIR", "uEXnFy8l4p97iVl_7RDPuQ", "vFUSQRRK")),
    ("https://mega.nz/folder/bYdCAAIR#uEXnFy8l4p97iVl_7RDPuQ/folder/GE01hARI", "folder",
     ("bYdCAAIR", "uEXnFy8l4p97iVl_7RDPuQ", "GE01hARI")),
    ("https://mega.nz/#F!bYdCAAIR!uEXnFy8l4p97iVl_7RDPuQ", "folder",
     ("bYdCAAIR", "uEXnFy8l4p97iVl_7RDPuQ", None)),
])
def test_link_patterns(url, kind, groups):
    patterns = FOLDER_PATTERNS if kind == "folder" else FILE_PATTERNS
    other = FILE_PATTERNS if kind == "folder" else FOLDER_PATTERNS
    match = next(m for m in (p.search(url) for p in patterns) if m)
    assert match.groups() == groups
    if kind == "folder":
        assert not any(p.search(url) for p in other)
    assert MegaSource().handles(url)


def test_attribute_roundtrip_and_wrong_key():
    file_key = os.urandom(32)
    aes_key, _ = file_key_parts(file_key)
    encrypted = encrypt_attributes({"n": "Привет мир.mp4", "c": "abc"}, aes_key)
    assert decrypt_attributes(b64url_decode(encrypted), aes_key)["n"] == "Привет мир.mp4"
    assert decrypt_attributes(b64url_decode(encrypted), os.urandom(16)) is None


def test_ctr_decryptor_supports_any_offset():
    file_key = os.urandom(32)
    data = os.urandom(5000)
    encrypted = mega_encrypt(data, file_key)
    make = ctr_decryptor(*file_key_parts(file_key))
    assert make(0).decrypt(encrypted) == data
    for offset in (1, 15, 16, 17, 1000, 4999):
        assert make(offset).decrypt(encrypted[offset:]) == data[offset:]


def test_ctr_matches_the_real_mega_layout():
    # The counter is (k[4], k[5], 0, 0) as a 128-bit big-endian number.
    file_key = bytes(range(32))
    k = struct.unpack(">8I", file_key)
    aes_key, iv = file_key_parts(file_key)
    assert iv.to_bytes(16, "big") == struct.pack(">2I", k[4], k[5]) + b"\0" * 8
    assert aes_key == struct.pack(">4I", *(k[i] ^ k[i + 4] for i in range(4)))


def build_folder(master: bytes):
    """A fake folder listing: root/{a.jpg, Sub/b.mp4} plus an undecryptable file."""
    ecb = AES.new(master, AES.MODE_ECB)
    nodes = []

    def add(handle, parent, kind, name, size=0):
        key = os.urandom(32 if kind == 0 else 16)
        attr_key = file_key_parts(key)[0] if kind == 0 else key
        nodes.append({"h": handle, "p": parent, "t": kind, "s": size, "ts": 0, "u": "owner",
                      "a": encrypt_attributes({"n": name}, attr_key),
                      "k": f"ROOT0001:{b64url_encode(ecb.encrypt(key))}"})
        return key

    add("ROOT0001", "OWNERxxx", 1, "Holiday")
    keys = {"a.jpg": add("FILE0001", "ROOT0001", 0, "a.jpg", 10)}
    add("SUB00001", "ROOT0001", 1, "Sub")
    keys["b.mp4"] = add("FILE0002", "SUB00001", 0, "b.mp4", 20)
    nodes.append({"h": "BROKEN01", "p": "ROOT0001", "t": 0, "s": 5, "a": "AAAA", "k": "ROOT0001:AAAA"})
    return nodes, keys


async def test_folder_resolution(settings, http_session, tmp_path, monkeypatch):
    master = os.urandom(16)
    nodes, _ = build_folder(master)
    calls = []

    async def fake_api(self, http, command, folder=None):
        calls.append((command, folder))
        if command["a"] == "f":
            return {"f": nodes}
        return {"g": f"http://storage.example/{command['n']}", "s": 1}

    monkeypatch.setattr(MegaSource, "api", fake_api)
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    resolved = await MegaSource().resolve(
        f"https://mega.nz/folder/FOLDERID#{b64url_encode(master)}", job)
    assert resolved.title == "Holiday"
    assert [(f.folder, f.name, f.size) for f in resolved.files] == [("", "a.jpg", 10), ("Sub", "b.mp4", 20)]
    assert any("could not be decrypted" in note for note in job.progress.notes)
    assert await resolved.files[1].get_url() == "http://storage.example/FILE0002"
    assert calls[-1] == ({"a": "g", "g": 1, "n": "FILE0002"}, "FOLDERID")

    # A link to one sub-folder only lists that folder.
    sub = await MegaSource().resolve(
        f"https://mega.nz/folder/FOLDERID#{b64url_encode(master)}/folder/SUB00001", job)
    assert [f.name for f in sub.files] == ["b.mp4"] and sub.title == "Sub"


async def test_wrong_folder_key_is_reported(settings, http_session, tmp_path, monkeypatch):
    nodes, _ = build_folder(os.urandom(16))

    async def fake_api(self, http, command, folder=None):
        return {"f": nodes}

    monkeypatch.setattr(MegaSource, "api", fake_api)
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    with pytest.raises(mega.SourceError, match="key"):
        await MegaSource().resolve(f"https://mega.nz/folder/X#{b64url_encode(os.urandom(16))}", job)


async def test_encrypted_download_with_resume(settings, http_session, tmp_path, monkeypatch, file_server):
    """Download + decrypt a file whose connection drops halfway through."""
    file_key = os.urandom(32)
    plain = os.urandom(3 * 1024 * 1024 + 7)
    file_server.add("/enc", mega_encrypt(plain, file_key))
    file_server.drop_once["/enc"] = 1024 * 1024 + 5  # not a multiple of 16
    aes_key, _ = file_key_parts(file_key)

    async def fake_api(self, http, command, folder=None):
        assert command == {"a": "g", "g": 1, "p": "FILEID"}
        return {"s": len(plain), "at": encrypt_attributes({"n": "video.mp4"}, aes_key),
                "g": file_server.url("/enc")}

    monkeypatch.setattr(MegaSource, "api", fake_api)
    monkeypatch.setattr("dlbot.http.asyncio.sleep", _no_sleep)
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    resolved = await MegaSource().resolve(f"https://mega.nz/file/FILEID#{b64url_encode(file_key)}", job)
    local = await download(job, resolved.files[0])
    assert local.name == "video.mp4"
    assert local.path.read_bytes() == plain
    assert file_server.requests[-1][1] is not None and file_server.requests[-1][1].startswith("bytes=")


async def _no_sleep(_seconds):
    return None


async def test_quota_error_stops_job(settings, http_session, tmp_path, monkeypatch):
    async def fake_api(self, http, command, folder=None):
        raise mega.mega_error(-17)

    monkeypatch.setattr(MegaSource, "api", fake_api)
    job = make_job(settings, http_session, workdir=tmp_path / "w")
    with pytest.raises(mega.FatalSourceError, match="quota"):
        await MegaSource().resolve(f"https://mega.nz/file/F#{b64url_encode(os.urandom(32))}", job)
