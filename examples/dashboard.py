#!/usr/bin/env python3
"""A clock with the latest notification. On partial firmware only a rectangle around what changed is sent.

    python3 examples/dashboard.py --host 10.1.7.102 --firmware partial
    python3 examples/notify.py "构建完成" "main 上的 #42 已通过"    # in another terminal

The dashboard is the only program drawing on the frame: others queue
notifications with notify.py, and it redraws when the queue or the minute changes.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from common import WEEKDAYS, frame, parser, preview, send
from pixer.draw import SIZE, canvas, clip, font, wrap
from notify import NOTES


def latest(notes: Path) -> tuple[dict | None, int]:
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
    today = datetime.now().date().isoformat()
    return (queued[-1] if queued else None), sum(note["time"].startswith(today) for note in queued)


def render(args, now: datetime, note: dict | None, count: int):
    image, draw = canvas()
    width, _ = SIZE
    draw.text((80, 70), f"{now.month}月{now.day}日  星期{WEEKDAYS[now.weekday()]}", font=font(72, args.font), fill=0)
    draw.text((width - 80, 40), now.strftime("%H:%M"), font=font(220, args.font), fill=0, anchor="ra")
    draw.line((80, 330, width - 80, 330), fill=0, width=4)
    if note is None:
        draw.text((80, 420), "没有新通知", font=font(72, args.font), fill=96)
        return image
    # Card and count stay under half the panel, so a new notification redraws without a flash.
    draw.rounded_rectangle((80, 380, width - 80, 960), radius=32, fill=225)
    title_font = font(96, args.font)
    draw.text((140, 410), clip(note["title"], title_font, width - 420), font=title_font, fill=0)
    draw.text((width - 140, 430), note["time"][11:16], font=font(64, args.font), fill=64, anchor="ra")
    body = font(72, args.font)
    for row, line in enumerate(wrap(str(note.get("body") or ""), body, width - 280, max_lines=4)):
        draw.text((140, 560 + row * 90), line, font=body, fill=0)
    draw.text((80, 990), f"今天共 {count} 条通知", font=font(56, args.font), fill=64)
    return image


def main() -> None:
    cli = parser(__doc__.splitlines()[0])
    cli.add_argument("--notes", type=Path, default=NOTES, help=f"queue file notify.py writes (default: {NOTES})")
    args = cli.parse_args()
    target = frame(args)
    if target is None:
        return preview(render(args, datetime.now(), *latest(args.notes)), args.preview)
    shown = None
    while True:
        now = datetime.now()
        note, count = latest(args.notes)
        state = (now.strftime("%H:%M"), json.dumps(note), count)
        if state != shown and send(target, render(args, now, note, count)):
            shown = state
        time.sleep(2)


if __name__ == "__main__":
    main()
