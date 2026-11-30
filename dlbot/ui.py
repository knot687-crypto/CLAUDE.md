"""Discord status embeds and the Cancel button."""

from __future__ import annotations

import secrets
import urllib.parse
from typing import TYPE_CHECKING, Optional

import discord

from .utils import code_safe, human_duration, human_size, short_url, truncate

if TYPE_CHECKING:
    from .jobs import Job, JobManager

STATE_STYLE = {
    "queued": ("⏳", "Queued", discord.Color.light_grey()),
    "running": ("📥", "Working", discord.Color.blurple()),
    "done": ("✅", "Done", discord.Color.green()),
    "partial": ("⚠️", "Finished with problems", discord.Color.gold()),
    "failed": ("❌", "Failed", discord.Color.red()),
    "cancelled": ("🛑", "Cancelled", discord.Color.dark_grey()),
}


def embed_safe_url(url: str) -> Optional[str]:
    """Discord rejects embeds whose URL isn't plain ASCII, so percent-encode the rest."""
    if not url.lower().startswith(("http://", "https://")):
        return None
    safe = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%~")
    return safe if len(safe) <= 2000 else None


def progress_bar(fraction: float, width: int = 18) -> str:
    fraction = max(0.0, min(1.0, fraction))
    filled = int(round(fraction * width))
    return "█" * filled + "░" * (width - filled)


def build_status_embed(job: Job, queue_position: Optional[int] = None) -> discord.Embed:
    p = job.progress
    emoji, label, color = STATE_STYLE.get(job.state, STATE_STYLE["running"])
    source = p.source or job.host or "link"
    embed = discord.Embed(title=truncate(f"{emoji} {label} · {source}", 256), color=color)
    link = embed_safe_url(job.url)
    if link:
        embed.url = link

    lines: list[str] = []
    if p.title:
        count = f" · {p.total_files} files" if p.total_files and p.total_files > 1 else ""
        lines.append(f"**{discord.utils.escape_markdown(truncate(p.title, 200))}**{count}")
    else:
        lines.append(f"`{code_safe(short_url(job.url))}`")

    if job.state == "queued":
        lines.append(f"⏳ Waiting for a free slot (position {queue_position or 1} in the queue)")
    elif job.state == "running":
        lines.append(p.stage)
        if p.file_name:
            counter = (f"**{p.file_index}/{p.total_files}** · "
                       if p.total_files and p.total_files > 1 and p.file_index else "")
            lines.append(f"{counter}`{code_safe(truncate(p.file_name, 120))}`")
            if p.file_total:
                fraction = p.file_done / p.file_total if p.file_total else 0
                lines.append(f"`{progress_bar(fraction)}` {fraction * 100:.0f}%")
            stats = []
            if p.file_done or p.file_total:
                stats.append(human_size(p.file_done)
                             + (f" / {human_size(p.file_total)}" if p.file_total else ""))
            speed = p.speed
            if speed:
                stats.append(f"{human_size(speed)}/s")
            eta = p.eta
            if eta is not None:
                stats.append(f"{human_duration(eta)} left")
            if stats:
                lines.append(" · ".join(stats))
    else:
        if job.error:
            lines.append(f"**{'Stopped' if job.state == 'partial' else 'Error'}:** {truncate(job.error, 1500)}")
        if job.state == "cancelled" and job.cancelled_by:
            lines.append(f"Cancelled by {job.cancelled_by}")
        if job.state in ("done", "partial") and not p.sent and not p.links:
            lines.append("Nothing was posted.")

    embed.description = truncate("\n".join(lines), 4000)

    embed.add_field(name="Posted", value=f"{p.sent} file(s) · {human_size(p.sent_bytes)}")
    if p.links:
        embed.add_field(name="Links", value=str(p.links))
    if p.skipped:
        embed.add_field(name="Skipped", value=str(p.skipped))
    if p.failed:
        embed.add_field(name="Failed", value=str(p.failed))
    if p.notes:
        shown = p.notes[-8:]
        more = len(p.notes) - len(shown)
        text = "\n".join(f"• {truncate(n, 300)}" for n in shown)
        if more > 0:
            text = f"…{more} earlier note(s)\n" + text
        embed.add_field(name="Notes", value=truncate(text, 1024), inline=False)

    footer = f"Job #{job.id} · {job.requester_name} · {human_duration(job.elapsed)}"
    target = job.target_mention
    if target and job.state in ("running", "done", "partial"):
        footer += f" · files go to {target}"
    embed.set_footer(text=truncate(footer, 2048))
    return embed


class CancelView(discord.ui.View):
    """A single "Cancel" button attached to a job's status message."""

    def __init__(self, job: Job, manager: JobManager):
        super().__init__(timeout=None)
        self.job = job
        self.manager = manager
        button: discord.ui.Button = discord.ui.Button(
            label="Cancel", emoji="🛑", style=discord.ButtonStyle.danger,
            custom_id=f"dlbot:cancel:{job.id}:{secrets.token_hex(4)}")
        button.callback = self._on_cancel  # type: ignore[method-assign]
        self.add_item(button)

    async def _on_cancel(self, interaction: discord.Interaction) -> None:
        if not await self.manager.can_manage(interaction.user, self.job, interaction.channel):
            await interaction.response.send_message(
                "Only the person who started this download (or a moderator) can cancel it.",
                ephemeral=True)
            return
        cancelled = self.manager.cancel(self.job.id, by=interaction.user)
        await interaction.response.send_message(
            f"🛑 Cancelling job #{self.job.id}…" if cancelled else "That job has already finished.",
            ephemeral=True)
