"""A titled progress bar showing how many of a task's steps are done."""

from __future__ import annotations

from pixer.draw import SIZE, canvas, font


def render(ctx):
    title = str(ctx.config.get("title", "Deploying PixerTool"))
    steps = int(ctx.config.get("steps", 5))
    if steps < 1:
        raise ValueError("steps must be at least 1")
    done = max(0, min(steps, int(ctx.config.get("done", 3))))
    image, draw = canvas()
    width, height = SIZE
    left, right, top = 160, width - 160, height // 2
    draw.text((left, top - 260), title, font=font(96), fill=0)
    draw.rectangle((left, top - 60, right, top + 60), outline=0, width=6)
    filled = left + (right - left) * done // steps
    if done:
        draw.rectangle((left, top - 60, filled, top + 60), fill=0)
    draw.text((left, top + 120), f"{done * 100 // steps}%   Step {done}/{steps}", font=font(80), fill=0)
    return image
