"""The Discord client without connecting: commands, access rules, setup helpers."""

from dataclasses import replace
from types import SimpleNamespace

import discord

from dlbot.discord_bot import (
    Access,
    DownloaderBot,
    DownloaderCog,
    help_text,
    invite_url,
    missing_permissions,
    parse_flags,
)
from dlbot.setup_wizard import render_env


async def test_commands_are_registered(settings):
    bot = DownloaderBot(settings)
    await bot.add_cog(DownloaderCog(bot))
    slash = {command.name for command in bot.tree.get_commands(type=discord.AppCommandType.chat_input)}
    assert slash == {"download", "cancel", "queue", "help", "status", "update", "settings"}
    menus = {command.name for command in bot.tree.get_commands(type=discord.AppCommandType.message)}
    assert menus == {"Download links"}
    prefix = {command.name for command in bot.commands}
    assert {"dl", "cancel", "queue", "help", "status", "update"} <= prefix
    assert bot.intents.message_content is True
    download = bot.tree.get_command("download")
    assert [p.name for p in download.parameters] == ["links", "media_only", "spoiler"]
    await bot.close()


async def test_bot_can_start_without_message_content(settings):
    bot = DownloaderBot(settings, message_content=False)
    assert bot.intents.message_content is False
    await bot.close()


class FakeUser(SimpleNamespace):
    pass


async def test_access_rules(settings):
    bot = DownloaderBot(replace(settings, allowed_user_ids=frozenset({1}),
                                allowed_role_ids=frozenset({50}),
                                allowed_channel_ids=frozenset({900})))

    async def not_owner(user):
        return False

    bot.is_owner = not_owner  # type: ignore[method-assign]
    access = Access(bot)
    guild = SimpleNamespace(id=5)
    allowed_channel = SimpleNamespace(id=900, guild=guild)
    thread_in_allowed = SimpleNamespace(id=901, parent_id=900, guild=guild)
    other_channel = SimpleNamespace(id=1000, guild=guild, category_id=None)
    dm = SimpleNamespace(id=77, guild=None)

    assert await access.check(FakeUser(id=1, roles=[]), allowed_channel) is None
    assert await access.check(FakeUser(id=2, roles=[SimpleNamespace(id=50)]), thread_in_allowed) is None
    assert await access.check(FakeUser(id=2, roles=[]), allowed_channel) == "You're not allowed to use this bot."
    assert await access.check(FakeUser(id=1, roles=[]), other_channel) == "I don't take downloads in this channel."
    assert await access.check(FakeUser(id=1), dm) is None
    no_dms = Access(DownloaderBot(replace(settings, allow_dms=False)))
    assert await no_dms.check(FakeUser(id=1), dm) == "Downloads in DMs are turned off."
    await bot.close()


def test_missing_permissions():
    me = object()
    perms = discord.Permissions(view_channel=True, send_messages=True, embed_links=True)
    channel = SimpleNamespace(guild=object(), permissions_for=lambda member: perms)
    assert missing_permissions(channel, me) == ["Attach Files"]
    assert missing_permissions(SimpleNamespace(guild=None), me) == []


def test_flags_and_help(settings):
    assert parse_flags("https://a.com/x --media-only -s") == ("https://a.com/x", True, True)
    assert parse_flags("https://a.com/x") == ("https://a.com/x", False, False)
    text = help_text(settings)
    assert "/download" in text and "MEGA" in text and "cloud.mail.ru" in text and "Bunkr" in text
    assert len(text) < 2000


def test_invite_url():
    url = invite_url(123456789012345678)
    assert "client_id=123456789012345678" in url
    assert "scope=bot+applications.commands" in url
    permissions = int(url.split("permissions=")[1].split("&")[0])
    assert discord.Permissions(permissions).attach_files


def test_render_env_keeps_comments():
    template = "# The token\nDISCORD_TOKEN=\n\n# Users\nALLOWED_USER_IDS=\nOTHER=1\n"
    result = render_env({"DISCORD_TOKEN": "abc.def.ghi", "ALLOWED_USER_IDS": "1,2", "NEW_KEY": "x y"},
                        template)
    assert result == ("# The token\nDISCORD_TOKEN=abc.def.ghi\n\n# Users\nALLOWED_USER_IDS=1,2\nOTHER=1\n"
                      '\nNEW_KEY="x y"\n')
