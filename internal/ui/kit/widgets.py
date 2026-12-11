"""High-contrast e-ink UI widgets: bordered cards and progress bars."""

from __future__ import annotations

import math
from typing import Optional

from pixer.hal import Rect

from internal.ui.kit.canvas import FrameCanvas, _clamp_level
from internal.ui.kit.font import GLYPH_HEIGHT, draw_text, measure_text

__all__ = ["draw_card", "draw_progress_bar"]

_SHADOW_LEVEL = 12


def draw_card(
    canvas: FrameCanvas,
    x: int,
    y: int,
    w: int,
    h: int,
    *,
    title: str = "",
    border_level: int = 0,
    fill_level: int = 15,
    title_scale: int = 3,
    border_width: int = 2,
    shadow: bool = True,
) -> Rect:
    """Draw a bordered e-ink card with optional drop shadow and title bar.

    Returns the inner content ``Rect(x, y, width, height)``.
    """
    if w <= 0 or h <= 0:
        return Rect(x, y, 0, 0)

    bw = max(0, int(border_width))
    b_lvl = _clamp_level(border_level)
    f_lvl = _clamp_level(fill_level)

    if shadow:
        offset = max(4, bw * 2) if bw > 0 else 4
        canvas.fill_rect(x + offset, y + offset, w, h, _SHADOW_LEVEL)

    canvas.fill_rect(x, y, w, h, f_lvl)
    if bw > 0:
        canvas.stroke_rect(x, y, w, h, thickness=bw, level=b_lvl)

    inner_left = x + bw
    inner_top = y + bw
    inner_right = x + w - bw
    inner_bottom = y + h - bw
    avail_w = max(0, inner_right - inner_left)
    avail_h = max(0, inner_bottom - inner_top)

    pad_x = min(max(12, bw + 10), avail_w // 4) if avail_w >= 8 else 0
    pad_y = min(max(10, bw + 8), avail_h // 4) if avail_h >= 8 else 0

    content_top = inner_top + pad_y

    if title and avail_w > 0 and avail_h > 0:
        t_scale = max(1, int(title_scale))
        _, text_h = measure_text(title, scale=t_scale)
        header_pad_y = max(6, t_scale * 3)
        header_h = min(avail_h, text_h + 2 * header_pad_y)

        # Subtle shaded header strip on light cards for clear visual hierarchy on e-ink
        header_bg = max(0, f_lvl - 1) if f_lvl >= 12 else min(15, f_lvl + 1)
        canvas.fill_rect(inner_left, inner_top, avail_w, header_h, header_bg)

        title_y = inner_top + max(0, (header_h - text_h) // 2)
        title_max_w = max(0, avail_w - 2 * pad_x)
        draw_text(
            canvas,
            inner_left + pad_x,
            title_y,
            title,
            scale=t_scale,
            level=b_lvl,
            align="left",
            antialiased=True,
            max_width=title_max_w,
        )

        div_thickness = max(1, bw) if bw > 0 else 1
        div_y = inner_top + header_h
        if div_y + div_thickness <= inner_bottom:
            canvas.draw_hline(inner_left, div_y, avail_w, thickness=div_thickness, level=b_lvl)
            content_top = div_y + div_thickness + pad_y
        else:
            content_top = inner_bottom

    content_x = inner_left + pad_x
    content_w = max(0, inner_right - pad_x - content_x)
    content_h = max(0, inner_bottom - pad_y - content_top)

    # Fall back gracefully on very compact cards so caller still receives valid inner bounds
    if content_w == 0 and avail_w > 0:
        content_x = inner_left
        content_w = avail_w
    if content_h == 0 and inner_bottom > content_top:
        content_h = inner_bottom - content_top

    return Rect(content_x, content_top, content_w, content_h)


def draw_progress_bar(
    canvas: FrameCanvas,
    x: int,
    y: int,
    w: int,
    h: int,
    ratio: float,
    *,
    fill_level: int = 2,
    bg_level: int = 14,
    border_level: int = 0,
    label: Optional[str] = None,
) -> None:
    """Draw a bordered progress bar with ``ratio`` clamped to ``[0.0, 1.0]``."""
    if w <= 0 or h <= 0:
        return

    val = float(ratio)
    if math.isnan(val) or val < 0.0:
        clamped = 0.0
    elif val > 1.0:
        clamped = 1.0
    else:
        clamped = val

    f_lvl = _clamp_level(fill_level)
    bg_lvl = _clamp_level(bg_level)
    b_lvl = _clamp_level(border_level)

    bw = 2 if min(w, h) >= 12 else 1
    canvas.fill_rect(x, y, w, h, bg_lvl)

    ix = x + bw
    iy = y + bw
    iw = max(0, w - 2 * bw)
    ih = max(0, h - 2 * bw)

    fill_w = int(round(iw * clamped)) if iw > 0 else 0
    if fill_w > 0 and ih > 0:
        canvas.fill_rect(ix, iy, fill_w, ih, f_lvl)

    canvas.stroke_rect(x, y, w, h, thickness=bw, level=b_lvl)

    if label and iw >= 8 and ih >= GLYPH_HEIGHT:
        scale = max(1, min(3, (ih - 4) // GLYPH_HEIGHT))
        max_w = max(0, iw - 8)
        lw, lh = measure_text(label, scale=scale)
        drawn_w = min(lw, max_w)
        cx = ix + iw // 2
        ty = iy + max(0, (ih - lh) // 2)
        label_left = cx - drawn_w // 2
        label_right = label_left + drawn_w
        fill_right = ix + fill_w

        if fill_right <= label_left:
            txt_lvl = 0 if bg_lvl >= 8 else 15
        elif fill_right >= label_right:
            txt_lvl = 15 if f_lvl < 8 else 0
        else:
            # Progress boundary intersects label text: draw a clean crisp pill behind text
            pill_lvl = 15 if bg_lvl >= 8 else 0
            txt_lvl = 0 if pill_lvl >= 8 else 15
            pill_pad_x = 6
            pill_pad_y = 2
            px = max(ix, label_left - pill_pad_x)
            py = max(iy, ty - pill_pad_y)
            pw = min(ix + iw, label_right + pill_pad_x) - px
            ph = min(iy + ih, ty + lh + pill_pad_y) - py
            if pw > 0 and ph > 0:
                canvas.fill_rect(px, py, pw, ph, pill_lvl)

        draw_text(
            canvas,
            cx,
            ty,
            label,
            scale=scale,
            level=txt_lvl,
            align="center",
            antialiased=True,
            max_width=max_w,
        )
