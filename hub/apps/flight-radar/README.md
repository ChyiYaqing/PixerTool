# Flight Radar

The flights over a place, on a map with range rings, bearings, airports and coastline. Each plane is a small arrow pointing along its track, labelled with its flight number. Beside the map is the list of flights, nearest first: flight number, altitude in hundreds of feet, and distance in nautical miles. Above the list are the count and the time of the update.

Each run asks adsb.fi once and draws every plane where it is at that moment.

## Preview & Check

```bash
pixer-hub check hub/apps/flight-radar --out-png preview.png
```

The preview uses a saved snapshot of flights around Narita (`preview_flights.json`) and a few hand-drawn stretches of coast (`preview_coastline.json`). It never touches the network or the data directory.

## Run & Configure

```bash
pixer-hub install flight-radar
pixer-hub run flight-radar --host 192.168.1.42 \
  --set center_lat=22.31 --set center_lon=113.91 \
  --set radius_nm=30 --set utc_offset_hours=8
```

| Option | Type | Default | Meaning |
| --- | --- | --- | --- |
| `center_lat` | number | `35.77` | Latitude of the middle of the map, between -80 and 80. The default is Narita. |
| `center_lon` | number | `140.39` | Longitude of the middle of the map, between -180 and 180. |
| `radius_nm` | number | `40` | Nautical miles from the middle to the edge of the map, 5 to 250. |
| `utc_offset_hours` | number | `9` | Hours added to UTC for the update time. Set it to match the place on the map. |

The manifest asks for a refresh every 2 minutes. For a faster radar, use `pixer-hub run ... --every 30`.

## Data, network and privacy

- **opendata.adsb.fi**: each run sends the map's center and radius to adsb.fi's open API and gets back the aircraft it sees there. No account or key is involved.
- **raw.githubusercontent.com**: the first live run downloads Natural Earth's 1:10m coastline (about 10 MB) to the app's data directory as `ne_10m_coastline.geojson`, and later runs read it from there. A run spends at most 30 seconds on the download. If it fails, the map is drawn without a coastline and the next run tries again. A cached file that does not read is deleted and downloaded again.
- If adsb.fi cannot be reached, the map is drawn with no planes and the update time reads `adsb.fi unreachable`.

## Coverage

adsb.fi's data comes from volunteer receivers, so coverage depends on the place. Around Narita, Hong Kong, Shenzhen and Taipei it sees 20 to 50 aircraft. Over much of mainland China (Shanghai, Hangzhou, Chengdu) it sees almost none, and around Beijing only a few. Check a center there before relying on it.

## Differences from `examples/radar.py`

The example keeps one connection open and moves one plane per partial refresh, leaving a trail of dots behind each. A hub app draws one frame per run, so this version draws every plane at once and has no trails. The `--data`, `--coastline` and `--font` options are gone. The preview fixtures replace `--data`, and the coastline is cached in the data directory. The list header is in English.
