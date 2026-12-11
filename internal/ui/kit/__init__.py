"""Zero-dependency e-ink UI kit for Pixer 1872x1404 4-bit grayscale displays."""

from __future__ import annotations

from internal.ui.kit.canvas import FrameCanvas
from internal.ui.kit.font import draw_text, measure_text
from internal.ui.kit.icons import ICONS, binarize_icon, draw_icon
from internal.ui.kit.widgets import draw_card, draw_progress_bar

__all__ = [
    "FrameCanvas",
    "ICONS",
    "binarize_icon",
    "draw_card",
    "draw_icon",
    "draw_progress_bar",
    "draw_text",
    "measure_text",
]
