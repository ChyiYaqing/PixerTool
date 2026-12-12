"""A world clock like macOS's: a grid of analog faces, light by day and dark by night, with city and offset."""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PIL import Image, ImageDraw

from pixer.draw import SIZE, canvas, font

MAX_ZONES = 8
SCALE = 3  # faces are drawn 3x and shrunk, so the hands and ring are smooth
DAY_START, DAY_END = 6, 18  # local hours with a light face


class Zone(NamedTuple):
    label: str
    tz: ZoneInfo


def parse_zones(spec: str) -> list[Zone]:
    """"Label=Area/City, Area/City, ..." -> zones; the label defaults to the city part of the name."""
    zones = []
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        label, _, name = item.rpartition("=")
        name = name.strip()
        try:
            tz = ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"unknown time zone {name!r}; use IANA names such as Europe/London") from None
        zones.append(Zone(label.strip() or name.split("/")[-1].replace("_", " "), tz))
    if not 1 <= len(zones) <= MAX_ZONES:
        raise ValueError(f"timezones must list 1 to {MAX_ZONES} zones, got {len(zones)}")
    return zones


def layout(count: int) -> tuple[int, int]:
    """(columns, rows) of the grid."""
    cols = {1: 1, 2: 2, 3: 3, 4: 2}.get(count, 3 if count <= 6 else 4)
    return cols, math.ceil(count / cols)


def offset_text(local: datetime, home: datetime) -> str:
    """"Today, +8 HRS": the day relative to the first zone and the clock difference from it."""
    days = (local.date() - home.date()).days
    day = {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get(days, f"{days:+d} days")
    minutes = round((local.utcoffset() - home.utcoffset()) / timedelta(minutes=1))
    sign = "-" if minutes < 0 else "+"
    hours, rest = divmod(abs(minutes), 60)
    return f"{day}, {sign}{hours}{f':{rest:02d}' if rest else ''} HRS"


def face(local: datetime, diameter: int) -> Image.Image:
    """An analog clock: black ring, white face and black hands by day; black face and white hands at night."""
    big = diameter * SCALE
    tile = Image.new("L", (big, big), 255)
    draw = ImageDraw.Draw(tile)
    night = not DAY_START <= local.hour < DAY_END
    ink, paper = (255, 0) if night else (0, 255)
    centre = big / 2
    draw.ellipse((0, 0, big - 1, big - 1), fill=paper, outline=0, width=max(2, big // 40))
    for tick in range(12):
        angle = math.radians(tick * 30)
        start = 0.72 if tick % 3 == 0 else 0.80  # the quarter hours are longer and thicker
        sin, cos = math.sin(angle), -math.cos(angle)
        draw.line(
            (centre + sin * start * centre, centre + cos * start * centre,
             centre + sin * 0.90 * centre, centre + cos * 0.90 * centre),
            fill=ink, width=big // (28 if tick % 3 == 0 else 45),
        )
    minute = local.minute + local.second / 60
    hour = local.hour % 12 + minute / 60
    for turn, length, width in ((hour / 12, 0.50, 26), (minute / 60, 0.76, 40)):
        angle = math.radians(turn * 360)
        draw.line(
            (centre, centre, centre + math.sin(angle) * length * centre, centre - math.cos(angle) * length * centre),
            fill=ink, width=big // width,
        )
    dot = big // 28
    draw.ellipse((centre - dot, centre - dot, centre + dot, centre + dot), fill=ink)
    return tile.resize((diameter, diameter), Image.LANCZOS)


def render(ctx):
    zones = parse_zones(str(ctx.config.get("timezones", "")))
    hour24 = bool(ctx.config.get("hour24", True))
    moments = [ctx.now.astimezone(zone.tz) for zone in zones]
    home = moments[0]
    image, draw = canvas()
    width, height = SIZE
    cols, rows = layout(len(zones))
    cell_w, cell_h = width // cols, height // rows
    diameter = int(min(cell_w * 0.62, cell_h * 0.50))
    name_font, time_font, note_font = font(max(40, diameter // 6)), font(max(48, diameter // 4)), font(max(30, diameter // 9))
    for index, (zone, local) in enumerate(zip(zones, moments)):
        row, col = divmod(index, cols)
        # The last row is centred when it holds fewer zones than the others.
        in_row = min(cols, len(zones) - row * cols)
        left = col * cell_w + (cols - in_row) * cell_w // 2
        centre_x, top = left + cell_w // 2, row * cell_h
        free = cell_h - diameter - name_font.size - time_font.size - note_font.size
        y = top + free // 3
        image.paste(face(local, diameter), (centre_x - diameter // 2, y))
        y += diameter + free // 6
        draw.text((centre_x, y), zone.label, font=name_font, fill=0, anchor="mt")
        y += name_font.size + 10
        clock = local.strftime("%H:%M") if hour24 else f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"
        draw.text((centre_x, y), clock, font=time_font, fill=0, anchor="mt")
        y += time_font.size + 10
        draw.text((centre_x, y), offset_text(local, home), font=note_font, fill=96, anchor="mt")
    return image
