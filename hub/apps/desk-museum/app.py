"""Hang one ordinary desk object as a museum piece."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PIL import ImageDraw, ImageOps

from pixer.draw import canvas, font, wrap


INK = 16
MID = 72
PAPER = 255
VITRINE = (72, 168, 1048, 1236)


def _zone(name: str):
    text = str(name or "").strip()
    if not text:
        return datetime.now().astimezone().tzinfo
    try:
        return ZoneInfo(text)
    except ZoneInfoNotFoundError:
        return timezone.utc


def _local(now: datetime, tz) -> datetime:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(tz)


def _index(label: str, count: int) -> int:
    digest = hashlib.sha256(label.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % count


def _stapler(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.rounded_rectangle((cx - 250, cy + 40, cx + 250, cy + 130), radius=18, outline=INK, width=7)
    draw.rounded_rectangle((cx - 230, cy - 70, cx + 210, cy + 50), radius=22, outline=INK, width=7)
    draw.polygon([(cx - 230, cy - 10), (cx - 300, cy + 20), (cx - 230, cy + 50)], outline=INK)
    draw.line((cx - 230, cy - 10, cx - 300, cy + 20, cx - 230, cy + 50), fill=INK, width=7)
    draw.rectangle((cx - 40, cy + 58, cx + 40, cy + 78), outline=INK, width=5)
    draw.arc((cx + 150, cy - 40, cx + 230, cy + 40), 280, 80, fill=INK, width=7)


def _cable(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.rounded_rectangle((cx - 268, cy - 214, cx - 198, cy - 154), radius=8, outline=INK, width=6)
    draw.line((cx - 198, cy - 184, cx - 150, cy - 150), fill=INK, width=10)
    draw.arc((cx - 220, cy - 160, cx + 40, cy + 80), 200, 80, fill=INK, width=10)
    draw.arc((cx - 80, cy - 80, cx + 220, cy + 180), 20, 260, fill=INK, width=10)
    draw.arc((cx - 160, cy - 20, cx + 80, cy + 200), 120, 400, fill=INK, width=10)
    draw.rounded_rectangle((cx + 168, cy + 86, cx + 248, cy + 156), radius=8, fill=PAPER, outline=INK, width=6)
    draw.rectangle((cx + 248, cy + 108, cx + 286, cy + 134), fill=PAPER, outline=INK, width=5)


def _teaspoon(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.ellipse((cx - 70, cy - 210, cx + 70, cy - 40), outline=INK, width=7)
    draw.ellipse((cx - 42, cy - 182, cx + 42, cy - 78), outline=MID, width=4)
    draw.polygon(
        [(cx - 16, cy - 48), (cx + 16, cy - 48), (cx + 10, cy + 210), (cx - 10, cy + 210)],
        outline=INK,
    )
    draw.line((cx - 16, cy - 48, cx - 10, cy + 210), fill=INK, width=7)
    draw.line((cx + 16, cy - 48, cx + 10, cy + 210), fill=INK, width=7)
    draw.arc((cx - 18, cy + 188, cx + 18, cy + 230), 0, 180, fill=INK, width=7)


def _remote(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.rounded_rectangle((cx - 110, cy - 250, cx + 110, cy + 250), radius=28, outline=INK, width=7)
    draw.ellipse((cx - 28, cy - 210, cx + 28, cy - 154), outline=INK, width=6)
    for row in range(4):
        for col in range(3):
            x = cx - 62 + col * 62
            y = cy - 110 + row * 70
            draw.rounded_rectangle((x - 18, y - 18, x + 18, y + 18), radius=6, outline=INK, width=5)


def _mug(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.rounded_rectangle((cx - 150, cy - 140, cx + 90, cy + 180), radius=24, outline=INK, width=7)
    draw.line((cx + 90, cy - 30, cx + 140, cy - 30), fill=INK, width=8)
    draw.arc((cx + 80, cy - 30, cx + 200, cy + 90), 270, 90, fill=INK, width=8)
    draw.line((cx + 90, cy + 90, cx + 140, cy + 90), fill=INK, width=8)
    draw.arc((cx - 130, cy - 168, cx + 70, cy - 108), 200, 340, fill=INK, width=6)
    draw.line((cx - 120, cy - 140, cx + 60, cy - 140), fill=INK, width=6)


def _one_key(draw: ImageDraw.ImageDraw, x: int, y: int, tilt: int) -> None:
    draw.ellipse((x - 46, y - 46, x + 46, y + 46), outline=INK, width=8)
    draw.ellipse((x - 16, y - 16, x + 16, y + 16), outline=INK, width=6)
    draw.line((x, y + 46, x + tilt, y + 250), fill=INK, width=10)
    tip_x = x + tilt
    draw.rectangle((tip_x - 8, y + 210, tip_x + 36, y + 232), outline=INK, width=6)
    draw.rectangle((tip_x - 8, y + 168, tip_x + 24, y + 188), outline=INK, width=6)


def _keys(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.ellipse((cx - 78, cy - 250, cx + 78, cy - 94), outline=INK, width=8)
    draw.ellipse((cx - 28, cy - 200, cx + 28, cy - 144), outline=INK, width=6)
    _one_key(draw, cx - 52, cy - 118, -16)
    _one_key(draw, cx + 58, cy - 108, 14)


def _glasses(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.ellipse((cx - 250, cy - 90, cx - 30, cy + 110), outline=INK, width=8)
    draw.ellipse((cx + 30, cy - 90, cx + 250, cy + 110), outline=INK, width=8)
    draw.arc((cx - 40, cy - 20, cx + 40, cy + 50), 200, 340, fill=INK, width=7)
    draw.line((cx - 250, cy - 10, cx - 310, cy - 50), fill=INK, width=7)
    draw.line((cx + 250, cy - 10, cx + 310, cy - 50), fill=INK, width=7)


def _pencil(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.polygon(
        [(cx - 28, cy - 230), (cx + 28, cy - 230), (cx + 28, cy + 150), (cx, cy + 230), (cx - 28, cy + 150)],
        outline=INK,
    )
    draw.line((cx - 28, cy - 230, cx - 28, cy + 150, cx, cy + 230, cx + 28, cy + 150, cx + 28, cy - 230), fill=INK, width=7)
    draw.line((cx - 28, cy - 170, cx + 28, cy - 170), fill=INK, width=6)
    draw.rectangle((cx - 28, cy - 230, cx + 28, cy - 188), outline=INK, width=6)
    draw.polygon([(cx - 10, cy + 196), (cx + 10, cy + 196), (cx, cy + 230)], fill=INK)


def _usb(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.rounded_rectangle((cx - 70, cy - 40, cx + 70, cy + 200), radius=12, outline=INK, width=7)
    draw.rectangle((cx - 42, cy - 150, cx + 42, cy - 40), outline=INK, width=7)
    draw.rectangle((cx - 22, cy - 128, cx - 6, cy - 108), fill=INK)
    draw.rectangle((cx + 6, cy - 128, cx + 22, cy - 108), fill=INK)
    draw.line((cx - 30, cy + 40, cx + 30, cy + 40), fill=MID, width=5)


def _notebook(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.rounded_rectangle((cx - 180, cy - 230, cx + 180, cy + 230), radius=10, outline=INK, width=7)
    draw.line((cx - 130, cy - 230, cx - 130, cy + 230), fill=INK, width=6)
    for i in range(7):
        y = cy - 150 + i * 48
        draw.line((cx - 100, y, cx + 140, y), fill=MID, width=4)
    for i in range(6):
        y = cy - 190 + i * 70
        draw.ellipse((cx - 168, y - 10, cx - 148, y + 10), outline=INK, width=4)


def _headphones(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.arc((cx - 200, cy - 240, cx + 200, cy + 40), 200, 340, fill=INK, width=10)
    draw.line((cx - 188, cy - 148, cx - 200, cy - 20), fill=INK, width=10)
    draw.line((cx + 188, cy - 148, cx + 200, cy - 20), fill=INK, width=10)
    draw.rounded_rectangle((cx - 250, cy - 20, cx - 150, cy + 160), radius=28, outline=INK, width=7)
    draw.rounded_rectangle((cx + 150, cy - 20, cx + 250, cy + 160), radius=28, outline=INK, width=7)
    draw.arc((cx - 230, cy + 10, cx - 170, cy + 130), 90, 270, fill=MID, width=5)
    draw.arc((cx + 170, cy + 10, cx + 230, cy + 130), 270, 90, fill=MID, width=5)


def _scissors(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    draw.ellipse((cx - 156, cy + 36, cx - 36, cy + 166), outline=INK, width=7)
    draw.ellipse((cx + 36, cy + 36, cx + 156, cy + 166), outline=INK, width=7)
    draw.line((cx - 78, cy + 48, cx + 36, cy - 210), fill=INK, width=8)
    draw.line((cx + 78, cy + 48, cx - 36, cy - 210), fill=INK, width=8)
    draw.ellipse((cx - 16, cy - 10, cx + 16, cy + 22), outline=INK, width=6)


OBJECTS = (
    {
        "title": "OFFICE STAPLER",
        "medium": "Steel, plastic, and unused staples",
        "text": "A compact press for joining paper that no longer needs joining. The jaw still closes with more confidence than the meetings it survived.",
        "draw": _stapler,
    },
    {
        "title": "UNTITLED (TANGLED)",
        "medium": "USB-C cable, found coiled",
        "text": "A line that refuses to stay a line. Each loop remembers a different charger, and none of them is the one you need.",
        "draw": _cable,
    },
    {
        "title": "TEASPOON",
        "medium": "Stainless steel, tea-stained",
        "text": "A small lever for sugar, impatience, and the last inch of yogurt. The bowl has outlived several cups.",
        "draw": _teaspoon,
    },
    {
        "title": "TV REMOTE",
        "medium": "ABS plastic, missing battery cover",
        "text": "Forty buttons for a box that only needed three. The volume rocker is worn pale; the rest remain theoretical.",
        "draw": _remote,
    },
    {
        "title": "DESK MUG",
        "medium": "Glazed ceramic, one chip",
        "text": "A vessel for coffee that became a vessel for pens. The chip faces the wall, which is how it prefers to be seen.",
        "draw": _mug,
    },
    {
        "title": "HOUSE KEYS",
        "medium": "Brass, nickel, and a tired ring",
        "text": "Two keys and no labels. One opens the door. The other opens a drawer that nobody has opened since spring.",
        "draw": _keys,
    },
    {
        "title": "READING GLASSES",
        "medium": "Acetate and scratched lenses",
        "text": "Worn for menus, receipts, and the small print on tea bags. Usually found on the head of the person looking for them.",
        "draw": _glasses,
    },
    {
        "title": "WOOD PENCIL",
        "medium": "Cedar, graphite, bite marks",
        "text": "A tool for thinking in the margin. The eraser is gone, which the owner describes as a commitment to the first line.",
        "draw": _pencil,
    },
    {
        "title": "SPARE USB STICK",
        "medium": "Plastic, unlabeled",
        "text": "Contains either a tax form or a folder named final-final. The cap is in another room, living a quieter life.",
        "draw": _usb,
    },
    {
        "title": "RULED NOTEBOOK",
        "medium": "Paper, thread, coffee ring",
        "text": "Thirty pages of lists and one page of a novel. The coffee ring is the only mark that was finished.",
        "draw": _notebook,
    },
    {
        "title": "HEADPHONES",
        "medium": "Foam, wire, and one working side",
        "text": "Worn to keep the room out. The left cup still works. The right cup is a rumor.",
        "draw": _headphones,
    },
    {
        "title": "DESK SCISSORS",
        "medium": "Steel, slightly sticky",
        "text": "Used for tape, packaging, and the occasional heroic cut through a blister pack. Never returned to the drawer.",
        "draw": _scissors,
    },
)


def render(ctx):
    tz = _zone(ctx.config.get("timezone", "UTC"))
    local = _local(ctx.now, tz)
    seed = str(ctx.config.get("seed", "")).strip() or local.strftime("%Y-%m-%d")
    invert = bool(ctx.config.get("invert", False))
    item = OBJECTS[_index(seed, len(OBJECTS))]
    accession = f"{local.year}.{local.timetuple().tm_yday:03d}"

    image, draw = canvas()
    draw.rectangle((40, 40, 1832, 1364), outline=INK, width=3)
    draw.text((72, 78), "DESK MUSEUM", font=font(36), fill=INK)
    draw.text((1800, 78), f"GALLERY  {local.strftime('%Y-%m-%d')}", font=font(28), fill=MID, anchor="ra")
    draw.line((72, 128, 1800, 128), fill=INK, width=2)

    x0, y0, x1, y1 = VITRINE
    draw.rectangle((x0, y0, x1, y1), outline=INK, width=4)
    draw.rectangle((x0 + 16, y0 + 16, x1 - 16, y1 - 16), outline=MID, width=2)
    item["draw"](draw, (x0 + x1) // 2, (y0 + y1) // 2 + 10)
    draw.text(((x0 + x1) // 2, y1 + 36), "VITRINE  ·  DO NOT OPEN", font=font(24), fill=MID, anchor="mm")

    left = 1110
    draw.text((left, 190), "WALL LABEL", font=font(26), fill=MID)
    draw.text((left, 250), item["title"], font=font(52), fill=INK)
    draw.line((left, 330, 1788, 330), fill=INK, width=2)
    draw.text((left, 360), f"Accession  {accession}", font=font(30), fill=INK)
    y = 420
    for line in wrap(item["medium"], font(30), 670, max_lines=2):
        draw.text((left, y), line, font=font(30), fill=MID)
        y += 42
    y += 24
    for line in wrap(item["text"], font(32), 670, max_lines=8):
        draw.text((left, y), line, font=font(32), fill=INK)
        y += 46
    draw.rectangle((left, 1120, 1788, 1210), outline=INK, width=3)
    draw.text((left + 339, 1165), "PLEASE DO NOT TOUCH", font=font(32), fill=INK, anchor="mm")

    if invert:
        image = ImageOps.invert(image)
    return image
