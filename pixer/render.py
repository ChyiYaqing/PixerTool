"""Zero-dependency high-level layout rendering for 1872x1404 4-bit Pixer frames."""

from __future__ import annotations

import importlib
import math
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Union

import pixer_upload as _pixer

__all__ = [
    "ALIGNMENTS",
    "BACKENDS",
    "CardSpec",
    "DashboardSection",
    "DashboardSpec",
    "FRAME_BYTES",
    "PANEL_HEIGHT",
    "PANEL_WIDTH",
    "RenderResult",
    "RenderTheme",
    "TextSpec",
    "has_pillow",
    "render_card",
    "render_dashboard",
    "render_text",
]

PANEL_WIDTH, PANEL_HEIGHT = _pixer.LANDSCAPE_SIZE
ROW_STRIDE = PANEL_WIDTH // 2
FRAME_BYTES = PANEL_WIDTH * PANEL_HEIGHT // 2
ALIGNMENTS = ("left", "center", "right")
BACKENDS = ("auto", "pillow", "bitmap")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _as_str_tuple(values: Iterable[str], name: str) -> tuple[str, ...]:
    if isinstance(values, (str, bytes, bytearray)):
        raise ValueError(f"{name} must be a sequence of strings, not a single string")
    result = tuple(values)
    if not all(isinstance(item, str) for item in result):
        raise ValueError(f"every item in {name} must be a string")
    return result


def _contains_non_ascii(texts: Iterable[str]) -> bool:
    return any(ord(ch) > 127 for text in texts for ch in text)


@dataclass(frozen=True)
class RenderTheme:
    invert: bool = False
    margin: int = 72
    font_path: Optional[str] = None

    def __post_init__(self) -> None:
        if not isinstance(self.invert, bool):
            raise ValueError("invert must be a bool")
        if not (_is_int(self.margin) and 0 <= self.margin <= 300):
            raise ValueError("margin must be an int in 0..300")
        if self.font_path is not None and not isinstance(self.font_path, (str, Path)):
            raise ValueError("font_path must be a string path or None")
        if isinstance(self.font_path, Path):
            object.__setattr__(self, "font_path", str(self.font_path))


@dataclass(frozen=True)
class TextSpec:
    body: str
    title: str = ""
    subtitle: str = ""
    footer: str = ""
    align: str = "left"
    font_size: int = 56
    theme: RenderTheme = RenderTheme()

    def __post_init__(self) -> None:
        if self.align not in ALIGNMENTS:
            raise ValueError(f"align must be one of {', '.join(ALIGNMENTS)}")
        if not (_is_int(self.font_size) and 16 <= self.font_size <= 160):
            raise ValueError("font_size must be an int in 16..160")
        if not isinstance(self.theme, RenderTheme):
            raise ValueError("theme must be a RenderTheme")


@dataclass(frozen=True)
class CardSpec:
    title: str
    body: str = ""
    badge: str = ""
    items: tuple[str, ...] = ()
    progress: Optional[float] = None
    footer: str = ""
    theme: RenderTheme = RenderTheme()

    def __post_init__(self) -> None:
        object.__setattr__(self, "items", _as_str_tuple(self.items, "items"))
        if self.progress is not None:
            if not (_is_number(self.progress) and math.isfinite(self.progress) and 0.0 <= float(self.progress) <= 1.0):
                raise ValueError("progress must be None or a finite number in 0.0..1.0")
            object.__setattr__(self, "progress", float(self.progress))
        if not isinstance(self.theme, RenderTheme):
            raise ValueError("theme must be a RenderTheme")


@dataclass(frozen=True)
class DashboardSection:
    title: str
    items: tuple[str, ...] = ()
    value: str = ""
    detail: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "items", _as_str_tuple(self.items, "items"))


@dataclass(frozen=True)
class DashboardSpec:
    title: str
    sections: tuple[DashboardSection, ...]
    subtitle: str = ""
    footer: str = ""
    theme: RenderTheme = RenderTheme()

    def __post_init__(self) -> None:
        if isinstance(self.sections, (str, bytes, bytearray)):
            raise ValueError("sections must be a sequence of DashboardSection")
        normalized = tuple(self.sections)
        if not 1 <= len(normalized) <= 6:
            raise ValueError("sections must contain between 1 and 6 items")
        if not all(isinstance(section, DashboardSection) for section in normalized):
            raise ValueError("every entry in sections must be a DashboardSection")
        object.__setattr__(self, "sections", normalized)
        if not isinstance(self.theme, RenderTheme):
            raise ValueError("theme must be a RenderTheme")


@dataclass(frozen=True)
class RenderResult:
    packed: bytes
    width: int
    height: int
    backend: str
    has_non_ascii: bool

    def to_png(self, frame: str = "render") -> bytes:
        levels = _pixer.unpack_4bit(self.packed, self.width, self.height)
        return _pixer.gray_png(levels, self.width, self.height, frame=frame)

    def save_png(self, path: Union[str, Path]) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.to_png())
        return target


@dataclass(frozen=True)
class _Palette:
    bg: int
    fg: int
    muted: int
    subtle: int
    surface: int
    border: int

    def gray(self, level: int) -> int:
        return level * 17


_LIGHT_PALETTE = _Palette(bg=15, fg=0, muted=5, subtle=11, surface=14, border=3)
_DARK_PALETTE = _Palette(bg=0, fg=15, muted=10, subtle=4, surface=2, border=12)


def _palette_for(theme: RenderTheme) -> _Palette:
    return _DARK_PALETTE if theme.invert else _LIGHT_PALETTE


def has_pillow() -> bool:
    """Whether Pillow is importable for the rich typography backend."""
    try:
        for module in ("PIL.Image", "PIL.ImageDraw", "PIL.ImageFont"):
            importlib.import_module(module)
    except ImportError:
        return False
    return True


def _resolve_backend(backend: str, dither: str) -> str:
    if dither not in _pixer.DITHER_METHODS:
        raise ValueError(f"dither must be one of {', '.join(_pixer.DITHER_METHODS)}")
    if backend not in BACKENDS:
        raise ValueError(f"backend must be one of {', '.join(BACKENDS)}")
    if backend == "auto":
        return "pillow" if has_pillow() else "bitmap"
    if backend == "pillow" and not has_pillow():
        raise ImportError("Pillow is required for backend='pillow'; install Pillow or use backend='bitmap'")
    return backend


_FONT_5X8: dict[str, tuple[int, ...]] = {
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
    "!": (0x04, 0x04, 0x04, 0x04, 0x04, 0x00, 0x04, 0x00),
    '"': (0x0A, 0x0A, 0x0A, 0x00, 0x00, 0x00, 0x00, 0x00),
    "#": (0x0A, 0x0A, 0x1F, 0x0A, 0x1F, 0x0A, 0x0A, 0x00),
    "$": (0x04, 0x0F, 0x14, 0x0E, 0x05, 0x1E, 0x04, 0x00),
    "%": (0x18, 0x19, 0x02, 0x04, 0x08, 0x13, 0x03, 0x00),
    "&": (0x0C, 0x12, 0x14, 0x08, 0x15, 0x12, 0x0D, 0x00),
    "'": (0x04, 0x04, 0x08, 0x00, 0x00, 0x00, 0x00, 0x00),
    "(": (0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02, 0x00),
    ")": (0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08, 0x00),
    "*": (0x00, 0x04, 0x15, 0x0E, 0x15, 0x04, 0x00, 0x00),
    "+": (0x00, 0x04, 0x04, 0x1F, 0x04, 0x04, 0x00, 0x00),
    ",": (0x00, 0x00, 0x00, 0x00, 0x00, 0x04, 0x04, 0x08),
    "-": (0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00, 0x00),
    ".": (0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C, 0x00),
    "/": (0x01, 0x01, 0x02, 0x04, 0x08, 0x10, 0x10, 0x00),
    "0": (0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E, 0x00),
    "1": (0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E, 0x00),
    "2": (0x0E, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1F, 0x00),
    "3": (0x1F, 0x02, 0x04, 0x02, 0x01, 0x11, 0x0E, 0x00),
    "4": (0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02, 0x00),
    "5": (0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E, 0x00),
    "6": (0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E, 0x00),
    "7": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08, 0x00),
    "8": (0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E, 0x00),
    "9": (0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C, 0x00),
    ":": (0x00, 0x0C, 0x0C, 0x00, 0x0C, 0x0C, 0x00, 0x00),
    ";": (0x00, 0x04, 0x04, 0x00, 0x04, 0x04, 0x08, 0x00),
    "<": (0x02, 0x04, 0x08, 0x10, 0x08, 0x04, 0x02, 0x00),
    "=": (0x00, 0x00, 0x1F, 0x00, 0x1F, 0x00, 0x00, 0x00),
    ">": (0x08, 0x04, 0x02, 0x01, 0x02, 0x04, 0x08, 0x00),
    "?": (0x0E, 0x11, 0x01, 0x02, 0x04, 0x00, 0x04, 0x00),
    "@": (0x0E, 0x11, 0x01, 0x0D, 0x15, 0x15, 0x0E, 0x00),
    "A": (0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11, 0x00),
    "B": (0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E, 0x00),
    "C": (0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E, 0x00),
    "D": (0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C, 0x00),
    "E": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F, 0x00),
    "F": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10, 0x00),
    "G": (0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F, 0x00),
    "H": (0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11, 0x00),
    "I": (0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E, 0x00),
    "J": (0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0C, 0x00),
    "K": (0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11, 0x00),
    "L": (0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F, 0x00),
    "M": (0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11, 0x00),
    "N": (0x11, 0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x00),
    "O": (0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E, 0x00),
    "P": (0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10, 0x00),
    "Q": (0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D, 0x00),
    "R": (0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11, 0x00),
    "S": (0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E, 0x00),
    "T": (0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x00),
    "U": (0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E, 0x00),
    "V": (0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04, 0x00),
    "W": (0x11, 0x11, 0x11, 0x15, 0x15, 0x15, 0x0A, 0x00),
    "X": (0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11, 0x00),
    "Y": (0x11, 0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x00),
    "Z": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F, 0x00),
    "[": (0x0E, 0x08, 0x08, 0x08, 0x08, 0x08, 0x0E, 0x00),
    "\\": (0x10, 0x10, 0x08, 0x04, 0x02, 0x01, 0x01, 0x00),
    "]": (0x0E, 0x02, 0x02, 0x02, 0x02, 0x02, 0x0E, 0x00),
    "^": (0x04, 0x0A, 0x11, 0x00, 0x00, 0x00, 0x00, 0x00),
    "_": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1F, 0x00),
    "`": (0x08, 0x04, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00),
    "a": (0x00, 0x00, 0x0E, 0x01, 0x0F, 0x11, 0x0F, 0x00),
    "b": (0x10, 0x10, 0x16, 0x19, 0x11, 0x11, 0x1E, 0x00),
    "c": (0x00, 0x00, 0x0E, 0x10, 0x10, 0x11, 0x0E, 0x00),
    "d": (0x01, 0x01, 0x0D, 0x13, 0x11, 0x11, 0x0F, 0x00),
    "e": (0x00, 0x00, 0x0E, 0x11, 0x1F, 0x10, 0x0E, 0x00),
    "f": (0x06, 0x09, 0x08, 0x1C, 0x08, 0x08, 0x08, 0x00),
    "g": (0x00, 0x00, 0x0F, 0x11, 0x11, 0x0F, 0x01, 0x0E),
    "h": (0x10, 0x10, 0x16, 0x19, 0x11, 0x11, 0x11, 0x00),
    "i": (0x04, 0x00, 0x0C, 0x04, 0x04, 0x04, 0x0E, 0x00),
    "j": (0x02, 0x00, 0x06, 0x02, 0x02, 0x02, 0x12, 0x0C),
    "k": (0x10, 0x10, 0x12, 0x14, 0x18, 0x14, 0x12, 0x00),
    "l": (0x0C, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E, 0x00),
    "m": (0x00, 0x00, 0x1A, 0x15, 0x15, 0x11, 0x11, 0x00),
    "n": (0x00, 0x00, 0x16, 0x19, 0x11, 0x11, 0x11, 0x00),
    "o": (0x00, 0x00, 0x0E, 0x11, 0x11, 0x11, 0x0E, 0x00),
    "p": (0x00, 0x00, 0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10),
    "q": (0x00, 0x00, 0x0F, 0x11, 0x11, 0x0F, 0x01, 0x01),
    "r": (0x00, 0x00, 0x16, 0x19, 0x10, 0x10, 0x10, 0x00),
    "s": (0x00, 0x00, 0x0E, 0x10, 0x0E, 0x01, 0x1E, 0x00),
    "t": (0x08, 0x08, 0x1C, 0x08, 0x08, 0x09, 0x06, 0x00),
    "u": (0x00, 0x00, 0x11, 0x11, 0x11, 0x13, 0x0D, 0x00),
    "v": (0x00, 0x00, 0x11, 0x11, 0x11, 0x0A, 0x04, 0x00),
    "w": (0x00, 0x00, 0x11, 0x11, 0x15, 0x15, 0x0A, 0x00),
    "x": (0x00, 0x00, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x00),
    "y": (0x00, 0x00, 0x11, 0x11, 0x11, 0x0F, 0x01, 0x0E),
    "z": (0x00, 0x00, 0x1F, 0x02, 0x04, 0x08, 0x1F, 0x00),
    "{": (0x02, 0x04, 0x04, 0x08, 0x04, 0x04, 0x02, 0x00),
    "|": (0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x00),
    "}": (0x08, 0x04, 0x04, 0x02, 0x04, 0x04, 0x08, 0x00),
    "~": (0x00, 0x08, 0x15, 0x02, 0x00, 0x00, 0x00, 0x00),
}

_UNICODE_ASCII_MAP: dict[str, str] = {
    "\u00a0": " ",
    "\u2013": "-",
    "\u2014": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2022": "*",
    "\u2026": "...",
    "\u00b7": ".",
    "\u00d7": "x",
    "\u00f7": "/",
    "\u00b0": " deg",
    "\u2190": "<-",
    "\u2192": "->",
    "\u2713": "OK",
    "\u2714": "OK",
    "\u2717": "X",
    "\u2718": "X",
}


def _to_ascii(text: str) -> str:
    out: list[str] = []
    for ch in text:
        if ch == "\n":
            out.append("\n")
        elif ch == "\t":
            out.append("  ")
        elif 32 <= ord(ch) <= 126:
            out.append(ch)
        elif ch in _UNICODE_ASCII_MAP:
            out.append(_UNICODE_ASCII_MAP[ch])
        else:
            decomposed = unicodedata.normalize("NFKD", ch)
            ascii_chars = "".join(c for c in decomposed if 32 <= ord(c) <= 126)
            out.append(ascii_chars if ascii_chars else "?")
    return "".join(out)


def _bitmap_scale(font_size: int) -> int:
    return max(1, int(round(font_size / 11.0)))


def _bitmap_max_chars(width: int, scale: int) -> int:
    return max(1, (width + scale) // (6 * scale))


def _clip_bitmap(text: str, width: int, scale: int) -> str:
    clean = " ".join(_to_ascii(text).splitlines())
    limit = _bitmap_max_chars(width, scale)
    if len(clean) <= limit:
        return clean
    if limit <= 3:
        return "." * limit
    return clean[: limit - 3].rstrip() + "..."


def _wrap_bitmap(text: str, width: int, scale: int, max_lines: Optional[int] = None) -> list[str]:
    clean = _to_ascii(text)
    limit = _bitmap_max_chars(width, scale)
    lines: list[str] = []
    for paragraph in clean.splitlines() or [""]:
        if not paragraph:
            lines.append("")
            continue
        remaining = paragraph
        while len(remaining) > limit:
            split_at = remaining.rfind(" ", 0, limit + 1)
            if split_at > 0:
                lines.append(remaining[:split_at].rstrip())
                remaining = remaining[split_at + 1 :].lstrip()
            else:
                lines.append(remaining[:limit])
                remaining = remaining[limit:]
        lines.append(remaining)
    if max_lines is not None and len(lines) > max_lines:
        kept = lines[: max_lines - 1]
        last = lines[max_lines - 1]
        if limit <= 3:
            tail = "." * limit
        elif len(last) + 3 <= limit:
            tail = last.rstrip() + "..."
        else:
            tail = last[: limit - 3].rstrip() + "..."
        return kept + [tail]
    return lines


class _BitmapCanvas:
    def __init__(self, bg: int) -> None:
        fill_byte = (bg & 0x0F) | ((bg & 0x0F) << 4)
        self._buf = bytearray([fill_byte]) * FRAME_BYTES

    def fill_rect(self, x: int, y: int, w: int, h: int, level: int) -> None:
        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(PANEL_WIDTH, x + w)
        y1 = min(PANEL_HEIGHT, y + h)
        if x0 >= x1 or y0 >= y1:
            return
        nibble = level & 0x0F
        buf = self._buf
        odd_left = x0 & 1
        if odd_left:
            left_col = x0 >> 1
            hi = nibble << 4
            for row in range(y0, y1):
                idx = row * ROW_STRIDE + left_col
                buf[idx] = (buf[idx] & 0x0F) | hi
            x0 += 1
        odd_right = x1 & 1
        if odd_right:
            x1 -= 1
            right_col = x1 >> 1
            for row in range(y0, y1):
                idx = row * ROW_STRIDE + right_col
                buf[idx] = (buf[idx] & 0xF0) | nibble
        if x0 < x1:
            byte_start = x0 >> 1
            byte_end = x1 >> 1
            span = bytes([nibble | (nibble << 4)]) * (byte_end - byte_start)
            for row in range(y0, y1):
                base = row * ROW_STRIDE
                buf[base + byte_start : base + byte_end] = span

    def stroke_rect(self, x: int, y: int, w: int, h: int, level: int, thickness: int = 2) -> None:
        if w <= 0 or h <= 0 or thickness <= 0:
            return
        t = min(thickness, w, h)
        self.fill_rect(x, y, w, t, level)
        self.fill_rect(x, y + h - t, w, t, level)
        self.fill_rect(x, y, t, h, level)
        self.fill_rect(x + w - t, y, t, h, level)

    def hline(self, x: int, y: int, w: int, level: int, thickness: int = 2) -> None:
        self.fill_rect(x, y, w, thickness, level)

    def measure(self, text: str, scale: int) -> int:
        if not text:
            return 0
        return len(text) * 6 * scale - scale

    def draw_text(self, x: int, y: int, text: str, scale: int, level: int) -> None:
        cursor = x
        step = 6 * scale
        for ch in text:
            glyph = _FONT_5X8.get(ch, _FONT_5X8["?"])
            for row_idx, bits in enumerate(glyph):
                if not bits:
                    continue
                col = 0
                while col < 5:
                    if bits & (1 << (4 - col)):
                        run = col + 1
                        while run < 5 and (bits & (1 << (4 - run))):
                            run += 1
                        self.fill_rect(cursor + col * scale, y + row_idx * scale, (run - col) * scale, scale, level)
                        col = run
                    else:
                        col += 1
            cursor += step

    def draw_aligned_text(
        self, box_x: int, y: int, box_w: int, text: str, scale: int, level: int, align: str = "left"
    ) -> None:
        line_w = self.measure(text, scale)
        if align == "center":
            x = box_x + max(0, (box_w - line_w) // 2)
        elif align == "right":
            x = box_x + max(0, box_w - line_w)
        else:
            x = box_x
        self.draw_text(x, y, text, scale, level)

    def packed(self) -> bytes:
        return bytes(self._buf)


def _render_text_bitmap(spec: TextSpec) -> bytes:
    pal = _palette_for(spec.theme)
    canvas = _BitmapCanvas(pal.bg)
    m = spec.theme.margin
    cw = PANEL_WIDTH - 2 * m
    y = m
    bottom = PANEL_HEIGHT - m

    if spec.footer:
        footer_scale = 3
        footer_h = 8 * footer_scale
        footer_y = bottom - footer_h
        canvas.hline(m, footer_y - 16, cw, pal.subtle, 2)
        canvas.draw_aligned_text(
            m, footer_y, cw, _clip_bitmap(spec.footer, cw, footer_scale), footer_scale, pal.muted, "left"
        )
        bottom = footer_y - 36

    if spec.title:
        title_scale = min(14, max(_bitmap_scale(spec.font_size) + 2, 6))
        title_line = _clip_bitmap(spec.title, cw, title_scale)
        canvas.draw_aligned_text(m, y, cw, title_line, title_scale, pal.fg, spec.align)
        y += 8 * title_scale + 18
        if spec.subtitle:
            sub_scale = max(3, title_scale - 3)
            sub_line = _clip_bitmap(spec.subtitle, cw, sub_scale)
            canvas.draw_aligned_text(m, y, cw, sub_line, sub_scale, pal.muted, spec.align)
            y += 8 * sub_scale + 16
        canvas.hline(m, y, cw, pal.border, 3)
        y += 28
    elif spec.subtitle:
        sub_scale = max(3, _bitmap_scale(spec.font_size) - 1)
        sub_line = _clip_bitmap(spec.subtitle, cw, sub_scale)
        canvas.draw_aligned_text(m, y, cw, sub_line, sub_scale, pal.muted, spec.align)
        y += 8 * sub_scale + 24

    body_scale = _bitmap_scale(spec.font_size)
    line_step = max(8 * body_scale + 10, int(spec.font_size * 1.35))
    avail_h = max(line_step, bottom - y)
    max_lines = max(1, avail_h // line_step)
    lines = _wrap_bitmap(spec.body, cw, body_scale, max_lines=max_lines)
    block_h = len(lines) * line_step
    if not spec.title and not spec.subtitle and spec.align == "center" and block_h < avail_h:
        y += (avail_h - block_h) // 2
    for line in lines:
        if line:
            canvas.draw_aligned_text(m, y, cw, line, body_scale, pal.fg, spec.align)
        y += line_step
    return canvas.packed()


def _render_card_bitmap(spec: CardSpec) -> bytes:
    pal = _palette_for(spec.theme)
    canvas = _BitmapCanvas(pal.bg)
    m = spec.theme.margin
    card_x, card_y = m, m
    card_w, card_h = PANEL_WIDTH - 2 * m, PANEL_HEIGHT - 2 * m
    canvas.fill_rect(card_x, card_y, card_w, card_h, pal.surface)
    canvas.stroke_rect(card_x, card_y, card_w, card_h, pal.border, 4)

    pad = 56
    ix, iy = card_x + pad, card_y + pad
    iw = card_w - 2 * pad
    bottom = card_y + card_h - pad

    if spec.footer:
        footer_scale = 3
        footer_h = 8 * footer_scale
        footer_y = bottom - footer_h
        canvas.hline(ix, footer_y - 16, iw, pal.subtle, 2)
        canvas.draw_text(ix, footer_y, _clip_bitmap(spec.footer, iw, footer_scale), footer_scale, pal.muted)
        bottom = footer_y - 34

    title_scale = 7
    title_w = iw
    if spec.badge:
        badge_scale = 4
        badge_text = _clip_bitmap(spec.badge, iw // 3, badge_scale)
        badge_tw = canvas.measure(badge_text, badge_scale)
        badge_pad_x, badge_pad_y = 22, 12
        badge_w = badge_tw + 2 * badge_pad_x
        badge_h = 8 * badge_scale + 2 * badge_pad_y
        badge_x = ix + iw - badge_w
        canvas.fill_rect(badge_x, iy, badge_w, badge_h, pal.fg)
        canvas.draw_text(badge_x + badge_pad_x, iy + badge_pad_y, badge_text, badge_scale, pal.bg)
        title_w = max(120, badge_x - ix - 28)

    title_line = _clip_bitmap(spec.title, title_w, title_scale)
    canvas.draw_text(ix, iy, title_line, title_scale, pal.fg)
    iy += 8 * title_scale + 26
    canvas.hline(ix, iy, iw, pal.border, 3)
    iy += 32

    progress_reserve = 96 if spec.progress is not None else 0
    content_bottom = bottom - progress_reserve

    if spec.body:
        body_scale = 5
        step = 8 * body_scale + 18
        body_max_lines = max(1, (content_bottom - iy) // step)
        if spec.items:
            body_max_lines = min(body_max_lines, 5)
        for line in _wrap_bitmap(spec.body, iw, body_scale, max_lines=body_max_lines):
            if iy + 8 * body_scale > content_bottom:
                break
            if line:
                canvas.draw_text(ix, iy, line, body_scale, pal.fg)
            iy += step
        iy += 18

    if spec.items:
        item_scale = 4
        step = 8 * item_scale + 18
        for item in spec.items:
            if iy + 8 * item_scale > content_bottom:
                break
            bullet = "* " + _clip_bitmap(item, iw - 2 * 6 * item_scale, item_scale)
            canvas.draw_text(ix, iy, bullet, item_scale, pal.fg)
            iy += step

    if spec.progress is not None:
        bar_h = 36
        bar_y = bottom - bar_h
        label_scale = 4
        pct_text = f"{round(spec.progress * 100)}%"
        label_w = canvas.measure(pct_text, label_scale) + 24
        bar_w = max(80, iw - label_w)
        canvas.fill_rect(ix, bar_y, bar_w, bar_h, pal.bg)
        canvas.stroke_rect(ix, bar_y, bar_w, bar_h, pal.fg, 3)
        fill_w = int(round((bar_w - 8) * spec.progress))
        if fill_w > 0:
            canvas.fill_rect(ix + 4, bar_y + 4, fill_w, bar_h - 8, pal.fg)
        canvas.draw_text(ix + bar_w + 20, bar_y + (bar_h - 8 * label_scale) // 2, pct_text, label_scale, pal.fg)

    return canvas.packed()


def _render_dashboard_bitmap(spec: DashboardSpec) -> bytes:
    pal = _palette_for(spec.theme)
    canvas = _BitmapCanvas(pal.bg)
    m = spec.theme.margin
    cw = PANEL_WIDTH - 2 * m
    y = m
    bottom = PANEL_HEIGHT - m

    if spec.footer:
        footer_scale = 3
        footer_h = 8 * footer_scale
        footer_y = bottom - footer_h
        canvas.hline(m, footer_y - 14, cw, pal.subtle, 2)
        canvas.draw_text(m, footer_y, _clip_bitmap(spec.footer, cw, footer_scale), footer_scale, pal.muted)
        bottom = footer_y - 30

    title_scale = 7
    canvas.draw_text(m, y, _clip_bitmap(spec.title, cw, title_scale), title_scale, pal.fg)
    y += 8 * title_scale + 12
    if spec.subtitle:
        sub_scale = 4
        canvas.draw_text(m, y, _clip_bitmap(spec.subtitle, cw, sub_scale), sub_scale, pal.muted)
        y += 8 * sub_scale + 14
    canvas.hline(m, y, cw, pal.border, 3)
    y += 28

    count = len(spec.sections)
    cols = 1 if count == 1 else 2
    rows = (count + cols - 1) // cols
    gap = 28
    grid_h = max(120, bottom - y)
    cell_h = (grid_h - gap * (rows - 1)) // rows
    base_cell_w = (cw - gap * (cols - 1)) // cols

    for idx, section in enumerate(spec.sections):
        row = idx // cols
        col = idx % cols
        span_full = cols == 2 and count % 2 == 1 and idx == count - 1
        cx = m + col * (base_cell_w + gap)
        cy = y + row * (cell_h + gap)
        cell_w = cw if span_full else base_cell_w

        canvas.fill_rect(cx, cy, cell_w, cell_h, pal.surface)
        canvas.stroke_rect(cx, cy, cell_w, cell_h, pal.border, 3)

        pad = 28
        sx, sy = cx + pad, cy + pad
        sw = cell_w - 2 * pad
        sbottom = cy + cell_h - pad

        hdr_scale = 4
        canvas.draw_text(sx, sy, _clip_bitmap(section.title, sw, hdr_scale), hdr_scale, pal.muted)
        sy += 8 * hdr_scale + 10
        canvas.hline(sx, sy, sw, pal.subtle, 2)
        sy += 16

        if section.value:
            val_scale = 8 if rows <= 2 else 6
            if sy + 8 * val_scale <= sbottom:
                canvas.draw_text(sx, sy, _clip_bitmap(section.value, sw, val_scale), val_scale, pal.fg)
                sy += 8 * val_scale + 14

        if section.detail:
            det_scale = 3
            if sy + 8 * det_scale <= sbottom:
                canvas.draw_text(sx, sy, _clip_bitmap(section.detail, sw, det_scale), det_scale, pal.muted)
                sy += 8 * det_scale + 14

        if section.items:
            item_scale = 4 if rows <= 2 else 3
            step = 8 * item_scale + 12
            for item in section.items:
                if sy + 8 * item_scale > sbottom:
                    break
                line = "* " + _clip_bitmap(item, sw - 2 * 6 * item_scale, item_scale)
                canvas.draw_text(sx, sy, line, item_scale, pal.fg)
                sy += step

    return canvas.packed()


def _pack_pillow_image(image: object, dither: str) -> bytes:
    plain = image.tobytes()
    levels = _pixer.quantize_gray(
        _pixer.neutral_gray(plain, rounded=dither != "app"), PANEL_WIDTH, PANEL_HEIGHT, dither
    )
    return _pixer.pack_4bit(levels, PANEL_WIDTH, PANEL_HEIGHT)


def _pillow_canvas(pal: _Palette):
    from pixer import draw as _draw

    image, pen = _draw.canvas()
    if pal.bg != 15:
        pen.rectangle((0, 0, PANEL_WIDTH, PANEL_HEIGHT), fill=pal.gray(pal.bg))
    return image, pen, _draw


def _pillow_aligned_x(box_x: int, box_w: int, text: str, face: object, align: str) -> float:
    text_w = face.getlength(text)
    if align == "center":
        return box_x + max(0.0, (box_w - text_w) / 2.0)
    if align == "right":
        return box_x + max(0.0, box_w - text_w)
    return float(box_x)


def _render_text_pillow(spec: TextSpec, dither: str) -> bytes:
    pal = _palette_for(spec.theme)
    image, pen, _draw = _pillow_canvas(pal)
    m = spec.theme.margin
    cw = PANEL_WIDTH - 2 * m
    y = m
    bottom = PANEL_HEIGHT - m
    fg = pal.gray(pal.fg)
    muted = pal.gray(pal.muted)
    subtle = pal.gray(pal.subtle)
    border = pal.gray(pal.border)

    if spec.footer:
        footer_font = _draw.font(30, spec.theme.font_path)
        footer_h = 38
        footer_y = bottom - footer_h
        pen.line((m, footer_y - 16, m + cw, footer_y - 16), fill=subtle, width=2)
        pen.text((m, footer_y), _draw.clip(spec.footer, footer_font, cw), font=footer_font, fill=muted)
        bottom = footer_y - 36

    if spec.title:
        title_size = min(112, max(spec.font_size + 20, 68))
        title_font = _draw.font(title_size, spec.theme.font_path)
        title_line = _draw.clip(spec.title, title_font, cw)
        pen.text((_pillow_aligned_x(m, cw, title_line, title_font, spec.align), y), title_line, font=title_font, fill=fg)
        y += int(title_size * 1.25)
        if spec.subtitle:
            sub_size = max(28, int(title_size * 0.5))
            sub_font = _draw.font(sub_size, spec.theme.font_path)
            sub_line = _draw.clip(spec.subtitle, sub_font, cw)
            pen.text((_pillow_aligned_x(m, cw, sub_line, sub_font, spec.align), y), sub_line, font=sub_font, fill=muted)
            y += int(sub_size * 1.4)
        pen.line((m, y + 6, m + cw, y + 6), fill=border, width=3)
        y += 32
    elif spec.subtitle:
        sub_size = max(28, int(spec.font_size * 0.7))
        sub_font = _draw.font(sub_size, spec.theme.font_path)
        sub_line = _draw.clip(spec.subtitle, sub_font, cw)
        pen.text((_pillow_aligned_x(m, cw, sub_line, sub_font, spec.align), y), sub_line, font=sub_font, fill=muted)
        y += int(sub_size * 1.5)

    body_font = _draw.font(spec.font_size, spec.theme.font_path)
    line_step = int(spec.font_size * 1.38)
    avail_h = max(line_step, bottom - y)
    max_lines = max(1, avail_h // line_step)
    lines = _draw.wrap(spec.body, body_font, cw, max_lines=max_lines)
    block_h = len(lines) * line_step
    if not spec.title and not spec.subtitle and spec.align == "center" and block_h < avail_h:
        y += (avail_h - block_h) // 2
    for line in lines:
        if line:
            pen.text((_pillow_aligned_x(m, cw, line, body_font, spec.align), y), line, font=body_font, fill=fg)
        y += line_step
    return _pack_pillow_image(image, dither)


def _render_card_pillow(spec: CardSpec, dither: str) -> bytes:
    pal = _palette_for(spec.theme)
    image, pen, _draw = _pillow_canvas(pal)
    m = spec.theme.margin
    card_x, card_y = m, m
    card_w, card_h = PANEL_WIDTH - 2 * m, PANEL_HEIGHT - 2 * m
    fg = pal.gray(pal.fg)
    bg = pal.gray(pal.bg)
    muted = pal.gray(pal.muted)
    subtle = pal.gray(pal.subtle)
    border = pal.gray(pal.border)
    surface = pal.gray(pal.surface)

    pen.rectangle((card_x, card_y, card_x + card_w, card_y + card_h), fill=surface, outline=border, width=4)

    pad = 56
    ix, iy = card_x + pad, card_y + pad
    iw = card_w - 2 * pad
    bottom = card_y + card_h - pad

    if spec.footer:
        footer_font = _draw.font(30, spec.theme.font_path)
        footer_y = bottom - 38
        pen.line((ix, footer_y - 16, ix + iw, footer_y - 16), fill=subtle, width=2)
        pen.text((ix, footer_y), _draw.clip(spec.footer, footer_font, iw), font=footer_font, fill=muted)
        bottom = footer_y - 34

    title_font = _draw.font(72, spec.theme.font_path)
    title_w = iw
    if spec.badge:
        badge_font = _draw.font(36, spec.theme.font_path)
        badge_text = _draw.clip(spec.badge, badge_font, iw // 3)
        badge_tw = int(math.ceil(badge_font.getlength(badge_text)))
        badge_w = badge_tw + 44
        badge_h = 60
        badge_x = ix + iw - badge_w
        pen.rectangle((badge_x, iy + 6, badge_x + badge_w, iy + 6 + badge_h), fill=fg)
        pen.text((badge_x + 22, iy + 14), badge_text, font=badge_font, fill=bg)
        title_w = max(120, badge_x - ix - 28)

    pen.text((ix, iy), _draw.clip(spec.title, title_font, title_w), font=title_font, fill=fg)
    iy += 96
    pen.line((ix, iy, ix + iw, iy), fill=border, width=3)
    iy += 32

    progress_reserve = 96 if spec.progress is not None else 0
    content_bottom = bottom - progress_reserve

    if spec.body:
        body_font = _draw.font(48, spec.theme.font_path)
        step = 68
        body_max_lines = max(1, (content_bottom - iy) // step)
        if spec.items:
            body_max_lines = min(body_max_lines, 5)
        for line in _draw.wrap(spec.body, body_font, iw, max_lines=body_max_lines):
            if iy + 48 > content_bottom:
                break
            if line:
                pen.text((ix, iy), line, font=body_font, fill=fg)
            iy += step
        iy += 18

    if spec.items:
        item_font = _draw.font(42, spec.theme.font_path)
        step = 62
        for item in spec.items:
            if iy + 42 > content_bottom:
                break
            pen.text((ix, iy), _draw.clip(f"\u2022 {item}", item_font, iw), font=item_font, fill=fg)
            iy += step

    if spec.progress is not None:
        bar_h = 38
        bar_y = bottom - bar_h
        pct_font = _draw.font(36, spec.theme.font_path)
        pct_text = f"{round(spec.progress * 100)}%"
        label_w = int(math.ceil(pct_font.getlength(pct_text))) + 28
        bar_w = max(80, iw - label_w)
        pen.rectangle((ix, bar_y, ix + bar_w, bar_y + bar_h), fill=bg, outline=fg, width=3)
        fill_w = int(round((bar_w - 8) * spec.progress))
        if fill_w > 0:
            pen.rectangle((ix + 4, bar_y + 4, ix + 4 + fill_w, bar_y + bar_h - 4), fill=fg)
        pen.text((ix + bar_w + 20, bar_y - 2), pct_text, font=pct_font, fill=fg)

    return _pack_pillow_image(image, dither)


def _render_dashboard_pillow(spec: DashboardSpec, dither: str) -> bytes:
    pal = _palette_for(spec.theme)
    image, pen, _draw = _pillow_canvas(pal)
    m = spec.theme.margin
    cw = PANEL_WIDTH - 2 * m
    y = m
    bottom = PANEL_HEIGHT - m
    fg = pal.gray(pal.fg)
    muted = pal.gray(pal.muted)
    subtle = pal.gray(pal.subtle)
    border = pal.gray(pal.border)
    surface = pal.gray(pal.surface)

    if spec.footer:
        footer_font = _draw.font(28, spec.theme.font_path)
        footer_y = bottom - 34
        pen.line((m, footer_y - 14, m + cw, footer_y - 14), fill=subtle, width=2)
        pen.text((m, footer_y), _draw.clip(spec.footer, footer_font, cw), font=footer_font, fill=muted)
        bottom = footer_y - 28

    title_font = _draw.font(68, spec.theme.font_path)
    pen.text((m, y), _draw.clip(spec.title, title_font, cw), font=title_font, fill=fg)
    y += 82
    if spec.subtitle:
        sub_font = _draw.font(36, spec.theme.font_path)
        pen.text((m, y), _draw.clip(spec.subtitle, sub_font, cw), font=sub_font, fill=muted)
        y += 48
    pen.line((m, y + 4, m + cw, y + 4), fill=border, width=3)
    y += 28

    count = len(spec.sections)
    cols = 1 if count == 1 else 2
    rows = (count + cols - 1) // cols
    gap = 28
    grid_h = max(120, bottom - y)
    cell_h = (grid_h - gap * (rows - 1)) // rows
    base_cell_w = (cw - gap * (cols - 1)) // cols

    hdr_font = _draw.font(34, spec.theme.font_path)
    val_font = _draw.font(88 if rows <= 2 else 64, spec.theme.font_path)
    det_font = _draw.font(30, spec.theme.font_path)
    item_font = _draw.font(36 if rows <= 2 else 30, spec.theme.font_path)
    item_step = 48 if rows <= 2 else 40

    for idx, section in enumerate(spec.sections):
        row = idx // cols
        col = idx % cols
        span_full = cols == 2 and count % 2 == 1 and idx == count - 1
        cx = m + col * (base_cell_w + gap)
        cy = y + row * (cell_h + gap)
        cell_w = cw if span_full else base_cell_w

        pen.rectangle((cx, cy, cx + cell_w, cy + cell_h), fill=surface, outline=border, width=3)

        pad = 28
        sx, sy = cx + pad, cy + pad
        sw = cell_w - 2 * pad
        sbottom = cy + cell_h - pad

        pen.text((sx, sy), _draw.clip(section.title, hdr_font, sw), font=hdr_font, fill=muted)
        sy += 44
        pen.line((sx, sy, sx + sw, sy), fill=subtle, width=2)
        sy += 16

        if section.value:
            val_h = 98 if rows <= 2 else 74
            if sy + val_h <= sbottom:
                pen.text((sx, sy), _draw.clip(section.value, val_font, sw), font=val_font, fill=fg)
                sy += val_h

        if section.detail:
            if sy + 38 <= sbottom:
                pen.text((sx, sy), _draw.clip(section.detail, det_font, sw), font=det_font, fill=muted)
                sy += 42

        if section.items:
            for item in section.items:
                if sy + item_step > sbottom + 8:
                    break
                pen.text((sx, sy), _draw.clip(f"\u2022 {item}", item_font, sw), font=item_font, fill=fg)
                sy += item_step

    return _pack_pillow_image(image, dither)


def render_text(spec: TextSpec, *, dither: str = "none", backend: str = "auto") -> RenderResult:
    """Render a TextSpec into a packed 1872x1404 4-bit Pixer frame."""
    if not isinstance(spec, TextSpec):
        raise TypeError("spec must be a TextSpec")
    chosen = _resolve_backend(backend, dither)
    non_ascii = _contains_non_ascii((spec.title, spec.subtitle, spec.body, spec.footer))
    packed = _render_text_pillow(spec, dither) if chosen == "pillow" else _render_text_bitmap(spec)
    return RenderResult(packed=packed, width=PANEL_WIDTH, height=PANEL_HEIGHT, backend=chosen, has_non_ascii=non_ascii)


def render_card(spec: CardSpec, *, dither: str = "none", backend: str = "auto") -> RenderResult:
    """Render a CardSpec into a packed 1872x1404 4-bit Pixer frame."""
    if not isinstance(spec, CardSpec):
        raise TypeError("spec must be a CardSpec")
    chosen = _resolve_backend(backend, dither)
    non_ascii = _contains_non_ascii((spec.title, spec.body, spec.badge, *spec.items, spec.footer))
    packed = _render_card_pillow(spec, dither) if chosen == "pillow" else _render_card_bitmap(spec)
    return RenderResult(packed=packed, width=PANEL_WIDTH, height=PANEL_HEIGHT, backend=chosen, has_non_ascii=non_ascii)


def render_dashboard(spec: DashboardSpec, *, dither: str = "none", backend: str = "auto") -> RenderResult:
    """Render a DashboardSpec into a packed 1872x1404 4-bit Pixer frame."""
    if not isinstance(spec, DashboardSpec):
        raise TypeError("spec must be a DashboardSpec")
    chosen = _resolve_backend(backend, dither)
    non_ascii = _contains_non_ascii(
        (
            spec.title,
            spec.subtitle,
            spec.footer,
            *(s.title for s in spec.sections),
            *(s.value for s in spec.sections),
            *(s.detail for s in spec.sections),
            *(item for s in spec.sections for item in s.items),
        )
    )
    packed = _render_dashboard_pillow(spec, dither) if chosen == "pillow" else _render_dashboard_bitmap(spec)
    return RenderResult(packed=packed, width=PANEL_WIDTH, height=PANEL_HEIGHT, backend=chosen, has_non_ascii=non_ascii)
