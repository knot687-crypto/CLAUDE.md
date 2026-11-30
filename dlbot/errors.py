"""Exceptions shared across the bot.

Messages of :class:`SourceError` and its subclasses are shown to Discord
users, so they should be short, friendly sentences.
"""


class SourceError(Exception):
    """Downloading from a link failed (message is shown to the user)."""


class FatalSourceError(SourceError):
    """An error that makes every remaining file of the job fail too
    (quota exceeded, disk full, ...), so the job stops immediately."""


class NotHandled(Exception):
    """A source decided it cannot handle a link; the next source is tried."""


class SkipFile(Exception):
    """A single file is skipped (for example because it is too large)."""


class JobCancelled(Exception):
    """The job was cancelled by a user."""
