"""Year & Day Progress screen for Pixer e-paper frames."""

from __future__ import annotations

from datetime import datetime, timezone

from pixer.render import CardSpec, RenderResult, RenderTheme, render_card


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def render(ctx) -> RenderResult:
    now = ctx.now.astimezone(timezone.utc) if ctx.now.tzinfo is not None else ctx.now.replace(tzinfo=timezone.utc)

    title = str(ctx.config.get("title", "Year Progress")).strip() or "Year Progress"
    show_quarter = bool(ctx.config.get("show_quarter", True))
    invert = bool(ctx.config.get("invert", False))

    year_start = datetime(now.year, 1, 1, tzinfo=timezone.utc)
    year_end = datetime(now.year + 1, 1, 1, tzinfo=timezone.utc)
    year_total_secs = (year_end - year_start).total_seconds()
    year_fraction = _clamp01((now - year_start).total_seconds() / year_total_secs)

    total_days = (year_end.date() - year_start.date()).days
    day_of_year = (now.date() - year_start.date()).days + 1
    days_remaining = max(0, total_days - day_of_year)

    day_start = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
    day_fraction = _clamp01((now - day_start).total_seconds() / 86400.0)

    iso_year, iso_week, iso_day = now.isocalendar()

    items: list[str] = [
        f"Year elapsed: {day_of_year} of {total_days} days ({days_remaining} remaining)",
    ]
    if show_quarter:
        quarter = (now.month - 1) // 3 + 1
        q_start_month = (quarter - 1) * 3 + 1
        q_start = datetime(now.year, q_start_month, 1, tzinfo=timezone.utc)
        q_end = (
            datetime(now.year + 1, 1, 1, tzinfo=timezone.utc)
            if quarter == 4
            else datetime(now.year, q_start_month + 3, 1, tzinfo=timezone.utc)
        )
        q_fraction = _clamp01((now - q_start).total_seconds() / (q_end - q_start).total_seconds())
        q_total_days = (q_end.date() - q_start.date()).days
        q_day = (now.date() - q_start.date()).days + 1
        items.append(f"Quarter Q{quarter}: {q_fraction * 100:.1f}% (day {q_day} of {q_total_days})")

    items.append(f"ISO week: W{iso_week:02d} of {iso_year} (day {iso_day} of 7)")
    items.append(f"Day progress: {day_fraction * 100:.1f}% ({now.strftime('%H:%M UTC')})")

    date_line = now.strftime("%A, %B %d, %Y")
    body = f"{date_line}\n{year_fraction * 100:.2f}% of {now.year} complete."

    spec = CardSpec(
        title=title,
        badge=f"{now.year} {year_fraction * 100:.1f}%",
        body=body,
        items=tuple(items),
        progress=year_fraction,
        footer=f"Updated {now.strftime('%Y-%m-%d %H:%M UTC')}  |  Year & Day Progress",
        theme=RenderTheme(invert=invert),
    )
    return render_card(spec)
