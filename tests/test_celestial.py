import math
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
for _p in (str(ROOT), str(EXAMPLES)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import celestial  # noqa: E402
import pixer  # noqa: E402
import pixer_upload  # noqa: E402


class EphemerisTests(unittest.TestCase):
    def test_reference_new_and_full_moons(self):
        new_moon = celestial.lunar_ephemeris(
            celestial.julian_day(datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc))
        )
        self.assertLess(new_moon.illumination, 0.02)
        self.assertEqual(new_moon.phase_name_zh, "新月")
        self.assertEqual(new_moon.phase_name_en, "New Moon")
        self.assertTrue(355_000.0 <= new_moon.distance_km <= 407_000.0)

        full_moon = celestial.lunar_ephemeris(
            celestial.julian_day(datetime(2024, 3, 25, 7, 0, tzinfo=timezone.utc))
        )
        self.assertGreater(full_moon.illumination, 0.97)
        self.assertEqual(full_moon.phase_name_zh, "满月")
        self.assertEqual(full_moon.phase_name_en, "Full Moon")
        self.assertAlmostEqual(full_moon.phase, 0.5, delta=0.02)

    def test_reference_solar_terms_match_equinoxes_and_solstices(self):
        cases = (
            (datetime(2024, 3, 20, 3, 6, tzinfo=timezone.utc), "春分", "Vernal Equinox", "清明"),
            (datetime(2024, 6, 20, 20, 51, tzinfo=timezone.utc), "夏至", "Summer Solstice", "小暑"),
            (datetime(2024, 12, 21, 9, 20, tzinfo=timezone.utc), "冬至", "Winter Solstice", "小寒"),
        )
        for dt, zh, en, next_zh in cases:
            with self.subTest(dt=dt.isoformat()):
                term = celestial.solar_term_for(dt)
                self.assertEqual(term.current_zh, zh)
                self.assertEqual(term.current_en, en)
                self.assertEqual(term.next_zh, next_zh)
                self.assertGreaterEqual(term.days_to_next, 14)
                self.assertLessEqual(term.days_to_next, 17)

    def test_tokyo_solstice_sunrise_and_sunset_accuracy(self):
        jst = timezone(timedelta(hours=9))
        tokyo = celestial.make_observer("TOKYO", 35.6762, 139.6503)

        winter = celestial.compute_solar_day(datetime(2024, 12, 21, 12, 0, tzinfo=jst), tokyo)
        self.assertIsNotNone(winter.sunrise)
        self.assertIsNotNone(winter.sunset)
        self.assertEqual(len(winter.samples), 97)
        self.assertEqual(winter.samples[0][0], 0.0)
        self.assertEqual(winter.samples[-1][0], 24.0)
        winter_sr = winter.sunrise.hour * 60 + winter.sunrise.minute + winter.sunrise.second / 60.0
        winter_ss = winter.sunset.hour * 60 + winter.sunset.minute + winter.sunset.second / 60.0
        self.assertAlmostEqual(winter_sr, 6 * 60 + 47, delta=5.0)
        self.assertAlmostEqual(winter_ss, 16 * 60 + 32, delta=5.0)

        summer = celestial.compute_solar_day(datetime(2024, 6, 21, 12, 0, tzinfo=jst), tokyo)
        self.assertIsNotNone(summer.sunrise)
        self.assertIsNotNone(summer.sunset)
        summer_sr = summer.sunrise.hour * 60 + summer.sunrise.minute + summer.sunrise.second / 60.0
        summer_ss = summer.sunset.hour * 60 + summer.sunset.minute + summer.sunset.second / 60.0
        self.assertAlmostEqual(summer_sr, 4 * 60 + 25, delta=5.0)
        self.assertAlmostEqual(summer_ss, 19 * 60 + 0, delta=5.0)
        self.assertGreater(summer.daylight_minutes, winter.daylight_minutes + 250.0)

    def test_polar_day_and_polar_night_handling(self):
        longyearbyen = celestial.make_observer("LONGYEARBYEN", 78.22, 15.65)
        polar_day = celestial.compute_solar_day(
            datetime(2024, 6, 21, 12, 0, tzinfo=timezone(timedelta(hours=2))),
            longyearbyen,
        )
        self.assertIsNone(polar_day.sunrise)
        self.assertIsNone(polar_day.sunset)
        self.assertEqual(polar_day.daylight_minutes, 1440.0)

        polar_night = celestial.compute_solar_day(
            datetime(2024, 12, 21, 12, 0, tzinfo=timezone(timedelta(hours=1))),
            longyearbyen,
        )
        self.assertIsNone(polar_night.sunrise)
        self.assertIsNone(polar_night.sunset)
        self.assertEqual(polar_night.daylight_minutes, 0.0)

    def test_invalid_observer_coordinates_raise_value_error(self):
        for bad_lat, bad_lon in (
            (91.0, 0.0),
            (-90.1, 0.0),
            (0.0, 180.5),
            (0.0, -181.0),
            (float("nan"), 139.0),
            (35.0, float("inf")),
            (True, 0.0),
        ):
            with self.subTest(lat=bad_lat, lon=bad_lon):
                with self.assertRaises(ValueError):
                    celestial.make_observer("BAD", bad_lat, bad_lon)

    def test_seven_day_strip_centers_today_at_index_one(self):
        jst = timezone(timedelta(hours=9))
        tokyo = celestial.make_observer("TOKYO", 35.6762, 139.6503)
        dt = datetime(2026, 12, 8, 21, 30, tzinfo=jst)
        snap = celestial.compute_snapshot(dt, tokyo)

        self.assertEqual(len(snap.week), 7)
        self.assertEqual([item.is_today for item in snap.week], [False, True, False, False, False, False, False])
        self.assertEqual(snap.week[0].day, date(2026, 12, 7))
        self.assertEqual(snap.week[1].day, date(2026, 12, 8))
        self.assertEqual(snap.week[-1].day, date(2026, 12, 13))
        for item in snap.week:
            self.assertTrue(0.0 <= item.phase < 1.0)
            self.assertTrue(0.0 <= item.illumination <= 1.0)
            self.assertTrue(math.isfinite(item.illumination))


@unittest.skipUnless(celestial.HAS_PIL, "needs Pillow")
class RenderAndLocalityTests(unittest.TestCase):
    def setUp(self):
        self.jst = timezone(timedelta(hours=9))
        self.tokyo = celestial.make_observer("TOKYO", 35.6762, 139.6503)

    def test_render_celestial_returns_panel_sized_grayscale_with_tonal_range(self):
        img = celestial.render_celestial(datetime(2026, 9, 26, 23, 30, tzinfo=self.jst), self.tokyo)
        self.assertEqual(img.size, (1872, 1404))
        self.assertEqual(img.mode, "L")
        lo, hi = img.getextrema()
        self.assertLessEqual(lo, 15)
        self.assertGreaterEqual(hi, 250)

    def test_simulate_eink_restricts_pixels_to_16_bayer_levels(self):
        img = celestial.render_celestial(datetime(2026, 6, 22, 12, 0, tzinfo=self.jst), self.tokyo)
        eink = celestial.simulate_eink(img, "bayer")
        self.assertEqual(eink.size, (1872, 1404))
        self.assertEqual(eink.mode, "L")
        palette = set(eink.tobytes())
        allowed = {level * 17 for level in range(16)}
        self.assertTrue(palette.issubset(allowed))
        self.assertGreaterEqual(len(palette), 8)

    def test_lunar_disc_uses_full_eink_dynamic_range_across_full_and_new_moon(self):
        r = 120
        dim = r * 2
        inside = [y * dim + x for y in range(dim) for x in range(dim) if (x - r) ** 2 + (y - r) ** 2 < (r - 8) ** 2]

        full_q = pixer_upload.quantize_gray(celestial.render_moon_disc(0.5, r, bg_gray=0).tobytes(), dim, dim, "bayer")
        full_levels = [full_q[i] for i in inside]
        self.assertGreaterEqual(max(full_levels), 14)
        self.assertGreaterEqual(max(full_levels) - min(full_levels), 7)

        new_q = pixer_upload.quantize_gray(celestial.render_moon_disc(0.0, r, bg_gray=0).tobytes(), dim, dim, "bayer")
        new_levels = [new_q[i] for i in inside]
        self.assertGreaterEqual(max(new_levels), 4)
        self.assertGreaterEqual(min(new_levels), 2)

    def test_consecutive_minutes_keep_left_plate_byte_identical_under_bayer(self):
        t0 = datetime(2026, 12, 8, 12, 0, tzinfo=self.jst)
        t1 = datetime(2026, 12, 8, 12, 1, tzinfo=self.jst)
        img0 = celestial.render_celestial(t0, self.tokyo)
        img1 = celestial.render_celestial(t1, self.tokyo)

        w, h = celestial.SIZE
        packed0 = pixer_upload.pack_4bit(
            pixer_upload.quantize_gray(pixer_upload.neutral_gray(img0.tobytes(), rounded=True), w, h, "bayer"),
            w,
            h,
        )
        packed1 = pixer_upload.pack_4bit(
            pixer_upload.quantize_gray(pixer_upload.neutral_gray(img1.tobytes(), rounded=True), w, h, "bayer"),
            w,
            h,
        )

        box = pixer.changed_box(packed0, packed1)
        self.assertIsNotNone(box)
        self.assertGreaterEqual(box.x, 1080)
        area_ratio = (box.width * box.height) / float(w * h)
        self.assertLess(area_ratio, 0.30)

        planned = pixer.plan(packed0, packed1, firmware="partial")
        self.assertEqual(planned.kind, "region")
        self.assertEqual(planned.waveform, pixer.FAST)
        self.assertIsNotNone(planned.region)
        self.assertGreaterEqual(planned.region.x, 1080)

    def test_cli_offline_preview_eink_and_contact_sheet(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            preview_path = Path(tmp, "preview.png")
            eink_path = Path(tmp, "eink.png")
            sheet_path = Path(tmp, "sheet.png")
            subprocess.run(
                [
                    sys.executable,
                    str(EXAMPLES / "celestial.py"),
                    "--date",
                    "2026-12-08T21:30+09:00",
                    "--preview",
                    str(preview_path),
                    "--eink-preview",
                    str(eink_path),
                    "--contact-sheet",
                    str(sheet_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            for out in (preview_path, eink_path, sheet_path):
                self.assertTrue(out.is_file(), f"missing {out}")
                with Image.open(out) as opened:
                    self.assertEqual(opened.size, (1872, 1404))
                    self.assertEqual(opened.mode, "L")

    def test_cli_rejects_missing_font_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [
                    sys.executable,
                    str(EXAMPLES / "celestial.py"),
                    "--font",
                    str(Path(tmp, "missing.ttf")),
                    "--preview",
                    str(Path(tmp, "out.png")),
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("missing.ttf", result.stderr)

    def test_southern_hemisphere_and_z_suffix_parsing(self):
        moment = celestial._parse_moment("2026-09-26T12:30:00z")
        self.assertEqual(moment.tzinfo, timezone.utc)
        sydney = celestial.make_observer("SYDNEY", -33.8688, 151.2093)
        img = celestial.render_celestial(moment, sydney)
        self.assertEqual(img.size, (1872, 1404))
        self.assertEqual(img.mode, "L")


if __name__ == "__main__":
    unittest.main()
