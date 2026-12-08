import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

try:
    import PIL  # noqa: F401
except ImportError:
    PIL = None


@unittest.skipIf(PIL is None, "the demos need Pillow")
class ExampleTests(unittest.TestCase):
    def run_demo(self, *args):
        return subprocess.run([sys.executable, *args], cwd=EXAMPLES, capture_output=True, text=True, check=True)

    def test_each_demo_draws_a_preview_at_the_panel_size(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            notes = Path(tmp, "notes.jsonl")
            self.run_demo("notify.py", "构建完成", "main 上的 #42 已通过 Thanks!", "--notes", str(notes))
            for demo, *extra in (("clock.py",), ("clock.py", "--seconds"), ("progress.py",), ("dashboard.py", "--notes", str(notes))):
                with self.subTest(demo=demo, extra=extra):
                    out = Path(tmp, demo + ".png")
                    self.run_demo(demo, "--preview", str(out), *extra)
                    with Image.open(out) as image:
                        self.assertEqual(image.size, (1872, 1404))

    def radar_files(self, tmp):
        import json

        coast = Path(tmp, "coast.geojson")
        coast.write_text(json.dumps({"features": [
            {"geometry": {"type": "LineString", "coordinates": [[140.6, 36.2], [140.8, 35.7], [140.4, 35.3]]}},
            {"geometry": {"type": "LineString", "coordinates": [[140.0, 35.6], [140.1, 35.6], [150.0, 35.6], [140.6, 35.9], [140.7, 35.9]]}},
            {"geometry": {"type": "MultiLineString", "coordinates": [[[100.0, 10.0], [100.1, 10.1]]]}},  # far away
        ]}))
        data = Path(tmp, "flights.json")
        data.write_text(json.dumps({"aircraft": [
            {"hex": "a1", "flight": "JAL25   ", "t": "B788", "lat": 35.9, "lon": 140.2, "alt_baro": 13625, "gs": 320, "track": 0, "true_heading": 90},
            {"hex": "a2", "flight": "ANA1896 ", "lat": 35.6, "lon": 140.5, "alt_baro": "ground", "gs": 14},  # on the ground
            {"hex": "a3", "flight": "TEST", "t": "GND", "lat": 35.6, "lon": 140.5, "alt_baro": 0},  # a ground station
            {"hex": "a4", "flight": "SKY1", "lat": 35.5, "lon": 140.1, "alt_baro": 3000, "seen_pos": 90},  # lost
            {"hex": "a5", "alt_baro": 9000},  # no position
            {"hex": "a6", "r": "JA01", "lat": 35.7, "lon": 140.5, "alt_baro": -50},  # no flight number
            {"hex": "a7", "lat": 35.7, "alt_baro": 9000},  # no longitude
            {"hex": "a8", "lat": "north", "lon": 140.5, "alt_baro": 9000},  # not a number
            {"hex": "a9", "lat": 35.7, "lon": 140.5, "alt_baro": 9000, "seen_pos": [1]},
            {"hex": "b1", "flight": 123, "lat": 35.7, "lon": 140.5, "alt_baro": None},
            {"hex": "b2", "lat": 35.7, "lon": 140.5, "alt_baro": 1e999},  # infinite
            {"hex": "b3", "lat": 35.7, "lon": 140.5, "alt_baro": 9000, "track": 1e999},
            {"hex": "b4", "lat": 35.7, "lon": 140.5, "alt_baro": 10 ** 400},  # too big for a float
            {"hex": "b5", "lat": 1e308, "lon": 140.5, "alt_baro": 9000},  # off the earth
            {"hex": "b6", "lat": 35.7, "lon": float("nan"), "alt_baro": 9000},
            {"hex": "b7", "lat": 35.77, "lon": 141.30, "alt_baro": 9000},  # 44 nm east: off the map
            None, "junk",
        ]}))
        return coast, data

    def test_the_radar_draws_flights_from_saved_data_and_a_coastline(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            coast, data = self.radar_files(tmp)
            out = Path(tmp, "radar.png")
            self.run_demo("radar.py", "--data", str(data), "--coastline", str(coast), "--preview", str(out))
            with Image.open(out) as image:
                self.assertEqual(image.size, (1872, 1404))

    def test_the_radar_keeps_the_last_flights_when_adsb_fi_fails(self):
        import http.client
        import io
        import unittest.mock

        sys.path.insert(0, str(EXAMPLES))
        import radar

        last = {"a1": radar.Plane("a1", "JAL25", "B788", 35.9, 140.2, 13625, 320, 0)}
        for failure in (TimeoutError("timed out"), http.client.IncompleteRead(b"{"), ValueError("not JSON")):
            with self.subTest(failure=type(failure).__name__):
                with unittest.mock.patch.object(radar.urllib.request, "urlopen", side_effect=failure), \
                        unittest.mock.patch.object(radar.sys, "stderr", io.StringIO()):
                    self.assertIs(radar.fetch(radar.Map(*radar.NARITA, 40), last), last)

    def test_a_coastline_that_leaves_the_map_is_not_joined_across_it(self):
        sys.path.insert(0, str(EXAMPLES))
        import radar

        with tempfile.TemporaryDirectory() as tmp:
            coast, _ = self.radar_files(tmp)
            lines = radar.coastline(coast, radar.Map(*radar.NARITA, 40))
        where = radar.Map(*radar.NARITA, 40)
        self.assertEqual(len(lines), 2)  # the line far away is left out
        self.assertIn(where.place(35.6, 150.0), lines[1])  # the second goes out to its far point and back, no shortcut
        with tempfile.TemporaryDirectory() as tmp:
            crossing = Path(tmp, "crossing.geojson")
            crossing.write_text('{"features": [{"geometry": {"type": "LineString", "coordinates": [[-0.2, 0], [0.2, 0]]}}]}')
            self.assertEqual(len(radar.coastline(crossing, radar.Map(0.0, 0.0, 5))), 1)  # both ends 12 nm out, through the middle
            self.assertEqual(radar.coastline(crossing, radar.Map(0.0, 180.0, 5)), [])  # on the far side of the world

    def test_the_radar_keeps_planes_in_the_air_and_moves_the_furthest_behind_first(self):
        import json

        sys.path.insert(0, str(EXAMPLES))
        import radar

        with tempfile.TemporaryDirectory() as tmp:
            _, data = self.radar_files(tmp)
            found = radar.planes(json.loads(data.read_text()), radar.Map(*radar.NARITA, 40))
        self.assertEqual({key: (plane.flight, plane.feet) for key, plane in found.items()}, {"a1": ("JAL25", 13625), "a6": ("JA01", 0)})
        self.assertEqual(found["a1"].track, 0)  # due north, not its heading
        for answer in (None, [], {"aircraft": None}, {"aircraft": {"a": 1}}, "text"):
            self.assertEqual(radar.planes(answer, radar.Map(*radar.NARITA, 40)), {})
        self.assertLess(radar.Map(0.0, 179.9, 40).miles(0.0, -179.9), 13)  # across the date line
        latest = {"a1": found["a1"]._replace(feet=9000)}
        self.assertEqual([plane.feet for plane in radar.roster(radar.Map(*radar.NARITA, 40), found, latest)], [0, 9000])
        where = radar.Map(*radar.NARITA, 40)
        shown = {"near": found["a1"], "far": found["a6"]}
        nudged = {"near": found["a1"]._replace(lat=found["a1"].lat + 0.001), "far": found["a6"]._replace(lat=found["a6"].lat + 0.02)}
        self.assertEqual(radar.stale(where, shown, nudged), "far")  # 0.02 degrees is 20 px, 0.001 is 1
        self.assertIsNone(radar.stale(where, shown, {**nudged, "far": found["a6"]}))  # 1 px is not worth an update
        self.assertEqual(radar.stale(where, shown, {"near": found["a1"]}), "far")  # gone from the sky
        self.assertEqual(radar.stale(where, {"near": found["a1"]}, {"near": found["a1"], "new": found["a6"]}), "new")

    def test_a_moving_plane_changes_only_the_map_around_it(self):
        import collections
        from types import SimpleNamespace

        from PIL import ImageChops

        sys.path.insert(0, str(EXAMPLES))
        import radar

        args, where = SimpleNamespace(font=None), radar.Map(*radar.NARITA, 40)
        plane = radar.Plane("a1", "JAL25", "B788", 35.9, 140.2, 13625, 320, 256)
        base = radar.basemap(args, where, [])
        trails = collections.defaultdict(collections.deque)
        before = radar.render(args, base, where, {"a1": plane}, trails, [plane], "18:20")
        trails["a1"].append(where.place(plane.lat, plane.lon))
        after = radar.render(args, base, where, {"a1": plane._replace(lon=140.18)}, trails, [plane], "18:20")
        left, top, right, bottom = ImageChops.difference(before, after).getbbox()
        self.assertLess(right, radar.LIST_X)  # the list stays as it was
        self.assertLess((right - left) * (bottom - top), 200 * 100)
        east = plane._replace(lat=35.77, lon=141.21, flight="JAL12345")  # inside the ring, at its right edge
        drawn = radar.render(args, base, where, {"a1": east}, {}, [], "18:20")
        self.assertLess(ImageChops.difference(base, drawn).crop((0, 0, radar.LIST_X - 20, 1404)).getbbox()[2], radar.LIST_X - 20)
        self.assertIsNone(ImageChops.difference(base, drawn).crop((radar.LIST_X - 20, 170, 1872, 1404)).getbbox())

    def test_a_seconds_tick_changes_only_the_seconds(self):
        from datetime import datetime
        from types import SimpleNamespace

        from PIL import ImageChops

        sys.path.insert(0, str(EXAMPLES))
        import clock

        args = SimpleNamespace(seconds=True, font=None)
        pictures = [clock.render(args, datetime(2026, 12, 7, 10, 51, second)) for second in range(30, 41)]
        line = ImageChops.invert(pictures[0]).getbbox()
        for second, (before, after) in enumerate(zip(pictures, pictures[1:]), start=30):
            with self.subTest(second=second):
                box = ImageChops.difference(before, after).getbbox()
                digits = 2 if second == 39 else 1  # 10:51:39 to :40 changes both seconds digits
                self.assertLess(box[2] - box[0], (line[2] - line[0]) * digits / 6)

    def test_a_line_separator_in_a_notification_keeps_the_queue_readable(self):
        import json

        sys.path.insert(0, str(EXAMPLES))
        import dashboard

        with tempfile.TemporaryDirectory() as tmp:
            notes = Path(tmp, "notes.jsonl")
            self.run_demo("notify.py", "a", "line one\u2028line two", "--notes", str(notes))
            note, count = dashboard.latest(notes)
        self.assertEqual(note["body"], "line one\u2028line two")
        self.assertEqual(count, 1)

    def test_dashboard_latest_skips_corrupt_jsonl_lines_and_handles_missing_file(self):
        sys.path.insert(0, str(EXAMPLES))
        import dashboard

        with tempfile.TemporaryDirectory() as tmp:
            notes = Path(tmp, "notes.jsonl")
            self.assertEqual(dashboard.latest(notes), (None, 0))
            today = __import__("datetime").datetime.now().date().isoformat()
            notes.write_text(
                f'{{"time": "{today}T09:00:00", "title": "ok", "body": "fine"}}\n'
                '{"time": "truncated\n'
                '{"missing_title": true}\n',
                encoding="utf-8",
            )
            note, count = dashboard.latest(notes)
        self.assertEqual(note["title"], "ok")
        self.assertEqual(count, 1)

    def test_progress_needs_a_step(self):
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            self.run_demo("progress.py", "--steps", "0", "--preview", "unused.png")
        self.assertIn("--steps must be at least 1", caught.exception.stderr)

    def test_a_demo_without_a_frame_or_preview_stops(self):
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            self.run_demo("clock.py")
        self.assertIn("--host and --firmware are required", caught.exception.stderr)

    def test_radar_rejects_invalid_coordinates_and_radius_before_loading_data(self):
        for flag, value, error in (
                ("--center", "35.77", "--center is LAT,LON"),
                ("--center", "80,140", "--center must be between"),
                ("--center", "35.77,181", "--center must be between"),
                ("--radius", "251", "--radius from 5 to 250 nm"),
                ("--radius", "nan", "--radius from 5 to 250 nm"),
        ):
            with self.subTest(flag=flag, value=value), self.assertRaises(subprocess.CalledProcessError) as caught:
                self.run_demo("radar.py", flag, value, "--data", "unused.json", "--preview", "unused.png")
            self.assertEqual(caught.exception.returncode, 2)
            self.assertIn(error, caught.exception.stderr)

    def test_send_reports_a_successful_update_and_a_busy_frame(self):
        import contextlib
        import io
        from unittest import mock
        from PIL import Image

        sys.path.insert(0, str(EXAMPLES))
        from common import send
        from pixer import Pixer, PixerError, Update

        target = mock.create_autospec(Pixer, instance=True)
        target.show.side_effect = [Update("region", (0, 4, 8, 12), "3", 48), PixerError("frame busy")]
        image = Image.new("L", (1872, 1404))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertTrue(send(target, image, clean=True))
            self.assertFalse(send(target, image))
        self.assertEqual(target.show.call_args_list, [mock.call(image, clean=True), mock.call(image, clean=False)])
        self.assertEqual(out.getvalue(), "region at (0, 4, 8, 12): 48 bytes\n")
        self.assertEqual(err.getvalue(), "not shown: frame busy\n")

    def test_radar_coastline_downloads_atomically_and_enforces_size_limit(self):
        import io
        import unittest.mock

        sys.path.insert(0, str(EXAMPLES))
        import radar

        geojson = b'{"type":"FeatureCollection","features":[{"type":"Feature","geometry":{"type":"LineString","coordinates":[[140.39,35.77],[140.40,35.78]]}}]}'
        where = radar.Map(*radar.NARITA, 40.0)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "coast.geojson"
            resp = unittest.mock.MagicMock()
            resp.__enter__.return_value = io.BytesIO(geojson)
            with unittest.mock.patch.object(radar.urllib.request, "urlopen", return_value=resp), \
                    unittest.mock.patch("sys.stdout", io.StringIO()):
                lines = radar.coastline(target, where)
            self.assertEqual(len(lines), 1)
            self.assertTrue(target.is_file())
            self.assertEqual(list(Path(tmp).glob("*.part")), [])

            oversized = Path(tmp) / "huge.geojson"
            big_resp = unittest.mock.MagicMock()
            big_resp.__enter__.return_value = io.BytesIO(b"x" * 20)
            with unittest.mock.patch.object(radar, "COAST_MAX_BYTES", 10), \
                    unittest.mock.patch.object(radar.urllib.request, "urlopen", return_value=big_resp), \
                    unittest.mock.patch("sys.stdout", io.StringIO()), \
                    self.assertRaises(ValueError):
                radar.coastline(oversized, where)
            self.assertFalse(oversized.exists())
            self.assertEqual(list(Path(tmp).glob("*.part")), [])


if __name__ == "__main__":
    unittest.main()
