import struct
import sys
import tempfile
import unittest
import unittest.mock
import zlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pixer import render  # noqa: E402


def decode_gray_png(data: bytes) -> tuple[int, int, bytes]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    chunks, at = {}, 8
    while at < len(data):
        length, kind = struct.unpack(">I4s", data[at : at + 8])
        chunks[kind] = data[at + 8 : at + 8 + length]
        at += 12 + length
    width, height, depth, color = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    assert (depth, color) == (8, 0)
    raw = zlib.decompress(chunks[b"IDAT"])
    stride = width + 1
    pixels = b"".join(raw[y * stride + 1 : (y + 1) * stride] for y in range(height))
    return width, height, pixels


def ink_x_bounds(pixels: bytes, width: int, height: int, bg: int = 255) -> tuple[int, int]:
    left, right = width, -1
    for y in range(height):
        row = pixels[y * width : (y + 1) * width]
        for x, value in enumerate(row):
            if value != bg:
                if x < left:
                    left = x
                if x > right:
                    right = x
    return left, right


class RenderBitmapTests(unittest.TestCase):
    def test_render_text_bitmap_produces_valid_frame_and_png(self):
        spec = render.TextSpec(
            title="Daily Brief",
            subtitle="Thursday Morning",
            body="All systems operational.\nSecond line with wrapping " + ("word " * 25),
            footer="Updated 09:00",
            align="left",
            font_size=56,
        )
        result = render.render_text(spec, backend="bitmap")
        self.assertEqual((result.width, result.height, result.backend), (1872, 1404, "bitmap"))
        self.assertEqual(len(result.packed), render.FRAME_BYTES)
        self.assertFalse(result.has_non_ascii)

        png = result.to_png()
        w, h, pixels = decode_gray_png(png)
        self.assertEqual((w, h), (1872, 1404))
        self.assertEqual(pixels[0], 255)
        self.assertIn(0, pixels)

        with tempfile.TemporaryDirectory() as tmp:
            saved = result.save_png(Path(tmp) / "nested" / "out.png")
            self.assertEqual(saved, Path(tmp) / "nested" / "out.png")
            self.assertEqual(saved.read_bytes(), png)

    def test_render_text_invert_flips_background_and_ink(self):
        spec = render.TextSpec(body="Dark Mode", theme=render.RenderTheme(invert=True))
        result = render.render_text(spec, backend="bitmap")
        _, _, pixels = decode_gray_png(result.to_png())
        self.assertEqual(pixels[0], 0)
        self.assertIn(255, pixels)

    def test_render_text_alignment_shifts_horizontal_position(self):
        bounds = {}
        for align in ("left", "center", "right"):
            result = render.render_text(
                render.TextSpec(body="HI", align=align, font_size=64),
                backend="bitmap",
            )
            _, _, pixels = decode_gray_png(result.to_png())
            bounds[align] = ink_x_bounds(pixels, 1872, 1404)
        self.assertLess(bounds["left"][0], bounds["center"][0])
        self.assertLess(bounds["center"][0], bounds["right"][0])

    def test_render_text_handles_non_ascii_cleanly(self):
        spec = render.TextSpec(title="状态更新", body="构建完成 — café 100%")
        result = render.render_text(spec, backend="bitmap")
        self.assertTrue(result.has_non_ascii)
        self.assertEqual(len(result.packed), render.FRAME_BYTES)
        _, _, pixels = decode_gray_png(result.to_png())
        self.assertIn(0, pixels)

    def test_render_card_bitmap_with_badge_items_and_progress(self):
        low = render.render_card(
            render.CardSpec(
                title="Release v2.1",
                badge="RUNNING",
                body="Deploying build artifacts to staging.",
                items=("Build passed", "Tests green"),
                progress=0.0,
                footer="Step 1 of 4",
            ),
            backend="bitmap",
        )
        high = render.render_card(
            render.CardSpec(
                title="Release v2.1",
                badge="RUNNING",
                body="Deploying build artifacts to staging.",
                items=("Build passed", "Tests green"),
                progress=1.0,
                footer="Step 1 of 4",
            ),
            backend="bitmap",
        )
        self.assertEqual(len(low.packed), render.FRAME_BYTES)
        self.assertEqual(len(high.packed), render.FRAME_BYTES)
        self.assertFalse(low.has_non_ascii)
        self.assertNotEqual(low.packed, high.packed)

        _, _, low_px = decode_gray_png(low.to_png())
        _, _, high_px = decode_gray_png(high.to_png())
        self.assertGreater(high_px.count(0), low_px.count(0))

        dark = render.render_card(
            render.CardSpec(title="Night Card", items=("完成",), theme=render.RenderTheme(invert=True)),
            backend="bitmap",
        )
        self.assertTrue(dark.has_non_ascii)
        _, _, dark_px = decode_gray_png(dark.to_png())
        self.assertEqual(dark_px[0], 0)
        self.assertIn(255, dark_px)

    def test_render_dashboard_bitmap_for_one_to_six_sections(self):
        for count in range(1, 7):
            with self.subTest(sections=count):
                sections = tuple(
                    render.DashboardSection(
                        title=f"Metric {i + 1}",
                        value=f"{(i + 1) * 12}%",
                        detail="Last 24h",
                        items=(f"Item A{i}", f"Item B{i}"),
                    )
                    for i in range(count)
                )
                result = render.render_dashboard(
                    render.DashboardSpec(
                        title="Ops Dashboard",
                        subtitle="Cluster overview",
                        sections=sections,
                        footer="Auto-refreshed",
                    ),
                    backend="bitmap",
                )
                self.assertEqual(len(result.packed), render.FRAME_BYTES)
                self.assertFalse(result.has_non_ascii)
                w, h, pixels = decode_gray_png(result.to_png())
                self.assertEqual((w, h), (1872, 1404))
                self.assertEqual(pixels[0], 255)
                self.assertIn(0, pixels)

    def test_render_dashboard_non_ascii_and_invert(self):
        spec = render.DashboardSpec(
            title="Home",
            sections=(render.DashboardSection(title="Weather", value="22°C", detail="晴"),),
            theme=render.RenderTheme(invert=True),
        )
        result = render.render_dashboard(spec, backend="bitmap")
        self.assertTrue(result.has_non_ascii)
        _, _, pixels = decode_gray_png(result.to_png())
        self.assertEqual(pixels[0], 0)
        self.assertIn(255, pixels)


class RenderValidationTests(unittest.TestCase):
    def test_theme_margin_validation(self):
        bad_values: tuple[Any, ...] = (-1, 301, True, False, 72.5, "72")
        for bad in bad_values:
            with self.subTest(margin=bad), self.assertRaises(ValueError):
                render.RenderTheme(margin=bad)

    def test_text_spec_validation(self):
        with self.assertRaises(ValueError):
            render.TextSpec(body="x", align="justify")
        bad_sizes: tuple[Any, ...] = (15, 161, True, 48.5, "48")
        for bad_size in bad_sizes:
            with self.subTest(font_size=bad_size), self.assertRaises(ValueError):
                render.TextSpec(body="x", font_size=bad_size)

    def test_card_spec_validation(self):
        bad_progresses: tuple[Any, ...] = (-0.01, 1.01, float("nan"), float("inf"), True, False, "0.5")
        for bad_progress in bad_progresses:
            with self.subTest(progress=bad_progress), self.assertRaises(ValueError):
                render.CardSpec(title="T", progress=bad_progress)
        bad_items: Any = "not-a-tuple"
        with self.assertRaises(ValueError):
            render.CardSpec(title="T", items=bad_items)

    def test_dashboard_spec_validation(self):
        with self.assertRaises(ValueError):
            render.DashboardSpec(title="D", sections=())
        too_many = tuple(render.DashboardSection(title=f"S{i}") for i in range(7))
        with self.assertRaises(ValueError):
            render.DashboardSpec(title="D", sections=too_many)
        bad_sections: Any = ("not-a-section",)
        with self.assertRaises(ValueError):
            render.DashboardSpec(title="D", sections=bad_sections)

    def test_backend_and_dither_validation(self):
        spec = render.TextSpec(body="hi")
        with self.assertRaises(ValueError):
            render.render_text(spec, backend="svg")
        with self.assertRaises(ValueError):
            render.render_text(spec, dither="unknown")
        with unittest.mock.patch.object(render, "has_pillow", return_value=False):
            with self.assertRaises(ImportError):
                render.render_text(spec, backend="pillow")
            auto = render.render_text(spec, backend="auto")
            self.assertEqual(auto.backend, "bitmap")


@unittest.skipUnless(render.has_pillow(), "Pillow backend tests require Pillow")
class RenderPillowTests(unittest.TestCase):
    def test_pillow_renders_text_card_and_dashboard(self):
        text_res = render.render_text(
            render.TextSpec(title="标题", body="构建完成。All checks passed.", footer="footer"),
            backend="pillow",
        )
        card_res = render.render_card(
            render.CardSpec(
                title="Deploy",
                badge="OK",
                body="Finished cleanly.",
                items=("Unit tests", "Lint"),
                progress=0.75,
                footer="v1.0",
                theme=render.RenderTheme(invert=True),
            ),
            backend="pillow",
        )
        dash_res = render.render_dashboard(
            render.DashboardSpec(
                title="Status",
                sections=(
                    render.DashboardSection(title="CPU", value="18%", detail="4 cores"),
                    render.DashboardSection(title="Tasks", items=("Sync", "Backup")),
                ),
            ),
            backend="pillow",
        )
        for res in (text_res, card_res, dash_res):
            self.assertEqual(res.backend, "pillow")
            self.assertEqual(len(res.packed), render.FRAME_BYTES)
            w, h, pixels = decode_gray_png(res.to_png())
            self.assertEqual((w, h), (1872, 1404))
            self.assertGreater(len(set(pixels)), 1)
        self.assertTrue(text_res.has_non_ascii)
        _, _, dark_px = decode_gray_png(card_res.to_png())
        self.assertEqual(dark_px[0], 0)


if __name__ == "__main__":
    unittest.main()
