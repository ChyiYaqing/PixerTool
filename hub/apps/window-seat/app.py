"""A clock and a calendar beside an aircraft window. The view changes each half hour and the colon blinks each second.

views/ holds 48 photographs, credited in CREDITS.md. The cabin is drawn ahead of time by make_cabin.py.
"""

from __future__ import annotations

import calendar
import json
import math
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from itertools import groupby
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PIL import Image, ImageChops, ImageDraw, ImageFont

from pixer import PixerError
from pixer.draw import clip, font

# x, y, width, height. The rectangle around a new view and the new time covers over half the panel, so the SDK
# redraws the panel with its flash and no ghost of the old view stays.
GLASS = (144, 198, 512, 848)
COLUMN = (880, 1800)  # the left and right edge of the clock and the calendar
TIME_BASELINE, COLON_YS = 570, (391, 501)
SONG_LEFT, SONG_BASELINE = 944, 672  # between the time and the calendar
SONG_STEP, SONG_GAP, SONG_REST = 72, 144, 10  # a long song: pixels a second, least pixels between laps, seconds at its start
SONG_FONT = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"  # on macOS; has Korean, which pixer.draw.FONTS lack there
CAPTION = (400, 1236)  # below the window: the middle, and the baseline of the place
GRAY, LIGHT = 85, 119  # two of the panel's 16 grays
WEEKDAYS = {"en": "MTWTFSS", "zh": "一二三四五六日"}
BAYER = (
    0, 32, 8, 40, 2, 34, 10, 42, 48, 16, 56, 24, 50, 18, 58, 26,
    12, 44, 4, 36, 14, 46, 6, 38, 60, 28, 52, 20, 62, 30, 54, 22,
    3, 35, 11, 43, 1, 33, 9, 41, 51, 19, 59, 27, 49, 17, 57, 25,
    15, 47, 7, 39, 13, 45, 5, 37, 63, 31, 55, 23, 61, 29, 53, 21,
)


def view_index(assets: Path, local: datetime) -> int:
    """The photograph for this local date and half hour. 48 views cycle over one day."""
    paths = sorted((assets / "views").glob("[0-9][0-9]-*.jpg"))
    half_hour = local.hour * 2 + local.minute // 30
    return (local.toordinal() * 48 + half_hour) % len(paths)


def view(assets: Path, index: int) -> Image.Image:
    """The photograph for that catalog index, the size of the glass."""
    (path,) = (assets / "views").glob(f"{index:02d}-*.jpg")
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


def write_caption(image: Image.Image, assets: Path, index: int, language: str) -> None:
    """Where the photograph was taken: the place, its country or region, and a line about it."""
    place, about = json.loads((assets / "views" / "captions.json").read_text(encoding="utf-8"))[index][language]
    font_path = str(assets / ("caption-type-zh.ttf" if language == "zh" else "clock-type.ttf"))
    draw = ImageDraw.Draw(image)
    middle, y = CAPTION
    draw.text((middle, y), place, font=ImageFont.truetype(font_path, 48), fill=0, anchor="ms")
    small = ImageFont.truetype(font_path, 34)
    for row, line in enumerate(about.splitlines()):
        draw.text((middle, y + 54 + 46 * row), line, font=small, fill=GRAY, anchor="ms")


def write_clock(image: Image.Image, assets: Path, local: datetime, language: str) -> None:
    """The date in one line, the time below it as large as it fits, and the month with today marked."""
    draw = ImageDraw.Draw(image)
    latin, chinese = str(assets / "clock-type.ttf"), str(assets / "caption-type-zh.ttf")
    left, right = COLUMN
    weekdays = WEEKDAYS[language]
    if language == "zh":
        date = f"{local.month}月{local.day}日 周{weekdays[local.weekday()]}"
    else:
        date = f"{local:%a}, {local:%b} {local.day}"
    x = left + 8
    for ascii_part, run in groupby(date, str.isascii):
        part, face = "".join(run), ImageFont.truetype(latin, 70) if ascii_part else ImageFont.truetype(chinese, 64)
        # The Chinese face is lighter than the figures beside it; the stroke evens them out.
        draw.text((x, 220), part, font=face, fill=GRAY, anchor="ls", stroke_width=0 if ascii_part else 1, stroke_fill=GRAY)
        x += face.getlength(part)

    huge = ImageFont.truetype(latin, 345)
    # Each digit sits in a cell as wide as the widest, so a new minute moves nothing else.
    cell = max(huge.getlength(digit) for digit in "0123456789")
    first, last = left - 24, right + 24  # the cells reach past the column, the ink does not
    for x, digit in zip((first, first + cell, last - 2 * cell, last - cell), f"{local:%H%M}"):
        draw.text((x + cell / 2, TIME_BASELINE), digit, font=huge, fill=0, anchor="ms")

    head = ImageFont.truetype(chinese if language == "zh" else latin, 38)
    number = ImageFont.truetype(latin, 54)
    step = (right - left) / 7
    for column, name in enumerate(weekdays):
        draw.text((left + step * (column + 0.5), 765), name, font=head, fill=LIGHT, anchor="ms")
    for row, week in enumerate(calendar.Calendar().monthdayscalendar(local.year, local.month)):  # up to six, from Monday
        for column, day in enumerate(week):
            if day:
                x, y = left + step * (column + 0.5), 860 + 92 * row
                if day == local.day:
                    disc(image, round(x), y - 19, 43)
                fill = 255 if day == local.day else LIGHT if column > 4 else 0
                draw.text((x, y), str(day), font=number, fill=fill, anchor="ms")


def typeset(song: str) -> tuple[str, ImageFont.FreeTypeFont, int]:
    """The song in the computer's own font, as the app's fonts have few characters, without what that font lacks. And
    the pixels in one lap, or 0 when it fits the line."""
    face = font(46, SONG_FONT)
    missing = bytes(face.getmask("\uffff"))
    song = " ".join(unicodedata.normalize("NFC", song).split())  # a line break would join two words
    song = "".join(char for char in song if bytes(face.getmask(char)) != missing)
    length = math.ceil(face.getlength(song))
    lap = SONG_STEP * math.ceil((length + SONG_GAP) / SONG_STEP)  # whole steps, so the last is as long as the others
    return song, face, lap if length > COLUMN[1] - SONG_LEFT else 0


def song_offset(song: str, turn: int) -> int:
    """How far a song too long for the line has moved at this turn, one a second from when it appeared."""
    lap = typeset(song)[2]
    return SONG_STEP * max(0, turn % (SONG_REST - 1 + lap // SONG_STEP) - SONG_REST + 1) if lap else 0


def write_song(image: Image.Image, song: str, offset: Optional[int]) -> None:
    """A note and the song on one line, moved by offset, or cut to fit when that is None."""
    draw = ImageDraw.Draw(image)
    x, y = COLUMN[0] + 8, SONG_BASELINE
    for head_x, head_y in ((x, y - 16), (x + 24, y - 22)):
        draw.ellipse((head_x, head_y, head_x + 18, head_y + 15), fill=GRAY)
        draw.line((head_x + 16, head_y + 7, head_x + 16, head_y - 22), fill=GRAY, width=4)
    draw.line((x + 15, y - 37, x + 41, y - 43), fill=GRAY, width=7)
    song, face, lap = typeset(song)
    width = COLUMN[1] - SONG_LEFT
    if offset is None:
        song, offset = clip(song, face, width), 0
    edge = 8  # some letters, such as j, reach out of their own width
    line = Image.new("L", (width + 2 * edge, 72), 255)
    for start in (-offset, lap - offset) if lap else (0,):
        ImageDraw.Draw(line).text((edge + start, 52), song, font=face, fill=GRAY, anchor="ls")
    image.paste(line, (SONG_LEFT - edge, y - 52))


def disc(image: Image.Image, x: int, y: int, radius: int) -> None:
    dot = Image.new("L", (radius * 8, radius * 8))  # drawn larger and shrunk, for a smooth edge
    ImageDraw.Draw(dot).ellipse((0, 0, radius * 8 - 1, radius * 8 - 1), fill=255)
    image.paste(0, (x - radius, y - radius), dot.resize((radius * 2, radius * 2), Image.LANCZOS))


def local_time(now: datetime, name: str, preview: bool) -> datetime:
    if not name:  # the computer's own time zone, except in the preview, which is the same everywhere
        return now.astimezone(timezone.utc if preview else None)
    try:
        return now.astimezone(ZoneInfo(name))
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"unknown time zone {name!r}; use an IANA name such as Asia/Shanghai. A computer without time zone data also needs: pip install tzdata") from None


def next_beat(state: Path, song: str) -> tuple[bool, int]:
    """Whether the colon is on, and how far the song has moved.

    Each second changes one of them: a rectangle around both would redraw the time between them. The colon is the
    opposite of last time, and stays on from the second before the song moves. Both go on from last time, not by the
    clock, so a slow upload neither stops the blinking nor makes the song jump."""
    try:
        colon, last_song, turn = json.loads(state.read_text(encoding="utf-8"))
        turn = int(turn)
    except (FileNotFoundError, ValueError, TypeError):  # the first run, or a damaged file
        colon, last_song, turn = True, None, 0
    turn = turn + 1 if song == last_song else 0
    before, offset, after = (song_offset(song, turn + step) for step in (-1, 0, 1))
    if turn and before == offset:
        colon = not colon or offset != after
    state.write_text(json.dumps([colon, song, turn]), encoding="utf-8")
    return colon, offset


def render(ctx) -> Image.Image:
    language = ctx.config["language"]
    if language not in WEEKDAYS:
        raise ValueError(f"language must be en or zh, not {language!r}")
    now, blink = ctx.now, ctx.config["blink"] and not ctx.preview
    if blink:  # draw the next second and hand it over as it starts, so the beat does not depend on how long drawing takes
        beat = int(time.time()) + 1
        now = datetime.fromtimestamp(beat, timezone.utc)
    local = local_time(now, ctx.config["timezone"], ctx.preview)
    index = view_index(ctx.assets_dir, local)
    # Read the song while the rest is drawn, or the colon misses its second.
    reading = ThreadPoolExecutor(1).submit(ctx.now_playing) if ctx.config["music"] else None
    image = Image.new("L", (ctx.width, ctx.height))
    image.paste(view(ctx.assets_dir, index), GLASS[:2])
    with Image.open(ctx.assets_dir / "cabin.png") as cabin:
        gray, cover = cabin.convert("LA").split()
    image.paste(gray, (0, 0), cover)
    write_caption(image, ctx.assets_dir, index, language)
    write_clock(image, ctx.assets_dir, local, language)
    line = ""
    if reading:
        try:
            song = reading.result()
            line = " · ".join(filter(None, (song.title, song.artist))) if song and song.playing else ""
        except PixerError as exc:  # show why, and keep the clock going
            line = str(exc)
    colon, offset = True, None
    if blink:
        colon, offset = next_beat(ctx.data_dir / "beat.json", line)
    if line:
        write_song(image, line, offset)
    if colon:
        for y in COLON_YS:
            disc(image, sum(COLUMN) // 2, y, 22)
    image = dither(image)
    if blink:
        time.sleep(max(0.0, beat - time.time()))
    return image
