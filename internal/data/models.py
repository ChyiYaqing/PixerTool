from __future__ import annotations

from typing import Any, Mapping, NamedTuple, Optional


class TodoItem(NamedTuple):
    time_str: str
    title: str
    done: bool
    tag: str = ""


class WeatherInfo(NamedTuple):
    location: str
    condition: str
    icon: str
    temp_c: float
    high_c: float
    low_c: float
    humidity: int
    wind_kmh: float


class SystemStatus(NamedTuple):
    battery_pct: int
    wifi_ssid: str
    wifi_rssi_dbm: int
    cpu_pct: float
    mem_pct: float
    uptime_str: str
    firmware: str
    sync_age_sec: int
    stale: bool


class IndoorAir(NamedTuple):
    """Validated OpenIoT readings. Missing or expired measurements stay blank."""

    co2: Optional[float] = None
    temperature: Optional[float] = None
    humidity: Optional[float] = None
    pm25: Optional[float] = None
    pm10: Optional[float] = None
    tvoc: Optional[float] = None


class AppState(NamedTuple):
    timestamp_iso: str
    time_hm: str
    date_str: str
    weekday: str
    headline: str
    todos: tuple[TodoItem, ...]
    weather: WeatherInfo
    system: SystemStatus
    revision: int
    indoor_air: Optional[IndoorAir] = None


def _require_str(mapping: Mapping[str, Any], key: str) -> str:
    value = mapping[key]
    if not isinstance(value, str):
        raise TypeError(f"Expected str for {key!r}, got {type(value).__name__}")
    return value


def _require_bool(mapping: Mapping[str, Any], key: str) -> bool:
    value = mapping[key]
    if not isinstance(value, bool):
        raise TypeError(f"Expected bool for {key!r}, got {type(value).__name__}")
    return value


def _require_int(mapping: Mapping[str, Any], key: str) -> int:
    value = mapping[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"Expected int for {key!r}, got {type(value).__name__}")
    return value


def _require_float(mapping: Mapping[str, Any], key: str) -> float:
    value = mapping[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"Expected float for {key!r}, got {type(value).__name__}")
    return float(value)


def _require_mapping(mapping: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = mapping[key]
    if not isinstance(value, Mapping):
        raise TypeError(f"Expected mapping for {key!r}, got {type(value).__name__}")
    return value


def app_state_to_dict(state: AppState) -> dict[str, Any]:
    """Serialize an AppState NamedTuple into a JSON-compatible dictionary."""
    if not isinstance(state, AppState):
        raise TypeError(f"Expected AppState, got {type(state).__name__}")
    return {
        "timestamp_iso": state.timestamp_iso,
        "time_hm": state.time_hm,
        "date_str": state.date_str,
        "weekday": state.weekday,
        "headline": state.headline,
        "todos": [
            {
                "time_str": item.time_str,
                "title": item.title,
                "done": item.done,
                "tag": item.tag,
            }
            for item in state.todos
        ],
        "weather": {
            "location": state.weather.location,
            "condition": state.weather.condition,
            "icon": state.weather.icon,
            "temp_c": state.weather.temp_c,
            "high_c": state.weather.high_c,
            "low_c": state.weather.low_c,
            "humidity": state.weather.humidity,
            "wind_kmh": state.weather.wind_kmh,
        },
        "system": {
            "battery_pct": state.system.battery_pct,
            "wifi_ssid": state.system.wifi_ssid,
            "wifi_rssi_dbm": state.system.wifi_rssi_dbm,
            "cpu_pct": state.system.cpu_pct,
            "mem_pct": state.system.mem_pct,
            "uptime_str": state.system.uptime_str,
            "firmware": state.system.firmware,
            "sync_age_sec": state.system.sync_age_sec,
            "stale": state.system.stale,
        },
        "revision": state.revision,
        **({"indoor_air": state.indoor_air._asdict()} if state.indoor_air is not None else {}),
    }


def app_state_from_dict(data: Mapping[str, Any]) -> AppState:
    """Validate and deserialize a dictionary into an immutable AppState."""
    if not isinstance(data, Mapping):
        raise TypeError(f"Expected mapping for AppState, got {type(data).__name__}")

    raw_todos = data["todos"]
    if not isinstance(raw_todos, (list, tuple)):
        raise TypeError(f"Expected sequence for 'todos', got {type(raw_todos).__name__}")

    todos: list[TodoItem] = []
    for idx, entry in enumerate(raw_todos):
        if not isinstance(entry, Mapping):
            raise TypeError(f"Expected mapping for todos[{idx}], got {type(entry).__name__}")
        tag = entry.get("tag", "")
        if not isinstance(tag, str):
            raise TypeError(f"Expected str for todos[{idx}].tag, got {type(tag).__name__}")
        todos.append(
            TodoItem(
                time_str=_require_str(entry, "time_str"),
                title=_require_str(entry, "title"),
                done=_require_bool(entry, "done"),
                tag=tag,
            )
        )

    raw_weather = _require_mapping(data, "weather")
    weather = WeatherInfo(
        location=_require_str(raw_weather, "location"),
        condition=_require_str(raw_weather, "condition"),
        icon=_require_str(raw_weather, "icon"),
        temp_c=_require_float(raw_weather, "temp_c"),
        high_c=_require_float(raw_weather, "high_c"),
        low_c=_require_float(raw_weather, "low_c"),
        humidity=_require_int(raw_weather, "humidity"),
        wind_kmh=_require_float(raw_weather, "wind_kmh"),
    )

    raw_system = _require_mapping(data, "system")
    system = SystemStatus(
        battery_pct=_require_int(raw_system, "battery_pct"),
        wifi_ssid=_require_str(raw_system, "wifi_ssid"),
        wifi_rssi_dbm=_require_int(raw_system, "wifi_rssi_dbm"),
        cpu_pct=_require_float(raw_system, "cpu_pct"),
        mem_pct=_require_float(raw_system, "mem_pct"),
        uptime_str=_require_str(raw_system, "uptime_str"),
        firmware=_require_str(raw_system, "firmware"),
        sync_age_sec=_require_int(raw_system, "sync_age_sec"),
        stale=_require_bool(raw_system, "stale"),
    )

    indoor_air = None
    if "indoor_air" in data:
        raw_air = _require_mapping(data, "indoor_air")
        values = {}
        for name in IndoorAir._fields:
            if raw_air.get(name) is None:
                continue
            value = _require_float(raw_air, name)
            low = -65535 if name == "temperature" else 0
            high = 100 if name == "humidity" else 65535
            if not low <= value <= high:
                raise ValueError(f"Invalid indoor_air reading for {name}")
            values[name] = value
        indoor_air = IndoorAir(**values)

    return AppState(
        timestamp_iso=_require_str(data, "timestamp_iso"),
        time_hm=_require_str(data, "time_hm"),
        date_str=_require_str(data, "date_str"),
        weekday=_require_str(data, "weekday"),
        headline=_require_str(data, "headline"),
        todos=tuple(todos),
        weather=weather,
        system=system,
        revision=_require_int(data, "revision"),
        indoor_air=indoor_air,
    )


def default_offline_state() -> AppState:
    """Return a safe immutable offline fallback AppState with stale=True."""
    return AppState(
        timestamp_iso="1970-01-01T00:00:00Z",
        time_hm="--:--",
        date_str="Offline",
        weekday="Cached",
        headline="Offline - awaiting first sync",
        todos=(),
        weather=WeatherInfo(
            location="Offline",
            condition="Unavailable",
            icon="cloud",
            temp_c=0.0,
            high_c=0.0,
            low_c=0.0,
            humidity=0,
            wind_kmh=0.0,
        ),
        system=SystemStatus(
            battery_pct=0,
            wifi_ssid="Disconnected",
            wifi_rssi_dbm=-100,
            cpu_pct=0.0,
            mem_pct=0.0,
            uptime_str="0m",
            firmware="unknown",
            sync_age_sec=0,
            stale=True,
        ),
        revision=0,
    )
