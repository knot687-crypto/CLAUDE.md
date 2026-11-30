"""Write settings into the ``.env`` file (keeping its comments) so they survive restarts."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from .config import env_file_path


def update_env(values: dict[str, str], path: Optional[Path] = None) -> Path:
    from .setup_wizard import TEMPLATE, render_env

    path = path or env_file_path()
    if path.exists():
        template = path.read_text("utf-8")
    else:
        template = TEMPLATE.read_text("utf-8") if TEMPLATE.exists() else None
    path.write_text(render_env(values, template), "utf-8")
    try:
        path.chmod(0o600)  # it contains the bot token
    except OSError:
        pass
    os.environ.update(values)  # keep this process consistent with the file
    return path
