from __future__ import annotations

import abc
import json
import threading
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Mapping, Optional, Sequence

from .models import (
    AppState,
    SystemStatus,
    TodoItem,
    WeatherInfo,
    app_state_from_dict,
)


class DataSource(abc.ABC):
    """Abstract interface for fetching AppState snapshots."""

    @abc.abstractmethod
    def fetch(self, timeout: float = 3.0) -> AppState:
        """Fetch the latest AppState within the specified timeout in seconds."""


class MockDataSource(DataSource):
    """Deterministic offline data source with advancing snapshots and fault injection.

    Supports optional custom `states` sequence and `fail_on` set of 0-based call indices
    that raise `RuntimeError` for fault-injection testing.
    """

    _BASE_TIME = datetime(2026, 12, 9, 9, 30, 0, tzinfo=timezone.utc)
    _WEATHER_CYCLE: tuple[tuple[str, str, float, int, float], ...] = (
        ("Sunny", "sun", 21.4, 54, 11.2),
        ("Partly Cloudy", "cloud", 21.8, 52, 12.0),
        ("Clear Sky", "sun", 22.1, 50, 12.6),
        ("Light Rain", "rain", 20.5, 68, 15.4),
    )
    _BASE_TODOS: tuple[tuple[str, str, str], ...] = (
        ("08:30", "Review nightly telemetry logs", "OPS"),
        ("09:15", "Verify e-ink partial LUT timing", "HW"),
        ("10:00", "Sync product roadmap with team", "MEET"),
        ("13:30", "Benchmark framebuffer pack speed", "DEV"),
        ("16:00", "Publish weekly firmware release", "REL"),
    )

    def __init__(
        self,
        states: Optional[Sequence[AppState]] = None,
        fail_on: Optional[set[int]] = None,
    ) -> None:
        if states is not None and len(states) == 0:
            raise ValueError("states must be non-empty when provided")
        self._states: Optional[tuple[AppState, ...]] = (
            tuple(states) if states is not None else None
        )
        self._fail_on: set[int] = set(fail_on) if fail_on is not None else set()
        self._lock = threading.Lock()
        self._call_index = 0
        self._delivered = 0

    def fetch(self, timeout: float = 3.0) -> AppState:
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        with self._lock:
            call_idx = self._call_index
            self._call_index += 1
            if call_idx in self._fail_on:
                raise RuntimeError(f"Injected MockDataSource failure on call {call_idx}")
            step = self._delivered
            self._delivered += 1

        if self._states is not None:
            return self._states[step % len(self._states)]
        return self._build_snapshot(step)

    def _build_snapshot(self, step: int) -> AppState:
        now = self._BASE_TIME + timedelta(minutes=step)
        revision = step + 1

        # Advance completed todo count across consecutive calls so UI demos show progress.
        completed = min(len(self._BASE_TODOS), 2 + (step % (len(self._BASE_TODOS) - 1)))
        todos = tuple(
            TodoItem(
                time_str=t_str,
                title=title,
                done=(idx < completed),
                tag=tag,
            )
            for idx, (t_str, title, tag) in enumerate(self._BASE_TODOS)
        )

        condition, icon, base_temp, base_hum, base_wind = self._WEATHER_CYCLE[
            step % len(self._WEATHER_CYCLE)
        ]
        temp_c = round(base_temp + 0.1 * (step // len(self._WEATHER_CYCLE)), 1)
        weather = WeatherInfo(
            location="San Francisco",
            condition=condition,
            icon=icon,
            temp_c=temp_c,
            high_c=24.0,
            low_c=14.5,
            humidity=base_hum,
            wind_kmh=base_wind,
        )

        battery_pct = max(15, 92 - (step % 40))
        wifi_rssi = -56 - (step % 5)
        cpu_pct = round(18.5 + (step % 7) * 3.5, 1)
        mem_pct = round(41.2 + (step % 5) * 1.1, 1)
        uptime_minutes = 3 * 24 * 60 + 4 * 60 + 12 + step
        days, rem_min = divmod(uptime_minutes, 24 * 60)
        hours, mins = divmod(rem_min, 60)
        uptime_str = f"{days}d {hours:02d}h {mins:02d}m"

        remaining = len(todos) - completed
        headline = f"Morning Focus - {remaining} tasks open"

        return AppState(
            timestamp_iso=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            time_hm=now.strftime("%H:%M"),
            date_str=now.strftime("%Y-%m-%d"),
            weekday=now.strftime("%A"),
            headline=headline,
            todos=todos,
            weather=weather,
            system=SystemStatus(
                battery_pct=battery_pct,
                wifi_ssid="Studio-5G",
                wifi_rssi_dbm=wifi_rssi,
                cpu_pct=cpu_pct,
                mem_pct=mem_pct,
                uptime_str=uptime_str,
                firmware="partial-2.1",
                sync_age_sec=0,
                stale=False,
            ),
            revision=revision,
        )


class HttpJsonDataSource(DataSource):
    """Stdlib urllib.request JSON data source with strict timeout enforcement."""

    def __init__(
        self,
        url: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
    ) -> None:
        if not url or not isinstance(url, str):
            raise ValueError("url must be a non-empty string")
        self.url = url
        self.headers: dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": "PixerApp/1.0",
        }
        if headers:
            self.headers.update(headers)

    def fetch(self, timeout: float = 3.0) -> AppState:
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        request = urllib.request.Request(self.url, headers=self.headers, method="GET")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            if status is not None and (status < 200 or status >= 300):
                raise RuntimeError(f"Unexpected HTTP status {status} from {self.url}")
            raw_bytes = response.read()
        payload = json.loads(raw_bytes.decode("utf-8"))
        return app_state_from_dict(payload)
