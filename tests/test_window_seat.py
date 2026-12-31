"""Render Window Seat through Pixer Hub's worker and check what each change sends to the frame."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
import importlib.util
import json
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from PIL import Image, ImageFont

from pixer import FAST, REPLACE, changed_box, encode_image, plan
from pixer.draw import wrap
from pixer.hub import RenderError, load_manifest, run_app_render

APP = Path(__file__).resolve().parents[1] / "hub" / "apps" / "window-seat"
RIGHT_OF_WINDOW = 800


def render(instant, preview=True, **options):
    now = instant if isinstance(instant, datetime) else datetime.fromisoformat(instant + "+00:00")
    return run_app_render(APP, load_manifest(APP), preview=preview, now=now, config_overrides=options)


class WindowSeatTests(unittest.TestCase):
    def test_within_an_hour_only_the_time_changes(self):
        start = render("2026-12-23T10:08:17")
        self.assertEqual(start, render("2026-12-23T10:08:18"))
        update = plan(start, render("2026-12-23T10:09:00"), "partial")
        self.assertEqual((update.kind, update.waveform), ("region", FAST))
        self.assertGreater(update.region.x, RIGHT_OF_WINDOW)

    def test_every_view_has_a_caption_that_fits(self):
        captions = json.loads((APP / "views" / "captions.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(path.name[:2] for path in (APP / "views").glob("*.jpg")), [f"{index:02d}" for index in range(48)])
        self.assertEqual(len(list((APP / "views").glob("[0-9][0-9]-*.jpg"))), 48)
        self.assertEqual(len(captions), 48)
        for path in (APP / "views").glob("*.jpg"):
            with Image.open(path) as photo:
                self.assertEqual(photo.size, (512, 848), path.name)
        for language, name in (("en", "clock-type.ttf"), ("zh", "caption-type-zh.ttf")):
            blank = bytes(ImageFont.truetype(str(APP / name), 48).getmask("\uffff"))  # what a missing character looks like
            for index, caption in enumerate(captions):
                with self.subTest(language=language, index=index):
                    place, about = caption[language]
                    self.assertLessEqual(ImageFont.truetype(str(APP / name), 48).getlength(place), 720)
                    self.assertEqual(wrap(about, ImageFont.truetype(str(APP / name), 34), 720), about.split("\n"))
                    self.assertEqual(len(about.split("\n")), 2)
                    for char in set(place + about) - {" ", "\n"}:
                        self.assertNotEqual(bytes(ImageFont.truetype(str(APP / name), 48).getmask(char)), blank, char)

    def test_the_sixth_week_of_a_month_fits(self):
        for language in ("en", "zh"):
            with self.subTest(language=language):
                box = changed_box(*(render(f"2026-08-{day}T10:08:00", language=language) for day in (30, 31)))
                self.assertGreater(box.x, RIGHT_OF_WINDOW)
                self.assertLess(box.x + box.width, 1840)
                self.assertGreater(box.y + box.height, 1300)  # the mark on the 31st, alone in the sixth row
                self.assertLess(box.y + box.height, 1360)

    def test_the_date_has_every_character(self):
        face = ImageFont.truetype(str(APP / "clock-type.ttf"), 70)
        dates = "".join(f"{datetime(2026, month, day):%a%b}" for month in range(1, 13) for day in range(1, 8))
        for char in set(dates + "0123456789,"):
            self.assertNotEqual(bytes(face.getmask(char)), bytes(face.getmask("\uffff")), char)
        source = (APP / "app.py").read_text(encoding="utf-8")
        face = ImageFont.truetype(str(APP / "caption-type-zh.ttf"), 88)
        for char in {char for char in source if "\u4e00" <= char <= "\u9fff"}:
            self.assertNotEqual(bytes(face.getmask(char)), bytes(face.getmask("\uffff")), char)
        with self.assertRaisesRegex(RenderError, "language"):
            render("2026-12-23T10:08:00", language="xx")

    def test_every_view_change_redraws_the_whole_panel(self):
        midnight = datetime.fromisoformat("2027-01-01T00:00:00+00:00")  # the first hour also changes the year
        marks = [midnight + timedelta(hours=hour) for hour in range(24)]
        marks += [midnight + timedelta(hours=hour, minutes=30) for hour in range(24)]
        with ThreadPoolExecutor(4) as pool:  # each render is a process of its own
            before = list(pool.map(lambda mark: render(mark - timedelta(seconds=1)), marks))
            after = list(pool.map(render, marks))
        for mark, old, new in zip(marks, before, after):
            with self.subTest(hour=mark.hour, minute=mark.minute):
                update = plan(old, new, "partial")
                self.assertEqual((update.kind, update.waveform), ("full", REPLACE))

    def test_colon_changes_every_run_as_a_second_starts(self):
        spec = importlib.util.spec_from_file_location("window_seat_app", APP / "app.py")
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        with tempfile.TemporaryDirectory() as data, mock.patch.object(app, "time") as clock:
            clock.time.return_value = 1_800_000_000.25
            context = SimpleNamespace(
                config={"timezone": "", "language": "en", "blink": True}, now=None, preview=False,
                width=1872, height=1404, assets_dir=APP, data_dir=Path(data),
            )
            frames = [encode_image(app.render(context))[0] for _ in range(3)]
            self.assertEqual([call.args for call in clock.sleep.call_args_list], [(0.75,)] * 3)
        self.assertEqual(frames[0], frames[2])
        box = changed_box(frames[0], frames[1])
        self.assertGreater(box.x, RIGHT_OF_WINDOW)
        self.assertLess(box.width, 64)

    def test_forty_eight_half_hours_cycle_the_catalog(self):
        spec = importlib.util.spec_from_file_location("window_seat_app", APP / "app.py")
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        start = datetime.fromisoformat("2026-12-23T00:00:00")
        indexes = [app.view_index(APP, start + timedelta(minutes=30 * slot)) for slot in range(48)]
        self.assertEqual(sorted(indexes), list(range(48)))
        self.assertNotEqual(app.view_index(APP, start.replace(hour=10, minute=8)), app.view_index(APP, start.replace(hour=10, minute=38)))
        self.assertEqual(app.view_index(APP, start.replace(hour=10, minute=8)), app.view_index(APP, start.replace(hour=10, minute=29)))
        self.assertEqual(app.view_index(APP, start.replace(hour=10, minute=8)), app.view_index(APP, start.replace(hour=10, minute=8) + timedelta(days=1)))
        box = changed_box(render("2026-12-23T10:08:00"), render("2026-12-24T10:08:00"))
        self.assertGreater(box.x, RIGHT_OF_WINDOW)

    def test_time_zone_and_steady_colon(self):
        steady = {"preview": False, "blink": "false"}
        local = render("2026-12-23T16:30:01", timezone="Asia/Shanghai", **steady)
        self.assertEqual(local, render("2026-12-24T00:30:00", timezone="UTC", **steady))
        with self.assertRaisesRegex(RenderError, "Invalid/Zone"):
            render("2026-12-23T16:30:00", timezone="Invalid/Zone")


if __name__ == "__main__":
    unittest.main()
