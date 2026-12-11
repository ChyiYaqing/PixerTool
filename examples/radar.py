#!/usr/bin/env python3
"""The flights over a place, on a map that stays still: each update moves one plane, a small rectangle.

    python3 examples/radar.py --host 10.1.7.102 --firmware partial          # around Narita
    python3 examples/radar.py --center 22.31,113.91 --radius 30 --preview radar.png

Positions come from adsb.fi's open ADS-B data every 10 seconds; the center is sent to it. Each update
redraws the plane that has drifted furthest from where the panel shows it and leaves a dot where it was,
so the map fills in with tracks. The list of flights beside it changes every 30 seconds, on its own. The
coastline is Natural Earth's, downloaded once (10 MB) to ~/.cache/pixer.
"""

from __future__ import annotations

import collections
import http.client
import json
import math
import os
import sys
import tempfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, Optional

from PIL import Image, ImageDraw

from common import frame, parser, preview, send
from pixer.draw import SIZE, canvas, clip, font

FEED = "https://opendata.adsb.fi/api/v2/lat/{lat}/lon/{lon}/dist/{radius}"
COAST = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_coastline.geojson"
COAST_MAX_BYTES = 32 * 1024 * 1024
COAST_PATH = Path.home() / ".cache" / "pixer" / "ne_10m_coastline.geojson"
NARITA = (35.77, 140.39)
AIRPORTS = {  # public reference points of a few airports
    "NRT": (35.7647, 140.3864), "HND": (35.5533, 139.7811), "KIX": (34.4347, 135.2440),
    "HKG": (22.3080, 113.9185), "SZX": (22.6393, 113.8107), "CAN": (23.3924, 113.2988),
    "TPE": (25.0777, 121.2328), "TSA": (25.0694, 121.5525), "PEK": (40.0801, 116.5846),
}
SCOPE = (702, 702, 660)  # the map: center x, y and radius on the panel; the list is to its right
LIST_X = 1416
POLL, LIST_EVERY = 10.0, 30.0  # seconds
DRIFT = 6  # pixels a plane may be off before it is worth an update
TRAIL = 8  # dots left behind each plane


class Plane(NamedTuple):
    key: str  # the ICAO address
    flight: str
    kind: str  # aircraft type, such as B788
    lat: float
    lon: float
    feet: int
    knots: float
    track: float


class Map(NamedTuple):
    lat: float
    lon: float
    radius: float  # nautical miles from the center to the edge of the map

    def offset(self, lat: float, lon: float) -> tuple[float, float]:
        """Nautical miles east and north of the center, the map being flat this close to it."""
        degrees = (lon - self.lon + 180) % 360 - 180  # the short way, across the date line too
        return degrees * 60 * math.cos(math.radians(self.lat)), (lat - self.lat) * 60

    def place(self, lat: float, lon: float) -> tuple[float, float]:
        """Where a point is on the panel."""
        x, y, r = SCOPE
        east, north = self.offset(lat, lon)
        return x + east / self.radius * r, y - north / self.radius * r

    def miles(self, lat: float, lon: float) -> float:
        return math.hypot(*self.offset(lat, lon))


def planes(data: object, where: Map) -> dict[str, Plane]:
    """The planes in the air on the map in an adsb.fi answer, by ICAO address. An entry it cannot read is left out."""
    found = {}
    entries = data.get("aircraft") or data.get("ac") if isinstance(data, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        try:
            feet = entry["alt_baro"]  # "ground" on the ground
            if isinstance(feet, str) or entry.get("t") == "GND" or float(entry.get("seen_pos") or 0) > 60:
                continue
            track = entry.get("track") if entry.get("track") is not None else entry.get("true_heading")
            plane = Plane(
                str(entry["hex"]), str(entry.get("flight") or entry.get("r") or entry["hex"]).strip(), str(entry.get("t") or ""),
                float(entry["lat"]), float(entry["lon"]), max(0, int(float(feet))), float(entry.get("gs") or 0), float(track or 0),
            )  # float() first: JSON's 1e999 is infinity and a 400-digit number overflows, both raise here
            if not (-90 <= plane.lat <= 90 and -180 <= plane.lon <= 180 and all(math.isfinite(n) for n in plane[5:])
                    and where.miles(plane.lat, plane.lon) <= where.radius):
                continue
        except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
            continue
        found[plane.key] = plane
    return found


def fetch(where: Map, last: dict[str, Plane]) -> dict[str, Plane]:
    """The planes adsb.fi sees now, or the last ones when it cannot be reached."""
    url = FEED.format(lat=where.lat, lon=where.lon, radius=math.ceil(where.radius))
    request = urllib.request.Request(url, headers={"User-Agent": "PixerTool radar demo"})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            return planes(json.load(answer), where)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        print(f"adsb.fi: {exc}", file=sys.stderr, flush=True)
        return last


def coastline(path: Path, where: Map) -> list[list[tuple[float, float]]]:
    """The coastline near the map, as lines of panel points. Downloads Natural Earth's the first time."""
    if not path.is_file():
        print(f"Downloading the coastline to {path} ...", flush=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".part")
        part = Path(tmp)
        try:
            with os.fdopen(fd, "wb") as sink, urllib.request.urlopen(
                urllib.request.Request(COAST, headers={"User-Agent": "PixerTool"}), timeout=300
            ) as answer:
                data = answer.read(COAST_MAX_BYTES + 1)
                if len(data) > COAST_MAX_BYTES:
                    raise ValueError(f"coastline file exceeds {COAST_MAX_BYTES} bytes")
                sink.write(data)
            part.replace(path)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
    lines = []
    for feature in json.loads(path.read_text(encoding="utf-8"))["features"]:
        shape = feature["geometry"]
        for points in shape["coordinates"] if shape["type"] == "MultiLineString" else [shape["coordinates"]]:
            run: list[tuple[float, float]] = []  # a stretch of coast drawn on the map, ended where it leaves
            panel = [where.place(lat, lon) for lon, lat in points]
            around = [(lon - where.lon + 180) % 360 for lon, _ in points]  # degrees from the far meridian, 0 to 360
            for start, end, east, east2 in zip(panel, panel[1:], around, around[1:]):
                if abs(east - east2) < 180 and crosses(start, end):  # not across the far side of the world
                    run[len(run):] = [start, end] if not run else [end]
                elif run:
                    lines.append(run)
                    run = []
            if run:
                lines.append(run)
    return lines


def crosses(start: tuple[float, float], end: tuple[float, float]) -> bool:
    """Whether the panel segment from start to end passes through the map's ring."""
    x, y, r = SCOPE
    (ax, ay), (bx, by) = start, end
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
    return math.hypot(ax + t * dx - x, ay + t * dy - y) <= r


def basemap(args, where: Map, coast: list[list[tuple[float, float]]]) -> Image.Image:
    """What stays still: the coastline, range rings, bearings and airports."""
    image, draw = canvas()
    x, y, r = SCOPE
    sea = Image.new("L", SIZE, 255)
    shore = ImageDraw.Draw(sea)
    for line in coast:
        shore.line(line, fill=96, width=3)
    inside = Image.new("L", SIZE, 0)
    ImageDraw.Draw(inside).ellipse((x - r, y - r, x + r, y + r), fill=255)
    image.paste(sea, (0, 0), inside)
    small = font(26, args.font)
    for ring in range(1, 5):
        radius = r * ring / 4
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline=0 if ring == 4 else 170, width=3 if ring == 4 else 2)
        draw.text((x + 8, y - radius + 6), f"{where.radius * ring / 4:.0f} nm", font=small, fill=120)
    for bearing in range(0, 360, 10):
        angle = math.radians(bearing)
        inner = r - (28 if bearing % 90 == 0 else 14)
        draw.line((x + inner * math.sin(angle), y - inner * math.cos(angle), x + r * math.sin(angle), y - r * math.cos(angle)), fill=0, width=3)
    for name, (lat, lon) in AIRPORTS.items():
        if where.miles(lat, lon) < where.radius * 0.95:
            px, py = where.place(lat, lon)
            draw.rectangle((px - 9, py - 9, px + 9, py + 9), outline=0, width=3)
            draw.text((px + 16, py + 10), name, font=font(30, args.font), fill=0)
    draw.line((LIST_X - 20, 40, LIST_X - 20, SIZE[1] - 40), fill=0, width=2)
    return image


def icon(draw: ImageDraw.ImageDraw, at: tuple[float, float], track: float) -> None:
    """A small plane pointing along its track."""
    x, y = at
    angle = math.radians(track)
    shape = ((0, -22), (14, 14), (0, 6), (-14, 14))  # an arrowhead, nose up
    turned = [(x + px * math.cos(angle) - py * math.sin(angle), y + px * math.sin(angle) + py * math.cos(angle)) for px, py in shape]
    draw.polygon(turned, fill=0)


def render(args, base: Image.Image, where: Map, shown: dict[str, Plane], trails: dict[str, collections.deque],
           listed: list[Plane], stamp: str) -> Image.Image:
    image = base.copy()
    draw = ImageDraw.Draw(image)
    label = font(26, args.font)
    for dots in trails.values():
        for px, py in dots:
            draw.ellipse((px - 3, py - 3, px + 3, py + 3), fill=0)
    for plane in shown.values():
        at = where.place(plane.lat, plane.lon)
        icon(draw, at, plane.track)
        if at[0] + 20 + label.getlength(plane.flight) < LIST_X - 30:
            draw.text((at[0] + 20, at[1] - 32), plane.flight, font=label, fill=0)
        else:  # to the left, clear of the list
            draw.text((at[0] - 20, at[1] - 32), plane.flight, font=label, fill=0, anchor="ra")
    face, small = font(34, args.font), font(28, args.font)
    draw.text((LIST_X, 50), f"{len(listed)} 架航班", font=font(48, args.font), fill=0)
    draw.text((LIST_X, 112), stamp, font=small, fill=0)
    for row, plane in enumerate(listed[:22]):
        top = 170 + row * 54
        draw.text((LIST_X, top), clip(plane.flight, face, 190), font=face, fill=0)
        draw.text((LIST_X + 200, top + 4), f"{plane.feet // 100:03d} {where.miles(plane.lat, plane.lon):3.0f}nm", font=small, fill=0)
    return image


def roster(where: Map, shown: dict[str, Plane], latest: dict[str, Plane]) -> list[Plane]:
    """The planes on the map, nearest first, as adsb.fi last saw them."""
    return sorted((latest.get(key, plane) for key, plane in shown.items()), key=lambda plane: where.miles(plane.lat, plane.lon))


def stale(where: Map, shown: dict[str, Plane], latest: dict[str, Plane]) -> Optional[str]:
    """The plane furthest from where the panel shows it, or None when every plane is close enough."""
    def drift(key: str) -> float:
        if key not in shown or key not in latest:
            return math.inf
        (ax, ay), (bx, by) = where.place(shown[key].lat, shown[key].lon), where.place(latest[key].lat, latest[key].lon)
        return math.hypot(ax - bx, ay - by)

    key = max(shown.keys() | latest.keys(), key=drift, default=None)
    return key if key is not None and drift(key) >= DRIFT else None


def main() -> None:
    cli = parser(__doc__.splitlines()[0])
    cli.add_argument("--center", default=f"{NARITA[0]},{NARITA[1]}", help="LAT,LON of the middle of the map (default: Narita)")
    cli.add_argument("--radius", type=float, default=40.0, help="nautical miles to the edge of the map (default 40)")
    cli.add_argument("--data", type=Path, help="draw this saved adsb.fi answer instead of asking adsb.fi")
    cli.add_argument("--coastline", type=Path, default=COAST_PATH, help=f"a Natural Earth coastline GeoJSON (default {COAST_PATH})")
    args = cli.parse_args()
    try:
        lat, lon = (float(part) for part in args.center.split(","))
    except ValueError:
        cli.error("--center is LAT,LON, such as 35.77,140.39")
    if not (-80 < lat < 80 and -180 <= lon <= 180 and 5 <= args.radius <= 250):
        cli.error("--center must be between 80 S and 80 N, and --radius from 5 to 250 nm")
    where = Map(lat, lon, args.radius)
    base = basemap(args, where, coastline(args.coastline, where))
    latest = planes(json.loads(args.data.read_text(encoding="utf-8")), where) if args.data else fetch(where, {})
    target = frame(args)
    shown = dict(latest)
    trails = collections.defaultdict(lambda: collections.deque(maxlen=TRAIL))
    if target is None:
        return preview(render(args, base, where, shown, trails, roster(where, shown, latest), f"{datetime.now():%H:%M}"), args.preview)
    listed, polled, listed_at = roster(where, shown, latest), time.monotonic(), time.monotonic()
    stamp = f"{datetime.now():%H:%M}"  # changes with the list only, so a moving plane sends only its own rectangle
    failed = not send(target, render(args, base, where, shown, trails, listed, stamp))
    while True:
        if time.monotonic() - polled >= POLL and not args.data:
            polled = time.monotonic()
            latest = fetch(where, latest)
        if failed:  # the panel missed the last picture: send it again
            time.sleep(1)
        elif time.monotonic() - listed_at >= LIST_EVERY:
            listed, listed_at, stamp = roster(where, shown, latest), time.monotonic(), f"{datetime.now():%H:%M}"
        else:
            key = stale(where, shown, latest)
            if key is None:
                time.sleep(1)
                continue
            if key in latest:
                if key in shown:
                    trails[key].append(where.place(shown[key].lat, shown[key].lon))
                shown[key] = latest[key]
            else:
                shown.pop(key)
                trails.pop(key, None)
        failed = not send(target, render(args, base, where, shown, trails, listed, stamp))


if __name__ == "__main__":
    main()
