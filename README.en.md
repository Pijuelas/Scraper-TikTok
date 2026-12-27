# Scraper-TikTok → YouTube

[![Checks](https://github.com/Pijuelas/Scraper-TikTok/actions/workflows/ci.yml/badge.svg)](https://github.com/Pijuelas/Scraper-TikTok/actions/workflows/ci.yml)

**Idioma / Language:** [Español](README.md) · English

A pipeline that searches TikTok videos by keyword or by TikTok account, makes
them available for manual curation in a simple web UI, downloads the approved
ones and uploads them to YouTube (with automatic scheduling). Designed to run
unattended on a Raspberry Pi or any Linux machine using systemd timers.

Installation is **native**, using Python and a `venv`: **you do not need Docker
or containers**. If someone prefers Docker, they can set it up separately as an
extra; it is not part of the requirements or the installation flow.

Approving a video is enough for it to enter the download and upload queue:
there is no tag system; the web UI is only for approving, rejecting or leaving
videos pending.

```
Scraper.py  →  Web curation (server.py)  →  Downloader.py  →  subir_youtube.py
(keyword/acct)  (you approve/reject)          (yt-dlp)        (Playwright → YouTube Studio)
```

> **Repository status.** It includes the code, folder layout and parameter
> templates, **but never** cookies, tokens, browser profiles, MP4 videos or
> personal data. The files `Data/<Keyword>.json`, `Data/@<account>.json`,
> `Data/Parametros/config.json` and `Data/Parametros/upload_schedule.json` are
> generated while using the app and are ignored by Git. To install: clone the
> repository, create the `venv`,
> install `requirements.txt` and run `./setup` to configure the system and sign
> in to TikTok and YouTube.

> **AI-assisted installation.** Anyone installing with an AI agent (Claude,
> ChatGPT, Codex, Cursor, OpenCode…) can give it access to this repository and
> ask it to read `SKILL.md`: it contains the step-by-step guide to install,
> configure with safe values, resolve login on headless servers and explain it
> to the user in plain language. The rules for agents contributing code are in
> `AGENTS.md`.

---

## 1. Prerequisites

- Linux with Python 3.10 or newer (tested on Debian 13 “trixie”, aarch64).
  Works in any country and time zone: language and time zone are detected from
  the system.
- Google Chrome / Chromium installed (or let Playwright install its own).
- `ffmpeg` and `ffprobe` in the system `PATH`:
  ```bash
  sudo apt install ffmpeg
  ```
- A TikTok account and a YouTube account.
- (Optional but recommended) A Telegram bot to receive error alerts.

## 2. Installation

No Docker required: everything runs in a Python virtual environment.

```bash
# 1. Clone the repository (or unzip the ZIP and enter the folder)
git clone https://github.com/Pijuelas/Scraper-TikTok.git
cd Scraper-TikTok

# 2. Create the virtual environment and install dependencies
python3 -m venv venv
venv/bin/pip install -r requirements.txt

# 3. Install the browser used by Playwright (scraper and uploader)
venv/bin/python -m playwright install chromium
# If system libraries for Chromium are missing, also run:
venv/bin/python -m playwright install-deps chromium   # asks for sudo

# 4. Configure the system and sign in
./setup
```

### Project structure

```
Scraper-TikTok/
├── setup                    # Initial configuration wizard and automatic login
├── SKILL.md                 # Guide/skill for an AI agent to install the project
├── AGENTS.md                # Project rules for AI agents
├── CONTRIBUTING.md          # Brief guide for contributing and running checks
├── SECURITY.md              # Security policy and credential handling
├── README.md                # Documentation (Spanish)
├── README.en.md             # This documentation (English)
├── LICENSE                  # MIT License
├── .github/workflows/ci.yml # Automatic checks in GitHub Actions
├── config_runtime.py        # Loads Data/Parametros/config.json with defaults
├── i18n.py                  # Language detection and ES/EN translation (console, setup, errors)
├── login_helper.py          # Headed login and remote web/headless login
├── Scraper.py               # Searches TikTok videos by keyword or account
├── Downloader.py            # Downloads approved videos with yt-dlp
├── subir_youtube.py         # Uploads/schedules downloaded videos on YouTube
├── Podador.py               # Prunes JSON files of finished videos
├── server.py                + tiktok-curator.html + Selector.html   (curation web UI)
├── ui_i18n.js               # Shared ES/EN translation for the web pages
├── sw.js / manifest.json / icons/                                    (installable PWA)
├── error_translator.py      + telegram_notifier.py                 (error notifications)
├── run_scraper.sh / run_downloader.sh / run_uploader.sh             (wrappers for systemd)
├── requirements.txt
├── systemd/                 # Units to schedule the 3 stages + the web UI
├── Credenciales/            # Cookies and Telegram config (not versioned)
├── Data/
│   ├── Parametros/
│   │   ├── errores.json            # Error message templates
│   │   ├── config.json             # Central configuration (generated by ./setup; ignored)
│   │   └── upload_schedule.json    # Upload queue (generated by uploader; ignored)
│   ├── <Keyword>.json              # Curation state per keyword (ignored)
│   ├── @<account>.json             # Curation state per account (ignored)
│   └── backups/                    # Automatic backups (ignored)
├── Videos/                  # MP4 files by keyword (ignored)
└── logs/subidas/            # Uploader logs (ignored)
```

## 3. Initial configuration: `./setup`

```bash
./setup            # interactive wizard, section by section and in order
./setup --show     # shows the current configuration as JSON
./setup --relogin  # repeats the wizard and forces TikTok and YouTube login
./setup --help     # help
```

The wizard shows each option with a plain-language explanation and the current
value in brackets: press **Enter** to keep it or type another value. It goes
through the sections in this order:

1. TikTok search.
2. YouTube uploads.
3. Video downloads.
4. Curation web UI.
5. Telegram notifications (optional).

When finished, it saves the configuration to `Data/Parametros/config.json` and
automatically runs TikTok and YouTube login if their sessions are not active
(see [section 4](#4-credentials)). There is no need to export cookies by hand.

### 3.1 TikTok search

| Option | What it means | Default |
|---|---|---|
| **Mode** | `keyword` (search by topic) or `cuenta` (videos published by a TikTok profile). The wizard asks which mode to use first. | `keyword` |
| **Keywords** | Topics or keywords to search on TikTok, separated by commas. Each keyword creates/updates its own `Data/<Keyword>.json`. Only asked in `keyword` mode; kept when switching to `cuenta` mode. There are no preset examples: the wizard asks for the topics you are interested in. | no value (required in `keyword` mode) |
| **Accounts** | TikTok profiles (`@user`, `user` or the `https://www.tiktok.com/@user` URL), separated by commas. Each account creates/updates its own `Data/@user.json`. Only asked in `cuenta` mode; kept when switching to `keyword` mode. | no value (required in `cuenta` mode) |
| **Videos per search / account** | How many videos are saved from each keyword or account (1–500). | `10` |

Account JSON files (`Data/@user.json`) are handled just like keyword JSON files
by the curation web UI, `Downloader.py`, `subir_youtube.py` and `Podador.py`;
no extra configuration is needed.

### 3.2 YouTube uploads

| Option | What it means | Default |
|---|---|---|
| **Videos to upload per week** | Maximum videos uploaded to YouTube in the last 7 days (rolling window). `0` pauses uploads. | `7` |
| **Start time (UTC)** | First upload of the day, in UTC (0–23). The wizard shows what local time that corresponds to on your machine. | `12` |
| **Uploads per day** | How many uploads are allowed each day (1–12). | `1` |
| **Hours between uploads** | How often a video is published within the day (1–12). **Only asked if there is more than one upload per day**; with 1 daily upload it does not apply. The last upload must be before midnight UTC: `start + hours between uploads × (uploads per day − 1) < 24`. | `2` |
| **Scheduling window (days)** | How many days ahead uploads may be scheduled (1–60). | `14` |
| **Attempts per video** | How many times a video that fails to upload is retried (1–10). | `3` |

**Advanced upload settings (optional).** At the end of the schedule block,
the wizard asks “Change advanced upload settings?”. Normally the answer is
**No**: it then automatically sets `Maximum uploads per run` and
`Maximum uploads in 24 h` equal to `Uploads per day`, and leaves `Days to cover
per run` at `1`. If you answer **Yes**, you can adjust these values:

| Option | What it means | Default |
|---|---|---|
| **Days to cover per run (besides today)** | How many days beyond today each run tries to fill (0 = only what is left of today; 1 = today and tomorrow; maximum = scheduling window). With `0` there may be no free slot if today's uploads have already passed. | `1` |
| **Maximum uploads per run** | How many videos the uploader uploads at most each time it runs (0 = pause). **These are not retries:** retries for a video that fails are set in “Attempts per video”. | `1` (or `Uploads per day` in automatic mode) |
| **Maximum uploads in 24 h** | How many videos may have been uploaded at most in the last 24 hours (0 = pause). This is an extra brake separate from “Uploads per day” (fixed schedule) and “Videos to upload per week” (7-day window). | `1` (or `Uploads per day` in automatic mode) |

The advanced block is asked just before **Attempts per video**, which are
retries for a video that fails to upload, not the maximum uploads per run.

**Safe values for a new YouTube channel:** YouTube does not publish a fixed
number of daily uploads; the real headroom depends on the channel's age and
trust and may change. For a newly created channel, the default configuration is
deliberately conservative: **1 upload per day (7/week), 1 per run and 1 in any
24-hour window**, with the first upload at 12:00 UTC. This reduces the risk of
daily limits, reviews or penalties. If the channel already has history and you
want to upload more later, do it gradually with `./setup`; the wizard warns if
you exceed the recommended limits for new channels.

**Relationship between the weekly quota and the schedule grid:**

- The **weekly quota** limits actual YouTube uploads over a rolling 7-day window
  (`videos_por_semana`).
- The **grid** (`hora_inicio_utc`, `slots_por_dia`, `intervalo_horas`) decides
  when uploads may be published. Its maximum capacity is
  `uploads per day × 7` uploads per week.
- If the weekly quota is larger than the grid capacity, the grid wins.
- Example: `7/week` with `1` upload/day at `12:00 UTC` = 1 upload per day.
  For more later, `35/week` with `5` uploads/day every `2 h` from `12 UTC`
  = 5 uploads per day.
- A `0` in the weekly quota, maximum per run or maximum in 24 h pauses uploads.

### 3.3 Video downloads

| Option | What it means | Default |
|---|---|---|
| **Download attempts** | How many times a video that fails to download is retried (1–20). | `5` |

### 3.4 Curation web UI

| Option | What it means | Default |
|---|---|---|
| **Web port** | Port to open the curation web UI in the browser (1–65535). `server.py` uses it by default unless `--port` is passed. | `8080` |

### 3.5 Telegram notifications (optional)

The wizard asks whether you want to configure or change Telegram. If you do not
configure it, everything works the same except no error alerts are sent. The
data (`bot_token` and `chat_id`) are stored in
`Credenciales/telegram_config.json` with restricted permissions.

### 3.6 Where configuration applies

`Data/Parametros/config.json` is the central configuration and is read by the
project scripts themselves:

- `run_scraper.sh` reads the mode, the active list (keywords or accounts) and
  videos per search or account.
- `run_uploader.sh` and `subir_youtube.py` read the weekly quota, grid and all
  limits.
- `Downloader.py` reads download attempts.
- `server.py` reads the default web port.

Configuration changes do not require editing code. The file is ignored by Git
so each installation has its own.

## 4. Credentials

The repository **does not include cookies or tokens**. Everything sensitive
lives in `Credenciales/`, which is ignored by Git.

### 4.1 TikTok and YouTube cookies (automatic)

When configuration is saved, `./setup` starts login automatically:

- Runs `Scraper.py --login` if TikTok does not have an active session.
- Runs `subir_youtube.py --login` if there are no valid YouTube cookies.
- `./setup --relogin` forces both logins even if a session already exists.

For each service the browser is opened (the system Chrome/Chromium or
Playwright's). Behavior adapts automatically to the machine:

- **Desktop with a visible screen:** a Chrome/Chromium window opens. Sign in
  with your account and press Enter in the terminal.
- **Headless Linux server or SSH:** no graphical setup is needed. The script
  starts Xvfb automatically if installed (or uses Chromium in headless mode if
  not) and starts a small **remote control web page** on port `8765`. The
  terminal prints an address with a secret token, for example:
  `http://<machine-IP>:8765/?token=...`.
  Open it from your phone or another computer on the same Wi-Fi/LAN, tap the
  image to click, type text in the bottom box and press **“✓ Done”**. If the
  server is not reachable from the network (firewall, cloud…), create an SSH
  tunnel from your computer:
  ```bash
  ssh -L 8765:127.0.0.1:8765 user@server
  ```
  and open `http://127.0.0.1:8765/?token=...` with the token shown in the
  terminal. Remote login expires after 30 minutes.

The script extracts the browser cookies, filters them to the corresponding
domain, sorts them and saves them automatically to:

- `Credenciales/tiktok_cookies.json`
- `Credenciales/youtube_cookies.json`

It then shows the status with `Scraper.py --check-login` and
`subir_youtube.py --status`. If you switch accounts or sessions expire, repeat
`./setup --relogin`.

Login can also be run separately, without going through the wizard:

```bash
venv/bin/python Scraper.py --login
venv/bin/python subir_youtube.py --login
venv/bin/python Scraper.py --check-login
```

Optional variables for remote login: `LOGIN_WEB_PORT` (internal port, default
`8765`), `LOGIN_PUBLIC_HOST` (host or IP printed in the URL),
`LOGIN_PUBLIC_PORT` (port shown if there is a proxy/different mapping) and
`LOGIN_FORCE_WEB=1` (always use the web page even if a display exists, useful
with Xvfb).

### 4.2 Telegram notifications (optional)

1. Talk to [@BotFather](https://t.me/BotFather) on Telegram → `/newbot` → copy
   the `bot_token`.
2. Send any message to your new bot and visit in the browser:
   `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` → look for
   `"chat":{"id": ...}`; that number is your `chat_id`.
3. Configure it with `./setup` or by copying the template:
   ```bash
   cp Credenciales/telegram_config.example.json Credenciales/telegram_config.json
   # edit bot_token and chat_id inside that file
   ```

If you do not configure Telegram, the scripts keep working the same: no alert
is sent and a warning is logged.

## 5. Testing each stage manually

```bash
# Show the current configuration
./setup --show

# Scraper: search "gaming" (or the keyword you want) and save to Data/gaming.json
venv/bin/python Scraper.py "gaming" --limit 10 --output Data/gaming.json

# Scraper by account: saves to Data/@user.json (same format as the others)
venv/bin/python Scraper.py --account @user --limit 10

# Curation web UI: uses the configured port (8080 by default)
venv/bin/python server.py
# open http://<server-ip>:8080 and approve/reject videos

# Downloader: downloads everything approved and pending from all Data/*.json
venv/bin/python Downloader.py

# Uploader: uploads/schedules approved videos that are already downloaded
venv/bin/python subir_youtube.py --headed          # first time, to check everything works
venv/bin/python subir_youtube.py --status          # show what is scheduled
```

> **Approval and clean JSON.** Every video with `status: "approved"` that has
> been downloaded enters the upload queue; no tag needs to be checked. New JSON
> files do not store tags (`tags` per video or root `_tags`) or the per-video
> fields `creator_name`, `thumbnail`, `review_date`, `scraped_at` and `notes`.
> If you open an old file in the web UI, those fields are removed when loading
> and when saving or exporting it.

> **Important — YouTube upload limit:** YouTube does not publish a fixed daily
> quota and new channels have less headroom. The default configuration is
> designed for a newly created channel: **1 upload per day**
> (`videos_por_semana=7`, `max_subidas_24h=1`, `slots_por_dia=1`). If the channel
> is new, do not raise the pace abruptly; if YouTube rejects or limits uploads,
> lower the limits or pause for a few days with `./setup`.

## 6. Scheduling with systemd (recommended for production)

```bash
# 1. Replace TU_USUARIO with your real user in the templates
sed -i "s/TU_USUARIO/$USER/g" systemd/*.service

#    If you installed the project outside /home/$USER/Scraper-TikTok,
#    edit WorkingDirectory and ExecStart in systemd/*.service.

chmod +x run_scraper.sh run_downloader.sh run_uploader.sh

# 2. Install the units
sudo cp systemd/*.service systemd/*.timer /etc/systemd/system/
sudo systemctl daemon-reload

# 3. Enable the 3 timers + the curation web UI (always active)
sudo systemctl enable --now tiktok-scraper.timer
sudo systemctl enable --now tiktok-downloader.timer
sudo systemctl enable --now tiktok-uploader.timer
sudo systemctl enable --now tiktok_curator.service
```

Default cadence (the `.timer` files can be edited):

| Stage | When | Unit |
|---|---|---|
| Scraper | every hour | `tiktok-scraper.timer` |
| Downloader | every 3 h (0,3,6,9,12,15,18,21) | `tiktok-downloader.timer` |
| Uploader | 22:00 + 10 min after boot + after each download; according to `config.json` | `tiktok-uploader.timer` |
| Curation web UI | always active, configured port (8080 by default) | `tiktok_curator.service` |

`tiktok-downloader.service` has `OnSuccess=tiktok-uploader.service`, so every
download automatically triggers the uploader. The uploader is idempotent: it
only fills free slots of the configured grid schedule and respects the weekly
quota, the maximum in 24 h and the days to cover per run.

### JSON pruning

`run_uploader.sh` runs `Podador.py --apply` when it finishes. It reduces
finished videos to their minimal form (`rejected` → `{id,status}`;
`approved`+uploaded → `{id,status,uploaded,youtube_url}`) so JSON files do not
grow without limit. Before writing it makes a backup in `Data/backups/`.

### Installable web UI (PWA)

`sw.js`, `manifest.json` and `icons/` let you add the curation web UI to your
phone's home screen. The `/api/*` endpoints always go to the network (never
cached); only the application shell is cached.

## 7. Terminal aliases (optional)

```bash
cat bash_aliases.example >> ~/.bash_aliases   # or paste it into ~/.bashrc
```
This provides:
- `tiktok-scraper-log` / `tiktok-downloader-log` / `tiktok-uploader-log` → live log for each stage.
- `tiktok-timers` → when each timer runs next.

## 8. Error notifications

`error_translator.py` translates any technical error into a clear message using
the templates in `Data/Parametros/errores.json` (text pattern → message +
solution). `telegram_notifier.py` accumulates the errors of a run and sends
them as a single Telegram message at the end. To add a new pattern, add an
entry to the JSON:

```json
{
  "patron": "text to match in the error (case-insensitive)",
  "mensaje": "Clear explanation, may use {error} as placeholder",
  "solucion": "What to do about it",
  "patron_en": "text to match in the error (case-insensitive)",
  "mensaje_en": "Clear explanation, may use {error} as placeholder",
  "solucion_en": "What to do about it"
}
```

The `patron_en`, `mensaje_en` and `solucion_en` fields are optional but
recommended: they let Telegram alerts be sent in English when the system is
configured in English. If they are missing, the Spanish template is used.

More specific patterns must come **before** generic ones in the list (the first
match wins); the `"defecto"` entry is the fallback message and is not matched
as a substring.

## 9. Common problems

- **`yt-dlp: No such file or directory`** → install yt-dlp in the venv
  (`venv/bin/pip install -U "yt-dlp[default]"`), or the process `PATH` does not
  include `venv/bin` (`Downloader.py` already resolves the binary next to the
  interpreter in use, so activating the venv is not required).
- **`Sesión caducada` / `Sin cookies`** → repeat `./setup --relogin` or the
  manual login in section 4.1.
- **No results when scraping an account** → check that the account exists, is
  public and has videos, and that `@user` is spelled correctly. Try `--headed`
  to watch the browser or check the logs; TikTok may change its HTML or show a
  login wall.
- **Remote login does not load on the phone** → check that the phone is on the
  same Wi-Fi/LAN network, that port `8765` is not blocked by the server's
  firewall and use the full URL with `?token=...`. If there is no direct
  access, open an SSH tunnel as explained in section 4.1.
- **`Calendario de subidas completo` / “window full”** → the uploader schedules
  at most the configured `Scheduling window` (14 days by default). Wait for a
  slot to free up or enlarge it with `./setup`.
- **Curation web UI does not load** → check that `tiktok_curator.service` is
  active and that the configured port is not blocked by the firewall.

## 10. Security

- Cookies, tokens and local configuration live in `Credenciales/` and
  `Data/Parametros/`, outside Git. Do not share them in screenshots, logs or
  issues.
- Remote login uses a temporary token in the URL; do not publish it outside
  your network or SSH tunnel, and it expires after 30 minutes.
- If you find a vulnerability, follow `SECURITY.md` instead of opening a public
  issue with sensitive data.

## 11. Contributing

Read `CONTRIBUTING.md` and `AGENTS.md` before submitting changes. The minimum
checks also run in GitHub Actions and can be reproduced locally with:

```bash
python3 -m py_compile config_runtime.py i18n.py error_translator.py telegram_notifier.py login_helper.py Scraper.py Downloader.py subir_youtube.py Podador.py server.py setup
bash -n run_scraper.sh run_downloader.sh run_uploader.sh
node --check ui_i18n.js
python3 -m json.tool Data/Parametros/errores.json > /dev/null
python3 setup --show
python3 -m unittest discover -s tests -v
```

## 12. Language (ES/EN)

The application detects the system and browser language, and lets you switch
the web UI language whenever you want:

- **Console, `./setup`, errors and Telegram alerts:** Spanish is used if the
  system locale starts with `es`; otherwise English is used. To force a
  specific language in scripts and the wizard:
  ```bash
  TIKTOK_LANG=es ./setup --show
  TIKTOK_LANG=en python3 Scraper.py --help
  TIKTOK_LANG=es python3 subir_youtube.py --status
  ```
  `i18n.py` centralizes detection (`idioma_actual()`) and translation
  (`tr(es, en)`). Error templates in `Data/Parametros/errores.json` support the
  optional English fields `patron_en`, `mensaje_en` and `solucion_en`.
- **Web UI (`tiktok-curator.html` and `Selector.html`):** uses the language
  stored in the browser (`localStorage`, key `tikcurator_lang`) or, if no
  preference is stored, the browser language. The `EN` / `ES` button in the
  header switches the language instantly and remembers the choice. `ui_i18n.js`
  contains the shared static texts and exposes `T(es, en)` for dynamic texts.
- **Documentation:** `README.md` is in Spanish and this `README.en.md` is its
  English version. Web and console messages do not depend on the documentation
  language.

## 13. License

Distributed under the MIT License. See `LICENSE`.
