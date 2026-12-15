from __future__ import annotations

import abc
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence, Union

from .models import (
    AppState,
    IndoorAir,
    SystemStatus,
    TodoItem,
    WeatherInfo,
    app_state_from_dict,
)


class DataSource(abc.ABC):
    """Abstract interface for fetching AppState snapshots."""

    @property
    def city(self) -> Optional[str]:
        """Currently configured weather city, if supported by this source."""
        return None

    def set_city(self, city: str) -> str:
        """Update the target weather city at runtime if supported."""
        raise NotImplementedError(f"{type(self).__name__} does not support setting city")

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
        *,
        city: str = "San Francisco",
    ) -> None:
        if states is not None and len(states) == 0:
            raise ValueError("states must be non-empty when provided")
        cleaned_city = city.strip() if isinstance(city, str) else ""
        if not cleaned_city:
            raise ValueError("city must be a non-empty string")
        self._states: Optional[tuple[AppState, ...]] = (
            tuple(states) if states is not None else None
        )
        self._fail_on: set[int] = set(fail_on) if fail_on is not None else set()
        self._city: str = cleaned_city
        self._city_overridden: bool = False
        self._lock = threading.Lock()
        self._call_index = 0
        self._delivered = 0

    @property
    def city(self) -> str:
        with self._lock:
            return self._city

    def set_city(self, city: str) -> str:
        cleaned = city.strip() if isinstance(city, str) else ""
        if not cleaned:
            raise ValueError("city must be a non-empty string")
        with self._lock:
            self._city = cleaned
            self._city_overridden = True
        return cleaned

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
            active_city = self._city
            city_overridden = self._city_overridden

        if self._states is not None:
            snapshot = self._states[step % len(self._states)]
            if city_overridden:
                return snapshot._replace(weather=snapshot.weather._replace(location=active_city))
            return snapshot
        return self._build_snapshot(step, active_city)

    def _build_snapshot(self, step: int, city: str = "San Francisco") -> AppState:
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
            location=city,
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


def _read_host_cpu_pct() -> float:
    try:
        load1 = os.getloadavg()[0]
        cpus = max(1, os.cpu_count() or 1)
        return round(min(100.0, max(0.0, (load1 / cpus) * 100.0)), 1)
    except (AttributeError, OSError):
        return 0.0


def _read_host_mem_pct() -> float:
    proc_mem = Path("/proc/meminfo")
    if proc_mem.is_file():
        try:
            values: dict[str, int] = {}
            for line in proc_mem.read_text(encoding="utf-8", errors="ignore").splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    values[parts[0].rstrip(":")] = int(parts[1])
            total = values.get("MemTotal", 0)
            avail = values.get("MemAvailable", values.get("MemFree", 0))
            if total > 0:
                return round(min(100.0, max(0.0, ((total - avail) / total) * 100.0)), 1)
        except OSError:
            pass
    try:
        total_out = subprocess.check_output(
            ["sysctl", "-n", "hw.memsize"], text=True, timeout=1.0, stderr=subprocess.DEVNULL
        ).strip()
        vm_out = subprocess.check_output(
            ["vm_stat"], text=True, timeout=1.0, stderr=subprocess.DEVNULL
        )
        total_bytes = int(total_out)
        page_match = re.search(r"page size of (\d+) bytes", vm_out)
        page_size = int(page_match.group(1)) if page_match else 4096
        counts: dict[str, int] = {}
        for line in vm_out.splitlines():
            m = re.match(r"^([^:]+):\s+(\d+)\.", line)
            if m:
                counts[m.group(1).strip()] = int(m.group(2))
        used_pages = (
            counts.get("Pages active", 0)
            + counts.get("Pages wired down", 0)
            + counts.get("Pages occupied by compressor", 0)
        )
        if total_bytes > 0 and used_pages > 0:
            return round(min(100.0, max(0.0, (used_pages * page_size / total_bytes) * 100.0)), 1)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return 0.0


def _format_uptime(seconds: float) -> str:
    total_min = max(0, int(seconds // 60))
    days, rem = divmod(total_min, 24 * 60)
    hours, mins = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours:02d}h {mins:02d}m"
    if hours > 0:
        return f"{hours}h {mins:02d}m"
    return f"{mins}m"


def _read_host_uptime_str() -> str:
    proc_up = Path("/proc/uptime")
    if proc_up.is_file():
        try:
            first = proc_up.read_text(encoding="utf-8").split()[0]
            return _format_uptime(float(first))
        except (OSError, ValueError, IndexError):
            pass
    try:
        out = subprocess.check_output(
            ["sysctl", "-n", "kern.boottime"], text=True, timeout=1.0, stderr=subprocess.DEVNULL
        )
        match = re.search(r"sec\s*=\s*(\d+)", out)
        if match:
            boot_sec = int(match.group(1))
            return _format_uptime(max(0.0, time.time() - boot_sec))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return "0m"


def _parse_battery_pct(raw: object, default: int) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool):
        return max(0, min(100, raw))
    if isinstance(raw, str):
        cleaned = raw.strip().removesuffix("%").strip()
        try:
            return max(0, min(100, int(cleaned)))
        except ValueError:
            return default
    return default


class LocalSystemDataSource(DataSource):
    """Live local clock, host telemetry, optional JSON overlay, and injected frame status.

    Never imports hardware transport modules directly; real Pixer frame battery
    and firmware readings are supplied through an injected ``status_provider``
    callable (e.g., ``PixerRenderer.status``).
    """

    def __init__(
        self,
        *,
        firmware_label: str = "partial",
        status_provider: Optional[Callable[[], Mapping[str, str]]] = None,
        sensor_provider: Optional[Callable[[], Mapping[str, float]]] = None,
        weather_provider: Optional[Callable[[str, float], WeatherInfo]] = None,
        overlay_path: Optional[Union[str, Path]] = None,
        clock: Optional[Callable[[], datetime]] = None,
        telemetry_provider: Optional[Callable[[], tuple[float, float, str]]] = None,
        location: str = "Local",
        city: Optional[str] = None,
    ) -> None:
        self.firmware_label = firmware_label
        self._status_provider = status_provider
        self._sensor_provider = sensor_provider
        self._weather_provider = weather_provider
        self._overlay_path = Path(overlay_path) if overlay_path is not None else None
        self._clock = clock or (lambda: datetime.now().astimezone())
        self._telemetry_provider = telemetry_provider
        if city is not None:
            cleaned_city = city.strip() if isinstance(city, str) else ""
            if not cleaned_city:
                raise ValueError("city must be a non-empty string")
            self._city: Optional[str] = cleaned_city
        else:
            self._city = None
        self._location = location
        self._lock = threading.Lock()
        self._revision = 0
        self._last_battery = 100
        self._last_firmware = firmware_label
        self._last_weather: Optional[tuple[str, WeatherInfo]] = None

    @property
    def city(self) -> str:
        with self._lock:
            return self._city or self._location

    def set_city(self, city: str) -> str:
        cleaned = city.strip() if isinstance(city, str) else ""
        if not cleaned:
            raise ValueError("city must be a non-empty string")
        with self._lock:
            if self._city is None or self._city.lower() != cleaned.lower():
                self._last_weather = None
            self._city = cleaned
        return cleaned

    def _load_overlay(self) -> dict[str, Any]:
        if self._overlay_path is None:
            return {}
        try:
            raw = json.loads(self._overlay_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def fetch(self, timeout: float = 3.0) -> AppState:
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        now = self._clock()
        if self._telemetry_provider is not None:
            cpu_pct, mem_pct, uptime_str = self._telemetry_provider()
        else:
            cpu_pct = _read_host_cpu_pct()
            mem_pct = _read_host_mem_pct()
            uptime_str = _read_host_uptime_str()

        overlay = self._load_overlay()

        with self._lock:
            configured_city = self._city
            last_weather = self._last_weather
            battery_pct = self._last_battery
            firmware = self._last_firmware

        stale = False
        if self._status_provider is not None:
            try:
                hw = self._status_provider()
                battery_pct = _parse_battery_pct(hw.get("Battery"), battery_pct)
                mcu = str(hw.get("MCU firmware", "")).strip()
                firmware = f"{self.firmware_label} ({mcu})" if mcu else self.firmware_label
            except Exception:
                stale = True

        todos: list[TodoItem] = []
        raw_todos = overlay.get("todos")
        if isinstance(raw_todos, list):
            for item in raw_todos:
                if not isinstance(item, Mapping):
                    continue
                title = item.get("title")
                time_str = item.get("time_str", "--:--")
                done = item.get("done", False)
                tag = item.get("tag", "")
                if isinstance(title, str) and isinstance(time_str, str) and isinstance(done, bool):
                    todos.append(
                        TodoItem(
                            time_str=time_str,
                            title=title,
                            done=done,
                            tag=tag if isinstance(tag, str) else "",
                        )
                    )

        raw_weather = overlay.get("weather")
        overlay_city = (
            str(raw_weather.get("location", "")).strip()
            if isinstance(raw_weather, Mapping)
            else ""
        )
        effective_city = configured_city or overlay_city or self._location

        weather: Optional[WeatherInfo] = None
        new_last_weather = last_weather
        if self._weather_provider is not None and configured_city:
            try:
                weather = self._weather_provider(configured_city, timeout)
                new_last_weather = (configured_city.lower(), weather)
            except Exception:
                stale = True
                if last_weather is not None and last_weather[0] == configured_city.lower():
                    weather = last_weather[1]

        if weather is None and isinstance(raw_weather, Mapping):
            weather = WeatherInfo(
                location=configured_city or overlay_city or self._location,
                condition=str(raw_weather.get("condition", "Local")),
                icon=str(raw_weather.get("icon", "sun")),
                temp_c=float(raw_weather.get("temp_c", 0.0)),
                high_c=float(raw_weather.get("high_c", 0.0)),
                low_c=float(raw_weather.get("low_c", 0.0)),
                humidity=int(raw_weather.get("humidity", 0)),
                wind_kmh=float(raw_weather.get("wind_kmh", 0.0)),
            )

        if weather is None:
            weather = WeatherInfo(
                location=effective_city,
                condition="Weather Unavailable" if stale and configured_city else "Local Telemetry",
                icon="cloud" if stale and configured_city else "sun",
                temp_c=0.0,
                high_c=0.0,
                low_c=0.0,
                humidity=0,
                wind_kmh=0.0,
            )

        indoor_air = None
        if self._sensor_provider is not None:
            try:
                indoor_air = IndoorAir(**self._sensor_provider())
            except Exception:
                # Never substitute old measurements or mark unrelated sources stale.
                indoor_air = IndoorAir()

        open_count = sum(1 for item in todos if not item.done)
        default_headline = (
            f"{open_count} task{'s' if open_count != 1 else ''} open"
            if todos
            else "Live Pixer E-Ink Display"
        )
        headline = overlay.get("headline")
        if not isinstance(headline, str) or not headline.strip():
            headline = default_headline

        wifi_ssid = str(overlay.get("wifi_ssid", "LAN"))
        wifi_rssi = int(overlay.get("wifi_rssi_dbm", -55))

        with self._lock:
            self._revision += 1
            revision = self._revision
            self._last_battery = battery_pct
            self._last_firmware = firmware
            if self._city == configured_city:
                self._last_weather = new_last_weather

        return AppState(
            timestamp_iso=now.isoformat(timespec="seconds"),
            time_hm=now.strftime("%H:%M"),
            date_str=now.strftime("%Y-%m-%d"),
            weekday=now.strftime("%A"),
            headline=headline,
            todos=tuple(todos),
            weather=weather,
            system=SystemStatus(
                battery_pct=battery_pct,
                wifi_ssid=wifi_ssid,
                wifi_rssi_dbm=wifi_rssi,
                cpu_pct=round(float(cpu_pct), 1),
                mem_pct=round(float(mem_pct), 1),
                uptime_str=str(uptime_str),
                firmware=firmware,
                sync_age_sec=0,
                stale=stale,
            ),
            revision=revision,
            indoor_air=indoor_air,
        )
