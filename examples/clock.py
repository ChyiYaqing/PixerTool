#!/usr/bin/env python3
"""A large clock. On partial firmware each minute, or each second with --seconds, sends only a rectangle
around what changed.

    python3 examples/clock.py --host 10.1.7.102 --firmware partial --seconds
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta

from common import WEEKDAYS, frame, parser, preview, send
from pixer.draw import SIZE, canvas, font


def render(args, now: datetime):
    image, draw = canvas()
    width, height = SIZE
    face = font(360 if args.seconds else 520, args.font)
    text = now.strftime("%H:%M:%S" if args.seconds else "%H:%M")
    # Each digit in a cell as wide as the widest digit, so a change moves nothing else on the line.
    digit = max(face.getlength(d) for d in "0123456789")
    cells = [digit if char.isdigit() else face.getlength(char) for char in text]
    x = (width - sum(cells)) / 2
    for char, cell in zip(text, cells):
        draw.text((x + cell / 2, height // 2 - 80), char, font=face, fill=0, anchor="mm")
        x += cell
    draw.text((width // 2, height - 260), f"{now:%Y-%m-%d}  星期{WEEKDAYS[now.weekday()]}", font=font(96, args.font), fill=0, anchor="mm")
    return image


def main() -> None:
    options = parser(__doc__.splitlines()[0])
    options.add_argument("--seconds", action="store_true", help="show seconds and redraw each second")
    args = options.parse_args()
    step = timedelta(seconds=1 if args.seconds else 60)
    target = frame(args)
    if target is None:
        return preview(render(args, datetime.now()), args.preview)
    while True:
        now = datetime.now().replace(microsecond=0)
        moment = now if args.seconds else now.replace(second=0)
        send(target, render(args, moment))
        # Just after the next one starts, measured from the one drawn; an upload slower than a step skips to the
        # current time.
        time.sleep(max(0.0, (moment + step).timestamp() - time.time()) + 0.05)


if __name__ == "__main__":
    main()
