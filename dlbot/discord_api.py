"""Tiny synchronous Discord REST helpers used by the setup wizard and self-check."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional

from . import __version__

API = "https://discord.com/api/v10"
MESSAGE_CONTENT_FLAGS = (1 << 18) | (1 << 19)  # GATEWAY_MESSAGE_CONTENT(_LIMITED)


class DiscordAPIError(Exception):
    pass


def _get(path: str, token: str) -> Any:
    request = urllib.request.Request(API + path, headers={
        "Authorization": f"Bot {token}",
        "User-Agent": f"DiscordBot (https://github.com/Rapptz/discord.py, {__version__})",
    })
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise DiscordAPIError("Discord rejected the token (401 Unauthorized).") from exc
        raise DiscordAPIError(f"Discord answered HTTP {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise DiscordAPIError(f"Could not reach Discord ({exc}).") from exc


def bot_info(token: str) -> dict:
    """``{"id", "username", "application_id", "message_content", "public"}``."""
    user = _get("/users/@me", token)
    info: dict[str, Optional[Any]] = {"id": int(user["id"]), "username": user.get("username"),
                                      "application_id": int(user["id"]), "message_content": None,
                                      "public": None}
    try:
        app = _get("/oauth2/applications/@me", token)
    except DiscordAPIError:
        return info
    info["application_id"] = int(app.get("id", user["id"]))
    info["message_content"] = bool(int(app.get("flags") or 0) & MESSAGE_CONTENT_FLAGS)
    info["public"] = app.get("bot_public")
    return info
