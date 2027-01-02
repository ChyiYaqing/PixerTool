# PixerTool

English | [中文](README_CN.md)

Send pictures to a **G+ Pixer** 7.8-inch e-ink photo frame from macOS or Linux. The frame's own mobile app is discontinued, and PixerTool does not need it. The panel is 1872 x 1404 pixels with 16 grays.

```bash
python3 pixer_upload.py photo.jpg
```

<p align="center">
  <img src="misc/images/pixer-hello.jpg" width="620"
       alt="A G+ Pixer frame displaying an image sent by PixerTool">
</p>

PixerTool also has:

- [patched firmware](#patched-firmware) that updates part of the panel without a flash
- a [Python SDK](#python-sdk) that sends only what changed
- an [MCP server](#mcp-server) for AI agents
- a [community app hub](#community-hub)
- a [web page for phones and a dashboard app](#phone-page-and-dashboard)
- [demos and scheduled cards](#demos-and-scheduled-cards)

## Install

You need Python 3.9 or later, and `ffmpeg` and `ffprobe` on `PATH`. HEIC and HEIF photos need `ffmpeg` 7.1 or later, built with HEVC support. No Python packages are required.

Run PixerTool from a checkout:

```bash
git clone https://github.com/ChyiYaqing/PixerTool.git
cd PixerTool
```

Or install it with pip. The `draw` extra adds Pillow, which `pixer.draw`, most demos, and Chinese text need:

```bash
pip install "pixertool[draw] @ git+https://github.com/ChyiYaqing/PixerTool"
```

The package installs `pixer-upload`, `pixer-firmware`, `pixer-web`, `pixer-mcp`, and `pixer-hub`.

## Send a picture

1. Press the power button once to wake the frame.
2. Join the frame's Wi-Fi hotspot, for example `Pixer 0939`.
3. Check the connection, then send a picture:

   ```bash
   python3 pixer_upload.py --probe
   python3 pixer_upload.py photo.jpg
   ```

![PixerTool uploading an image](misc/images/upload-demo.gif)

### Put the frame on your Wi-Fi

While you are on the frame's hotspot, give it a 2.4 GHz WPA2 network to join. Then go back to that network and find the frame:

```bash
python3 pixer_upload.py --setup-wifi "MyNetwork"
python3 pixer_upload.py --discover
python3 pixer_upload.py photo.jpg --host FRAME_IP
```

In the rest of this page, `FRAME_IP` is the address that `--discover` prints. It scans this computer's `/24` network, and `--discover NETWORK` scans another one. Your router may change it, so reserve the address if you can.

### Options

| Option | What it does |
| --- | --- |
| `--orientation {auto,landscape,portrait}` | Choose the orientation. `auto` follows the picture. |
| `--fit {cover,contain}` | Crop to fill the panel (`cover`, the default), or show the whole picture with margins. |
| `--dither METHOD` | Choose how to reduce the picture to 16 grays. See the next table. |
| `--dry-run`, `--output-bin PATH` | Convert without sending, or save the converted data. |
| `--min-battery PERCENT` | Do not send when the battery is below this level. |
| `--status` | Print the battery level and firmware versions. |
| `--waveform {0-9}` | Redraw without the white fill. `3` does not flash. Needs patched firmware. |
| `--region X,Y,W,H` | Send only a rectangle. It grows to 16-pixel columns and at least 5 KiB. Always add `--waveform 3`, or the whole panel turns white first. Needs patched firmware. |
| `--sleep MINUTES` | Turn the frame off for up to 2184 minutes. It then starts and rejoins Wi-Fi by itself. Until then you cannot wake it over the network. Needs patched firmware `PXV`. |

| `--dither` | Best for |
| --- | --- |
| `app` | The same output as the original app, byte for byte (default). |
| `floyd-steinberg` | Photos with smooth gradients. |
| `atkinson` | Flat areas and strong contrast. |
| `bayer` | Partial updates, because a change never spreads past its own pixels. |
| `none` | Text and line art. |

## Patched firmware

Stock firmware fills the whole panel white and flashes on every upload. `pixer_firmware.py` patches the frame's MCU firmware. The patched frame can:

- redraw without a flash, and redraw only a rectangle
- accept uploads over your Wi-Fi after the frame or the router restarts
- stay on, where stock firmware turns off 5 minutes after it starts on a home network
- report a restart, or an upload from another computer, so that the SDK sends the whole picture again
- sleep for a set time

On a 7.8-inch frame, a clock tick of 36 KB takes about 0.1 seconds to send and then refreshes; ticks sent without a pause take 0.7 seconds each. A whole picture takes about two seconds to send. The patched frame keeps its display controller powered and its Wi-Fi awake, so leave it on USB power.

The patch applies only to `pixer.bin` from version 3.06.2 of the Pixer! app. The file is not in this repository. Extract it from the APK, and charge the frame to at least 30%:

```bash
unzip -j Pixer-3.06.2.apk res/raw/pixer.bin
python3 pixer_firmware.py pixer.bin --install --host FRAME_IP --slot 3
```

> [!WARNING]
> The frame has two firmware slots, 2 and 3. Write only the slot that is not running. If a write to the running slot fails, the frame may have no firmware left to start.

Use `--slot 3` if only the original app has updated the frame. After the first install, leave `--slot` out: the frame reports its slot in `--status`, and the tool writes the other one.

To go back to stock firmware, replace `--install` with `--restore`. Stock firmware does not report its slot, so note the slot that the tool prints for next time. It also stops accepting uploads over your Wi-Fi after the restart. Hold the power button for 15 seconds, then run `--setup-wifi` again.

Then send without a flash:

```bash
python3 pixer_upload.py card.png --host FRAME_IP --waveform 3
python3 pixer_upload.py card.png --host FRAME_IP --waveform 3 --region 1400,40,400,120
```

[PROTOCOL.md](PROTOCOL.md) describes the wire format, every patch, and the disassembly. [IMPOSSIBLE.md](IMPOSSIBLE.md) (in Chinese) lists what still does not work.

## Python SDK

`Pixer.show()` compares the new picture with the last one this computer sent. A local change goes out as one rectangle, and a change over half the panel redraws all of it.

```python
from pixer import Pixer

frame = Pixer.connect(firmware="partial", min_battery=20)  # finds the frame on your network
frame.show("photo.jpg")
frame.show_card("Build #42", badge="PASS", body="All checks passed on main.", progress=1.0)
frame.show_dashboard("Morning", sections=[
    {"title": "Battery", "value": f"{frame.battery()}%"},
    {"title": "Tasks", "items": ["Review the pull request", "Water the plants"]},
])
```

Set `firmware` to what the frame runs: `"stock"`, `"waveform"` (no flash, whole panel only), or `"partial"` (the current patch).

- `show()` takes a file path, encoded image bytes, a PIL image of 1872 x 1404 or 1404 x 1872, or a packed frame. It returns the update it sent, which is `none`, `region`, or `full`.
- Updates without a flash leave a faint ghost. By default, the first change after 30 minutes without a flash redraws the whole panel with one flash. Change this with `full_after` and `full_every`.
- `show_regions()` sends separate changes as separate rectangles.
- `preview()` plans an update without contacting the frame.

The package has three more modules:

- `pixer.render` lays out text, cards, and dashboards. Without Pillow it draws only ASCII.
- `pixer.draw` has a canvas, fonts, and text wrapping for Pillow.
- `pixer.hal` draws to a frame or to PNG files through one interface. `SimRenderer` needs no frame.

Run `python3 -m pydoc pixer` for the full reference.

> [!NOTE]
> Every tool on one computer shares a lock and a copy of the panel in `~/.cache/pixer/shown.png`. Only firmware `PXV` notices uploads from another computer. With other firmware, send from one computer.

## MCP server

`pixer.mcp` lets an AI agent show text, cards, dashboards, and images on the frame. To add it to Claude Code, run this from the checkout:

```bash
claude mcp add pixer -e PIXER_HOST=FRAME_IP -e PIXER_FIRMWARE=partial -- python3 -m pixer.mcp
```

For Claude Desktop, Cursor, and other clients, install the package and add this configuration:

```json
{
  "mcpServers": {
    "pixer": {
      "command": "pixer-mcp",
      "env": {"PIXER_HOST": "FRAME_IP", "PIXER_FIRMWARE": "partial", "PIXER_MIN_BATTERY": "20"}
    }
  }
}
```

`PIXER_FIRMWARE` defaults to `partial`. Set it to `stock` if you have not patched the frame. To try the server without a frame, pass `--sim-dir DIR`, and it writes PNG files there instead.

| Tools | Purpose |
| --- | --- |
| `pixer_show_text`, `pixer_show_card`, `pixer_show_dashboard`, `pixer_show_image` | Draw and show content. |
| `pixer_send_region`, `pixer_clear` | Send a rectangle, or clear the panel. |
| `pixer_discover`, `pixer_status`, `pixer_get_screen`, `pixer_plan_update` | Read state, or plan an update. |

Firmware and Wi-Fi setup are not available to agents.

The server uses stdio by default, and `--transport http` serves `POST /mcp` on `127.0.0.1:8765`. To listen on another address, you must set a token with `--http-token` or `PIXER_MCP_TOKEN`. If clients use a host name, or you listen on `0.0.0.0`, list the names and addresses they use in `--http-allowed-hosts`. Image tools can read files on the server's computer, so let only trusted clients connect. Run `python3 -m pixer.mcp --help` for all options.

## Community hub

[Browse the apps on PixerHub](https://chyiyaqing.github.io/PixerTool/), or use the command line:

```bash
python3 -m pixer.hub list
python3 -m pixer.hub preview pixel-garden -o preview.png
python3 -m pixer.hub install pixel-garden
python3 -m pixer.hub run pixel-garden --host FRAME_IP --firmware partial
```

`preview` downloads a picture and runs no app code. `run` checks the app's hashes, asks for your consent the first time, and runs the app in a separate process that never gets the frame's address. The process is not a sandbox, so read an app before you trust it. `python3 -m pixer.hub cron APP --host FRAME_IP` prints a line for your crontab.

To write an app, see [hub/CONTRIBUTING.md](hub/CONTRIBUTING.md).

## Phone page and dashboard

`pixer_web.py` serves a page where any phone on your network can send a photo:

```bash
python3 pixer_web.py --host FRAME_IP --min-battery 20
```

Open port 8000 on that computer in the phone's browser. The page has no password, so run it only on a network you trust.

`cmd/pixer_app.py` is a dashboard with schedule and status pages, live weather, and an optional web remote. Try it without a frame first:

```bash
python3 cmd/pixer_app.py --sim
python3 cmd/pixer_app.py --host FRAME_IP --live --local-data --city Hangzhou --web-port 8080
```

In `--live` mode it changes the page every 60 seconds. Set `--page-interval 0` to stay on one page. `--sensor-host` adds readings from a Daikin G2 air sensor.

## Demos and scheduled cards

The demos in `examples/` keep the frame up to date while they run. Most need Pillow and a CJK font, which is `fonts-noto-cjk` on Raspberry Pi OS.

| Script | What it shows |
| --- | --- |
| `clock.py` | A large clock, by the minute or with `--seconds`. |
| `dashboard.py`, `notify.py` | A clock with the latest notification, and the command that sends one. |
| `progress.py` | A progress bar. |
| `radar.py` | Live flights on a map. |
| `claude_sessions.py` | What your Claude Code sessions are doing. |
| `agent_board.py` | Claude Code, Antigravity, and Codex sessions on one board. |
| `celestial.py` | The Moon, the stars, and the Chinese solar terms. |
| `hal_sim_demo.py` | `SimRenderer` writing PNG files. Needs no frame and no Pillow. |

![radar.py around Narita: one plane moves at a time, inside a dashed red box](misc/images/radar-demo.gif)

The scripts in `misc/` make one picture at a time, so you can run them from cron. They draw with headless Chrome or Chromium.

| Script | What it makes |
| --- | --- |
| `daily_english.py` | An English phrase from your own subtitles or the included workplace sets. |
| `news_english.py` | An English card from last night's Hacker News cards. |
| `github_trending.py`, `hacker_news.py` | One card for each project or story, summarized by a local LLM. |
| `inbox_board.py` | New Gmail, GitHub, and Mattermost notifications. |
| `morning_brief.py` | Calendar, inbox, and news on one page. |

Run any script with `--help` for its options. `inbox_board.py` reads passwords and tokens from `~/.config/pixer`, so run `chmod 600` on those files.

## Troubleshooting

| Message | What to do |
| --- | --- |
| `a different network from 192.168.1.1` | Join the frame's hotspot, or pass `--host`. |
| `probably asleep` | Press the power button once and retry. |
| `nothing is listening on port 6000` | Another device has that address, often your router. Pass the frame's address with `--host`. |
| `Pixer closed the connection after #TEST#` | Stock firmware does this after a restart on your Wi-Fi. Hold the power button for 15 seconds, then run `--setup-wifi` again. The patched firmware fixes it. |
| `connection to Pixer was lost` | The Wi-Fi dropped during the upload. Send the picture again. |
| `did not acknowledge completion` | The data arrived. Look at the frame before you send it again. |

The power button does three things:

- A short press turns the frame on.
- Holding it for 5 seconds restarts the frame.
- Holding it for 15 seconds erases the Wi-Fi settings and returns the frame to its hotspot.

If the button does nothing, use the pinhole reset.

## Development

```bash
python3 -m unittest discover -s tests
```

CI runs the same tests on Python 3.9 and 3.13.

## License

[MIT](LICENSE). PixerTool is for frames that their owners already have. It contains no code from the original app, and the makers of Pixer have no connection to it.
