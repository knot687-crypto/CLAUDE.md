# Discord Downloader Bot

Send the bot a link from **MEGA, Dropbox, cloud.mail.ru, Bunkr, Google Drive** (and
many other sites). It downloads the files, including whole folders and albums, and
posts the images and videos straight into your Discord channel.

```
you:  https://mega.nz/folder/AbCdEf#key...
bot:  📥 Working · MEGA folder
      Holiday 2024 · 24 files
      ⬇️ Downloading… 5/24 · IMG_0042.mp4
      ████████░░░░░░░░░░ 45% · 54.0 MB / 120.0 MB · 12.3 MB/s · 6s left     [🛑 Cancel]
bot:  📁 Holiday 2024   [10 images]
bot:  📁 Holiday 2024   [IMG_0042.mp4 · compressed from 120.0 MB]
      ...
bot:  ✅ Done · 24 files posted
```

## Features

- **Supported sites**

  | Site | What works |
  |---|---|
  | MEGA (mega.nz) | files and folders, including sub-folder links and old `#!` / `#F!` links |
  | Dropbox | files and folders (folders are downloaded as a ZIP and unpacked) |
  | cloud.mail.ru | files and folders, including sub-folders |
  | Google Drive | public files and folders |
  | Bunkr | albums and single files (via [gallery-dl](https://github.com/mikf/gallery-dl)) |
  | Gofile, Pixeldrain, Cyberdrop, Catbox, Imgur, Erome, RedGIFs, Reddit, X/Twitter… | via gallery-dl (hundreds of sites) |
  | YouTube, TikTok, Instagram, Vimeo… | via [yt-dlp](https://github.com/yt-dlp/yt-dlp) (thousands of sites) |
  | Direct links | any link that points straight to a file |

- **Ways to start a download:** just paste a link, use `/download`, right-click a
  message → *Apps* → *Download links*, or type `!dl <link>`.
- **Fits Discord's upload limit** (10 MB, or 50/100 MB on boosted servers):
  - Videos that are too big are compressed with ffmpeg.
  - Large images are shrunk.
  - MKV/AVI/WMV are converted to MP4 so they play inside Discord.
  - ZIP files are unpacked.
- **Live progress message** with a progress bar, speed, time left and a 🛑 Cancel button.
- **Up to 10 files per message.** Files appear as they finish, and each is deleted
  from disk right after it's posted, so big folders don't fill the disk.
- **Access control:** limit the bot to certain users, roles or channels.
- Queue with per-user limits, optional threads, spoilers, and "images and videos
  only" mode.
- **Keeps working when sites change:** gallery-dl and yt-dlp update themselves every
  time the bot starts.

---

## Setup

You need about 10 minutes. There are four steps: create the bot in Discord,
install, invite it, start it.

### Step 1: Create the bot in Discord

1. Open the **[Discord Developer Portal](https://discord.com/developers/applications)**
   and click **New Application**. Give it a name, e.g. *Downloader*.
2. Open the **Bot** page in the menu on the left:
   - Click **Reset Token**, then **Copy**. This is your **bot token**. Keep it
     secret: anyone who has it controls your bot.
   - Scroll down to **Privileged Gateway Intents** and turn on **MESSAGE CONTENT
     INTENT**, then click **Save Changes**. The bot needs this to see links you
     paste. Slash commands work without it.
   - Optional: turn off **Public Bot** so nobody else can add your bot to their servers.

### Step 2: Install

**Windows**

1. Install **Python 3.10 or newer** from [python.org](https://www.python.org/downloads/).
   In the installer, tick **"Add python.exe to PATH"**.
2. Install **ffmpeg** (used to compress big videos). Open *PowerShell* and run:
   `winget install --id Gyan.FFmpeg -e`
3. Download this project (green **Code** button → **Download ZIP**) and unzip it.
4. Double-click **`setup.bat`**. It installs everything and asks you a few questions:
   - your bot token,
   - who may use the bot,
   - which links it should download automatically.

**Linux / macOS**

```bash
# Debian/Ubuntu: sudo apt install python3 python3-venv ffmpeg git
# macOS:         brew install python ffmpeg git
git clone <this repository> discord-downloader-bot
cd discord-downloader-bot
./setup.sh
```

**Free hosting on WispByte** (or another Python hosting panel): see
[Free hosting on WispByte](#free-hosting-on-wispbyte) below.

**Docker** (it includes ffmpeg)

```bash
cp .env.example .env    # then open .env and paste your token after DISCORD_TOKEN=
docker compose up -d --build
docker compose logs -f  # shows the invite link
```

### Step 3: Invite the bot to your server

The setup wizard prints an invite link. You can also get it any time with
`python -m dlbot check`, or from the bot's log when it starts. Open the link, pick
your server and click **Authorize**. The link already asks for the permissions the
bot needs: View Channels, Send Messages, Attach Files, Embed Links, Read Message
History, Add Reactions, and creating and posting in threads.

### Step 4: Start the bot

- Windows: double-click **`start.bat`**
- Linux/macOS: `./start.sh`
- Docker: it's already running (`docker compose up -d`)

The bot runs as long as that window is open, or the container is up. To keep it
online 24/7, run it on a server: see [Running 24/7](#running-247).

> Slash commands can take a few minutes to appear the first time. To make them
> appear instantly, put your server ID in `GUILD_ID` in `.env`.

---

## Using the bot

| What | How |
|---|---|
| Download a link | Paste it in a channel (with the default `AUTO_DOWNLOAD=supported`), or `/download links:<link>` |
| Several links at once | `/download links:<link1> <link2>`, or paste them in one message |
| From someone else's message | Right-click the message → **Apps** → **Download links** |
| Text command | `!dl <link> [--media-only] [--spoiler]`, or reply to a message with just `!dl` |
| Only images and videos | `/download links:<link> media_only:True` |
| As spoilers | `/download links:<link> spoiler:True` |
| Cancel | Press 🛑 on the status message, or `/cancel` (all your jobs) / `/cancel job:3` |
| What's running | `/queue` |
| Help and supported sites | `/help` |
| Health check (versions, ffmpeg, disk) | `/status` |
| Update gallery-dl/yt-dlp now (owner only) | `/update` |
| See or change settings from Discord (owner only) | `/settings`, e.g. `/settings large_files:` *catbox* |

You can also send links to the bot in a **private message**, or **@mention** it
together with a link (this works even when auto-download is off).

## Settings

All settings live in **`.env`**. Every option is explained in
[`.env.example`](.env.example). Restart the bot after changing them. The most
useful ones:

| Setting | Default | What it does |
|---|---|---|
| `DISCORD_TOKEN` | – | Your bot token (required) |
| `ALLOWED_USER_IDS` | everyone | Only these users (comma-separated IDs) may use the bot. The owner always can. |
| `ALLOWED_ROLE_IDS` / `ALLOWED_CHANNEL_IDS` | all | Limit the bot to certain roles / channels or categories |
| `AUTO_DOWNLOAD` | `supported` | `supported` = file-host links, `all` = every link, `off` = commands only |
| `OUTPUT_CHANNEL_ID` | – | Post all files in one channel |
| `USE_THREADS` | `false` | Post each download's files in its own thread |
| `MEDIA_ONLY` | `false` | Skip everything that isn't an image or video |
| `OVERSIZE_FALLBACK` | `none` | What to do with files that are still too big, see below |
| `MAX_FILES_PER_JOB` | `300` | Maximum number of files from one link |
| `MAX_CONCURRENT_JOBS` | `2` | Downloads running at the same time |
| `LOW_RESOURCES` | `false` | Gentle settings for small free hosts (512 MB RAM / 1 GB disk) |

To find an ID, turn on *Discord Settings → Advanced → Developer Mode*, then
right-click a user, role or channel and choose **Copy ID**.

### Large files

Discord limits uploads to **10 MB** per file. Servers boosted to level 2 get
**50 MB**, and level 3 gets **100 MB**. The bot detects the limit automatically
and, for files that are too big:

1. **Videos** are re-encoded (two-pass H.264) to just under the limit, at a lower
   resolution if needed. Long videos can't be squeezed into 10 MB at watchable
   quality: below `MIN_VIDEO_BITRATE_KBPS` the bot doesn't try.
2. **Images** are re-encoded and scaled down. Big GIFs become MP4s.
3. Everything else is **skipped**, and the status message says so, unless you turn
   on large-file links with `/settings large_files:` (or `OVERSIZE_FALLBACK` in `.env`):
   - `catbox`: the file is uploaded to catbox.moe and **kept permanently** (up to
     200 MB). Bigger files, or files catbox refuses, go to Litterbox instead.
   - `litterbox`: uploaded to litterbox.catbox.moe, kept for 72 hours (up to 1 GB).

   The bot posts the bare link, so Discord shows a **playable video** (or the
   picture) right in the channel, just like a normal upload. Anyone who has such a
   link can download the file, so only turn this on if that's OK for your files.

### Logins and cookies (optional)

Some sites only work with a login: Instagram, age-restricted videos, private
X/Twitter accounts and so on. Export your browser cookies to a `cookies.txt` file,
using a "Get cookies.txt" browser extension, then set `YTDLP_COOKIES` and/or
`GALLERY_DL_COOKIES` to its path.

---

## Free hosting on WispByte

[WispByte](https://wispbyte.com) has a free plan (512 MB RAM, 1 GB disk) that can run
this bot. You have to log in to WispByte at least once every two weeks to keep it.

1. Create a server and choose **Python** (version 3.10 or newer).
2. In the server's **Startup** settings fill in:

   | Field | Value |
   |---|---|
   | Git Repo Address | `https://github.com/knot687-crypto/CLAUDE.md.git` |
   | Branch | `claude/discord-file-download-bot-uk7rm1` |
   | App py file / startup file | `main.py` |
   | Requirements file | `requirements.txt` |
   | Auto Update | On (gets fixes on every restart) |
   | User Uploaded Files | Off |

   If the files don't show up in **Files**, use **Settings → Reinstall Server**.
3. In **Files** create a file named `.env` containing:

   ```
   DISCORD_TOKEN=paste-your-bot-token-here
   LOW_RESOURCES=true
   ```
4. Press **Start** in the **Console**. The first start takes a few minutes (it installs
   the packages and a bundled ffmpeg). When `Logged in as …` appears, open the
   `Invite link:` printed in the console to add the bot to your server.

With `LOW_RESOURCES=true` the bot runs one download at a time and skips files over
250 MB, so it never fills the small disk. Video compression works, but is slower than
on a PC. These settings work the same on any similar panel (Pterodactyl-based hosts).

## Running 24/7

A home PC works while it's on. For always-on hosting, use a small VPS (any 1 GB
RAM Linux server is enough; video compression is faster with more CPU cores).

**Docker** restarts the bot automatically (`restart: unless-stopped`).

**systemd** (Linux, without Docker). Create `/etc/systemd/system/dlbot.service`:

```ini
[Unit]
Description=Discord downloader bot
After=network-online.target
Wants=network-online.target

[Service]
User=YOUR_LINUX_USER
WorkingDirectory=/home/YOUR_LINUX_USER/discord-downloader-bot
ExecStart=/home/YOUR_LINUX_USER/discord-downloader-bot/.venv/bin/python -m dlbot
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Then: `sudo systemctl daemon-reload && sudo systemctl enable --now dlbot` and
watch the logs with `journalctl -u dlbot -f`.

## Troubleshooting

Start with **`python -m dlbot check`** (Windows: `.venv\Scripts\python -m dlbot check`).
It checks Python, the tools, ffmpeg, disk space, network access and your token,
and prints the invite link.

| Problem | Fix |
|---|---|
| Slash commands don't show up | Wait a few minutes, or set `GUILD_ID`. Make sure you invited the bot with the link from the bot (it includes the `applications.commands` scope). |
| The bot ignores pasted links | Turn on **Message Content Intent** (Step 1). Check `AUTO_DOWNLOAD`, `ALLOWED_CHANNEL_IDS` and `ALLOWED_USER_IDS`. With `AUTO_DOWNLOAD=supported`, only file-host links are picked up: use `/download` for anything else. |
| "I'm missing these permissions…" | Give the bot's role **Send Messages**, **Attach Files** and **Embed Links** in that channel. |
| "Discord rejected the bot token" | The token was reset or copied wrong. Run the setup again (`python -m dlbot setup`). |
| MEGA: "transfer quota exceeded" | MEGA allows free users a few GB per IP address every few hours. Wait and try again. |
| cloud.mail.ru: "refused the download (HTTP 404)" | The link reached its download limit or the file was removed. cloud.mail.ru download tokens are tied to your IP. The bot retries with new tokens, but VPNs/proxies that change IP on every connection can cause this. |
| Bunkr / another site suddenly fails | Sites change often. Restart the bot, or run `/update`: gallery-dl and yt-dlp then get the latest fixes. |
| Videos aren't compressed | The bot installs a bundled ffmpeg on its first start (`AUTO_INSTALL_FFMPEG`). If that failed, install ffmpeg yourself (Step 2) and restart. `/status` shows which ffmpeg is used. |
| YouTube links fail | yt-dlp needs a JavaScript runtime for YouTube: install [Deno](https://deno.com) and restart. |
| "too big for Discord" | See [Large files](#large-files). |

Logs are printed in the console. Set `LOG_FILE=logs/bot.log` to also write them
to a file, and `LOG_LEVEL=DEBUG` for more detail.

## For developers

```bash
pip install -r requirements-dev.txt
pytest                                   # 99 offline tests
DLBOT_LIVE=1 pytest tests/test_live.py   # optional checks against the real sites
```

```
dlbot/
  __main__.py      entry point: run / setup / check
  discord_bot.py   commands, link detection, access control
  jobs.py          queue, cancellation, status message
  pipeline.py      link → download → prepare → upload
  sources/         mega, dropbox, mailru, gdrive, direct, gallerydl, ytdlp
  http.py          streaming downloads with resume and retries
  media.py         ffmpeg/Pillow: compression, conversion, size fitting
  uploader.py      batching and posting to Discord
```

Adding a site: create a `Source` in `dlbot/sources/` (see `gdrive.py` for a small
example) and add it to `NATIVE_SOURCES` in `dlbot/sources/__init__.py`.

## Use responsibly

Only download and share files you have the right to share, and follow Discord's
Terms of Service and your server's rules. Adult content belongs in
age-restricted channels.
