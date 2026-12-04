#!/usr/bin/env python3
"""A large clock. Each minute only the digits that changed are sent.

    python3 examples/clock.py --host 10.1.7.102 --firmware partial
"""

from __future__ import annotations

import time
from datetime import datetime

from common import SIZE, WEEKDAYS, canvas, font, frame, parser, send


def render(args, now: datetime):
    image, draw = canvas()
    width, height = SIZE
    draw.text((width // 2, height // 2 - 80), now.strftime("%H:%M"), font=font(args, 520), fill=0, anchor="mm")
    draw.text((width // 2, height - 260), f"{now:%Y-%m-%d}  星期{WEEKDAYS[now.weekday()]}", font=font(args, 96), fill=0, anchor="mm")
    return image


def main() -> None:
    args = parser(__doc__.splitlines()[0]).parse_args()
    target = frame(args)
    while send(target, render(args, datetime.now()), args):
        time.sleep(60 - time.time() % 60 + 0.5)  # just after the next minute starts


if __name__ == "__main__":
    main()
