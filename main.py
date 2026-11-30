"""Starts the bot - the same as running ``python -m dlbot``.

Hosting panels such as WispByte or Pterodactyl run a ``.py`` file: point them at this one.
If the bot's Python packages are missing (for example because the panel didn't install
``requirements.txt``), they are installed automatically on the first start.
"""

import importlib
import site
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# import name -> pip package (see requirements.txt)
REQUIRED = {
    "discord": "discord.py",
    "aiohttp": "aiohttp",
    "Crypto": "pycryptodome",
    "dotenv": "python-dotenv",
    "PIL": "Pillow",
    "gallery_dl": "gallery-dl",
    "yt_dlp": "yt-dlp",
}


def missing_packages() -> list:
    missing = []
    for module, package in REQUIRED.items():
        try:
            importlib.import_module(module)
        except ImportError:
            missing.append(package)
    return missing


def install_requirements() -> None:
    print("Installing the bot's Python packages (first start only, this takes a minute)...",
          flush=True)
    command = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
               "--no-input", "--no-cache-dir", "-r", str(HERE / "requirements.txt")]
    if subprocess.run(command).returncode != 0:
        subprocess.run(command + ["--user"])  # no admin rights: install for this user only
    # A user install may have created a folder that isn't on sys.path yet.
    site.addsitedir(site.getusersitepackages())
    importlib.invalidate_caches()


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    if missing_packages():
        install_requirements()
        still_missing = missing_packages()
        if still_missing:
            print("Could not install: " + ", ".join(still_missing) + ". Install them with: "
                  "pip install -r requirements.txt", file=sys.stderr)
            sys.exit(1)

    from dlbot.__main__ import main

    sys.exit(main())
