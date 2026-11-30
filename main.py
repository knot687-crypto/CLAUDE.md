"""Starts the bot - the same as running ``python -m dlbot``.

Hosting panels such as WispByte or Pterodactyl run a ``.py`` file: point them at this one.
"""

import sys

from dlbot.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
