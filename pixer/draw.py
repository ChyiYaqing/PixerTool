"""Draw frames for Pixer.show: a blank canvas, a font with Chinese, and text that fits. Needs Pillow.

    from pixer.draw import canvas, clip, font, wrap

    image, draw = canvas()
    body = font(72)
    for row, line in enumerate(wrap("构建完成。All checks passed on main.", body, 1600, max_lines=3)):
        draw.text((120, 400 + row * 90), line, font=body, fill=0)
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional, Union

from PIL import Image, ImageDraw, ImageFont

from pixer_upload import LANDSCAPE_SIZE as SIZE

__all__ = ["FONTS", "SIZE", "canvas", "clip", "font", "wrap"]

FONTS = (  # fonts with Chinese, on Raspberry Pi OS (fonts-noto-cjk or fonts-wqy-microhei) and on macOS
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
)
# digits, Latin letters with accents (not × and ÷), apostrophes, hyphen
_LATIN = "0-9A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u1e00-\u1eff'\u2019-"
_WORD = re.compile(f"[{_LATIN}]")
_WORD_END = re.compile(f"[{_LATIN}]+$")


def canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """A white grayscale image at the panel size, and something to draw on it with."""
    image = Image.new("L", SIZE, 255)
    return image, ImageDraw.Draw(image)


def font(size: int, path: Optional[Union[str, Path]] = None) -> ImageFont.FreeTypeFont:
    """The font at path, or else the first font with Chinese found in FONTS, or else Pillow's own,
    which has no Chinese."""
    for candidate in (path, *FONTS):
        if candidate and Path(candidate).is_file():
            return ImageFont.truetype(str(candidate), size)
    return ImageFont.load_default(size)


def clip(text: str, font: ImageFont.FreeTypeFont, width: float) -> str:
    """text on one line (line breaks become spaces), or as much of it as fits in width followed by "…".
    An empty string when not even "…" fits."""
    text = " ".join(text.splitlines())
    return text if font.getlength(text) <= width else _shorten(text, font, width)


def wrap(text: str, font: ImageFont.FreeTypeFont, width: float, max_lines: Optional[int] = None) -> list[str]:
    """Break text into lines no wider than width. A line break inside text starts a new line; a space where a
    line breaks is dropped. A word in Latin letters moves to the next line whole when it fits there. A single
    character wider than width still gets its own line. Past max_lines, the last line ends with "…"."""
    if max_lines is not None and max_lines < 1:
        raise ValueError("max_lines must be at least 1")
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        line, broke = "", False
        for char in paragraph:
            if not line and broke and char.isspace():
                continue  # no line starts with the space it broke at
            if max_lines is not None and len(lines) == max_lines:
                return lines[: max_lines - 1] + [_shorten(lines[max_lines - 1], font, width)]
            if not line or font.getlength(line + char) <= width:
                line += char
                continue
            word = _WORD_END.search(line) if _WORD.match(char) else None
            if word and word.start() > 0 and font.getlength(word.group() + char) <= width:
                lines.append(line[: word.start()].rstrip())
                line = word.group() + char
            else:
                lines.append(line.rstrip())
                line = "" if char.isspace() else char
            broke = True
        if line or not broke:
            if max_lines is not None and len(lines) == max_lines:
                return lines[: max_lines - 1] + [_shorten(lines[max_lines - 1], font, width)]
            lines.append(line)
    return lines


def _shorten(text: str, font: ImageFont.FreeTypeFont, width: float) -> str:
    while text and font.getlength(text + "…") > width:
        text = text[:-1]
    text = text.rstrip() + "…"
    return text if font.getlength(text) <= width else ""
