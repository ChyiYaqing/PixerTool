# Month Calendar · 山水月历

A print-style monthly wall calendar for the 1872 × 1404 Pixer frame. The
header names the month and today's date; the double-ring seal marks today in
the grid. Weekend labels are shaded and adjacent-month dates use lighter
ink. Four-, five-, and six-week months fill the same panel area.

The page is drawn at native resolution, not enlarged from a smaller bitmap:
the main rules are 3 px, the grid and engraved detail use 2 px strokes, and
the type outlines use subpixel coverage resolved to the panel's 16 gray levels.

| English | 中文 |
| --- | --- |
| ![December 2026 with Wednesday the 16th highlighted](preview.png) | ![2026 年 12 月，周三 16 日高亮](preview-zh.png) |

## Preview from a checkout

Run from the root of PixerTool. The gallery uses a fixed instant,
2026-12-16 04:00 UTC. This check renders the frame twice without contacting a device.

```sh
python3 -m pixer.hub check hub/apps/month-calendar --out-png /tmp/month-calendar.png
```

## Run after installation

```sh
# Preview the current local date in Chinese, with Monday in the first column.
pixer-hub run month-calendar --sim-dir ./sim_output \
  --set timezone=Asia/Shanghai --set language=zh

# Use Sunday as the first column and follow New York's local date.
pixer-hub run month-calendar --sim-dir ./sim_output \
  --set timezone=America/New_York --set week_start=sunday
```

To display on a frame, replace `--sim-dir ./sim_output` with `--host FRAME_IP`.
Run again after local midnight to advance the day. The app does not start
a scheduler; if using cron, schedule it according to the host's time zone.

| Setting | Default | Values |
| --- | --- | --- |
| `timezone` | `UTC` | `UTC` always works. Other IANA names require the host's time zone database. |
| `week_start` | `monday` | `monday` or `sunday` |
| `language` | `en` | `en` or `zh` |

## Rendering and type

No network, personal calendar access, Pillow, or system fonts at runtime.
The app draws the monthly engraving and typesets the calendar offline.
The bundled `ink-type.json` contains only the outlines the calendar uses:
Lora Regular and Bold (3.008), DM Mono Regular (1.000), and Noto Serif CJK SC
Regular (2.003). The outlines are distributed under the
[SIL Open Font License 1.1](FONT-LICENSE.txt); the app code is [MIT](LICENSE).

To regenerate the outlines, provide the font files and run the developer
script with FontTools installed. FontTools is not needed to install or run
the app.

```sh
python3 hub/apps/month-calendar/make_type.py Lora-Regular.ttf Lora-Bold.ttf \
  DMMono-Regular.ttf NotoSerifCJK-Regular.ttc
```
