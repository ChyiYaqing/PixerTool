# PixerTool

English | [中文](README_CN.md)

Upload a photo from macOS or Linux straight to a **G+ Pixer** e-ink photo frame,
without the discontinued mobile app.

The Pixer app was pulled from the app stores, which left the frames unable to
receive new images. PixerTool reimplements the frame's local upload protocol —
recovered from the last published APK — as a single Python script with no
third-party dependencies.

```bash
python3 pixer_upload.py photo.jpg
```

<p align="center">
  <img src="misc/images/pixer-hello.jpg" width="620"
       alt="A G+ Pixer frame displaying an image sent by PixerTool">
</p>

## The device

| | |
| --- | --- |
| Model | G+ Pixer (`com.gigazone.main.pixer`, app "Pixer!") |
| Panel | 7.8", 1872 x 1404, 16 grayscale levels |
| Wi-Fi | 802.11 b/g/n, 1T1R |
| Battery | Li-ion 8000 mAh |
| Regions | CN / US / JP / RU / TW |

A single image is 1,314,144 bytes on the wire. The frame's single-stream
802.11n radio has been measured at about 0.3 MB/s, so roughly four seconds per
upload. The frame acknowledges as soon as it holds the image and redraws its
panel afterwards.

## How it works

The frame runs a plain TCP server on `192.168.1.1:6000` while in direct mode.
An image is sent as a 1872 x 1404 (or 1404 x 1872) buffer of 16 grayscale
levels, two pixels packed per byte, preceded by a short ASCII header:

```text
#file#000801314144imagebin<1314144 bytes><#MOVE#d>
```

By default the image goes through the app's pipeline
exactly: integer Rec. 601 grayscale, a single-row error-diffusion dither
with a divisor of 17, and Java's truncate-toward-zero integer division. Those
steps are reproduced byte-for-byte here and covered by unit tests.

The full wire format is documented in [PROTOCOL.md](PROTOCOL.md).

## How the pieces fit

<p align="center">
  <img src="misc/images/architecture.png" width="900"
       alt="Architecture: a Raspberry Pi runs pixer_web.py, cron jobs for the English, GitHub Trending and Hacker News cards, and pixer_upload.py, which sends every image to the frame over TCP port 6000; a Mac mini provides llama.cpp and an HTTPS proxy to GitHub and Hacker News">
</p>

`pixer_upload.py` is the only part that talks to the frame; everything else
makes an image and hands it over. On its own it runs from any Mac or Linux
computer. The setup above adds a small always-on computer, here a Raspberry Pi
3B+:

- `pixer_web.py` starts at boot, so phones on the same Wi-Fi can send photos.
- cron renders the [daily English card](#show-a-daily-english-card) at 07:30,
  or [one from last night's news](#learn-english-from-last-nights-news) when
  it can, prepares the [GitHub Trending](#rotate-github-trending) cards at
  08:40, and shows the next Trending card every 10 minutes from 09:00 to
  18:50. At 18:40 it prepares the [Hacker
  News](#rotate-hacker-news-in-the-evening) cards and shows the next one every
  30 minutes from 19:00 to 22:30. All of them render HTML to a 1872 x 1404 PNG
  with headless Chromium.
- The Trending and Hacker News cards need the internet, reached here through
  an HTTPS proxy, and a local LLM server (llama.cpp or Ollama) to summarise each README or comment
  thread; both run on a Mac mini.
- Every upload on the Pi takes the same lock file in `/tmp`, so a phone photo
  and a scheduled card never reach the frame at the same time.

The diagram's source is `misc/images/architecture.drawio`. Edit it in
[draw.io](https://www.drawio.com), then export the PNG:

```bash
/Applications/draw.io.app/Contents/MacOS/draw.io -x -f png -s 2 -b 24 \
  -o misc/images/architecture.png misc/images/architecture.drawio
```

## Requirements

- Python 3.9 or newer (no packages to install)
- `ffmpeg` and `ffprobe` on `PATH` — `brew install ffmpeg` (`ffmpeg` 7.1 or newer with HEVC support for HEIC/HEIF photos)
- A connection to the Pixer hotspot (for example, `Pixer 0939`) or a network that can reach the configured frame

## Usage

Wake the frame with one short press, connect to its Wi-Fi, then check that the
upload service is reachable:

```bash
python3 pixer_upload.py --probe
```

Convert an image without touching the frame, and keep the result for
inspection:

```bash
python3 pixer_upload.py photo.jpg --dry-run --output-bin photo.imagebin
```

Upload for real:

```bash
python3 pixer_upload.py photo.jpg
```

### Choose a dither

The panel shows 16 grays, so every image is quantized to 16 gray levels. The
default, `app`, reproduces the original app's grayscale and dither steps byte
for byte: an error diffusion that keeps a single row of pending error. Four
alternatives are available:

| `--dither` | Character |
| --- | --- |
| `app` | The original app's output. |
| `floyd-steinberg` | Spreads error in two dimensions; smoothest gradients for photos. |
| `atkinson` | Discards a quarter of the error; cleaner flats and more contrast, at the cost of shadow and highlight detail. |
| `bayer` | Uses a fixed 4 × 4 pattern to preserve average tones and keep changes local for partial refresh. |
| `none` | Rounds each pixel to the nearest gray; for line art and text. |

```bash
python3 pixer_upload.py photo.jpg --dither floyd-steinberg
```

The three alternatives read white as exactly white. The app's grayscale step
turns white into 254. The app's own dither absorbs that, but Floyd–Steinberg
would turn it into scattered gray specks on a white background.

To judge them on the panel itself, push the test card. Its top third shows the
16 grays in order, the middle a smooth ramp rendered by the chosen dither, and
the bottom black-and-white stripes 1 to 4 pixels wide:

```bash
python3 misc/make_test_card.py card.pgm
python3 pixer_upload.py card.pgm --dither atkinson
```

### Find the frame on your network

```bash
python3 pixer_upload.py --discover
```

This connects to port 6000 on every address in a /24 network and lists the
hosts that answer the status greeting `#TEST#` with `Hello PC!`. Any other
service listening on that port also receives `#TEST#`, so scan only networks
you are allowed to probe. A scan of a /24 takes about four seconds.

By default the scan covers the /24 around the address this computer uses for
its default route, or for the frame's hotspot when there is none. To scan
another network, name it, for example `--discover 10.1.0.0/22`. A sleeping
frame does not answer, so press its button once before scanning.

### Read battery and firmware status

```bash
python3 pixer_upload.py --status
```

This reports the battery level and the BLE, display, and MCU firmware
versions. It works on the frame's hotspot and, with `--host FRAME_IP`, on a
network the frame has joined. The query is read-only.

```text
Pixer at 10.1.7.102:6000
  Battery: 100%
  BLE firmware: GBT_BLE_v.A.14
  Display firmware: GBT_v.A.35
  MCU firmware: GBT_170206-1_7.8A
```

### Refresh without the flash

Stock firmware fills the panel white and redraws it with a flashing waveform
on every upload, whatever the sender asks for. `pixer_firmware.py` patches the
MCU firmware from the Pixer! app (`res/raw/pixer.bin`) so the uploader can pick
the waveform:

```bash
python3 pixer_firmware.py path/to/pixer.bin --install --host FRAME_IP --slot 3
```

`--slot` names the MCU slot to write. The frame boots whichever slot was
written last, by this tool or by the Pixer! app, and cannot report it, so
write the other one. On MCU firmware `GBT_170206-1_7.8A` the app always writes
slot 2, so use `3` if this tool has never written to the frame. The tool prints
the slot to use next.

The frame restarts into the patched image, so it then needs the 15-second reset
and `--setup-wifi` (see [Recovering a stuck frame](#recovering-a-stuck-frame)).
After that, upload with a waveform number:

```bash
python3 pixer_upload.py card.png --host FRAME_IP --waveform 3
```

On a 7.8" frame, `--waveform 3` changes only the pixels that differ, with no
white fill and no flash. Without the option, the frame fills the panel white
and redraws it with the flashing waveform, as stock. Repeated flash-free updates can leave faint ghosting, so send an
ordinary upload now and then to clean the panel. After an upload the patched
firmware keeps the display controller powered and the MCU awake, so a later
`--region ... --waveform 3` upload lands on the picture shown (tested after
up to 10 minutes idle). It then refreshes only that rectangle, so the rest of
the panel stays still. After a restart, a power loss or an upload cut short,
send a whole picture first. Holding the picture draws more current, so the
patch suits a frame kept on USB power. `--restore --slot N` puts the stock firmware back. [PROTOCOL.md](PROTOCOL.md#display-refresh) has the analysis.

### Update the frame from Python

The `pixer` package lets an app draw its own frames, such as notifications or
a clock, and send only what changed. Install it with
`pip install git+https://github.com/ChyiYaqing/PixerTool`. Pillow is not
required, but any image with `size`, `convert("RGB")` and `tobytes()` works.
The example below also uses `pixer.draw`, which needs Pillow:
`pip install "pixertool[draw] @ git+https://github.com/ChyiYaqing/PixerTool"`.

```python
from pixer import Pixer
from pixer.draw import canvas, font

frame = Pixer("FRAME_IP", firmware="partial")
image, draw = canvas()   # white, 1872 x 1404
draw.text((1300, 40), "12:01", font=font(96), fill=0)
update = frame.show(image)   # Update(kind="region", region=..., waveform="3", sent=14336)
frame.show(image, clean=True)  # the stock redraw: white fill, then the flash
```

`show` compares the frame with the panel's current picture, the copy every
upload on this computer keeps in `~/.cache/pixer/shown.png`, and sends
nothing, a rectangle around the change, or the whole frame. Uploads from
another computer are not noticed, so run every sender for a frame on one
computer. Name the firmware the frame runs, because the frame reports the same
version either way: `"stock"` redraws the whole panel with the flash,
`"waveform"` sends the whole panel, and `"partial"` sends the rectangle. On
patched firmware a local change redraws without a flash. A new picture, such
as the first one after starting or a change over half the panel, redraws with
one flash (waveform 2), which clears the old picture's ghost. Give every
sender the same address for the frame.
Draw at 1872 x 1404 or 1404 x 1872; a file path also works. The default
`dither="none"` and `dither="bayer"` both keep changes local. Use
`Pixer(host, firmware="partial", dither="bayer")` for patterned midtones
and gradients. Error diffusion can spread a 200 x 60 change down to the
bottom of the panel.

Flash-free updates leave a faint ghost that builds up, and the panel can lose
its picture when the frame restarts or on some Wi-Fi drops, which the frame
cannot report. So once `full_after` seconds have passed since the last flash
(30 minutes by default), or after `full_every` flash-free updates (off by
default), the next update that would be flash-free redraws the whole panel
with one flash instead:
`Pixer("FRAME_IP", firmware="partial", full_after=600, full_every=50)`. `None`
turns either off. Nothing is sent while nothing changes, so an idle frame does
not flash, and a picture that stops changing is not recovered either. The
command line and the web page do not record their flashes, so while either
limit is on, the first update that would be flash-free after one of their
uploads flashes.

On a 7.8" frame, a full frame took 5.8 s, a clock digit (14 KB) 2.9 s, and a
notification box (323 KB) 3.6 s, without a flash (2026-12-04). Once the frame
kept its display controller powered (patch G), a clock's seconds digit
(36 KB) took 0.6 to 0.9 s and a whole frame with one flash 4.2 s
(2026-12-07).

The package also does what `pixer_upload.py` and `pixer_firmware.py` do:

- `pixer.discover(network=None, port=6000)`: the frames that answer on `network`, such as `"10.1.7.0/24"`, by default this computer's /24.
- `pixer.setup_wifi(ssid, password)`: from the frame's hotspot, join it to a WPA2 network. It returns the frame's identifier.
- `pixer.patch_firmware(stock)`: the stock MCU image, patched for flash-free and partial updates.
- `frame.ping()`, `frame.battery()`, and `frame.status()`: whether the frame answers, its battery level in percent, and its battery and firmware versions.
- `frame.show(path, fit="contain", orientation="portrait")`: the command line's `--fit` and `--orientation` for a file.
- `frame.clear()`: the whole panel white, with the stock redraw.
- `frame.send(image, waveform="3", region=None, fit="cover", orientation="auto")`: the picture or a rectangle of it as given, with that waveform, without comparing it with the panel.
- `frame.install_firmware(stock, slot=3, restore=False)`: from the stock `pixer.bin`, write the patched firmware, or with `restore=True` the stock one, to the MCU slot that the frame is not running. Any other image is refused. The frame restarts, and a 7.8" frame can drop off the LAN until a 15-second reset and `setup_wifi`.
- `Pixer("FRAME_IP", firmware="partial", min_battery=20)`: below 20%, `show`, `clear`, and `send` raise `LowBattery` and send nothing.
- `Pixer.from_env(...)` and `Pixer.connect(host=None, ...)`: construct a client from `PIXER_HOST`, `PIXER_PORT`, `PIXER_FIRMWARE`, `PIXER_DITHER`, `PIXER_LOCK_WAIT`, and `PIXER_MIN_BATTERY`, or auto-discover a single frame on the network.
- `frame.info()`, `frame.shown_png()`, `frame.preview(image, ...)`, and `pixer.encode_image(...)`: inspect reachability, battery, firmware versions, and local update counters as `FrameInfo`, fetch the current 8-bit grayscale screen PNG, or dry-run encoding and update planning without touching the frame. `show()`, `send()`, and `preview()` accept file paths, PIL-like images, `RenderResult`, raw 4-bit framebuffers (`FRAME_BYTES`), and encoded PNG, JPEG, or HEIF `bytes`.
- `frame.show_text(...)`, `frame.show_card(...)`, `frame.show_dashboard(...)`, and pure renderers `pixer.render_text`, `pixer.render_card`, and `pixer.render_dashboard` (with `TextSpec`, `CardSpec`, `DashboardSpec`, and `RenderTheme`): build structured 1872 x 1404 text, card, and multi-section dashboard layouts. They use Pillow when `pixertool[draw]` is installed for CJK and Latin TrueType fonts, and fall back to a built-in zero-dependency 4-bit ASCII bitmap renderer otherwise.

```python
from pixer import CardSpec, Pixer, render_card

# Connect from PIXER_HOST / PIXER_FIRMWARE, or auto-discover a single frame on the LAN
frame = Pixer.connect(firmware="partial", min_battery=20)
info = frame.info()

# Render and push structured layouts (partial refresh on subsequent small edits)
frame.show_card(
    "Build #42",
    body="All checks passed on main.",
    badge="PASS",
    items=["Unit tests: 123 passed", "MCP server ready"],
    progress=1.0,
    footer="PixerTool",
)
frame.show_dashboard(
    "Morning Status",
    sections=[
        {"title": "Battery", "value": f"{info.battery}%", "detail": info.mcu_firmware or ""},
        {"title": "Tasks", "items": ["Review PR #42", "Sync frame"]},
    ],
)

# Dry-run plan and save an offline preview PNG without contacting the frame
preview = frame.preview(render_card(CardSpec(title="Preview", body="Offline check")))
print(preview.update)
render_card(CardSpec(title="Preview", body="Offline check")).save_png("preview.png")
```

`pixer.draw` holds the drawing helpers the demos use. It needs Pillow 10.1 or
later: `pip install "pixertool[draw] @ git+https://github.com/ChyiYaqing/PixerTool"`.

- `canvas()`: a white grayscale image at the panel size, and an `ImageDraw` for it.
- `font(size, path=None)`: the font file at `path` if it exists, or else the
  first font with Chinese it finds on macOS or Raspberry Pi OS
  (`fonts-noto-cjk` or `fonts-wqy-microhei`). Without one, Chinese shows as
  boxes.
- `wrap(text, font, width, max_lines=None)`: lines no wider than `width`, except
  that a single character wider than that gets a line of its own. A line break
  inside `text` starts a new line, and a word in Latin letters moves down whole
  when it fits. Past `max_lines`, the last line ends with "…".
- `clip(text, font, width)`: one line, cut with "…" when it is too wide.

`examples/` holds demos built on it and `pixer.draw`. They need Pillow and a
Chinese font (`fonts-noto-cjk` on Raspberry Pi OS). Add `--preview out.png` to draw the
first picture without sending it.

| Demo | What it shows |
| --- | --- |
| `clock.py` | A large clock that redraws each minute, or each second with `--seconds` |
| `dashboard.py` | A clock with the latest notification; `notify.py "title" "body"` queues one from any script |
| `progress.py` | A progress bar that fills in steps |
| `radar.py` | Live flights around a place (Narita by default) from adsb.fi's open ADS-B data, on a still coastline map; each update moves one plane, about 0.7 s a 10 KB rectangle on partial firmware |
| `claude_sessions.py` | What the Claude Code sessions on this computer are doing: the other sessions above, and the followed session's prompts, tool calls and replies, a line each |
| `agent_board.py` | Waiting-first board across Claude Code, Antigravity, and Codex sessions on this computer: puts the agent waiting for your reply (how long and what it asks) on top, with remaining sessions in a compact list below |
| `celestial.py` | Offline engraved astronomical ephemeris and 3D lunar orrery (24 Chinese solar terms, real bright stars, solar altitude curve, and 7-day lunar cycle); pairs `firmware="partial"` with `--dither bayer` so minute updates send a small right-column rectangle without disturbing the shaded moon (`--eink-preview`, `--contact-sheet`) |

On partial firmware each redraw sends an aligned rectangle around everything
that changed, such as the digits and, at midnight, the date.

![radar.py around Narita: one plane moves at a time, inside a dashed red box](misc/images/radar-demo.gif)

`radar.py` replayed from 4 minutes of recorded Narita flights at the pace measured on the frame, 6 times faster.
The dashed red box is the rectangle each update sends.

```sh
python3 examples/dashboard.py --host FRAME_IP --firmware partial
python3 examples/notify.py "Build passed" "#42 on main"   # in another terminal
```

### Drive the frame from AI agents (MCP Server)

`pixer.mcp` provides a zero-dependency [Model Context Protocol](https://modelcontextprotocol.io) server (`pixer-mcp` after installing the package, or `python3 -m pixer.mcp` from a checkout). It speaks JSON-RPC 2.0 (`2025-03-26` and `2024-11-05`) over `stdio` (default) or `http`, and supports both a physical Pixer frame and a local PNG simulator (`--sim-dir`) using the same partial-refresh and ghosting-limit planning logic. Install `pixertool[draw]` (Pillow) if you want CJK TrueType typography; without Pillow the server still works with its built-in ASCII bitmap renderer.

High-risk hardware operations (`install_firmware` and `setup_wifi`) stay in the Python SDK and CLI only and are not exposed as MCP tools.

#### Connect from Claude Code

```bash
# Real hardware frame
claude mcp add pixer -e PIXER_HOST=10.1.7.102 -e PIXER_FIRMWARE=partial -e PIXER_MIN_BATTERY=20 -- python3 -m pixer.mcp

# Local PNG simulator without hardware
claude mcp add pixer-sim -- python3 -m pixer.mcp --sim-dir /tmp/pixer-sim
```

#### Connect from Claude Desktop, Cursor, or Antigravity

For a real frame:

```json
{
  "mcpServers": {
    "pixer": {
      "command": "pixer-mcp",
      "env": {
        "PIXER_HOST": "10.1.7.102",
        "PIXER_FIRMWARE": "partial",
        "PIXER_MIN_BATTERY": "20"
      }
    }
  }
}
```

For local simulator testing without hardware:

```json
{
  "mcpServers": {
    "pixer-sim": {
      "command": "python3",
      "args": ["-m", "pixer.mcp", "--sim-dir", "/tmp/pixer-sim"]
    }
  }
}
```

#### Run over HTTP

```bash
# Loopback only (default)
python3 -m pixer.mcp --host 10.1.7.102 --transport http --http-host 127.0.0.1 --http-port 8765

# LAN access (requires a bearer token and explicit allowed hostnames)
python3 -m pixer.mcp --host 10.1.7.102 --transport http \
  --http-host 0.0.0.0 --http-port 8765 \
  --http-token "replace-with-ascii-secret" \
  --http-allowed-hosts "10.1.7.50,raspberrypi.local"
```

HTTP mode exposes `GET /health` and `POST /mcp` (non-`POST` methods on `/mcp` return `405` with `Allow: POST`). It validates `Host`, `Origin`, and `Content-Type: application/json` (loopback hosts only by default) before reading the request body, and applies a 30-second socket timeout. Binding `--http-host` to a non-loopback address requires an ASCII bearer token via `--http-token` or `PIXER_MCP_TOKEN` (`Authorization: Bearer <token>` on `/mcp`). Because image tools can read local image paths, expose `--transport http` only to trusted callers.

#### Server options

| Option | Env variable | Default | Purpose |
| --- | --- | --- | --- |
| `--host` | `PIXER_HOST` | unset | Default frame IP or hostname. Optional when using `--sim-dir`, `pixer_discover`, or per-call `host`. |
| `--port` | `PIXER_PORT` | `6000` | Default Pixer TCP port. |
| `--firmware` | `PIXER_FIRMWARE` | `partial` | Target firmware mode (`stock`, `waveform`, `partial`). |
| `--dither` | `PIXER_DITHER` | `none` | Default quantization and dither method. |
| `--min-battery` | `PIXER_MIN_BATTERY` | unset | Refuse display updates when battery drops below this percentage. |
| `--lock-wait` | `PIXER_LOCK_WAIT` | `30` | Seconds to wait for the frame lock before returning `FrameBusy`. |
| `--sim-dir` | `PIXER_SIM_DIR` | unset | Run against a local PNG simulator directory instead of hardware. |
| `--transport` | — | `stdio` | Transport mode (`stdio` or `http`). |
| `--http-host` / `--http-port` | — | `127.0.0.1` / `8765` | Bind address and port for HTTP mode. |
| `--http-token` | `PIXER_MCP_TOKEN` | unset | Bearer token required on `/mcp` (mandatory for non-loopback `--http-host`; use ASCII characters). |
| `--http-allowed-hosts` | `PIXER_MCP_ALLOWED_HOSTS` | loopback + bind IP | Comma-separated extra `Host` and `Origin` hostnames allowed in HTTP mode. |

#### Exposed MCP tools, resources, and prompts

| Tool | Purpose |
| --- | --- |
| `pixer_discover` | Scan a CIDR network (default local `/24`) for Pixer frames on TCP port 6000. |
| `pixer_status` | Return reachability, battery level, firmware versions, `pillow_available`, and local update counters. |
| `pixer_get_screen` | Read the currently displayed screen metadata and optional inline PNG (`include_image`, default `true`). |
| `pixer_show_text` | Render and display formatted text (`title`, `subtitle`, `body`, `footer`, `align`, `font_size`, `invert`, `clean`, `dry_run`). |
| `pixer_show_card` | Render and display a framed card (`title`, `badge`, `body`, `items`, `progress`, `footer`, `invert`, `clean`, `dry_run`). |
| `pixer_show_dashboard` | Render and display a 1-to-6-section KPI and list dashboard (`title`, `subtitle`, `sections`, `footer`, `invert`, `clean`, `dry_run`). |
| `pixer_show_image` | Display an image from `path` or `image_base64` with `fit`, `orientation`, `dither`, `clean`, and `dry_run`. |
| `pixer_send_region` | Send an image or explicit `{x, y, width, height}` region with a specific `waveform` (`0`-`9` or `d`). |
| `pixer_clear` | Clear the panel to pure white with the stock clean redraw. |
| `pixer_plan_update` | Dry-run diff planner for `path`, `image_base64`, or `text`, returning the planned `Update` and optional preview PNG. |

- **Resources (3)**: `pixer://device/info` (`application/json`), `pixer://device/capabilities` (`application/json`), and `pixer://screen/current` (`image/png`).
- **Prompts (3)**: `pixer_briefing`, `pixer_notification`, and `pixer_display_note`.

### Send photos from a phone

`pixer_web.py` serves a small page that anyone on the same network can open on
a phone to send a photo to the frame. It needs no app; the computer running it
does the conversion and the upload.

```bash
python3 pixer_web.py
```

```text
Scanning 10.1.7.0/24 for a Pixer frame...
Sending photos to the Pixer frame at 10.1.7.102:6000
On a phone on the same network, open http://10.1.7.49:8000
Press Ctrl-C to stop.
```

Without `--host` it finds the frame with the same scan as `--discover`, and
stops if it finds none or more than one. `--web-port` changes the page's port
(default 8000). The page accepts JPEG, PNG, and HEIC/HEIF photos up to 50 MB
(HEIC/HEIF requires `ffmpeg` 7.1+ with HEVC support), picks
portrait or landscape from the photo (honoring the phone's rotation flag),
offers the `cover` and `contain` fits, and sends one photo at a time.
`--min-battery PERCENT` reads the frame's battery before each photo and
refuses the photo below PERCENT, as the uploader's option does.

Uploads from the page and from `pixer_upload.py` on the same computer never
overlap when the same user runs them with the same `--host` and `--port`: they
share a lock file in `/tmp`. While one holds the frame, the page asks the phone
to try again, and `pixer_upload.py` waits up to five minutes before giving up.

The page also links to `/shown.png`: the last picture the frame acknowledged,
as the frame shows it once redrawn (16 grays, after dithering). Every upload that works, from the page or from
`pixer_upload.py`, keeps that picture in `~/.cache/pixer/shown.png`, so it
covers cron cards too when the same user runs them. Uploads from other
programs or other users do not update it, and it assumes one frame per user.
An upload with `--region` removes it, because the rest of the panel is not
known.

Anyone who can open the page can change the picture, the same as anyone who
can reach the frame's port 6000, and can see the picture now on the frame,
notification cards included. Run it only on a network you trust. macOS may
ask whether Python can accept incoming connections; allow it, or phones cannot
reach the page.

### Show a daily English card

`misc/daily_english.py` turns lines from a show's subtitles into a card: the
line in large type, one word or phrase explained in Chinese, and the source. It
renders the card with headless Google Chrome and leaves the upload to
`pixer_upload.py`.

```bash
python3 misc/daily_english.py card misc/english/example.json -o /tmp/english.png &&
  python3 pixer_upload.py /tmp/english.png --host 10.1.7.102 --min-battery 20
```

A pool is a JSON file with a `source` and a list of cards, each with a `quote`,
a `term` and its Chinese meaning `cn`; see `misc/english/example.json`. Run one
copy at a time: then every run on the same day renders the same card, so a
failed upload can simply be retried, and every card shows once before any
repeats. `~/.pixer_english_state.json`
remembers what has shown; `--state` moves it.

`card` takes several pools at once and rotates their cards together; each card
shows its own pool's source. A line that appears in two pools is an error.
Four pools of workplace English (meetings, code review, progress and delays,
email and Slack) ship with the project:

```bash
python3 misc/daily_english.py card misc/english/my-show.json misc/english/work-*.json -o /tmp/english.png
```

To build a pool, list candidate lines from a subtitle file, then pick the ones
worth learning and write their glosses by hand:

```bash
python3 misc/daily_english.py extract episode.srt
```

Each line prints as the word that caught it, a tab, and the sentence. Pools
quote films and shows, so keep them local: Git ignores every
`misc/english/*.json` except the example and the `work-*.json` pools, which
were written for this project.

### Rotate GitHub Trending

`misc/github_trending.py` puts today's top ten
[GitHub Trending](https://github.com/trending) projects on the frame, one per
card. Each project's README goes to an OpenAI-compatible LLM server (such as
[llama.cpp](https://github.com/ggml-org/llama.cpp) or [Ollama](https://ollama.com)),
which writes a one-line Chinese summary and two or three points. `prepare`
renders the day's cards into a folder; `next` prints the next card's path and
cycles through them:

```bash
python3 misc/github_trending.py prepare ~/trending --llm http://10.1.7.106:8080
python3 pixer_upload.py "$(python3 misc/github_trending.py next ~/trending)" \
  --host 10.1.7.102 --min-battery 20
```

The model defaults to `qwen4-35b-a3b`; `--model` picks another. A project whose
README or summary fails shows its GitHub description instead, and a failed
`prepare` keeps the previous day's cards. GitHub has no API for Trending, so
the script reads the web page; if GitHub changes the page, `prepare` stops with
an error. Requests honour the proxy variables; if GitHub needs a proxy, set
only `HTTPS_PROXY`, or add the LLM host to `NO_PROXY`, so the README does
not travel to the LLM server through the proxy.

### Rotate Hacker News in the evening

`misc/hacker_news.py` works the same way for
[Hacker News](https://news.ycombinator.com). `prepare` takes the 30 stories on
the front page, highest score first, and sends each story with its first few
comments to the LLM server, which writes a Chinese title, one line on what happened
and two or three views from the comments. It keeps the first eight stories
about software, hardware or science, and skips the rest along with stories
that have too few comments or whose summary fails:

```bash
python3 misc/hacker_news.py prepare ~/hn --llm http://10.1.7.106:8080
python3 pixer_upload.py "$(python3 misc/hacker_news.py next ~/hn)" \
  --host 10.1.7.102 --min-battery 20
```

It reads the official [Hacker News API](https://github.com/HackerNews/API), so
it needs no account. `prepare` takes a few minutes on a Raspberry Pi (add
`--chrome /usr/bin/chromium` there) and keeps the previous cards if no story
could be summarised. The proxy advice above
applies here too.

### Learn English from last night's news

`misc/news_english.py` reads the `cards.json` that `hacker_news.py prepare`
writes and asks the LLM for one sentence a colleague would say at work about
one of those stories: the situation in Chinese, the sentence, its meaning and
one phrase to remember. It renders the card like the daily English card. When
the cards are not from last night, or no story fits, it exits with status 1,
so the daily English card can show instead:

```bash
{ python3 misc/news_english.py ~/hn/cards.json -o /tmp/english.png --llm http://10.1.7.106:8080 ||
  python3 misc/daily_english.py card misc/english/work-*.json -o /tmp/english.png; } &&
  python3 pixer_upload.py /tmp/english.png --host 10.1.7.102 --min-battery 20
```

On a Raspberry Pi, add `--chrome /usr/bin/chromium` to both commands. The
sentence builds on the evening's summaries, so a summary that misreads a story
can mislead the sentence too.

### Show new mail and GitHub notifications

`misc/inbox_board.py` turns unread Gmail, GitHub and Mattermost notifications
into a card that takes the place of the next rotation card. `poll` checks them and renders
a card when something is new. `take` prints that card's path, or exits with
status 1 when there is nothing new, so the rotation shows its usual card.
`done` takes the card off once the upload has worked; until then, every
`take` offers it again, so a skipped or failed upload loses nothing:

```bash
python3 misc/inbox_board.py poll ~/inbox --llm http://10.1.7.106:8080
card=$(python3 misc/inbox_board.py take ~/inbox || python3 misc/github_trending.py next ~/trending) &&
  python3 pixer_upload.py "$card" --host 10.1.7.102 --min-battery 20 &&
  python3 misc/inbox_board.py done ~/inbox "$card"
```

`done` does nothing when `$card` is not the inbox card. If you filter the
upload's progress lines through `grep`, keep `done` inside the braces with the
upload, as in `{ upload && done; } 2>&1 | grep -v ...`; after a pipe, `&&`
sees grep's status, not the upload's.

Put the credentials in `~/.config/pixer`, readable only by you
(`chmod 600`); a source without its file is skipped:

- `gmail`: the address on the first line and a Google
  [app password](https://myaccount.google.com/apppasswords) on the second.
  The script reads unread mail from the last two days in the Primary tab
  over IMAP and leaves it unread. Where port 993 is blocked, set
  `HTTPS_PROXY` to an HTTP proxy that allows `CONNECT`; IMAP then goes
  through it like the GitHub requests.
- `github-token`: a classic personal access token with only the
  `notifications` scope. Fine-grained tokens cannot read notifications.
- `mattermost`: the server URL on the first line and a
  [personal access token](https://docs.mattermost.com/developer/personal-access-tokens.html)
  on the second. The card shows unread direct and group messages, and unread
  channel posts that mention you by username, `@channel` or `@all`,
  from the last two days. Each shows its own first words, not a summary, so
  messages never go to the model. Requests go through `HTTPS_PROXY` when it is set.
  Unread is judged per channel: a thread reply read only in the Threads view
  stays until you open its channel, and a mention in a thread is missed once
  you have opened its channel.

The card shows each sender with one Chinese line from the LLM. When the subject
or body mentions a code, a password, a bank or an amount of money, the card
shows only the sender and a notice, and that mail never goes to the model.
The check is a word list, so it can miss a code that is not labelled as one.
A mail over 1 MB is judged by its subject alone, since its body is never
downloaded. The card reads the first 50 GitHub notifications; while more are
unread, read ones may stay on the card.
Only the sender and the card's line are kept on disk; the mail itself is not
written to disk or to logs. An item read on the phone leaves the card at the
next poll.

### Show a one-page morning brief

`misc/morning_brief.py` combines today's schedule (`--ics`), pending inbox
items (`--inbox`), last night's Hacker News (`--hn`), and GitHub Trending
(`--trending`) into a single 1872 x 1404 card so the frame refreshes once in
the morning instead of rotating cards all day. Pass any subset of those four
sources:

```bash
python3 misc/morning_brief.py --ics ~/cal.ics --inbox ~/inbox --hn ~/hn \
  --trending ~/trending --llm http://10.1.7.106:8080 -o ~/inbox/morning.png &&
  python3 pixer_upload.py ~/inbox/morning.png --dither none --host 10.1.7.102 --min-battery 20
```

Passing `--llm` sends today's schedule titles, Gmail and GitHub inbox senders
and summaries, and the Hacker News and GitHub Trending items to that server to
write one focus sentence and select up to five items; Mattermost message
snippets stay local and only their unread count is sent. The PNG is written
atomically with `0600` permissions. Omit `--llm` to keep all data local and
render directly from the files; if `--llm` is passed and the request fails or
times out, the script falls back to the same local layout. `--hn` and
`--trending` ignore `cards.json` files older than two days, and `--ics` reads
non-recurring events (`RRULE` is not expanded). If every configured source is
empty, the script exits with status 1 so cron can fall back to another card.

### Join an existing Wi-Fi network

Connect to the hotspot broadcast by your own frame, then run this one-time
setup command:

```bash
python3 pixer_upload.py --setup-wifi Home-WiFi
```

Use a 2.4 GHz WPA2-Personal network. The command prompts for the password
without echoing it and sends it over the frame's hotspot in plaintext. Stock
direct-mode firmware can report an empty Wi-Fi scan even with networks in
range, so the command uses the network name you provide. The frame may drop
its hotspot while joining.

A setup acknowledgement means the frame received the settings. Join the
target network, then run `--discover` to confirm the frame joined and find its
IP address. The router's client list shows the same. From the computer that
will run the scheduled job, check TCP reachability and send a photo:

```bash
python3 pixer_upload.py --probe --host FRAME_IP
python3 pixer_upload.py photo.jpg --host FRAME_IP
```

If both commands work, reserve the frame's IP address on the router and use the
upload command in the scheduler.

On stock firmware (`GBT_170206-1_7.8A`), a router restart or an ordinary frame
restart resets the MCU directly into Wi-Fi client mode; after that, the frame
rejoins the router and accepts TCP connections on port 6000, but closes every
connection immediately with no reply (so `--discover`, `--status`, and uploads
all fail). The firmware only sets its internal receive-ready flag when a
connection is accepted in hotspot mode and leaves that flag set across the
in-place switch performed by `--setup-wifi`. To recover, hold the power button
for 15 seconds to factory-reset the frame into its hotspot, join the hotspot,
and run `--setup-wifi` again.

To keep a scheduled job from draining a frame that needs charging, add a
battery threshold. The upload is then skipped, with exit status 1, when the
frame reports less than that percentage:

```bash
python3 pixer_upload.py photo.jpg --host FRAME_IP --min-battery 15
```

### Options

| Option | Default | Description |
| --- | --- | --- |
| `--orientation {auto,landscape,portrait}` | `auto` | Chosen from the source image's aspect ratio when `auto`. |
| `--fit {cover,contain}` | `cover` | `cover` crops to fill the panel; `contain` letterboxes on white. |
| `--dither {app,floyd-steinberg,atkinson,none,bayer}` | `app` | How the image is reduced to 16 grays. See [Choose a dither](#choose-a-dither). |
| `--host` / `--port` | `192.168.1.1` / `6000` | Frame address and port. Defaults are for direct mode. |
| `--waveform {0-9}` | off | Redraw with that display waveform and no white fill. Needs [patched firmware](#refresh-without-the-flash); stock firmware ignores it. |
| `--region X,Y,W,H` | off | Send only this rectangle of the image, after `--fit`, grown to 16-pixel columns and at least five whole 1 KiB blocks. Pair with `--waveform {0-9}` (without it, the default `"d"` fills the whole panel white first). Needs [patched firmware](#refresh-without-the-flash) with partial loads; stock or waveform-only firmware loads the bytes from the start of a whole-panel image instead, until the next full upload. |
| `--output-bin PATH` | — | Write the packed payload to a file. |
| `--dry-run` | off | Convert only; never open a socket. |
| `--min-battery PERCENT` | off | Read the battery before uploading, and skip the upload below PERCENT. |
| `--probe` | off | Test TCP reachability and exit. |
| `--status` | off | Read the battery level and firmware versions, then exit. |
| `--discover [NETWORK]` | off | List frames on NETWORK, or on this computer's /24 network, then exit. |
| `--setup-wifi SSID` | off | Send Wi-Fi settings to the frame over its hotspot. |

Before converting anything, an upload checks that the frame is actually
answering, so a wrong Wi-Fi network fails in a few seconds instead of after the
image has been processed. The transfer then reports itself on one line, and the
gap before the frame answers is shown as a running count rather than silence:

![PixerTool uploading an image](misc/images/upload-demo.gif)

The uploader waits up to three minutes for the acknowledgement, which in
practice arrives within a second or two of the last byte. Keep the frame
powered and stay connected until it appears. When output is piped to a file,
progress degrades to one plain line per 10% instead of redrawing.

## Troubleshooting

Failures name the likely cause rather than the raw socket error. If the
computer is still on its usual network:

```text
error: cannot reach Pixer at 192.168.1.1:6000: no response within 5 seconds.
  This computer is at 10.1.7.18, a different network from 192.168.1.1. Join the
  frame's own Wi-Fi network (for example "Pixer 0939"), then retry.
```

| Message | Meaning |
| --- | --- |
| `a different network from 192.168.1.1` | Not joined to the frame's Wi-Fi. |
| `on the same network ... probably asleep` | Right network; wake the frame with one short press. |
| `nothing is listening on port 6000` | A device answered — usually a home router that also uses `192.168.1.1`. |
| `Pixer closed the connection after #TEST#` | On stock LAN firmware (`GBT_170206-1_7.8A`), a router or frame restart leaves port 6000 closing every connection immediately. Hold the power button for 15 seconds to factory-reset into hotspot mode, then re-run `--setup-wifi`. |
| `connection to Pixer was lost after sending N of M bytes` | The link dropped mid-image; the frame keeps its previous picture. Upload again. |
| `did not acknowledge completion` | All bytes arrived; the panel may still be refreshing. Look at it before retrying. |

## Tests

```bash
python3 -m unittest discover -s tests
```

The tests pin the encoder against values taken from the decompiled app —
grayscale weights, dither output, nibble packing order (including the portrait
rotation), and the header format.

GitHub Actions runs them on every pull request and every push to `main`, on
Python 3.9 and 3.13, with ffmpeg installed so the encoder test runs too; they
can also be started by hand from the Actions tab. The Raspberry Pi deploys
itself: every 10 minutes cron runs `misc/pixer-deploy.sh`, which checks
whether `main` has a new commit on which both test jobs passed, fast-forwards
the checkout to that commit and runs the tests again. If they fail there, it
goes back to the previous commit; if the photo page's code changed, it
restarts `pixer_web.py`. It logs to `~/pixer-deploy.log`, and nothing on
GitHub needs to reach the home network.

## Recovering a stuck frame

- Short press — power on / wake
- Hold 5 seconds — ordinary restart
- Hold 15 seconds — factory reset
- The restart-pin shipped with the frame drives its pinhole reset

Use `--setup-wifi` to change the frame's Wi-Fi settings. After a router restart
or an ordinary restart on `GBT_170206-1_7.8A`, a 5-second restart will not
restore LAN uploads — use the 15-second factory reset and run `--setup-wifi`
again.

## Scope and legal note

This is an interoperability tool for hardware its owners already possess. It
reimplements a documented wire format from scratch; no decompiled or otherwise
proprietary code from the original application is included in this repository.
It is not affiliated with, endorsed by, or supported by the makers of Pixer.

## License

[MIT](LICENSE)
