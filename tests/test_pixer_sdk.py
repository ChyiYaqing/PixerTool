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
        self.blank = frame(Picture())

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

    def test_a_flash_redraws_the_panel_once_full_after_has_passed(self):
        clock = pixer.Pixer("10.0.0.9", firmware="partial", full_after=60)
        with unittest.mock.patch.object(pixer.time, "time", return_value=1000.0):
            first = clock.show(Picture().box(1500, 100, 1700, 160))
            tick = clock.show(Picture().box(1500, 100, 1600, 160))
        with unittest.mock.patch.object(pixer.time, "time", return_value=1059.0):
            early = clock.show(Picture().box(1500, 100, 1650, 160))
        with unittest.mock.patch.object(pixer.time, "time", return_value=1060.0):
            same = clock.show(Picture().box(1500, 100, 1650, 160))  # due, but nothing changed
            due = clock.show(Picture().box(1500, 100, 1700, 160))
            after = clock.show(Picture().box(1500, 100, 1600, 160))
        kinds = [u.kind for u in (first, tick, early, same, due, after)]
        self.assertEqual(kinds, ["full", "region", "region", "none", "full", "region"])
        self.assertEqual(due.waveform, pixer.REPLACE)

    def test_a_clock_that_went_back_counts_as_due(self):
        clock = pixer.Pixer("10.0.0.9", firmware="partial", full_after=60)
        with unittest.mock.patch.object(pixer.time, "time", return_value=1000.0):
            clock.show(Picture())
        with unittest.mock.patch.object(pixer.time, "time", return_value=900.0):
            self.assertEqual(clock.show(Picture().box(0, 0, 32, 32)).kind, "full")
            self.assertEqual(clock.show(Picture().box(0, 0, 64, 32)).kind, "region")

    def test_the_time_of_the_flash_keeps_its_fraction(self):
        clock = pixer.Pixer("10.0.0.9", firmware="partial", full_after=0.2)
        with unittest.mock.patch.object(pixer.time, "time", return_value=1000.4):
            clock.show(Picture())
        with unittest.mock.patch.object(pixer.time, "time", return_value=1000.55):  # 1000 would make it due
            self.assertEqual(clock.show(Picture().box(0, 0, 32, 32)).kind, "region")

    def test_a_clean_redraw_restarts_the_count(self):
        counter = pixer.Pixer("10.0.0.9", firmware="partial", full_after=None, full_every=2)
        counter.show(Picture())
        counter.show(Picture().box(0, 0, 32, 32))
        self.assertEqual(counter.show(Picture().box(0, 0, 32, 32), clean=True).waveform, pixer.CLEAN)
        self.assertEqual(pixer.shown_frame("10.0.0.9:6000").fast, 0)

    def test_a_flash_redraws_the_panel_after_full_every_flash_free_updates(self):
        counter = pixer.Pixer("10.0.0.9", firmware="partial", full_after=None, full_every=2)
        updates = [counter.show(Picture().box(1500, 100, 1500 + 32 * n, 160)) for n in range(1, 6)]
        self.assertEqual([u.kind for u in updates], ["full", "region", "region", "full", "region"])

    def test_on_waveform_firmware_the_flash_free_whole_frame_counts_too(self):
        counter = pixer.Pixer("10.0.0.9", firmware="waveform", full_after=None, full_every=1)
        updates = [counter.show(Picture().box(1500, 100, 1500 + 32 * n, 160)) for n in range(1, 4)]
        self.assertEqual([u.waveform for u in updates], [pixer.REPLACE, pixer.FAST, pixer.REPLACE])

    def test_after_another_upload_the_next_flash_free_update_flashes_unless_turned_off(self):
        picture = Picture().box(1500, 100, 1700, 160)
        pixer_upload.remember_shown(frame(picture), WIDTH, HEIGHT, "10.0.0.9:6000")  # as the command line leaves it
        shown = pixer.shown_frame("10.0.0.9:6000")
        self.assertEqual((shown.picture, shown.full_at, shown.fast), (frame(picture), None, 0))  # known, not counted
        self.assertEqual(self.frame.show(Picture().box(1500, 100, 1600, 160))[:3], ("full", None, pixer.REPLACE))
        pixer_upload.remember_shown(frame(picture), WIDTH, HEIGHT, "10.0.0.9:6000")
        never = pixer.Pixer("10.0.0.9", firmware="partial", full_after=None)
        self.assertEqual(never.show(Picture().box(1500, 100, 1600, 160)).kind, "region")
        self.assertEqual(never.show(Picture().box(1500, 100, 1650, 160)).kind, "region")

    def test_bad_counts_in_the_copy_keep_the_picture_but_count_as_unknown(self):
        for full_at, fast in (("nan", "1"), ("inf", "1"), ("1000", "-1"), ("soon", "1")):
            with self.subTest(full_at=full_at, fast=fast):
                pixer_upload.remember_shown(self.blank, WIDTH, HEIGHT, "10.0.0.9:6000", {"full-at": full_at, "fast": fast})
                shown = pixer.shown_frame("10.0.0.9:6000")
                self.assertEqual((shown.picture, shown.full_at, shown.fast), (self.blank, None, 0))

    def test_the_count_survives_a_new_pixer(self):
        pixer.Pixer("10.0.0.9", firmware="partial").show(Picture())
        pixer.Pixer("10.0.0.9", firmware="partial").show(Picture().box(0, 0, 32, 32))
        shown = pixer.shown_frame("10.0.0.9:6000")
        self.assertEqual(shown.fast, 1)
        self.assertIsNotNone(shown.full_at)

    def test_refresh_limits_must_be_positive(self):
        for kwargs in ({"full_after": 0}, {"full_after": float("nan")}, {"full_every": 0}, {"full_every": 1.5}):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                pixer.Pixer("10.0.0.9", firmware="partial", **kwargs)

    def test_firmware_must_be_named(self):
        with self.assertRaises(ValueError):
            pixer.Pixer("10.0.0.9", firmware="patched")


if __name__ == "__main__":
    unittest.main()
