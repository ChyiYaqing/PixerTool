import io
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
import pixer  # noqa: E402
import pixer_upload  # noqa: E402

WIDTH, HEIGHT = pixer_upload.LANDSCAPE_SIZE


class Picture:
    """Stands in for a PIL image: size, convert() and tobytes()."""

    def __init__(self, width=WIDTH, height=HEIGHT, gray=255):
        self.size = (width, height)
        self.gray = bytearray([gray]) * (width * height)

    def box(self, left, top, right, bottom, gray=0):
        for y in range(top, bottom):
            self.gray[y * self.size[0] + left : y * self.size[0] + right] = bytes([gray]) * (right - left)
        return self

    def convert(self, mode):
        assert mode == "RGB"
        return self

    def tobytes(self):
        rgb = bytearray(len(self.gray) * 3)
        rgb[0::3] = rgb[1::3] = rgb[2::3] = self.gray
        return bytes(rgb)


def frame(picture):
    levels = pixer_upload.quantize(picture.tobytes(), *picture.size, "none")
    return pixer_upload.pack_4bit(levels, *picture.size)


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blank = frame(Picture())
        cls.clock = frame(Picture().box(1500, 100, 1700, 160))

    def test_nothing_changed_sends_nothing(self):
        update = pixer.plan(self.blank, self.blank, "partial")
        self.assertEqual(update.kind, "none")
        self.assertEqual(update.sent, 0)

    def test_partial_firmware_sends_just_the_change(self):
        update = pixer.plan(self.blank, self.clock, "partial")
        self.assertEqual((update.kind, update.waveform), ("region", "3"))
        region = update.region
        self.assertLessEqual(region.x, 1500)
        self.assertLessEqual(region.y, 100)
        self.assertGreaterEqual(region.x + region.width, 1700)
        self.assertGreaterEqual(region.y + region.height, 160)
        self.assertEqual(update.sent, region.width * region.height // 2)

    def test_other_firmware_sends_the_whole_frame(self):
        for firmware, waveform in (("waveform", "3"), ("stock", "d")):  # a local change
            with self.subTest(firmware=firmware):
                update = pixer.plan(self.blank, self.clock, firmware)
                self.assertEqual((update.kind, update.region, update.waveform), ("full", None, waveform))
                self.assertEqual(update.sent, len(self.clock))

    def test_a_new_picture_redraws_with_one_flash_and_a_clean_with_the_stock_one(self):
        for firmware in ("partial", "waveform"):
            self.assertEqual(pixer.plan(None, self.clock, firmware)[:3], ("full", None, "2"))
        self.assertEqual(pixer.plan(None, self.clock, "stock")[:3], ("full", None, "d"))
        self.assertEqual(pixer.plan(self.blank, self.blank, "partial", clean=True)[:3], ("full", None, "d"))

    def test_a_change_over_half_the_panel_is_a_new_picture(self):
        wide = frame(Picture().box(0, 0, WIDTH, HEIGHT * 3 // 4))
        self.assertEqual(pixer.plan(self.blank, wide, "partial")[:3], ("full", None, "2"))

    def test_a_change_too_tall_for_a_region_sends_the_whole_frame(self):
        tall = frame(Picture().box(0, 0, 16, HEIGHT))
        self.assertEqual(pixer.plan(self.blank, tall, "partial")[:3], ("full", None, "2"))

    def test_the_changed_box_is_exact_to_the_pixel_pair(self):
        changed = frame(Picture().box(31, 7, 33, 9))
        self.assertEqual(pixer.changed_box(self.blank, changed), pixer.Region(30, 7, 4, 2))


class ShowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patches = (
            unittest.mock.patch.object(pixer_upload, "SHOWN_PATH", Path(folder.name) / "shown.png"),
            unittest.mock.patch.object(pixer_upload, "LOCK_DIR", Path(folder.name)),
            unittest.mock.patch.object(pixer_upload, "upload_payload", return_value=b"#end1#"),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.upload = pixer_upload.upload_payload
        self.frame = pixer.Pixer("10.0.0.9", firmware="partial")

    def test_a_clock_tick_sends_only_the_clock_once_the_panel_is_known(self):
        first = self.frame.show(Picture().box(1500, 100, 1700, 160))
        second = self.frame.show(Picture().box(1500, 100, 1600, 160))
        third = self.frame.show(Picture().box(1500, 100, 1600, 160))

        self.assertEqual([first.kind, second.kind, third.kind], ["full", "region", "none"])
        self.assertEqual(self.upload.call_count, 2)
        data, *_ = self.upload.call_args.args
        self.assertEqual(len(data), second.sent)
        self.assertEqual(self.upload.call_args.kwargs["region"], second.region)

    def test_another_uploader_changing_the_panel_is_noticed(self):
        self.frame.show(Picture())
        pixer_upload.SHOWN_PATH.unlink()  # as an upload with --region leaves it
        self.assertEqual(self.frame.show(Picture().box(0, 0, 32, 32)).kind, "full")

    def test_another_frame_s_picture_is_not_this_one_s(self):
        self.frame.show(Picture())
        other = pixer.Pixer("10.0.0.10", firmware="partial")
        self.assertEqual(other.show(Picture()).kind, "full")

    def test_a_picture_must_be_drawn_at_the_panel_size(self):
        with self.assertRaises(ValueError):
            self.frame.show(Picture(800, 600))
        self.upload.assert_not_called()

    def test_firmware_must_be_named(self):
        with self.assertRaises(ValueError):
            pixer.Pixer("10.0.0.9", firmware="patched")


if __name__ == "__main__":
    unittest.main()
