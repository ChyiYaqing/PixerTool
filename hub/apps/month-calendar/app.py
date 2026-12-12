"""A monthly desk calendar for Pixer, drawn without fonts or image libraries."""

from __future__ import annotations

import calendar
import math
import random
from datetime import timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pixer.render import PANEL_HEIGHT, PANEL_WIDTH
from pixer_upload import pack_4bit


WEEKDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
WEEK_STARTS = {"monday": calendar.MONDAY, "sunday": calendar.SUNDAY}

# Original pen strokes on a 12 x 18 grid (18 x 18 for Chinese). Pairs are
# line endpoints, quadruples are quadratic control/end points; None lifts the pen.
GLYPHS = {
    "0": [(6, 0), (12, 0, 12, 7), (12, 11), (12, 18, 6, 18), (0, 18, 0, 11), (0, 7), (0, 0, 6, 0)],
    "1": [(1, 4), (7, 0), (7, 18), None, (2, 18), (12, 18)],
    "2": [(0, 4), (1, 0, 6, 0), (12, 0, 12, 5), (12, 8, 8, 11), (0, 18), (12, 18)],
    "3": [(0, 0), (12, 0), (5, 8), (7, 8), (12, 8, 12, 13), (12, 18, 6, 18), (2, 18, 0, 15)],
    "4": [(9, 18), (9, 0), (0, 12), (12, 12)],
    "5": [(11, 0), (1, 0), (0, 9), (2, 7, 6, 7), (12, 7, 12, 12), (12, 18, 6, 18), (2, 18, 0, 15)],
    "6": [(10, 0), (0, 6, 0, 12), (0, 18, 6, 18), (12, 18, 12, 12.5), (12, 7, 6, 7), (0, 7, 0, 12)],
    "7": [(0, 0), (12, 0), (3, 18)],
    "8": [(6, 8), (-1, 8, -1, 13), (-1, 18, 6, 18), (13, 18, 13, 13), (13, 8, 6, 8),
          (0.5, 8, 0.5, 4), (0.5, 0, 6, 0), (11.5, 0, 11.5, 4), (11.5, 8, 6, 8)],
    "9": [(2, 18), (12, 12, 12, 6), (12, 0, 6, 0), (0, 0, 0, 5.5), (0, 11, 6, 11), (12, 11, 12, 6)],
    "A": [(0, 18), (6, 0), (12, 18), None, (2, 12), (10, 12)],
    "B": [(0, 0), (0, 18), (7, 18), (12, 18, 12, 13), (12, 8, 7, 8), (0, 8),
          None, (7, 8), (11, 8, 11, 4), (11, 0, 7, 0), (0, 0)],
    "C": [(12, 3), (11, 0, 6, 0), (0, 0, 0, 7), (0, 11), (0, 18, 6, 18), (10, 18, 12, 15)],
    "D": [(0, 0), (0, 18), (5, 18), (12, 18, 12, 10), (12, 8), (12, 0, 5, 0), (0, 0)],
    "E": [(12, 0), (0, 0), (0, 18), (12, 18), None, (0, 9), (10, 9)],
    "F": [(12, 0), (0, 0), (0, 18), None, (0, 9), (10, 9)],
    "G": [(12, 3), (11, 0, 6, 0), (0, 0, 0, 7), (0, 11), (0, 18, 6, 18), (10, 18, 12, 16), (12, 10), (7, 10)],
    "H": [(0, 0), (0, 18), None, (12, 0), (12, 18), None, (0, 9), (12, 9)],
    "I": [(2, 0), (10, 0), None, (6, 0), (6, 18), None, (2, 18), (10, 18)],
    "J": [(12, 0), (12, 12), (12, 18, 6, 18), (0, 18, 0, 13)],
    "L": [(0, 0), (0, 18), (12, 18)],
    "M": [(0, 18), (0, 0), (6, 11), (12, 0), (12, 18)],
    "N": [(0, 18), (0, 0), (12, 18), (12, 0)],
    "P": [(0, 18), (0, 0), (7, 0), (12, 0, 12, 5), (12, 10, 7, 10), (0, 10)],
    "R": [(0, 18), (0, 0), (7, 0), (12, 0, 12, 5), (12, 10, 7, 10), (0, 10), None, (6, 10), (12, 18)],
    "S": [(12, 2), (10, 0, 6, 0), (0, 0, 0, 4), (0, 8, 6, 9), (12, 10, 12, 14), (12, 18, 6, 18), (2, 18, 0, 16)],
    "T": [(0, 0), (12, 0), None, (6, 0), (6, 18)],
    "U": [(0, 0), (0, 12), (0, 18, 6, 18), (12, 18, 12, 12), (12, 0)],
    "V": [(0, 0), (6, 18), (12, 0)],
    "W": [(0, 0), (2, 18), (6, 7), (10, 18), (12, 0)],
    "Y": [(0, 0), (6, 9), (12, 0), None, (6, 9), (6, 18)],
    "一": [(0, 9), (18, 9)],
    "二": [(2, 3), (16, 3), None, (0, 15), (18, 15)],
    "三": [(1, 2), (17, 2), None, (3, 9), (15, 9), None, (0, 16), (18, 16)],
    "四": [(1, 2), (17, 2), (17, 16), (1, 16), (1, 2), None, (7, 2), (7, 11, 2, 12),
          None, (11, 2), (11, 11), (16, 11)],
    "五": [(1, 1), (17, 1), None, (8, 1), (5, 17), None, (2, 8), (14, 8), (14, 17), None, (0, 17), (18, 17)],
    "六": [(8, 0), (10, 3), None, (0, 6), (18, 6), None, (6, 10), (1, 17), None, (12, 10), (17, 17)],
    "日": [(3, 1), (15, 1), (15, 17), (3, 17), (3, 1), None, (3, 9), (15, 9)],
    "月": [(1, 18), (4, 15, 4, 9), (4, 1), (15, 1), (15, 17), (11, 17),
          None, (4, 6), (15, 6), None, (4, 11), (15, 11)],
    "年": [(5, 0), (1, 6), None, (3, 3), (17, 3), None, (4, 13), (4, 8), (16, 8),
          None, (0, 13), (18, 13), None, (11, 3), (11, 18)],
    "周": [(0, 18), (2, 15, 2, 10), (2, 1), (17, 1), (17, 17), (14, 17), None,
          (5, 5), (14, 5), None, (9, 3), (9, 8), None, (4, 8), (15, 8),
          None, (6, 11), (13, 11), (13, 15), (6, 15), (6, 11)],
}
GLYPHS["O"] = GLYPHS["0"]


class Page:
    def __init__(self):
        self.ink = bytearray([15]) * (PANEL_WIDTH * PANEL_HEIGHT)

    def rule(self, x, y, width, shade, height=1):
        for row in range(y, y + height):
            start = row * PANEL_WIDTH + x
            self.ink[start:start + width] = bytes([shade]) * width

    def disc(self, cx, cy, radius, shade):
        for dy in range(-radius, radius + 1):
            dx = math.isqrt(radius**2 - dy**2)
            self.rule(cx - dx, cy + dy, 2 * dx + 1, shade)

    def stroke(self, points, x, y, scale, radius, shade):
        pen = None
        for point in points:
            if point is None:
                pen = None
                continue
            end = x + point[-2] * scale, y + point[-1] * scale
            if pen is not None:
                a, b = pen
                c, d = end
                if len(point) == 4:
                    u, v = x + point[0] * scale, y + point[1] * scale
                else:
                    u, v = (a + c) / 2, (b + d) / 2
                steps = math.ceil(math.hypot(a - u, b - v) + math.hypot(u - c, v - d))
                for i in range(steps + 1):
                    t = i / steps
                    s = 1 - t
                    px = round(s * s * a + 2 * s * t * u + t * t * c)
                    py = round(s * s * b + 2 * s * t * v + t * t * d)
                    self.disc(px, py, radius, shade)
            pen = end

    def text(self, x, y, text, size, radius, shade=0, *, center=False, tracking=6):
        scale = size / 18
        widths = [(12 if ch.isascii() else 18) * scale for ch in text]
        if center:
            x -= (sum(widths) + tracking * scale * (len(text) - 1)) / 2
        for ch, width in zip(text, widths):
            if ch != " ":
                self.stroke(GLYPHS[ch], x, y, scale, radius, shade)
            x += width + tracking * scale


def landscape(page, month):
    """Layer broken ridgelines back to front; use a local seed, never the host clock."""
    rng = random.Random(month)
    page.disc(1374, 166, 107, 9)
    for x, y, size in ((1080, 122, 1), (1134, 91, 0.7), (1164, 136, 0.6)):
        page.stroke([(0, 0), (16, -4, 25, 9), (34, -7, 50, -7)], x, y, size, 2, 2)

    base = 370
    for start, shade, heights in (
        (720, 12, [0, 40, 60, 148, 114, 215, 135, 172, 115, 270, 188]),
        (905, 9, [0, 58, 105, 156, 87, 106, 62, 179, 223, 169]),
        (1010, 6, [0, 56, 79, 44, 88, 137, 91, 143, 160]),
        (1110, 3, [0, 25, 41, 77, 110, 95, 128]),
        (1350, 1, [0, 16, 29, 32, 63, 66]),
    ):
        # Interpolate the skyline, then add successively finer features.
        width = PANEL_WIDTH - start
        ridge = []
        for x in range(width):
            i, frac = divmod(x * (len(heights) - 1), width)
            ridge.append(heights[i] + frac / width * (heights[i + 1] - heights[i]))
        for step in (70, 31, 13, 6, 2):
            noise = [rng.uniform(-0.6, 0.6) * step for _ in range(width // step + 2)]
            for x in range(width):
                i, frac = divmod(x, step)
                ridge[x] += (noise[i] + frac / step * (noise[i + 1] - noise[i])) * min(x / 120, 1)
        for x, height in enumerate(ridge, start):
            h = max(0, round(height))
            column_end = base * PANEL_WIDTH + x
            page.ink[column_end - h * PANEL_WIDTH:column_end:PANEL_WIDTH] = bytes([shade]) * h


def render(ctx) -> bytes:
    zone = ctx.config["timezone"].strip()
    try:
        tz = timezone.utc if zone == "UTC" else ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError(f"Unknown time zone {zone!r}; use UTC or an IANA name like Asia/Shanghai") from None
    today = ctx.now.astimezone(tz).date()
    week_start = ctx.config["week_start"].strip().lower()
    if week_start not in WEEK_STARTS:
        raise ValueError("week_start must be monday or sunday")
    language = ctx.config["language"].strip().lower()
    if language not in ("en", "zh"):
        raise ValueError("language must be en or zh")
    chinese = language == "zh"
    days = "一二三四五六日" if chinese else WEEKDAYS
    cal = calendar.Calendar(WEEK_STARTS[week_start])
    weeks = cal.monthdatescalendar(today.year, today.month)

    page = Page()
    landscape(page, today.month)
    page.text(80, 85, f"{today.day:02}", 196, 15, tracking=5)
    page.rule(460, 76, 3, 8, 214)
    title = f"{today.year}年{today.month}月" if chinese else f"{MONTHS[today.month - 1]} {today.year}"
    weekday = "周" + days[today.weekday()] if chinese else days[today.weekday()]
    page.text(526, 102, title, 54, 4)
    page.text(526, 212, weekday, 50 if chinese else 39, 2 if chinese else 3, 4, tracking=8)

    margin = 68
    cell = (PANEL_WIDTH - 2 * margin) // 7
    top = 486
    row_height = (PANEL_HEIGHT - top - 48) // len(weeks)
    size = min(70, row_height * 2 // 5)
    page.rule(margin, top, cell * 7, 1, 3)
    for col, day in enumerate(cal.iterweekdays()):
        x = margin + col * cell + cell // 2
        page.text(x, 410, days[day][:3], 38, 2, 5 if day >= 5 else 0, center=True)
        for row, week in enumerate(weeks):
            date = week[col]
            y = top + row * row_height + row_height // 2
            shade = 5 if day >= 5 else 0
            if date == today:
                page.disc(x, y, min(80, row_height // 2 - 8), 0)
                shade = 15
            elif date.month != today.month:
                shade = 11
            digit_height = size - 6 if date == today else size
            page.text(x, y - digit_height // 2, str(date.day), digit_height, 5, shade, center=True, tracking=5)
    for row in range(1, len(weeks)):
        page.rule(margin, top + row * row_height, cell * 7, 11, 2)
    return pack_4bit(page.ink, PANEL_WIDTH, PANEL_HEIGHT)
