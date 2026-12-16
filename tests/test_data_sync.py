from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from unittest import mock

from internal.data import (
    AppState,
    DataSource,
    DataSyncService,
    FileStateCache,
    HttpJsonDataSource,
    IndoorAir,
    LocalSystemDataSource,
    MockDataSource,
    OpenMeteoWeatherProvider,
    SystemStatus,
    TodoItem,
    WeatherInfo,
    app_state_from_dict,
    app_state_to_dict,
    default_offline_state,
    map_wmo_code,
)


def _make_state(
    *,
    revision: int = 1,
    time_hm: str = "09:30",
    stale: bool = False,
    sync_age_sec: int = 0,
) -> AppState:
    return AppState(
        timestamp_iso=f"2026-12-09T{time_hm}:00Z",
        time_hm=time_hm,
        date_str="2026-12-09",
        weekday="Wednesday",
        headline=f"Snapshot rev {revision}",
        todos=(
            TodoItem(time_str="09:00", title="Standup", done=True, tag="TEAM"),
            TodoItem(time_str="11:00", title="Ship module", done=False),
        ),
        weather=WeatherInfo(
            location="San Francisco",
            condition="Sunny",
            icon="sun",
            temp_c=21.5,
            high_c=24.0,
            low_c=14.0,
            humidity=55,
            wind_kmh=10.5,
        ),
        system=SystemStatus(
            battery_pct=88,
            wifi_ssid="Studio-5G",
            wifi_rssi_dbm=-58,
            cpu_pct=19.2,
            mem_pct=42.5,
            uptime_str="2d 05h 10m",
            firmware="partial-2.1",
            sync_age_sec=sync_age_sec,
            stale=stale,
        ),
        revision=revision,
    )


class _BlockingSource(DataSource):
    """Test helper that blocks in fetch() until released or raises on demand."""

    def __init__(
        self,
        *,
        result: Optional[AppState] = None,
        error: Optional[Exception] = None,
    ) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.result = result or _make_state(revision=99)
        self.error = error
        self.timeouts_seen: list[float] = []

    def fetch(self, timeout: float = 3.0) -> AppState:
        self.timeouts_seen.append(timeout)
        self.started.set()
        self.release.wait(timeout=5.0)
        if self.error is not None:
            raise self.error
        return self.result


class _FakeHttpResponse:
    def __init__(self, body: bytes, status: int = 200) -> None:
        self._buf = io.BytesIO(body)
        self.status = status

    def read(self) -> bytes:
        return self._buf.read()

    def __enter__(self) -> _FakeHttpResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class TestModels(unittest.TestCase):
    def test_namedtuple_fields_and_immutability(self) -> None:
        self.assertEqual(TodoItem._fields, ("time_str", "title", "done", "tag"))
        self.assertEqual(
            WeatherInfo._fields,
            (
                "location",
                "condition",
                "icon",
                "temp_c",
                "high_c",
                "low_c",
                "humidity",
                "wind_kmh",
            ),
        )
        self.assertEqual(
            SystemStatus._fields,
            (
                "battery_pct",
                "wifi_ssid",
                "wifi_rssi_dbm",
                "cpu_pct",
                "mem_pct",
                "uptime_str",
                "firmware",
                "sync_age_sec",
                "stale",
            ),
        )
        self.assertEqual(
            AppState._fields,
            (
                "timestamp_iso",
                "time_hm",
                "date_str",
                "weekday",
                "headline",
                "todos",
                "weather",
                "system",
                "revision",
                "indoor_air",
            ),
        )

        item = TodoItem("08:00", "Coffee", True)
        self.assertEqual(item.tag, "")
        with self.assertRaises(AttributeError):
            item.done = False  # type: ignore[misc]

    def test_dict_roundtrip_and_strict_validation(self) -> None:
        state = _make_state(revision=7)
        encoded = app_state_to_dict(state)
        decoded = app_state_from_dict(encoded)
        self.assertEqual(decoded, state)
        self.assertIsInstance(decoded.todos, tuple)

        # Reject boolean masquerading as integer.
        bad = app_state_to_dict(state)
        bad["revision"] = True
        with self.assertRaises(TypeError):
            app_state_from_dict(bad)

        # Reject missing required key.
        missing = app_state_to_dict(state)
        del missing["weather"]["temp_c"]
        with self.assertRaises(KeyError):
            app_state_from_dict(missing)

    def test_optional_indoor_air_roundtrip_and_validation(self) -> None:
        state = _make_state()
        old = app_state_to_dict(state)
        self.assertNotIn("indoor_air", old)
        self.assertIsNone(app_state_from_dict(old).indoor_air)
        for air in (IndoorAir(), IndoorAir(co2=800, temperature=-1.2, pm25=0)):
            updated = state._replace(indoor_air=air)
            self.assertEqual(app_state_from_dict(app_state_to_dict(updated)), updated)
        for bad in ([], {"co2": True}, {"pm10": -1}, {"humidity": 101}, {"tvoc": float("nan")}):
            with self.subTest(bad=bad), self.assertRaises((TypeError, ValueError)):
                app_state_from_dict(dict(old, indoor_air=bad))


class TestMockDataSource(unittest.TestCase):
    def test_deterministic_progression_across_calls(self) -> None:
        src_a = MockDataSource()
        src_b = MockDataSource()
        snaps_a = [src_a.fetch() for _ in range(3)]
        snaps_b = [src_b.fetch() for _ in range(3)]
        self.assertEqual(snaps_a, snaps_b)

        s1, s2, s3 = snaps_a
        self.assertEqual([s1.revision, s2.revision, s3.revision], [1, 2, 3])
        self.assertNotEqual(s1.time_hm, s2.time_hm)
        self.assertNotEqual(s2.time_hm, s3.time_hm)
        self.assertNotEqual(s1.todos, s2.todos)
        self.assertNotEqual(s1.weather, s2.weather)
        self.assertNotEqual(s1.system, s2.system)
        self.assertFalse(s1.system.stale)
        self.assertIn(s1.weather.icon, {"sun", "cloud", "rain"})

    def test_custom_states_and_fault_injection(self) -> None:
        custom = [_make_state(revision=10, time_hm="10:00"), _make_state(revision=11, time_hm="10:05")]
        src = MockDataSource(states=custom, fail_on={1})

        first = src.fetch()
        self.assertEqual(first.revision, 10)
        with self.assertRaises(RuntimeError):
            src.fetch()
        third = src.fetch()
        self.assertEqual(third.revision, 11)


class TestHttpJsonDataSource(unittest.TestCase):
    def test_fetch_parses_json_and_passes_timeout(self) -> None:
        expected = _make_state(revision=42, time_hm="14:15")
        payload = json.dumps(app_state_to_dict(expected)).encode("utf-8")
        src = HttpJsonDataSource("https://example.invalid/state.json")

        with mock.patch("urllib.request.urlopen", return_value=_FakeHttpResponse(payload)) as mocked:
            result = src.fetch(timeout=1.75)

        self.assertEqual(result, expected)
        self.assertEqual(mocked.call_count, 1)
        _, kwargs = mocked.call_args
        self.assertEqual(kwargs["timeout"], 1.75)

    def test_fetch_raises_on_timeout_network_and_bad_json(self) -> None:
        src = HttpJsonDataSource("https://example.invalid/state.json")

        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaises(TimeoutError):
                src.fetch(timeout=0.5)

        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("unreachable")):
            with self.assertRaises(urllib.error.URLError):
                src.fetch(timeout=0.5)

        with mock.patch("urllib.request.urlopen", return_value=_FakeHttpResponse(b"{bad json")):
            with self.assertRaises(json.JSONDecodeError):
                src.fetch(timeout=0.5)

        with mock.patch("urllib.request.urlopen", return_value=_FakeHttpResponse(b"{}", status=503)):
            with self.assertRaises(RuntimeError):
                src.fetch(timeout=0.5)


class TestFileStateCache(unittest.TestCase):
    def test_atomic_save_and_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = Path(tmpdir) / "nested" / "state.json"
            cache = FileStateCache(cache_path)
            self.assertIsNone(cache.load())

            state = _make_state(revision=5)
            with mock.patch("os.replace", wraps=os.replace) as replace_spy:
                cache.save(state)
                self.assertEqual(replace_spy.call_count, 1)
                src_arg, dst_arg = replace_spy.call_args[0]
                self.assertEqual(Path(dst_arg), cache_path)
                self.assertEqual(Path(src_arg).parent, cache_path.parent)

            # No temporary files left behind.
            leftovers = list(cache_path.parent.glob("*.tmp"))
            self.assertEqual(leftovers, [])
            self.assertEqual(cache.load(), state)

    def test_atomic_save_preserves_existing_file_on_replace_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = Path(tmpdir) / "state.json"
            cache = FileStateCache(cache_path)
            original = _make_state(revision=1)
            cache.save(original)

            with mock.patch("os.replace", side_effect=OSError("disk error")):
                with self.assertRaises(OSError):
                    cache.save(_make_state(revision=2))

            self.assertEqual(cache.load(), original)
            self.assertEqual(list(Path(tmpdir).glob("*.tmp")), [])

    def test_corrupt_cache_recovery_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = Path(tmpdir) / "state.json"
            cache = FileStateCache(cache_path)

            for bad_content in (
                "",
                "   ",
                "{truncated json",
                "[]",
                json.dumps({"revision": 1}),
                json.dumps({"revision": "not-an-int", "todos": []}),
            ):
                cache_path.write_text(bad_content, encoding="utf-8")
                self.assertIsNone(cache.load())

    def test_concurrent_save_and_load_never_corrupts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = FileStateCache(Path(tmpdir) / "concurrent.json")
            cache.save(_make_state(revision=0))
            errors: list[Exception] = []
            stop_flag = threading.Event()

            def writer() -> None:
                try:
                    for rev in range(1, 41):
                        cache.save(_make_state(revision=rev, time_hm=f"10:{rev:02d}"))
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)
                finally:
                    stop_flag.set()

            def reader() -> None:
                try:
                    while not stop_flag.is_set():
                        loaded = cache.load()
                        self.assertIsNotNone(loaded)
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=writer)] + [
                threading.Thread(target=reader) for _ in range(3)
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=5.0)
            self.assertEqual(errors, [])


class TestDataSyncService(unittest.TestCase):
    def test_sync_once_success_and_cache_fallback_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = FileStateCache(Path(tmpdir) / "state.json")
            source = MockDataSource(fail_on={1})
            updates: list[AppState] = []
            svc = DataSyncService(
                source,
                cache,
                poll_interval=30.0,
                fetch_timeout=1.5,
                on_update=updates.append,
            )

            first = svc.sync_once()
            self.assertEqual(first.revision, 1)
            self.assertFalse(first.system.stale)
            self.assertEqual(cache.load(), first)

            # Second call fails -> degrades cleanly to last in-memory state with stale=True.
            degraded = svc.sync_once()
            self.assertEqual(degraded.revision, 1)
            self.assertTrue(degraded.system.stale)
            self.assertEqual(svc.current(), degraded)
            self.assertEqual(len(updates), 2)
            self.assertFalse(updates[0].system.stale)
            self.assertTrue(updates[1].system.stale)

            # Third call recovers -> fresh state with stale=False.
            recovered = svc.sync_once()
            self.assertEqual(recovered.revision, 2)
            self.assertFalse(recovered.system.stale)
            self.assertEqual(len(updates), 3)

    def test_cold_start_timeout_falls_back_to_disk_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = FileStateCache(Path(tmpdir) / "state.json")
            cached = _make_state(revision=7, time_hm="08:45", stale=False)
            cache.save(cached)

            class _TimeoutSource(DataSource):
                def fetch(self, timeout: float = 3.0) -> AppState:
                    raise TimeoutError("network timeout")

            svc = DataSyncService(_TimeoutSource(), cache, fetch_timeout=0.2)
            state = svc.sync_once()
            self.assertEqual(state.revision, 7)
            self.assertEqual(state.time_hm, "08:45")
            self.assertTrue(state.system.stale)

    def test_cold_start_failure_with_corrupt_or_empty_cache_returns_safe_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = Path(tmpdir) / "state.json"
            cache_path.write_text("{corrupt", encoding="utf-8")
            cache = FileStateCache(cache_path)

            class _BrokenSource(DataSource):
                def fetch(self, timeout: float = 3.0) -> AppState:
                    raise urllib.error.URLError("offline")

            svc = DataSyncService(_BrokenSource(), cache, fetch_timeout=0.2)
            state = svc.sync_once()
            self.assertEqual(state, default_offline_state())
            self.assertTrue(state.system.stale)
            self.assertEqual(svc.current(), state)

    def test_current_and_on_update_do_not_deadlock_or_block_during_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = FileStateCache(Path(tmpdir) / "state.json")
            initial = _make_state(revision=1)
            cache.save(initial)

            blocking_source = _BlockingSource(result=_make_state(revision=2))
            callback_started = threading.Event()
            callback_release = threading.Event()
            callback_current_result: list[AppState] = []

            def on_update(state: AppState) -> None:
                callback_started.set()
                # Verify calling current() inside on_update and from another thread does not deadlock.
                callback_current_result.append(svc.current())
                callback_release.wait(timeout=3.0)

            svc = DataSyncService(
                blocking_source,
                cache,
                fetch_timeout=2.5,
                on_update=on_update,
            )

            sync_thread = threading.Thread(target=svc.sync_once)
            sync_thread.start()
            self.assertTrue(blocking_source.started.wait(timeout=2.0))

            # While fetch() is blocked, current() must return immediately with cached state.
            t0 = time.monotonic()
            mid_state = svc.current()
            elapsed = time.monotonic() - t0
            self.assertEqual(mid_state, initial)
            self.assertLess(elapsed, 0.2)

            blocking_source.release.set()
            self.assertTrue(callback_started.wait(timeout=2.0))

            # While on_update is executing, another thread can call current() without blocking.
            other_thread_res: list[AppState] = []
            reader = threading.Thread(target=lambda: other_thread_res.append(svc.current()))
            reader.start()
            reader.join(timeout=1.0)
            self.assertFalse(reader.is_alive(), "on_update held internal lock!")
            self.assertEqual(other_thread_res[0].revision, 2)

            callback_release.set()
            sync_thread.join(timeout=2.0)
            self.assertFalse(sync_thread.is_alive())
            self.assertEqual(callback_current_result[0].revision, 2)
            self.assertEqual(blocking_source.timeouts_seen, [2.5])

    def test_background_polling_trigger_refresh_and_prompt_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = FileStateCache(Path(tmpdir) / "state.json")
            source = MockDataSource()
            got_updates = threading.Event()
            seen_revisions: list[int] = []
            seen_lock = threading.Lock()

            def on_update(state: AppState) -> None:
                with seen_lock:
                    seen_revisions.append(state.revision)
                    if len(seen_revisions) >= 2:
                        got_updates.set()

            svc = DataSyncService(
                source,
                cache,
                poll_interval=60.0,
                fetch_timeout=1.0,
                on_update=on_update,
            )
            svc.start()
            # Idempotent start.
            svc.start()
            try:
                svc.trigger_refresh()
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    with seen_lock:
                        if len(seen_revisions) >= 1:
                            break
                    time.sleep(0.01)
                self.assertGreaterEqual(len(seen_revisions), 1)

                svc.trigger_refresh()
                self.assertTrue(got_updates.wait(timeout=2.0))
                self.assertEqual(seen_revisions[:2], [1, 2])
            finally:
                # stop() must return immediately even though poll_interval is 60s.
                t0 = time.monotonic()
                svc.stop()
                stop_elapsed = time.monotonic() - t0
                self.assertLess(stop_elapsed, 0.5)
                # Idempotent stop.
                svc.stop()

    def test_periodic_polling_runs_on_short_interval(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = FileStateCache(Path(tmpdir) / "state.json")
            source = MockDataSource()
            done = threading.Event()
            revs: list[int] = []

            def on_update(state: AppState) -> None:
                revs.append(state.revision)
                if len(revs) >= 3:
                    done.set()

            svc = DataSyncService(
                source,
                cache,
                poll_interval=0.02,
                fetch_timeout=1.0,
                on_update=on_update,
            )
            svc.start()
            try:
                self.assertTrue(done.wait(timeout=2.0))
                self.assertEqual(revs[:3], [1, 2, 3])
            finally:
                svc.stop()


class TestLocalSystemDataSource(unittest.TestCase):
    def test_sensor_failure_clears_only_indoor_readings_then_recovers(self) -> None:
        sensors = mock.Mock(side_effect=[{"co2": 800, "pm25": 0}, TimeoutError(), {"humidity": 42.5}])
        source = LocalSystemDataSource(
            sensor_provider=sensors,
            telemetry_provider=lambda: (15, 24, "2h"),
            status_provider=lambda: {"Battery": "67%"},
            city="Hangzhou",
        )
        self.assertEqual(source.fetch().indoor_air, IndoorAir(co2=800, pm25=0))
        offline = source.fetch()
        self.assertEqual(offline.indoor_air, IndoorAir())
        self.assertFalse(offline.system.stale)
        self.assertEqual(offline.system.battery_pct, 67)
        self.assertEqual(offline.weather.location, "Hangzhou")
        self.assertEqual(source.fetch().indoor_air, IndoorAir(humidity=42.5))

    def test_fetches_live_clock_injected_hardware_status_and_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            overlay = Path(tmpdir) / "overlay.json"
            overlay.write_text(
                json.dumps(
                    {
                        "headline": "Desk Board Live",
                        "wifi_ssid": "Office-5G",
                        "wifi_rssi_dbm": -48,
                        "todos": [
                            {"time_str": "10:00", "title": "Ship PR", "done": True, "tag": "DEV"},
                            {"time_str": "14:00", "title": "Test frame", "done": False, "tag": "HW"},
                        ],
                        "weather": {
                            "location": "Hangzhou",
                            "condition": "Clear",
                            "icon": "sun",
                            "temp_c": 19.5,
                            "high_c": 22.0,
                            "low_c": 12.0,
                            "humidity": 48,
                            "wind_kmh": 8.5,
                        },
                    }
                ),
                encoding="utf-8",
            )
            hw_calls = [0]

            def status_provider() -> dict[str, str]:
                hw_calls[0] += 1
                if hw_calls[0] == 1:
                    return {"Battery": "86%", "MCU firmware": "v2.3"}
                raise RuntimeError("frame asleep")

            src = LocalSystemDataSource(
                firmware_label="partial",
                status_provider=status_provider,
                overlay_path=overlay,
                clock=lambda: datetime(2026, 12, 11, 8, 45, 0, tzinfo=timezone.utc),
                telemetry_provider=lambda: (22.4, 53.1, "2d 05h 10m"),
            )

            s1 = src.fetch()
            self.assertEqual(s1.time_hm, "08:45")
            self.assertEqual(s1.date_str, "2026-12-11")
            self.assertEqual(s1.headline, "Desk Board Live")
            self.assertEqual(len(s1.todos), 2)
            self.assertEqual(s1.weather.location, "Hangzhou")
            self.assertEqual(s1.system.battery_pct, 86)
            self.assertEqual(s1.system.firmware, "partial (v2.3)")
            self.assertEqual(s1.system.cpu_pct, 22.4)
            self.assertEqual(s1.system.mem_pct, 53.1)
            self.assertEqual(s1.system.uptime_str, "2d 05h 10m")
            self.assertFalse(s1.system.stale)
            self.assertEqual(s1.revision, 1)

            # Second fetch: hardware probe fails -> retains last known battery & marks stale
            s2 = src.fetch()
            self.assertEqual(s2.system.battery_pct, 86)
            self.assertTrue(s2.system.stale)
            self.assertEqual(s2.revision, 2)

    def test_handles_missing_or_corrupt_overlay_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bad = Path(tmpdir) / "bad.json"
            bad.write_text("{not-json", encoding="utf-8")
            src = LocalSystemDataSource(
                overlay_path=bad,
                clock=lambda: datetime(2026, 12, 11, 9, 0, 0, tzinfo=timezone.utc),
                telemetry_provider=lambda: (5.0, 30.0, "10m"),
            )
            state = src.fetch()
            self.assertEqual(state.time_hm, "09:00")
            self.assertEqual(state.todos, ())
            self.assertEqual(state.headline, "Live Pixer E-Ink Display")

    def test_city_weather_provider_dynamic_switch_and_fallback(self) -> None:
        calls: list[str] = []

        def fake_weather(city: str, timeout: float) -> WeatherInfo:
            calls.append(city)
            if city == "BrokenCity":
                raise RuntimeError("weather API timeout")
            if city == "Hangzhou":
                return WeatherInfo("Hangzhou", "Clear Sky", "sun", 18.2, 21.0, 11.5, 55, 9.4)
            return WeatherInfo("Tokyo", "Light Rain", "rain", 14.0, 16.5, 10.0, 78, 16.2)

        src = LocalSystemDataSource(
            city="Hangzhou",
            weather_provider=fake_weather,
            clock=lambda: datetime(2026, 12, 11, 9, 15, 0, tzinfo=timezone.utc),
            telemetry_provider=lambda: (12.0, 40.0, "1h 05m"),
        )
        s1 = src.fetch()
        self.assertEqual(s1.weather.location, "Hangzhou")
        self.assertEqual(s1.weather.temp_c, 18.2)
        self.assertFalse(s1.system.stale)

        src.set_city("Tokyo")
        s2 = src.fetch()
        self.assertEqual(s2.weather.location, "Tokyo")
        self.assertEqual(s2.weather.icon, "rain")
        self.assertFalse(s2.system.stale)

        src.set_city("BrokenCity")
        s3 = src.fetch()
        self.assertEqual(s3.weather.location, "BrokenCity")
        self.assertEqual(s3.weather.condition, "Weather Unavailable")
        self.assertTrue(s3.system.stale)
        self.assertEqual(calls, ["Hangzhou", "Tokyo", "BrokenCity"])


class TestOpenMeteoWeatherProviderAndCitySync(unittest.TestCase):
    def test_open_meteo_geocode_forecast_and_ttl_cache(self) -> None:
        now = [1000.0]
        urls: list[str] = []

        def fake_get_json(url: str, timeout: float) -> dict[str, object]:
            urls.append(url)
            if "geocoding-api" in url:
                if "UnknownNowhere" in url:
                    return {"results": []}
                return {
                    "results": [
                        {"name": "Hangzhou", "latitude": 30.2936, "longitude": 120.1614}
                    ]
                }
            return {
                "current": {
                    "temperature_2m": 19.6,
                    "relative_humidity_2m": 62,
                    "weather_code": 63,
                    "wind_speed_10m": 13.4,
                },
                "daily": {
                    "temperature_2m_max": [22.1],
                    "temperature_2m_min": [12.8],
                },
            }

        self.assertEqual(map_wmo_code(0), ("Clear Sky", "sun"))
        self.assertEqual(map_wmo_code(63), ("Rain", "rain"))
        self.assertEqual(map_wmo_code(2), ("Partly Cloudy", "cloud"))

        provider = OpenMeteoWeatherProvider(
            min_fetch_interval=300.0,
            get_json=fake_get_json,  # type: ignore[arg-type]
            monotonic_fn=lambda: now[0],
        )
        w1 = provider.fetch("杭州", timeout=2.0)
        self.assertEqual(w1.location, "Hangzhou")
        self.assertEqual(w1.condition, "Rain")
        self.assertEqual(w1.icon, "rain")
        self.assertEqual((w1.temp_c, w1.high_c, w1.low_c), (19.6, 22.1, 12.8))
        self.assertEqual((w1.humidity, w1.wind_kmh), (62, 13.4))
        self.assertEqual(len(urls), 2)

        # Within TTL -> served from cache without additional HTTP calls
        now[0] = 1100.0
        w2 = provider.fetch("杭州", timeout=2.0)
        self.assertEqual(w2, w1)
        self.assertEqual(len(urls), 2)

        # After TTL -> reuses geocode cache, only calls forecast endpoint
        now[0] = 1400.0
        provider.fetch("杭州", timeout=2.0)
        self.assertEqual(len(urls), 3)
        self.assertIn("api.open-meteo.com", urls[-1])

        with self.assertRaises(ValueError):
            provider.fetch("UnknownNowhere", timeout=2.0)

    def test_mock_source_and_service_set_city(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = FileStateCache(Path(tmpdir) / "state.json")
            src = MockDataSource(city="Hangzhou")
            svc = DataSyncService(src, cache)
            s1 = svc.sync_once()
            self.assertEqual(s1.weather.location, "Hangzhou")

            s2 = svc.set_city("Shanghai")
            self.assertEqual(s2.weather.location, "Shanghai")
            self.assertEqual(svc.current().weather.location, "Shanghai")
            cached = cache.load()
            self.assertIsNotNone(cached)
            assert cached is not None
            self.assertEqual(cached.weather.location, "Shanghai")


if __name__ == "__main__":
    unittest.main()
