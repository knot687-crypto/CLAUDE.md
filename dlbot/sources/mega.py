"""MEGA (mega.nz) public file and folder links.

MEGA encrypts everything on the client side; the decryption key is the part
of the link after ``#``. File contents use AES-128-CTR and file/folder names
("attributes") use AES-128-CBC. Folder links contain a master key that
decrypts the key of every node inside the folder.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import itertools
import json
import logging
import random
import re
import struct
from typing import TYPE_CHECKING, Callable, Iterator, Optional

import aiohttp
from Crypto.Cipher import AES

from ..errors import FatalSourceError, SourceError
from ..http import describe_error
from ..models import RemoteFile, Resolved
from ..utils import natural_key
from .base import HttpSource

if TYPE_CHECKING:
    from ..jobs import Job

log = logging.getLogger(__name__)

API_URL = "https://g.api.mega.co.nz/cs"

_ID = r"[A-Za-z0-9_-]+"
_KEY = r"[A-Za-z0-9_,-]+"
_HOST = r"(?:https?://)?(?:www\.)?mega(?:\.co)?\.nz/"
FOLDER_PATTERNS = (
    # https://mega.nz/folder/<id>#<key>[/folder/<sub>|/file/<file>]
    re.compile(_HOST + rf"folder/({_ID})#({_KEY})(?:/(?:file|folder)/({_ID}))?"),
    # https://mega.nz/#F!<id>!<key>[!<sub>]
    re.compile(_HOST + rf"#F!({_ID})[!#]({_KEY})(?:!({_ID}))?"),
)
FILE_PATTERNS = (
    # https://mega.nz/file/<id>#<key> and https://mega.nz/embed/<id>#<key>
    re.compile(_HOST + rf"(?:file|embed)/({_ID})#({_KEY})"),
    # https://mega.nz/#!<id>!<key>
    re.compile(_HOST + rf"(?:embed)?#!({_ID})!({_KEY})"),
)

ERRORS = {
    -1: "MEGA had an internal error",
    -2: "MEGA rejected the request (invalid link?)",
    -3: "MEGA is busy, try again in a moment",
    -4: "MEGA is rate-limiting requests, try again later",
    -6: "too many connections to MEGA, try again later",
    -8: "this MEGA link has expired",
    -9: "this MEGA file or folder doesn't exist (deleted, or the link is incomplete)",
    -11: "access to this MEGA link was denied",
    -13: "this MEGA file is incomplete",
    -14: "MEGA could not decrypt this (wrong key in the link?)",
    -16: "this MEGA link was taken down by MEGA",
    -17: "MEGA's transfer quota is exceeded, try again in a few hours",
    -18: "this MEGA resource is temporarily unavailable, try again later",
    -19: "too many connections to MEGA, try again later",
    -24: "MEGA's transfer quota is exceeded, try again in a few hours",
}
_RETRY_CODES = {-3, -4, -6, -18, -19}
_FATAL_CODES = {-17, -24}

QUOTA_MESSAGE = (
    "MEGA's free transfer quota for the bot's internet connection is used up (HTTP 509). "
    "MEGA resets it after a few hours - try again later."
)


# ------------------------------------------------------------------------ crypto

def b64url_decode(data: str) -> bytes:
    data = data.strip().replace("-", "+").replace("_", "/").replace(",", "")
    return base64.b64decode(data + "=" * (-len(data) % 4))


def b64url_encode(raw: bytes) -> str:
    return base64.b64encode(raw).decode().replace("+", "-").replace("/", "_").rstrip("=")


def file_key_parts(key: bytes) -> tuple[bytes, int]:
    """Split a 32-byte MEGA file key into ``(aes_key, ctr_initial_value)``."""
    if len(key) != 32:
        raise SourceError("the decryption key in this MEGA link is incomplete")
    k = struct.unpack(">8I", key)
    aes_key = struct.pack(">4I", k[0] ^ k[4], k[1] ^ k[5], k[2] ^ k[6], k[3] ^ k[7])
    iv = (k[4] << 96) | (k[5] << 64)
    return aes_key, iv


def decrypt_attributes(data: bytes, key: bytes) -> Optional[dict]:
    """Decrypt a node's attributes (``MEGA{"n": "name", ...}``); ``None`` on failure."""
    if not data or len(data) % 16:
        return None
    raw = AES.new(key, AES.MODE_CBC, b"\0" * 16).decrypt(data).rstrip(b"\0")
    if not raw.startswith(b'MEGA{"'):
        return None
    text = raw[4:].decode("utf-8", "replace")
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except ValueError:
        match = re.search(r'"n"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
        if not match:
            return None
        try:
            return {"n": json.loads(f'"{match.group(1)}"')}
        except ValueError:
            return None


def ctr_decryptor(aes_key: bytes, iv: int) -> Callable[[int], object]:
    """Return ``make(offset)`` creating an AES-CTR cipher positioned at ``offset``.

    Being able to start at any offset lets interrupted downloads resume.
    """

    def make(offset: int):
        block, remainder = divmod(offset, 16)
        cipher = AES.new(aes_key, AES.MODE_CTR, nonce=b"",
                         initial_value=(iv + block) % (1 << 128))
        if remainder:
            cipher.decrypt(b"\0" * remainder)
        return cipher

    return make


def node_key_candidates(k_field: str, master: bytes, prefer: set[str]) -> Iterator[bytes]:
    """Decrypt the candidate keys in a node's ``k`` field (``handle:key/handle:key``)."""
    entries = []
    for part in (k_field or "").split("/"):
        handle, sep, encrypted = part.partition(":")
        if sep and encrypted:
            entries.append((handle not in prefer, handle, encrypted))
    entries.sort(key=lambda e: e[0])  # keys shared with the folder first
    cipher = AES.new(master, AES.MODE_ECB)
    for _, _, encrypted in entries:
        try:
            raw = b64url_decode(encrypted)
        except (binascii.Error, ValueError):
            continue
        if len(raw) in (16, 32):
            yield cipher.decrypt(raw)


def mega_error(code: int) -> SourceError:
    message = ERRORS.get(code, f"MEGA returned error {code}")
    return (FatalSourceError if code in _FATAL_CODES else SourceError)(message)


# ------------------------------------------------------------------------ source

class MegaSource(HttpSource):
    name = "MEGA"

    def __init__(self) -> None:
        self._sequence = itertools.count(random.randint(0, 0x7FFFFFFF))

    def handles(self, url: str) -> bool:
        return any(p.search(url) for p in FOLDER_PATTERNS + FILE_PATTERNS)

    def display_name(self, url: str) -> str:
        return "MEGA folder" if any(p.search(url) for p in FOLDER_PATTERNS) else "MEGA"

    async def api(self, http: aiohttp.ClientSession, command: dict,
                  folder: Optional[str] = None) -> dict:
        """Call MEGA's API with one command and return its result object."""
        params = {"id": str(next(self._sequence))}
        if folder:
            params["n"] = folder
        delay = 1.0
        for attempt in range(7):
            last = attempt == 6
            try:
                async with http.post(API_URL, params=params, data=json.dumps([command]),
                                     headers={"Content-Type": "application/json"},
                                     timeout=aiohttp.ClientTimeout(total=90)) as resp:
                    if resp.status >= 500 or resp.status == 429:
                        raise aiohttp.ClientResponseError(
                            resp.request_info, resp.history, status=resp.status,
                            message=f"HTTP {resp.status}")
                    if resp.status >= 400:
                        raise SourceError(f"MEGA refused the request (HTTP {resp.status})")
                    data = json.loads(await resp.text())
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                if last:
                    raise SourceError(f"could not talk to MEGA ({describe_error(exc)})") from exc
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)
                continue

            code: Optional[int] = None
            if isinstance(data, int):
                code = data
            elif isinstance(data, list) and data:
                first = data[0]
                if isinstance(first, int):
                    code = first
                elif isinstance(first, dict):
                    error = first.get("e")
                    if isinstance(error, int) and error < 0:
                        code = error
                    else:
                        return first
            if code is None:
                raise SourceError("MEGA sent an unexpected answer")
            if code in _RETRY_CODES and not last:
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)
                continue
            raise mega_error(code)
        raise SourceError("MEGA is not responding, try again later")

    async def resolve(self, url: str, job: Job) -> Resolved:
        for pattern in FOLDER_PATTERNS:
            match = pattern.search(url)
            if match:
                folder_id, key, sub = match.group(1), match.group(2), match.group(3)
                return await self._resolve_folder(job, folder_id, key, sub)
        for pattern in FILE_PATTERNS:
            match = pattern.search(url)
            if match:
                return await self._resolve_file(job, match.group(1), match.group(2))
        raise SourceError("this doesn't look like a complete MEGA link (is the key after # missing?)")

    @staticmethod
    def _decode_key(text: str, sizes: tuple[int, ...]) -> bytes:
        try:
            key = b64url_decode(text)
        except (binascii.Error, ValueError):
            key = b""
        if len(key) not in sizes:
            raise SourceError("the decryption key in this MEGA link is invalid or incomplete")
        return key

    def _remote(self, name: str, size: Optional[int], key: bytes, folder: str,
                get_url) -> RemoteFile:
        aes_key, iv = file_key_parts(key)
        return RemoteFile(
            name=name,
            size=size,
            folder=folder,
            get_url=get_url,
            url_retries=3,
            decryptor=ctr_decryptor(aes_key, iv),
            status_messages={509: QUOTA_MESSAGE},
            fatal_statuses=frozenset({509}),
        )

    async def _resolve_file(self, job: Job, file_id: str, key_text: str) -> Resolved:
        key = self._decode_key(key_text, (32,))
        aes_key, _ = file_key_parts(key)
        info = await self.api(job.http, {"a": "g", "g": 1, "p": file_id})
        attributes = decrypt_attributes(_safe_b64(info.get("at", "")), aes_key)
        if attributes is None:
            raise SourceError("could not decrypt this MEGA file - the key in the link is wrong")
        name = attributes.get("n") or f"mega-{file_id}"
        first_url = [info.get("g")]

        async def get_url() -> str:
            if first_url[0]:
                url, first_url[0] = first_url[0], None
                return url
            fresh = await self.api(job.http, {"a": "g", "g": 1, "p": file_id})
            return _download_url(fresh)

        if not first_url[0]:
            _download_url(info)  # raises a helpful error
        return Resolved(files=[self._remote(name, info.get("s"), key, "", get_url)])

    async def _resolve_folder(self, job: Job, folder_id: str, key_text: str,
                              sub_handle: Optional[str]) -> Resolved:
        master = self._decode_key(key_text, (16,))
        data = await self.api(job.http, {"a": "f", "c": 1, "r": 1, "ca": 1}, folder=folder_id)
        nodes = [n for n in data.get("f") or [] if isinstance(n, dict) and n.get("h")]
        if not nodes:
            raise SourceError("this MEGA folder is empty")

        by_handle = {n["h"]: n for n in nodes}
        folder_handles = {n["h"] for n in nodes if n.get("t") == 1}
        names: dict[str, str] = {}
        keys: dict[str, bytes] = {}
        for node in nodes:
            is_file = node.get("t") == 0
            for candidate in node_key_candidates(node.get("k", ""), master, folder_handles):
                if is_file and len(candidate) != 32:
                    continue
                attr_key = file_key_parts(candidate)[0] if is_file else candidate[:16]
                attributes = decrypt_attributes(_safe_b64(node.get("a", "")), attr_key)
                if attributes is not None:
                    names[node["h"]] = attributes.get("n") or node["h"]
                    keys[node["h"]] = candidate
                    break

        if not keys:
            raise SourceError("could not decrypt this MEGA folder - the key in the link is wrong")

        root = next((n for n in nodes if n.get("p") not in by_handle), nodes[0])
        start = root
        if sub_handle:
            start = by_handle.get(sub_handle)
            if start is None:
                raise SourceError("the file or sub-folder in this MEGA link isn't in the shared folder")

        def relative_folder(node: dict) -> Optional[str]:
            """Folder path of ``node`` below ``start``; None if it isn't inside it."""
            parts: list[str] = []
            seen = set()
            parent = node.get("p")
            while parent and parent not in seen:
                if parent == start["h"]:
                    return "/".join(reversed(parts))
                seen.add(parent)
                parent_node = by_handle.get(parent)
                if parent_node is None:
                    return None
                parts.append(names.get(parent, parent))
                parent = parent_node.get("p")
            return None

        if start.get("t") == 0:
            selected = [(start, "")]
        else:
            selected = []
            for node in nodes:
                if node.get("t") != 0:
                    continue
                folder = relative_folder(node)
                if folder is not None:
                    selected.append((node, folder))

        undecryptable = 0
        files: list[RemoteFile] = []
        for node, folder in selected:
            handle = node["h"]
            if handle not in keys:
                undecryptable += 1
                continue
            files.append(self._remote(
                names[handle], node.get("s"), keys[handle], folder,
                self._folder_url_getter(job, folder_id, handle)))
        if undecryptable:
            job.progress.note(f"{undecryptable} MEGA file(s) could not be decrypted and were skipped")
        files.sort(key=lambda f: natural_key(f"{f.folder}/{f.name}"))
        title = names.get(start["h"]) if start.get("t") == 1 else None
        return Resolved(files=files, title=title)

    def _folder_url_getter(self, job: Job, folder_id: str, handle: str):
        async def get_url() -> str:
            info = await self.api(job.http, {"a": "g", "g": 1, "n": handle}, folder=folder_id)
            return _download_url(info)

        return get_url


def _safe_b64(text: str) -> bytes:
    try:
        return b64url_decode(text or "")
    except (binascii.Error, ValueError):
        return b""


def _download_url(info: dict) -> str:
    url = info.get("g")
    if isinstance(url, list):  # some API versions return a list of URLs
        url = url[0] if url else None
    if not url or not isinstance(url, str):
        if info.get("tl") or info.get("efq"):
            raise FatalSourceError(QUOTA_MESSAGE)
        raise SourceError("MEGA didn't provide a download link for this file (it may be unavailable)")
    return url
