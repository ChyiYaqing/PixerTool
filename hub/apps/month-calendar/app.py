"""Print-style month calendar for the Pixer's 1872 x 1404 grayscale panel."""

from __future__ import annotations

import calendar
import json
from datetime import timezone
from math import hypot, isqrt
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from month_engraving import draw_engraving
from month_ink import AA, Type
from pixer.render import PANEL_HEIGHT, PANEL_WIDTH
from pixer_upload import pack_4bit


WEEKDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
HAN_DAYS = "一二三四五六日"
MONTHS = ("January", "February", "March", "April", "May", "June",
          "July", "August", "September", "October", "November", "December")
HAN_MONTHS = (*"一二三四五六七八九十", "十一", "十二")
WEEK_STARTS = {"monday": calendar.MONDAY, "sunday": calendar.SUNDAY}

LEFT, RIGHT = 84, PANEL_WIDTH - 84
GRID_TOP, GRID_BOTTOM = 444, PANEL_HEIGHT - 86


class Page:
    def __init__(self):
        self.ink = bytearray([15]) * (PANEL_WIDTH * PANEL_HEIGHT)

    def pixel(self, x, y, shade):
        self.ink[y * PANEL_WIDTH + x] = shade

    def darken(self, x, y, shade):
        i = y * PANEL_WIDTH + x
        if self.ink[i] > shade:
            self.ink[i] = shade

    def rect(self, x, y, width, height, shade):
        data = bytes([shade]) * width
        for row in range(y, y + height):
            start = row * PANEL_WIDTH + x
            self.ink[start:start + width] = data

    def disc(self, cx, cy, radius, shade):
        for dy in range(-radius, radius + 1):
            solid = isqrt((radius - 1) ** 2 - dy * dy) if abs(dy) < radius else -1
            edge = isqrt((radius + 1) ** 2 - dy * dy)
            if solid >= 0:
                self.rect(cx - solid, cy + dy, 2 * solid + 1, 1, shade)
            for dx in range(solid + 1, edge + 1):
                alpha = min(16, max(0, round(16 * (radius + 0.5 - hypot(dx, dy)))))
                for x in (cx - dx, cx + dx) if dx else (cx,):
                    i = (cy + dy) * PANEL_WIDTH + x
                    self.ink[i] = (shade * alpha + self.ink[i] * (16 - alpha) + 8) // 16

    def mask(self, x, y, rows, ink):
        samples = AA * AA
        for dy, coverage in enumerate(rows):
            origin = (y + dy) * PANEL_WIDTH + x
            for dx, c in enumerate(coverage):
                if c:
                    i = origin + dx
                    paper = self.ink[i]
                    self.ink[i] = (ink * c + paper * (samples - c) + samples // 2) // samples


def _heading(page, pen, today, chinese):
    draw_engraving(page, 879, 95, today.month)
    page.rect(LEFT, 84, RIGHT - LEFT, 3, 2)
    if chinese:
        pen.text(page, LEFT, 142, "山水月历", "han", 29, 4, tracking=7)
        end = pen.text(page, LEFT - 3, 260, HAN_MONTHS[today.month - 1] + "月", "han", 117, 0, tracking=2)
        end = pen.text(page, end + 26, 256, str(today.year), "display", 50, 4)
        pen.text(page, end + 10, 257, "年", "han", 38, 4)
        page.disc(LEFT + 6, 321, 5, 0)
        pen.text(page, LEFT + 29, 332, "今日", "han", 32, 3, tracking=4)
        page.rect(LEFT + 114, 320, 16, 2, 7)
        end = pen.text(page, LEFT + 151, 332, "周" + HAN_DAYS[today.weekday()], "han", 32, 0, tracking=3)
        end = pen.text(page, end + 20, 331, str(today.day), "label", 37, 0)
        pen.text(page, end + 7, 332, "日", "han", 32, 0)
    else:
        pen.text(page, LEFT, 144, "MONTH CALENDAR", "label", 27, 4, tracking=5)
        end = pen.text(page, LEFT - 3, 256, MONTHS[today.month - 1], "display", 121, 0, tracking=-1)
        pen.text(page, end + 28, 255, str(today.year), "display", 50, 4)
        page.disc(LEFT + 6, 321, 5, 0)
        pen.text(page, LEFT + 29, 331, "TODAY", "label", 31, 4, tracking=2)
        page.rect(LEFT + 150, 320, 16, 2, 7)
        pen.text(page, LEFT + 187, 331, f"{WEEKDAYS[today.weekday()]} {today.day}", "label", 31, 0, tracking=2)


def _grid(page, pen, today, cal, chinese):
    weeks = cal.monthdatescalendar(today.year, today.month)
    xs = [LEFT + (RIGHT - LEFT) * i // 7 for i in range(8)]
    ys = [GRID_TOP + (GRID_BOTTOM - GRID_TOP) * i // len(weeks) for i in range(len(weeks) + 1)]

    for col, day in enumerate(cal.iterweekdays()):
        cx = (xs[col] + xs[col + 1]) // 2
        weekend = day >= calendar.SATURDAY
        if weekend:
            page.rect(xs[col], 379, xs[col + 1] - xs[col], GRID_TOP - 379, 14)
        if col:
            page.rect(xs[col], GRID_TOP, 2, GRID_BOTTOM - GRID_TOP, 13)
        label = "周" + HAN_DAYS[day] if chinese else WEEKDAYS[day][:3]
        pen.text(page, cx, 423, label, "han" if chinese else "label", 31 if chinese else 34,
                 5 if weekend else 0, center=True, tracking=4)
        for row, week in enumerate(weeks):
            date = week[col]
            cy = (ys[row] + ys[row + 1]) // 2
            if date == today:
                page.disc(cx, cy, 58, 5)
                page.disc(cx, cy, 55, 15)
                page.disc(cx, cy, 50, 0)
                ink = 15
            elif date.month != today.month:
                ink = 9
            else:
                ink = 5 if weekend else 0
            pen.text(page, cx, cy + (25 if date == today else 28), str(date.day), "figures",
                     69 if date == today else 78, ink, center=True)
    for y in ys[1:-1]:
        page.rect(LEFT, y, RIGHT - LEFT, 2, 12)
    page.rect(LEFT, 378, RIGHT - LEFT, 2, 10)
    page.rect(LEFT, GRID_TOP, RIGHT - LEFT, 3, 2)
    page.rect(LEFT, GRID_BOTTOM, RIGHT - LEFT, 3, 2)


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

    faces = json.loads((ctx.assets_dir / "ink-type.json").read_text(encoding="utf-8"))
    page, pen = Page(), Type(faces)
    _heading(page, pen, today, language == "zh")
    _grid(page, pen, today, calendar.Calendar(WEEK_STARTS[week_start]), language == "zh")
    return pack_4bit(page.ink, PANEL_WIDTH, PANEL_HEIGHT)
