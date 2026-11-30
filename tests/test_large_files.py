"""Files too big for Discord: host choice, playable links, and the /settings command."""

from dataclasses import replace
from types import SimpleNamespace

from dlbot import config, hosts
from dlbot.config import MB
from dlbot.discord_bot import DownloaderBot, DownloaderCog
from dlbot.jobs import JobOptions
from dlbot.models import LinkItem
from dlbot.uploader import Uploader

from .conftest import FakeChannel, make_job


def test_host_choice(settings):
    catbox = replace(settings, oversize_fallback="catbox")
    assert [h.key for h in hosts.hosts_for(catbox, 50 * MB)] == ["catbox", "litterbox"]
    assert [h.key for h in hosts.hosts_for(catbox, 500 * MB)] == ["litterbox"]  # too big for catbox
    assert hosts.hosts_for(catbox, 2000 * MB) == []
    litter = replace(settings, oversize_fallback="litterbox")
    assert [h.key for h in hosts.hosts_for(litter, 50 * MB)] == ["litterbox"]
    assert hosts.hosts_for(settings, 50 * MB) == []  # "none"
    assert hosts.catbox(settings).expires is None and hosts.litterbox(settings).expires == "72h"


async def test_upload_falls_back_to_litterbox(settings, http_session, tmp_path, monkeypatch):
    path = tmp_path / "video.mp4"
    path.write_bytes(b"\0" * 1024)
    tried = []

    async def fake_post(job, host, file_path):
        tried.append(host.key)
        if host.key == "catbox":
            raise hosts.SourceError("HTTP 412: file type not allowed")
        return "https://litter.catbox.moe/abc.mp4"

    monkeypatch.setattr(hosts, "_post", fake_post)
    job = make_job(replace(settings, oversize_fallback="catbox"), http_session, workdir=tmp_path / "w")
    result = await hosts.upload(job, path)
    assert tried == ["catbox", "litterbox"]
    assert result == hosts.Uploaded("https://litter.catbox.moe/abc.mp4", "Litterbox", "72h")


async def test_links_are_posted_so_discord_plays_them(settings, http_session, tmp_path):
    channel = FakeChannel()
    job = make_job(settings, http_session, channel, workdir=tmp_path / "w")
    uploader = Uploader(job)
    await uploader.flush_links([
        LinkItem("clip.mp4", "https://files.catbox.moe/a1b2c3.mp4", 120 * MB, host="catbox.moe"),
        LinkItem("big.mp4", "https://litter.catbox.moe/zz.mp4", 600 * MB, folder="Album",
                 host="Litterbox", expires="72h"),
    ])
    first, second = (m["content"] for m in channel.sent)
    assert first.endswith("\nhttps://files.catbox.moe/a1b2c3.mp4")  # bare URL -> video player
    assert "<https://" not in first and "permanent link" in first and "120.0 MB" in first
    assert second.startswith("📁 Album\n") and "link expires in 72h" in second
    assert job.progress.links == 2

    spoiler_job = make_job(settings, http_session, FakeChannel(), options=JobOptions(spoiler=True),
                           workdir=tmp_path / "w2")
    message = Uploader(spoiler_job).link_message(LinkItem("x.mp4", "https://files.catbox.moe/x.mp4", 1))
    assert message.endswith("\n||https://files.catbox.moe/x.mp4||")


async def test_settings_command_changes_and_saves(settings, tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    (project / ".env").write_text("# keep me\nDISCORD_TOKEN=abc\nOVERSIZE_FALLBACK=none\n")
    monkeypatch.setattr(config, "PROJECT_DIR", project)
    monkeypatch.chdir(tmp_path)

    bot = DownloaderBot(settings)
    cog = DownloaderCog(bot)
    replies = []

    async def is_owner(user):
        return user.id == 1

    async def send_message(text, ephemeral=False):
        replies.append((text, ephemeral))

    bot.is_owner = is_owner  # type: ignore[method-assign]
    interaction = SimpleNamespace(user=SimpleNamespace(id=1),
                                  response=SimpleNamespace(send_message=send_message))
    choice = SimpleNamespace(value="catbox")
    for key in ("OVERSIZE_FALLBACK", "MEDIA_ONLY"):
        monkeypatch.delenv(key, raising=False)
    await cog.settings_slash.callback(cog, interaction, large_files=choice, media_only=True)

    assert bot.settings.oversize_fallback == "catbox" and bot.jobs.settings.media_only is True
    assert cog.settings is bot.settings and bot.access.settings is bot.settings
    saved = (project / ".env").read_text()
    assert saved.startswith("# keep me\nDISCORD_TOKEN=abc\nOVERSIZE_FALLBACK=catbox\n")
    assert "MEDIA_ONLY=true" in saved
    text, ephemeral = replies[-1]
    assert ephemeral and "Saved" in text and "catbox.moe (permanent" in text

    interaction.user = SimpleNamespace(id=2)  # not the owner
    await cog.settings_slash.callback(cog, interaction, large_files=SimpleNamespace(value="none"))
    assert replies[-1][0].startswith("Only the bot owner") and bot.settings.oversize_fallback == "catbox"
    await bot.close()
