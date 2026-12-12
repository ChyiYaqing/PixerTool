# World Clock

A grid of analog clocks in the style of the macOS World Clock. Each face shows a city, its digital time, and how far it is from the first zone ("Today, +8 HRS", "Tomorrow, -5:30 HRS"). A face is white by day (06:00-18:00 local) and black at night.

## Options

| Name | Type | Default | Meaning |
| --- | --- | --- | --- |
| `timezones` | string | Shanghai, London, New York, Tokyo, Sydney, Los Angeles | 1 to 8 comma-separated IANA time zones such as `Europe/London`. Prefix a zone with a label to rename it: `Home=Asia/Shanghai`. The first zone is the reference for the Today/Tomorrow/Yesterday and `+N HRS` line. |
| `hour24` | boolean | `true` | 24-hour digital time. `false` shows 12-hour time with AM/PM. |

The grid adapts to the count: one row for 1 to 3 zones, 2x2 for 4, 3x2 for 5 to 6, 4x2 for 7 to 8. An unknown zone name stops the render with an error that names it.

```bash
pixer-hub run world-clock --host 192.168.1.42 \
  --set timezones="Home=Asia/Shanghai,Europe/Paris,America/Chicago"
```

## Data and privacy

No files, no network. Zone rules come from the system time zone database (`zoneinfo`), so daylight saving is applied automatically. Hosts without it (some minimal containers, Windows) need `pip install tzdata`.

## Preview

The gallery preview is drawn at `preview_at` (2026-06-15 09:30 UTC) with the default zones, so it is the same on every machine.

```bash
pixer-hub check hub/apps/world-clock --out-png preview.png
```

Replaces the single-zone `big-clock`. `refresh_minutes` is 1; there is no second hand because the panel is too slow to show one.
