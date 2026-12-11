"""The flights over a place on a map, with the list of them beside it, from adsb.fi's open ADS-B data.

Each run asks adsb.fi once and draws every plane where it is now. The coastline is Natural Earth's,
downloaded once (10 MB) to the app's data directory; without it the map is drawn without a coast.
"""

from __future__ import annotations

import http.client
import json
import math
import time
import urllib.request
from datetime import timedelta, timezone
from pathlib import Path
from typing import NamedTuple, Optional

from PIL import Image, ImageDraw

from pixer.draw import SIZE, canvas, clip, font

FEED = "https://opendata.adsb.fi/api/v2/lat/{lat}/lon/{lon}/dist/{radius}"
COAST = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_coastline.geojson"
COAST_MAX_BYTES = 32 * 1024 * 1024
COAST_SECONDS = 30  # the most one run spends downloading the coastline; the next run tries again
COAST_FILE = "ne_10m_coastline.geojson"
AIRPORTS = {  # public reference points of a few airports
    "NRT": (35.7647, 140.3864), "HND": (35.5533, 139.7811), "KIX": (34.4347, 135.2440),
    "HKG": (22.3080, 113.9185), "SZX": (22.6393, 113.8107), "CAN": (23.3924, 113.2988),
    "TPE": (25.0777, 121.2328), "TSA": (25.0694, 121.5525), "PEK": (40.0801, 116.5846),
}
SCOPE = (702, 702, 660)  # the map: center x, y and radius on the panel; the list is to its right
LIST_X = 1416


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


def fetch(where: Map) -> Optional[dict[str, Plane]]:
    """The planes adsb.fi sees now, or None when it cannot be reached."""
    url = FEED.format(lat=where.lat, lon=where.lon, radius=math.ceil(where.radius))
    request = urllib.request.Request(url, headers={"User-Agent": "PixerTool flight-radar"})
    try:
        with urllib.request.urlopen(request, timeout=15) as answer:
            return planes(json.load(answer), where)
    except (OSError, ValueError, http.client.HTTPException):
        return None


def coast_features(data_dir: Path) -> list:
    """Natural Earth's coastline features, downloaded to data_dir the first time; none when that fails."""
    path = data_dir / COAST_FILE
    try:
        if not path.is_file():
            download(path)
        return json.loads(path.read_text(encoding="utf-8"))["features"]
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        path.unlink(missing_ok=True)  # a file that does not read is downloaded again next run
        return []


def download(path: Path) -> None:
    part = path.with_name(path.name + ".part")
    deadline = time.monotonic() + COAST_SECONDS
    try:
        with urllib.request.urlopen(urllib.request.Request(COAST, headers={"User-Agent": "PixerTool"}), timeout=15) as answer, \
                part.open("wb") as sink:
            size = 0
            for chunk in iter(lambda: answer.read(1 << 16), b""):
                size += len(chunk)
                if size > COAST_MAX_BYTES:
                    raise ValueError(f"coastline file exceeds {COAST_MAX_BYTES} bytes")
                if time.monotonic() > deadline:
                    raise TimeoutError(f"coastline download took over {COAST_SECONDS} s")
                sink.write(chunk)
        part.replace(path)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def coastline(features: list, where: Map) -> list[list[tuple[float, float]]]:
    """The coastline near the map, as lines of panel points."""
    lines = []
    for feature in features:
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


def basemap(where: Map, coast: list[list[tuple[float, float]]]) -> Image.Image:
    """The coastline, range rings, bearings and airports."""
    image, draw = canvas()
    x, y, r = SCOPE
    sea = Image.new("L", SIZE, 255)
    shore = ImageDraw.Draw(sea)
    for line in coast:
        shore.line(line, fill=96, width=3)
    inside = Image.new("L", SIZE, 0)
    ImageDraw.Draw(inside).ellipse((x - r, y - r, x + r, y + r), fill=255)
    image.paste(sea, (0, 0), inside)
    small = font(26)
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
            draw.text((px + 16, py + 10), name, font=font(30), fill=0)
    draw.line((LIST_X - 20, 40, LIST_X - 20, SIZE[1] - 40), fill=0, width=2)
    return image


def icon(draw: ImageDraw.ImageDraw, at: tuple[float, float], track: float) -> None:
    """A small plane pointing along its track."""
    x, y = at
    angle = math.radians(track)
    shape = ((0, -22), (14, 14), (0, 6), (-14, 14))  # an arrowhead, nose up
    turned = [(x + px * math.cos(angle) - py * math.sin(angle), y + px * math.sin(angle) + py * math.cos(angle)) for px, py in shape]
    draw.polygon(turned, fill=0)


def draw_flights(image: Image.Image, where: Map, listed: list[Plane], stamp: str) -> Image.Image:
    """Every plane on the map, and the list of them, nearest first, beside it."""
    draw = ImageDraw.Draw(image)
    label = font(26)
    for plane in listed:
        at = where.place(plane.lat, plane.lon)
        icon(draw, at, plane.track)
        if at[0] + 20 + label.getlength(plane.flight) < LIST_X - 30:
            draw.text((at[0] + 20, at[1] - 32), plane.flight, font=label, fill=0)
        else:  # to the left, clear of the list
            draw.text((at[0] - 20, at[1] - 32), plane.flight, font=label, fill=0, anchor="ra")
    face, small = font(34), font(28)
    draw.text((LIST_X, 50), f"{len(listed)} flight{'' if len(listed) == 1 else 's'}", font=font(48), fill=0)
    draw.text((LIST_X, 112), stamp, font=small, fill=0)
    for row, plane in enumerate(listed[:22]):
        top = 170 + row * 54
        draw.text((LIST_X, top), clip(plane.flight, face, 190), font=face, fill=0)
        draw.text((LIST_X + 200, top + 4), f"{plane.feet // 100:03d} {where.miles(plane.lat, plane.lon):3.0f}nm", font=small, fill=0)
    return image


def render(ctx) -> Image.Image:
    lat, lon, radius = ctx.config["center_lat"], ctx.config["center_lon"], ctx.config["radius_nm"]
    if not (-80 < lat < 80 and -180 <= lon <= 180 and 5 <= radius <= 250):
        raise ValueError("center_lat must be between -80 and 80, center_lon between -180 and 180, and radius_nm from 5 to 250")
    where = Map(lat, lon, radius)
    if ctx.preview:  # a saved adsb.fi answer and a few stretches of coast around Narita: no network, no cache
        features = json.loads((ctx.assets_dir / "preview_coastline.json").read_text(encoding="utf-8"))["features"]
        latest = planes(json.loads((ctx.assets_dir / "preview_flights.json").read_text(encoding="utf-8")), where)
    else:
        features, latest = coast_features(ctx.data_dir), fetch(where)
    local = ctx.now.astimezone(timezone(timedelta(hours=ctx.config["utc_offset_hours"])))
    stamp = f"{local:%H:%M}" if latest is not None else f"{local:%H:%M}  adsb.fi unreachable"
    listed = sorted((latest or {}).values(), key=lambda plane: where.miles(plane.lat, plane.lon))
    return draw_flights(basemap(where, coastline(features, where)), where, listed, stamp)
