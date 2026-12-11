"""Desk Focus Card screen for Pixer e-paper frames."""

from __future__ import annotations

import math

from pixer.render import CardSpec, RenderResult, RenderTheme, render_card


def _clamp_progress(raw: object) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(value):
        return 0.0
    return max(0.0, min(1.0, value))


def _format_tasks(raw_tasks: str, progress: float) -> tuple[tuple[str, ...], int, int]:
    entries = [part.strip() for part in raw_tasks.split(",") if part.strip()]
    total = len(entries)
    if total == 0:
        return (), 0, 0
    done = min(total, max(0, int(math.floor(progress * total + 1e-9))))
    formatted: list[str] = []
    for idx, entry in enumerate(entries):
        if entry.startswith(("[x]", "[X]", "[ ]")):
            formatted.append(entry)
        else:
            mark = "[x]" if idx < done else "[ ]"
            formatted.append(f"{mark} {entry}")
    return tuple(formatted), done, total


def render(ctx) -> RenderResult:
    title = str(ctx.config.get("title", "Deep Work Session")).strip() or "Deep Work Session"
    badge = str(ctx.config.get("status_badge", "FOCUS")).strip() or "FOCUS"
    goal = str(ctx.config.get("goal", "")).strip()
    raw_tasks = str(ctx.config.get("tasks", ""))
    progress = _clamp_progress(ctx.config.get("progress", 0.65))
    invert = bool(ctx.config.get("invert", False))

    items, done_count, total_count = _format_tasks(raw_tasks, progress)
    stamp = ctx.now.strftime("%Y-%m-%d %H:%M UTC")
    if total_count > 0:
        footer = f"Updated {stamp}  |  {done_count}/{total_count} tasks done  |  Desk Focus Card"
    else:
        footer = f"Updated {stamp}  |  Desk Focus Card"

    spec = CardSpec(
        title=title,
        badge=badge,
        body=goal,
        items=items,
        progress=progress,
        footer=footer,
        theme=RenderTheme(invert=invert),
    )
    return render_card(spec)
