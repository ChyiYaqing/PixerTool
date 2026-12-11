"""Unit tests for the zero-dependency Pixer e-ink UI kit (`internal.ui.kit`)."""

from __future__ import annotations

import math
import unittest

from pixer.hal import FRAME_BYTES, PANEL_HEIGHT, PANEL_WIDTH, ROW_STRIDE, Rect

from internal.ui.kit import (
    ICONS,
    FrameCanvas,
    binarize_icon,
    draw_card,
    draw_icon,
    draw_progress_bar,
    draw_text,
    measure_text,
)


def _rect_levels(canvas: FrameCanvas, x: int, y: int, w: int, h: int) -> set[int]:
    levels: set[int] = set()
    for py in range(max(0, y), min(canvas.height, y + h)):
        for px in range(max(0, x), min(canvas.width, x + w)):
            levels.add(canvas.get_pixel(px, py))
    return levels


def _ink_bbox(
    canvas: FrameCanvas,
    bg_level: int = 15,
) -> tuple[int, int, int, int]:
    min_x, min_y = canvas.width, canvas.height
    max_x, max_y = -1, -1
    for py in range(canvas.height):
        for px in range(canvas.width):
            if canvas.get_pixel(px, py) != bg_level:
                if px < min_x:
                    min_x = px
                if py < min_y:
                    min_y = py
                if px > max_x:
                    max_x = px
                if py > max_y:
                    max_y = py
    return (min_x, min_y, max_x, max_y)


class TestFrameCanvas(unittest.TestCase):
    def test_default_panel_dimensions_and_exact_frame_bytes(self) -> None:
        canvas = FrameCanvas()
        self.assertEqual(canvas.width, PANEL_WIDTH)
        self.assertEqual(canvas.height, PANEL_HEIGHT)
        self.assertEqual(canvas.row_stride, ROW_STRIDE)
        raw = canvas.to_bytes()
        self.assertEqual(len(raw), FRAME_BYTES)
        self.assertEqual(len(raw), 1_314_144)
        self.assertEqual(raw[0], 0xFF)
        self.assertEqual(raw[-1], 0xFF)

        black = FrameCanvas(fill_level=0)
        self.assertEqual(len(black.to_bytes()), FRAME_BYTES)
        self.assertEqual(black.to_bytes()[:16], b"\x00" * 16)

    def test_low_nibble_first_packing_and_clamping(self) -> None:
        canvas = FrameCanvas(width=16, height=4, fill_level=15)
        # Left pixel (even x=2) goes in low nibble; right pixel (odd x=3) goes in high nibble.
        canvas.set_pixel(2, 1, 3)
        canvas.set_pixel(3, 1, 10)
        raw = canvas.to_bytes()
        byte_idx = 1 * canvas.row_stride + (2 // 2)
        self.assertEqual(raw[byte_idx], 3 | (10 << 4))
        self.assertEqual(canvas.get_pixel(2, 1), 3)
        self.assertEqual(canvas.get_pixel(3, 1), 10)

        # Updating only odd pixel preserves low nibble, and vice versa.
        canvas.set_pixel(3, 1, 0)
        self.assertEqual(canvas.get_pixel(2, 1), 3)
        self.assertEqual(canvas.get_pixel(3, 1), 0)

        # Clamping outside 0..15.
        canvas.set_pixel(0, 0, -42)
        canvas.set_pixel(1, 0, 999)
        self.assertEqual(canvas.get_pixel(0, 0), 0)
        self.assertEqual(canvas.get_pixel(1, 0), 15)

    def test_copy_is_independent(self) -> None:
        orig = FrameCanvas(width=32, height=16, fill_level=15)
        orig.fill_rect(4, 4, 8, 8, 2)
        cloned = orig.copy()
        self.assertEqual(orig.to_bytes(), cloned.to_bytes())

        cloned.fill_rect(4, 4, 8, 8, 11)
        self.assertEqual(orig.get_pixel(5, 5), 2)
        self.assertEqual(cloned.get_pixel(5, 5), 11)

    def test_fill_rect_all_nibble_parities(self) -> None:
        # Exhaustively verify every parity combination (even/odd starts and widths 1..6)
        for x0 in (0, 1, 2, 3, 4):
            for w in (1, 2, 3, 4, 5, 6):
                canvas = FrameCanvas(width=16, height=8, fill_level=15)
                canvas.fill_rect(x0, 2, w, 3, 5)
                for y in range(8):
                    for x in range(16):
                        expected = 5 if (x0 <= x < x0 + w and 2 <= y < 5) else 15
                        self.assertEqual(
                            canvas.get_pixel(x, y),
                            expected,
                            f"mismatch at ({x},{y}) for x0={x0}, w={w}",
                        )

    def test_bounds_safety_and_clipping(self) -> None:
        canvas = FrameCanvas(width=PANEL_WIDTH, height=PANEL_HEIGHT, fill_level=15)
        canvas.set_pixel(-1, 0, 0)
        canvas.set_pixel(PANEL_WIDTH, 0, 0)
        canvas.set_pixel(0, -1, 0)
        canvas.set_pixel(0, PANEL_HEIGHT, 0)
        canvas.fill_rect(-50, -50, 100, 100, 4)
        canvas.fill_rect(PANEL_WIDTH - 10, PANEL_HEIGHT - 10, 200, 200, 7)
        canvas.fill_rect(10, 10, 0, 10, 0)
        canvas.fill_rect(10, 10, 10, -5, 0)
        canvas.stroke_rect(-20, -20, 60, 60, thickness=4, level=1)
        canvas.draw_hline(-100, 5, 3000, thickness=2, level=2)
        canvas.draw_vline(5, -100, 3000, thickness=2, level=2)
        canvas.draw_line(-100_000, -100_000, 100_000, 100_000, level=0, thickness=3)
        canvas.draw_line(-500, -500, -10, -10, level=0, thickness=2)

        raw = canvas.to_bytes()
        self.assertEqual(len(raw), FRAME_BYTES)
        # Diagonal line passes through (0, 0) with level=0; off-diagonal inside (-50..50) is level=4
        self.assertEqual(canvas.get_pixel(0, 0), 0)
        self.assertEqual(canvas.get_pixel(20, 0), 4)
        self.assertEqual(canvas.get_pixel(PANEL_WIDTH - 1, PANEL_HEIGHT - 1), 7)

    def test_stroke_rect_and_lines(self) -> None:
        canvas = FrameCanvas(width=64, height=64, fill_level=15)
        canvas.stroke_rect(10, 10, 20, 16, thickness=2, level=1)
        # Corners and edges are level 1; interior remains 15.
        self.assertEqual(canvas.get_pixel(10, 10), 1)
        self.assertEqual(canvas.get_pixel(29, 25), 1)
        self.assertEqual(canvas.get_pixel(11, 11), 1)
        self.assertEqual(canvas.get_pixel(12, 12), 15)
        self.assertEqual(canvas.get_pixel(27, 23), 15)
        self.assertEqual(canvas.get_pixel(9, 10), 15)
        self.assertEqual(canvas.get_pixel(30, 10), 15)

        # Horizontal, vertical, and diagonal lines
        canvas2 = FrameCanvas(width=40, height=40, fill_level=15)
        canvas2.draw_hline(4, 5, 10, thickness=2, level=3)
        self.assertEqual(canvas2.get_pixel(4, 5), 3)
        self.assertEqual(canvas2.get_pixel(13, 6), 3)
        self.assertEqual(canvas2.get_pixel(14, 5), 15)

        canvas2.draw_vline(20, 4, 12, thickness=2, level=4)
        self.assertEqual(canvas2.get_pixel(20, 4), 4)
        self.assertEqual(canvas2.get_pixel(21, 15), 4)
        self.assertEqual(canvas2.get_pixel(20, 16), 15)

        canvas2.draw_line(2, 20, 12, 30, level=0, thickness=1)
        for i in range(11):
            self.assertEqual(canvas2.get_pixel(2 + i, 20 + i), 0)


class TestFontAndText(unittest.TestCase):
    def test_full_printable_ascii_and_degree_symbol(self) -> None:
        chars = [chr(code) for code in range(0x20, 0x7F)] + ["°"]
        for ch in chars:
            w, h = measure_text(ch, scale=2)
            self.assertGreater(w, 0)
            self.assertGreater(h, 0)
            canvas = FrameCanvas(width=w + 8, height=h + 8, fill_level=15)
            drawn = draw_text(canvas, 4, 4, ch, scale=2, level=0, antialiased=True)
            self.assertEqual(drawn, (w, h))
            min_x, min_y, max_x, max_y = _ink_bbox(canvas, bg_level=15)
            if ch == " ":
                self.assertEqual(max_x, -1)
            else:
                self.assertGreaterEqual(min_x, 4, f"char {ch!r} leaked left")
                self.assertGreaterEqual(min_y, 4, f"char {ch!r} leaked top")
                self.assertLess(max_x, 4 + w, f"char {ch!r} leaked right")
                self.assertLess(max_y, 4 + h, f"char {ch!r} leaked bottom")

    def test_alignment_left_center_right(self) -> None:
        text = "HM"
        w, h = measure_text(text, scale=3)
        canvas_l = FrameCanvas(width=200, height=60, fill_level=15)
        draw_text(canvas_l, 100, 10, text, scale=3, align="left", antialiased=False)
        min_x, _, max_x, _ = _ink_bbox(canvas_l)
        self.assertEqual(min_x, 100)
        self.assertEqual(max_x, 100 + w - 1)

        canvas_c = FrameCanvas(width=200, height=60, fill_level=15)
        draw_text(canvas_c, 100, 10, text, scale=3, align="center", antialiased=False)
        min_x, _, max_x, _ = _ink_bbox(canvas_c)
        self.assertEqual(min_x, 100 - w // 2)
        self.assertEqual(max_x, 100 - w // 2 + w - 1)

        canvas_r = FrameCanvas(width=200, height=60, fill_level=15)
        draw_text(canvas_r, 100, 10, text, scale=3, align="right", antialiased=False)
        min_x, _, max_x, _ = _ink_bbox(canvas_r)
        self.assertEqual(min_x, 100 - w)
        self.assertEqual(max_x, 100 - 1)

        with self.assertRaises(ValueError):
            draw_text(canvas_l, 0, 0, "X", align="justify")

    def test_antialiasing_produces_intermediate_eink_grays(self) -> None:
        sample = "O08/X°"
        w, h = measure_text(sample, scale=4)
        c_aliased = FrameCanvas(width=w + 16, height=h + 16, fill_level=15)
        draw_text(c_aliased, 8, 8, sample, scale=4, level=0, antialiased=False)
        levels_aliased = _rect_levels(c_aliased, 0, 0, c_aliased.width, c_aliased.height)
        self.assertEqual(levels_aliased, {0, 15})

        c_aa = FrameCanvas(width=w + 16, height=h + 16, fill_level=15)
        draw_text(c_aa, 8, 8, sample, scale=4, level=0, antialiased=True)
        levels_aa = _rect_levels(c_aa, 0, 0, c_aa.width, c_aa.height)
        intermediate = {lv for lv in levels_aa if 0 < lv < 15}
        self.assertIn(0, levels_aa)
        self.assertIn(15, levels_aa)
        self.assertTrue(len(intermediate) >= 2, f"expected intermediate AA grays, got {levels_aa}")

        # Verify light-on-dark anti-aliasing also produces intermediate levels
        c_dark = FrameCanvas(width=w + 16, height=h + 16, fill_level=0)
        draw_text(c_dark, 8, 8, sample, scale=4, level=15, antialiased=True)
        levels_dark = _rect_levels(c_dark, 0, 0, c_dark.width, c_dark.height)
        self.assertTrue(any(0 < lv < 15 for lv in levels_dark))

    def test_max_width_truncation_with_ellipsis(self) -> None:
        long_text = "Schedule Update For Morning Standup Meeting"
        scale = 3
        max_w = 140
        canvas = FrameCanvas(width=400, height=60, fill_level=15)
        drawn_w, drawn_h = draw_text(canvas, 10, 10, long_text, scale=scale, max_width=max_w)
        self.assertGreater(drawn_w, 0)
        self.assertLessEqual(drawn_w, max_w)
        self.assertGreater(drawn_h, 0)

        # Ensure rendered pixels never cross x + max_w
        _, _, max_x, _ = _ink_bbox(canvas)
        self.assertLess(max_x, 10 + max_w)

        # Compare against explicit expected truncated string ending in "..."
        full_w, _ = measure_text(long_text, scale=scale)
        self.assertGreater(full_w, max_w)
        expected_chars = (max_w + scale) // (6 * scale)
        expected_str = long_text[: expected_chars - 3] + "..."
        expected_canvas = FrameCanvas(width=400, height=60, fill_level=15)
        draw_text(expected_canvas, 10, 10, expected_str, scale=scale)
        self.assertEqual(canvas.to_bytes(), expected_canvas.to_bytes())

        # Edge case: max_width=0 draws nothing
        empty_canvas = FrameCanvas(width=100, height=40, fill_level=15)
        self.assertEqual(draw_text(empty_canvas, 5, 5, "Hello", max_width=0), (0, 0))
        self.assertEqual(_ink_bbox(empty_canvas)[2], -1)


class TestWidgets(unittest.TestCase):
    def test_draw_card_with_title_and_shadow(self) -> None:
        canvas = FrameCanvas(width=500, height=300, fill_level=15)
        inner = draw_card(
            canvas,
            40,
            30,
            320,
            180,
            title="Weather Overview",
            border_level=0,
            fill_level=15,
            title_scale=3,
            border_width=2,
            shadow=True,
        )
        self.assertIsInstance(inner, Rect)
        self.assertGreater(inner.x, 40)
        self.assertGreater(inner.y, 30)
        self.assertGreater(inner.width, 0)
        self.assertGreater(inner.height, 0)
        self.assertLess(inner.x + inner.width, 40 + 320)
        self.assertLess(inner.y + inner.height, 30 + 180)

        # Border is black
        self.assertEqual(canvas.get_pixel(40, 30), 0)
        self.assertEqual(canvas.get_pixel(359, 209), 0)
        # Drop shadow (level 12) appears to bottom-right outside card
        self.assertEqual(canvas.get_pixel(362, 212), 12)

        # Without shadow, area outside card stays white (15)
        no_shadow = FrameCanvas(width=500, height=300, fill_level=15)
        inner_plain = draw_card(
            no_shadow,
            40,
            30,
            320,
            180,
            title="",
            shadow=False,
        )
        self.assertEqual(no_shadow.get_pixel(362, 212), 15)
        # Card without title has more vertical content height than card with title
        self.assertGreater(inner_plain.height, inner.height)

    def test_draw_progress_bar_clamping_and_label(self) -> None:
        c0 = FrameCanvas(width=240, height=60, fill_level=15)
        draw_progress_bar(c0, 20, 10, 200, 32, -0.5, fill_level=2, bg_level=14, border_level=0)
        # Negative ratio clamps to 0.0 -> interior is all bg_level (14)
        self.assertEqual(_rect_levels(c0, 22, 12, 196, 28), {14})

        c1 = FrameCanvas(width=240, height=60, fill_level=15)
        draw_progress_bar(c1, 20, 10, 200, 32, 1.75, fill_level=2, bg_level=14, border_level=0)
        # >1.0 clamps to 1.0 -> interior is all fill_level (2)
        self.assertEqual(_rect_levels(c1, 22, 12, 196, 28), {2})

        cnan = FrameCanvas(width=240, height=60, fill_level=15)
        draw_progress_bar(cnan, 20, 10, 200, 32, math.nan, fill_level=2, bg_level=14, border_level=0)
        self.assertEqual(cnan.to_bytes(), c0.to_bytes())

        # Half-filled with label: renders dark fill, light bg, and contrasting label inside bar
        chalf = FrameCanvas(width=240, height=60, fill_level=15)
        draw_progress_bar(
            chalf,
            20,
            10,
            200,
            32,
            0.5,
            fill_level=2,
            bg_level=14,
            border_level=0,
            label="50%",
        )
        self.assertEqual(chalf.get_pixel(25, 25), 2)
        self.assertEqual(chalf.get_pixel(210, 25), 14)
        # Border untouched outside [20, 220) x [10, 42)
        self.assertEqual(chalf.get_pixel(19, 25), 15)
        self.assertEqual(chalf.get_pixel(220, 25), 15)
        # Label drew ink in the middle area
        mid_levels = _rect_levels(chalf, 90, 14, 60, 24)
        self.assertIn(0, mid_levels)


class TestIcons(unittest.TestCase):
    def test_required_icons_catalog(self) -> None:
        required = {"clock", "calendar", "sun", "cloud", "rain", "battery", "wifi", "check", "box"}
        self.assertTrue(required.issubset(ICONS.keys()))
        for name in required:
            grid = ICONS[name]
            self.assertIsInstance(grid, tuple)
            self.assertGreater(len(grid), 0)
            row_len = len(grid[0])
            self.assertGreater(row_len, 0)
            vals: set[int] = set()
            for row in grid:
                self.assertIsInstance(row, tuple)
                self.assertEqual(len(row), row_len, f"jagged icon {name}")
                vals.update(row)
            self.assertEqual(vals, {0, 1}, f"icon {name} must contain both 0 and 1")

    def test_binarize_icon_and_draw_icon(self) -> None:
        gray = [
            [0, 127, 128, 255],
            [200, 50, 129, 10],
        ]
        b = binarize_icon(gray, threshold=128)
        self.assertEqual(b, ((0, 0, 1, 1), (1, 0, 1, 0)))

        b_low = binarize_icon(gray, threshold=50)
        self.assertEqual(b_low, ((0, 1, 1, 1), (1, 1, 1, 0)))

        # Draw raw grayscale grid directly with draw_icon + bg_level
        canvas = FrameCanvas(width=64, height=32, fill_level=15)
        draw_icon(canvas, 4, 4, gray, scale=3, fg_level=1, bg_level=13, threshold=128)
        self.assertEqual(canvas.get_pixel(4, 4), 13)  # (0,0) -> 0 -> bg
        self.assertEqual(canvas.get_pixel(4 + 2 * 3, 4), 1)  # (2,0) -> 1 -> fg
        self.assertEqual(canvas.get_pixel(4, 4 + 3), 1)  # (0,1) -> 1 -> fg
        self.assertEqual(canvas.get_pixel(4 + 3 * 3, 4 + 3), 13)  # (3,1) -> 0 -> bg

        # Draw built-in binary icon with transparent background (bg_level=None)
        canvas2 = FrameCanvas(width=100, height=100, fill_level=12)
        draw_icon(canvas2, 10, 10, ICONS["sun"], scale=4, fg_level=0, bg_level=None)
        levels = _rect_levels(canvas2, 10, 10, 64, 64)
        self.assertEqual(levels, {0, 12})


if __name__ == "__main__":
    unittest.main()
