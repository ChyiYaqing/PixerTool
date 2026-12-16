"""Unit, concurrency, and end-to-end tests for internal.app and cmd.pixer_app."""

from __future__ import annotations

import http.client
import importlib.util
import io
import json
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, NamedTuple, Optional
from unittest import mock

from internal.app import (
    AppController,
    AppRemoteServer,
    KeyEvent,
    TerminalKeyReader,
    dispatch_key_sequence,
    parse_key_sequence,
)
from internal.data import DataSyncService, FileStateCache, LocalSystemDataSource, MockDataSource
from internal.ui.pages import create_pages
from pixer.hal import (
    DisplayRenderer,
    FRAME_BYTES,
    FlushResult,
    LowBattery,
    PANEL_HEIGHT,
    PANEL_WIDTH,
    PixerRenderer,
    Rect,
    SimRenderer,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
CMD_SCRIPT = REPO_ROOT / "cmd" / "pixer_app.py"


class _FakeState(NamedTuple):
    rev: int
    clock: str
    full_change: bool = False


class _FakePageSpec(NamedTuple):
    page_id: str
    title: str
    partial_rects: tuple[Rect, ...]
    full_refresh_every: int


class _FakePage:
    def __init__(self, page_id: str, full_refresh_every: int = 3) -> None:
        self.partial_rect = Rect(0, 0, 256, 128)
        self.spec = _FakePageSpec(
            page_id=page_id,
            title=page_id.title(),
            partial_rects=(self.partial_rect,),
            full_refresh_every=full_refresh_every,
        )
        self.render_calls = 0

    def render(self, state: _FakeState) -> bytes:
        self.render_calls += 1
        fill = ((state.rev + hash(self.spec.page_id)) & 0x0F)
        byte = fill | (fill << 4)
        return bytes([byte]) * FRAME_BYTES

    def dirty_rect(self, prev_state: _FakeState, next_state: _FakeState) -> Optional[Rect]:
        if prev_state == next_state:
            return None
        if next_state.full_change:
            return None
        if prev_state.clock != next_state.clock or prev_state.rev != next_state.rev:
            return self.partial_rect
        return None


class _FakeDataSync:
    def __init__(self, states: list[_FakeState]) -> None:
        self._states = list(states)
        self._idx = 0
        self._lock = threading.Lock()
        self.stop_calls = 0

    def sync_once(self) -> _FakeState:
        with self._lock:
            state = self._states[min(self._idx, len(self._states) - 1)]
            self._idx += 1
            return state

    def current(self) -> _FakeState:
        with self._lock:
            return self._states[min(max(self._idx - 1, 0), len(self._states) - 1)]

    def stop(self) -> None:
        with self._lock:
            self.stop_calls += 1


class _RecordingRenderer(DisplayRenderer):
    """Fake DisplayRenderer that detects concurrent flush races."""

    def __init__(self, *, degrade_partial: bool = False, flush_delay: float = 0.0) -> None:
        self.init_calls = 0
        self.close_calls = 0
        self.degrade_partial = degrade_partial
        self.flush_delay = flush_delay
        self.calls: list[tuple[str, Optional[Rect]]] = []
        self.overlap_detected = False
        self._busy_lock = threading.Lock()
        self._initialized = False

    def Init(self) -> None:
        self.init_calls += 1
        self._initialized = True

    def Close(self) -> None:
        self.close_calls += 1
        self._initialized = False

    def Width(self) -> int:
        return PANEL_WIDTH

    def Height(self) -> int:
        return PANEL_HEIGHT

    def FlushFull(self, buffer: Any) -> FlushResult:
        if not self._busy_lock.acquire(blocking=False):
            self.overlap_detected = True
            self._busy_lock.acquire()
        try:
            assert len(buffer) == FRAME_BYTES
            if self.flush_delay > 0:
                time.sleep(self.flush_delay)
            self.calls.append(("full", None))
            return FlushResult("full", None, False, None, FRAME_BYTES, None)
        finally:
            self._busy_lock.release()

    def FlushPartial(self, buffer: Any, rect: Any) -> FlushResult:
        if not self._busy_lock.acquire(blocking=False):
            self.overlap_detected = True
            self._busy_lock.acquire()
        try:
            assert len(buffer) == FRAME_BYTES
            if self.flush_delay > 0:
                time.sleep(self.flush_delay)
            if self.degrade_partial:
                self.calls.append(("degraded_full", None))
                return FlushResult("full", None, True, "simulated degrade", FRAME_BYTES, None)
            region = Rect(*rect)
            self.calls.append(("partial", region))
            return FlushResult("partial", region, False, None, region.width * region.height // 2, None)
        finally:
            self._busy_lock.release()


class TestAppControllerUnit(unittest.TestCase):
    def _make_controller(
        self,
        *,
        full_refresh_every: int = 3,
        degrade_partial: bool = False,
    ) -> tuple[AppController, _RecordingRenderer, _FakeDataSync, list[_FakePage]]:
        pages = [
            _FakePage("dashboard", full_refresh_every=full_refresh_every),
            _FakePage("schedule", full_refresh_every=2),
            _FakePage("status", full_refresh_every=4),
        ]
        renderer = _RecordingRenderer(degrade_partial=degrade_partial)
        data_sync = _FakeDataSync(
            [_FakeState(i, f"09:0{i}") for i in range(1, 10)]
        )
        ctrl = AppController(renderer=renderer, pages=pages, data_sync=data_sync)
        return ctrl, renderer, data_sync, pages

    def test_empty_pages_rejected(self) -> None:
        renderer = _RecordingRenderer()
        sync = _FakeDataSync([_FakeState(1, "09:00")])
        with self.assertRaises(ValueError):
            AppController(renderer=renderer, pages=[], data_sync=sync)

    def test_rotation_uses_display_time_and_manual_navigation_resets_timer(self) -> None:
        _, renderer, sync, pages = self._make_controller()
        now = [0.0]
        ctrl = AppController(renderer, pages, sync, page_interval=10, monotonic_fn=lambda: now[0])
        ctrl.start()
        now[0] = 9
        ctrl.post_data_update(sync.sync_once())
        self.assertEqual(ctrl.step(0).mode, "partial")
        for timestamp, expected in ((10, 1), (20, 2), (30, 0)):
            now[0] = timestamp
            self.assertEqual(ctrl.step(0).mode, "full")
            self.assertEqual(ctrl.current_page_index, expected)

        now[0] = 39
        ctrl.post_goto_page(2)
        ctrl.step(0)
        now[0] = 40
        self.assertIsNone(ctrl.step(0))
        ctrl.post_key(KeyEvent.PREV_PAGE)
        ctrl.step(0)
        now[0] = 49
        self.assertIsNone(ctrl.step(0))
        now[0] = 50
        fresh = sync.sync_once()
        ctrl.post_data_update(fresh)
        self.assertEqual(ctrl.step(0).mode, "full")
        self.assertEqual(ctrl.current_page_index, 2)
        self.assertEqual(ctrl.last_state, fresh)
        now[0] = 100
        ctrl.post_key(KeyEvent.QUIT)
        self.assertIsNone(ctrl.step(0))
        self.assertEqual(ctrl.current_page_index, 2)
        ctrl.stop()

    def test_rotation_failure_waits_and_retries_without_skipping_page(self) -> None:
        _, renderer, sync, pages = self._make_controller()
        now = [0.0]
        ctrl = AppController(renderer, pages, sync, page_interval=5, monotonic_fn=lambda: now[0],
                             resilient_flushes=True)
        ctrl.start()
        original = ctrl.last_frame
        now[0] = 5
        with mock.patch.object(renderer, "FlushFull", side_effect=LowBattery(8, 15)) as flush:
            self.assertIsNone(ctrl.step(0))
            self.assertIsNone(ctrl.step(0))
            flush.assert_called_once()
        self.assertEqual(ctrl.current_page_index, 0)
        self.assertEqual(ctrl.last_frame, original)
        now[0] = 10
        self.assertEqual(ctrl.step(0).mode, "full")
        self.assertEqual(ctrl.current_page_index, 1)
        ctrl.stop()

    def test_rotation_disabled_and_invalid_intervals(self) -> None:
        _, renderer, sync, pages = self._make_controller()
        for interval in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                AppController(renderer, pages, sync, page_interval=interval)
        for interval, active_pages in ((0, pages), (5, pages[:1])):
            now = [0.0]
            ctrl = AppController(renderer, active_pages, sync, page_interval=interval, monotonic_fn=lambda: now[0])
            ctrl.start()
            now[0] = 9999
            self.assertIsNone(ctrl.step(0))
            ctrl.stop()

    def test_invalid_key_event_rejected(self) -> None:
        ctrl, _, _, _ = self._make_controller()
        with self.assertRaises(TypeError):
            ctrl.handle_key("next")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            ctrl.post_key("quit")  # type: ignore[arg-type]

    def test_start_and_idempotent_stop(self) -> None:
        ctrl, renderer, sync, _ = self._make_controller()
        res = ctrl.start()
        self.assertEqual(res.mode, "full")
        self.assertEqual(renderer.init_calls, 1)
        self.assertEqual(ctrl.current_page_index, 0)
        self.assertEqual(ctrl.partial_count, 0)
        self.assertEqual(ctrl.last_state, _FakeState(1, "09:01"))
        self.assertEqual(len(ctrl.history), 1)

        ctrl.stop()
        ctrl.stop()
        self.assertEqual(sync.stop_calls, 1)
        self.assertEqual(renderer.close_calls, 1)
        self.assertTrue(ctrl.is_stopping)

    def test_partial_to_full_rollover_counter(self) -> None:
        ctrl, renderer, _, _ = self._make_controller(full_refresh_every=3)
        ctrl.start()
        self.assertEqual(ctrl.partial_count, 0)

        # 3 partial refreshes allowed before forcing a FlushFull
        for expected_count in (1, 2, 3):
            res = ctrl.handle_data_update(_FakeState(expected_count + 1, f"09:0{expected_count + 1}"))
            assert res is not None
            self.assertEqual(res.mode, "partial")
            self.assertEqual(ctrl.partial_count, expected_count)

        # 4th update hits partial_count == full_refresh_every (3) -> FlushFull + reset to 0
        res4 = ctrl.handle_data_update(_FakeState(5, "09:05"))
        assert res4 is not None
        self.assertEqual(res4.mode, "full")
        self.assertEqual(ctrl.partial_count, 0)

        # Next update resumes partial refreshes from 1
        res5 = ctrl.handle_data_update(_FakeState(6, "09:06"))
        assert res5 is not None
        self.assertEqual(res5.mode, "partial")
        self.assertEqual(ctrl.partial_count, 1)

        modes = [r.mode for r in ctrl.history]
        self.assertEqual(modes, ["full", "partial", "partial", "partial", "full", "partial"])
        self.assertEqual(len(renderer.calls), 6)

    def test_noop_on_unchanged_state_and_full_on_dirty_none_change(self) -> None:
        ctrl, renderer, _, _ = self._make_controller(full_refresh_every=3)
        ctrl.start()
        same_state = ctrl.last_state
        assert same_state is not None

        noop = ctrl.handle_data_update(same_state)
        self.assertIsNone(noop)
        self.assertEqual(len(renderer.calls), 1)
        self.assertEqual(ctrl.partial_count, 0)

        # State changed but dirty_rect returned None -> must trigger FlushFull
        ctrl.handle_data_update(_FakeState(2, "09:02"))
        self.assertEqual(ctrl.partial_count, 1)
        full_res = ctrl.handle_data_update(_FakeState(3, "09:03", full_change=True))
        assert full_res is not None
        self.assertEqual(full_res.mode, "full")
        self.assertEqual(ctrl.partial_count, 0)

    def test_degraded_partial_resets_partial_count(self) -> None:
        ctrl, _, _, _ = self._make_controller(full_refresh_every=5, degrade_partial=True)
        ctrl.start()
        res = ctrl.handle_data_update(_FakeState(2, "09:02"))
        assert res is not None
        self.assertEqual(res.mode, "full")
        self.assertTrue(res.degraded)
        self.assertEqual(ctrl.partial_count, 0)

    def test_first_data_update_without_start_does_full_flush(self) -> None:
        ctrl, renderer, _, _ = self._make_controller()
        renderer.Init()
        res = ctrl.handle_data_update(_FakeState(10, "10:00"))
        assert res is not None
        self.assertEqual(res.mode, "full")
        self.assertEqual(ctrl.partial_count, 0)

    def test_key_navigation_wrap_and_refresh_full(self) -> None:
        ctrl, _, _, _ = self._make_controller(full_refresh_every=5)
        ctrl.start()
        ctrl.handle_data_update(_FakeState(2, "09:02"))
        self.assertEqual(ctrl.partial_count, 1)

        # NEXT_PAGE wraps 0 -> 1 -> 2 -> 0 and always flushes full with count 0
        for expected_idx in (1, 2, 0):
            res = ctrl.handle_key(KeyEvent.NEXT_PAGE)
            assert res is not None
            self.assertEqual(res.mode, "full")
            self.assertEqual(ctrl.current_page_index, expected_idx)
            self.assertEqual(ctrl.partial_count, 0)

        # PREV_PAGE wraps 0 -> 2 -> 1
        for expected_idx in (2, 1):
            res = ctrl.handle_key(KeyEvent.PREV_PAGE)
            assert res is not None
            self.assertEqual(res.mode, "full")
            self.assertEqual(ctrl.current_page_index, expected_idx)
            self.assertEqual(ctrl.partial_count, 0)

        # Partial on page 1, then REFRESH_FULL forces FlushFull and resets partial_count
        ctrl.handle_data_update(_FakeState(3, "09:03"))
        self.assertEqual(ctrl.partial_count, 1)
        refresh_res = ctrl.handle_key(KeyEvent.REFRESH_FULL)
        assert refresh_res is not None
        self.assertEqual(refresh_res.mode, "full")
        self.assertEqual(ctrl.current_page_index, 1)
        self.assertEqual(ctrl.partial_count, 0)

        # QUIT sets stop flag and does not flush
        before = len(ctrl.history)
        quit_res = ctrl.handle_key(KeyEvent.QUIT)
        self.assertIsNone(quit_res)
        self.assertTrue(ctrl.is_stopping)
        self.assertEqual(len(ctrl.history), before)

    def test_event_queue_step_and_run_loop(self) -> None:
        ctrl, _, _, _ = self._make_controller(full_refresh_every=3)
        ctrl.start()

        self.assertIsNone(ctrl.step(timeout=0.01))

        ctrl.post_data_update(_FakeState(2, "09:02"))
        ctrl.post_data_update(_FakeState(3, "09:03"))
        ctrl.post_key(KeyEvent.NEXT_PAGE)
        ctrl.post_key(KeyEvent.QUIT)

        loop_thread = threading.Thread(target=ctrl.run_loop, kwargs={"poll_timeout": 0.05})
        loop_thread.start()
        loop_thread.join(timeout=2.0)
        self.assertFalse(loop_thread.is_alive(), "run_loop did not exit on KeyEvent.QUIT")

        self.assertEqual(ctrl.current_page_index, 1)
        self.assertEqual([r.mode for r in ctrl.history], ["full", "partial", "partial", "full"])


class TestAppControllerConcurrency(unittest.TestCase):
    def test_multithreaded_concurrent_key_and_data_updates_no_races(self) -> None:
        pages = [
            _FakePage("dashboard", full_refresh_every=3),
            _FakePage("schedule", full_refresh_every=2),
            _FakePage("status", full_refresh_every=4),
        ]
        renderer = _RecordingRenderer(flush_delay=0.0005)
        sync = _FakeDataSync([_FakeState(0, "08:00")])
        ctrl = AppController(renderer=renderer, pages=pages, data_sync=sync)
        ctrl.start()

        errors: list[BaseException] = []
        loop_thread = threading.Thread(target=ctrl.run_loop, kwargs={"poll_timeout": 0.02})
        loop_thread.start()

        def data_worker(worker_id: int) -> None:
            try:
                for step in range(30):
                    state = _FakeState(worker_id * 100 + step, f"{worker_id:02d}:{step:02d}")
                    if step % 2 == 0:
                        ctrl.post_data_update(state)
                    else:
                        ctrl.handle_data_update(state)
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        def key_worker() -> None:
            key_seq = (KeyEvent.NEXT_PAGE, KeyEvent.PREV_PAGE, KeyEvent.REFRESH_FULL)
            try:
                for step in range(30):
                    ev = key_seq[step % len(key_seq)]
                    if step % 2 == 0:
                        ctrl.post_key(ev)
                    else:
                        ctrl.handle_key(ev)
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        def observer_worker() -> None:
            try:
                for _ in range(60):
                    idx = ctrl.current_page_index
                    self.assertIn(idx, (0, 1, 2))
                    cnt = ctrl.partial_count
                    self.assertGreaterEqual(cnt, 0)
                    _ = ctrl.history
                    time.sleep(0.0002)
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        threads = [
            threading.Thread(target=data_worker, args=(1,)),
            threading.Thread(target=data_worker, args=(2,)),
            threading.Thread(target=key_worker),
            threading.Thread(target=observer_worker),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)
            self.assertFalse(t.is_alive())

        ctrl.post_key(KeyEvent.QUIT)
        loop_thread.join(timeout=5.0)
        self.assertFalse(loop_thread.is_alive(), "run_loop did not stop cleanly")
        ctrl.stop()

        self.assertEqual(errors, [])
        self.assertFalse(renderer.overlap_detected, "concurrent overlapping renderer flushes detected")
        self.assertEqual(len(ctrl.history), len(renderer.calls))
        self.assertGreater(len(ctrl.history), 50)


def _read_png_ihdr(path: Path) -> tuple[int, int, int, int]:
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError(f"{path} is not a valid PNG")
    chunk_type = data[12:16]
    if chunk_type != b"IHDR":
        raise AssertionError(f"{path} missing IHDR chunk")
    width, height, bit_depth, color_type = struct.unpack(">IIBB", data[16:26])
    return width, height, bit_depth, color_type


class TestCliAndEndToEndSim(unittest.TestCase):
    def test_cli_sim_e2e_produces_expected_four_pngs(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pixer_e2e_") as tmp:
            out_dir = Path(tmp) / "sim_output"
            proc = subprocess.run(
                [sys.executable, str(CMD_SCRIPT), "--sim", "--sim-output", str(out_dir)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                msg=f"CLI failed:\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}",
            )

            expected_names = [
                "frame_001_full.png",
                "frame_002_partial.png",
                "frame_003_partial.png",
                "frame_004_full.png",
            ]
            actual_names = sorted(p.name for p in out_dir.iterdir() if p.suffix == ".png")
            self.assertEqual(actual_names, expected_names)

            raw_frames: list[bytes] = []
            for name in expected_names:
                png_path = out_dir / name
                self.assertGreater(png_path.stat().st_size, 0)
                width, height, bit_depth, color_type = _read_png_ihdr(png_path)
                self.assertEqual((width, height), (PANEL_WIDTH, PANEL_HEIGHT))
                self.assertEqual(bit_depth, 8)
                self.assertEqual(color_type, 0)
                raw_frames.append(png_path.read_bytes())

            # Every frame in the 4-step sequence must visibly change
            self.assertNotEqual(raw_frames[0], raw_frames[1])
            self.assertNotEqual(raw_frames[1], raw_frames[2])
            self.assertNotEqual(raw_frames[2], raw_frames[3])

            # Stdout should mention each PNG path
            for name in expected_names:
                self.assertIn(name, proc.stdout)

    def test_cli_renderer_dependency_injection_wiring(self) -> None:
        spec = importlib.util.spec_from_file_location("pixer_app_cli", CMD_SCRIPT)
        assert spec is not None and spec.loader is not None
        pixer_app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pixer_app)

        parser = pixer_app.build_parser()
        self.assertEqual(parser.parse_args(["--live"]).page_interval, 60)
        self.assertEqual(parser.parse_args(["--live", "--page-interval", "0"]).page_interval, 0)
        for value in ("-1", "nan", "inf"):
            with self.subTest(value=value), mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                pixer_app.main(["--sim", "--live", "--page-interval", value])

        openiot = importlib.import_module("hub.apps.indoor-air.openiot")
        with mock.patch.object(openiot, "fetch", return_value={"co2": 805}) as fetch:
            args = parser.parse_args(["--sim", "--sensor-host", "G2.local", "--no-live-weather"])
            source = pixer_app._create_data_source(args)
            self.assertEqual(source.fetch().indoor_air.co2, 805)
            fetch.assert_called_once_with("g2.local")
        with self.assertRaises(ValueError):
            pixer_app._create_data_source(parser.parse_args(["--sim", "--sensor-host", "example.com"]))

        sim_args = parser.parse_args(["--sim", "--sim-output", "/tmp/x", "--firmware", "partial"])
        sim_renderer = pixer_app._create_renderer(sim_args)
        self.assertIsInstance(sim_renderer, SimRenderer)

        hw_args = parser.parse_args(
            [
                "--host",
                "192.168.1.50",
                "--port",
                "6001",
                "--firmware",
                "waveform",
                "--probe",
                "--min-battery",
                "25",
                "--full-waveform",
                "2",
                "--partial-waveform",
                "3",
            ]
        )
        hw_renderer = pixer_app._create_renderer(hw_args)
        self.assertIsInstance(hw_renderer, PixerRenderer)
        assert isinstance(hw_renderer, PixerRenderer)
        self.assertEqual(hw_renderer.host, "192.168.1.50")
        self.assertEqual(hw_renderer.port, 6001)
        self.assertEqual(hw_renderer.firmware, "waveform")
        self.assertTrue(hw_renderer.probe)
        self.assertEqual(hw_renderer.min_battery, 25)
        self.assertEqual(hw_renderer.full_waveform, "2")
        self.assertEqual(hw_renderer.partial_waveform, "3")

        local_args = parser.parse_args(
            ["--host", "192.168.1.50", "--local-data", "--city", "Hangzhou"]
        )
        local_src = pixer_app._create_data_source(local_args, renderer=hw_renderer)
        self.assertIsInstance(local_src, LocalSystemDataSource)
        assert isinstance(local_src, LocalSystemDataSource)
        self.assertEqual(local_src.city, "Hangzhou")
        self.assertIsNotNone(local_src._weather_provider)

        offline_local_args = parser.parse_args(
            ["--sim", "--local-data", "--city", "Shanghai", "--no-live-weather"]
        )
        offline_local_src = pixer_app._create_data_source(offline_local_args)
        self.assertIsInstance(offline_local_src, LocalSystemDataSource)
        assert isinstance(offline_local_src, LocalSystemDataSource)
        self.assertEqual(offline_local_src.city, "Shanghai")
        self.assertIsNone(offline_local_src._weather_provider)

        sim_city_args = parser.parse_args(["--sim", "--city", "Tokyo"])
        sim_city_src = pixer_app._create_data_source(sim_city_args)
        self.assertIsInstance(sim_city_src, MockDataSource)
        assert isinstance(sim_city_src, MockDataSource)
        self.assertEqual(sim_city_src.city, "Tokyo")

        with mock.patch.object(pixer_app, "discover_pixer", return_value=["10.1.7.88"]) as disc:
            disc_args = parser.parse_args(["--discover", "--network", "10.1.7.0/24"])
            disc_renderer = pixer_app._create_renderer(disc_args)
        self.assertIsInstance(disc_renderer, PixerRenderer)
        assert isinstance(disc_renderer, PixerRenderer)
        self.assertEqual(disc_renderer.host, "10.1.7.88")
        disc.assert_called_once_with(network="10.1.7.0/24", port=6000)


class TestInteractiveAndResilienceExtensions(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pixer_ext_test_")
        self.cache = FileStateCache(Path(self._tmp.name) / "cache.json")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_goto_page_sync_now_and_time_based_full_refresh(self) -> None:
        now = [100.0]
        renderer = _RecordingRenderer()
        pages = [
            _FakePage("dashboard", full_refresh_every=10),
            _FakePage("schedule", full_refresh_every=10),
            _FakePage("status", full_refresh_every=10),
        ]
        sync = _FakeDataSync(
            [
                _FakeState(rev=1, clock="09:00"),
                _FakeState(rev=2, clock="09:01"),
                _FakeState(rev=3, clock="09:02"),
            ]
        )
        ctrl = AppController(
            renderer=renderer,
            pages=pages,
            data_sync=sync,  # type: ignore[arg-type]
            full_refresh_after=60.0,
            monotonic_fn=lambda: now[0],
        )
        ctrl.start()
        self.assertEqual(len(ctrl.last_frame or b""), FRAME_BYTES)

        res_goto = ctrl.handle_goto_page(2)
        self.assertEqual(res_goto.mode, "full")
        self.assertEqual(ctrl.current_page_index, 2)
        with self.assertRaises(IndexError):
            ctrl.handle_goto_page(5)
        with self.assertRaises(TypeError):
            ctrl.handle_goto_page(True)  # type: ignore[arg-type]

        now[0] = 120.0
        res_sync1 = ctrl.handle_key(KeyEvent.SYNC_NOW)
        self.assertIsNotNone(res_sync1)
        assert res_sync1 is not None
        self.assertEqual(res_sync1.mode, "partial")
        self.assertEqual(ctrl.partial_count, 1)

        now[0] = 200.0
        res_sync2 = ctrl.handle_key(KeyEvent.SYNC_NOW)
        self.assertIsNotNone(res_sync2)
        assert res_sync2 is not None
        self.assertEqual(res_sync2.mode, "full")
        self.assertEqual(ctrl.partial_count, 0)

        snap = ctrl.snapshot()
        self.assertEqual(snap["page_id"], "status")
        self.assertTrue(snap["has_frame"])
        ctrl.stop()

    def test_resilient_flushes_survive_low_battery_and_recover(self) -> None:
        class _FlakyRenderer(_RecordingRenderer):
            def __init__(self) -> None:
                super().__init__()
                self.fail_next = False

            def FlushPartial(self, buffer: Any, rect: Any) -> FlushResult:
                if self.fail_next:
                    self.fail_next = False
                    raise LowBattery(8, 20)
                return super().FlushPartial(buffer, rect)

        renderer = _FlakyRenderer()
        pages = [_FakePage("dashboard", full_refresh_every=5)]
        sync = _FakeDataSync(
            [
                _FakeState(rev=1, clock="09:00"),
                _FakeState(rev=2, clock="09:01"),
                _FakeState(rev=3, clock="09:02"),
            ]
        )
        seen_errors: list[Exception] = []
        ctrl = AppController(
            renderer=renderer,
            pages=pages,
            data_sync=sync,  # type: ignore[arg-type]
            resilient_flushes=True,
            on_flush_error=seen_errors.append,
        )
        ctrl.start()

        renderer.fail_next = True
        ctrl.post_data_update(sync.sync_once())
        res_failed = ctrl.step(timeout=1.0)
        self.assertIsNone(res_failed)
        self.assertEqual(len(seen_errors), 1)
        self.assertIsInstance(seen_errors[0], LowBattery)
        self.assertIsNotNone(ctrl.last_error)

        ctrl.post_data_update(sync.sync_once())
        res_ok = ctrl.step(timeout=1.0)
        self.assertIsNotNone(res_ok)
        self.assertIsNone(ctrl.last_error)
        ctrl.stop()

    def test_key_parser_and_terminal_key_reader_stream(self) -> None:
        self.assertEqual(parse_key_sequence("n"), KeyEvent.NEXT_PAGE)
        self.assertEqual(parse_key_sequence("\x1b[C"), KeyEvent.NEXT_PAGE)
        self.assertEqual(parse_key_sequence("p"), KeyEvent.PREV_PAGE)
        self.assertEqual(parse_key_sequence("\x1b[D"), KeyEvent.PREV_PAGE)
        self.assertEqual(parse_key_sequence("r"), KeyEvent.REFRESH_FULL)
        self.assertEqual(parse_key_sequence("s"), KeyEvent.SYNC_NOW)
        self.assertEqual(parse_key_sequence("2", page_count=3), ("goto", 1))
        self.assertIsNone(parse_key_sequence("9", page_count=3))
        self.assertEqual(parse_key_sequence("q"), KeyEvent.QUIT)
        self.assertEqual(parse_key_sequence("\x03"), KeyEvent.QUIT)

        renderer = _RecordingRenderer()
        pages = [
            _FakePage("dashboard", full_refresh_every=5),
            _FakePage("schedule", full_refresh_every=5),
            _FakePage("status", full_refresh_every=5),
        ]
        sync = _FakeDataSync(
            [_FakeState(rev=1, clock="09:00"), _FakeState(rev=2, clock="09:01")]
        )
        ctrl = AppController(renderer=renderer, pages=pages, data_sync=sync)  # type: ignore[arg-type]
        ctrl.start()

        self.assertTrue(dispatch_key_sequence(ctrl, "3"))
        ctrl.step(timeout=1.0)
        self.assertEqual(ctrl.current_page_index, 2)

        stream = io.StringIO("p\ns\nq\n")
        reader = TerminalKeyReader(ctrl, stream=stream, poll_interval=0.02)
        reader.start()
        ctrl.run_loop(poll_timeout=0.05)
        reader.stop()
        self.assertEqual(ctrl.current_page_index, 1)
        self.assertTrue(ctrl.is_stopping)
        ctrl.stop()

    def test_handle_set_city_triggers_partial_weather_update(self) -> None:
        renderer = _RecordingRenderer()
        pages = create_pages()
        source = MockDataSource(city="Hangzhou")
        data_sync = DataSyncService(source=source, cache=self.cache, poll_interval=60.0)
        ctrl = AppController(renderer=renderer, pages=pages, data_sync=data_sync)
        ctrl.start()
        ctrl.handle_goto_page(2)  # StatusPage (Weather Conditions + System Telemetry)
        self.assertEqual(ctrl.snapshot()["city"], "Hangzhou")

        res = ctrl.handle_set_city("Tokyo")
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res.mode, "partial")
        self.assertEqual(ctrl.snapshot()["city"], "Tokyo")
        with self.assertRaises(ValueError):
            ctrl.handle_set_city("  ")
        ctrl.stop()

    def test_web_remote_server_endpoints_and_actions(self) -> None:
        renderer = _RecordingRenderer()
        pages = create_pages()
        data_sync = DataSyncService(source=MockDataSource(), cache=self.cache, poll_interval=60.0)
        ctrl = AppController(renderer=renderer, pages=pages, data_sync=data_sync)
        ctrl.start()

        server = AppRemoteServer(ctrl, host="127.0.0.1", port=0)
        server.start()

        loop_thread = threading.Thread(target=ctrl.run_loop, kwargs={"poll_timeout": 0.02}, daemon=True)
        loop_thread.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=3.0)
            try:
                conn.request("GET", "/")
                resp = conn.getresponse()
                html = resp.read()
                self.assertEqual(resp.status, 200)
                self.assertIn(b"PIXER E-INK REMOTE", html)

                conn.request("GET", "/frame.png")
                resp = conn.getresponse()
                png = resp.read()
                self.assertEqual(resp.status, 200)
                self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))

                conn.request(
                    "POST",
                    "/api/action",
                    body=json.dumps({"action": "goto", "page": 2}),
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                resp.read()
                self.assertEqual(resp.status, 202)

                deadline = time.monotonic() + 2.0
                while ctrl.current_page_index != 2 and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertEqual(ctrl.current_page_index, 2)

                conn.request("GET", "/api/status")
                resp = conn.getresponse()
                status = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(resp.status, 200)
                self.assertEqual(status["page_id"], "status")
                self.assertEqual(status["revision"], 1)
                self.assertEqual(status["city"], "San Francisco")

                conn.request(
                    "POST",
                    "/api/action",
                    body=json.dumps({"action": "set_city", "city": "Hangzhou"}),
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                resp.read()
                self.assertEqual(resp.status, 202)

                deadline = time.monotonic() + 2.0
                while ctrl.snapshot()["city"] != "Hangzhou" and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertEqual(ctrl.snapshot()["city"], "Hangzhou")

                conn.request(
                    "POST",
                    "/api/action",
                    body=json.dumps({"action": "set_city", "city": "   "}),
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                resp.read()
                self.assertEqual(resp.status, 400)

                conn.request(
                    "POST",
                    "/api/action",
                    body=json.dumps({"action": "invalid"}),
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                resp.read()
                self.assertEqual(resp.status, 400)
            finally:
                conn.close()
        finally:
            ctrl.post_key(KeyEvent.QUIT)
            loop_thread.join(timeout=2.0)
            server.stop()
            ctrl.stop()


if __name__ == "__main__":
    unittest.main()
