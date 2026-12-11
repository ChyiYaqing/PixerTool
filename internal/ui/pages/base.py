"""Base classes and shared layout helpers for Pixer 1872x1404 e-ink pages."""

from __future__ import annotations

import abc
from typing import Any, NamedTuple, Optional, Sequence

from internal.ui.kit import (
    FrameCanvas,
    ICONS,
    draw_icon,
    draw_text,
    measure_text,
)
from pixer.hal import FRAME_BYTES, PANEL_HEIGHT, PANEL_WIDTH, Rect

# 4-bit e-ink grayscale palette (0 = black, 15 = white)
INK_BLACK = 0
INK_DARK = 3
INK_MID = 6
INK_MUTED = 9
INK_RULE = 11
INK_SHADOW = 12
INK_SURFACE = 14
INK_WHITE = 15

# Shared page grid constants (1872 x 1404 landscape)
MARGIN_X = 48
CONTENT_WIDTH = PANEL_WIDTH - 2 * MARGIN_X  # 1776 px (x = 48..1824)
HEADER_BOTTOM_Y = 104
TAB_BAR_TOP_Y = 1272

PAGE_TABS: tuple[tuple[str, str], ...] = (
    ("dashboard", "01  DASHBOARD"),
    ("schedule", "02  SCHEDULE"),
    ("status", "03  STATUS"),
)


class PageSpec(NamedTuple):
    """Static metadata and refresh policy declared by an e-ink page."""

    page_id: str
    title: str
    partial_rects: tuple[Rect, ...]
    full_refresh_every: int


class Page(abc.ABC):
    """Abstract base class for switchable e-ink application pages."""

    spec: PageSpec

    @abc.abstractmethod
    def render(self, state: Any) -> bytes:
        """Render ``state`` to an exact ``FRAME_BYTES`` (1,314,144 B) 4-bit framebuffer."""

    @abc.abstractmethod
    def dirty_rect(self, prev_state: Any, next_state: Any) -> Optional[Rect]:
        """Return a declared partial ``Rect`` covering changed pixels, or ``None``.

        Returns ``None`` when nothing displayed on this page changed or when a
        full-panel refresh is required.
        """


def icon_dimensions(bitmap: Sequence[Sequence[int]], scale: int) -> tuple[int, int]:
    """Return rendered ``(width, height)`` in pixels for a pixel-art icon bitmap."""
    rows = len(bitmap)
    cols = len(bitmap[0]) if rows > 0 else 0
    return (cols * scale, rows * scale)


def icon_scale_for_box(bitmap: Sequence[Sequence[int]], max_w: int, max_h: int) -> int:
    """Choose the largest integer scale >= 1 that fits ``bitmap`` within ``(max_w, max_h)``."""
    rows = len(bitmap)
    cols = len(bitmap[0]) if rows > 0 else 0
    if rows <= 0 or cols <= 0:
        return 1
    return max(1, min(max_w // cols, max_h // rows))


def resolve_weather_icon(name: str) -> Sequence[Sequence[int]]:
    """Map a weather icon identifier to a crisp pixel-art bitmap in ``ICONS``."""
    key = (name or "").strip().lower()
    if key in ICONS:
        return ICONS[key]
    if "rain" in key or "shower" in key or "storm" in key or "drizzle" in key:
        return ICONS.get("rain", ICONS["cloud"])
    if "cloud" in key or "overcast" in key or "fog" in key or "mist" in key:
        return ICONS["cloud"]
    return ICONS["sun"]


def fit_text_scale(
    text: str,
    max_width: int,
    max_height: int,
    *,
    min_scale: int = 2,
    max_scale: int = 28,
) -> int:
    """Return the largest integer font scale fitting ``text`` inside ``(max_width, max_height)``."""
    sample = text if text else "0"
    chosen = min_scale
    for scale in range(min_scale, max_scale + 1):
        w, h = measure_text(sample, scale=scale)
        if w <= max_width and h <= max_height:
            chosen = scale
        else:
            break
    return chosen


def draw_text_centered(
    canvas: FrameCanvas,
    cx: int,
    y: int,
    text: str,
    *,
    scale: int = 4,
    level: int = INK_BLACK,
    max_width: Optional[int] = None,
    antialiased: bool = True,
) -> tuple[int, int]:
    """Draw ``text`` horizontally centered at ``cx`` without relying on alignment quirks."""
    w, _ = measure_text(text, scale=scale)
    eff_w = min(w, max_width) if max_width is not None else w
    start_x = cx - eff_w // 2
    return draw_text(
        canvas,
        start_x,
        y,
        text,
        scale=scale,
        level=level,
        align="left",
        antialiased=antialiased,
        max_width=max_width,
    )


def draw_text_right(
    canvas: FrameCanvas,
    right_x: int,
    y: int,
    text: str,
    *,
    scale: int = 4,
    level: int = INK_BLACK,
    max_width: Optional[int] = None,
    antialiased: bool = True,
) -> tuple[int, int]:
    """Draw ``text`` right-aligned to ``right_x``."""
    w, _ = measure_text(text, scale=scale)
    eff_w = min(w, max_width) if max_width is not None else w
    start_x = right_x - eff_w
    return draw_text(
        canvas,
        start_x,
        y,
        text,
        scale=scale,
        level=level,
        align="left",
        antialiased=antialiased,
        max_width=max_width,
    )


def draw_pill(
    canvas: FrameCanvas,
    x: int,
    y: int,
    w: int,
    h: int,
    text: str,
    *,
    fill_level: int = INK_BLACK,
    text_level: int = INK_WHITE,
    border_level: Optional[int] = INK_BLACK,
    border_thickness: int = 2,
    max_scale: int = 4,
) -> None:
    """Draw a high-contrast pill badge with centered text."""
    canvas.fill_rect(x, y, w, h, fill_level)
    if border_level is not None and border_thickness > 0:
        canvas.stroke_rect(x, y, w, h, thickness=border_thickness, level=border_level)
    pad_x = 16
    pad_y = 8
    inner_w = max(8, w - 2 * pad_x)
    inner_h = max(8, h - 2 * pad_y)
    scale = fit_text_scale(text, inner_w, inner_h, min_scale=2, max_scale=max_scale)
    _, th = measure_text(text, scale=scale)
    ty = y + (h - th) // 2
    draw_text_centered(
        canvas,
        x + w // 2,
        ty,
        text,
        scale=scale,
        level=text_level,
        max_width=inner_w,
        antialiased=(fill_level > 8),
    )


def format_sync_age(seconds: int) -> str:
    """Format sync age seconds into a compact human-readable label."""
    sec = max(0, int(seconds))
    if sec == 0:
        return "JUST NOW"
    if sec < 60:
        return f"{sec}s AGO"
    mins, rem = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m {rem:02d}s AGO"
    hours, rem_m = divmod(mins, 60)
    return f"{hours}h {rem_m:02d}m AGO"


def draw_page_chrome(
    canvas: FrameCanvas,
    *,
    active_page_id: str,
    header_title: str,
    header_icon_name: str,
    page_counter: str,
) -> None:
    """Draw static top header and bottom 3-tab navigation bar (never changes on data ticks)."""
    # --- Top header band (y = 0 .. 104) ---
    icon_bmp = ICONS.get(header_icon_name, ICONS["clock"])
    icon_sc = icon_scale_for_box(icon_bmp, 44, 44)
    iw, ih = icon_dimensions(icon_bmp, icon_sc)
    icon_y = 24 + (48 - ih) // 2
    draw_icon(canvas, MARGIN_X, icon_y, icon_bmp, scale=icon_sc, fg_level=INK_BLACK)

    title_scale = fit_text_scale(header_title, 960, 46, min_scale=3, max_scale=5)
    _, title_h = measure_text(header_title, scale=title_scale)
    draw_text(
        canvas,
        MARGIN_X + iw + 22,
        24 + (48 - title_h) // 2,
        header_title,
        scale=title_scale,
        level=INK_BLACK,
    )

    subtitle = f"PIXER E-INK  //  {page_counter}"
    sub_scale = fit_text_scale(subtitle, 620, 30, min_scale=2, max_scale=3)
    _, sub_h = measure_text(subtitle, scale=sub_scale)
    draw_text_right(
        canvas,
        PANEL_WIDTH - MARGIN_X,
        24 + (48 - sub_h) // 2,
        subtitle,
        scale=sub_scale,
        level=INK_MID,
    )

    canvas.draw_hline(MARGIN_X, 88, CONTENT_WIDTH, thickness=3, level=INK_BLACK)
    canvas.draw_hline(MARGIN_X, 95, CONTENT_WIDTH, thickness=1, level=INK_RULE)

    # --- Bottom 3-tab indicator bar (y = 1272 .. 1404) ---
    canvas.draw_hline(MARGIN_X, TAB_BAR_TOP_Y + 4, CONTENT_WIDTH, thickness=2, level=INK_BLACK)

    tab_count = len(PAGE_TABS)
    gap = 24
    tab_w = (CONTENT_WIDTH - gap * (tab_count - 1)) // tab_count  # 576 px each
    tab_y = TAB_BAR_TOP_Y + 24
    tab_h = 80

    for idx, (pid, label) in enumerate(PAGE_TABS):
        tx = MARGIN_X + idx * (tab_w + gap)
        is_active = pid == active_page_id
        if is_active:
            canvas.fill_rect(tx, tab_y, tab_w, tab_h, INK_BLACK)
            canvas.fill_rect(tx, tab_y - 8, tab_w, 5, INK_BLACK)
            txt_level = INK_WHITE
            aa = False
        else:
            canvas.fill_rect(tx, tab_y, tab_w, tab_h, INK_WHITE)
            canvas.stroke_rect(tx, tab_y, tab_w, tab_h, thickness=2, level=INK_MUTED)
            txt_level = INK_DARK
            aa = True

        t_scale = fit_text_scale(label, tab_w - 40, tab_h - 24, min_scale=2, max_scale=4)
        _, th = measure_text(label, scale=t_scale)
        draw_text_centered(
            canvas,
            tx + tab_w // 2,
            tab_y + (tab_h - th) // 2,
            label,
            scale=t_scale,
            level=txt_level,
            max_width=tab_w - 32,
            antialiased=aa,
        )


def ensure_frame_bytes(raw: bytes) -> bytes:
    """Sanity check helper guaranteeing exact ``FRAME_BYTES`` output."""
    if len(raw) != FRAME_BYTES:
        raise RuntimeError(f"Expected {FRAME_BYTES} frame bytes, got {len(raw)}")
    return raw


def create_canvas() -> FrameCanvas:
    """Create a clean white full-panel canvas."""
    return FrameCanvas(width=PANEL_WIDTH, height=PANEL_HEIGHT, fill_level=INK_WHITE)
