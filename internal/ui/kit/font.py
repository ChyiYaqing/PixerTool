"""Crisp scalable 5x8 bitmap font renderer with e-ink 4-gray anti-aliasing."""

from __future__ import annotations

from typing import Optional

from internal.ui.kit.canvas import FrameCanvas, _clamp_level

__all__ = ["GLYPH_HEIGHT", "GLYPH_WIDTH", "draw_text", "measure_text"]

GLYPH_WIDTH = 5
GLYPH_HEIGHT = 8
CHAR_GAP = 1
LINE_GAP = 2
CHAR_PITCH = GLYPH_WIDTH + CHAR_GAP  # 6
LINE_PITCH = GLYPH_HEIGHT + LINE_GAP  # 10

# Full printable ASCII (0x20..0x7E) + degree symbol '°' (\u00b0).
# Each glyph is 8 rows of 5-bit integers (bit 4 = leftmost pixel, bit 0 = rightmost).
# Uppercase & digits occupy rows 0..6; lowercase descenders & commas use row 7.
_GLYPHS: dict[str, tuple[int, ...]] = {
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
    "2": (0x0E, 0x11, 0x01, 0x06, 0x08, 0x10, 0x1F, 0x00),
    "3": (0x0E, 0x11, 0x01, 0x06, 0x01, 0x11, 0x0E, 0x00),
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
    "@": (0x0E, 0x11, 0x17, 0x15, 0x17, 0x10, 0x0E, 0x00),
    "A": (0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11, 0x00),
    "B": (0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E, 0x00),
    "C": (0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E, 0x00),
    "D": (0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C, 0x00),
    "E": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F, 0x00),
    "F": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10, 0x00),
    "G": (0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F, 0x00),
    "H": (0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11, 0x00),
    "I": (0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E, 0x00),
    "J": (0x07, 0x02, 0x02, 0x02, 0x12, 0x12, 0x0C, 0x00),
    "K": (0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11, 0x00),
    "L": (0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F, 0x00),
    "M": (0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11, 0x00),
    "N": (0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11, 0x00),
    "O": (0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E, 0x00),
    "P": (0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10, 0x00),
    "Q": (0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D, 0x00),
    "R": (0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11, 0x00),
    "S": (0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E, 0x00),
    "T": (0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x00),
    "U": (0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E, 0x00),
    "V": (0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04, 0x00),
    "W": (0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11, 0x00),
    "X": (0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11, 0x00),
    "Y": (0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04, 0x00),
    "Z": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F, 0x00),
    "[": (0x0E, 0x08, 0x08, 0x08, 0x08, 0x08, 0x0E, 0x00),
    "\\": (0x10, 0x10, 0x08, 0x04, 0x02, 0x01, 0x01, 0x00),
    "]": (0x0E, 0x02, 0x02, 0x02, 0x02, 0x02, 0x0E, 0x00),
    "^": (0x04, 0x0A, 0x11, 0x00, 0x00, 0x00, 0x00, 0x00),
    "_": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1F, 0x00),
    "`": (0x08, 0x04, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00),
    "a": (0x00, 0x00, 0x0E, 0x01, 0x0F, 0x11, 0x0F, 0x00),
    "b": (0x10, 0x10, 0x1E, 0x11, 0x11, 0x11, 0x1E, 0x00),
    "c": (0x00, 0x00, 0x0E, 0x10, 0x10, 0x11, 0x0E, 0x00),
    "d": (0x01, 0x01, 0x0F, 0x11, 0x11, 0x11, 0x0F, 0x00),
    "e": (0x00, 0x00, 0x0E, 0x11, 0x1F, 0x10, 0x0E, 0x00),
    "f": (0x06, 0x08, 0x1E, 0x08, 0x08, 0x08, 0x08, 0x00),
    "g": (0x00, 0x00, 0x0F, 0x11, 0x11, 0x0F, 0x01, 0x0E),
    "h": (0x10, 0x10, 0x1E, 0x11, 0x11, 0x11, 0x11, 0x00),
    "i": (0x04, 0x00, 0x0C, 0x04, 0x04, 0x04, 0x0E, 0x00),
    "j": (0x02, 0x00, 0x06, 0x02, 0x02, 0x12, 0x12, 0x0C),
    "k": (0x10, 0x10, 0x12, 0x14, 0x18, 0x14, 0x12, 0x00),
    "l": (0x0C, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E, 0x00),
    "m": (0x00, 0x00, 0x1A, 0x15, 0x15, 0x15, 0x15, 0x00),
    "n": (0x00, 0x00, 0x1E, 0x11, 0x11, 0x11, 0x11, 0x00),
    "o": (0x00, 0x00, 0x0E, 0x11, 0x11, 0x11, 0x0E, 0x00),
    "p": (0x00, 0x00, 0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10),
    "q": (0x00, 0x00, 0x0F, 0x11, 0x11, 0x0F, 0x01, 0x01),
    "r": (0x00, 0x00, 0x16, 0x19, 0x10, 0x10, 0x10, 0x00),
    "s": (0x00, 0x00, 0x0F, 0x10, 0x0E, 0x01, 0x1E, 0x00),
    "t": (0x08, 0x08, 0x1E, 0x08, 0x08, 0x09, 0x06, 0x00),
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
    "\u00b0": (0x0E, 0x0A, 0x0E, 0x00, 0x00, 0x00, 0x00, 0x00),  # °
}

_FALLBACK_CHAR_MAP: dict[str, str] = {
    "\u2013": "-",
    "\u2014": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2022": "*",
    "\u00a0": " ",
}

_UNKNOWN_GLYPH = _GLYPHS["?"]


def _glyph_for(ch: str) -> tuple[int, ...]:
    glyph = _GLYPHS.get(ch)
    if glyph is not None:
        return glyph
    mapped = _FALLBACK_CHAR_MAP.get(ch)
    if mapped is not None:
        return _GLYPHS[mapped]
    return _UNKNOWN_GLYPH


def _glyph_bit(glyph: tuple[int, ...], col: int, row: int) -> int:
    if col < 0 or col >= GLYPH_WIDTH or row < 0 or row >= GLYPH_HEIGHT:
        return 0
    return (glyph[row] >> (GLYPH_WIDTH - 1 - col)) & 1


def _blend_eink(fg: int, bg: int, weight_fg: float) -> int:
    """Blend fg toward bg and quantize cleanly to 4-bit grayscale."""
    val = int(round(fg * weight_fg + bg * (1.0 - weight_fg)))
    return _clamp_level(val)


def _line_width(line: str, scale: int) -> int:
    if not line:
        return 0
    return (len(line) * CHAR_PITCH - CHAR_GAP) * scale


def measure_text(text: str, *, scale: int = 4) -> tuple[int, int]:
    """Measure pixel ``(width, height)`` of ``text`` at integer ``scale``."""
    if scale < 1:
        raise ValueError("scale must be >= 1")
    if not text:
        return (0, 0)
    lines = text.split("\n")
    width = max(_line_width(line, scale) for line in lines)
    height = (len(lines) * GLYPH_HEIGHT + (len(lines) - 1) * LINE_GAP) * scale
    return (width, height)


def _truncate_line(line: str, scale: int, max_width: int) -> str:
    if max_width <= 0 or not line:
        return ""
    if _line_width(line, scale) <= max_width:
        return line

    char_px = CHAR_PITCH * scale
    max_chars = (max_width + CHAR_GAP * scale) // char_px
    if max_chars <= 0:
        return ""
    if max_chars <= 3:
        return "." * max_chars
    return line[: max_chars - 3] + "..."


def _blend_pixel(canvas: FrameCanvas, x: int, y: int, fg: int, weight_fg: float) -> None:
    if x < 0 or x >= canvas.width or y < 0 or y >= canvas.height:
        return
    bg = canvas.get_pixel(x, y)
    canvas.set_pixel(x, y, _blend_eink(fg, bg, weight_fg))


def _sample_bg(canvas: FrameCanvas, x: int, y: int, default: int) -> int:
    if x < 0 or x >= canvas.width or y < 0 or y >= canvas.height:
        return default
    return canvas.get_pixel(x, y)


def _draw_glyph(
    canvas: FrameCanvas,
    ox: int,
    oy: int,
    glyph: tuple[int, ...],
    scale: int,
    level: int,
    antialiased: bool,
) -> None:
    if not antialiased or scale < 2:
        for row in range(GLYPH_HEIGHT):
            bits = glyph[row]
            if not bits:
                continue
            py = oy + row * scale
            for col in range(GLYPH_WIDTH):
                if (bits >> (GLYPH_WIDTH - 1 - col)) & 1:
                    canvas.fill_rect(ox + col * scale, py, scale, scale, level)
        return

    # Crisp e-ink 4-gray anti-aliasing on diagonal/curved transitions:
    # - Horizontal/vertical stems and square corners remain 100% sharp.
    # - Inner diagonal corners receive a smooth multi-level gray bevel.
    # - Outer diagonal staircase tips receive subtle softening toward original background.
    bevel = max(1, scale // 2)
    outer = max(1, scale // 3)
    fallback_bg = 15 if level < 8 else 0

    for row in range(GLYPH_HEIGHT):
        py = oy + row * scale
        for col in range(GLYPH_WIDTH):
            px = ox + col * scale
            on = _glyph_bit(glyph, col, row)

            left = _glyph_bit(glyph, col - 1, row)
            right = _glyph_bit(glyph, col + 1, row)
            up = _glyph_bit(glyph, col, row - 1)
            down = _glyph_bit(glyph, col, row + 1)

            if on:
                up_left = _glyph_bit(glyph, col - 1, row - 1)
                up_right = _glyph_bit(glyph, col + 1, row - 1)
                down_left = _glyph_bit(glyph, col - 1, row + 1)
                down_right = _glyph_bit(glyph, col + 1, row + 1)

                # Capture underlying background before filling the solid block
                soft_pixels: list[tuple[int, int, int, float]] = []
                if not left and not up and not up_left and (down_left or up_right):
                    for dy in range(outer):
                        for dx in range(outer - dy):
                            sx, sy = px + dx, py + dy
                            w = 0.45 + 0.35 * ((dx + dy) / outer)
                            soft_pixels.append((sx, sy, _sample_bg(canvas, sx, sy, fallback_bg), w))
                if not right and not up and not up_right and (down_right or up_left):
                    for dy in range(outer):
                        for dx in range(outer - dy):
                            sx, sy = px + scale - 1 - dx, py + dy
                            w = 0.45 + 0.35 * ((dx + dy) / outer)
                            soft_pixels.append((sx, sy, _sample_bg(canvas, sx, sy, fallback_bg), w))
                if not left and not down and not down_left and (up_left or down_right):
                    for dy in range(outer):
                        for dx in range(outer - dy):
                            sx, sy = px + dx, py + scale - 1 - dy
                            w = 0.45 + 0.35 * ((dx + dy) / outer)
                            soft_pixels.append((sx, sy, _sample_bg(canvas, sx, sy, fallback_bg), w))
                if not right and not down and not down_right and (up_right or down_left):
                    for dy in range(outer):
                        for dx in range(outer - dy):
                            sx, sy = px + scale - 1 - dx, py + scale - 1 - dy
                            w = 0.45 + 0.35 * ((dx + dy) / outer)
                            soft_pixels.append((sx, sy, _sample_bg(canvas, sx, sy, fallback_bg), w))

                canvas.fill_rect(px, py, scale, scale, level)
                for sx, sy, bg, w in soft_pixels:
                    canvas.set_pixel(sx, sy, _blend_eink(level, bg, w))
            else:
                # Inner diagonal staircase bevel inside empty cells adjacent to two lit orthogonals
                if left and up and not _glyph_bit(glyph, col - 1, row - 1):
                    for dy in range(bevel):
                        for dx in range(bevel - dy):
                            w = 1.0 - (dx + dy + 1) / (bevel + 1)
                            _blend_pixel(canvas, px + dx, py + dy, level, w)
                if right and up and not _glyph_bit(glyph, col + 1, row - 1):
                    for dy in range(bevel):
                        for dx in range(bevel - dy):
                            w = 1.0 - (dx + dy + 1) / (bevel + 1)
                            _blend_pixel(canvas, px + scale - 1 - dx, py + dy, level, w)
                if left and down and not _glyph_bit(glyph, col - 1, row + 1):
                    for dy in range(bevel):
                        for dx in range(bevel - dy):
                            w = 1.0 - (dx + dy + 1) / (bevel + 1)
                            _blend_pixel(canvas, px + dx, py + scale - 1 - dy, level, w)
                if right and down and not _glyph_bit(glyph, col + 1, row + 1):
                    for dy in range(bevel):
                        for dx in range(bevel - dy):
                            w = 1.0 - (dx + dy + 1) / (bevel + 1)
                            _blend_pixel(
                                canvas,
                                px + scale - 1 - dx,
                                py + scale - 1 - dy,
                                level,
                                w,
                            )


def draw_text(
    canvas: FrameCanvas,
    x: int,
    y: int,
    text: str,
    *,
    scale: int = 4,
    level: int = 0,
    align: str = "left",
    antialiased: bool = True,
    max_width: Optional[int] = None,
) -> tuple[int, int]:
    """Render ``text`` onto ``canvas`` and return ``(rendered_width, rendered_height)``."""
    if scale < 1:
        raise ValueError("scale must be >= 1")
    if align not in ("left", "center", "right"):
        raise ValueError("align must be one of 'left', 'center', 'right'")
    if not text:
        return (0, 0)
    if max_width is not None and max_width <= 0:
        return (0, 0)

    lvl = _clamp_level(level)
    raw_lines = text.split("\n")
    lines = [
        _truncate_line(line, scale, max_width) if max_width is not None else line
        for line in raw_lines
    ]
    if all(line == "" for line in lines):
        return (0, 0)

    max_drawn_w = 0
    pitch_x = CHAR_PITCH * scale
    pitch_y = LINE_PITCH * scale

    for idx, line in enumerate(lines):
        lw = _line_width(line, scale)
        if lw > max_drawn_w:
            max_drawn_w = lw
        if not line:
            continue

        if align == "left":
            start_x = x
        elif align == "center":
            start_x = x - lw // 2
        else:
            start_x = x - lw

        line_y = y + idx * pitch_y
        cx = start_x
        for ch in line:
            if ch != " ":
                _draw_glyph(canvas, cx, line_y, _glyph_for(ch), scale, lvl, antialiased)
            cx += pitch_x

    total_h = (len(lines) * GLYPH_HEIGHT + (len(lines) - 1) * LINE_GAP) * scale
    return (max_drawn_w, total_h)
