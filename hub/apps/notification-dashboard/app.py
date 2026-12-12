"""A clock with the latest notification queued by notify.py."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

from pixer.draw import SIZE, canvas, clip, font, wrap

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")


def latest(notes: Path, today: str) -> tuple[dict | None, int]:
    """The newest notification and how many came today."""
    try:
        lines = notes.read_text(encoding="utf-8").split("\n")  # not splitlines(): JSON may hold U+2028
    except FileNotFoundError:
        return None, 0
    queued = []
    for line in lines:
        if not line.strip():
            continue
        try:
            note = json.loads(line)
        except ValueError:
            continue
        if isinstance(note, dict) and isinstance(note.get("time"), str) and isinstance(note.get("title"), str):
            queued.append(note)
    return (queued[-1] if queued else None), sum(note["time"].startswith(today) for note in queued)


def render(ctx):
    # The host's local time, like the original's datetime.now() and notify.py's timestamps; previews stay in UTC so
    # they match on every machine.
    now = ctx.now if ctx.preview else ctx.now.astimezone()
    if ctx.preview:
        sent = (now - timedelta(minutes=12)).replace(tzinfo=None).isoformat(timespec="seconds")
        note, count = {"time": sent, "title": "Build passed", "body": "#42 on main passed all checks in 3 minutes"}, 3
    else:
        notes = Path(str(ctx.config.get("notes_file", "~/.cache/pixer/notes.jsonl"))).expanduser()
        note, count = latest(notes, now.date().isoformat())
    image, draw = canvas()
    width, _ = SIZE
    draw.text((80, 70), f"{WEEKDAYS[now.weekday()]}, {MONTHS[now.month - 1]} {now.day}", font=font(72), fill=0)
    draw.text((width - 80, 40), now.strftime("%H:%M"), font=font(220), fill=0, anchor="ra")
    draw.line((80, 330, width - 80, 330), fill=0, width=4)
    if note is None:
        draw.text((80, 420), "No notifications", font=font(72), fill=96)
        return image
    draw.rounded_rectangle((80, 380, width - 80, 960), radius=32, fill=225)
    title_font = font(96)
    draw.text((140, 410), clip(note["title"], title_font, width - 420), font=title_font, fill=0)
    draw.text((width - 140, 430), note["time"][11:16], font=font(64), fill=64, anchor="ra")
    body = font(72)
    for row, line in enumerate(wrap(str(note.get("body") or ""), body, width - 280, max_lines=4)):
        draw.text((140, 560 + row * 90), line, font=body, fill=0)
    draw.text((80, 990), f"{count} today", font=font(56), fill=64)
    return image
