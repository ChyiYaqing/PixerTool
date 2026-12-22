"""Hardware abstraction layer (HAL) for G+ Pixer 1872x1404 4-bit e-ink displays.

Decouples rendering code from the underlying TCP/IT8951 transport via the
``DisplayRenderer`` interface, providing both a real-device adapter
(``PixerRenderer``) and a zero-dependency local PNG framebuffer simulator
(``SimRenderer``).

Native framebuffer wire format (landscape 1872 x 1404):
- 4-bit grayscale (0 = black, 15 = white; 8-bit preview value = level * 17)
- Two pixels per byte, low nibble first: ``byte = left | (right << 4)``
- Row stride: 936 bytes (``1872 // 2``); full frame: 1,314,144 bytes
- Partial refresh (``firmware="partial"``): ``x`` and ``width`` aligned to
  16 pixels (8 bytes), byte size a multiple of 1024 bytes and >= 5120 bytes.
"""

from __future__ import annotations

import abc
import io
import time
from pathlib import Path
from typing import NamedTuple, Optional, Sequence, Union

import pixer_upload as _pixer
from pixer import (
    BATTERY_REUSE,
    CLEAN,
    FAST,
    FIRMWARE,
    FRAME_BYTES,
    LowBattery,
    PANEL,
    PixerError,
    Region,
    WAVEFORMS,
)

__all__ = [
    "DisplayRenderer",
    "FRAME_BYTES",
    "FlushResult",
    "LowBattery",
    "PANEL_HEIGHT",
    "PANEL_WIDTH",
    "PixerError",
    "PixerRenderer",
    "ROW_STRIDE",
    "Rect",
    "RendererStateError",
    "SimRenderer",
    "frame_to_png",
]

PANEL_WIDTH, PANEL_HEIGHT = PANEL  # (1872, 1404)
ROW_STRIDE = PANEL_WIDTH // 2  # 936 bytes per landscape row
Rect = Region
BufferLike = Union[bytes, bytearray, memoryview]
RectLike = Union[Region, Sequence[int]]


class RendererStateError(PixerError):
    """Raised when flushing a renderer that is not initialized or already closed."""


class FlushResult(NamedTuple):
    mode: str  # "full" or "partial"
    region: Optional[Region]  # hardware-aligned region for "partial", None for "full"
    degraded: bool  # True when FlushPartial fell back to a full refresh
    reason: Optional[str]  # explanation when degraded is True
    sent: int  # pixel bytes transmitted or copied to virtual VRAM
    output_path: Optional[Path]  # exported PNG path for SimRenderer, None for hardware


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_buffer(buffer: BufferLike) -> bytes:
    if not isinstance(buffer, (bytes, bytearray, memoryview)):
        raise TypeError("frame buffer must be bytes, bytearray, or memoryview")
    raw = bytes(buffer)
    if len(raw) != FRAME_BYTES:
        raise ValueError(
            f"frame buffer must be {FRAME_BYTES} bytes ({PANEL_WIDTH}x{PANEL_HEIGHT} 4-bit), got {len(raw)}"
        )
    return raw


def _check_rect(rect: RectLike) -> Region:
    if len(rect) != 4 or not all(_is_int(value) for value in rect):
        raise ValueError("rect must be four integers: (x, y, width, height)")
    x, y, width, height = int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])
    if x < 0 or y < 0 or width < 1 or height < 1:
        raise ValueError("rect requires x >= 0, y >= 0, width >= 1, height >= 1")
    if x + width > PANEL_WIDTH or y + height > PANEL_HEIGHT:
        raise ValueError(
            f"rect ({x}, {y}, {width}, {height}) exceeds panel bounds {PANEL_WIDTH}x{PANEL_HEIGHT}"
        )
    return Region(x, y, width, height)


def frame_to_png(
    buffer: BufferLike,
    *,
    frame: str = "hal",
    notes: Optional[dict[str, str]] = None,
) -> bytes:
    """Decode a 1872x1404 4-bit LSB framebuffer into an 8-bit grayscale PNG."""
    raw = _check_buffer(buffer)
    levels = _pixer.unpack_4bit(raw, PANEL_WIDTH, PANEL_HEIGHT)
    return _pixer.gray_png(levels, PANEL_WIDTH, PANEL_HEIGHT, frame=frame, notes=notes)


class DisplayRenderer(abc.ABC):
    """Hardware-agnostic renderer interface for a 1872x1404 4-bit Pixer display."""

    def __enter__(self) -> DisplayRenderer:
        self.Init()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.Close()

    @abc.abstractmethod
    def Init(self) -> None:
        """Initialize the display backend before issuing flush calls."""

    @abc.abstractmethod
    def Close(self) -> None:
        """Release local resources idempotently without clearing or resetting hardware."""

    @abc.abstractmethod
    def Width(self) -> int:
        """Return physical panel width in pixels (1872)."""

    @abc.abstractmethod
    def Height(self) -> int:
        """Return physical panel height in pixels (1404)."""

    @abc.abstractmethod
    def FlushFull(self, buffer: BufferLike) -> FlushResult:
        """Perform a full-panel refresh to clear ghosting."""

    @abc.abstractmethod
    def FlushPartial(self, buffer: BufferLike, rect: RectLike) -> FlushResult:
        """Perform a partial-region refresh, degrading cleanly to full if unsupported."""


class PixerRenderer(DisplayRenderer):
    """Real-hardware DisplayRenderer adapter backed by Pixer's TCP/6000 protocol."""

    def __init__(
        self,
        host: str,
        port: int = _pixer.DEFAULT_PORT,
        *,
        firmware: str = "partial",
        probe: bool = False,
        lock_wait: float = _pixer.LOCK_WAIT,
        min_battery: Optional[int] = None,
        full_waveform: str = CLEAN,
        partial_waveform: str = FAST,
    ) -> None:
        if firmware not in FIRMWARE:
            raise ValueError(f"firmware must be one of {', '.join(FIRMWARE)}")
        if full_waveform not in WAVEFORMS:
            raise ValueError(f"full_waveform must be one of {', '.join(WAVEFORMS)}")
        if partial_waveform not in WAVEFORMS or partial_waveform == CLEAN:
            raise ValueError('partial_waveform must be a digit waveform ("0"-"9"), not "d"')
        if firmware == "stock" and full_waveform != CLEAN:
            raise ValueError('stock firmware only supports full_waveform="d"')
        if min_battery is not None and not (_is_int(min_battery) and 0 <= min_battery <= 100):
            raise ValueError("min_battery must be an integer from 0 to 100, or None")

        self.host = host
        self.port = port
        self.firmware = firmware
        self.probe = probe
        self.lock_wait = lock_wait
        self.min_battery = min_battery
        self.full_waveform = full_waveform
        self.partial_waveform = partial_waveform
        self._initialized = False
        self._battery: Optional[tuple[float, int]] = None
        self._reply: Optional[bytes] = None  # to the last upload

    def Init(self) -> None:
        if self.probe:
            with _pixer.frame_lock(self.host, self.port, self.lock_wait):
                if not _pixer.is_pixer(self.host, self.port):
                    self._initialized = False
                    raise PixerError(f"no Pixer frame answered at {self.host}:{self.port}")
        self._initialized = True

    def Close(self) -> None:
        self._initialized = False
        self._battery = None

    def Width(self) -> int:
        return PANEL_WIDTH

    def Height(self) -> int:
        return PANEL_HEIGHT

    def ping(self) -> bool:
        """Check whether a Pixer frame answers #TEST# at host:port."""
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            return _pixer.is_pixer(self.host, self.port)

    def status(self) -> dict[str, str]:
        """Read firmware versions and battery percentage from the frame."""
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            info = _pixer.read_status(self.host, self.port)
        raw_battery = info.get("Battery", "")
        if raw_battery.endswith("%"):
            try:
                self._battery = (time.monotonic(), int(raw_battery[:-1]))
            except ValueError:
                pass
        return info

    def battery(self) -> int:
        """Read the frame's current battery percentage and refresh the local cache."""
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            level = _pixer.read_battery(self.host, self.port)
        self._battery = (time.monotonic(), level)
        return level

    def _require_init(self) -> None:
        if not self._initialized:
            raise RendererStateError("renderer is not initialized; call Init() first")

    def _check_battery(self) -> None:
        if self.min_battery is None:
            return
        now = time.monotonic()
        if self._battery is None or now - self._battery[0] >= BATTERY_REUSE:
            self._battery = (now, _pixer.read_battery(self.host, self.port))
        if self._battery[1] < self.min_battery:
            raise LowBattery(self._battery[1], self.min_battery)

    def _send_full(self, raw: bytes, waveform: str, degraded: bool, reason: Optional[str]) -> FlushResult:
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            self._check_battery()
            return self._write_full(raw, waveform, degraded, reason)

    def _write_full(self, raw: bytes, waveform: str, degraded: bool, reason: Optional[str]) -> FlushResult:
        """Upload the whole buffer; the caller holds the frame lock."""
        self._reply = _pixer.upload_payload(
            raw,
            self.host,
            self.port,
            progress_stream=io.StringIO(),
            waveform=waveform,
            region=None,
        )
        frame, notes = _pixer.frame_id(self.host, self.port), {"mark": self._reply.hex()}
        _pixer.remember_shown(raw, PANEL_WIDTH, PANEL_HEIGHT, frame, notes)
        return FlushResult("full", None, degraded, reason, len(raw), None)

    def FlushFull(self, buffer: BufferLike) -> FlushResult:
        self._require_init()
        raw = _check_buffer(buffer)
        waveform = CLEAN if self.firmware == "stock" else self.full_waveform
        return self._send_full(raw, waveform, degraded=False, reason=None)

    def FlushPartial(self, buffer: BufferLike, rect: RectLike) -> FlushResult:
        self._require_init()
        raw = _check_buffer(buffer)
        checked = _check_rect(rect)

        if self.firmware != "partial":
            waveform = CLEAN if self.firmware == "stock" else self.partial_waveform
            reason = f'firmware "{self.firmware}" does not support partial region loads'
            return self._send_full(raw, waveform, degraded=True, reason=reason)

        try:
            area = _pixer.panel_region(checked, PANEL_WIDTH, PANEL_HEIGHT)
        except ValueError as exc:
            return self._send_full(raw, self.full_waveform, degraded=True, reason=str(exc))

        chunk = _pixer.region_bytes(raw, area)
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            self._check_battery()
            reply = _pixer.upload_payload(
                chunk,
                self.host,
                self.port,
                progress_stream=io.StringIO(),
                waveform=self.partial_waveform,
                region=area,
            )
            if not _pixer.panel_kept(reply, self._reply):
                reason = "the frame restarted or took another upload since the last flush, so the rest of the panel was gone"
                return self._write_full(raw, self.full_waveform, degraded=True, reason=reason)
            self._reply = reply
        return FlushResult("partial", area, False, None, len(chunk), None)


class SimRenderer(DisplayRenderer):
    """Local PNG framebuffer simulator that enforces Pixer's 4-bit LSB layout and region alignment."""

    def __init__(
        self,
        output_dir: Union[str, Path] = Path("./sim_output"),
        *,
        firmware: str = "partial",
    ) -> None:
        if firmware not in FIRMWARE:
            raise ValueError(f"firmware must be one of {', '.join(FIRMWARE)}")
        self.output_dir = Path(output_dir)
        self.firmware = firmware
        self._vram = bytearray(b"\xff" * FRAME_BYTES)
        self._seq = 0
        self._initialized = False

    @property
    def vram(self) -> bytes:
        """Read-only copy of the current simulated 4-bit panel framebuffer."""
        return bytes(self._vram)

    def Init(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._initialized = True

    def Close(self) -> None:
        self._initialized = False

    def Width(self) -> int:
        return PANEL_WIDTH

    def Height(self) -> int:
        return PANEL_HEIGHT

    def ping(self) -> bool:
        """Check whether a Pixer frame answers #TEST# at host:port."""
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            return _pixer.is_pixer(self.host, self.port)

    def status(self) -> dict[str, str]:
        """Read firmware versions and battery percentage from the frame."""
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            info = _pixer.read_status(self.host, self.port)
        raw_battery = info.get("Battery", "")
        if raw_battery.endswith("%"):
            try:
                self._battery = (time.monotonic(), int(raw_battery[:-1]))
            except ValueError:
                pass
        return info

    def battery(self) -> int:
        """Read the frame's current battery percentage and refresh the local cache."""
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            level = _pixer.read_battery(self.host, self.port)
        self._battery = (time.monotonic(), level)
        return level

    def _require_init(self) -> None:
        if not self._initialized:
            raise RendererStateError("renderer is not initialized; call Init() first")

    def _export(self, mode: str, area: Optional[Region]) -> Path:
        self._seq += 1
        out_path = self.output_dir / f"frame_{self._seq:03d}_{mode}.png"
        notes = {"mode": mode}
        if area is not None:
            notes["region"] = f"{area.x},{area.y},{area.width},{area.height}"
        out_path.write_bytes(frame_to_png(self._vram, frame="sim", notes=notes))
        return out_path

    def FlushFull(self, buffer: BufferLike) -> FlushResult:
        self._require_init()
        raw = _check_buffer(buffer)
        self._vram[:] = raw
        out_path = self._export("full", None)
        return FlushResult("full", None, False, None, FRAME_BYTES, out_path)

    def FlushPartial(self, buffer: BufferLike, rect: RectLike) -> FlushResult:
        self._require_init()
        raw = _check_buffer(buffer)
        checked = _check_rect(rect)

        if self.firmware != "partial":
            self._vram[:] = raw
            out_path = self._export("full", None)
            reason = f'firmware "{self.firmware}" does not support partial region loads'
            return FlushResult("full", None, True, reason, FRAME_BYTES, out_path)

        try:
            area = _pixer.panel_region(checked, PANEL_WIDTH, PANEL_HEIGHT)
        except ValueError as exc:
            self._vram[:] = raw
            out_path = self._export("full", None)
            return FlushResult("full", None, True, str(exc), FRAME_BYTES, out_path)

        start = area.x // 2
        end = (area.x + area.width) // 2
        for row in range(area.y, area.y + area.height):
            offset = row * ROW_STRIDE
            self._vram[offset + start : offset + end] = raw[offset + start : offset + end]

        out_path = self._export("partial", area)
        return FlushResult("partial", area, False, None, area.width * area.height // 2, out_path)
