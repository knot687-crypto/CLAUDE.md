"""The Discord client: commands, link detection and access control."""

from __future__ import annotations

import asyncio
import dataclasses
import contextlib
import logging
import shutil
import time
from typing import Any, Optional

import discord
from discord import app_commands
from discord.ext import commands

from . import __version__, tools
from .config import Settings
from .http import create_session
from .jobs import JobManager, JobOptions
from .media import has_ffmpeg
from .sources import SUPPORTED_SITES, is_file_host_link
from .utils import extract_urls, human_duration, human_size, truncate

log = logging.getLogger(__name__)

INVITE_PERMISSIONS = discord.Permissions(
    view_channel=True, send_messages=True, send_messages_in_threads=True,
    create_public_threads=True, embed_links=True, attach_files=True,
    read_message_history=True, add_reactions=True,
)


def invite_url(client_id: int) -> str:
    return discord.utils.oauth_url(client_id, permissions=INVITE_PERMISSIONS,
                                   scopes=("bot", "applications.commands"))


def help_text(settings: Settings) -> str:
    prefix = settings.command_prefix
    auto = {
        "supported": "Paste a link from a supported file host and I'll download it automatically.",
        "all": "Paste any link and I'll try to download it automatically.",
        "off": "Automatic link detection is off - use a command or mention me.",
    }[settings.auto_download]
    sites = "\n".join(f"• **{name}** - {detail}" for name, detail in SUPPORTED_SITES)
    return (
        "**How to use me**\n"
        f"• {auto}\n"
        "• `/download links:<link>` - options: `media_only`, `spoiler`\n"
        "• Right-click a message → **Apps** → **Download links**\n"
        f"• `{prefix}dl <link> [more links] [--media-only] [--spoiler]`\n"
        f"• `/cancel` or the 🛑 button · `/queue` to see what's running\n\n"
        f"**Supported sites**\n{sites}"
    )


class Access:
    """Who may use the bot, and where."""

    def __init__(self, bot: DownloaderBot):
        self.bot = bot

    @property
    def settings(self) -> Settings:
        return self.bot.settings

    def channel_allowed(self, channel: Any) -> bool:
        if channel is None:
            return False
        if getattr(channel, "guild", None) is None:  # DM
            return self.settings.allow_dms
        allowed = self.settings.allowed_channel_ids
        if not allowed:
            return True
        ids = {getattr(channel, "id", None), getattr(channel, "parent_id", None),
               getattr(channel, "category_id", None)}
        parent = getattr(channel, "parent", None)
        if parent is not None:
            ids.add(getattr(parent, "category_id", None))
        return bool(ids & allowed)

    async def user_allowed(self, user: Any) -> bool:
        settings = self.settings
        with contextlib.suppress(Exception):
            if await self.bot.is_owner(user):
                return True
        if not settings.allowed_user_ids and not settings.allowed_role_ids:
            return True
        if user.id in settings.allowed_user_ids:
            return True
        role_ids = {role.id for role in getattr(user, "roles", [])}
        return bool(role_ids & settings.allowed_role_ids)

    async def check(self, user: Any, channel: Any) -> Optional[str]:
        """``None`` if allowed, otherwise the reason to show."""
        if not self.channel_allowed(channel):
            if getattr(channel, "guild", None) is None:
                return "Downloads in DMs are turned off."
            return "I don't take downloads in this channel."
        if not await self.user_allowed(user):
            return "You're not allowed to use this bot."
        return None


def missing_permissions(channel: Any, me: Any) -> list[str]:
    if getattr(channel, "guild", None) is None or not hasattr(channel, "permissions_for"):
        return []
    perms = channel.permissions_for(me)
    needed = {"view_channel": "View Channel", "attach_files": "Attach Files",
              "embed_links": "Embed Links"}
    if isinstance(channel, discord.Thread):
        needed["send_messages_in_threads"] = "Send Messages in Threads"
    else:
        needed["send_messages"] = "Send Messages"
    return [label for attr, label in needed.items() if not getattr(perms, attr, False)]


def parse_flags(text: str) -> tuple[str, bool, bool]:
    media_only = spoiler = False
    kept = []
    for word in text.split():
        lowered = word.lower()
        if lowered in ("--media-only", "--media", "-m"):
            media_only = True
        elif lowered in ("--spoiler", "-s"):
            spoiler = True
        else:
            kept.append(word)
    return " ".join(kept), media_only, spoiler


class DownloaderBot(commands.Bot):
    def __init__(self, settings: Settings, *, message_content: bool = True):
        intents = discord.Intents.default()
        intents.message_content = message_content
        super().__init__(
            command_prefix=commands.when_mentioned_or(settings.command_prefix),
            intents=intents,
            help_command=None,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, replied_user=False),
            activity=discord.Activity(type=discord.ActivityType.watching, name="for links · /download"),
        )
        self.settings = settings
        self.message_content_enabled = message_content
        self.session = None
        self.jobs = JobManager(self, settings)
        self.access = Access(self)
        self.learned_limits: dict[int, int] = {}
        self.started_at = time.monotonic()

    def apply_settings(self, **changes: Any) -> Settings:
        """Change settings while running. New downloads use them right away."""
        self.settings = dataclasses.replace(self.settings, **changes)
        self.jobs.settings = self.settings
        return self.settings

    async def setup_hook(self) -> None:
        self.session = create_session(self.settings)
        await self.add_cog(DownloaderCog(self))
        await self.sync_commands()

    async def sync_commands(self) -> None:
        try:
            if self.settings.guild_ids:
                for guild_id in self.settings.guild_ids:
                    guild = discord.Object(id=guild_id)
                    self.tree.copy_global_to(guild=guild)
                    synced = await self.tree.sync(guild=guild)
                    log.info("Registered %d slash commands in server %s", len(synced), guild_id)
            else:
                synced = await self.tree.sync()
                log.info("Registered %d slash commands globally (new commands can take a few "
                         "minutes to appear; set GUILD_ID for instant updates)", len(synced))
        except discord.HTTPException as exc:
            log.warning("Could not register slash commands: %s", exc)

    async def on_ready(self) -> None:
        assert self.user is not None
        log.info("Logged in as %s (ID %s) in %d server(s)", self.user, self.user.id, len(self.guilds))
        log.info("Invite link: %s", invite_url(self.user.id))
        if not self.guilds:
            log.warning("The bot isn't in any server yet - open the invite link above to add it.")
        if not self.message_content_enabled:
            log.warning("Running without the Message Content intent: automatic link detection and "
                        "%sdl only work in DMs or when the bot is mentioned. Slash commands work.",
                        self.settings.command_prefix)
        if not has_ffmpeg(self.settings):
            log.warning("ffmpeg was not found - videos that are too big for Discord can't be "
                        "compressed. Install ffmpeg (see README).")

    async def close(self) -> None:
        await self.jobs.shutdown()
        if self.session is not None:
            await self.session.close()
        await super().close()


class DownloaderCog(commands.Cog):
    def __init__(self, bot: DownloaderBot):
        self.bot = bot
        self.context_menu = app_commands.ContextMenu(name="Download links",
                                                     callback=self.download_from_message)
        bot.tree.add_command(self.context_menu)

    @property
    def settings(self) -> Settings:
        return self.bot.settings

    async def cog_unload(self) -> None:
        self.bot.tree.remove_command(self.context_menu.name, type=self.context_menu.type)

    # --------------------------------------------------------------- settings

    @app_commands.command(name="settings", description="(Owner) See or change how the bot works")
    @app_commands.describe(
        large_files="Files too big for Discord: skip them, or post them as playable links",
        auto_download="Which pasted links are downloaded automatically",
        media_only="Only post images and videos",
        spoiler="Post files as spoilers",
        output_channel="Post every download in this channel",
        post_where_requested="Post downloads in the channel where the link was sent again",
    )
    @app_commands.choices(
        large_files=[
            app_commands.Choice(name="Post as links on catbox.moe - permanent, up to 200 MB "
                                     "(bigger: Litterbox, 72h)", value="catbox"),
            app_commands.Choice(name="Post as links on Litterbox - kept 72 hours, up to 1 GB",
                                value="litterbox"),
            app_commands.Choice(name="Skip them", value="none"),
        ],
        auto_download=[
            app_commands.Choice(name="File-host links (MEGA, Dropbox, Bunkr, ...)", value="supported"),
            app_commands.Choice(name="Every link", value="all"),
            app_commands.Choice(name="Off - only /download", value="off"),
        ],
    )
    async def settings_slash(self, interaction: discord.Interaction,
                             large_files: Optional[app_commands.Choice[str]] = None,
                             auto_download: Optional[app_commands.Choice[str]] = None,
                             media_only: Optional[bool] = None,
                             spoiler: Optional[bool] = None,
                             output_channel: Optional[discord.TextChannel] = None,
                             post_where_requested: Optional[bool] = None) -> None:
        if not await self.bot.is_owner(interaction.user):
            await interaction.response.send_message("Only the bot owner can change settings.",
                                                    ephemeral=True)
            return
        changes: dict[str, Any] = {}
        env: dict[str, str] = {}
        if large_files is not None:
            changes["oversize_fallback"] = env["OVERSIZE_FALLBACK"] = large_files.value
        if auto_download is not None:
            changes["auto_download"] = env["AUTO_DOWNLOAD"] = auto_download.value
        if media_only is not None:
            changes["media_only"] = media_only
            env["MEDIA_ONLY"] = str(media_only).lower()
        if spoiler is not None:
            changes["spoiler_files"] = spoiler
            env["SPOILER_FILES"] = str(spoiler).lower()
        if output_channel is not None:
            changes["output_channel_id"] = output_channel.id
            env["OUTPUT_CHANNEL_ID"] = str(output_channel.id)
        elif post_where_requested:
            changes["output_channel_id"] = None
            env["OUTPUT_CHANNEL_ID"] = ""

        saved = ""
        if changes:
            self.bot.apply_settings(**changes)
            try:
                from .envfile import update_env

                await asyncio.to_thread(update_env, env)
                saved = "✅ Saved - this stays after restarts.\n\n"
            except OSError as exc:
                saved = f"⚠️ Changed for now, but couldn't save it to .env ({exc}).\n\n"
        await interaction.response.send_message(saved + self._settings_text(), ephemeral=True)

    def _settings_text(self) -> str:
        s = self.settings
        large = {
            "catbox": "posted as links on catbox.moe (permanent, up to 200 MB; bigger files on "
                      "Litterbox for 72h)",
            "litterbox": f"posted as links on Litterbox (kept {s.litterbox_expiry}, up to 1 GB)",
            "none": "skipped",
        }[s.oversize_fallback]
        auto = {"supported": "file-host links", "all": "every link", "off": "off"}[s.auto_download]
        where = f"<#{s.output_channel_id}>" if s.output_channel_id else "where the link was sent"
        return (
            "**Current settings**\n"
            f"• Files too big for Discord: {large}\n"
            f"• Automatic downloads: {auto}\n"
            f"• Images and videos only: {'yes' if s.media_only else 'no'}\n"
            f"• Spoilers: {'yes' if s.spoiler_files else 'no'}\n"
            f"• Files are posted: {where}\n"
            f"• Low-resource mode: {'on' if s.low_resources else 'off'}"
        )

    # ------------------------------------------------------------ job starting

    async def start_jobs(self, urls: list[str], user: Any, channel: Any, options: JobOptions, *,
                         reply_to: Optional[discord.Message] = None,
                         interaction: Optional[discord.Interaction] = None) -> Optional[str]:
        """Queue one job per URL. Returns an error message or ``None``."""
        settings = self.settings
        if not urls:
            return "I couldn't find any links in that."
        denied = await self.bot.access.check(user, channel)
        if denied:
            return denied

        target = channel
        if settings.output_channel_id:
            target = self.bot.get_channel(settings.output_channel_id) or channel
        me = getattr(getattr(target, "guild", None), "me", None)
        if me is not None:
            missing = missing_permissions(target, me)
            if missing:
                return (f"I'm missing these permissions in {getattr(target, 'mention', 'that channel')}: "
                        f"{', '.join(missing)}.")

        running = len(self.bot.jobs.jobs_for_user(user.id))
        free = settings.max_jobs_per_user - running
        if free <= 0:
            return (f"You already have {running} downloads queued or running "
                    f"(limit {settings.max_jobs_per_user}). Wait for them or use /cancel.")
        urls = urls[: min(free, settings.max_links_per_message)]

        for url in urls:
            await self.bot.jobs.submit(url, user, channel, options, reply_to=reply_to,
                                       interaction=interaction)
        return None

    async def _from_interaction(self, interaction: discord.Interaction, text: str,
                                media_only: Optional[bool], spoiler: Optional[bool]) -> None:
        options = JobOptions(
            media_only=self.settings.media_only if media_only is None else media_only,
            spoiler=self.settings.spoiler_files if spoiler is None else spoiler,
        )
        try:
            error = await self.start_jobs(extract_urls(text), interaction.user, interaction.channel,
                                          options, interaction=interaction)
        except discord.HTTPException as exc:
            error = f"Discord error: {exc.text or exc}"
        if error:
            if interaction.response.is_done():
                await interaction.followup.send(error, ephemeral=True)
            else:
                await interaction.response.send_message(error, ephemeral=True)

    # ----------------------------------------------------------- slash commands

    @app_commands.command(name="download",
                          description="Download files from MEGA, Dropbox, cloud.mail.ru, Bunkr, "
                                      "Google Drive and more, and post them here")
    @app_commands.describe(links="One or more links, separated by spaces",
                           media_only="Only post images and videos",
                           spoiler="Post the files as spoilers")
    async def download_slash(self, interaction: discord.Interaction, links: str,
                             media_only: Optional[bool] = None,
                             spoiler: Optional[bool] = None) -> None:
        await self._from_interaction(interaction, links, media_only, spoiler)

    async def download_from_message(self, interaction: discord.Interaction,
                                    message: discord.Message) -> None:
        text = message.content or ""
        for embed in message.embeds:
            text += f" {embed.url or ''} {embed.description or ''}"
        await self._from_interaction(interaction, text, None, None)

    @app_commands.command(name="cancel", description="Cancel your downloads (or one job by number)")
    @app_commands.describe(job="Job number from the status message (leave empty to cancel all of yours)")
    async def cancel_slash(self, interaction: discord.Interaction, job: Optional[int] = None) -> None:
        await interaction.response.send_message(
            await self._cancel(interaction.user, interaction.channel, job), ephemeral=True)

    @app_commands.command(name="queue", description="Show the downloads that are running or waiting")
    async def queue_slash(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(self._queue_text(), ephemeral=True)

    @app_commands.command(name="help", description="How to use the downloader and which sites work")
    async def help_slash(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(help_text(self.settings), ephemeral=True)

    @app_commands.command(name="status", description="Bot health: versions, ffmpeg, disk space")
    async def status_slash(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(await self._status_text(), ephemeral=True)

    @app_commands.command(name="update", description="(Owner) Update gallery-dl and yt-dlp")
    async def update_slash(self, interaction: discord.Interaction) -> None:
        if not await self.bot.is_owner(interaction.user):
            await interaction.response.send_message("Only the bot owner can do that.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(await tools.update_tools_async(), ephemeral=True)

    # ---------------------------------------------------------- prefix commands

    @commands.command(name="dl", aliases=["download", "get"])
    async def dl_prefix(self, ctx: commands.Context, *, text: str = "") -> None:
        text, media_only, spoiler = parse_flags(text)
        reference = ctx.message.reference
        if not extract_urls(text) and reference and isinstance(reference.resolved, discord.Message):
            text = reference.resolved.content  # "!dl" as a reply to a message with links
        options = JobOptions(media_only=media_only or self.settings.media_only,
                             spoiler=spoiler or self.settings.spoiler_files)
        error = await self.start_jobs(extract_urls(text), ctx.author, ctx.channel, options,
                                      reply_to=ctx.message)
        if error:
            await ctx.reply(error, mention_author=False)

    @commands.command(name="cancel", aliases=["stop"])
    async def cancel_prefix(self, ctx: commands.Context, job: Optional[int] = None) -> None:
        await ctx.reply(await self._cancel(ctx.author, ctx.channel, job), mention_author=False)

    @commands.command(name="queue", aliases=["jobs"])
    async def queue_prefix(self, ctx: commands.Context) -> None:
        await ctx.reply(self._queue_text(), mention_author=False)

    @commands.command(name="help", aliases=["sites"])
    async def help_prefix(self, ctx: commands.Context) -> None:
        await ctx.reply(help_text(self.settings), mention_author=False)

    @commands.command(name="status")
    async def status_prefix(self, ctx: commands.Context) -> None:
        await ctx.reply(await self._status_text(), mention_author=False)

    @commands.command(name="update")
    @commands.is_owner()
    async def update_prefix(self, ctx: commands.Context) -> None:
        async with ctx.typing():
            result = await tools.update_tools_async()
        await ctx.reply(result, mention_author=False)

    async def cog_command_error(self, ctx: commands.Context, error: commands.CommandError) -> None:
        if isinstance(error, commands.NotOwner):
            await ctx.reply("Only the bot owner can do that.", mention_author=False)
        elif isinstance(error, (commands.BadArgument, commands.UserInputError)):
            await ctx.reply(str(error), mention_author=False)
        else:
            log.error("Command error in %s", ctx.command, exc_info=error)

    # -------------------------------------------------------- link detection

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.webhook_id is not None:
            return
        bot, settings = self.bot, self.settings
        is_dm = message.guild is None
        # Only a real @mention counts, not the automatic ping of a reply to the bot.
        mentioned = bot.user is not None and any(
            tag in message.content for tag in (f"<@{bot.user.id}>", f"<@!{bot.user.id}>"))
        if not (is_dm or mentioned or settings.auto_download != "off"):
            return
        prefixes = await bot.get_prefix(message)
        prefixes = [prefixes] if isinstance(prefixes, str) else prefixes
        if any(message.content.startswith(p) for p in prefixes if p and not p.startswith("<@")):
            return  # it's a command, the command handler takes care of it
        ctx = await bot.get_context(message)
        if ctx.command is not None:
            return

        urls = extract_urls(message.content)
        if not (is_dm or mentioned) and settings.auto_download == "supported":
            urls = [u for u in urls if is_file_host_link(u)]
        if not urls:
            if mentioned and not ctx.valid:
                with contextlib.suppress(discord.HTTPException):
                    await message.reply("Send me a link (or use `/download`). `/help` shows what "
                                        "I can do.", mention_author=False)
            return

        options = JobOptions(media_only=settings.media_only, spoiler=settings.spoiler_files)
        explicit = is_dm or mentioned
        if not explicit and (await bot.access.check(message.author, message.channel)) is not None:
            return  # stay quiet for passive detection
        try:
            error = await self.start_jobs(urls, message.author, message.channel, options,
                                          reply_to=message)
        except discord.HTTPException as exc:
            log.warning("Could not start a download in #%s: %s",
                        getattr(message.channel, "name", "DM"), exc)
            return
        if error and explicit:
            with contextlib.suppress(discord.HTTPException):
                await message.reply(error, mention_author=False)

    # ------------------------------------------------------------- helpers

    async def _cancel(self, user: Any, channel: Any, job_id: Optional[int]) -> str:
        manager = self.bot.jobs
        if job_id is not None:
            job = manager.active.get(job_id)
            if job is None:
                return f"There's no running job #{job_id}."
            if not await manager.can_manage(user, job, channel):
                return "You can only cancel your own downloads."
            manager.cancel(job_id, by=user)
            return f"🛑 Cancelling job #{job_id}."
        mine = manager.jobs_for_user(user.id)
        if not mine:
            return "You have no downloads running."
        for job in mine:
            manager.cancel(job.id, by=user)
        return f"🛑 Cancelling {len(mine)} download(s)."

    def _queue_text(self) -> str:
        jobs = sorted(self.bot.jobs.active.values(), key=lambda j: j.id)
        if not jobs:
            return "Nothing is downloading right now."
        lines = []
        for job in jobs:
            p = job.progress
            where = p.source or job.host
            if job.state == "queued":
                status = f"queued (#{self.bot.jobs.queue_position(job)})"
            else:
                status = f"{p.sent} posted"
                if p.total_files:
                    status += f" of {p.total_files}"
            lines.append(f"**#{job.id}** {where} - {status} - {job.requester_name} "
                         f"({human_duration(job.elapsed)})")
        return truncate("\n".join(lines), 1900)

    async def _status_text(self) -> str:
        settings = self.settings
        versions = await asyncio.to_thread(tools.versions, settings)
        try:
            usage = shutil.disk_usage(settings.download_dir)
            disk = f"{human_size(usage.free)} free"
        except OSError:
            disk = "unknown"
        lines = [
            f"**Downloader bot v{__version__}** · up {human_duration(time.monotonic() - self.bot.started_at)}",
            f"Jobs: {len(self.bot.jobs.active)} active · max {settings.max_concurrent_jobs} at once",
            f"Auto-download: `{settings.auto_download}` · message content intent: "
            f"{'on' if self.bot.message_content_enabled else 'OFF'}",
            f"ffmpeg: {'found' if has_ffmpeg(settings) else 'NOT found (no video compression)'}",
            f"Oversize fallback: `{settings.oversize_fallback}` · disk: {disk}",
            "Versions: " + ", ".join(f"{name} {value or 'missing'}" for name, value in versions.items()),
        ]
        return "\n".join(lines)
