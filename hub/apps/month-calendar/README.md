# Month Calendar · 山水月历

A monthly wall calendar for the 1872 × 1404 Pixer frame. The large number is
today's date. Find the same day in the black circle below. Weekends use softer
ink; faint dates belong to the previous or next month. The rows expand or
contract to fit four, five or six weeks.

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

No network, personal calendar access, Pillow or system fonts. The app draws
its own lettering and a mountain range seeded by the month number.
