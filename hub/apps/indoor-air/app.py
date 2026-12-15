"""Indoor Air. Align the clock and sensor digits for partial Pixer updates."""

from __future__ import annotations

import hashlib
import http.client
import random
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from pixer.draw import FONTS, canvas, font
from assessment import BANDS, assess, tvoc_mass
from openiot import UNITS, fetch, local_host

PREVIEW = {"co2": 867, "temperature": 25.9, "humidity": 36.7, "pm25": 10, "pm10": 6, "tvoc": 3}
ROWS = (
    ("co2", 319, "CO2", "CO2", "UBA"),
    ("temperature", 494, "温度", "Temp", "UK"),
    ("humidity", 669, "湿度", "Humidity", "EPA"),
    ("pm25", 844, "PM2.5", "PM2.5", "WHO 24h"),
    ("pm10", 1019, "PM10", "PM10", "WHO 24h"),
    ("tvoc", 1194, "TVOC", "TVOC", "G2"),
)
CJK = any(Path(path).is_file() for path in FONTS)
HELVETICA = Path("/System/Library/Fonts/HelveticaNeue.ttc")
DEJAVU = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


@lru_cache(None)
def face(size, bold=False):
    if HELVETICA.is_file():
        return ImageFont.truetype(str(HELVETICA), size, index=int(bold))
    if DEJAVU.is_file():
        return ImageFont.truetype(str(DEJAVU.with_name("DejaVuSans-Bold.ttf") if bold else DEJAVU), size)
    return ImageFont.load_default(size)


def landscape():
    """Fixed ink layers. A local seed keeps the forest identical across refreshes."""
    rng = random.Random(88)
    w, h = 768, 1404
    image = Image.new("L", (w, h), 238)
    draw = ImageDraw.Draw(image)
    draw.ellipse((376, 348, 674, 646), fill=255)
    for x, y, scale in ((165, 478, 22), (242, 435, 31), (309, 388, 16)):
        draw.line([(x + int(scale * dx), y + int(scale * dy)) for dx, dy in
                   [(-1, -.35), (-.4, -.28), (0, 0), (.35, -.5), (.9, -.82)]], fill=34, width=4)

    def pine(x, y, height, ink):
        trunk = max(1, height // 60)
        draw.polygon([(x - trunk, y), (x, y - height), (x + trunk, y)], fill=ink)
        for i in range(1, 42):
            top = y - height + i * height // 48
            for side in (-1, 1):
                length = int(side * height * (i / 42) ** .8 * rng.uniform(.07, .19))
                tip = top + abs(length) // 2
                draw.polygon([(x, top), (x + length, tip), (x, top + height // 11)], fill=ink)
                if height > 100:
                    for step in range(1, 10):
                        bx = x + length * step // 10
                        by = top + (tip - top) * step // 10
                        draw.line((bx, by, bx + side * rng.randint(2, 10), by + rng.randint(-5, 14)),
                                  fill=ink, width=3)

    for base, slope, ink, trees in ((614, -145, 204, 0), (724, 215, 170, 0), (856, -290, 119, 21),
                                     (969, 368, 68, 42), (1180, -305, 17, 92)):
        ridge = [base + slope * (x / w - .5) for x in range(w)]
        for span in (160, 80, 40, 20, 10, 5, 2):
            noise = [rng.uniform(-.32, .32) * span for _ in range(w // span + 2)]
            for x in range(w):
                k, t = divmod(x, span)
                ridge[x] += noise[k] + (noise[k + 1] - noise[k]) * t / span
        for x, y in enumerate(ridge):
            draw.line((x, int(y), x, h), fill=ink)
            if trees and rng.random() < .25:
                pine(x, int(y) + 5, rng.randint(trees // 3, trees), ink)
    for x, height in ((-5, 430), (56, 355), (111, 512), (173, 302), (249, 256), (704, 516), (751, 465)):
        pine(x, h + 68, height + 68, 0)
    return image


def last_update(ctx, host, received):
    """Remember only the last successful read time, separately for each sensor."""
    key = hashlib.sha256(host.encode("ascii")).hexdigest()[:16]
    path = ctx.data_dir / f"updated-{key}.txt"
    try:
        if received is not None:
            path.write_text(received.isoformat(timespec="seconds"), encoding="ascii")
        else:
            stamp = datetime.fromisoformat(path.read_text(encoding="ascii"))
            if stamp.tzinfo is not None and stamp <= ctx.now:
                return stamp
    except (OSError, ValueError):
        pass
    return received


def render(ctx):
    offset = ctx.config["utc_offset_hours"]
    if not -12 <= offset <= 14:
        raise ValueError("utc_offset_hours must be between -12 and 14")
    host = local_host(ctx.config["sensor_host"], "sensor_host")
    llm = ctx.config["llm_host"]
    if llm:
        llm = local_host(llm, "llm_host")
    zone = timezone(timedelta(hours=offset))
    try:
        values = PREVIEW if ctx.preview else fetch(host)
        status = None if len(values) == len(UNITS) else ("缺测", "Partial")
    except (OSError, ValueError, http.client.HTTPException):
        values = {}
        status = ("离线", "Offline")
    if ctx.preview:
        updated = ctx.now - timedelta(seconds=18)
    else:
        updated = last_update(ctx, host, datetime.now(timezone.utc) if values else None)
    # Compare exactly the digits the user sees on the panel.
    values = {key: round(value, 1) if key in ("temperature", "humidity") else round(value)
              for key, value in values.items()}
    grades, verified = assess(values, "" if ctx.preview else llm, ctx.config["model"])
    # An inference may span a minute boundary. Read the clock again after it finishes.
    now = (ctx.now if ctx.preview else datetime.now(timezone.utc)).astimezone(zone)

    image, draw = canvas()
    image.paste(landscape())

    def label(x, y, zh, en, size, ink=0, stroke=0):
        text, f = (zh, font(size)) if CJK else (en, face(size))
        draw.text((x, y), text, font=f, fill=ink, anchor="lm", stroke_width=stroke)

    def number(y, text, size, limit=380):
        width = face(size, True).getlength(text)
        if width > limit:
            size = int(size * limit / width)
        draw.text((1568, y), text, font=face(size, True), fill=0, anchor="rm")

    label(82, 155, "室内空气", "Indoor Air", 104, stroke=3)
    draw.text((88, 278), "DAIKIN   /   G2", font=face(39, True), fill=68, anchor="lm")

    label(856, 98, "即时对照", "Live readings", 43, stroke=1)
    source = "AI" if verified else "LOCAL" if values else "--"
    draw.text((856, 166), source, font=face(38, True), fill=68, anchor="lm")
    number(126, now.strftime("%H:%M"), 142, limit=386)
    draw.text((1610, 96), now.strftime("%m/%d"), font=face(47, True), anchor="lm", fill=34)
    day = now.weekday()
    label(1610, 163, "星期" + "一二三四五六日"[day], ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[day],
          43, ink=34, stroke=1)

    # Right edges and units never move, even on warm-up, timeout or a date change.
    for y in (231, 756, 1282):
        draw.line((856, y, 1784, y), fill=153, width=2)
    for name, y, zh, en, ref in ROWS:
        title_y = y - 23
        value = values.get(name)
        if name == "co2":
            f = face(55)
            draw.text((856, title_y), "CO", font=f, anchor="lm", fill=0)
            draw.text((856 + f.getlength("CO"), title_y + 22), "2", font=face(33), anchor="lm", fill=0)
        elif name == "tvoc":
            draw.text((856, title_y), en, font=face(48), anchor="lm", fill=0)
        elif name in ("temperature", "humidity"):
            label(856, title_y, zh, en, 55 if CJK else 47, stroke=1)
        else:
            draw.text((856, title_y), en, font=face(55), anchor="lm", fill=0)
        low, high = BANDS[name]
        if name == "co2":
            target = f"<{high + 1}"
        elif low is None:
            target = f"≤{high}"
        else:
            target = f"{low}–{high}"
        if name == "tvoc":
            draw.text((1000, title_y), f"{ref} {target}", font=face(26), anchor="lm", fill=68)
            if value is not None:
                estimate = f"≈{tvoc_mass(value):.1f} µg/m³"
                size = min(34, int(34 * 255 / face(34).getlength(estimate)))
                draw.text((856, y + 39), estimate, font=face(size), anchor="lm", fill=68)
        else:
            draw.text((856, y + 39), f"{ref} {target}", font=face(34),
                      anchor="lm", fill=68)
        unit = UNITS[name]
        if unit == "µg/m³" and not (HELVETICA.is_file() or DEJAVU.is_file()):
            unit = "ug/m3"
        draw.text((1610, y - 23), unit, font=face(43), anchor="lm", fill=68)
        rating = grades.get(name)
        if rating:
            bold = rating in ("Poor", "Severe")
            width = face(40, bold).getlength(rating)
            size = min(40, int(40 * 170 / width))
            draw.text((1610, y + 36), rating, font=face(size, bold), anchor="lm",
                      fill=51 if rating in ("Excellent", "Good") else 0)
        places = 1 if name in ("temperature", "humidity") else 0
        digits = "--" if value is None else f"{value:.{places}f}"
        number(y, digits, 128)
        if value is not None and (value > high or (low is not None and value < low)):
            direction = -1 if value > high else 1
            draw.line((1140, y - 25 * direction, 1140, y + 6 * direction), fill=0, width=9)
            draw.polygon([(1120, y), (1160, y), (1140, y + 27 * direction)], fill=0)

    label(856, 1336, "数据刷新", "Updated", 39, ink=68)
    if status:
        label(1120, 1336, *status, 35 if CJK else 30, stroke=1)
    stamp = "--:--:--"
    if updated is not None:
        local = updated.astimezone(zone)
        stamp = local.strftime("%H:%M:%S" if local.date() == now.date() else "%m/%d %H:%M:%S")
    draw.text((1568, 1336), stamp, font=face(44 if len(stamp) == 8 else 29), anchor="rm", fill=51)
    return image
