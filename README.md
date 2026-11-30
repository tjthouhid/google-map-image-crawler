# Google Maps Image Crawler

Download the photos of any list of places from Google Maps to your computer:
restaurants, shops, landmarks, anything with a Maps page. Give it Google Maps
links or plain names/addresses, and it opens each place in a real browser,
slowly, and saves its photos into one folder per place.

There are two ways to use it:

- **Web UI**: a local page where you paste links, press Start, and watch progress with photo thumbnails.
- **Command line**: one command for a list in a text file.

![The web UI: import panel on the left, finished places with their photos on the right](docs/images/web-ui.png)

<sub>Thumbnails are blurred in this screenshot. In the app they show the real photos.</sub>

## Contents

- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Install](#install)
- [Use the web UI](#use-the-web-ui)
- [Use the command line](#use-the-command-line)
- [What you get](#what-you-get)
- [Avoiding blocks](#avoiding-blocks)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [Legal note](#legal-note)

## How it works

```mermaid
flowchart LR
    A["Your list<br/>links or names"] --> B["Queue"]
    B --> C["Chromium browser<br/>opens the place on Google Maps"]
    C --> D["Opens the photo gallery<br/>and collects photo links"]
    D --> E["Downloads each photo<br/>at full size"]
    E --> F["photos/&lt;place&gt;/001.jpg ..."]
    E --> G["photos/state.json<br/>progress, so it can resume"]
    G -. "random pause 8-18 s" .-> B
```

Each input line can be any of these:

| Input | Example |
|---|---|
| Full Google Maps link | `https://www.google.com/maps/place/Print+Island/@40.84,-73.84,17z/data=...` |
| Short share link | `https://maps.app.goo.gl/AbC123` |
| Name and area | `Dishoom Shoreditch, London` |
| Address | `10 Downing Street, London` |

If a name matches several places, the first search result is used. A full
link is the most precise.

## Requirements

- **Python 3.10 or newer.** Check with `python3 --version` (macOS/Linux) or `py --version` (Windows).
  Get it from [python.org](https://www.python.org/downloads/) if needed. On Windows, tick
  **Add python.exe to PATH** in the installer.
- **Git** (optional) to clone the repo. You can also download it as a ZIP from GitHub.
- About 400 MB of disk space for the Chromium browser Playwright installs.
- A normal home internet connection. VPNs and cloud servers get blocked much faster.

## Install

Run these once.

### 1. Get the code

```bash
git clone https://github.com/tjthouhid/google-map-image-crawler.git
cd google-map-image-crawler
```

No Git? On the GitHub page click **Code → Download ZIP**, unzip it, and open a
terminal in that folder.

### 2. Create a virtual environment and install

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

**Windows (PowerShell)**

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

If PowerShell refuses to run the activate script, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then try again.

When the environment is active your prompt starts with `(.venv)`. Activate it
again (the `source` / `Activate.ps1` line) every time you open a new terminal.

## Use the web UI

### 1. Start the server

```bash
python web_app.py
```

Your browser opens **http://127.0.0.1:8811**. Leave the terminal open while you
use the page. Press `Ctrl+C` in the terminal to quit.

### 2. Add your places

![Import panel with pasted links](docs/images/import.png)

Paste links or names into **Import places**, one per line, then click
**Add to queue**. You can also drag a `.txt` or `.csv` file onto the dashed box
(for a CSV, the first column is used).

- Lines starting with `#` are ignored, and duplicates are skipped.
- Places already downloaded are skipped unless you tick **Re-download places already done**.

### 3. Press Start

A Chromium window opens and works through the queue. You don't need to touch
it. The page updates every couple of seconds:

| You see | Meaning |
|---|---|
| **Working** (blue) | being processed now |
| **Done · 8** (green) | 8 photos saved; thumbnails appear under it |
| **No photos** (yellow) | the place was found but has no photos |
| **Failed** (red) | the place couldn't be opened; the reason is shown, click **Retry** |
| **CAPTCHA** (blue) | Google asked "are you a robot"; see [Avoiding blocks](#avoiding-blocks) |

The header shows what it is doing and the countdown to the next place. Click a
thumbnail to see it full size. **Open** shows the place on Google Maps.

**Stop** finishes the current step and pauses the queue. Press **Start** again
to continue. You can also close everything and come back later: finished
places are remembered.

### Settings

| Setting | Default | What it does |
|---|---|---|
| Photos per place | 8 | how many photos to save for each place |
| Min / max pause between places | 8 / 18 s | random wait between places |
| Long break every N places | 10 | an extra 60-150 s break every N places (0 = off) |
| Photo size | 2048 px | longest side of each saved photo |
| Hide browser window | off | run without a visible window (gets blocked more often) |

Settings apply when you press **Start**.

To use another port: `python web_app.py --port 9000`.

## Use the command line

Put one place per line in a text file:

```bash
cp urls.example.txt urls.txt      # Windows: copy urls.example.txt urls.txt
```

```text
# urls.txt
https://www.google.com/maps/place/Print+Island/@40.8434459,-73.8447823,17z/data=...
Dishoom Shoreditch, London
10 Downing Street, London
```

Try the first 3 places, then run the whole list:

```bash
python maps_photos.py urls.txt --limit 3
python maps_photos.py urls.txt
```

Output looks like this:

```text
3 inputs, 0 already done, 3 to go.
[1/3] Dishoom Shoreditch, London
  saved 8 photos -> Dishoom Shoreditch
[2/3] 10 Downing Street, London
  saved 8 photos -> 10 Downing St
[3/3] https://www.google.com/maps/place/Print+Island/...
  saved 8 photos -> Print Island

Finished. {'done': 3}
```

Press `Ctrl+C` any time. Run the same command again and it picks up where it
stopped: finished places are skipped, and failed ones are retried.

### Options

| Option | Default | Meaning |
|---|---|---|
| `--max-photos N` | 8 | photos per place |
| `--size PX` | 2048 | longest side in pixels |
| `--min-delay` / `--max-delay` | 8 / 18 | seconds between places |
| `--long-every N` | 10 | extra long pause every N places (0 = off) |
| `--long-min` / `--long-max` | 60 / 150 | length of that long pause, in seconds |
| `--max-blocks N` | 3 | stop after this many CAPTCHAs in a row |
| `--headless` | off | hide the browser window (more likely to be blocked) |
| `--limit N` | all | only process the first N inputs |
| `--out DIR` | `photos` | output folder |
| `--debug` | off | save a screenshot to `photos/_debug/` when a place fails |

## What you get

```text
photos/
├── Dishoom_Shoreditch-1a2b3c/
│   ├── 001.jpg
│   ├── 002.jpg
│   ├── ...
│   └── source.txt        # input, place name, Maps URL, photo count
├── Print_Island-9f8e7d/
│   └── ...
└── state.json            # progress for resume (shared by the CLI and web UI)
```

The 6-character suffix keeps folders unique when two places have the same name.
To start over completely, delete `photos/state.json`.

## Avoiding blocks

Google limits automated traffic. The tool is slow on purpose:

- It waits a random 8-18 s between places, plus a 60-150 s break every 10
  places. 100 places take roughly 40-60 minutes.
- It uses a visible browser with a saved profile (`.browser-profile/`), which
  looks more like a normal visitor than a hidden one.
- If Google shows a CAPTCHA, it waits 10 minutes (then 20, 40 ...) and retries.
  With the browser window visible you can **solve the CAPTCHA yourself** and it
  continues right away.
- After 3 CAPTCHAs in a row it stops instead of making the block worse. Wait a
  few hours or switch networks, then start again.

No setting can guarantee you won't be blocked. For long lists, raise the
pauses.

## Troubleshooting

| Problem | Fix |
|---|---|
| `Playwright is not installed` | Activate the environment (`(.venv)` in the prompt), then `pip install -r requirements.txt` and `playwright install chromium`. |
| `Port 8811 is already in use` | The UI is probably already running: open http://127.0.0.1:8811. Or start on another port with `--port 8812`. |
| `NoPlaceError: page never showed a place` | The link or name didn't lead to a place. Open it in your own browser to check, or use the full link from Maps' **Share** button. Run with `--debug --limit 1` to save a screenshot. |
| A place shows **No photos** | The place has no photos on Maps, or Google changed the page layout (see below). |
| Everything suddenly fails | Google may have changed the Maps page. The selectors to update are `GALLERY_SELECTORS` and `COLLECT_JS` in `maps_photos.py`. |
| Constant CAPTCHAs | Stop for a few hours, turn off any VPN, and raise the pauses. |

## Development

```text
core.py          pure helpers: input parsing, URLs, rate limiter, progress file (unit-tested)
maps_photos.py   Playwright page logic and the command-line tool
web_app.py       local web server (stdlib only) and the single worker thread
web/index.html   the web UI
test_core.py     unit tests for core.py
```

```bash
pip install -r requirements-dev.txt
python -m unittest test_core     # tests, no browser needed
ruff check . && ruff format --check .
```

The engineering and design rules for contributors are in
[docs/PROJECT-PROFILE.md](docs/PROJECT-PROFILE.md) and [DESIGN.md](DESIGN.md).

## Legal note

Scraping Google Maps is against Google's Terms of Service, and each photo is
copyrighted by whoever uploaded it. Use this for personal reference at a
modest volume, and don't republish the photos without permission. You are
responsible for how you use it.
