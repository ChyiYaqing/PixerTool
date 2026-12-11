"""Zero-dependency Model Context Protocol (MCP) server for G+ Pixer e-paper frames."""

from __future__ import annotations

import abc
import argparse
import base64
import binascii
import hmac
import io
import ipaddress
import json
import math
import os
import sys
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence, TextIO, Union
from urllib.parse import urlsplit

import pixer_upload as _pixer
from pixer import (
    CLEAN,
    FAST,
    FIRMWARE,
    FRAME_BYTES,
    FULL_AFTER,
    PANEL,
    REPLACE,
    WAVEFORMS,
    FrameBusy,
    FrameInfo,
    Pixer,
    PixerError,
    PreviewResult,
    Region,
    Shown,
    Update,
    _plan_for_shown,
    discover,
    encode_image,
)
from pixer.hal import SimRenderer, frame_to_png
from pixer.render import (
    ALIGNMENTS,
    BACKENDS,
    CardSpec,
    DashboardSection,
    DashboardSpec,
    RenderResult,
    RenderTheme,
    TextSpec,
    has_pillow,
    render_card,
    render_dashboard,
    render_text,
)

__all__ = [
    "DisplayBackend",
    "HardwareBackend",
    "McpConfig",
    "McpServer",
    "PromptSpec",
    "ResourceSpec",
    "SERVER_NAME",
    "SERVER_VERSION",
    "SUPPORTED_PROTOCOL_VERSIONS",
    "SimBackend",
    "ToolOutcome",
    "ToolSpec",
    "build_parser",
    "create_http_server",
    "handle_http_request",
    "main",
    "serve_http",
    "serve_stdio",
]

SERVER_NAME = "pixer"
SERVER_VERSION = "0.1.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
DEFAULT_MCP_LOCK_WAIT = 30.0
MAX_HTTP_BODY_BYTES = 32 * 1024 * 1024
MAX_BASE64_IMAGE_BYTES = 24 * 1024 * 1024
_DEFAULT_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
NON_ASCII_WARNING = (
    "Non-ASCII characters fell back to ASCII bitmap glyphs; "
    "install Pillow (pip install 'pixertool[draw]') for CJK typography."
)
_NO_HOST_ERROR = (
    "no Pixer frame host configured; pass 'host', set PIXER_HOST / --host, "
    "use --sim-dir, or call pixer_discover"
)

_ERR_PARSE = -32700
_ERR_INVALID_REQUEST = -32600
_ERR_METHOD_NOT_FOUND = -32601
_ERR_INVALID_PARAMS = -32602
_ERR_INTERNAL = -32603
_ERR_RESOURCE_UNAVAILABLE = -32002


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_port(port: object, label: str = "port") -> int:
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError(f"{label} must be an integer between 1 and 65535")
    return port


@dataclass(frozen=True)
class McpConfig:
    host: Optional[str] = None
    port: int = _pixer.DEFAULT_PORT
    firmware: str = "partial"
    dither: str = "none"
    min_battery: Optional[int] = None
    sim_dir: Optional[Path] = None
    lock_wait: float = DEFAULT_MCP_LOCK_WAIT

    def __post_init__(self) -> None:
        if self.host is not None:
            if not isinstance(self.host, str):
                raise ValueError("host must be a string or None")
            cleaned = self.host.strip()
            object.__setattr__(self, "host", cleaned or None)
        _validate_port(self.port)
        if self.firmware not in FIRMWARE:
            raise ValueError(f"firmware must be one of {', '.join(FIRMWARE)}")
        if self.dither not in _pixer.DITHER_METHODS:
            raise ValueError(f"dither must be one of {', '.join(_pixer.DITHER_METHODS)}")
        if self.min_battery is not None and not (_is_int(self.min_battery) and 0 <= self.min_battery <= 100):
            raise ValueError("min_battery must be an integer from 0 to 100, or None")
        if self.sim_dir is not None:
            if isinstance(self.sim_dir, str):
                stripped = self.sim_dir.strip()
                object.__setattr__(self, "sim_dir", Path(stripped) if stripped else None)
            elif not isinstance(self.sim_dir, Path):
                raise ValueError("sim_dir must be a Path, string, or None")
        if not (_is_number(self.lock_wait) and 0 < float(self.lock_wait) < math.inf):
            raise ValueError("lock_wait must be a finite number above 0")
        object.__setattr__(self, "lock_wait", float(self.lock_wait))

    @classmethod
    def from_env(
        cls,
        *,
        host: Optional[str] = None,
        port: Optional[int] = None,
        firmware: Optional[str] = None,
        dither: Optional[str] = None,
        min_battery: Optional[int] = None,
        sim_dir: Optional[Union[str, Path]] = None,
        lock_wait: Optional[float] = None,
    ) -> McpConfig:
        env = os.environ
        resolved_host = host if host is not None else (env.get("PIXER_HOST", "").strip() or None)

        if port is not None:
            resolved_port = _validate_port(port)
        else:
            raw_port = env.get("PIXER_PORT", "").strip()
            if raw_port:
                try:
                    resolved_port = int(raw_port)
                except ValueError:
                    raise ValueError(f"invalid PIXER_PORT: {raw_port!r}") from None
                _validate_port(resolved_port, "PIXER_PORT")
            else:
                resolved_port = _pixer.DEFAULT_PORT

        resolved_firmware = firmware if firmware is not None else (env.get("PIXER_FIRMWARE", "").strip() or "partial")
        resolved_dither = dither if dither is not None else (env.get("PIXER_DITHER", "").strip() or "none")

        if min_battery is not None:
            resolved_min_battery: Optional[int] = min_battery
        else:
            raw_batt = env.get("PIXER_MIN_BATTERY", "").strip()
            if raw_batt:
                try:
                    resolved_min_battery = int(raw_batt)
                except ValueError:
                    raise ValueError(f"invalid PIXER_MIN_BATTERY: {raw_batt!r}") from None
            else:
                resolved_min_battery = None

        if sim_dir is not None:
            resolved_sim_dir: Optional[Path] = Path(sim_dir)
        else:
            raw_sim = env.get("PIXER_SIM_DIR", "").strip()
            resolved_sim_dir = Path(raw_sim) if raw_sim else None

        if lock_wait is not None:
            resolved_lock_wait: float = lock_wait
        else:
            raw_lock_wait = env.get("PIXER_LOCK_WAIT", "").strip()
            if raw_lock_wait:
                try:
                    resolved_lock_wait = float(raw_lock_wait)
                except ValueError:
                    raise ValueError(f"invalid PIXER_LOCK_WAIT: {raw_lock_wait!r}") from None
            else:
                resolved_lock_wait = DEFAULT_MCP_LOCK_WAIT

        return cls(
            host=resolved_host,
            port=resolved_port,
            firmware=resolved_firmware,
            dither=resolved_dither,
            min_battery=resolved_min_battery,
            sim_dir=resolved_sim_dir,
            lock_wait=resolved_lock_wait,
        )


class DisplayBackend(abc.ABC):
    """Display target abstraction shared by hardware and local PNG simulator modes."""

    @property
    @abc.abstractmethod
    def mode(self) -> str:
        """Backend identifier: 'hardware' or 'sim'."""

    @property
    @abc.abstractmethod
    def firmware(self) -> str:
        """Configured firmware capability mode."""

    @property
    @abc.abstractmethod
    def default_dither(self) -> str:
        """Default quantization/dither method."""

    @property
    def last_output_path(self) -> Optional[Path]:
        return None

    @abc.abstractmethod
    def info(self, *, host: Optional[str] = None, port: Optional[int] = None) -> FrameInfo:
        """Return device reachability, battery, firmware versions, and shown metadata."""

    @abc.abstractmethod
    def shown_png(self, *, host: Optional[str] = None, port: Optional[int] = None) -> Optional[bytes]:
        """Return an 8-bit grayscale PNG of the current screen, or None if unknown."""

    @abc.abstractmethod
    def show(
        self,
        image: object,
        *,
        clean: bool = False,
        fit: str = "cover",
        orientation: str = "auto",
        dither: Optional[str] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
    ) -> Update:
        """Display image, sending only what changed when supported."""

    @abc.abstractmethod
    def send(
        self,
        image: object,
        *,
        waveform: str,
        region: Optional[Region] = None,
        fit: str = "cover",
        orientation: str = "auto",
        dither: Optional[str] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
    ) -> Update:
        """Send image or explicit region with the requested waveform."""

    @abc.abstractmethod
    def clear(self, *, host: Optional[str] = None, port: Optional[int] = None) -> Update:
        """Clear the display to pure white with the stock redraw."""

    @abc.abstractmethod
    def preview(
        self,
        image: object,
        *,
        clean: bool = False,
        fit: str = "cover",
        orientation: str = "auto",
        dither: Optional[str] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
    ) -> PreviewResult:
        """Plan an update and render a preview PNG without mutating the display."""


class HardwareBackend(DisplayBackend):
    """DisplayBackend talking to a physical G+ Pixer frame over TCP."""

    def __init__(self, config: McpConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._clients: dict[tuple[str, int, str], Pixer] = {}

    @property
    def mode(self) -> str:
        return "hardware"

    @property
    def firmware(self) -> str:
        return self.config.firmware

    @property
    def default_dither(self) -> str:
        return self.config.dither

    def _client(
        self,
        *,
        host: Optional[str] = None,
        port: Optional[int] = None,
        dither: Optional[str] = None,
    ) -> Pixer:
        resolved_host = host.strip() if isinstance(host, str) else self.config.host
        if not resolved_host:
            raise PixerError(_NO_HOST_ERROR)
        resolved_port = self.config.port if port is None else _validate_port(port)
        resolved_dither = self.config.dither if dither is None else dither
        key = (resolved_host, resolved_port, resolved_dither)
        with self._lock:
            client = self._clients.get(key)
            if client is None:
                client = Pixer(
                    resolved_host,
                    resolved_port,
                    firmware=self.config.firmware,
                    dither=resolved_dither,
                    lock_wait=self.config.lock_wait,
                    min_battery=self.config.min_battery,
                )
                self._clients[key] = client
            return client

    def info(self, *, host: Optional[str] = None, port: Optional[int] = None) -> FrameInfo:
        return self._client(host=host, port=port).info()

    def shown_png(self, *, host: Optional[str] = None, port: Optional[int] = None) -> Optional[bytes]:
        return self._client(host=host, port=port).shown_png()

    def show(
        self,
        image: object,
        *,
        clean: bool = False,
        fit: str = "cover",
        orientation: str = "auto",
        dither: Optional[str] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
    ) -> Update:
        return self._client(host=host, port=port, dither=dither).show(
            image, clean=clean, fit=fit, orientation=orientation
        )

    def send(
        self,
        image: object,
        *,
        waveform: str,
        region: Optional[Region] = None,
        fit: str = "cover",
        orientation: str = "auto",
        dither: Optional[str] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
    ) -> Update:
        return self._client(host=host, port=port, dither=dither).send(
            image, waveform=waveform, region=region, fit=fit, orientation=orientation
        )

    def clear(self, *, host: Optional[str] = None, port: Optional[int] = None) -> Update:
        return self._client(host=host, port=port).clear()

    def preview(
        self,
        image: object,
        *,
        clean: bool = False,
        fit: str = "cover",
        orientation: str = "auto",
        dither: Optional[str] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
    ) -> PreviewResult:
        return self._client(host=host, port=port, dither=dither).preview(
            image, clean=clean, fit=fit, orientation=orientation
        )


class SimBackend(DisplayBackend):
    """Isolated local PNG simulator backend with hardware-equivalent partial update planning."""

    def __init__(
        self,
        sim_dir: Union[str, Path],
        firmware: str = "partial",
        dither: str = "none",
        *,
        full_after: Optional[float] = FULL_AFTER,
        full_every: Optional[int] = None,
    ) -> None:
        if firmware not in FIRMWARE:
            raise ValueError(f"firmware must be one of {', '.join(FIRMWARE)}")
        if dither not in _pixer.DITHER_METHODS:
            raise ValueError(f"dither must be one of {', '.join(_pixer.DITHER_METHODS)}")
        if full_after is not None and not (_is_number(full_after) and 0 < float(full_after) < math.inf):
            raise ValueError("full_after must be a number of seconds above 0, or None")
        if full_every is not None and not (_is_int(full_every) and full_every >= 1):
            raise ValueError("full_every must be a whole number from 1, or None")
        self.sim_dir = Path(sim_dir)
        self._firmware = firmware
        self._dither = dither
        self._full_after = float(full_after) if full_after is not None else None
        self._full_every = full_every
        self._renderer = SimRenderer(self.sim_dir, firmware=firmware)
        self._renderer.Init()
        self._lock = threading.Lock()
        self._last_packed: Optional[bytes] = None
        self._full_at: Optional[float] = None
        self._fast_updates = 0
        self._last_output_path: Optional[Path] = None

    def _current_shown(self) -> Optional[Shown]:
        if self._last_packed is None:
            return None
        return Shown(self._last_packed, self._full_at, self._fast_updates)

    @property
    def mode(self) -> str:
        return "sim"

    @property
    def firmware(self) -> str:
        return self._firmware

    @property
    def default_dither(self) -> str:
        return self._dither

    @property
    def last_output_path(self) -> Optional[Path]:
        with self._lock:
            return self._last_output_path

    def info(self, *, host: Optional[str] = None, port: Optional[int] = None) -> FrameInfo:
        with self._lock:
            return FrameInfo(
                host="sim",
                port=0,
                reachable=True,
                firmware_mode=self._firmware,
                battery=100,
                ble_firmware="sim",
                display_firmware="sim",
                mcu_firmware=f"sim-{self._firmware}",
                shown_at=self._full_at,
                fast_updates=self._fast_updates,
                has_shown=self._last_packed is not None,
            )

    def shown_png(self, *, host: Optional[str] = None, port: Optional[int] = None) -> Optional[bytes]:
        with self._lock:
            packed = self._last_packed
        if packed is None:
            return None
        return frame_to_png(packed, frame="sim")

    def show(
        self,
        image: object,
        *,
        clean: bool = False,
        fit: str = "cover",
        orientation: str = "auto",
        dither: Optional[str] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
    ) -> Update:
        packed, _, _ = encode_image(image, dither=self._dither if dither is None else dither, fit=fit, orientation=orientation)
        with self._lock:
            shown = self._current_shown()
            update = _plan_for_shown(
                shown,
                packed,
                self._firmware,
                clean=clean,
                full_after=self._full_after,
                full_every=self._full_every,
            )
            if update.kind == "none":
                return update
            if update.kind == "region" and update.region is not None:
                result = self._renderer.FlushPartial(packed, update.region)
            else:
                result = self._renderer.FlushFull(packed)
            if update.waveform in (REPLACE, CLEAN) or (update.kind == "region" and result.mode == "full"):
                self._fast_updates = 0
                self._full_at = time.time()
            elif shown is not None and shown.full_at is not None:
                self._fast_updates = shown.fast + 1
                self._full_at = shown.full_at
            else:
                self._fast_updates = 0
                self._full_at = None
            self._last_packed = packed
            self._last_output_path = result.output_path
            return update

    def send(
        self,
        image: object,
        *,
        waveform: str,
        region: Optional[Region] = None,
        fit: str = "cover",
        orientation: str = "auto",
        dither: Optional[str] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
    ) -> Update:
        if waveform not in WAVEFORMS:
            raise ValueError(f"waveform must be one of {', '.join(WAVEFORMS)}")
        if self._firmware == "stock" and waveform != CLEAN:
            raise ValueError('stock firmware ignores the waveform; send with waveform="d"')
        if region is not None:
            if self._firmware != "partial":
                raise ValueError('a region needs firmware="partial"')
            if waveform == CLEAN:
                raise ValueError('a region needs a digit waveform: "d" fills the whole panel white first')
            if len(region) != 4 or not all(_is_int(value) for value in region):
                raise ValueError("a region is four whole numbers: x, y, width, height")
            if min(region[:2]) < 0 or min(region[2:]) < 1:
                raise ValueError("a region needs x and y from 0, and a width and height from 1")

        packed, width, height = encode_image(
            image, dither=self._dither if dither is None else dither, fit=fit, orientation=orientation
        )
        with self._lock:
            if region is None:
                result = self._renderer.FlushFull(packed)
                self._last_packed = packed
                self._full_at = time.time() if waveform in (REPLACE, CLEAN) else None
                self._fast_updates = 0
                self._last_output_path = result.output_path
                return Update("full", None, waveform, len(packed))

            area = _pixer.panel_region(Region(*region), width, height)
            result = self._renderer.FlushPartial(packed, area)
            self._last_packed = None
            self._full_at = None
            self._fast_updates = 0
            self._last_output_path = result.output_path
            return Update("region", area, waveform, area.width * area.height // 2)

    def clear(self, *, host: Optional[str] = None, port: Optional[int] = None) -> Update:
        white = b"\xff" * FRAME_BYTES
        with self._lock:
            result = self._renderer.FlushFull(white)
            self._last_packed = white
            self._full_at = time.time()
            self._fast_updates = 0
            self._last_output_path = result.output_path
            return Update("full", None, CLEAN, len(white))

    def preview(
        self,
        image: object,
        *,
        clean: bool = False,
        fit: str = "cover",
        orientation: str = "auto",
        dither: Optional[str] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
    ) -> PreviewResult:
        packed, width, height = encode_image(
            image, dither=self._dither if dither is None else dither, fit=fit, orientation=orientation
        )
        with self._lock:
            update = _plan_for_shown(
                self._current_shown(),
                packed,
                self._firmware,
                clean=clean,
                full_after=self._full_after,
                full_every=self._full_every,
            )
        png = _pixer.gray_png(_pixer.unpack_4bit(packed, width, height), width, height, frame="sim")
        return PreviewResult(update=update, png=png, packed=packed, width=width, height=height)


@dataclass(frozen=True)
class ToolOutcome:
    payload: dict[str, object]
    image_png: Optional[bytes] = None
    is_error: bool = False


@dataclass(frozen=True)
class ToolSpec:
    name: str
    title: str
    description: str
    input_schema: dict[str, object]
    annotations: dict[str, object]
    handler: Callable[[dict[str, object]], ToolOutcome]


@dataclass(frozen=True)
class ResourceSpec:
    uri: str
    name: str
    description: str
    mime_type: str
    reader: Callable[[], dict[str, object]]


@dataclass(frozen=True)
class PromptSpec:
    name: str
    description: str
    arguments: tuple[dict[str, object], ...]
    builder: Callable[[dict[str, object]], dict[str, object]]


def _req_str(args: Mapping[str, object], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str):
        raise ValueError(f"'{key}' must be a string")
    return value


def _opt_str(args: Mapping[str, object], key: str, default: Optional[str] = None) -> Optional[str]:
    if key not in args or args[key] is None:
        return default
    value = args[key]
    if not isinstance(value, str):
        raise ValueError(f"'{key}' must be a string")
    return value


def _opt_bool(args: Mapping[str, object], key: str, default: Optional[bool] = False) -> Optional[bool]:
    if key not in args or args[key] is None:
        return default
    value = args[key]
    if not isinstance(value, bool):
        raise ValueError(f"'{key}' must be a boolean")
    return value


def _opt_int(args: Mapping[str, object], key: str, default: Optional[int] = None) -> Optional[int]:
    if key not in args or args[key] is None:
        return default
    value = args[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"'{key}' must be an integer")
    return value


def _opt_float(args: Mapping[str, object], key: str, default: Optional[float] = None) -> Optional[float]:
    if key not in args or args[key] is None:
        return default
    value = args[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"'{key}' must be a number")
    return float(value)


def _opt_str_list(args: Mapping[str, object], key: str) -> tuple[str, ...]:
    if key not in args or args[key] is None:
        return ()
    value = args[key]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"'{key}' must be a list of strings")
    return tuple(value)


def _parse_region(value: object) -> Optional[Region]:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError("'region' must be an object with keys x, y, width, height")
    coords: list[int] = []
    for field in ("x", "y", "width", "height"):
        raw = value.get(field)
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise ValueError(f"region.{field} must be an integer")
        coords.append(raw)
    return Region(*coords)


def _decode_base64_image(encoded: str) -> bytes:
    cleaned = encoded.strip()
    if not cleaned:
        raise ValueError("'image_base64' must not be empty")
    if cleaned.startswith("data:") and "," in cleaned:
        _, cleaned = cleaned.split(",", 1)
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("invalid base64 data in 'image_base64'") from None
    if not raw:
        raise ValueError("'image_base64' decoded to empty bytes")
    if len(raw) > MAX_BASE64_IMAGE_BYTES:
        raise ValueError(f"decoded image exceeds {MAX_BASE64_IMAGE_BYTES} byte limit")
    return raw


def _parse_image_source(args: Mapping[str, object]) -> Union[Path, bytes]:
    path = _opt_str(args, "path")
    encoded = _opt_str(args, "image_base64")
    if bool(path) == bool(encoded):
        raise ValueError("provide exactly one of 'path' or 'image_base64'")
    if path is not None:
        return Path(path)
    return _decode_base64_image(encoded or "")


def _parse_text_spec(args: Mapping[str, object]) -> TextSpec:
    body = _req_str(args, "body")
    font_size = _opt_int(args, "font_size", 56)
    return TextSpec(
        body=body,
        title=_opt_str(args, "title", "") or "",
        subtitle=_opt_str(args, "subtitle", "") or "",
        footer=_opt_str(args, "footer", "") or "",
        align=_opt_str(args, "align", "left") or "left",
        font_size=56 if font_size is None else font_size,
        theme=RenderTheme(
            invert=bool(_opt_bool(args, "invert", False)),
            font_path=_opt_str(args, "font_path"),
        ),
    )


def _parse_dashboard_sections(raw_sections: object) -> tuple[DashboardSection, ...]:
    if not isinstance(raw_sections, list):
        raise ValueError("'sections' must be a list of 1 to 6 section objects")
    parsed: list[DashboardSection] = []
    for idx, entry in enumerate(raw_sections):
        if not isinstance(entry, Mapping):
            raise ValueError(f"sections[{idx}] must be an object")
        title = entry.get("title")
        if not isinstance(title, str):
            raise ValueError(f"sections[{idx}].title must be a string")
        items = _opt_str_list(entry, "items")
        value = _opt_str(entry, "value", "") or ""
        detail = _opt_str(entry, "detail", "") or ""
        parsed.append(DashboardSection(title=title, items=items, value=value, detail=detail))
    return tuple(parsed)


def _update_dict(update: Update) -> dict[str, object]:
    region_obj: Optional[dict[str, int]] = None
    if update.region is not None:
        region_obj = {
            "x": update.region.x,
            "y": update.region.y,
            "width": update.region.width,
            "height": update.region.height,
        }
    return {
        "kind": update.kind,
        "region": region_obj,
        "waveform": update.waveform,
        "sent": update.sent,
    }


def _frame_info_dict(info: FrameInfo) -> dict[str, object]:
    return {
        "host": info.host,
        "port": info.port,
        "reachable": info.reachable,
        "firmware_mode": info.firmware_mode,
        "battery": info.battery,
        "ble_firmware": info.ble_firmware,
        "display_firmware": info.display_firmware,
        "mcu_firmware": info.mcu_firmware,
        "shown_at": info.shown_at,
        "fast_updates": info.fast_updates,
        "has_shown": info.has_shown,
    }


def _jsonrpc_result(msg_id: object, result: dict[str, object]) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _jsonrpc_error(msg_id: object, code: int, message: str) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _format_tool_outcome(outcome: ToolOutcome) -> dict[str, object]:
    content: list[dict[str, object]] = [
        {"type": "text", "text": json.dumps(outcome.payload, ensure_ascii=False)}
    ]
    if outcome.image_png is not None:
        content.append(
            {
                "type": "image",
                "data": base64.b64encode(outcome.image_png).decode("ascii"),
                "mimeType": "image/png",
            }
        )
    result: dict[str, object] = {"content": content}
    if outcome.is_error:
        result["isError"] = True
    return result


def _host_port_props() -> dict[str, object]:
    return {
        "host": {"type": "string", "description": "Optional Pixer frame IP/hostname override."},
        "port": {"type": "integer", "minimum": 1, "maximum": 65535, "description": "Optional TCP port override."},
    }


def _render_common_props() -> dict[str, object]:
    return {
        "invert": {"type": "boolean", "default": False, "description": "Invert to dark background with light text."},
        "font_path": {"type": "string", "description": "Optional path to a TrueType/OpenType font file (Pillow backend)."},
        "clean": {"type": "boolean", "default": False, "description": "Force stock full white-fill redraw."},
        "dry_run": {"type": "boolean", "default": False, "description": "Preview and plan without updating the display."},
        "include_image": {
            "type": "boolean",
            "description": "Include rendered PNG in tool output (defaults to true for dry_run, false otherwise).",
        },
        "backend": {
            "type": "string",
            "enum": list(BACKENDS),
            "default": "auto",
            "description": "Rendering backend: auto, pillow, or zero-dependency bitmap.",
        },
        **_host_port_props(),
    }


class McpServer:
    """Zero-dependency MCP JSON-RPC 2.0 server backed by a DisplayBackend."""

    def __init__(
        self,
        config: Optional[McpConfig] = None,
        *,
        backend: Optional[DisplayBackend] = None,
    ) -> None:
        self.config = config or McpConfig()
        if backend is not None:
            self.backend = backend
        elif self.config.sim_dir is not None:
            self.backend = SimBackend(
                self.config.sim_dir,
                firmware=self.config.firmware,
                dither=self.config.dither,
            )
        else:
            self.backend = HardwareBackend(self.config)

        self._tools: dict[str, ToolSpec] = {spec.name: spec for spec in self._build_tools()}
        self._resources: dict[str, ResourceSpec] = {spec.uri: spec for spec in self._build_resources()}
        self._prompts: dict[str, PromptSpec] = {spec.name: spec for spec in self._build_prompts()}
        self._rpc_handlers: dict[str, Callable[[dict[str, object]], dict[str, object]]] = {
            "initialize": self._rpc_initialize,
            "ping": self._rpc_ping,
            "tools/list": self._rpc_tools_list,
            "tools/call": self._rpc_tools_call,
            "resources/list": self._rpc_resources_list,
            "resources/read": self._rpc_resources_read,
            "prompts/list": self._rpc_prompts_list,
            "prompts/get": self._rpc_prompts_get,
        }

    def handle_message(
        self, message: object
    ) -> Optional[Union[dict[str, object], list[dict[str, object]]]]:
        if isinstance(message, list):
            if not message:
                return _jsonrpc_error(None, _ERR_INVALID_REQUEST, "empty batch request")
            responses: list[dict[str, object]] = []
            for item in message:
                response = self._handle_single(item)
                if response is not None:
                    responses.append(response)
            return responses if responses else None
        return self._handle_single(message)

    def _handle_single(self, message: object) -> Optional[dict[str, object]]:
        if not isinstance(message, dict):
            return _jsonrpc_error(None, _ERR_INVALID_REQUEST, "JSON-RPC message must be an object")
        has_id = "id" in message
        msg_id = message.get("id")
        if message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return _jsonrpc_error(msg_id if has_id else None, _ERR_INVALID_REQUEST, "invalid JSON-RPC 2.0 request")

        method = message["method"]
        if method in ("notifications/initialized", "notifications/cancelled") or not has_id:
            return None

        params = message.get("params")
        if params is None:
            params_dict: dict[str, object] = {}
        elif isinstance(params, dict):
            params_dict = params
        else:
            return _jsonrpc_error(msg_id, _ERR_INVALID_PARAMS, "params must be an object")

        handler = self._rpc_handlers.get(method)
        if handler is None:
            return _jsonrpc_error(msg_id, _ERR_METHOD_NOT_FOUND, f"unknown method: {method}")

        try:
            result = handler(params_dict)
        except _RpcError as exc:
            return _jsonrpc_error(msg_id, exc.code, exc.message)
        except Exception:
            return _jsonrpc_error(msg_id, _ERR_INTERNAL, "internal server error")
        return _jsonrpc_result(msg_id, result)

    def _rpc_initialize(self, params: dict[str, object]) -> dict[str, object]:
        requested = params.get("protocolVersion")
        version = requested if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0]
        return {
            "protocolVersion": version,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
                "prompts": {"listChanged": False},
            },
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": (
                "Controls a G+ Pixer 7.8-inch e-paper frame (1872x1404, 16-level grayscale). "
                "Use pixer_show_text, pixer_show_card, or pixer_show_dashboard for clean layouts. "
                "On partial firmware, small changes update flash-free; use dry_run=true or pixer_plan_update "
                "to inspect a render and update plan without mutating the screen."
            ),
        }

    def _rpc_ping(self, params: dict[str, object]) -> dict[str, object]:
        return {}

    def _rpc_tools_list(self, params: dict[str, object]) -> dict[str, object]:
        return {
            "tools": [
                {
                    "name": spec.name,
                    "title": spec.title,
                    "description": spec.description,
                    "inputSchema": spec.input_schema,
                    "annotations": spec.annotations,
                }
                for spec in self._tools.values()
            ]
        }

    def _rpc_tools_call(self, params: dict[str, object]) -> dict[str, object]:
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise _RpcError(_ERR_INVALID_PARAMS, "tools/call requires a non-empty string 'name'")
        arguments = params.get("arguments")
        if arguments is None:
            args: dict[str, object] = {}
        elif isinstance(arguments, dict):
            args = arguments
        else:
            raise _RpcError(_ERR_INVALID_PARAMS, "tools/call 'arguments' must be an object")

        spec = self._tools.get(name)
        if spec is None:
            raise _RpcError(_ERR_INVALID_PARAMS, f"unknown tool: {name}")

        try:
            outcome = spec.handler(args)
        except (ValueError, TypeError, PixerError, ImportError, OSError) as exc:
            outcome = ToolOutcome(payload={"error": str(exc)}, is_error=True)
        return _format_tool_outcome(outcome)

    def _rpc_resources_list(self, params: dict[str, object]) -> dict[str, object]:
        return {
            "resources": [
                {
                    "uri": spec.uri,
                    "name": spec.name,
                    "description": spec.description,
                    "mimeType": spec.mime_type,
                }
                for spec in self._resources.values()
            ]
        }

    def _rpc_resources_read(self, params: dict[str, object]) -> dict[str, object]:
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            raise _RpcError(_ERR_INVALID_PARAMS, "resources/read requires a string 'uri'")
        spec = self._resources.get(uri)
        if spec is None:
            raise _RpcError(_ERR_INVALID_PARAMS, f"unknown resource: {uri}")
        try:
            item = spec.reader()
        except (PixerError, OSError, ValueError) as exc:
            raise _RpcError(_ERR_RESOURCE_UNAVAILABLE, str(exc)) from None
        return {"contents": [item]}

    def _rpc_prompts_list(self, params: dict[str, object]) -> dict[str, object]:
        return {
            "prompts": [
                {
                    "name": spec.name,
                    "description": spec.description,
                    "arguments": list(spec.arguments),
                }
                for spec in self._prompts.values()
            ]
        }

    def _rpc_prompts_get(self, params: dict[str, object]) -> dict[str, object]:
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise _RpcError(_ERR_INVALID_PARAMS, "prompts/get requires a string 'name'")
        arguments = params.get("arguments")
        if arguments is None:
            args: dict[str, object] = {}
        elif isinstance(arguments, dict):
            args = arguments
        else:
            raise _RpcError(_ERR_INVALID_PARAMS, "prompts/get 'arguments' must be an object")

        spec = self._prompts.get(name)
        if spec is None:
            raise _RpcError(_ERR_INVALID_PARAMS, f"unknown prompt: {name}")
        try:
            return spec.builder(args)
        except ValueError as exc:
            raise _RpcError(_ERR_INVALID_PARAMS, str(exc)) from None

    def _dispatch_rendered(
        self,
        rendered: RenderResult,
        *,
        clean: bool,
        dry_run: bool,
        include_image: Optional[bool],
        host: Optional[str],
        port: Optional[int],
    ) -> ToolOutcome:
        want_image = dry_run if include_image is None else include_image
        if dry_run:
            result = self.backend.preview(rendered, clean=clean, host=host, port=port)
            payload: dict[str, object] = {
                "mode": self.backend.mode,
                "dry_run": True,
                "render_backend": rendered.backend,
                "width": result.width,
                "height": result.height,
                "update": _update_dict(result.update),
            }
            image_png = result.png if want_image else None
        else:
            update = self.backend.show(rendered, clean=clean, host=host, port=port)
            payload = {
                "mode": self.backend.mode,
                "dry_run": False,
                "render_backend": rendered.backend,
                "width": rendered.width,
                "height": rendered.height,
                "update": _update_dict(update),
            }
            if update.kind != "none" and self.backend.last_output_path is not None:
                payload["output_path"] = str(self.backend.last_output_path)
            image_png = rendered.to_png(frame=self.backend.mode) if want_image else None

        if rendered.has_non_ascii and rendered.backend == "bitmap":
            payload["warning"] = NON_ASCII_WARNING
        return ToolOutcome(payload=payload, image_png=image_png)

    def _tool_discover(self, args: dict[str, object]) -> ToolOutcome:
        network = _opt_str(args, "network")
        port = _opt_int(args, "port", self.config.port)
        assert port is not None
        _validate_port(port)
        hosts = discover(network=network, port=port)
        return ToolOutcome(
            payload={"hosts": hosts, "count": len(hosts), "network": network, "port": port}
        )

    def _tool_status(self, args: dict[str, object]) -> ToolOutcome:
        info = self.backend.info(host=_opt_str(args, "host"), port=_opt_int(args, "port"))
        payload: dict[str, object] = {
            "mode": self.backend.mode,
            "pillow_available": has_pillow(),
            **_frame_info_dict(info),
        }
        if self.config.sim_dir is not None:
            payload["sim_dir"] = str(self.config.sim_dir)
        return ToolOutcome(payload=payload)

    def _tool_get_screen(self, args: dict[str, object]) -> ToolOutcome:
        include_image = _opt_bool(args, "include_image", True)
        png = self.backend.shown_png(host=_opt_str(args, "host"), port=_opt_int(args, "port"))
        if png is None:
            return ToolOutcome(payload={"has_screen": False, "mode": self.backend.mode})
        return ToolOutcome(
            payload={
                "has_screen": True,
                "mode": self.backend.mode,
                "width": PANEL[0],
                "height": PANEL[1],
                "bytes": len(png),
            },
            image_png=png if include_image else None,
        )

    def _tool_show_text(self, args: dict[str, object]) -> ToolOutcome:
        spec = _parse_text_spec(args)
        render_backend = _opt_str(args, "backend", "auto") or "auto"
        rendered = render_text(spec, dither=self.backend.default_dither, backend=render_backend)
        return self._dispatch_rendered(
            rendered,
            clean=bool(_opt_bool(args, "clean", False)),
            dry_run=bool(_opt_bool(args, "dry_run", False)),
            include_image=_opt_bool(args, "include_image", None),
            host=_opt_str(args, "host"),
            port=_opt_int(args, "port"),
        )

    def _tool_show_card(self, args: dict[str, object]) -> ToolOutcome:
        spec = CardSpec(
            title=_req_str(args, "title"),
            body=_opt_str(args, "body", "") or "",
            badge=_opt_str(args, "badge", "") or "",
            items=_opt_str_list(args, "items"),
            progress=_opt_float(args, "progress"),
            footer=_opt_str(args, "footer", "") or "",
            theme=RenderTheme(
                invert=bool(_opt_bool(args, "invert", False)),
                font_path=_opt_str(args, "font_path"),
            ),
        )
        render_backend = _opt_str(args, "backend", "auto") or "auto"
        rendered = render_card(spec, dither=self.backend.default_dither, backend=render_backend)
        return self._dispatch_rendered(
            rendered,
            clean=bool(_opt_bool(args, "clean", False)),
            dry_run=bool(_opt_bool(args, "dry_run", False)),
            include_image=_opt_bool(args, "include_image", None),
            host=_opt_str(args, "host"),
            port=_opt_int(args, "port"),
        )

    def _tool_show_dashboard(self, args: dict[str, object]) -> ToolOutcome:
        if "sections" not in args:
            raise ValueError("'sections' is required")
        spec = DashboardSpec(
            title=_req_str(args, "title"),
            sections=_parse_dashboard_sections(args["sections"]),
            subtitle=_opt_str(args, "subtitle", "") or "",
            footer=_opt_str(args, "footer", "") or "",
            theme=RenderTheme(
                invert=bool(_opt_bool(args, "invert", False)),
                font_path=_opt_str(args, "font_path"),
            ),
        )
        render_backend = _opt_str(args, "backend", "auto") or "auto"
        rendered = render_dashboard(spec, dither=self.backend.default_dither, backend=render_backend)
        return self._dispatch_rendered(
            rendered,
            clean=bool(_opt_bool(args, "clean", False)),
            dry_run=bool(_opt_bool(args, "dry_run", False)),
            include_image=_opt_bool(args, "include_image", None),
            host=_opt_str(args, "host"),
            port=_opt_int(args, "port"),
        )

    def _tool_show_image(self, args: dict[str, object]) -> ToolOutcome:
        source = _parse_image_source(args)
        fit = _opt_str(args, "fit", "cover") or "cover"
        orientation = _opt_str(args, "orientation", "auto") or "auto"
        dither = _opt_str(args, "dither")
        clean = bool(_opt_bool(args, "clean", False))
        dry_run = bool(_opt_bool(args, "dry_run", False))
        include_image = _opt_bool(args, "include_image", None)
        want_image = dry_run if include_image is None else include_image
        host = _opt_str(args, "host")
        port = _opt_int(args, "port")

        if dry_run:
            result = self.backend.preview(
                source, clean=clean, fit=fit, orientation=orientation, dither=dither, host=host, port=port
            )
            return ToolOutcome(
                payload={
                    "mode": self.backend.mode,
                    "dry_run": True,
                    "width": result.width,
                    "height": result.height,
                    "update": _update_dict(result.update),
                },
                image_png=result.png if want_image else None,
            )

        update = self.backend.show(
            source, clean=clean, fit=fit, orientation=orientation, dither=dither, host=host, port=port
        )
        payload: dict[str, object] = {
            "mode": self.backend.mode,
            "dry_run": False,
            "update": _update_dict(update),
        }
        if update.kind != "none" and self.backend.last_output_path is not None:
            payload["output_path"] = str(self.backend.last_output_path)
        image_png = self.backend.shown_png(host=host, port=port) if want_image else None
        return ToolOutcome(payload=payload, image_png=image_png)

    def _tool_send_region(self, args: dict[str, object]) -> ToolOutcome:
        source = _parse_image_source(args)
        waveform = _req_str(args, "waveform")
        region = _parse_region(args.get("region"))
        fit = _opt_str(args, "fit", "cover") or "cover"
        orientation = _opt_str(args, "orientation", "auto") or "auto"
        dither = _opt_str(args, "dither")
        host = _opt_str(args, "host")
        port = _opt_int(args, "port")

        update = self.backend.send(
            source,
            waveform=waveform,
            region=region,
            fit=fit,
            orientation=orientation,
            dither=dither,
            host=host,
            port=port,
        )
        payload: dict[str, object] = {
            "mode": self.backend.mode,
            "update": _update_dict(update),
        }
        if self.backend.last_output_path is not None:
            payload["output_path"] = str(self.backend.last_output_path)
        return ToolOutcome(payload=payload)

    def _tool_clear(self, args: dict[str, object]) -> ToolOutcome:
        update = self.backend.clear(host=_opt_str(args, "host"), port=_opt_int(args, "port"))
        payload: dict[str, object] = {
            "mode": self.backend.mode,
            "update": _update_dict(update),
        }
        if self.backend.last_output_path is not None:
            payload["output_path"] = str(self.backend.last_output_path)
        return ToolOutcome(payload=payload)

    def _tool_plan_update(self, args: dict[str, object]) -> ToolOutcome:
        has_path = args.get("path") is not None
        has_b64 = args.get("image_base64") is not None
        has_text = args.get("text") is not None
        if int(has_path) + int(has_b64) + int(has_text) != 1:
            raise ValueError("provide exactly one of 'path', 'image_base64', or 'text'")

        fit = _opt_str(args, "fit", "cover") or "cover"
        orientation = _opt_str(args, "orientation", "auto") or "auto"
        dither = _opt_str(args, "dither")
        clean = bool(_opt_bool(args, "clean", False))
        include_image = bool(_opt_bool(args, "include_image", False))
        host = _opt_str(args, "host")
        port = _opt_int(args, "port")

        rendered: Optional[RenderResult] = None
        if has_text:
            raw_text = args["text"]
            if not isinstance(raw_text, Mapping):
                raise ValueError("'text' must be an object containing at least 'body'")
            spec = _parse_text_spec(raw_text)
            render_backend = _opt_str(raw_text, "backend", "auto") or "auto"
            rendered = render_text(
                spec,
                dither=self.backend.default_dither if dither is None else dither,
                backend=render_backend,
            )
            source: object = rendered
        else:
            source = _parse_image_source(args)

        result = self.backend.preview(
            source, clean=clean, fit=fit, orientation=orientation, dither=dither, host=host, port=port
        )
        payload: dict[str, object] = {
            "mode": self.backend.mode,
            "dry_run": True,
            "width": result.width,
            "height": result.height,
            "update": _update_dict(result.update),
        }
        if rendered is not None:
            payload["render_backend"] = rendered.backend
            if rendered.has_non_ascii and rendered.backend == "bitmap":
                payload["warning"] = NON_ASCII_WARNING
        return ToolOutcome(payload=payload, image_png=result.png if include_image else None)

    def _build_tools(self) -> tuple[ToolSpec, ...]:
        ro_local = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
        rw_idem = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
        rw_non_idem = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}

        text_props = {
            "body": {"type": "string", "description": "Main body text to display."},
            "title": {"type": "string", "description": "Optional heading displayed at the top."},
            "subtitle": {"type": "string", "description": "Optional subtitle under the title."},
            "footer": {"type": "string", "description": "Optional footer line along the bottom."},
            "align": {"type": "string", "enum": list(ALIGNMENTS), "default": "left"},
            "font_size": {"type": "integer", "minimum": 16, "maximum": 160, "default": 56},
        }
        image_props = {
            "path": {"type": "string", "description": "Path to a local image file (PNG/JPEG/HEIF/PGM)."},
            "image_base64": {"type": "string", "description": "Base64-encoded image bytes or raw 4-bit framebuffer."},
            "fit": {"type": "string", "enum": list(_pixer.FITS), "default": "cover"},
            "orientation": {"type": "string", "enum": list(_pixer.ORIENTATIONS), "default": "auto"},
            "dither": {"type": "string", "enum": list(_pixer.DITHER_METHODS)},
        }

        return (
            ToolSpec(
                name="pixer_discover",
                title="Discover Pixer Frames",
                description="Scan a local IPv4 network for reachable G+ Pixer e-paper frames.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "network": {"type": "string", "description": "Optional CIDR network, e.g. '10.1.7.0/24'."},
                        "port": {"type": "integer", "minimum": 1, "maximum": 65535, "default": _pixer.DEFAULT_PORT},
                    },
                    "additionalProperties": False,
                },
                annotations={
                    "readOnlyHint": True,
                    "destructiveHint": False,
                    "idempotentHint": True,
                    "openWorldHint": True,
                },
                handler=self._tool_discover,
            ),
            ToolSpec(
                name="pixer_status",
                title="Read Pixer Status",
                description="Read frame reachability, battery level, firmware versions, and local update metadata.",
                input_schema={
                    "type": "object",
                    "properties": _host_port_props(),
                    "additionalProperties": False,
                },
                annotations=ro_local,
                handler=self._tool_status,
            ),
            ToolSpec(
                name="pixer_get_screen",
                title="Get Current Screen Image",
                description="Return metadata and an optional 8-bit grayscale PNG of what the frame currently shows.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "include_image": {"type": "boolean", "default": True},
                        **_host_port_props(),
                    },
                    "additionalProperties": False,
                },
                annotations=ro_local,
                handler=self._tool_get_screen,
            ),
            ToolSpec(
                name="pixer_show_text",
                title="Display Text Layout",
                description="Render and display a clean e-ink text layout on the 1872x1404 panel.",
                input_schema={
                    "type": "object",
                    "required": ["body"],
                    "properties": {**text_props, **_render_common_props()},
                    "additionalProperties": False,
                },
                annotations=rw_idem,
                handler=self._tool_show_text,
            ),
            ToolSpec(
                name="pixer_show_card",
                title="Display Framed Card",
                description="Render and display a framed card with optional badge, bullet items, and progress bar.",
                input_schema={
                    "type": "object",
                    "required": ["title"],
                    "properties": {
                        "title": {"type": "string", "description": "Card title."},
                        "body": {"type": "string", "description": "Optional summary paragraph."},
                        "badge": {"type": "string", "description": "Optional top-right status badge."},
                        "items": {"type": "array", "items": {"type": "string"}, "description": "Optional bullet items."},
                        "progress": {"type": "number", "minimum": 0.0, "maximum": 1.0, "description": "Optional 0..1 progress bar."},
                        "footer": {"type": "string", "description": "Optional footer text."},
                        **_render_common_props(),
                    },
                    "additionalProperties": False,
                },
                annotations=rw_idem,
                handler=self._tool_show_card,
            ),
            ToolSpec(
                name="pixer_show_dashboard",
                title="Display Multi-Section Dashboard",
                description="Render and display a 1-to-6 section KPI/list dashboard layout.",
                input_schema={
                    "type": "object",
                    "required": ["title", "sections"],
                    "properties": {
                        "title": {"type": "string", "description": "Dashboard title."},
                        "subtitle": {"type": "string", "description": "Optional subtitle."},
                        "footer": {"type": "string", "description": "Optional footer text."},
                        "sections": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 6,
                            "items": {
                                "type": "object",
                                "required": ["title"],
                                "properties": {
                                    "title": {"type": "string"},
                                    "value": {"type": "string"},
                                    "detail": {"type": "string"},
                                    "items": {"type": "array", "items": {"type": "string"}},
                                },
                                "additionalProperties": False,
                            },
                        },
                        **_render_common_props(),
                    },
                    "additionalProperties": False,
                },
                annotations=rw_idem,
                handler=self._tool_show_dashboard,
            ),
            ToolSpec(
                name="pixer_show_image",
                title="Display Image",
                description="Encode and display a local image file or base64 image payload, sending only what changed.",
                input_schema={
                    "type": "object",
                    "properties": {
                        **image_props,
                        "clean": {"type": "boolean", "default": False},
                        "dry_run": {"type": "boolean", "default": False},
                        "include_image": {"type": "boolean"},
                        **_host_port_props(),
                    },
                    "additionalProperties": False,
                },
                annotations=rw_idem,
                handler=self._tool_show_image,
            ),
            ToolSpec(
                name="pixer_send_region",
                title="Send Explicit Waveform or Region",
                description="Send an image or explicit rectangle directly with a chosen display waveform.",
                input_schema={
                    "type": "object",
                    "required": ["waveform"],
                    "properties": {
                        **image_props,
                        "waveform": {"type": "string", "enum": list(WAVEFORMS)},
                        "region": {
                            "type": "object",
                            "required": ["x", "y", "width", "height"],
                            "properties": {
                                "x": {"type": "integer", "minimum": 0},
                                "y": {"type": "integer", "minimum": 0},
                                "width": {"type": "integer", "minimum": 1},
                                "height": {"type": "integer", "minimum": 1},
                            },
                            "additionalProperties": False,
                        },
                        **_host_port_props(),
                    },
                    "additionalProperties": False,
                },
                annotations=rw_non_idem,
                handler=self._tool_send_region,
            ),
            ToolSpec(
                name="pixer_clear",
                title="Clear Pixer Screen",
                description="Turn the entire 1872x1404 panel white using the stock clean redraw.",
                input_schema={
                    "type": "object",
                    "properties": _host_port_props(),
                    "additionalProperties": False,
                },
                annotations=rw_idem,
                handler=self._tool_clear,
            ),
            ToolSpec(
                name="pixer_plan_update",
                title="Plan Frame Update",
                description="Compute the exact full/partial/no-op update plan for an image or text without changing the display.",
                input_schema={
                    "type": "object",
                    "properties": {
                        **image_props,
                        "text": {
                            "type": "object",
                            "required": ["body"],
                            "properties": {
                                **text_props,
                                "invert": {"type": "boolean", "default": False},
                                "font_path": {"type": "string"},
                                "backend": {"type": "string", "enum": list(BACKENDS), "default": "auto"},
                            },
                            "additionalProperties": False,
                        },
                        "clean": {"type": "boolean", "default": False},
                        "include_image": {"type": "boolean", "default": False},
                        **_host_port_props(),
                    },
                    "additionalProperties": False,
                },
                annotations=ro_local,
                handler=self._tool_plan_update,
            ),
        )

    def _read_device_info(self) -> dict[str, object]:
        if self.backend.mode == "hardware" and self.config.host is None:
            payload: dict[str, object] = {
                "mode": "hardware",
                "configured": False,
                "error": _NO_HOST_ERROR,
            }
        else:
            try:
                info = self.backend.info()
                payload = {"mode": self.backend.mode, "configured": True, **_frame_info_dict(info)}
            except FrameBusy as exc:
                payload = {
                    "mode": self.backend.mode,
                    "configured": True,
                    "busy": True,
                    "reachable": False,
                    "error": str(exc),
                }
            except PixerError as exc:
                payload = {
                    "mode": self.backend.mode,
                    "configured": True,
                    "reachable": False,
                    "error": str(exc),
                }
        return {
            "uri": "pixer://device/info",
            "mimeType": "application/json",
            "text": json.dumps(payload, ensure_ascii=False),
        }

    def _read_device_capabilities(self) -> dict[str, object]:
        payload = {
            "panel": {
                "width": PANEL[0],
                "height": PANEL[1],
                "grayscale_levels": 16,
                "frame_bytes": FRAME_BYTES,
            },
            "mode": self.backend.mode,
            "firmware_mode": self.backend.firmware,
            "supported_firmware_modes": list(FIRMWARE),
            "dither_methods": list(_pixer.DITHER_METHODS),
            "waveforms": list(WAVEFORMS),
            "fits": list(_pixer.FITS),
            "orientations": list(_pixer.ORIENTATIONS),
            "render_backends": list(BACKENDS),
            "pillow_available": has_pillow(),
        }
        return {
            "uri": "pixer://device/capabilities",
            "mimeType": "application/json",
            "text": json.dumps(payload, ensure_ascii=False),
        }

    def _read_screen_current(self) -> dict[str, object]:
        png = self.backend.shown_png()
        if png is None:
            raise PixerError("no screen image is currently recorded")
        return {
            "uri": "pixer://screen/current",
            "mimeType": "image/png",
            "blob": base64.b64encode(png).decode("ascii"),
        }

    def _build_resources(self) -> tuple[ResourceSpec, ...]:
        return (
            ResourceSpec(
                uri="pixer://device/info",
                name="Pixer Device Info",
                description="Current device reachability, battery level, firmware versions, and local update metadata.",
                mime_type="application/json",
                reader=self._read_device_info,
            ),
            ResourceSpec(
                uri="pixer://device/capabilities",
                name="Pixer Display Capabilities",
                description="Panel resolution, grayscale depth, supported firmware modes, dithers, waveforms, and render backends.",
                mime_type="application/json",
                reader=self._read_device_capabilities,
            ),
            ResourceSpec(
                uri="pixer://screen/current",
                name="Current Pixer Screen",
                description="8-bit grayscale PNG of the picture currently shown on the Pixer display.",
                mime_type="image/png",
                reader=self._read_screen_current,
            ),
        )

    def _prompt_briefing(self, args: dict[str, object]) -> dict[str, object]:
        topic = _opt_str(args, "topic")
        focus = f" focused on {topic}" if topic else ""
        text = (
            f"Create a concise briefing{focus} for the 1872x1404 G+ Pixer e-paper frame. "
            "Organize the briefing into 2 to 4 scannable sections with short titles, key KPI values or bullet items, "
            "and call pixer_show_dashboard (use dry_run=true first if you want to verify the layout)."
        )
        return {
            "description": "Compose an e-ink briefing dashboard for the Pixer display.",
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
        }

    def _prompt_notification(self, args: dict[str, object]) -> dict[str, object]:
        title = _req_str(args, "title").strip()
        if not title:
            raise ValueError("'title' must not be empty")
        details = _opt_str(args, "details")
        detail_clause = f" Include these details: {details}" if details else ""
        text = (
            f"Display an e-ink notification card on the Pixer frame with headline {title!r}.{detail_clause} "
            "Call pixer_show_card with a short status badge and concise body or bullet points."
        )
        return {
            "description": "Display a structured notification card on the Pixer frame.",
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
        }

    def _prompt_display_note(self, args: dict[str, object]) -> dict[str, object]:
        message = _req_str(args, "message").strip()
        if not message:
            raise ValueError("'message' must not be empty")
        text = (
            f"Format and display the following note cleanly on the 1872x1404 Pixer e-paper frame using pixer_show_text:\n\n"
            f"{message}"
        )
        return {
            "description": "Display a readable text note on the Pixer frame.",
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
        }

    def _build_prompts(self) -> tuple[PromptSpec, ...]:
        return (
            PromptSpec(
                name="pixer_briefing",
                description="Compose a concise multi-section briefing dashboard for the Pixer e-paper display.",
                arguments=(
                    {"name": "topic", "description": "Optional topic or focus area", "required": False},
                ),
                builder=self._prompt_briefing,
            ),
            PromptSpec(
                name="pixer_notification",
                description="Format a framed notification card for the Pixer e-paper display.",
                arguments=(
                    {"name": "title", "description": "Notification headline", "required": True},
                    {"name": "details", "description": "Optional notification details", "required": False},
                ),
                builder=self._prompt_notification,
            ),
            PromptSpec(
                name="pixer_display_note",
                description="Display a clean text note on the Pixer e-paper frame.",
                arguments=(
                    {"name": "message", "description": "Text note to display", "required": True},
                ),
                builder=self._prompt_display_note,
            ),
        )


class _RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _encode_json_bytes(payload: object) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _normalize_host(host: str) -> str:
    cleaned = host.strip().lower()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    return cleaned


def _is_loopback_host(host: str) -> bool:
    cleaned = _normalize_host(host)
    if not cleaned:
        return False
    if cleaned == "localhost":
        return True
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


def _default_allowed_hosts(bind_host: str = "127.0.0.1") -> frozenset[str]:
    hosts = set(_DEFAULT_LOOPBACK_HOSTS)
    normalized = _normalize_host(bind_host)
    if normalized and normalized not in ("0.0.0.0", "::"):
        hosts.add(normalized)
    return frozenset(hosts)


def _parse_allowed_hosts(raw: Optional[str], bind_host: str) -> frozenset[str]:
    hosts = set(_default_allowed_hosts(bind_host))
    if raw:
        for entry in raw.split(","):
            normalized = _normalize_host(entry)
            if normalized:
                hosts.add(normalized)
    return frozenset(hosts)


def _normalize_token(token: Optional[str]) -> Optional[str]:
    if token is None:
        return None
    cleaned = token.strip()
    return cleaned or None


def _extract_host_header_hostname(raw_host: str) -> Optional[str]:
    cleaned = raw_host.strip()
    if not cleaned or any(ch in cleaned for ch in ("/", "?", "#", "@", " ", "\t", "\r", "\n")):
        return None
    try:
        parsed = urlsplit(f"//{cleaned}")
    except ValueError:
        return None
    if parsed.username is not None or parsed.password is not None or parsed.path or parsed.query or parsed.fragment:
        return None
    try:
        _ = parsed.port
    except ValueError:
        return None
    return parsed.hostname.lower() if parsed.hostname else None


def _extract_origin_hostname(raw_origin: str) -> Optional[str]:
    cleaned = raw_origin.strip()
    if not cleaned or cleaned == "null":
        return None
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        return None
    try:
        _ = parsed.port
    except ValueError:
        return None
    return parsed.hostname.lower()


def _is_valid_bearer(raw_auth: str, expected_token: str) -> bool:
    scheme, sep, token = raw_auth.strip().partition(" ")
    if not sep or scheme.lower() != "bearer":
        return False
    return hmac.compare_digest(
        token.encode("utf-8", "surrogateescape"),
        expected_token.encode("utf-8", "surrogateescape"),
    )


def _is_json_content_type(raw_ct: str) -> bool:
    return raw_ct.split(";", 1)[0].strip().lower() == "application/json"


def serve_stdio(
    server: McpServer,
    stdin: Optional[TextIO] = None,
    stdout: Optional[TextIO] = None,
) -> int:
    """Serve newline-delimited JSON-RPC 2.0 MCP frames over stdio."""
    wrapped_in: Optional[io.TextIOWrapper] = None
    wrapped_out: Optional[io.TextIOWrapper] = None
    if stdin is None:
        raw_in = getattr(sys.stdin, "buffer", None)
        if raw_in is not None:
            wrapped_in = io.TextIOWrapper(raw_in, encoding="utf-8", errors="replace")
            in_stream: TextIO = wrapped_in
        else:
            in_stream = sys.stdin
    else:
        in_stream = stdin

    if stdout is None:
        raw_out = getattr(sys.stdout, "buffer", None)
        if raw_out is not None:
            if hasattr(sys.stdout, "flush"):
                sys.stdout.flush()
            wrapped_out = io.TextIOWrapper(raw_out, encoding="utf-8", errors="strict", write_through=True)
            out_stream: TextIO = wrapped_out
        else:
            out_stream = sys.stdout
    else:
        out_stream = stdout

    try:
        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except (json.JSONDecodeError, RecursionError) as exc:
                detail = exc.msg if isinstance(exc, json.JSONDecodeError) else str(exc)
                response: Optional[Union[dict[str, object], list[dict[str, object]]]] = _jsonrpc_error(
                    None, _ERR_PARSE, f"parse error: {detail}"
                )
            else:
                response = server.handle_message(message)
            if response is not None:
                out_stream.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
                out_stream.flush()
    finally:
        if wrapped_out is not None:
            wrapped_out.flush()
            wrapped_out.detach()
        if wrapped_in is not None:
            wrapped_in.detach()
    return 0


def _validate_http_headers(
    method: str,
    route: str,
    req_headers: Mapping[str, str],
    effective_hosts: frozenset[str],
    auth_token: Optional[str],
) -> Optional[tuple[int, dict[str, str], bytes]]:
    resp_headers = {"Content-Type": "application/json; charset=utf-8"}

    host_name = _extract_host_header_hostname(req_headers.get("host", ""))
    if host_name is None or host_name not in effective_hosts:
        return 403, resp_headers, _encode_json_bytes({"error": "forbidden host"})

    if "origin" in req_headers:
        origin_host = _extract_origin_hostname(req_headers["origin"])
        if origin_host is None or origin_host not in effective_hosts:
            return 403, resp_headers, _encode_json_bytes({"error": "forbidden origin"})

    if method == "GET" and route == "/health":
        return None

    if route == "/mcp":
        expected_token = _normalize_token(auth_token)
        if expected_token is not None and not _is_valid_bearer(req_headers.get("authorization", ""), expected_token):
            return 401, {**resp_headers, "WWW-Authenticate": "Bearer"}, _encode_json_bytes({"error": "unauthorized"})
        if method != "POST":
            return 405, {**resp_headers, "Allow": "POST"}, _encode_json_bytes({"error": "method not allowed"})
        if not _is_json_content_type(req_headers.get("content-type", "")):
            return 415, resp_headers, _encode_json_bytes({"error": "unsupported media type"})
        return None

    return 404, resp_headers, _encode_json_bytes({"error": "not found"})


def handle_http_request(
    server: McpServer,
    method: str,
    path: str,
    body: bytes = b"",
    *,
    headers: Optional[Mapping[str, str]] = None,
    allowed_hosts: Optional[frozenset[str]] = None,
    auth_token: Optional[str] = None,
) -> tuple[int, dict[str, str], bytes]:
    """Pure HTTP router for GET /health and POST /mcp with Host, Origin, Content-Type, and Bearer checks."""
    route = urlsplit(path).path
    resp_headers = {"Content-Type": "application/json; charset=utf-8"}
    req_headers = {k.lower(): v for k, v in (headers or {}).items()}
    effective_hosts = (
        _DEFAULT_LOOPBACK_HOSTS
        if allowed_hosts is None
        else frozenset(_normalize_host(h) for h in allowed_hosts)
    )

    rejected = _validate_http_headers(method, route, req_headers, effective_hosts, auth_token)
    if rejected is not None:
        return rejected

    if method == "GET" and route == "/health":
        return 200, resp_headers, _encode_json_bytes({"ok": True, "server": SERVER_NAME, "mode": server.backend.mode})

    if len(body) > MAX_HTTP_BODY_BYTES:
        return 413, resp_headers, _encode_json_bytes({"error": "request body too large"})
    try:
        message = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        return 400, resp_headers, _encode_json_bytes(_jsonrpc_error(None, _ERR_PARSE, f"parse error: {exc}"))
    response = server.handle_message(message)
    if response is None:
        return 202, {}, b""
    return 200, resp_headers, _encode_json_bytes(response)


def create_http_server(
    server: McpServer,
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    allowed_hosts: Optional[frozenset[str]] = None,
    auth_token: Optional[str] = None,
) -> ThreadingHTTPServer:
    """Create a ThreadingHTTPServer exposing GET /health and POST /mcp."""
    normalized_token = _normalize_token(auth_token)
    if not _is_loopback_host(host) and normalized_token is None:
        raise ValueError("binding HTTP server to non-loopback address requires --http-token or PIXER_MCP_TOKEN")
    effective_hosts = (
        _default_allowed_hosts(host)
        if allowed_hosts is None
        else frozenset(_normalize_host(h) for h in allowed_hosts)
    )

    class _McpHttpHandler(BaseHTTPRequestHandler):
        timeout = 30.0

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _collect_headers(self) -> dict[str, str]:
            collected: dict[str, str] = {}
            for key, value in self.headers.items():
                lower = key.lower()
                if lower in ("host", "origin", "authorization", "content-type") and lower in collected:
                    collected[lower] = ""
                else:
                    collected[lower] = value
            return collected

        def _write(self, status: int, headers: Mapping[str, str], body: bytes, *, send_body: bool = True) -> None:
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if send_body and body:
                self.wfile.write(body)

        def _handle_without_body(self, method: str) -> None:
            status, headers, body = handle_http_request(
                server,
                method,
                self.path,
                headers=self._collect_headers(),
                allowed_hosts=effective_hosts,
                auth_token=normalized_token,
            )
            self._write(status, headers, body, send_body=method != "HEAD")

        def do_GET(self) -> None:
            self._handle_without_body("GET")

        def do_HEAD(self) -> None:
            self._handle_without_body("HEAD")

        def do_DELETE(self) -> None:
            self._handle_without_body("DELETE")

        def do_PUT(self) -> None:
            self._handle_without_body("PUT")

        def do_PATCH(self) -> None:
            self._handle_without_body("PATCH")

        def do_OPTIONS(self) -> None:
            self._handle_without_body("OPTIONS")

        def do_POST(self) -> None:
            collected = self._collect_headers()
            rejected = _validate_http_headers("POST", urlsplit(self.path).path, collected, effective_hosts, normalized_token)
            if rejected is not None:
                status, headers, resp_body = rejected
                self._write(status, headers, resp_body)
                return
            raw_length = self.headers.get("Content-Length")
            if raw_length is None:
                self._write(
                    400,
                    {"Content-Type": "application/json; charset=utf-8"},
                    _encode_json_bytes({"error": "missing Content-Length header"}),
                )
                return
            try:
                length = int(raw_length)
            except ValueError:
                self._write(
                    400,
                    {"Content-Type": "application/json; charset=utf-8"},
                    _encode_json_bytes({"error": "invalid Content-Length header"}),
                )
                return
            if length < 0:
                self._write(
                    400,
                    {"Content-Type": "application/json; charset=utf-8"},
                    _encode_json_bytes({"error": "negative Content-Length header"}),
                )
                return
            if length > MAX_HTTP_BODY_BYTES:
                self._write(
                    413,
                    {"Content-Type": "application/json; charset=utf-8"},
                    _encode_json_bytes({"error": "request body too large"}),
                )
                return
            body = self.rfile.read(length) if length > 0 else b""
            status, headers, resp_body = handle_http_request(
                server,
                "POST",
                self.path,
                body,
                headers=collected,
                allowed_hosts=effective_hosts,
                auth_token=normalized_token,
            )
            self._write(status, headers, resp_body)

    return ThreadingHTTPServer((host, port), _McpHttpHandler)


def serve_http(
    server: McpServer,
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    allowed_hosts: Optional[frozenset[str]] = None,
    auth_token: Optional[str] = None,
) -> int:
    """Run the MCP HTTP server until interrupted."""
    httpd = create_http_server(server, host=host, port=port, allowed_hosts=allowed_hosts, auth_token=auth_token)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pixer-mcp",
        description="Run a zero-dependency MCP server for a G+ Pixer e-paper frame.",
    )
    parser.add_argument("--host", default=None, help="Pixer frame IP or hostname (default: PIXER_HOST).")
    parser.add_argument("--port", type=int, default=None, help="Pixer TCP port (default: PIXER_PORT or 6000).")
    parser.add_argument(
        "--firmware",
        choices=FIRMWARE,
        default=None,
        help="Frame firmware mode (default: PIXER_FIRMWARE or partial).",
    )
    parser.add_argument(
        "--dither",
        choices=_pixer.DITHER_METHODS,
        default=None,
        help="Default dither method (default: PIXER_DITHER or none).",
    )
    parser.add_argument(
        "--min-battery",
        type=int,
        default=None,
        help="Refuse display updates below this battery percentage (default: PIXER_MIN_BATTERY).",
    )
    parser.add_argument(
        "--lock-wait",
        type=float,
        default=None,
        help=f"Seconds to wait for the frame lock (default: PIXER_LOCK_WAIT or {DEFAULT_MCP_LOCK_WAIT:g}).",
    )
    parser.add_argument(
        "--sim-dir",
        default=None,
        help="Write simulated PNG frames to this directory instead of connecting to hardware (default: PIXER_SIM_DIR).",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "http"),
        default="stdio",
        help="MCP transport mode (default: stdio).",
    )
    parser.add_argument("--http-host", default="127.0.0.1", help="HTTP bind address (default: 127.0.0.1).")
    parser.add_argument("--http-port", type=int, default=8765, help="HTTP bind port (default: 8765).")
    parser.add_argument(
        "--http-token",
        default=None,
        help="Bearer token required on /mcp (default: PIXER_MCP_TOKEN; required for non-loopback --http-host).",
    )
    parser.add_argument(
        "--http-allowed-hosts",
        default=None,
        help="Comma-separated extra Host/Origin hostnames allowed in HTTP mode (default: PIXER_MCP_ALLOWED_HOSTS).",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    http_token = _normalize_token(args.http_token if args.http_token is not None else os.environ.get("PIXER_MCP_TOKEN"))
    raw_allowed = (
        args.http_allowed_hosts
        if args.http_allowed_hosts is not None
        else os.environ.get("PIXER_MCP_ALLOWED_HOSTS")
    )
    try:
        config = McpConfig.from_env(
            host=args.host,
            port=args.port,
            firmware=args.firmware,
            dither=args.dither,
            min_battery=args.min_battery,
            sim_dir=args.sim_dir,
            lock_wait=args.lock_wait,
        )
        _validate_port(args.http_port, "--http-port")
        if args.transport == "http" and not _is_loopback_host(args.http_host) and http_token is None:
            raise ValueError("binding HTTP server to non-loopback address requires --http-token or PIXER_MCP_TOKEN")
    except ValueError as exc:
        print(f"pixer-mcp: {exc}", file=sys.stderr)
        return 2

    server = McpServer(config)
    if args.transport == "http":
        allowed_hosts = _parse_allowed_hosts(raw_allowed, args.http_host)
        return serve_http(
            server,
            host=args.http_host,
            port=args.http_port,
            allowed_hosts=allowed_hosts,
            auth_token=http_token,
        )
    return serve_stdio(server)


if __name__ == "__main__":
    raise SystemExit(main())
