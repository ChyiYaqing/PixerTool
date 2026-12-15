"""Unit tests for switchable e-ink application pages in internal.ui.pages."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple, Optional

import pixer_upload
from internal.data import IndoorAir
from internal.ui.pages import (
    DashboardPage,
    Page,
    PageSpec,
    SchedulePage,
    StatusPage,
    create_pages,
)
from internal.ui.pages.dashboard import (
    RECT_CLOCK as DASH_RECT_CLOCK,
    RECT_LIVE as DASH_RECT_LIVE,
    RECT_LOWER as DASH_RECT_LOWER,
    RECT_WEATHER as DASH_RECT_WEATHER,
)
from internal.ui.pages.schedule import (
    RECT_BODY as SCHED_RECT_BODY,
    RECT_PROGRESS as SCHED_RECT_PROGRESS,
)
from internal.ui.pages.status import (
    RECT_LIVE as STAT_RECT_LIVE,
    RECT_TELEMETRY as STAT_RECT_TELEMETRY,
    RECT_WEATHER as STAT_RECT_WEATHER,
)
from pixer.hal import FRAME_BYTES, PANEL_HEIGHT, PANEL_WIDTH, ROW_STRIDE, Rect, SimRenderer


class _Todo(NamedTuple):
    time_str: str
    title: str
    done: bool
    tag: str = ""


class _Weather(NamedTuple):
    location: str
    condition: str
    icon: str
    temp_c: float
    high_c: float
    low_c: float
    humidity: int
    wind_kmh: float


class _System(NamedTuple):
    battery_pct: int
    wifi_ssid: str
    wifi_rssi_dbm: int
    cpu_pct: float
    mem_pct: float
    uptime_str: str
    firmware: str
    sync_age_sec: int
    stale: bool


class _State(NamedTuple):
    timestamp_iso: str
    time_hm: str
    date_str: str
    weekday: str
    headline: str
    todos: tuple[_Todo, ...]
    weather: _Weather
    system: _System
    revision: int
    indoor_air: Optional[IndoorAir] = None


def _sample_state() -> _State:
    return _State(
        timestamp_iso="2026-12-09T09:30:00Z",
        time_hm="09:30",
        date_str="2026-12-09",
        weekday="Wednesday",
        headline="Morning standup at 10:00 and e-ink firmware partial refresh review.",
        todos=(
            _Todo("08:30", "Check morning build metrics", True, "OPS"),
            _Todo("10:00", "Product architecture sync", False, "TEAM"),
            _Todo("13:30", "Verify partial refresh alignment", False, "HW"),
            _Todo("16:00", "Publish release notes", False, "DOCS"),
        ),
        weather=_Weather(
            location="San Francisco",
            condition="Partly Cloudy",
            icon="cloud",
            temp_c=18.5,
            high_c=21.0,
            low_c=13.0,
            humidity=62,
            wind_kmh=14.5,
        ),
        system=_System(
            battery_pct=86,
            wifi_ssid="Studio-5G",
            wifi_rssi_dbm=-54,
            cpu_pct=23.4,
            mem_pct=48.2,
            uptime_str="4d 06h 12m",
            firmware="partial-v2.1",
            sync_age_sec=14,
            stale=False,
        ),
        revision=1,
    )


def _diff_pixel_bbox(buf_a: bytes, buf_b: bytes) -> Optional[tuple[int, int, int, int]]:
    """Return inclusive (min_x, min_y, max_x, max_y) of differing 4-bit pixels, or None."""
    if buf_a == buf_b:
        return None
    min_x = PANEL_WIDTH
    min_y = PANEL_HEIGHT
    max_x = -1
    max_y = -1
    mv_a = memoryview(buf_a)
    mv_b = memoryview(buf_b)
    for y in range(PANEL_HEIGHT):
        row_start = y * ROW_STRIDE
        row_end = row_start + ROW_STRIDE
        row_a = mv_a[row_start:row_end]
        row_b = mv_b[row_start:row_end]
        if row_a == row_b:
            continue
        if y < min_y:
            min_y = y
        if y > max_y:
            max_y = y
        for bx in range(ROW_STRIDE):
            diff = row_a[bx] ^ row_b[bx]
            if not diff:
                continue
            px_left = bx * 2
            if diff & 0x0F:
                if px_left < min_x:
                    min_x = px_left
                if px_left > max_x:
                    max_x = px_left
            if diff & 0xF0:
                px_right = px_left + 1
                if px_right < min_x:
                    min_x = px_right
                if px_right > max_x:
                    max_x = px_right
    if max_x < 0:
        return None
    return (min_x, min_y, max_x, max_y)


class TestUiPages(unittest.TestCase):
    def _assert_rect_covers_diff(self, page: Page, prev: _State, nxt: _State, expected_rect: Rect) -> None:
        rect = page.dirty_rect(prev, nxt)
        self.assertEqual(rect, expected_rect)
        self.assertIn(rect, page.spec.partial_rects)

        buf_prev = page.render(prev)
        buf_next = page.render(nxt)
        self.assertEqual(len(buf_prev), FRAME_BYTES)
        self.assertEqual(len(buf_next), FRAME_BYTES)

        bbox = _diff_pixel_bbox(buf_prev, buf_next)
        self.assertIsNotNone(bbox, f"Expected visible pixel change on {page.spec.page_id}")
        assert bbox is not None
        min_x, min_y, max_x, max_y = bbox
        self.assertGreaterEqual(min_x, rect.x, f"Changed pixel x={min_x} < rect.x={rect.x}")
        self.assertGreaterEqual(min_y, rect.y, f"Changed pixel y={min_y} < rect.y={rect.y}")
        self.assertLess(max_x, rect.x + rect.width, f"Changed pixel x={max_x} >= rect right")
        self.assertLess(max_y, rect.y + rect.height, f"Changed pixel y={max_y} >= rect bottom")

        # Prove partial flush in SimRenderer yields the exact full target framebuffer
        with tempfile.TemporaryDirectory() as tmp:
            sim = SimRenderer(output_dir=Path(tmp))
            sim.Init()
            try:
                r_full = sim.FlushFull(buf_prev)
                self.assertEqual(r_full.mode, "full")
                r_part = sim.FlushPartial(buf_next, rect)
                self.assertEqual(r_part.mode, "partial")
                self.assertFalse(r_part.degraded)
                self.assertEqual(r_part.region, rect)
                self.assertEqual(sim.vram, buf_next)
            finally:
                sim.Close()

    def test_create_pages_and_specs(self) -> None:
        pages = create_pages()
        self.assertEqual(len(pages), 3)
        self.assertIsInstance(pages[0], DashboardPage)
        self.assertIsInstance(pages[1], SchedulePage)
        self.assertIsInstance(pages[2], StatusPage)

        expected = (
            ("dashboard", 6),
            ("schedule", 5),
            ("status", 4),
        )
        for page, (pid, full_every) in zip(pages, expected):
            self.assertIsInstance(page, Page)
            self.assertIsInstance(page.spec, PageSpec)
            self.assertEqual(page.spec.page_id, pid)
            self.assertEqual(page.spec.full_refresh_every, full_every)
            self.assertGreater(len(page.spec.partial_rects), 0)
            for rect in page.spec.partial_rects:
                self.assertIsInstance(rect, Rect)
                aligned = pixer_upload.panel_region(rect, PANEL_WIDTH, PANEL_HEIGHT)
                self.assertEqual(aligned, rect, f"Non-aligned partial_rect {rect} on {pid}")

    def test_render_exact_frame_bytes_and_distinct_pages(self) -> None:
        state = _sample_state()
        frames = []
        for page in create_pages():
            buf = page.render(state)
            self.assertIsInstance(buf, bytes)
            self.assertEqual(len(buf), FRAME_BYTES)
            # Must contain both ink and white paper
            self.assertNotEqual(buf, b"\xff" * FRAME_BYTES)
            self.assertNotEqual(buf, b"\x00" * FRAME_BYTES)
            frames.append(buf)
        self.assertNotEqual(frames[0], frames[1])
        self.assertNotEqual(frames[1], frames[2])
        self.assertNotEqual(frames[0], frames[2])

    def test_dashboard_dirty_rects_strict_coverage(self) -> None:
        page = DashboardPage()
        base = _sample_state()

        self.assertIsNone(page.dirty_rect(None, base))
        self.assertIsNone(page.dirty_rect(base, base))

        # 1. Clock-only update
        s_clock = base._replace(time_hm="09:35")
        self._assert_rect_covers_diff(page, base, s_clock, DASH_RECT_CLOCK)

        # 2. Weather-only update
        s_weather = base._replace(weather=base.weather._replace(temp_c=20.0, icon="sun", condition="Sunny"))
        self._assert_rect_covers_diff(page, base, s_weather, DASH_RECT_WEATHER)

        # 3. Lower-only update (headline / todos / system)
        s_lower = base._replace(
            headline="Afternoon demo ready.",
            system=base.system._replace(battery_pct=82, stale=True, sync_age_sec=185),
            revision=2,
        )
        self._assert_rect_covers_diff(page, base, s_lower, DASH_RECT_LOWER)

        # 4. Multi-zone update (clock + weather + system + todos)
        s_multi = base._replace(
            time_hm="09:42",
            weather=base.weather._replace(temp_c=19.2),
            todos=(
                _Todo("08:30", "Check morning build metrics", True, "OPS"),
                _Todo("10:00", "Product architecture sync", True, "TEAM"),
            ),
            system=base.system._replace(battery_pct=84, sync_age_sec=45),
            revision=3,
        )
        self._assert_rect_covers_diff(page, base, s_multi, DASH_RECT_LIVE)

    def test_schedule_dirty_rects_strict_coverage(self) -> None:
        page = SchedulePage()
        base = _sample_state()

        self.assertIsNone(page.dirty_rect(None, base))
        self.assertIsNone(page.dirty_rect(base, base))

        # Unrelated weather/system update should report None and identical frame
        s_unrelated = base._replace(weather=base.weather._replace(temp_c=25.0))
        self.assertIsNone(page.dirty_rect(base, s_unrelated))
        self.assertEqual(page.render(base), page.render(s_unrelated))

        # Clock-only update stays within top progress header card
        s_clock = base._replace(time_hm="10:05")
        self._assert_rect_covers_diff(page, base, s_clock, SCHED_RECT_PROGRESS)

        # Todo update updates both progress bar and todo list within RECT_BODY
        s_todos = base._replace(
            todos=(
                _Todo("08:30", "Check morning build metrics", True, "OPS"),
                _Todo("10:00", "Product architecture sync", True, "TEAM"),
                _Todo("13:30", "Verify partial refresh alignment", False, "HW"),
                _Todo("16:00", "Publish release notes", False, "DOCS"),
            )
        )
        self._assert_rect_covers_diff(page, base, s_todos, SCHED_RECT_BODY)

    def test_status_dirty_rects_and_stale_badge(self) -> None:
        page = StatusPage()
        base = _sample_state()

        self.assertIsNone(page.dirty_rect(None, base))
        self.assertIsNone(page.dirty_rect(base, base))

        # Unrelated todos/headline update should report None and identical frame
        s_unrelated = base._replace(headline="Different headline", todos=())
        self.assertIsNone(page.dirty_rect(base, s_unrelated))
        self.assertEqual(page.render(base), page.render(s_unrelated))

        # Weather-only update stays strictly in RECT_WEATHER
        s_weather = base._replace(
            weather=base.weather._replace(temp_c=16.0, icon="rain", condition="Light Rain", wind_kmh=22.4)
        )
        self._assert_rect_covers_diff(page, base, s_weather, STAT_RECT_WEATHER)

        # Telemetry + STALE/CACHED warning transition stays strictly in RECT_TELEMETRY
        s_stale = base._replace(
            system=base.system._replace(
                battery_pct=41,
                cpu_pct=68.5,
                mem_pct=74.0,
                sync_age_sec=620,
                stale=True,
            )
        )
        self._assert_rect_covers_diff(page, base, s_stale, STAT_RECT_TELEMETRY)

        # Combined weather + system update stays strictly in RECT_LIVE
        s_both = base._replace(
            weather=base.weather._replace(humidity=80),
            system=base.system._replace(cpu_pct=55.0),
        )
        self._assert_rect_covers_diff(page, base, s_both, STAT_RECT_LIVE)

    def test_status_sensor_updates_stay_in_telemetry_region(self) -> None:
        page = StatusPage()
        base = _sample_state()
        air = IndoorAir(894, 21.5, 37.7, 15, 11, 366)
        active = base._replace(indoor_air=air)
        self._assert_rect_covers_diff(page, base, active, STAT_RECT_TELEMETRY)
        self._assert_rect_covers_diff(page, active, base._replace(indoor_air=IndoorAir()), STAT_RECT_TELEMETRY)
        for field in air._fields:
            missing = active._replace(indoor_air=air._replace(**{field: None}))
            self.assertEqual(page.dirty_rect(active, missing), STAT_RECT_TELEMETRY)
            self.assertNotEqual(page.render(active), page.render(missing))

    def test_edge_cases_long_text_and_overflow_todos(self) -> None:
        many_todos = tuple(
            _Todo(f"{8 + i:02d}:00", f"Very long task title number {i} with extra details that must truncate cleanly", i % 2 == 0, f"TAG{i}")
            for i in range(12)
        )
        edge = _sample_state()._replace(
            headline="An extraordinarily long briefing headline that spans well beyond a single card line to test clean wrapping and truncation without overflow.",
            todos=many_todos,
            weather=_sample_state().weather._replace(
                location="Super Long Municipality Name Metropolitan Area",
                condition="Heavy Thunderstorms & Gusty Winds",
                icon="unknown_icon_token",
            ),
            system=_sample_state().system._replace(
                battery_pct=0,
                wifi_ssid="VeryLongEnterpriseNetworkSSID-5GHz-Guest",
                cpu_pct=100.0,
                mem_pct=99.9,
                sync_age_sec=7325,
                stale=True,
            ),
        )
        empty_todos = edge._replace(todos=())

        for state in (edge, empty_todos):
            for page in create_pages():
                buf = page.render(state)
                self.assertEqual(len(buf), FRAME_BYTES)


if __name__ == "__main__":
    unittest.main()
