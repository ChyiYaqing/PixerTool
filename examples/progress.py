#!/usr/bin/env python3
"""A progress bar that fills in steps. On partial firmware each step sends only a rectangle around what changed.

    python3 examples/progress.py --host 10.1.7.102 --firmware partial --steps 5
"""

from __future__ import annotations

import sys

from common import frame, parser, preview, send
from pixer.draw import SIZE, canvas, font


def render(args, title: str, done: int, steps: int):
    image, draw = canvas()
    width, height = SIZE
    left, right, top = 160, width - 160, height // 2
    draw.text((left, top - 260), title, font=font(96, args.font), fill=0)
    draw.rectangle((left, top - 60, right, top + 60), outline=0, width=6)
    filled = left + (right - left) * done // steps
    if done:
        draw.rectangle((left, top - 60, filled, top + 60), fill=0)
    draw.text((left, top + 120), f"{done * 100 // steps}%   第 {done}/{steps} 步", font=font(80, args.font), fill=0)
    return image


def main() -> None:
    cli = parser(__doc__.splitlines()[0])
    cli.add_argument("--steps", type=int, default=5)
    cli.add_argument("--title", default="正在部署 PixerTool")
    args = cli.parse_args()
    if args.steps < 1:
        cli.error("--steps must be at least 1")
    target = frame(args)
    if target is None:
        return preview(render(args, args.title, 0, args.steps), args.preview)
    for done in range(args.steps + 1):
        if not send(target, render(args, args.title, done, args.steps)):
            sys.exit(1)


if __name__ == "__main__":
    main()
