import struct
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pixer_upload  # noqa: E402
from pixer import CLEAN, FAST, LowBattery, PixerError  # noqa: E402
from pixer.hal import (  # noqa: E402
    DisplayRenderer,
    FRAME_BYTES,
    PANEL_HEIGHT,
    PANEL_WIDTH,
    PixerRenderer,
    ROW_STRIDE,
    Rect,
    RendererStateError,
    SimRenderer,
    frame_to_png,
)


def read_gray_png(path: Path) -> tuple[int, int, bytes]:
    data = path.read_bytes()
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


def solid_frame(level: int) -> bytes:
    byte = (level & 0x0F) | ((level & 0x0F) << 4)
    return bytes([byte]) * FRAME_BYTES


class SimRendererTests(unittest.TestCase):
    def test_lifecycle_guards_and_context_manager(self):
        with tempfile.TemporaryDirectory() as tmp:
            renderer = SimRenderer(tmp)
            self.assertIsInstance(renderer, DisplayRenderer)
            self.assertEqual((renderer.Width(), renderer.Height()), (PANEL_WIDTH, PANEL_HEIGHT))

            buf = solid_frame(15)
            with self.assertRaises(RendererStateError):
                renderer.FlushFull(buf)
            with self.assertRaises(RendererStateError):
                renderer.FlushPartial(buf, Rect(0, 0, 64, 128))

            with renderer:
                result = renderer.FlushFull(buf)
                self.assertEqual(result.mode, "full")
                self.assertEqual(result.output_path, Path(tmp) / "frame_001_full.png")

            renderer.Close()  # idempotent
            with self.assertRaises(RendererStateError):
                renderer.FlushFull(buf)

    def test_buffer_and_rect_validation(self):
        with tempfile.TemporaryDirectory() as tmp, SimRenderer(tmp) as renderer:
            with self.assertRaises(TypeError):
                renderer.FlushFull("not bytes")  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                renderer.FlushFull(b"\xff" * 100)

            buf = solid_frame(15)
            for bad_rect in (
                (-1, 0, 16, 16),
                (0, -1, 16, 16),
                (0, 0, 0, 16),
                (0, 0, 16, 0),
                (PANEL_WIDTH - 8, 0, 16, 16),
                (0, PANEL_HEIGHT - 8, 16, 16),
                (True, 0, 16, 16),
                (0, 0, 16),
            ):
                with self.subTest(bad_rect=bad_rect), self.assertRaises(ValueError):
                    renderer.FlushPartial(buf, bad_rect)  # type: ignore[arg-type]

    def test_lsb_nibble_order_and_row_stride_decoding(self):
        with tempfile.TemporaryDirectory() as tmp, SimRenderer(tmp) as renderer:
            buf = bytearray(solid_frame(8))
            # Byte 0 covers (x=0, y=0) in low nibble (0x0 = black) and (x=1, y=0) in high nibble (0xF = white).
            buf[0] = 0xF0
            # Byte ROW_STRIDE covers (x=0, y=1) in low nibble (0x3 -> 51) and (x=1, y=1) in high nibble (0xC -> 204).
            buf[ROW_STRIDE] = 0xC3

            res = renderer.FlushFull(buf)
            assert res.output_path is not None
            width, height, pixels = read_gray_png(res.output_path)
            self.assertEqual((width, height), (PANEL_WIDTH, PANEL_HEIGHT))
            self.assertEqual(pixels[0], 0)
            self.assertEqual(pixels[1], 255)
            self.assertEqual(pixels[PANEL_WIDTH], 3 * 17)
            self.assertEqual(pixels[PANEL_WIDTH + 1], 12 * 17)
            self.assertEqual(pixels[2], 8 * 17)

    def test_partial_refresh_updates_only_aligned_region_and_preserves_rest(self):
        with tempfile.TemporaryDirectory() as tmp, SimRenderer(tmp) as renderer:
            white = solid_frame(15)
            r1 = renderer.FlushFull(white)
            self.assertEqual(r1.output_path.name, "frame_001_full.png")

            # Pass a completely black buffer, but request partial refresh only for a small rectangle.
            black = solid_frame(0)
            req = Rect(100, 200, 100, 200)
            expected_area = pixer_upload.panel_region(req, PANEL_WIDTH, PANEL_HEIGHT)
            r2 = renderer.FlushPartial(black, req)

            self.assertEqual(r2.mode, "partial")
            self.assertFalse(r2.degraded)
            self.assertEqual(r2.region, expected_area)
            self.assertEqual(r2.sent, expected_area.width * expected_area.height // 2)
            self.assertEqual(r2.output_path.name, "frame_002_partial.png")

            _, _, pixels = read_gray_png(r2.output_path)
            # Inside aligned region must be black (0).
            self.assertEqual(pixels[expected_area.y * PANEL_WIDTH + expected_area.x], 0)
            # Strictly outside aligned region must remain white (255) from frame 1.
            self.assertEqual(pixels[0], 255)
            self.assertEqual(pixels[(expected_area.y - 1) * PANEL_WIDTH + expected_area.x], 255)
            self.assertEqual(pixels[expected_area.y * PANEL_WIDTH + (expected_area.x - 1)], 255)

    def test_partial_degrades_cleanly_on_stock_firmware_or_oversized_height(self):
        with tempfile.TemporaryDirectory() as tmp:
            with SimRenderer(tmp, firmware="stock") as stock_sim:
                res = stock_sim.FlushPartial(solid_frame(0), Rect(0, 0, 128, 128))
                self.assertEqual(res.mode, "full")
                self.assertTrue(res.degraded)
                self.assertIn("stock", res.reason or "")
                self.assertEqual(res.output_path.name, "frame_001_full.png")

            # A 16-pixel-wide strip taller than 1280px cannot be rounded up to 1024-byte blocks within 1404px.
            with SimRenderer(tmp, firmware="partial") as partial_sim:
                res = partial_sim.FlushPartial(solid_frame(0), Rect(0, 0, 16, 1300))
                self.assertEqual(res.mode, "full")
                self.assertTrue(res.degraded)
                self.assertIsNotNone(res.reason)
                self.assertEqual(res.output_path.name, "frame_001_full.png")


class PixerRendererTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(setattr, pixer_upload, "LOCK_DIR", pixer_upload.LOCK_DIR)
        self.addCleanup(setattr, pixer_upload, "SHOWN_PATH", pixer_upload.SHOWN_PATH)
        pixer_upload.LOCK_DIR = Path(folder.name)
        pixer_upload.SHOWN_PATH = Path(folder.name) / "shown.png"

    def test_init_does_not_probe_network_by_default(self):
        with unittest.mock.patch.object(pixer_upload, "is_pixer") as ping:
            renderer = PixerRenderer("10.1.7.102", firmware="partial")
            renderer.Init()
            renderer.Close()
        ping.assert_not_called()

    def test_init_with_probe_checks_reachability(self):
        with unittest.mock.patch.object(pixer_upload, "is_pixer", return_value=False) as ping:
            renderer = PixerRenderer("10.1.7.102", firmware="partial", probe=True)
            with self.assertRaises(PixerError):
                renderer.Init()
        ping.assert_called_once_with("10.1.7.102", 6000)

    def test_flush_full_and_partial_dispatch_exact_wire_payloads(self):
        buf = solid_frame(5)
        with unittest.mock.patch.object(pixer_upload, "upload_payload", return_value=b"#end1#") as upload:
            with PixerRenderer("10.1.7.102", firmware="partial") as renderer:
                r_full = renderer.FlushFull(buf)
                self.assertEqual((r_full.mode, r_full.degraded, r_full.sent), ("full", False, FRAME_BYTES))
                self.assertEqual(upload.call_args.kwargs["waveform"], CLEAN)
                self.assertIsNone(upload.call_args.kwargs["region"])

                req = Rect(64, 128, 128, 256)
                area = pixer_upload.panel_region(req, PANEL_WIDTH, PANEL_HEIGHT)
                r_part = renderer.FlushPartial(buf, req)
                self.assertEqual((r_part.mode, r_part.degraded, r_part.region), ("partial", False, area))
                self.assertEqual(upload.call_args.kwargs["waveform"], FAST)
                self.assertEqual(upload.call_args.kwargs["region"], area)
                self.assertEqual(len(upload.call_args.args[0]), area.width * area.height // 2)

    def test_a_partial_flush_on_a_restarted_frame_sends_the_whole_buffer(self):
        buf = solid_frame(5)
        with unittest.mock.patch.object(pixer_upload, "upload_payload", side_effect=[pixer_upload.RESTARTED_ACK, b"#end1#"]) as upload:
            with PixerRenderer("10.1.7.102", firmware="partial") as renderer:
                res = renderer.FlushPartial(buf, Rect(64, 128, 128, 256))
        self.assertEqual((res.mode, res.degraded, res.sent), ("full", True, FRAME_BYTES))
        self.assertIn("restarted", res.reason)
        self.assertEqual((upload.call_args.args[0], upload.call_args.kwargs["region"]), (buf, None))
        self.assertTrue(pixer_upload.SHOWN_PATH.exists())

    def test_a_partial_flush_after_another_computer_s_upload_sends_the_whole_buffer(self):
        buf, rect = solid_frame(5), Rect(64, 128, 128, 256)
        replies = [b"#endA\x07", b"#endA\x09", b"#endA\x0d", b"#endB\x07", b"#endB\x09"]
        with unittest.mock.patch.object(pixer_upload, "upload_payload", side_effect=replies):
            with PixerRenderer("10.1.7.102", firmware="partial") as renderer:
                renderer.FlushFull(buf)
                modes = [renderer.FlushPartial(buf, rect).mode for _ in range(3)]
        self.assertEqual(modes, ["partial", "full", "partial"])

    def test_stock_and_waveform_firmware_degrade_partial_to_full(self):
        buf = solid_frame(10)
        for fw, expected_wf in (("stock", CLEAN), ("waveform", FAST)):
            with self.subTest(firmware=fw), \
                    unittest.mock.patch.object(pixer_upload, "upload_payload", return_value=b"#end1#") as upload:
                with PixerRenderer("10.1.7.102", firmware=fw) as renderer:
                    res = renderer.FlushPartial(buf, Rect(0, 0, 128, 128))
                self.assertEqual((res.mode, res.degraded, res.sent), ("full", True, FRAME_BYTES))
                self.assertEqual(upload.call_args.kwargs["waveform"], expected_wf)
                self.assertIsNone(upload.call_args.kwargs["region"])

    def test_low_battery_blocks_flush_without_sending(self):
        buf = solid_frame(15)
        with unittest.mock.patch.object(pixer_upload, "read_battery", return_value=10), \
                unittest.mock.patch.object(pixer_upload, "upload_payload") as upload:
            with PixerRenderer("10.1.7.102", firmware="partial", min_battery=20) as renderer:
                with self.assertRaises(LowBattery):
                    renderer.FlushFull(buf)
        upload.assert_not_called()

    def test_hardware_diagnostics_ping_battery_and_status(self):
        status_payload = {
            "Battery": "84%",
            "BLE firmware": "1.2",
            "Display firmware": "IT8951",
            "MCU firmware": "2.1",
        }
        renderer = PixerRenderer("10.1.7.102", firmware="partial", min_battery=20)
        with unittest.mock.patch.object(pixer_upload, "is_pixer", return_value=True) as ping_fn, \
                unittest.mock.patch.object(pixer_upload, "read_status", return_value=status_payload) as status_fn, \
                unittest.mock.patch.object(pixer_upload, "read_battery", return_value=77) as bat_fn:
            self.assertTrue(renderer.ping())
            self.assertEqual(renderer.status(), status_payload)
            self.assertIsNotNone(renderer._battery)
            self.assertEqual(renderer._battery[1], 84)
            self.assertEqual(renderer.battery(), 77)
            self.assertEqual(renderer._battery[1], 77)
        ping_fn.assert_called_once_with("10.1.7.102", pixer_upload.DEFAULT_PORT)
        status_fn.assert_called_once_with("10.1.7.102", pixer_upload.DEFAULT_PORT)
        bat_fn.assert_called_once_with("10.1.7.102", pixer_upload.DEFAULT_PORT)

    def test_frame_to_png_encodes_valid_grayscale_png_and_validates_size(self):
        png = frame_to_png(solid_frame(7), frame="preview")
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        w, h, bd, ct = struct.unpack(">IIBB", png[16:26])
        self.assertEqual((w, h, bd, ct), (PANEL_WIDTH, PANEL_HEIGHT, 8, 0))
        with self.assertRaises(ValueError):
            frame_to_png(b"\x00" * 10)


class DemoClosedLoopTests(unittest.TestCase):
    def test_hal_sim_demo_generates_verifiable_full_and_partial_pngs(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, str(ROOT / "examples" / "hal_sim_demo.py"), "--output", tmp],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn("frame_001_full.png", proc.stdout)
            self.assertIn("frame_002_partial.png", proc.stdout)
            f1 = Path(tmp) / "frame_001_full.png"
            f2 = Path(tmp) / "frame_002_partial.png"
            self.assertTrue(f1.is_file() and f2.is_file())
            w1, h1, p1 = read_gray_png(f1)
            w2, h2, p2 = read_gray_png(f2)
            self.assertEqual((w1, h1, w2, h2), (PANEL_WIDTH, PANEL_HEIGHT, PANEL_WIDTH, PANEL_HEIGHT))
            # Decoy region at (200, 950) is outside partial_rect and must remain identical to frame 1.
            decoy_idx = 950 * PANEL_WIDTH + 200
            self.assertEqual(p1[decoy_idx], p2[decoy_idx])
            # Inside partial_rect (600, 800) must differ between frame 1 and frame 2.
            inside_idx = 800 * PANEL_WIDTH + 600
            self.assertNotEqual(p1[inside_idx], p2[inside_idx])


if __name__ == "__main__":
    unittest.main()
