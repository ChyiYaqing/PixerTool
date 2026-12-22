import hashlib
import io
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
import pixer  # noqa: E402
import pixer_firmware  # noqa: E402
import pixer_upload  # noqa: E402
from pixer._regions import MAX_REGIONS, split_regions  # noqa: E402

WIDTH, HEIGHT = pixer_upload.LANDSCAPE_SIZE
# The app's firmware is proprietary and stays out of the repository.
STOCK_PATH = ROOT / "reverse" / "apktool" / "res" / "raw" / "pixer.bin"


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


class GrayPicture(Picture):
    """The same picture as a grayscale PIL image: mode "L", one byte a pixel."""

    mode = "L"

    def convert(self, mode):
        raise AssertionError("a gray picture needs no conversion")

    def tobytes(self):
        return bytes(self.gray)


def frame(picture):
    levels = pixer_upload.quantize(picture.tobytes(), *picture.size, "none")
    return pixer_upload.pack_4bit(levels, *picture.size)


class Wire:
    """Stands in for one connection to the frame: keeps what is sent and acknowledges."""

    def __init__(self):
        self.sent = bytearray()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def sendall(self, data):
        self.sent += data

    def settimeout(self, timeout):
        pass

    def recv(self, size):
        return b"#end1#"[:size]

    def upload(self):
        """The name, pixels and waveform of the upload sent."""
        assert self.sent[:10] == b"#file#0008", self.sent[:26]
        length = int(self.sent[10:18])
        move = bytes(self.sent[26 + length :])
        assert move[:6] == b"#MOVE#" and len(move) == 7, move
        return bytes(self.sent[18:26]), bytes(self.sent[26 : 26 + length]), move[6:].decode("ascii")


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blank = frame(Picture())
        cls.clock = frame(Picture().box(1500, 100, 1700, 160))

    def test_nothing_changed_sends_nothing(self):
        update = pixer.plan(self.blank, self.blank, "partial")
        self.assertEqual(update.kind, "none")
        self.assertEqual(update.sent, 0)

    def test_split_regions_rejects_incomplete_frames_and_limits_transfers(self):
        for old, new in [(self.blank[:-1], self.clock), (self.blank, self.clock[:-1])]:
            with self.assertRaises(ValueError):
                split_regions(old, new, pixer.FRAME_BYTES)
        pixels = bytearray(self.blank)
        for row in range(MAX_REGIONS + 1):
            pixels[row * 60 * (WIDTH // 2)] = 0
        self.assertEqual(split_regions(self.blank, bytes(pixels), pixer.FRAME_BYTES), ())
        nearby = frame(Picture().box(0, 0, 16, 10).box(0, 12, 16, 22))
        single = pixer.plan(self.blank, nearby, "partial")
        self.assertEqual(split_regions(self.blank, nearby, single.sent), ())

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

    def test_plan_for_shown_enforces_refresh_limits(self):
        fresh = pixer.Shown(self.blank, full_at=1000.0, fast=0)
        self.assertEqual(
            pixer._plan_for_shown(fresh, self.clock, "partial", full_after=60.0, now=1059.0)[:3],
            ("region", pixer.plan(self.blank, self.clock, "partial").region, pixer.FAST),
        )
        self.assertEqual(
            pixer._plan_for_shown(fresh, self.clock, "partial", full_after=60.0, now=1060.0)[:3],
            ("full", None, pixer.REPLACE),
        )
        unknown_flash = pixer.Shown(self.blank, full_at=None, fast=0)
        self.assertEqual(
            pixer._plan_for_shown(unknown_flash, self.clock, "partial", full_after=60.0, now=1000.0)[:3],
            ("full", None, pixer.REPLACE),
        )
        self.assertEqual(
            pixer._plan_for_shown(unknown_flash, self.clock, "partial", full_after=None, full_every=None, now=1000.0).kind,
            "region",
        )
        counted = pixer.Shown(self.blank, full_at=1000.0, fast=2)
        self.assertEqual(
            pixer._plan_for_shown(counted, self.clock, "waveform", full_after=None, full_every=2, now=1000.0)[:3],
            ("full", None, pixer.REPLACE),
        )

    def test_bayer_keeps_full_frame_changes_inside_the_edited_rectangle(self):
        box = pixer.Region(30, 7, 38, 23)
        before = GrayPicture(gray=128)
        after = GrayPicture(gray=128).box(box.x, box.y, box.x + box.width, box.y + box.height, 65)
        for method in ("bayer", "app", "floyd-steinberg", "atkinson"):
            with self.subTest(method=method):
                old_levels = pixer_upload.quantize_gray(before.tobytes(), WIDTH, HEIGHT, method)
                new_levels = pixer_upload.quantize_gray(after.tobytes(), WIDTH, HEIGHT, method)
                old = pixer_upload.pack_4bit(old_levels, WIDTH, HEIGHT)
                new = pixer_upload.pack_4bit(new_levels, WIDTH, HEIGHT)
                if method == "bayer":
                    self.assertEqual(pixer.changed_box(old, new), box)
                    for stride, old_data, new_data in ((WIDTH, old_levels, new_levels),
                                                       (WIDTH // 2, old, new)):
                        shift = WIDTH // stride
                        self.assertEqual(new_data[:box.y * stride], old_data[:box.y * stride])
                        self.assertEqual(new_data[(box.y + box.height) * stride:],
                                         old_data[(box.y + box.height) * stride:])
                        for y in range(box.y, box.y + box.height):
                            row = y * stride
                            start = row + box.x // shift
                            end = start + box.width // shift
                            self.assertEqual(new_data[row:start], old_data[row:start])
                            self.assertEqual(new_data[end:row + stride], old_data[end:row + stride])
                else:
                    changed = pixer.changed_box(old, new)
                    self.assertGreater(changed.y + changed.height, box.y + box.height)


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

    def test_a_frame_that_restarted_gets_the_whole_picture_at_once(self):
        self.frame.show(Picture())

        def restarted(*args, **kwargs):  # as upload_payload does, forget the copy before sending
            pixer_upload.forget_shown()
            return pixer_upload.RESTARTED_ACK  # the region reached an empty controller

        self.upload.side_effect = restarted
        redraw = self.frame.show(Picture().box(0, 0, 32, 32))
        self.assertEqual((redraw.kind, redraw.waveform), ("full", pixer.REPLACE))
        last = self.upload.call_args
        self.assertEqual((last.args[0], last.kwargs.get("region"), last.kwargs["waveform"]),
                         (frame(Picture().box(0, 0, 32, 32)), None, pixer.REPLACE))
        self.upload.side_effect = None
        self.assertEqual(self.frame.show(Picture().box(0, 0, 32, 32)).kind, "none")

    def test_an_upload_from_another_computer_gets_the_whole_picture_again(self):
        mark = [b"0#"]

        def marked(data, *args, region=None, **kwargs):  # as PXV firmware answers
            if region is None:
                mark[0] = pixer_upload.new_mark()
            mark[0] = bytes((mark[0][0], (mark[0][1] + 2) % 256))
            return b"#end" + mark[0]

        self.upload.side_effect = marked
        kinds = [self.frame.show(Picture().box(0, 0, side, side)).kind for side in (32, 64, 96)]
        self.assertEqual(kinds, ["full", "region", "region"])
        marked(b"", region=(0, 0, 32, 32))  # the other computer
        self.assertEqual(self.frame.show(Picture().box(0, 0, 128, 128)), pixer.Update("full", None, pixer.REPLACE, pixer.FRAME_BYTES))
        self.assertIsNone(self.upload.call_args.kwargs.get("region"))
        self.assertEqual(self.frame.show(Picture().box(0, 0, 160, 160)).kind, "region")

    def test_a_damaged_mark_in_the_kept_picture_sends_the_whole_picture(self):
        for mark in ("", "23", "zz"):
            with self.subTest(mark=mark):
                pixer_upload.remember_shown(self.blank, WIDTH, HEIGHT, "10.0.0.9:6000", {"mark": mark})
                self.assertEqual(self.frame.show(Picture().box(0, 0, 32, 32)).kind, "full")

    def test_send_keeps_to_its_rectangle_on_a_restarted_frame(self):
        self.frame.show(Picture())
        self.upload.return_value = pixer_upload.RESTARTED_ACK
        sent = self.frame.send(Picture().box(0, 0, 32, 32), waveform="1", region=(0, 0, 32, 32))
        self.assertEqual((sent.kind, sent.waveform), ("region", "1"))
        self.assertEqual(self.upload.call_count, 2)

    def test_bayer_sends_a_region_on_a_mid_gray_background(self):
        frame = pixer.Pixer("10.0.0.9", firmware="partial", dither="bayer")
        first = frame.show(GrayPicture(gray=128))
        second = frame.show(GrayPicture(gray=128).box(64, 64, 192, 160))
        self.assertEqual((first.kind, second.kind), ("full", "region"))
        self.assertEqual(pixer_upload.unpack_4bit(self.upload.call_args_list[0].args[0], WIDTH, HEIGHT),
                         pixer_upload.quantize_gray(bytes([128]) * (WIDTH * HEIGHT), WIDTH, HEIGHT, "bayer"))
        self.assertEqual(second.region, pixer.Region(64, 64, 128, 96))

    def test_another_uploader_changing_the_panel_is_noticed(self):
        self.frame.show(Picture())
        pixer_upload.SHOWN_PATH.unlink()  # as an upload with --region leaves it
        self.assertEqual(self.frame.show(Picture().box(0, 0, 32, 32)).kind, "full")

    def test_another_frame_s_picture_is_not_this_one_s(self):
        self.frame.show(Picture())
        other = pixer.Pixer("10.0.0.10", firmware="partial")
        self.assertEqual(other.show(Picture()).kind, "full")

    def test_a_gray_picture_sends_what_the_same_picture_in_color_sends(self):
        for gray in (0, 17, 100, 254, 255):
            with self.subTest(gray=gray):
                pixer.Pixer(f"10.0.1.{gray}", firmware="partial").show(Picture(gray=gray).box(31, 7, 333, 99, 128))
                color = self.upload.call_args.args[0]
                pixer.Pixer(f"10.0.2.{gray}", firmware="partial").show(GrayPicture(gray=gray).box(31, 7, 333, 99, 128))
                self.assertEqual(self.upload.call_args.args[0], color)

    def test_a_gray_portrait_with_the_app_s_dither_sends_what_the_color_one_sends(self):
        size = dict(width=HEIGHT, height=WIDTH)  # 9 truncates to 8 for "app" but stays 9 when rounded
        pixer.Pixer("10.0.3.1", firmware="partial", dither="app").show(Picture(gray=9, **size))
        color = self.upload.call_args.args[0]
        pixer.Pixer("10.0.3.2", firmware="partial", dither="app").show(GrayPicture(gray=9, **size))
        self.assertEqual(self.upload.call_args.args[0], color)

    def test_a_gray_picture_with_padded_rows_is_converted_as_before(self):
        picture = Picture().box(31, 7, 333, 99, 128)
        padded = unittest.mock.Mock(size=picture.size, mode="L", convert=picture.convert)
        padded.tobytes.return_value = b"".join(bytes(picture.gray[row:row + WIDTH]) + bytes(4) for row in range(0, WIDTH * HEIGHT, WIDTH))
        self.frame.show(padded)
        self.assertEqual(self.upload.call_args.args[0], frame(picture))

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

    def test_show_flash_false_never_flashes_and_keeps_shown_picture(self):
        first = self.frame.show(Picture(), flash=False)
        self.assertEqual((first.kind, first.region, first.waveform), ("full", None, pixer.FAST))
        self.assertEqual(pixer.shown_frame("10.0.0.9:6000").picture, frame(Picture()))

        small = Picture().box(1500, 100, 1600, 160)
        second = self.frame.show(small, flash=False)
        self.assertEqual((second.kind, second.waveform), ("region", pixer.FAST))
        self.assertEqual(pixer.shown_frame("10.0.0.9:6000").picture, frame(small))

        # Change spanning >50% of the screen stays on FAST and skips full_after expiry
        wide = Picture().box(100, 40, 1800, 100).box(100, 1000, 1800, 1100)
        with unittest.mock.patch.object(pixer.time, "time", return_value=pixer.time.time() + 7200):
            third = self.frame.show(wide, flash=False)
        self.assertEqual((third.kind, third.waveform), ("region", pixer.FAST))
        self.assertEqual(pixer.shown_frame("10.0.0.9:6000").picture, frame(wide))

        # External upload between ticks is detected under frame_lock and recovered without flashing
        external = Picture(0)
        pixer_upload.remember_shown(frame(external), WIDTH, HEIGHT, "10.0.0.9:6000")
        recovered = self.frame.show(wide, flash=False)
        self.assertEqual((recovered.kind, recovered.region, recovered.waveform), ("full", None, pixer.FAST))
        self.assertEqual(pixer.shown_frame("10.0.0.9:6000").picture, frame(wide))

        with self.assertRaises(ValueError):
            self.frame.show(Picture(), clean=True, flash=False)
        with self.assertRaises(ValueError):
            pixer.Pixer("10.0.0.9", firmware="stock").show(Picture(), flash=False)
        with self.assertRaises(ValueError):
            pixer.plan(None, self.blank, "partial", clean=True, flash=False)
        with self.assertRaises(ValueError):
            pixer.plan(None, self.blank, "stock", flash=False)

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

    def test_below_min_battery_nothing_is_sent(self):
        self.frame.show(Picture())
        before = pixer.shown_frame("10.0.0.9:6000")
        gated = pixer.Pixer("10.0.0.9", firmware="partial", min_battery=20)
        with unittest.mock.patch.object(pixer_upload, "read_battery", return_value=19):
            with self.assertRaises(pixer.LowBattery) as caught:
                gated.show(Picture().box(0, 0, 32, 32))
        self.assertEqual((caught.exception.battery, caught.exception.minimum), (19, 20))
        self.assertEqual(self.upload.call_count, 1)
        self.assertEqual(pixer.shown_frame("10.0.0.9:6000"), before)

    def test_at_min_battery_the_update_is_sent(self):
        gated = pixer.Pixer("10.0.0.9", firmware="partial", min_battery=20)
        with unittest.mock.patch.object(pixer_upload, "read_battery", return_value=20):
            self.assertEqual(gated.show(Picture()).kind, "full")
        self.upload.assert_called_once()

    def test_nothing_to_send_reads_no_battery(self):
        self.frame.show(Picture())
        gated = pixer.Pixer("10.0.0.9", firmware="partial", min_battery=20)
        with unittest.mock.patch.object(pixer_upload, "read_battery") as read:
            self.assertEqual(gated.show(Picture()).kind, "none")
        read.assert_not_called()

    def test_a_battery_reading_serves_five_minutes(self):
        gated = pixer.Pixer("10.0.0.9", firmware="partial", min_battery=20)
        with unittest.mock.patch.object(pixer_upload, "read_battery", return_value=80) as read, \
                unittest.mock.patch.object(pixer.time, "monotonic", return_value=1000.0) as clock:
            gated.show(Picture())
            clock.return_value = 1299.0
            gated.show(Picture().box(0, 0, 32, 32))
            self.assertEqual(read.call_count, 1)
            clock.return_value = 1300.0
            gated.show(Picture().box(0, 0, 64, 32))
            self.assertEqual(read.call_count, 2)

    def test_min_battery_must_be_a_percentage(self):
        for value in (-1, 101, 50.5, "50"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                pixer.Pixer("10.0.0.9", firmware="partial", min_battery=value)
        for value in (0, 100, None):
            pixer.Pixer("10.0.0.9", firmware="partial", min_battery=value)


class FrameTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = unittest.mock.patch.object(pixer_upload, "LOCK_DIR", Path(folder.name))
        patch.start()
        self.addCleanup(patch.stop)

    def test_discover_scans_the_named_network(self):
        frames = {("10.0.0.3", 6001), ("10.0.0.6", 6001)}
        with unittest.mock.patch.object(pixer_upload, "is_pixer", side_effect=lambda host, port, *_: (host, port) in frames):
            self.assertEqual(pixer.discover("10.0.0.0/29", port=6001), ["10.0.0.3", "10.0.0.6"])

    def test_discover_defaults_to_this_computer_s_slash_24(self):
        with unittest.mock.patch.object(pixer_upload, "local_source_address", return_value="10.0.0.5"), \
                unittest.mock.patch.object(pixer_upload, "is_pixer", side_effect=lambda host, *_: host == "10.0.0.200"):
            self.assertEqual(pixer.discover(), ["10.0.0.200"])

    def test_discover_refuses_text_that_is_not_a_network(self):
        with unittest.mock.patch.object(pixer_upload, "is_pixer") as probe:
            for text in ("10.1.7", "frame.local"):
                with self.subTest(text=text), self.assertRaises(ValueError):
                    pixer.discover(text)
        probe.assert_not_called()

    def test_setup_wifi_sends_the_password_and_returns_the_identifier_as_text(self):
        with unittest.mock.patch.object(pixer_upload, "connect_to_pixer") as connect:
            sock = connect.return_value.__enter__.return_value
            sock.makefile.return_value = io.BytesIO(b"00" + bytes(32) + b"0" + b"#SMAC#0123456789AB@1234TEST5678")
            self.assertEqual(pixer.setup_wifi("Home-WiFi", "example-password"), "0123456789AB@1234TEST5678")
        self.assertEqual(connect.call_args.args[:2], (pixer_upload.DEFAULT_HOST, pixer_upload.DEFAULT_PORT))
        self.assertIn(b"example-password", sock.sendall.call_args_list[1].args[0])

    def test_ping_asks_at_the_frame_s_address(self):
        with unittest.mock.patch.object(pixer_upload, "is_pixer", side_effect=lambda host, port, *_: (host, port) == ("10.0.0.9", 6000)):
            self.assertTrue(pixer.Pixer("10.0.0.9", firmware="partial").ping())
            self.assertFalse(pixer.Pixer("10.0.0.9", 6001, firmware="partial").ping())

    def test_battery_reads_the_level_in_percent(self):
        with unittest.mock.patch.object(pixer_upload, "read_status", return_value={"Battery": "85%"}) as status:
            self.assertEqual(pixer.Pixer("10.0.0.9", firmware="partial").battery(), 85)
        status.assert_called_once_with("10.0.0.9", 6000)

    def test_ping_and_battery_wait_for_the_frame(self):
        frame = pixer.Pixer("10.0.0.9", firmware="partial", lock_wait=0)
        with unittest.mock.patch.object(pixer_upload, "is_pixer", return_value=True), \
                unittest.mock.patch.object(pixer_upload, "read_status", return_value={"Battery": "85%"}), \
                pixer_upload.frame_lock("10.0.0.9", 6000, wait=0):
            for call in (frame.ping, frame.battery):
                with self.subTest(call=call.__name__), self.assertRaises(pixer.FrameBusy):
                    call()


class SendTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.wires = []

        def connect(host, port, timeout):
            self.wires.append(Wire())
            return self.wires[-1]

        patches = (
            unittest.mock.patch.object(pixer_upload, "SHOWN_PATH", Path(folder.name) / "shown.png"),
            unittest.mock.patch.object(pixer_upload, "LOCK_DIR", Path(folder.name)),
            unittest.mock.patch.object(pixer_upload, "connect_to_pixer", side_effect=connect),
            unittest.mock.patch.object(pixer_upload, "new_mark", return_value=b"ag"),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.frame = pixer.Pixer("10.0.0.9", firmware="partial")

    def test_sparse_regions_reconstruct_the_picture_and_count_each_ack(self):
        blank = b"\xff" * pixer.FRAME_BYTES
        self.assertEqual(self.frame.show_regions(blank)[0].kind, "full")
        pixels = bytearray(blank)
        for x, y in ((0, 0), (WIDTH - 1, 0), (WIDTH - 1, HEIGHT - 1)):
            pixels[(y * WIDTH + x) // 2] = 0xf0
        with unittest.mock.patch.object(pixer_upload, "frame_lock", wraps=pixer_upload.frame_lock) as lock:
            parts = self.frame.show_regions(bytes(pixels), flash=False)
            lock.assert_called_once()
        self.assertEqual(len(parts), 3)
        rebuilt = bytearray(blank)
        for update, wire in zip(parts, self.wires[1:]):
            name, data, waveform = wire.upload()
            self.assertEqual((update.kind, update.sent, waveform), ("region", len(data), "3"))
            self.assertEqual(name, struct.pack("<4H", *update.region))
            pixer_upload.check_region(update.region, len(data))
            x, y, w, h = update.region
            for row in range(h):
                start = ((y + row) * WIDTH + x) // 2
                rebuilt[start:start + w // 2] = data[row * w // 2:(row + 1) * w // 2]
        self.assertEqual(rebuilt, pixels)
        shown = pixer.shown_frame("10.0.0.9:6000")
        self.assertEqual((shown.picture, shown.fast), (bytes(pixels), 3))
        self.assertEqual(self.frame.show_regions(bytes(pixels))[0].kind, "none")
        self.assertEqual(len(self.wires), 4)

    def test_interrupted_batch_forgets_the_frame_and_recovers_on_next_run(self):
        self.frame.clear()
        target = GrayPicture().box(1420, 80, 1540, 180).box(1420, 1300, 1540, 1350)
        broken = Wire()
        broken.recv = lambda size: b""
        with unittest.mock.patch.object(pixer_upload, "connect_to_pixer", side_effect=[Wire(), broken]):
            with self.assertRaisesRegex(pixer.PixerError, "before acknowledging"):
                self.frame.show_regions(target, flash=False)
        self.assertIsNone(pixer.shown_frame("10.0.0.9:6000"))
        self.assertEqual(self.frame.show_regions(target, flash=False)[0].kind, "full")

    def test_multi_region_respects_full_redraws_and_firmware(self):
        self.frame.clear()
        target = GrayPicture().box(1400, 70, 1480, 172).box(1400, 1290, 1480, 1330)
        for firmware in ("waveform", "stock"):
            frame = pixer.Pixer("10.0.0.9", firmware=firmware)
            self.assertEqual(frame.show_regions(target)[0].kind, "full")
            self.frame.clear()
        self.assertEqual(self.frame.show_regions(target, clean=True)[0].waveform, "d")
        self.frame.clear()
        counted = pixer.Pixer("10.0.0.9", firmware="partial", full_every=2)
        self.assertEqual(len(counted.show_regions(target)), 2)
        self.assertEqual(counted.show_regions(GrayPicture())[0].waveform, "2")

    def test_clear_turns_the_whole_panel_white_with_the_stock_redraw(self):
        white = frame(Picture())
        self.assertEqual(self.frame.clear(), pixer.Update("full", None, "d", len(white)))
        self.assertEqual(self.wires[-1].upload(), (b"imagebin", white, "d"))
        shown = pixer.shown_frame("10.0.0.9:6000")
        self.assertEqual((shown.picture, shown.fast), (white, 0))
        self.assertIsNotNone(shown.full_at)

    def test_send_uploads_the_whole_picture_every_time(self):
        picture = Picture().box(1500, 100, 1700, 160)
        for _ in range(2):
            self.assertEqual(self.frame.send(picture, waveform="3"), pixer.Update("full", None, "3", len(frame(picture))))
        self.assertEqual([wire.upload() for wire in self.wires], [(b"imagebin", frame(picture), "3")] * 2)
        self.assertEqual(pixer.shown_frame("10.0.0.9:6000").picture, frame(picture))

    def test_after_a_whole_send_only_a_flash_restarts_the_count(self):
        counted = pixer.Pixer("10.0.0.9", firmware="partial", full_after=None, full_every=1)
        for waveform, kind in (("2", "region"), ("d", "region"), ("3", "full")):
            with self.subTest(waveform=waveform):
                counted.send(Picture(), waveform=waveform)
                self.assertEqual(counted.show(Picture().box(0, 0, 32, 32)).kind, kind)

    def test_a_region_send_uploads_only_the_rectangle_and_forgets_the_shown_picture(self):
        self.frame.show(Picture())
        picture = Picture().box(10, 20, 40, 60)
        update = self.frame.send(picture, waveform="3", region=pixer.Region(10, 20, 30, 40))
        area = pixer.Region(0, 20, 48, 256)
        self.assertEqual(update, pixer.Update("region", area, "3", 48 * 256 // 2))
        pixels = pixer_upload.region_bytes(frame(picture), area)
        self.assertEqual(self.wires[-1].upload(), (struct.pack("<4H", *area), pixels, "3"))
        self.assertIsNone(pixer.shown_frame("10.0.0.9:6000"))

    def test_send_refuses_what_the_frame_cannot_do(self):
        for firmware, kwargs in (
            ("partial", {"waveform": "x"}),
            ("stock", {"waveform": "3"}),
            ("waveform", {"waveform": "3", "region": pixer.Region(0, 0, 32, 32)}),
            ("partial", {"waveform": "3", "region": pixer.Region(0, 0, 0, 32)}),
            ("partial", {"waveform": "3", "region": pixer.Region(-16, 0, 32, 32)}),
            ("partial", {"waveform": "3", "region": pixer.Region(0, 20.5, 32, 32)}),
            ("partial", {"waveform": "3", "region": (0, 0, 32)}),
            ("partial", {"waveform": "d", "region": pixer.Region(0, 0, 32, 32)}),
            ("partial", {"waveform": "3", "fit": "stretch"}),
            ("partial", {"waveform": "3", "orientation": "upright"}),
        ):
            with self.subTest(firmware=firmware, **kwargs), self.assertRaises(ValueError):
                pixer.Pixer("10.0.0.9", firmware=firmware).send(Picture(), **kwargs)
        self.assertEqual(self.wires, [])
        pixer.Pixer("10.0.0.9", firmware="stock").send(Picture(), waveform="d")
        self.assertEqual(len(self.wires), 1)

    def test_show_refuses_an_unknown_fit_or_orientation(self):
        for kwargs in ({"fit": "stretch"}, {"orientation": "upright"}):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                self.frame.show(Picture(), **kwargs)
        self.assertEqual(self.wires, [])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
    def test_fit_and_orientation_apply_to_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            wide = Path(folder) / "wide.png"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=400x200", "-frames:v", "1", str(wide)],
                check=True,
            )
            self.frame.show(wide, fit="contain", orientation="portrait")
            self.frame.send(wide, waveform="2", fit="contain", orientation="portrait")
        letterboxed = frame(Picture(1404, 1872).box(0, 585, 1404, 1287))  # 1404 x 702, centred
        self.assertEqual([wire.upload()[1] for wire in self.wires], [letterboxed, letterboxed])

    def test_below_min_battery_clear_and_send_send_nothing(self):
        gated = pixer.Pixer("10.0.0.9", firmware="partial", min_battery=50)
        with unittest.mock.patch.object(pixer_upload, "read_battery", return_value=49):
            for call in (gated.clear, lambda: gated.send(Picture(), waveform="2")):
                with self.assertRaises(pixer.LowBattery):
                    call()
        self.assertEqual(self.wires, [])

    def test_clear_and_send_wait_for_the_frame(self):
        busy = pixer.Pixer("10.0.0.9", firmware="partial", lock_wait=0)
        with pixer_upload.frame_lock("10.0.0.9", 6000, wait=0):
            for call in (busy.clear, lambda: busy.send(Picture(), waveform="2")):
                with self.assertRaises(pixer.FrameBusy):
                    call()
        self.assertEqual(self.wires, [])


class PatchFirmwareTests(unittest.TestCase):
    def test_patch_firmware_refuses_an_image_that_is_not_stock(self):
        with self.assertRaises(pixer.PixerError):
            pixer.patch_firmware(bytes(pixer_firmware.STOCK_SIZE), 3)

    @unittest.skipUnless(STOCK_PATH.is_file(), "stock pixer.bin not present")
    def test_patch_firmware_patches_the_stock_image(self):
        stock = STOCK_PATH.read_bytes()
        self.assertEqual(pixer.patch_firmware(stock, 2), pixer_firmware.patch(stock, 2))


class FirmwareTests(unittest.TestCase):
    STOCK = b"stock image"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patches = (
            unittest.mock.patch.object(pixer_upload, "SHOWN_PATH", Path(folder.name) / "shown.png"),
            unittest.mock.patch.object(pixer_upload, "LOCK_DIR", Path(folder.name)),
            unittest.mock.patch.object(
                pixer_upload, "read_status", return_value={"Battery": "80%", "MCU firmware": "GBT_170206-1_7.8A"}
            ),
            unittest.mock.patch.object(pixer_firmware, "install"),
            unittest.mock.patch.object(pixer_firmware, "STOCK_SHA256", hashlib.sha256(self.STOCK).hexdigest()),
            unittest.mock.patch.object(pixer_firmware, "patch", side_effect=lambda _, slot: b"patched%d" % slot),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.install = pixer_firmware.install
        self.frame = pixer.Pixer("10.0.0.9", firmware="partial")
        self.white = b"\xff" * (WIDTH * HEIGHT // 2)

    def test_install_writes_the_named_slot_and_forgets_the_shown_picture(self):
        for slot in pixer_firmware.SLOTS:
            with self.subTest(slot=slot):
                pixer_upload.remember_shown(self.white, WIDTH, HEIGHT, "10.0.0.9:6000")
                self.frame.install_firmware(self.STOCK, slot=slot)
                self.assertEqual(
                    self.install.call_args.args, (b"patched%d" % slot, f"/sys/mcuimg{slot}.bin", "10.0.0.9", 6000)
                )
                self.assertIsNone(pixer.shown_frame("10.0.0.9:6000"))

    def test_install_forgets_the_shown_picture_before_writing(self):
        pixer_upload.remember_shown(self.white, WIDTH, HEIGHT, "10.0.0.9:6000")
        self.install.side_effect = lambda *args, **kwargs: self.assertIsNone(pixer.shown_frame("10.0.0.9:6000"))
        self.frame.install_firmware(self.STOCK, slot=3)
        self.install.assert_called_once()

    def test_install_stops_when_the_shown_picture_cannot_be_forgotten(self):
        stuck = unittest.mock.MagicMock()
        stuck.unlink.side_effect = PermissionError("read-only")
        with unittest.mock.patch.object(pixer_upload, "SHOWN_PATH", stuck), self.assertRaises(OSError):
            self.frame.install_firmware(self.STOCK, slot=3)
        self.install.assert_not_called()

    def test_install_writes_the_image_it_checked(self):
        stock = bytearray(self.STOCK)
        status = pixer_upload.read_status.return_value
        pixer_upload.read_status.side_effect = lambda *args: stock.__setitem__(0, 0) or status
        self.frame.install_firmware(stock, slot=3, restore=True)
        self.assertEqual(self.install.call_args.args[0], self.STOCK)

    def test_install_restores_the_stock_image(self):
        self.frame.install_firmware(self.STOCK, slot=3, restore=True)
        self.assertEqual(self.install.call_args.args[:2], (self.STOCK, "/sys/mcuimg3.bin"))

    def test_install_refuses_an_image_that_is_not_stock(self):
        pixer_upload.remember_shown(self.white, WIDTH, HEIGHT, "10.0.0.9:6000")
        for restore in (False, True):
            with self.subTest(restore=restore), self.assertRaises(pixer.PixerError):
                self.frame.install_firmware(b"patched", slot=3, restore=restore)
        self.install.assert_not_called()
        self.assertEqual(pixer.shown_frame("10.0.0.9:6000").picture, self.white)

    def test_install_refuses_a_slot_that_is_not_2_or_3(self):
        for slot in (1, 4, 2.0, "3", True, False):
            with self.subTest(slot=slot), self.assertRaises(ValueError):
                self.frame.install_firmware(self.STOCK, slot=slot)
        self.install.assert_not_called()

    def test_install_refuses_below_the_firmware_s_minimum_battery(self):
        pixer_upload.remember_shown(self.white, WIDTH, HEIGHT, "10.0.0.9:6000")
        pixer_upload.read_status.return_value = {"Battery": "29%", "MCU firmware": "GBT_170206-1_7.8A"}
        with self.assertRaises(pixer.LowBattery) as caught:
            self.frame.install_firmware(self.STOCK, slot=3)
        self.assertEqual((caught.exception.battery, caught.exception.minimum), (29, 30))
        self.install.assert_not_called()
        self.assertEqual(pixer.shown_frame("10.0.0.9:6000").picture, self.white)
        pixer_upload.read_status.return_value = {"Battery": "30%", "MCU firmware": "GBT_170206-1_7.8A"}
        self.frame.install_firmware(self.STOCK, slot=3)
        self.install.assert_called_once()

    def test_install_finds_the_free_slot_from_the_running_image(self):
        for running, free in ((2, 3), (3, 2)):
            with self.subTest(running=running):
                pixer_upload.read_status.return_value = {"Battery": "80%", "MCU firmware": f"GBT_170206-1_PXT{running}"}
                self.frame.install_firmware(self.STOCK)
                self.assertEqual(self.install.call_args.args[:2], (b"patched%d" % free, f"/sys/mcuimg{free}.bin"))
                self.assertEqual(self.install.call_args.kwargs, {"pad_path": False})
                with self.assertRaisesRegex(pixer.PixerError, f"runs slot {running}"):
                    self.frame.install_firmware(self.STOCK, slot=running)

    def test_install_needs_a_slot_when_the_running_image_does_not_name_one(self):
        with self.assertRaisesRegex(pixer.PixerError, "name the slot"):
            self.frame.install_firmware(self.STOCK)
        self.install.assert_not_called()

    def test_install_waits_for_the_frame(self):
        busy = pixer.Pixer("10.0.0.9", firmware="partial", lock_wait=0)
        with pixer_upload.frame_lock("10.0.0.9", 6000, wait=0), self.assertRaises(pixer.FrameBusy):
            busy.install_firmware(self.STOCK, slot=3)
        self.install.assert_not_called()


class BoundaryHardeningTests(unittest.TestCase):
    def test_changed_box_and_plan_reject_wrong_lengths_and_firmware(self):
        valid = b"\xff" * (WIDTH * HEIGHT // 2)
        with self.assertRaises(ValueError):
            pixer.changed_box(b"\x00" * 10, b"\x01" * 10)
        with self.assertRaises(ValueError):
            pixer.plan(None, b"\x00" * 10, "partial")
        with self.assertRaises(ValueError):
            pixer.plan(None, valid, "typo")

    def test_booleans_are_rejected_for_numeric_options_and_regions(self):
        with self.assertRaises(ValueError):
            pixer.Pixer("10.0.0.9", firmware="partial", full_after=True)
        with self.assertRaises(ValueError):
            pixer.Pixer("10.0.0.9", firmware="partial", full_every=True)
        with self.assertRaises(ValueError):
            pixer.Pixer("10.0.0.9", firmware="partial", min_battery=False)
        frame = pixer.Pixer("10.0.0.9", firmware="partial")
        with self.assertRaises(ValueError):
            frame.send(object(), waveform="3", region=(True, 0, 16, 16))

    def test_status_reads_under_the_frame_lock(self):
        with tempfile.TemporaryDirectory() as folder, \
                unittest.mock.patch.object(pixer_upload, "LOCK_DIR", Path(folder)), \
                unittest.mock.patch.object(pixer_upload, "read_status", return_value={"Battery": "92%"}) as read_status:
            frame = pixer.Pixer("10.0.0.9", firmware="partial", lock_wait=0)
            self.assertEqual(frame.status(), {"Battery": "92%"})
            read_status.assert_called_once_with("10.0.0.9", 6000)
            with pixer_upload.frame_lock("10.0.0.9", 6000, wait=0), self.assertRaises(pixer.FrameBusy):
                frame.status()

    def test_shown_frame_rejects_oversized_zlib_payloads(self):
        with tempfile.TemporaryDirectory() as folder:
            shown = Path(folder) / "shown.png"
            import struct, zlib
            def chunk(kind, data):
                return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
            ihdr = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 0, 0, 0, 0)
            bomb = zlib.compress(b"\x00" * ((WIDTH + 1) * HEIGHT + 4096))
            shown.write_bytes(
                b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", ihdr)
                + chunk(b"tEXt", b"frame\x0010.0.0.9:6000")
                + chunk(b"IDAT", bomb)
                + chunk(b"IEND", b"")
            )
            with unittest.mock.patch.object(pixer_upload, "SHOWN_PATH", shown):
                self.assertIsNone(pixer.shown_frame("10.0.0.9:6000"))


class EncodeImageTests(unittest.TestCase):
    def test_encode_image_accepts_raw_frame_bytes_and_render_result(self):
        raw = b"\xff" * pixer.FRAME_BYTES
        with unittest.mock.patch.object(pixer_upload, "build_payload") as build_payload:
            for buf in (raw, bytearray(raw), memoryview(raw)):
                self.assertEqual(pixer.encode_image(buf), (raw, WIDTH, HEIGHT))
            rendered = pixer.render_text(pixer.TextSpec(body="Hello"), backend="bitmap")
            self.assertEqual(pixer.encode_image(rendered), (rendered.packed, WIDTH, HEIGHT))
        build_payload.assert_not_called()

    def test_encode_image_routes_png_bytes_through_temp_file_and_cleans_up(self):
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"payload"
        seen_paths = []
        packed = b"\xaa" * pixer.FRAME_BYTES

        def fake_build(path, orientation, fit, dither):
            seen_paths.append(path)
            self.assertEqual(path.read_bytes(), png_bytes)
            self.assertEqual((orientation, fit, dither), ("landscape", "contain", "bayer"))
            return packed, WIDTH, HEIGHT

        with unittest.mock.patch.object(pixer_upload, "build_payload", side_effect=fake_build):
            result = pixer.encode_image(png_bytes, dither="bayer", fit="contain", orientation="landscape")
        self.assertEqual(result, (packed, WIDTH, HEIGHT))
        self.assertEqual(len(seen_paths), 1)
        self.assertFalse(seen_paths[0].exists())

    def test_encode_image_rejects_empty_bytes_and_invalid_options(self):
        with self.assertRaises(ValueError):
            pixer.encode_image(b"")
        with self.assertRaises(ValueError):
            pixer.encode_image(b"\xff" * pixer.FRAME_BYTES, dither="bogus")
        with self.assertRaises(ValueError):
            pixer.encode_image(b"\xff" * pixer.FRAME_BYTES, fit="stretch")
        with self.assertRaises(ValueError):
            pixer.encode_image(b"\xff" * pixer.FRAME_BYTES, orientation="sideways")


class FromEnvAndConnectTests(unittest.TestCase):
    def test_from_env_uses_defaults_reads_env_and_honors_overrides(self):
        with unittest.mock.patch.dict("os.environ", {"PIXER_HOST": "10.0.0.42"}, clear=True):
            client = pixer.Pixer.from_env()
            self.assertEqual((client.host, client.port, client.firmware, client.dither), ("10.0.0.42", 6000, "partial", "none"))
            self.assertIsNone(client.min_battery)

        env = {
            "PIXER_HOST": "10.0.0.42",
            "PIXER_PORT": "6001",
            "PIXER_FIRMWARE": "waveform",
            "PIXER_DITHER": "bayer",
            "PIXER_MIN_BATTERY": "25",
            "PIXER_LOCK_WAIT": "12.5",
        }
        with unittest.mock.patch.dict("os.environ", env, clear=True):
            client = pixer.Pixer.from_env()
            self.assertEqual(
                (client.host, client.port, client.firmware, client.dither, client.min_battery, client.lock_wait),
                ("10.0.0.42", 6001, "waveform", "bayer", 25, 12.5),
            )
            overridden = pixer.Pixer.from_env(host="10.0.0.99", port=6002, firmware="stock", dither="app", min_battery=10, lock_wait=3.0)
            self.assertEqual(
                (overridden.host, overridden.port, overridden.firmware, overridden.dither, overridden.min_battery, overridden.lock_wait),
                ("10.0.0.99", 6002, "stock", "app", 10, 3.0),
            )

    def test_from_env_rejects_missing_host_and_bad_env_numbers(self):
        with unittest.mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(ValueError):
                pixer.Pixer.from_env()
        for bad_env in (
            {"PIXER_HOST": "10.0.0.9", "PIXER_PORT": "abc"},
            {"PIXER_HOST": "10.0.0.9", "PIXER_PORT": "0"},
            {"PIXER_HOST": "10.0.0.9", "PIXER_PORT": "70000"},
            {"PIXER_HOST": "10.0.0.9", "PIXER_MIN_BATTERY": "high"},
            {"PIXER_HOST": "10.0.0.9", "PIXER_MIN_BATTERY": "120"},
            {"PIXER_HOST": "10.0.0.9", "PIXER_LOCK_WAIT": "nan"},
            {"PIXER_HOST": "10.0.0.9", "PIXER_LOCK_WAIT": "-5"},
        ):
            with self.subTest(env=bad_env), unittest.mock.patch.dict("os.environ", bad_env, clear=True):
                with self.assertRaises(ValueError):
                    pixer.Pixer.from_env()

    def test_connect_uses_explicit_host_or_discovers_unique_frame(self):
        with unittest.mock.patch.object(pixer, "discover") as disc:
            client = pixer.Pixer.connect("10.0.0.9", port=6001, firmware="stock")
            self.assertEqual((client.host, client.port, client.firmware), ("10.0.0.9", 6001, "stock"))
            disc.assert_not_called()

        with unittest.mock.patch.object(pixer, "discover", return_value=[]):
            with self.assertRaises(pixer.PixerError):
                pixer.Pixer.connect()

        with unittest.mock.patch.object(pixer, "discover", return_value=["10.0.0.5"]):
            client = pixer.Pixer.connect(network="10.0.0.0/24", firmware="partial")
            self.assertEqual(client.host, "10.0.0.5")

        with unittest.mock.patch.object(pixer, "discover", return_value=["10.0.0.5", "10.0.0.6"]):
            with self.assertRaises(pixer.PixerError) as caught:
                pixer.Pixer.connect()
            self.assertIn("10.0.0.5", str(caught.exception))
            self.assertIn("10.0.0.6", str(caught.exception))


class InfoPreviewAndHighLevelTests(unittest.TestCase):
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

    def test_info_parses_reachable_status_and_handles_unreachable_and_busy(self):
        self.frame.show(Picture())
        self.frame.show(Picture().box(0, 0, 32, 32))
        status_payload = {
            "Battery": "84%",
            "BLE firmware": "1.2",
            "Display firmware": "3.4",
            "MCU firmware": "5.6",
        }
        with unittest.mock.patch.object(pixer_upload, "read_status", return_value=status_payload):
            info = self.frame.info()
        self.assertTrue(info.reachable)
        self.assertEqual((info.host, info.port, info.firmware_mode), ("10.0.0.9", 6000, "partial"))
        self.assertEqual((info.battery, info.ble_firmware, info.display_firmware, info.mcu_firmware), (84, "1.2", "3.4", "5.6"))
        self.assertTrue(info.has_shown)
        self.assertIsNotNone(info.shown_at)
        self.assertEqual(info.fast_updates, 1)

        with unittest.mock.patch.object(pixer_upload, "read_status", side_effect=pixer.PixerError("offline")):
            offline = self.frame.info()
            self.assertFalse(offline.reachable)
            self.assertIsNone(offline.battery)
            self.assertIsNone(offline.mcu_firmware)
            self.assertTrue(offline.has_shown)
            self.assertEqual(offline.fast_updates, 1)
            with self.assertRaises(pixer.PixerError):
                self.frame.info(raise_on_unreachable=True)

        busy_frame = pixer.Pixer("10.0.0.9", firmware="partial", lock_wait=0)
        with pixer_upload.frame_lock("10.0.0.9", 6000, wait=0):
            with self.assertRaises(pixer.FrameBusy):
                busy_frame.info()

    def test_shown_png_returns_none_before_upload_and_valid_png_after(self):
        self.assertIsNone(self.frame.shown_png())
        self.assertIsNone(pixer.shown_png("10.0.0.9:6000"))
        self.frame.show(Picture().box(10, 10, 80, 80))
        png = self.frame.shown_png()
        self.assertIsNotNone(png)
        self.assertEqual(png, pixer.shown_png("10.0.0.9:6000"))
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_preview_plans_all_update_modes_without_uploading_or_mutating_shown(self):
        pic1 = Picture().box(1500, 100, 1700, 160)
        pic2 = Picture().box(1500, 100, 1600, 160)

        first = self.frame.preview(pic1)
        self.assertEqual((first.update.kind, first.update.waveform), ("full", pixer.REPLACE))
        self.assertEqual((first.width, first.height), (WIDTH, HEIGHT))
        self.assertTrue(first.png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(len(first.packed), pixer.FRAME_BYTES)
        self.upload.assert_not_called()
        self.assertFalse(pixer_upload.SHOWN_PATH.exists())

        self.frame.show(pic1)
        shown_before = pixer_upload.SHOWN_PATH.read_bytes()
        calls_before = self.upload.call_count

        same = self.frame.preview(pic1)
        self.assertEqual(same.update.kind, "none")

        partial = self.frame.preview(pic2)
        self.assertEqual((partial.update.kind, partial.update.waveform), ("region", pixer.FAST))

        clean = self.frame.preview(pic1, clean=True)
        self.assertEqual((clean.update.kind, clean.update.waveform), ("full", pixer.CLEAN))

        due_frame = pixer.Pixer("10.0.0.9", firmware="partial", full_after=None, full_every=1)
        due_frame.show(pic2)
        shown_after_fast = pixer_upload.SHOWN_PATH.read_bytes()
        due_preview = due_frame.preview(pic1)
        self.assertEqual((due_preview.update.kind, due_preview.update.waveform), ("full", pixer.REPLACE))
        self.assertEqual(pixer_upload.SHOWN_PATH.read_bytes(), shown_after_fast)
        self.assertEqual(self.upload.call_count, calls_before + 1)
        self.assertNotEqual(shown_before, shown_after_fast)

    def test_show_text_card_and_dashboard_use_partial_updates_on_small_changes(self):
        t1 = self.frame.show_text("Hello world", title="Status", footer="10:00", backend="bitmap")
        t2 = self.frame.show_text("Hello world", title="Status", footer="10:01", backend="bitmap")
        self.assertEqual((t1.kind, t2.kind), ("full", "region"))

        other = pixer.Pixer("10.0.0.10", firmware="partial")
        c1 = other.show_card("Deploy", "Running tests", badge="STEP 1", items=["Build", "Test"], progress=0.4, backend="bitmap")
        c2 = other.show_card("Deploy", "Running tests", badge="STEP 1", items=["Build", "Test"], progress=0.6, backend="bitmap")
        self.assertEqual((c1.kind, c2.kind), ("full", "region"))

        dash = pixer.Pixer("10.0.0.11", firmware="partial")
        sections_a = [
            pixer.DashboardSection(title="CPU", value="22%", detail="4 cores"),
            {"title": "Queue", "value": "5", "items": ["job-1", "job-2"]},
        ]
        sections_b = [
            pixer.DashboardSection(title="CPU", value="24%", detail="4 cores"),
            {"title": "Queue", "value": "5", "items": ["job-1", "job-2"]},
        ]
        d1 = dash.show_dashboard("Ops", sections_a, subtitle="Live", backend="bitmap")
        d2 = dash.show_dashboard("Ops", sections_b, subtitle="Live", backend="bitmap")
        self.assertEqual((d1.kind, d2.kind), ("full", "region"))

        with self.assertRaises(ValueError):
            dash.show_dashboard("Ops", [{"value": "missing-title"}], backend="bitmap")
        with self.assertRaises(ValueError):
            dash.show_dashboard("Ops", [{"title": "OK", "extra": 1}], backend="bitmap")


if __name__ == "__main__":
    unittest.main()
