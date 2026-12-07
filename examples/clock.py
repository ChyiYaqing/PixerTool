#!/usr/bin/env python3
"""A large clock. On partial firmware each minute sends only a rectangle around what changed.

    python3 examples/clock.py --host 10.1.7.102 --firmware partial
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta

from common import WEEKDAYS, frame, parser, preview, send
from pixer.draw import SIZE, canvas, font


def render(args, now: datetime):
    image, draw = canvas()
    width, height = SIZE
    draw.text((width // 2, height // 2 - 80), now.strftime("%H:%M"), font=font(520, args.font), fill=0, anchor="mm")
    draw.text((width // 2, height - 260), f"{now:%Y-%m-%d}  星期{WEEKDAYS[now.weekday()]}", font=font(96, args.font), fill=0, anchor="mm")
    return image


def main() -> None:
    args = parser(__doc__.splitlines()[0]).parse_args()
    target = frame(args)
    if target is None:
        return preview(render(args, datetime.now()), args.preview)
    while True:
        minute = datetime.now().replace(second=0, microsecond=0)
        send(target, render(args, minute))
        # Just after the next minute starts, measured from the minute drawn, so a slow upload skips none.
        time.sleep(max(0.0, (minute + timedelta(minutes=1)).timestamp() - time.time()) + 0.5)


if __name__ == "__main__":
    main()
