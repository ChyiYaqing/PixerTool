"""Zero-dependency live weather fetcher backed by Open-Meteo (no API key required)."""

from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Optional

from .models import WeatherInfo

__all__ = [
    "OpenMeteoWeatherProvider",
    "map_wmo_code",
]

_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_DEFAULT_HEADERS = {
    "Accept": "application/json",
    "User-Agent": "PixerApp/1.0",
}

# WMO Weather interpretation codes -> (human-readable ASCII label, UI kit icon key)
_WMO_CODES: dict[int, tuple[str, str]] = {
    0: ("Clear Sky", "sun"),
    1: ("Mainly Clear", "sun"),
    2: ("Partly Cloudy", "cloud"),
    3: ("Overcast", "cloud"),
    45: ("Fog", "cloud"),
    48: ("Rime Fog", "cloud"),
    51: ("Light Drizzle", "rain"),
    53: ("Drizzle", "rain"),
    55: ("Heavy Drizzle", "rain"),
    56: ("Freezing Drizzle", "rain"),
    57: ("Heavy Frz Drizzle", "rain"),
    61: ("Light Rain", "rain"),
    63: ("Rain", "rain"),
    65: ("Heavy Rain", "rain"),
    66: ("Freezing Rain", "rain"),
    67: ("Heavy Frz Rain", "rain"),
    71: ("Light Snow", "cloud"),
    73: ("Snow", "cloud"),
    75: ("Heavy Snow", "cloud"),
    77: ("Snow Grains", "cloud"),
    80: ("Light Showers", "rain"),
    81: ("Showers", "rain"),
    82: ("Heavy Showers", "rain"),
    85: ("Snow Showers", "cloud"),
    86: ("Heavy Snow Showers", "cloud"),
    95: ("Thunderstorm", "rain"),
    96: ("Storm & Hail", "rain"),
    99: ("Severe Storm", "rain"),
}


def map_wmo_code(code: int) -> tuple[str, str]:
    """Map an Open-Meteo WMO weather code to ``(condition_label, icon_key)``."""
    return _WMO_CODES.get(int(code), ("Cloudy", "cloud"))


def _default_get_json(url: str, timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(url, headers=_DEFAULT_HEADERS, method="GET")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        status = getattr(response, "status", 200)
        if status is not None and (status < 200 or status >= 300):
            raise RuntimeError(f"Unexpected HTTP status {status} from {url}")
        raw = response.read()
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Expected JSON object from weather API")
    return payload


class OpenMeteoWeatherProvider:
    """Thread-safe city geocoder and live weather fetcher with TTL caching."""

    def __init__(
        self,
        *,
        min_fetch_interval: float = 300.0,
        get_json: Optional[Callable[[str, float], dict[str, Any]]] = None,
        monotonic_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        if min_fetch_interval < 0:
            raise ValueError("min_fetch_interval must be non-negative")
        self._min_fetch_interval = float(min_fetch_interval)
        self._get_json = get_json or _default_get_json
        self._monotonic = monotonic_fn
        self._lock = threading.Lock()
        self._geo_cache: dict[str, tuple[str, float, float]] = {}
        self._weather_cache: dict[str, tuple[float, WeatherInfo]] = {}

    def clear_cache(self, city: Optional[str] = None) -> None:
        with self._lock:
            if city is None:
                self._weather_cache.clear()
            else:
                self._weather_cache.pop(city.strip().lower(), None)

    def _geocode(self, city: str, timeout: float) -> tuple[str, float, float]:
        key = city.strip().lower()
        with self._lock:
            cached = self._geo_cache.get(key)
        if cached is not None:
            return cached

        query = urllib.parse.urlencode(
            {"name": city.strip(), "count": 1, "language": "en", "format": "json"}
        )
        data = self._get_json(f"{_GEOCODE_URL}?{query}", timeout)
        results = data.get("results")
        if not isinstance(results, list) or not results or not isinstance(results[0], dict):
            raise ValueError(f"City not found: {city!r}")
        entry = results[0]
        resolved_name = str(entry.get("name") or city.strip())
        lat = float(entry["latitude"])
        lon = float(entry["longitude"])
        result = (resolved_name, lat, lon)
        with self._lock:
            self._geo_cache[key] = result
        return result

    def __call__(self, city: str, timeout: float = 3.0) -> WeatherInfo:
        return self.fetch(city, timeout=timeout)

    def fetch(self, city: str, timeout: float = 3.0) -> WeatherInfo:
        cleaned = city.strip()
        if not cleaned:
            raise ValueError("city must be a non-empty string")
        key = cleaned.lower()
        now = self._monotonic()
        with self._lock:
            cached = self._weather_cache.get(key)
            if cached is not None and (now - cached[0]) < self._min_fetch_interval:
                return cached[1]

        resolved_name, lat, lon = self._geocode(cleaned, timeout)
        query = urllib.parse.urlencode(
            {
                "latitude": f"{lat:.4f}",
                "longitude": f"{lon:.4f}",
                "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min",
                "timezone": "auto",
                "forecast_days": 1,
            }
        )
        data = self._get_json(f"{_FORECAST_URL}?{query}", timeout)
        current = data.get("current")
        daily = data.get("daily")
        if not isinstance(current, dict):
            raise ValueError("Missing 'current' weather block in response")

        temp_c = round(float(current["temperature_2m"]), 1)
        humidity = int(round(float(current.get("relative_humidity_2m", 0))))
        wind_kmh = round(float(current.get("wind_speed_10m", 0.0)), 1)
        condition, icon = map_wmo_code(int(current.get("weather_code", 0)))

        high_c = temp_c
        low_c = temp_c
        if isinstance(daily, dict):
            highs = daily.get("temperature_2m_max")
            lows = daily.get("temperature_2m_min")
            if isinstance(highs, list) and highs:
                high_c = round(float(highs[0]), 1)
            if isinstance(lows, list) and lows:
                low_c = round(float(lows[0]), 1)

        info = WeatherInfo(
            location=resolved_name,
            condition=condition,
            icon=icon,
            temp_c=temp_c,
            high_c=high_c,
            low_c=low_c,
            humidity=humidity,
            wind_kmh=wind_kmh,
        )
        with self._lock:
            self._weather_cache[key] = (self._monotonic(), info)
        return info
