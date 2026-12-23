"""A clock on a boarding pass beside an aircraft window. The view changes each hour and the colon blinks each second.

views/ holds one photograph for each hour, credited in CREDITS.md. The cabin is drawn ahead of time by make_cabin.py.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from itertools import groupby
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PIL import Image, ImageChops, ImageDraw, ImageFont

# x, y, width, height. The rectangle around a new view and the new time covers over half the panel, so the SDK
# redraws the panel with its flash and no ghost of the old view stays.
GLASS = (144, 198, 512, 848)
COLUMNS = (904, 1392, 1758)  # the left edge of each printed column, and the right edge of the last
TIME_BASELINE, COLON_YS = 580, (414, 518)
CAPTION = (400, 1236)  # below the window: the middle, and the baseline of the place
GRAY = 85  # of the labels, one of the panel's 16 grays
LABELS = {
    "en": ("LOCAL TIME", "DATE", "DAY", "WEEK", "DAY OF YEAR"),
    "zh": ("当地时间", "日期", "星期", "周数", "今年第几天"),
}
BAYER = (
    0, 32, 8, 40, 2, 34, 10, 42, 48, 16, 56, 24, 50, 18, 58, 26,
    12, 44, 4, 36, 14, 46, 6, 38, 60, 28, 52, 20, 62, 30, 54, 22,
    3, 35, 11, 43, 1, 33, 9, 41, 51, 19, 59, 27, 49, 17, 57, 25,
    15, 47, 7, 39, 13, 45, 5, 37, 63, 31, 55, 23, 61, 29, 53, 21,
)


def view(assets: Path, hour: int) -> Image.Image:
    """The photograph for that hour, the size of the glass."""
    (path,) = (assets / "views").glob(f"{hour:02d}-*.jpg")
    with Image.open(path) as photo:
        return photo.convert("L")


def dither(image: Image.Image) -> Image.Image:
    """To the panel's 16 grays with a pattern fixed to the panel, so what stands still never changes."""
    tile = Image.new("L", (8, 8))
    tile.putdata([value * 17 // 64 for value in BAYER])
    pattern = Image.new("L", image.size)
    pattern.paste(tile, (0, 0))
    size = 8  # doubled until it covers the picture
    while size < max(image.size):
        square = pattern.crop((0, 0, size, size))
        for corner in ((size, 0), (0, size), (size, size)):
            pattern.paste(square, corner)
        size *= 2
    return ImageChops.add(image, pattern).point([value // 17 * 17 for value in range(256)])


def write_caption(image: Image.Image, assets: Path, hour: int, language: str) -> None:
    """Where the photograph was taken: the place, its country or region, and a line about it."""
    place, about = json.loads((assets / "views" / "captions.json").read_text(encoding="utf-8"))[hour][language]
    font_path = str(assets / ("caption-type-zh.ttf" if language == "zh" else "clock-type.ttf"))
    draw = ImageDraw.Draw(image)
    middle, y = CAPTION
    draw.text((middle, y), place, font=ImageFont.truetype(font_path, 48), fill=0, anchor="ms")
    small = ImageFont.truetype(font_path, 34)
    for row, line in enumerate(about.splitlines()):
        draw.text((middle, y + 54 + 46 * row), line, font=small, fill=GRAY, anchor="ms")


def zone_name(local: datetime) -> str:
    """"UTC+8", "UTC-3:30"."""
    minutes = round(local.utcoffset().total_seconds() / 60)
    hours, rest = divmod(abs(minutes), 60)
    return f"UTC{'-' if minutes < 0 else '+'}{hours}{f':{rest:02d}' if rest else ''}"


def write_pass(image: Image.Image, assets: Path, local: datetime, language: str, colon: bool) -> None:
    """Print the time and date on the boarding pass."""
    draw = ImageDraw.Draw(image)
    left, middle, right = COLUMNS
    latin, chinese = str(assets / "clock-type.ttf"), str(assets / "caption-type-zh.ttf")
    small, large, huge = (ImageFont.truetype(latin, size) for size in (40, 112, 322))
    small_zh, large_zh = (ImageFont.truetype(chinese, size) for size in (40, 88))

    def label(x: float, y: int, text: str) -> None:
        for char in text:  # spaced out, as on a ticket
            face = small if char.isascii() else small_zh
            draw.text((x, y), char, font=face, fill=GRAY, anchor="ls")
            x += face.getlength(char) + 5

    def value(x: float, y: int, text: str) -> None:
        x -= draw.textbbox((0, 0), text[0], font=large if text[0].isascii() else large_zh, anchor="ls")[0]  # ink on the column's edge
        for ascii_part, run in groupby(text, str.isascii):
            part, face = "".join(run), large if ascii_part else large_zh
            # The Chinese face is lighter than the figures beside it; the stroke evens them out.
            draw.text((x, y), part, font=face, fill=0, anchor="ls", stroke_width=0 if ascii_part else 1, stroke_fill=0)
            x += face.getlength(part)

    time_label, date_label, day_label, week_label, year_day_label = LABELS[language]
    zone = zone_name(local)
    label(left, 210, time_label)
    label(right - sum(small.getlength(char) + 5 for char in zone) + 5, 210, zone)
    # Each digit sits in a cell as wide as the widest, so a new minute moves nothing else.
    cell = max(huge.getlength(digit) for digit in "0123456789")
    for x, digit in zip((left, left + cell, right - 2 * cell, right - cell), f"{local:%H%M}"):
        draw.text((x + cell / 2, TIME_BASELINE), digit, font=huge, fill=0, anchor="ms")
    if colon:
        dot = Image.new("L", (176, 176))  # drawn larger and shrunk, for a smooth edge
        ImageDraw.Draw(dot).ellipse((0, 0, 175, 175), fill=255)
        dot = dot.resize((44, 44), Image.LANCZOS)
        for y in COLON_YS:
            image.paste(0, ((left + right) // 2 - 22, y - 22), dot)
    if language == "zh":
        date, day = f"{local.month}月{local.day}日", "周" + "一二三四五六日"[local.weekday()]
    else:
        date, day = f"{local.day} {local:%b}".upper(), f"{local:%a}".upper()
    fields = (
        (left, 846, date_label, date),
        (middle, 846, day_label, day),
        (left, 1102, week_label, str(local.isocalendar()[1])),
        (middle, 1102, year_day_label, str(local.timetuple().tm_yday)),
    )
    for x, y, name, text in fields:
        label(x, y, name)
        value(x, y + 108, text)


def local_time(now: datetime, name: str, preview: bool) -> datetime:
    if not name:  # the computer's own time zone, except in the preview, which is the same everywhere
        return now.astimezone(timezone.utc if preview else None)
    try:
        return now.astimezone(ZoneInfo(name))
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"unknown time zone {name!r}; use an IANA name such as Asia/Shanghai. A computer without time zone data also needs: pip install tzdata") from None


def next_colon(state: Path) -> bool:
    """The opposite of last time. By odd and even seconds, a second lost to a slow upload would stop the blinking for three."""
    colon = not state.exists()
    if colon:
        state.touch()
    else:
        state.unlink(missing_ok=True)
    return colon


def render(ctx) -> Image.Image:
    language = ctx.config["language"]
    if language not in LABELS:
        raise ValueError(f"language must be en or zh, not {language!r}")
    now, blink = ctx.now, ctx.config["blink"] and not ctx.preview
    if blink:  # draw the next second and hand it over as it starts, so the beat does not depend on how long drawing takes
        beat = int(time.time()) + 1
        now = datetime.fromtimestamp(beat, timezone.utc)
    local = local_time(now, ctx.config["timezone"], ctx.preview)
    image = Image.new("L", (ctx.width, ctx.height))
    image.paste(view(ctx.assets_dir, local.hour), GLASS[:2])
    with Image.open(ctx.assets_dir / "cabin.png") as cabin:
        gray, cover = cabin.convert("LA").split()
    image.paste(gray, (0, 0), cover)
    write_caption(image, ctx.assets_dir, local.hour, language)
    colon = next_colon(ctx.data_dir / "colon") if blink else True
    write_pass(image, ctx.assets_dir, local, language, colon)
    image = dither(image)
    if blink:
        time.sleep(max(0.0, beat - time.time()))
    return image
