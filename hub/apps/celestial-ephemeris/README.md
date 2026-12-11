# Celestial Ephemeris

An engraved astronomical almanac for the 1872x1404 panel, computed entirely from the clock with Meeus ephemeris formulas. It is the Pixer Hub port of `examples/celestial.py` (观星历).

- **Left plate**: a shaded 3D Moon in the current phase (flipped for the southern hemisphere), the bright stars above your horizon, and an ecliptic compass with the Sun's current longitude. It changes only on the hour.
- **Right column**: a clock and date, the current solar term (one of the 24 Chinese solar terms, in English) and Moon phase, the day's solar altitude curve with sunrise, solar noon, and sunset, a table of solar altitude, lunar age, illumination, Earth-Moon distance, and the next solar term, and a seven-day phase strip.

## Preview & Check

```bash
pixer-hub check hub/apps/celestial-ephemeris --out-png preview.png
```

## Run & Configure

```bash
pixer-hub install celestial-ephemeris
pixer-hub run celestial-ephemeris --host 192.168.1.42 \
  --set latitude=51.4779 --set longitude=-0.0015 \
  --set location=GREENWICH --set utc_offset_hours=0
```

| Option | Type | Default | Meaning |
| --- | --- | --- | --- |
| `latitude` | number | `35.6762` | Observer latitude in degrees, north positive (-90 to 90). |
| `longitude` | number | `139.6503` | Observer longitude in degrees, east positive (-180 to 180). |
| `location` | string | `"TOKYO"` | Place name shown above the clock. |
| `utc_offset_hours` | number | `9` | Local offset from UTC for the clock, date, sunrise, and sunset. A fixed offset: change it yourself when daylight saving starts or ends. |
| `dither` | string | `"bayer"` | Gray dithering: `bayer` (what the design targets), `none`, `app`, `floyd-steinberg`, or `atkinson`. |

`refresh_minutes` is 1 because the clock shows minutes. On `partial` firmware (the `pixer-hub` default) only the right column changes between hours, so each minute sends a small flash-free region.

## Data, Network & Privacy

No network, no files read or written. Everything is computed from the current time and the configured coordinates.

## Notes

- The preview renders 2026-12-19 15:30 in Tokyo (`preview_at` 06:30 UTC).
- Labels are English and use only ASCII, `°`, and `·`. The app picks Baskerville, Bodoni, and Menlo on macOS, DejaVu on Linux, and falls back to Pillow's bundled font elsewhere, so no glyph renders as a box.
- Differences from `examples/celestial.py`: English labels replace the Chinese ones, the compass ring marks the ecliptic longitudes (0°, 45°, ...) of the eight principal solar terms instead of their Chinese names, local time uses a fixed `utc_offset_hours` instead of the system time zone, and the `--font`, `--host`, `--eink-preview`, and `--contact-sheet` options are gone.
