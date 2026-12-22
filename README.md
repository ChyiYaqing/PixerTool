# PixerTool

English | [中文](README_CN.md)

Drive a **G+ Pixer** 7.8-inch e-ink photo frame from macOS or Linux without the discontinued mobile app.

PixerTool recovers the frame's local TCP upload protocol from the last published APK and packages a zero-dependency Python 3.9+ toolkit around it: a byte-exact CLI uploader, an MCU firmware patcher for flash-free partial refreshes, a Python SDK with structured layout rendering and a local PNG simulator, a Model Context Protocol (MCP) server for AI agents, a mobile web uploader, an interactive dashboard app, and cron-ready information cards.

```bash
python3 pixer_upload.py photo.jpg
```

<p align="center">
  <img src="misc/images/pixer-hello.jpg" width="620"
       alt="A G+ Pixer frame displaying an image sent by PixerTool">
</p>

## Contents

- [Device and protocol](#device-and-protocol)
- [Requirements and installation](#requirements-and-installation)
- [CLI uploader](#cli-uploader)
- [Flash-free and partial updates](#flash-free-and-partial-updates)
- [Python SDK](#python-sdk)
- [AI agent integration (MCP server)](#ai-agent-integration-mcp-server)
- [Pixer Community Hub](#pixer-community-hub)
- [Phone web uploader and dashboard app](#phone-web-uploader-and-dashboard-app)
- [Examples and scheduled cards](#examples-and-scheduled-cards)
- [Repository layout](#repository-layout)
- [Tests, troubleshooting, and recovery](#tests-troubleshooting-and-recovery)
- [Scope, legal note, and license](#scope-legal-note-and-license)

## Device and protocol

| Spec | Value |
| --- | --- |
| Model | G+ Pixer (`com.gigazone.main.pixer`, app "Pixer!") |
| Panel | 7.8-inch, 1872 x 1404, 16 grayscale levels |
| Wi-Fi | 802.11 b/g/n, 1T1R |
| Battery | Li-ion 8000 mAh |
| Regions | CN / US / JP / RU / TW |

In hotspot mode the frame listens on plain TCP at `192.168.1.1:6000`. A full image is 1,314,144 bytes (1872 x 1404 or 1404 x 1872, two 4-bit grayscale pixels per byte, low nibble first) wrapped in a short ASCII frame:

```text
#file#000801314144imagebin<1314144 bytes>#MOVE#d
```

At the frame's measured ~0.3 MB/s Wi-Fi throughput, a full upload takes about four seconds; `pixer_upload.py` then waits up to 180 seconds for the frame's completion acknowledgement (`#end1#`) while the panel refreshes. By default `pixer_upload.py` matches the original app byte for byte: integer Rec. 601 grayscale, single-row error diffusion with divisor 17, and Java truncate-toward-zero integer division. See [PROTOCOL.md](PROTOCOL.md) for the complete wire format and firmware analysis.

## Requirements and installation

- **Python 3.9+** with no mandatory third-party packages.
- **`ffmpeg` and `ffprobe` on `PATH`** for image decoding and resizing (`brew install ffmpeg` on macOS; `ffmpeg` 7.1+ with HEVC support for HEIC/HEIF photos).
- **Optional `Pillow>=10.1`** for `pixer.draw` demos and TrueType CJK/Latin typography in `pixer.render`. Without Pillow, `pixer.render` and `pixer.mcp` fall back to a built-in zero-dependency 4-bit ASCII bitmap renderer.

Run directly from a checkout:

```bash
git clone https://github.com/ChyiYaqing/PixerTool.git
cd PixerTool
python3 pixer_upload.py --probe
```

Or install as a package (installs the `pixer` library plus `pixer-upload`, `pixer-firmware`, `pixer-web`, and `pixer-mcp` commands):

```bash
# Zero-dependency core package + MCP server
pip install git+https://github.com/ChyiYaqing/PixerTool

# Include Pillow for pixer.draw and CJK/Latin TrueType rendering
pip install "pixertool[draw] @ git+https://github.com/ChyiYaqing/PixerTool"
```

## CLI uploader

Wake the frame with one short press of the power button, join its Wi-Fi hotspot (such as `Pixer 0939`) or reach it on your LAN, and check connectivity:

```bash
python3 pixer_upload.py --probe
python3 pixer_upload.py photo.jpg --dry-run --output-bin photo.imagebin
python3 pixer_upload.py photo.jpg
```

![PixerTool uploading an image](misc/images/upload-demo.gif)

### Dithering algorithms

| `--dither` | Behavior |
| --- | --- |
| `app` | Byte-for-byte match with the original mobile app (default). |
| `floyd-steinberg` | Two-dimensional error diffusion; smoothest gradients for photos. |
| `atkinson` | Drops one quarter of the error; cleaner flat fills and stronger contrast. |
| `bayer` | Fixed 4 x 4 ordered pattern; preserves midtones while keeping partial updates strictly local. |
| `none` | Nearest gray level with no dithering; sharpest for text and line art. |

Generate a 16-level grayscale, gradient, and stripe test card with `misc/make_test_card.py`:

```bash
python3 misc/make_test_card.py card.pgm
python3 pixer_upload.py card.pgm --dither atkinson
```

### Wi-Fi provisioning, LAN discovery, and status

Join the frame's hotspot to move it onto a WPA2 LAN network (2.4 GHz, WPA2-PSK):

```bash
python3 pixer_upload.py --setup-wifi "MyNetwork"
```

Discover awake frames on the local `/24` (or a specified CIDR up to 1,024 hosts) and query read-only battery and firmware telemetry:

```bash
python3 pixer_upload.py --discover
python3 pixer_upload.py --discover 10.1.0.0/22
python3 pixer_upload.py --status --host 10.1.7.102
```

### `pixer_upload.py` options

| Option | Default | Description |
| --- | --- | --- |
| `--orientation {auto,landscape,portrait}` | `auto` | Pick panel orientation from the photo's aspect ratio. |
| `--fit {cover,contain}` | `cover` | Fill the panel by cropping (`cover`) or fit the whole photo with margins (`contain`). |
| `--dither {app,floyd-steinberg,atkinson,none,bayer}` | `app` | 16-level grayscale quantization and dithering method. |
| `--host` / `--port` | `192.168.1.1` / `6000` | Frame address and TCP port. |
| `--waveform {0-9}` | `d` | Redraw with a specific display waveform without white fill (requires patched firmware; default `d` is the stock white-fill redraw). |
| `--region X,Y,W,H` | off | Upload only a rectangle, automatically grown to 16-pixel columns and at least five whole 1 KiB blocks. Requires patched partial firmware; always pair with `--waveform 0-9` (without it, default `d` fills the whole panel white first). |
| `--output-bin PATH` | unset | Save the packed 4-bit payload to a file. |
| `--dry-run` | off | Convert only without opening a socket. |
| `--min-battery PERCENT` | off | Query battery before sending and abort below `PERCENT`. |
| `--probe` | off | Verify TCP reachability and exit. |
| `--status` | off | Print battery level and BLE, display, and MCU firmware versions, then exit. |
| `--discover [NETWORK]` | off | Scan `NETWORK` (or the local `/24`) for Pixer frames and exit. |
| `--setup-wifi SSID` | off | Provision the frame over its hotspot to join `SSID`. |
| `--sleep MINUTES` | off | Turn the frame off for `MINUTES` (up to 2184); it then starts and rejoins its Wi-Fi by itself. It cannot be woken over the network before that. Requires patched firmware `PXV`. |

Every successful full-frame upload records the 16-gray dithered image in `~/.cache/pixer/shown.png` (`--region` uploads clear it because the rest of the panel is unknown), and concurrent local senders serialize through a shared lock file in `/tmp`.

## Flash-free and partial updates

Stock firmware clears the whole panel white and flashes on every upload. `pixer_firmware.py` patches the exact stock MCU binary (`res/raw/pixer.bin` from Pixer! 3.06.2, verified by SHA-256) so uploads can select a display waveform (`0`-`9`), keep the display controller powered between updates, and load partial rectangles without flashing. Installing or restoring firmware requires at least 30% battery (`MIN_BATTERY = 30`):

```bash
python3 pixer_firmware.py path/to/pixer.bin --install --host 10.1.7.102 --slot 3
```

Write only to the MCU slot the frame is not currently running (`3` on a frame only updated by the original app). An image this tool installed reports its slot in `mcuVersion` (`GBT_170206-1_PXV2` or `GBT_170206-1_PXV3`; `PXU` and `PXT` from earlier builds), so later installs can leave out `--slot` and write the other one. It also refuses a firmware upload whose size reads under 16 KiB, as a path or size split by TCP would, and answers `#end0#` to a rectangle that reaches it after a restart, before any whole picture; the SDK and the HAL then send the whole picture at once. From `PXV` on they do the same when another computer has uploaded in between. The patch also keeps LAN uploads working after a frame or router restart, with no factory reset, and stops the stock firmware from powering the frame off 5 minutes after booting on the home network (verified on the 7.8" frame); it then stays on until turned off, so it suits USB power. On stock firmware, if port 6000 closes connections after a restart, hold the power button for 15 seconds to factory-reset into hotspot mode and re-run `--setup-wifi`. Use `--restore --slot N` to flash the stock image back.

Once patched, pass `--waveform 3` for flash-free redraws and add `--region X,Y,W,H` for partial rectangle refreshes:

```bash
python3 pixer_upload.py card.png --host 10.1.7.102 --waveform 3
python3 pixer_upload.py card.png --host 10.1.7.102 --waveform 3 --region 1400,40,400,120
```

Measured on a 7.8-inch frame after patch G keeps the display controller powered: a 36 KB partial clock tick refreshes in 0.7 to 0.9 s without flashing. Keeping the controller powered draws more battery and is best suited for USB-powered frames. See [PROTOCOL.md](PROTOCOL.md#display-refresh) for firmware patch details.

## Python SDK

The `pixer` package drives frames directly from Python and sends only what changed.

### Smart diffing and device management (`pixer`)

`Pixer.show()` compares the new frame against `~/.cache/pixer/shown.png` under the shared frame lock and picks the smallest update: `none` when unchanged, a hardware-aligned `region` (waveform `"3"`) on `firmware="partial"`, or a `full` single-flash redraw (waveform `"2"`) on first draw, changes over half the panel, or ghosting-limit expiry (`full_after=1800` s by default, optional `full_every`). Pass `clean=True` for a stock white-fill redraw, or `flash=False` on `partial`/`waveform` firmware to force flash-free updates.

`show()`, `send()`, and `preview()` accept file paths, PIL-like image objects (must already be 1872 x 1404 or 1404 x 1872; `fit` and `orientation` apply to file paths and encoded bytes), `RenderResult`, raw 4-bit framebuffers (`FRAME_BYTES` = 1,314,144 bytes), and encoded PNG, JPEG, or HEIF `bytes`.

```python
from pixer import CardSpec, Pixer, render_card

# Auto-discover a single frame on this computer's /24 (use Pixer.from_env() for PIXER_* env vars)
frame = Pixer.connect(firmware="partial", min_battery=20)
info = frame.info()  # FrameInfo(reachable, battery, firmware versions, shown metadata)

# Render and push structured layouts (small subsequent changes use partial refresh)
frame.show_card(
    "Build #42",
    body="All checks passed on main.",
    badge="PASS",
    items=["Unit tests: 123 passed", "MCP server ready"],
    progress=1.0,
    footer="PixerTool",
)
battery_text = f"{info.battery}%" if info.battery is not None else "N/A"
frame.show_dashboard(
    "Morning Status",
    sections=[
        {"title": "Battery", "value": battery_text, "detail": info.mcu_firmware or ""},
        {"title": "Tasks", "items": ["Review PR #42", "Sync frame"]},
    ],
)

# Dry-run planning and offline preview PNG without contacting hardware
rendered = render_card(CardSpec(title="Preview", body="Offline check"))
preview = frame.preview(rendered)
print(preview.update)
rendered.save_png("preview.png")
```

Key SDK APIs:

| Symbol | Purpose |
| --- | --- |
| `Pixer(host, port=6000, *, firmware, dither="none", lock_wait=300.0, full_after=1800.0, full_every=None, min_battery=None)` | Main hardware client. |
| `Pixer.from_env(...)` / `Pixer.connect(host=None, ...)` | Build a client from `PIXER_*` env vars or auto-discover a single frame on the LAN. |
| `frame.show(image, *, clean=False, flash=True, fit="cover", orientation="auto")` | Smart diff upload returning `Update(kind, region, waveform, sent)`. |
| `frame.show_regions(image, *, clean=False, flash=True, fit="cover", orientation="auto")` | Sends sparse changes separately on `partial` firmware. Returns a tuple of `Update` records in transfer order, or one `none` record when unchanged. Each region needs at least 5 KiB and its own acknowledgement. Enable with `--multi-region` in Hub `run` and `cron`. |
| `frame.show_text(...)` / `show_card(...)` / `show_dashboard(...)` | Render and display structured 1872 x 1404 text, card, or 1-to-6-section dashboard layouts. |
| `frame.send(image, *, waveform, region=None, fit="cover", orientation="auto")` / `frame.clear()` | Explicit waveform/region upload or stock white-fill clear. |
| `frame.preview(image, *, clean=False, flash=True, ...)` / `frame.shown_png()` / `frame.info()` | Dry-run `PreviewResult`, current screen PNG bytes, and typed `FrameInfo` snapshot. |
| `frame.ping()` / `frame.battery()` / `frame.status()` / `frame.install_firmware(stock, *, slot=None, restore=False)` | Reachability check, battery query, raw status dict, and MCU firmware install/restore. |
| `pixer.discover(...)` / `pixer.setup_wifi(...)` / `pixer.patch_firmware(...)` / `pixer.encode_image(...)` / `pixer.plan(...)` / `pixer.changed_box(...)` | Module-level network, firmware, encoding, and diff-planning functions. |

### Layout rendering, drawing helpers, and HAL

- **`pixer.render`**: Pure layout renderers `render_text(TextSpec)`, `render_card(CardSpec)`, and `render_dashboard(DashboardSpec)` returning `RenderResult(packed, width, height, backend, has_non_ascii)` with `.to_png()` and `.save_png()`. Automatically uses Pillow when installed (`backend="pillow"`) for CJK and Latin TrueType fonts, or falls back to a built-in zero-dependency 4-bit ASCII bitmap renderer (`backend="bitmap"`).
- **`pixer.draw`** (optional `Pillow>=10.1`): `canvas()`, `font(size, path=None)` (auto-detects CJK fonts on macOS and Raspberry Pi OS), `wrap(text, font, width, max_lines=None)`, and `clip(text, font, width)`.
- **`pixer.hal`**: Hardware-agnostic `DisplayRenderer` interface (`Init`, `Close`, `Width`, `Height`, `FlushFull`, `FlushPartial`) with `PixerRenderer` for physical hardware, `SimRenderer` for zero-dependency local PNG framebuffer simulation, and `frame_to_png()`.

## AI agent integration (MCP server)

`pixer.mcp` runs a zero-dependency [Model Context Protocol](https://modelcontextprotocol.io) server (`pixer-mcp` after installing, or `python3 -m pixer.mcp` from a checkout). It speaks JSON-RPC 2.0 (`2025-03-26` and `2024-11-05`, including batch arrays) over `stdio` (default) or `http`, and works with both physical frames (`HardwareBackend`) and a local PNG simulator (`SimBackend` via `--sim-dir`) sharing the same `_plan_for_shown` diff and ghosting-limit logic.

High-risk hardware operations (`install_firmware` and `setup_wifi`) remain in the Python SDK and CLI only and are not exposed as MCP tools.

### Connect from Claude Code

```bash
# Physical frame
claude mcp add pixer -e PIXER_HOST=10.1.7.102 -e PIXER_FIRMWARE=partial -e PIXER_MIN_BATTERY=20 -- python3 -m pixer.mcp

# Local PNG simulator without hardware
claude mcp add pixer-sim -- python3 -m pixer.mcp --sim-dir /tmp/pixer-sim
```

### Connect from Claude Desktop, Cursor, or Antigravity

The examples below assume `pixertool` is installed via `pip install`. To run directly from a source checkout without installing, add `"PYTHONPATH": "/path/to/PixerTool"` under `"env"` (or set `"cwd"` to the checkout) and use `"command": "python3"`, `"args": ["-m", "pixer.mcp"]`.

Physical frame:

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

Local simulator without hardware:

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

### Run over HTTP

```bash
# Loopback only (default)
python3 -m pixer.mcp --host 10.1.7.102 --transport http --http-host 127.0.0.1 --http-port 8765

# LAN access (requires an ASCII bearer token and explicit allowed hostnames)
python3 -m pixer.mcp --host 10.1.7.102 --transport http \
  --http-host 0.0.0.0 --http-port 8765 \
  --http-token "replace-with-ascii-secret" \
  --http-allowed-hosts "10.1.7.50,raspberrypi.local"
```

HTTP mode serves `GET /health` and `POST /mcp` (non-`POST` methods on `/mcp` return `405` with `Allow: POST` after Bearer authentication when a token is configured; unauthenticated requests return `401`). Before reading the request body, the server validates `Host`, `Origin`, Bearer authentication (when configured), and `Content-Type: application/json`, and enforces a 30-second socket timeout. Binding `--http-host` to a non-loopback address requires an ASCII token via `--http-token` or `PIXER_MCP_TOKEN` (`Authorization: Bearer <token>` on `/mcp`). Because image tools can read local image paths, expose `--transport http` only to trusted callers.

### MCP server options

| Option | Env variable | Default | Description |
| --- | --- | --- | --- |
| `--host` | `PIXER_HOST` | unset | Default frame IP or hostname. Optional with `--sim-dir`, `pixer_discover`, or per-call `host`. |
| `--port` | `PIXER_PORT` | `6000` | Default Pixer TCP port. |
| `--firmware` | `PIXER_FIRMWARE` | `partial` | Target firmware mode (`stock`, `waveform`, `partial`). |
| `--dither` | `PIXER_DITHER` | `none` | Default quantization and dithering method. |
| `--min-battery` | `PIXER_MIN_BATTERY` | unset | Refuse updates below this battery percentage. |
| `--lock-wait` | `PIXER_LOCK_WAIT` | `30` | Seconds to wait for the frame lock before returning `FrameBusy`. |
| `--sim-dir` | `PIXER_SIM_DIR` | unset | Write simulated PNG frames here instead of talking to hardware. |
| `--transport` | — | `stdio` | Transport mode (`stdio` or `http`). |
| `--http-host` / `--http-port` | — | `127.0.0.1` / `8765` | HTTP bind address and port. |
| `--http-token` | `PIXER_MCP_TOKEN` | unset | Bearer token for `/mcp` (mandatory for non-loopback `--http-host`; use ASCII characters). |
| `--http-allowed-hosts` | `PIXER_MCP_ALLOWED_HOSTS` | loopback + bind IP | Comma-separated extra `Host` and `Origin` hostnames allowed in HTTP mode. |

### MCP tools, resources, and prompts

| Tool | Description |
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

## Pixer Community Hub

[Browse community apps on PixerHub](https://chyiyaqing.github.io/PixerTool/).

`pixer.hub` (`pixer-hub` or `python3 -m pixer.hub`) is a zero-backend, Git-native community registry and static gallery where makers build apps on the `pixer` SDK and share them with other Pixer frame owners.

### Browse, preview safely, install, and run

```bash
# List and inspect community apps
python3 -m pixer.hub list
python3 -m pixer.hub info pixel-garden

# Zero-code-execution preview: fetches only the CI-rendered PNG and verifies its SHA-256
python3 -m pixer.hub preview pixel-garden -o preview.png
python3 -m pixer.hub preview pixel-garden --host 10.1.7.102 --firmware partial

# Download, verify ZIP + per-file SHA-256 hashes, and run (prompts for hash-locked consent on first run)
python3 -m pixer.hub install pixel-garden
python3 -m pixer.hub run pixel-garden --sim-dir ./sim_output
python3 -m pixer.hub run pixel-garden --host 10.1.7.102 --firmware partial
```

Community apps implement a pure `render(ctx)` function returning a `RenderResult` or 4-bit frame; they never receive a `Pixer` object or frame address. Before every execution, `pixer-hub run` re-verifies per-file SHA-256 integrity of the installed bundle, applies any `--set key=value` overrides, runs the app in an isolated Python (`-I`) subprocess with scrubbed environment variables, verifies the returned `1,314,144`-byte frame, and uploads it via `Pixer.show()` or `SimRenderer`. Trust approvals are locked to `(id, zip_sha256)` in `~/.config/pixer/hub/trust.json`; pass `--trust-sha256 <sha256>` (or generate a line with `pixer-hub cron <id>`) for unattended cron runs.

### Build and share your own app

```bash
python3 -m pixer.hub new my-app --author your-github-handle
python3 -m pixer.hub check hub/apps/my-app --out-png /tmp/my-app.png
python3 -m pixer.hub build --apps-dir hub/apps --out-dir hub/site --template-dir hub/template
```

Open a pull request adding `hub/apps/<id>/` (see [hub/CONTRIBUTING.md](hub/CONTRIBUTING.md)). `.github/workflows/hub-check.yml` validates manifests, blocks symlinks and unsafe paths, runs AST advisory scans, verifies zero-dependency apps without Pillow, and enforces deterministic dual-render offline previews on Python 3.9 and 3.13; `.github/workflows/hub-pages.yml` builds the static gallery (`hub/site/`) in privilege-separated stages (`pack`, zero-permission `render-previews`, `assemble`, and `deploy`) and publishes it to GitHub Pages on push to `main`.

## Phone web uploader and dashboard app

### Phone photo page (`pixer_web.py`)

`pixer_web.py` serves a lightweight mobile web page on the LAN so any phone can send JPEG, PNG, or HEIC/HEIF photos (up to 50 MB) to the frame without an app, plus a `/shown.png` preview of what is currently on the panel:

```bash
python3 pixer_web.py --host 10.1.7.102 --web-port 8000 --min-battery 20
```

Without `--host`, `pixer_web.py` auto-discovers a single frame on the local `/24`. Uploads share the same `/tmp` frame lock with `pixer_upload.py` and the Python SDK so phone uploads and scheduled jobs never collide. Run it only on a trusted LAN.

### Interactive e-ink dashboard app (`cmd/pixer_app.py`)

`cmd/pixer_app.py` is a modular zero-dependency dashboard application built over `pixer.hal.DisplayRenderer` and `internal/` (`FrameCanvas`, switchable Dashboard/Schedule/Status pages, terminal keyboard controls, an optional HTTP web remote with live PNG preview, and live Open-Meteo city weather):

```bash
# Run offline against the local PNG simulator
python3 cmd/pixer_app.py --sim --sim-output ./sim_output

# Show Hangzhou weather and indoor readings. Replace openiot.local with your sensor address.
python3 cmd/pixer_app.py --discover --probe --min-battery 15 --live \
  --local-data --city Hangzhou --sensor-host openiot.local \
  --page-interval 60 --web-port 8080
```

In `--live` mode, the frame cycles through Dashboard → Schedule → Status → Dashboard. Each page stays on screen for 60 seconds after the full refresh completes. Use `--page-interval 120` for two minutes per page or `--page-interval 0` to disable rotation. Selecting a page with the keyboard or web remote restarts the timer. Data polling runs independently every 60 seconds by default (`--poll-interval`).

`--sensor-host` accepts a Daikin G2 (OpenIoT) `.local` hostname or private IPv4 address and enables `--local-data`. Status shows indoor CO₂, temperature, relative humidity, PM2.5, PM10, and TVOC. Missing readings show `--` and are retried on the next sync. Omit this option to run without a sensor.

Use `--no-live-weather` to disable online weather lookups, `--overlay-json` to inject custom headlines and todos, and `--full-refresh-after` to schedule periodic clean refreshes.

## Examples and scheduled cards

### Real-time demos (`examples/`)

Demos using `pixer.draw` require `Pillow>=10.1` and a CJK font (`fonts-noto-cjk` on Raspberry Pi OS). Most support `--preview out.png` to inspect the first frame locally.

| Script | Description |
| --- | --- |
| `examples/clock.py` | Full-screen clock that redraws each minute, or each second with `--seconds`. |
| `examples/dashboard.py` + `examples/notify.py` | Clock plus notification banner; push messages from any script with `python3 examples/notify.py "Title" "Body"`. |
| `examples/progress.py` | Stepwise progress bar demonstrating partial rectangle updates. |
| `examples/radar.py` | Live ADS-B flight map from adsb.fi (Narita by default); each tick moves one aircraft in a ~10 KB partial update (~0.7 s on patched firmware). |
| `examples/claude_sessions.py` | Live monitor for local Claude Code sessions, prompts, tool calls, and replies. |
| `examples/agent_board.py` | Multi-agent session board tracking Claude Code, Antigravity, and Codex transcripts with flash-free updates and token telemetry. |
| `examples/celestial.py` | Offline engraved astronomical ephemeris and 3D lunar orrery (24 Chinese solar terms, bright stars, solar altitude curve, 7-day lunar phase) pairing `firmware="partial"` with `--dither bayer`. |
| `examples/hal_sim_demo.py` | Zero-dependency closed-loop `SimRenderer` HAL demo writing verifiable `frame_001_full.png` and `frame_002_partial.png`. |

![radar.py around Narita: one plane moves at a time, inside a dashed red box](misc/images/radar-demo.gif)

### Always-on Raspberry Pi cards (`misc/`)

<p align="center">
  <img src="misc/images/architecture.png" width="900"
       alt="Architecture: a Raspberry Pi runs pixer_web.py, scheduled English/GitHub Trending/Hacker News cards, and pixer_upload.py over TCP 6000; a Mac mini provides llama.cpp and an HTTPS proxy">
</p>

The `misc/` directory contains headless-Chromium HTML card generators designed to run from cron on a small always-on host (such as a Raspberry Pi) and hand PNGs to `pixer_upload.py`:

| Script | Purpose |
| --- | --- |
| `misc/daily_english.py` | Renders one daily English quote card from subtitle or workplace JSON pools (`misc/english/work-*.json`), tracking shown state in `~/.pixer_english_state.json`. Includes `extract episode.srt` to mine new pools. |
| `misc/github_trending.py` | Summarizes daily GitHub Trending projects via an OpenAI-compatible LLM (`--llm`, e.g., llama.cpp or Ollama) with `prepare` and rotating `next` subcommands. |
| `misc/hacker_news.py` | Summarizes top Hacker News front-page stories and comments via the official HN API + local LLM (`prepare` and `next`). |
| `misc/news_english.py` | Turns last night's `hacker_news.py` `cards.json` into a workplace English learning card (exits 1 when unavailable so cron falls back to `daily_english.py`). |
| `misc/inbox_board.py` | Polls unread Gmail (IMAP), GitHub notifications, and Mattermost mentions using credentials in `~/.config/pixer` (`chmod 600`), filtering sensitive keywords before LLM summarization (`poll`, `take`, `done`). |
| `misc/morning_brief.py` | Combines an `.ics` calendar, unread inbox items, Hacker News, and GitHub Trending into a single editorial morning brief page (local fallback when `--llm` is omitted). |
| `misc/make_test_card.py` | Generates a 16-level grayscale, gradient, and stripe calibration test card. |
| `misc/pixer-deploy.sh` | Cron-driven Raspberry Pi self-updater that fast-forwards `main` only after both GitHub Actions test jobs pass, re-runs tests locally, and restarts `pixer_web.py` when updated. |

## Repository layout

```text
PixerTool/
├── pixer/                  # Installable Python SDK package
│   ├── __init__.py         # Pixer client, diff planner, encode_image, preview, info, firmware helpers
│   ├── render.py           # Structured Text/Card/Dashboard layout renderers (Pillow + zero-dep bitmap)
│   ├── draw.py             # Optional Pillow canvas, CJK font lookup, wrap, and clip helpers
│   ├── hal.py              # DisplayRenderer HAL, PixerRenderer, SimRenderer, frame_to_png
│   ├── mcp.py              # Zero-dependency MCP server (stdio & HTTP) and pixer-mcp CLI
│   └── hub.py              # Pixer Community Hub registry engine, safe installer, and pixer-hub CLI
├── hub/                    # Community app registry (hub/apps/), static gallery template, contributor guide
├── pixer_upload.py         # Standalone CLI uploader, encoder, LAN discovery, Wi-Fi provisioning
├── pixer_firmware.py       # Stock MCU firmware patcher and slot installer/restorer
├── pixer_web.py            # LAN phone photo upload server and /shown.png viewer
├── cmd/pixer_app.py        # Interactive zero-dependency e-ink dashboard CLI
├── internal/               # Dashboard UI kit, pages, data sources, weather, and web remote
├── examples/               # Real-time SDK and HAL demos
├── misc/                   # Cron card generators, test card, deploy script, and README images
├── tests/                  # Full unittest suite
├── PROTOCOL.md             # Reverse-engineered TCP wire format and MCU patch notes
└── pyproject.toml          # Package metadata and CLI entry points
```

## Tests, troubleshooting, and recovery

### Running tests

```bash
python3 -m unittest discover -s tests
```

GitHub Actions (`.github/workflows/ci.yml`) runs the full unittest suite on Python 3.9 and 3.13 with `ffmpeg` and `Pillow>=10.1` installed on every push to `main` and every pull request.

### Troubleshooting

| Error message | Cause and action |
| --- | --- |
| `a different network from 192.168.1.1` | Computer is not joined to the frame's Wi-Fi hotspot. |
| `on the same network ... probably asleep` | Correct network, but the frame is asleep; short-press the power button and retry. |
| `nothing is listening on port 6000` | Another device answered at that IP (often a home router at `192.168.1.1`). |
| `Pixer closed the connection after #TEST#` | On stock LAN firmware (`GBT_170206-1_7.8A`), a router or frame restart causes port 6000 to close connections immediately. Hold the power button for 15 seconds to factory-reset into hotspot mode, then re-run `--setup-wifi`. |
| `connection to Pixer was lost after sending N of M bytes` | Wi-Fi dropped mid-transfer; the frame keeps its previous image. Retry the upload. |
| `did not acknowledge completion` | All bytes arrived; wait a few seconds for the panel to finish refreshing before retrying. |

### Recovering a stuck frame

- **Short press**: power on or wake.
- **Hold 5 seconds**: ordinary restart.
- **Hold 15 seconds**: factory reset into hotspot mode (required before re-running `--setup-wifi` after a router/frame restart on stock `GBT_170206-1_7.8A` or after flashing MCU firmware).
- **Pinhole reset**: use the restart pin shipped with the frame if buttons do not respond.

## Scope, legal note, and license

This repository is an interoperability toolkit for hardware its owners already possess. It reimplements a documented local wire format from scratch and contains no decompiled or proprietary code from the original application. It is not affiliated with, endorsed by, or supported by the makers of Pixer.

Licensed under the [MIT License](LICENSE).
