"""4-bit low-nibble-first grayscale framebuffer canvas for Pixer e-ink displays."""

from __future__ import annotations

from typing import Optional

from pixer.hal import FRAME_BYTES, PANEL_HEIGHT, PANEL_WIDTH, ROW_STRIDE

__all__ = ["FrameCanvas"]


def _clamp_level(level: int) -> int:
    lvl = int(level)
    if lvl < 0:
        return 0
    if lvl > 15:
        return 15
    return lvl


def _clip_line(
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    xmin: int,
    ymin: int,
    xmax: int,
    ymax: int,
) -> Optional[tuple[int, int, int, int]]:
    """Cohen-Sutherland line clipping to keep Bresenham iteration bounded."""
    INSIDE, LEFT, RIGHT, BOTTOM, TOP = 0, 1, 2, 4, 8

    def code(x: float, y: float) -> int:
        c = INSIDE
        if x < xmin:
            c |= LEFT
        elif x > xmax:
            c |= RIGHT
        if y < ymin:
            c |= TOP
        elif y > ymax:
            c |= BOTTOM
        return c

    fx0, fy0, fx1, fy1 = float(x0), float(y0), float(x1), float(y1)
    c0 = code(fx0, fy0)
    c1 = code(fx1, fy1)

    while True:
        if (c0 | c1) == 0:
            return int(round(fx0)), int(round(fy0)), int(round(fx1)), int(round(fy1))
        if (c0 & c1) != 0:
            return None

        c_out = c0 if c0 != 0 else c1
        dx = fx1 - fx0
        dy = fy1 - fy0

        if c_out & TOP:
            x = fx0 + dx * (ymin - fy0) / dy if dy != 0 else fx0
            y = float(ymin)
        elif c_out & BOTTOM:
            x = fx0 + dx * (ymax - fy0) / dy if dy != 0 else fx0
            y = float(ymax)
        elif c_out & RIGHT:
            y = fy0 + dy * (xmax - fx0) / dx if dx != 0 else fy0
            x = float(xmax)
        else:
            y = fy0 + dy * (xmin - fx0) / dx if dx != 0 else fy0
            x = float(xmin)

        if c_out == c0:
            fx0, fy0 = x, y
            c0 = code(fx0, fy0)
        else:
            fx1, fy1 = x, y
            c1 = code(fx1, fy1)


class FrameCanvas:
    """In-memory 4-bit low-nibble-first grayscale framebuffer.

    Pixel packing matches Pixer's native format:
    - 4-bit grayscale: ``0`` = black, ``15`` = white
    - Two pixels per byte, low nibble first: ``byte = left | (right << 4)``
    - Default geometry: ``1872 x 1404``, row stride ``936`` bytes, ``1,314,144`` bytes total
    """

    def __init__(
        self,
        width: int = PANEL_WIDTH,
        height: int = PANEL_HEIGHT,
        fill_level: int = 15,
    ) -> None:
        if width < 1 or height < 1:
            raise ValueError("canvas width and height must be >= 1")
        self.width = int(width)
        self.height = int(height)
        self.row_stride = ROW_STRIDE if self.width == PANEL_WIDTH else (self.width + 1) // 2
        byte_count = FRAME_BYTES if (self.width == PANEL_WIDTH and self.height == PANEL_HEIGHT) else (
            self.row_stride * self.height
        )
        lvl = _clamp_level(fill_level)
        packed = lvl | (lvl << 4)
        self._buf = bytearray([packed]) * byte_count

    def to_bytes(self) -> bytes:
        """Return an immutable snapshot of the packed 4-bit framebuffer."""
        return bytes(self._buf)

    def copy(self) -> FrameCanvas:
        """Return an independent deep copy of this canvas."""
        clone = FrameCanvas.__new__(FrameCanvas)
        clone.width = self.width
        clone.height = self.height
        clone.row_stride = self.row_stride
        clone._buf = bytearray(self._buf)
        return clone

    def get_pixel(self, x: int, y: int) -> int:
        """Return the 4-bit grayscale level (0..15) at ``(x, y)``."""
        if x < 0 or x >= self.width or y < 0 or y >= self.height:
            raise IndexError(f"pixel ({x}, {y}) out of bounds for {self.width}x{self.height}")
        byte = self._buf[y * self.row_stride + (x >> 1)]
        return (byte >> 4) & 0x0F if (x & 1) else (byte & 0x0F)

    def set_pixel(self, x: int, y: int, level: int) -> None:
        """Set pixel ``(x, y)`` to ``level`` (0..15); clips silently if out of bounds."""
        if x < 0 or x >= self.width or y < 0 or y >= self.height:
            return
        lvl = _clamp_level(level)
        idx = y * self.row_stride + (x >> 1)
        if x & 1:
            self._buf[idx] = (self._buf[idx] & 0x0F) | (lvl << 4)
        else:
            self._buf[idx] = (self._buf[idx] & 0xF0) | lvl

    def fill_rect(self, x: int, y: int, w: int, h: int, level: int) -> None:
        """Fill an axis-aligned rectangle, silently clipping to canvas bounds."""
        if w <= 0 or h <= 0:
            return
        x0 = 0 if x < 0 else int(x)
        y0 = 0 if y < 0 else int(y)
        x1 = self.width if x + w > self.width else int(x + w)
        y1 = self.height if y + h > self.height else int(y + h)
        if x0 >= x1 or y0 >= y1:
            return

        lvl = _clamp_level(level)
        hi = lvl << 4
        packed = lvl | hi

        has_left = bool(x0 & 1)
        x0_even = x0 + 1 if has_left else x0
        left_byte_col = x0 >> 1

        has_right = bool(x1 & 1)
        x1_even = x1 - 1 if has_right else x1
        right_byte_col = (x1 - 1) >> 1

        mid_start = x0_even >> 1
        mid_end = x1_even >> 1
        mid_len = mid_end - mid_start
        mid_slice = bytes([packed]) * mid_len if mid_len > 0 else b""

        buf = self._buf
        stride = self.row_stride

        for row in range(y0, y1):
            base = row * stride
            if has_left:
                idx = base + left_byte_col
                buf[idx] = (buf[idx] & 0x0F) | hi
            if mid_len > 0:
                buf[base + mid_start : base + mid_end] = mid_slice
            if has_right:
                idx = base + right_byte_col
                buf[idx] = (buf[idx] & 0xF0) | lvl

    def stroke_rect(
        self,
        x: int,
        y: int,
        w: int,
        h: int,
        thickness: int = 2,
        level: int = 0,
    ) -> None:
        """Draw a rectangle outline strictly inside ``(x, y, w, h)``."""
        if w <= 0 or h <= 0 or thickness <= 0:
            return
        t = int(thickness)
        if t * 2 >= w or t * 2 >= h:
            self.fill_rect(x, y, w, h, level)
            return
        self.fill_rect(x, y, w, t, level)
        self.fill_rect(x, y + h - t, w, t, level)
        self.fill_rect(x, y + t, t, h - 2 * t, level)
        self.fill_rect(x + w - t, y + t, t, h - 2 * t, level)

    def draw_hline(
        self,
        x: int,
        y: int,
        length: int,
        thickness: int = 1,
        level: int = 0,
    ) -> None:
        """Draw a horizontal line starting at ``(x, y)`` of ``length`` pixels."""
        if length <= 0 or thickness <= 0:
            return
        self.fill_rect(x, y, length, thickness, level)

    def draw_vline(
        self,
        x: int,
        y: int,
        length: int,
        thickness: int = 1,
        level: int = 0,
    ) -> None:
        """Draw a vertical line starting at ``(x, y)`` of ``length`` pixels."""
        if length <= 0 or thickness <= 0:
            return
        self.fill_rect(x, y, thickness, length, level)

    def draw_line(
        self,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        level: int = 0,
        thickness: int = 1,
    ) -> None:
        """Draw a line segment from ``(x0, y0)`` to ``(x1, y1)`` with optional thickness."""
        if thickness <= 0:
            return
        t = int(thickness)
        lvl = _clamp_level(level)

        if y0 == y1:
            start_x = x0 if x0 <= x1 else x1
            span = abs(x1 - x0) + 1
            self.fill_rect(start_x, y0 - (t - 1) // 2, span, t, lvl)
            return
        if x0 == x1:
            start_y = y0 if y0 <= y1 else y1
            span = abs(y1 - y0) + 1
            self.fill_rect(x0 - (t - 1) // 2, start_y, t, span, lvl)
            return

        pad = t
        clipped = _clip_line(
            x0,
            y0,
            x1,
            y1,
            -pad,
            -pad,
            self.width - 1 + pad,
            self.height - 1 + pad,
        )
        if clipped is None:
            return
        cx, cy, tx, ty = clipped

        dx = abs(tx - cx)
        dy = -abs(ty - cy)
        sx = 1 if cx < tx else -1
        sy = 1 if cy < ty else -1
        err = dx + dy

        half = (t - 1) // 2
        if t == 1:
            while True:
                self.set_pixel(cx, cy, lvl)
                if cx == tx and cy == ty:
                    break
                e2 = 2 * err
                if e2 >= dy:
                    err += dy
                    cx += sx
                if e2 <= dx:
                    err += dx
                    cy += sy
        else:
            while True:
                self.fill_rect(cx - half, cy - half, t, t, lvl)
                if cx == tx and cy == ty:
                    break
                e2 = 2 * err
                if e2 >= dy:
                    err += dy
                    cx += sx
                if e2 <= dx:
                    err += dx
                    cy += sy
