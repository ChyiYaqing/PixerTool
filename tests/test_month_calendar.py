"""Render the Month Calendar through the same isolated worker as Pixer Hub."""

from datetime import datetime
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pixer.hub import RenderError, load_manifest, run_app_render
from pixer.render import FRAME_BYTES, PANEL_HEIGHT, PANEL_WIDTH
from pixer_upload import unpack_4bit


APP = Path(__file__).resolve().parents[1] / "hub" / "apps" / "month-calendar"


def render(instant, **options):
    return run_app_render(
        APP, load_manifest(APP), preview=True,
        now=datetime.fromisoformat(instant), config_overrides=options,
    )


class MonthCalendarTests(unittest.TestCase):
    def test_today_moves_with_grid_and_week_start(self):
        # Only today's disc should fill over half of a 100px square in a cell.
        for day, start, rows, expected in (
            ("2021-02-28", "monday", 4, (3, 6)),
            ("2024-02-29", "monday", 5, (4, 3)),
            ("2026-08-31", "sunday", 6, (5, 1)),
            ("2026-08-31", "monday", 6, (5, 0)),
        ):
            with self.subTest(day=day, start=start):
                frame = render(day + "T12:00:00+00:00", week_start=start)
                self.assertEqual(len(frame), FRAME_BYTES)
                pixels = unpack_4bit(frame, PANEL_WIDTH, PANEL_HEIGHT)
                marked = []
                for r in range(rows):
                    cy = 486 + round((r + 0.5) * 870 / rows)
                    for c in range(7):
                        cx = 192 + c * 248
                        ink = sum(pixels.count(b"\x00", y * PANEL_WIDTH + cx - 50, y * PANEL_WIDTH + cx + 50)
                                  for y in range(cy - 50, cy + 50))
                        if ink > 5000:
                            marked.append((r, c))
                self.assertEqual(marked, [expected])

    def test_local_midnight_advances_year(self):
        try:
            ZoneInfo("Asia/Shanghai")
        except ZoneInfoNotFoundError:
            self.skipTest("system time zone database unavailable")
        local = render("2026-12-31T16:00:00+00:00", timezone="Asia/Shanghai", language="zh")
        self.assertTrue(local == render("2027-01-01T00:00:00+00:00", language="zh"))
        self.assertTrue(local != render("2026-12-31T15:59:00+00:00", timezone="Asia/Shanghai", language="zh"))

    def test_unsupported_options_are_rejected(self):
        for key, value in (("week_start", "tuesday"), ("language", "xx"), ("timezone", "Invalid/Zone")):
            with self.subTest(option=key), self.assertRaisesRegex(RenderError, value if key == "timezone" else key):
                render("2026-06-01T00:00:00+00:00", **{key: value})
