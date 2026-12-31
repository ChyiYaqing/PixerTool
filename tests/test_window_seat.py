"""Render Window Seat through Pixer Hub's worker and check what each change sends to the frame."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
import importlib.util
import json
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from PIL import Image, ImageChops, ImageDraw, ImageFont

from pixer import FAST, REPLACE, PixerError, changed_box, encode_image, plan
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
                config={"timezone": "", "language": "en", "blink": True, "music": False}, now=None, preview=False,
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

    def test_a_song_changes_only_its_line(self):
        silent, song = render("2026-12-23T10:08:00"), render("2026-12-23T10:08:00", music="true")
        update = plan(silent, song, "partial")
        self.assertEqual((update.kind, update.waveform), ("region", FAST))
        box = changed_box(silent, song)
        self.assertGreater(box.x, RIGHT_OF_WINDOW)
        self.assertGreater(box.y, 580)  # below the time
        self.assertLess(box.y + box.height, 730)  # above the weekdays

    @unittest.skipUnless(sys.platform == "darwin", "the song font comes with macOS")
    def test_the_song_font_has_the_scripts_of_songs(self):
        face = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", 46)
        for char in "우기晴天倫駆けるéМไท":
            self.assertNotEqual(bytes(face.getmask(char)), bytes(face.getmask("\uffff")), char)

    def test_a_long_song_is_cut_and_a_paused_one_hidden(self):
        spec = importlib.util.spec_from_file_location("window_seat_app", APP / "app.py")
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)

        def frame(song):
            return encode_image(app.render(SimpleNamespace(
                config={"timezone": "", "language": "en", "blink": False, "music": True}, preview=True,
                now=datetime.fromisoformat("2026-12-23T10:08:00+00:00"), now_playing=mock.Mock(side_effect=[song]),
                width=1872, height=1404, assets_dir=APP, data_dir=APP,
            )))[0]

        silent = frame(None)
        self.assertEqual(silent, frame(SimpleNamespace(title="Song", artist="Artist", playing=False)))
        self.assertNotEqual(silent, frame(PixerError("cannot read what is playing")))  # said, and the clock goes on
        self.assertEqual(  # no box for a character the font lacks
            frame(SimpleNamespace(title="Song\U0010fffd", artist="Artist", playing=True)),
            frame(SimpleNamespace(title="Song", artist="Artist", playing=True)),
        )
        box = changed_box(silent, frame(SimpleNamespace(title="Long song " * 20, artist="", playing=True)))
        self.assertLessEqual(box.x + box.width, 1804)

    def test_a_long_song_moves_without_redrawing_the_time(self):
        spec = importlib.util.spec_from_file_location("window_seat_app", APP / "app.py")
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        song = SimpleNamespace(title="A song with a long name - Special clip, live in Tokyo", artist="", playing=True)
        start = 1_800_000_000  # a whole minute
        frames = []
        with tempfile.TemporaryDirectory() as data, mock.patch.object(app, "time") as clock:
            for second in range(1, 60):
                clock.time.return_value = start + second - 0.75
                now_playing = mock.Mock(return_value=song if second < 56 else None)  # it stops
                frames.append(encode_image(app.render(SimpleNamespace(
                    config={"timezone": "", "language": "en", "blink": True, "music": True}, now=None, preview=False,
                    width=1872, height=1404, assets_dir=APP, data_dir=Path(data), now_playing=now_playing,
                )))[0])
        moves = blinks = holds = 0
        for old, new in zip(frames, frames[1:]):
            region = plan(old, new, "partial").region
            if region is None:  # the colon stays on in the second before the song moves
                holds += 1
            elif region.y > 580:  # the song, below the time
                moves += 1
                self.assertLessEqual(region.x + region.width, 1824)
            else:  # the colon, between the digits
                blinks += 1
                self.assertGreater(region.x, 1264)
                self.assertLess(region.x + region.width, 1411)
        self.assertGreater(moves, 25)
        self.assertGreater(blinks, 10)
        self.assertLessEqual(holds, 3)  # one a lap

    def test_a_new_song_starts_at_its_beginning_and_a_lost_second_is_no_jump(self):
        spec = importlib.util.spec_from_file_location("window_seat_app", APP / "app.py")
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        with tempfile.TemporaryDirectory() as data:
            state = Path(data) / "beat.json"
            first = [app.next_beat(state, "A song with a long name - Special clip, live in Tokyo") for _ in range(20)]
            self.assertGreater(first[-1][1], 0)
            for (_, old), (colon, new) in zip(first, first[1:]):
                self.assertIn(new - old, (0, app.SONG_STEP))
                self.assertTrue(colon or new == old)
            self.assertEqual(app.next_beat(state, "Another song with a long name - Special clip, live in Osaka")[1], 0)
            for damaged in ("[tru", "null", '[true, "Song", null]'):
                state.write_text(damaged, encoding="utf-8")
                self.assertEqual(app.next_beat(state, "Song"), (True, 0))

    def test_a_long_song_rests_ten_seconds_and_moves_in_equal_steps(self):
        spec = importlib.util.spec_from_file_location("window_seat_app", APP / "app.py")
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        for title in ("A song with a long name - Special clip, live in Tokyo", "Live in New York City - A whole new world"):
            lap = app.typeset(title)[2]
            for colon in (True, False):  # as the song before left it
                with self.subTest(title=title, colon=colon), tempfile.TemporaryDirectory() as data:
                    state = Path(data) / "beat.json"
                    state.write_text(json.dumps([colon, "Song", 3]), encoding="utf-8")
                    beats = [app.next_beat(state, title) for _ in range(60)]
                    offsets = [offset for _, offset in beats]
                    one_lap = [0] * 10 + list(range(app.SONG_STEP, lap, app.SONG_STEP))
                    self.assertEqual(offsets, (one_lap * 4)[:60])
                    self.assertEqual(lap % app.SONG_STEP, 0)
                    for (was, old), (on, new) in zip(beats, beats[1:]):
                        self.assertTrue(was and on or new == old)  # the colon is on and stays on

    def test_the_edges_of_a_song_that_fits_are_whole(self):
        spec = importlib.util.spec_from_file_location("window_seat_app", APP / "app.py")
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        for title in ("jazz", "\u0648\u0639\u062f"):
            song, face, lap = app.typeset(title)
            self.assertEqual(lap, 0)
            whole = Image.new("L", (1872, 1404), 255)
            app.write_song(whole, "", None)  # the note
            ImageDraw.Draw(whole).text((app.SONG_LEFT, app.SONG_BASELINE), song, font=face, fill=app.GRAY, anchor="ls")
            for offset in (0, None):
                with self.subTest(title=title, offset=offset):
                    image = Image.new("L", (1872, 1404), 255)
                    app.write_song(image, title, offset)
                    self.assertIsNone(ImageChops.difference(whole, image).getbbox())

    def test_a_short_song_stays(self):
        spec = importlib.util.spec_from_file_location("window_seat_app", APP / "app.py")
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        self.assertEqual({app.song_offset("Song", turn) for turn in range(60)}, {0})
        self.assertEqual({app.typeset(f"Sun{space}Moon")[0] for space in (" ", "\n", "\t", "\u2028")}, {"Sun Moon"})
        long_song = [app.song_offset("A song with a long name - Special clip, live in Tokyo", turn) for turn in range(60)]
        self.assertEqual({new - old for old, new in zip(long_song, long_song[1:]) if new > old}, {app.SONG_STEP})

    def test_time_zone_and_steady_colon(self):
        steady = {"preview": False, "blink": "false"}
        local = render("2026-12-23T16:30:01", timezone="Asia/Shanghai", **steady)
        self.assertEqual(local, render("2026-12-24T00:30:00", timezone="UTC", **steady))
        with self.assertRaisesRegex(RenderError, "Invalid/Zone"):
            render("2026-12-23T16:30:00", timezone="Invalid/Zone")


if __name__ == "__main__":
    unittest.main()
