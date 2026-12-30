"""A daily moiré print from two families of concentric rings."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PIL import ImageOps

from pixer.draw import canvas, font


INK = 16
MID = 80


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


def _params(label: str) -> tuple[int, int, int, int]:
    digest = hashlib.sha256(label.encode("utf-8")).digest()
    spacing = 14 + digest[0] % 4
    offset = 86 + digest[1] % 48
    rise = (digest[2] % 25) - 12
    edition = 1 + int.from_bytes(digest[3:5], "big") % 900
    return spacing, offset, rise, edition


def _rings(draw, cx: int, cy: int, spacing: int, radius: int) -> None:
    r = spacing
    while r < radius:
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=INK, width=3)
        r += spacing


def render(ctx):
    tz = _zone(ctx.config.get("timezone", "UTC"))
    local = _local(ctx.now, tz)
    seed = str(ctx.config.get("seed", "")).strip() or local.strftime("%Y-%m-%d")
    invert = bool(ctx.config.get("invert", False))
    spacing, offset, rise, edition = _params(seed)

    image, draw = canvas()
    cx, cy = 936, 620
    _rings(draw, cx - offset, cy - rise, spacing, 540)
    _rings(draw, cx + offset, cy + rise, spacing, 540)

    draw.rectangle((48, 48, 1824, 1356), outline=INK, width=3)
    draw.rectangle((0, 1248, 1872, 1404), fill=255)
    draw.line((80, 1268, 1792, 1268), fill=INK, width=2)
    draw.text((80, 1318), "MOIRE PRINT", font=font(36), fill=INK, anchor="lm")
    draw.text((936, 1318), local.strftime("%Y-%m-%d"), font=font(32), fill=MID, anchor="mm")
    draw.text((1792, 1318), f"No. {edition:03d}", font=font(32), fill=INK, anchor="rm")

    if invert:
        image = ImageOps.invert(image)
    return image
