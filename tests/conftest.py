"""Shared test helpers: fake Discord objects and a local HTTP file server."""

from __future__ import annotations

import asyncio
import io
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import aiohttp
import pytest
from aiohttp import web

from dlbot.config import MB, Settings
from dlbot.jobs import Job, JobManager, JobOptions


class FakeMessage:
    def __init__(self, channel: "FakeChannel", content=None, embed=None):
        self.id = len(channel.sent) + 1000
        self.channel = channel
        self.content = content
        self.embed = embed
        self.edits: list[dict] = []

    async def edit(self, **kwargs):
        self.edits.append(kwargs)
        return self

    async def reply(self, content=None, **kwargs):
        return await self.channel.send(content, **kwargs)


class FakeChannel:
    """Records everything the bot sends. ``fail_over`` simulates Discord's 413."""

    def __init__(self, guild=None, fail_over: Optional[int] = None):
        self.id = 4242
        self.name = "downloads"
        self.guild = guild
        self.sent: list[dict] = []
        self.messages: list[FakeMessage] = []
        self.fail_over = fail_over

    async def send(self, content=None, *, files=None, embed=None, view=None,
                   allowed_mentions=None, **_):
        attachments = []
        for file in files or []:
            data = file.fp.read()
            attachments.append((file.filename, data))
        total = sum(len(d) for _, d in attachments)
        if self.fail_over is not None and total > self.fail_over:
            import discord

            response = SimpleNamespace(status=413, reason="Payload Too Large")
            raise discord.HTTPException(response, {"code": 40005, "message": "Request entity too large"})
        self.sent.append({"content": content, "files": attachments, "embed": embed})
        message = FakeMessage(self, content, embed)
        self.messages.append(message)
        return message

    @property
    def file_messages(self):
        return [m for m in self.sent if m["files"]]


class FakeBot:
    def __init__(self, session):
        self.session = session
        self.learned_limits: dict[int, int] = {}

    async def is_owner(self, user):
        return False

    def get_channel(self, _id):
        return None


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    base = Settings(token=None, download_dir=tmp_path / "downloads", auto_update_tools=False,
                    progress_interval=1.0, max_upload_size=None)
    return replace(base, **overrides)


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


@pytest.fixture
async def http_session():
    async with aiohttp.ClientSession(trust_env=False) as session:
        yield session


def make_job(settings: Settings, session, channel=None, *, url="http://example.com/x",
             options: Optional[JobOptions] = None, workdir: Optional[Path] = None) -> Job:
    bot = FakeBot(session)
    manager = JobManager(bot, settings)
    channel = channel or FakeChannel()
    job = Job(1, url, SimpleNamespace(id=7, display_name="tester"), channel,
              options or JobOptions(), manager)
    if workdir is not None:
        workdir.mkdir(parents=True, exist_ok=True)
        job.workdir = workdir
    return job


class FileServer:
    """Tiny HTTP server with Range support and optional connection drops."""

    def __init__(self):
        self.files: dict[str, tuple[bytes, str, dict]] = {}
        self.drop_once: dict[str, int] = {}
        self.slow: dict[str, float] = {}  # seconds to wait between 64 KB chunks
        self.requests: list[tuple[str, Optional[str]]] = []
        self.runner: Optional[web.AppRunner] = None
        self.base = ""

    def add(self, path: str, data: bytes, content_type="application/octet-stream", headers=None):
        self.files[path] = (data, content_type, headers or {})

    async def handler(self, request: web.Request) -> web.StreamResponse:
        path = request.path
        self.requests.append((path, request.headers.get("Range")))
        if path not in self.files:
            return web.Response(status=404, text="not found")
        data, ctype, headers = self.files[path]
        start = 0
        status = 200
        range_header = request.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            start = int(range_header[6:].split("-")[0] or 0)
            status = 206
        body = data[start:]
        response = web.StreamResponse(status=status, headers={
            "Content-Type": ctype, "Content-Length": str(len(body)), **headers,
            **({"Content-Range": f"bytes {start}-{len(data) - 1}/{len(data)}"} if status == 206 else {})})
        await response.prepare(request)
        cut = self.drop_once.pop(path, None)
        if cut is not None:
            await response.write(body[:cut])
            request.transport.close()  # simulate a dropped connection
            return response
        stream = io.BytesIO(body)
        while chunk := stream.read(65536):
            await response.write(chunk)
            if path in self.slow:
                await asyncio.sleep(self.slow[path])
        await response.write_eof()
        return response

    async def start(self):
        app = web.Application()
        app.router.add_route("GET", "/{tail:.*}", self.handler)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
        self.base = f"http://127.0.0.1:{port}"
        return self

    async def close(self):
        if self.runner:
            await self.runner.cleanup()

    def url(self, path: str) -> str:
        return self.base + path


@pytest.fixture
async def file_server():
    server = await FileServer().start()
    yield server
    await server.close()


__all__ = ["FakeChannel", "FakeBot", "FakeMessage", "make_settings", "make_job", "FileServer", "MB"]
