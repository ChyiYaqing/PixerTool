#!/usr/bin/env python3
"""Minimal closed-loop verification demo for the Pixer DisplayRenderer HAL and SimRenderer.

    python3 examples/hal_sim_demo.py
    python3 examples/hal_sim_demo.py --output ./sim_output

Requires only the Python 3.9+ standard library (no Pillow, no physical frame).
Draws directly into a native 1872x1404 4-bit low-nibble-first framebuffer, then
issues one FlushFull and one FlushPartial through SimRenderer, writing verifiable
PNG frames to ./sim_output/frame_001_full.png and ./sim_output/frame_002_partial.png.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pixer.hal import (  # noqa: E402
    FRAME_BYTES,
    PANEL_HEIGHT,
    PANEL_WIDTH,
    ROW_STRIDE,
    Rect,
    SimRenderer,
)

# Minimal 5x7 uppercase/digit bitmap font for zero-dependency test labels.
_FONT_5X7: dict[str, tuple[str, ...]] = {
    " ": (".....", ".....", ".....", ".....", ".....", ".....", "....."),
    "-": (".....", ".....", ".....", "#####", ".....", ".....", "....."),
    ".": (".....", ".....", ".....", ".....", ".....", "##...", "##..."),
    ":": (".....", "..#..", "..#..", ".....", "..#..", "..#..", "....."),
    "/": ("....#", "...#.", "...#.", "..#..", ".#...", ".#...", "#...."),
    "0": (".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."),
    "1": ("..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."),
    "2": (".###.", "#...#", "....#", "..##.", ".#...", "#....", "#####"),
    "3": ("####.", "....#", "....#", ".###.", "....#", "....#", "####."),
    "4": ("...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."),
    "5": ("#####", "#....", "####.", "....#", "....#", "#...#", ".###."),
    "6": (".###.", "#....", "####.", "#...#", "#...#", "#...#", ".###."),
    "7": ("#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."),
    "8": (".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."),
    "9": (".###.", "#...#", "#...#", ".####", "....#", "#...#", ".###."),
    "A": (".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "B": ("####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."),
    "C": (".###.", "#...#", "#....", "#....", "#....", "#...#", ".###."),
    "D": ("####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."),
    "E": ("#####", "#....", "#....", "####.", "#....", "#....", "#####"),
    "F": ("#####", "#....", "#....", "####.", "#....", "#....", "#...."),
    "G": (".###.", "#...#", "#....", "#..##", "#...#", "#...#", ".###."),
    "H": ("#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "I": (".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."),
    "K": ("#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"),
    "L": ("#....", "#....", "#....", "#....", "#....", "#....", "#####"),
    "M": ("#...#", "##.##", "#.#.#", "#...#", "#...#", "#...#", "#...#"),
    "N": ("#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"),
    "O": (".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "P": ("####.", "#...#", "#...#", "####.", "#....", "#....", "#...."),
    "R": ("####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"),
    "S": (".####", "#....", "#....", ".###.", "....#", "....#", "####."),
    "T": ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."),
    "U": ("#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "V": ("#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."),
    "W": ("#...#", "#...#", "#...#", "#...#", "#.#.#", "##.##", "#...#"),
    "X": ("#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"),
    "Y": ("#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."),
    "Z": ("#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"),
}


class Native4BitCanvas:
    """Direct writer for Pixer's 1872x1404 4-bit low-nibble-first framebuffer."""

    def __init__(self, fill_level: int = 15) -> None:
        level = max(0, min(15, fill_level))
        self.data = bytearray([level | (level << 4)]) * FRAME_BYTES

    def copy(self) -> Native4BitCanvas:
        clone = Native4BitCanvas.__new__(Native4BitCanvas)
        clone.data = bytearray(self.data)
        return clone

    def set_pixel(self, x: int, y: int, level: int) -> None:
        if not (0 <= x < PANEL_WIDTH and 0 <= y < PANEL_HEIGHT):
            return
        idx = y * ROW_STRIDE + (x >> 1)
        if x & 1:
            self.data[idx] = (self.data[idx] & 0x0F) | ((level & 0x0F) << 4)
        else:
            self.data[idx] = (self.data[idx] & 0xF0) | (level & 0x0F)

    def fill_rect(self, x: int, y: int, width: int, height: int, level: int) -> None:
        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(PANEL_WIDTH, x + width)
        y1 = min(PANEL_HEIGHT, y + height)
        if x0 >= x1 or y0 >= y1:
            return
        lvl = level & 0x0F
        pair = lvl | (lvl << 4)
        even_start = x0 + (x0 & 1)
        even_end = x1 - (x1 & 1)
        span = bytes([pair]) * ((even_end - even_start) // 2) if even_end > even_start else b""
        byte_start = even_start >> 1
        byte_end = even_end >> 1
        for row in range(y0, y1):
            base = row * ROW_STRIDE
            if x0 & 1:
                idx = base + (x0 >> 1)
                self.data[idx] = (self.data[idx] & 0x0F) | (lvl << 4)
            if span:
                self.data[base + byte_start : base + byte_end] = span
            if x1 & 1:
                idx = base + (x1 >> 1)
                self.data[idx] = (self.data[idx] & 0xF0) | lvl

    def stroke_rect(self, x: int, y: int, width: int, height: int, thickness: int, level: int) -> None:
        self.fill_rect(x, y, width, thickness, level)
        self.fill_rect(x, y + height - thickness, width, thickness, level)
        self.fill_rect(x, y, thickness, height, level)
        self.fill_rect(x + width - thickness, y, thickness, height, level)

    def draw_line(self, x0: int, y0: int, x1: int, y1: int, level: int, thickness: int = 1) -> None:
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        half = thickness // 2
        while True:
            if thickness <= 1:
                self.set_pixel(x0, y0, level)
            else:
                self.fill_rect(x0 - half, y0 - half, thickness, thickness, level)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def draw_text(self, x: int, y: int, text: str, scale: int, level: int) -> None:
        cursor = x
        for char in text.upper():
            glyph = _FONT_5X7.get(char, _FONT_5X7[" "])
            for row_i, row in enumerate(glyph):
                for col_i, bit in enumerate(row):
                    if bit == "#":
                        self.fill_rect(cursor + col_i * scale, y + row_i * scale, scale, scale, level)
            cursor += 6 * scale


def build_demo_frames() -> tuple[bytes, bytes, Rect]:
    """Construct frame 1 (full test pattern) and frame 2 (partial update + out-of-rect decoy)."""
    canvas = Native4BitCanvas(fill_level=15)

    # Outer double frame border and full-panel diagonals
    canvas.stroke_rect(24, 24, PANEL_WIDTH - 48, PANEL_HEIGHT - 48, 6, 0)
    canvas.stroke_rect(42, 42, PANEL_WIDTH - 84, PANEL_HEIGHT - 84, 2, 6)
    canvas.draw_line(48, 48, PANEL_WIDTH - 48, PANEL_HEIGHT - 48, 9, thickness=3)
    canvas.draw_line(PANEL_WIDTH - 48, 48, 48, PANEL_HEIGHT - 48, 9, thickness=3)

    # Top banner on a clean white strip so diagonals never obscure text
    canvas.fill_rect(120, 88, PANEL_WIDTH - 240, 148, 15)
    canvas.stroke_rect(120, 88, PANEL_WIDTH - 240, 148, 3, 0)
    canvas.draw_text(168, 120, "PIXER HAL 1872X1404 4BPP LSB", scale=8, level=0)
    canvas.draw_text(168, 190, "FRAME 001 FULL REFRESH TEST PATTERN", scale=4, level=5)

    # 16-level grayscale ramp (levels 0..15)
    ramp_x, ramp_y = 120, 290
    swatch_w, swatch_h = 102, 230
    canvas.fill_rect(ramp_x - 16, ramp_y - 16, swatch_w * 16 + 32, swatch_h + 92, 15)
    canvas.stroke_rect(ramp_x - 16, ramp_y - 16, swatch_w * 16 + 32, swatch_h + 92, 2, 0)
    for level in range(16):
        sx = ramp_x + level * swatch_w
        canvas.fill_rect(sx, ramp_y, swatch_w - 4, swatch_h, level)
        canvas.stroke_rect(sx, ramp_y, swatch_w - 4, swatch_h, 2, 0)
        label = f"{level:02d}"
        canvas.draw_text(sx + 26, ramp_y + swatch_h + 24, label, scale=4, level=0)

    # Lower target box that frame 2 will update via FlushPartial
    partial_rect = Rect(512, 760, 848, 384)
    canvas.fill_rect(partial_rect.x, partial_rect.y, partial_rect.width, partial_rect.height, 14)
    canvas.stroke_rect(partial_rect.x, partial_rect.y, partial_rect.width, partial_rect.height, 4, 0)
    canvas.draw_text(partial_rect.x + 76, partial_rect.y + 120, "PARTIAL ZONE READY", scale=6, level=0)
    canvas.draw_text(partial_rect.x + 76, partial_rect.y + 205, "WAITING FOR FLUSHPARTIAL", scale=4, level=4)

    frame1 = bytes(canvas.data)

    # Build frame 2: update inside partial_rect AND place a decoy outside partial_rect
    # to prove FlushPartial only touches the aligned partial region in virtual VRAM.
    canvas2 = canvas.copy()
    canvas2.fill_rect(partial_rect.x, partial_rect.y, partial_rect.width, partial_rect.height, 1)
    canvas2.stroke_rect(partial_rect.x + 12, partial_rect.y + 12, partial_rect.width - 24, partial_rect.height - 24, 4, 15)
    canvas2.draw_text(partial_rect.x + 68, partial_rect.y + 72, "FRAME 002 PARTIAL OK", scale=6, level=15)
    canvas2.draw_text(partial_rect.x + 68, partial_rect.y + 150, "ALIGNED 16PX / 1024B REGION", scale=4, level=12)
    # Checkerboard strip inside the partial zone for crisp nibble-order visual inspection
    tile = 32
    for row in range(3):
        for col in range(22):
            lvl = 15 if (row + col) % 2 == 0 else 4
            canvas2.fill_rect(partial_rect.x + 72 + col * tile, partial_rect.y + 224 + row * tile, tile, tile, lvl)

    # Decoy bar strictly outside partial_rect (must NOT appear in frame_002_partial.png)
    canvas2.fill_rect(120, 860, 260, 180, 0)
    frame2 = bytes(canvas2.data)

    return frame1, frame2, partial_rect


def main(argv: Optional[list[str]] = None) -> int:
    cli = argparse.ArgumentParser(description="Run Pixer HAL closed-loop verification with SimRenderer.")
    cli.add_argument("--output", type=Path, default=Path("./sim_output"), help="directory for exported PNGs")
    args = cli.parse_args(argv)

    frame1, frame2, partial_rect = build_demo_frames()
    with SimRenderer(args.output) as renderer:
        print(f"Initialized SimRenderer ({renderer.Width()}x{renderer.Height()}, 4-bit LSB, stride {ROW_STRIDE} B)")
        res_full = renderer.FlushFull(frame1)
        print(f"[1] {res_full.mode.upper():7s} -> {res_full.output_path} ({res_full.sent:,} bytes)")
        res_partial = renderer.FlushPartial(frame2, partial_rect)
        print(
            f"[2] {res_partial.mode.upper():7s} -> {res_partial.output_path} "
            f"(aligned={tuple(res_partial.region)}, {res_partial.sent:,} bytes, degraded={res_partial.degraded})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
