"""Drive a G+ Pixer frame from Python, sending only what changed.

    from pixer import Pixer

    frame = Pixer("10.1.7.102", firmware="partial")
    frame.show(image)               # a PIL image at 1872x1404 or 1404x1872, or a file path
    frame.show(image, clean=True)   # the stock redraw: white fill, then the flash

`firmware` says what the frame runs, because the frame reports the same MCU
version either way:

- "stock": every change redraws the whole panel with the white flash.
- "waveform": pixer_firmware.py's patch; the whole panel travels.
- "partial": the same patch with partial loads; a local change travels as one
  rectangle around it, grown to 16-pixel columns and whole 1 KiB blocks.
  show_regions() can send separated changes as several smaller rectangles.

On the patched firmware, a local change redraws without a flash. A new
picture redraws with one flash (waveform 2), because the flash-free waveform
leaves a ghost of the old picture there. A new picture is one with no copy to
compare with, or one whose change covers over half the panel or is too tall
for a rectangle.

A frame running firmware from pixer_firmware.py since 2026-12-18 (PXU or PXV in
its mcuVersion) reports a rectangle that reached it after a restart, before any
whole picture. PXV also reports one that follows an upload from another computer.
The rest of the panel is then gone, so the whole picture follows at once with one
flash.

Flash-free updates leave a faint ghost that builds up, and on other firmware
the panel can lose its picture when the frame restarts, which the frame
cannot report. So an update that would be flash-free redraws the whole panel
with one flash instead once full_after seconds (default 30 minutes) have
passed since the last flash, or after full_every flash-free updates (default
off); None turns either off. The panel only changes when show is called, so a
picture that stops changing is neither refreshed nor recovered. The command
line and the web page do not record their flashes, so while either limit is
on, the first update that would be flash-free after one of their uploads
flashes.

The panel's current picture is the copy every PixerTool upload on this
computer keeps (pixer_upload.SHOWN_PATH), named after its frame and read under
the same lock. An upload from another computer is noticed only by PXV firmware,
and only at the next rectangle: showing the same picture again sends nothing. On
other firmware, run every sender for a frame on one computer, all with the same
address for it. With no
copy for this frame, as on the first run, the next update sends the whole
picture.

The package also does what pixer_upload.py and pixer_firmware.py do:

- discover(network=None, port=6000): the frames that answer on a network, by default this computer's /24.
- setup_wifi(ssid, password): from the frame's hotspot, join it to a WPA2 network.
- patch_firmware(stock, slot): the stock MCU image, patched for flash-free and partial updates.
- Pixer.ping(), Pixer.battery(), and Pixer.status(): reachability, battery level, and firmware versions.
- Pixer.show(path, fit=..., orientation=...): the command line's --fit and --orientation for a file.
- Pixer.clear(): the whole panel white, with the stock redraw.
- Pixer.send(image, waveform=..., region=None, fit=..., orientation=...): the picture or a rectangle of it as given, with that waveform.
- Pixer.install_firmware(stock, slot=None, restore=False): write the patched (or stock) firmware to the MCU slot
  the frame is not running. The frame restarts.
- Pixer(min_battery=...): below it, show, clear, and send raise LowBattery and send nothing.
"""

from __future__ import annotations

import io
import ipaddress
import math
import os
import struct
import tempfile
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, NamedTuple, Optional, Sequence, Union

import pixer_firmware as _firmware
import pixer_upload as _pixer
from pixer._regions import split_regions as _split_regions
from pixer.render import (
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
from pixer_upload import FrameBusy, PixerError, Region

__all__ = [
    "CardSpec",
    "DashboardSection",
    "DashboardSpec",
    "FIRMWARE",
    "FrameBusy",
    "FrameInfo",
    "LowBattery",
    "Pixer",
    "PixerError",
    "PreviewResult",
    "Region",
    "RenderResult",
    "RenderTheme",
    "Shown",
    "TextSpec",
    "Update",
    "changed_box",
    "discover",
    "encode_image",
    "has_pillow",
    "patch_firmware",
    "plan",
    "render_card",
    "render_dashboard",
    "render_text",
    "setup_wifi",
    "shown_frame",
    "shown_png",
]

FIRMWARE = ("stock", "waveform", "partial")
FAST = "3"  # no white fill and no flash, for a local change
REPLACE = "2"  # one flash and no white fill: clears the old picture's ghost
CLEAN = "d"  # the stock redraw: white fill, then the flash
WAVEFORMS = _pixer.WAVEFORMS
PANEL = _pixer.LANDSCAPE_SIZE  # packed frames are always landscape rows
FRAME_BYTES = PANEL[0] * PANEL[1] // 2
NEW_PICTURE = 0.5  # a change over this share of the panel counts as a new picture
FULL_AFTER = 1800.0  # seconds: the default for Pixer(full_after=...)
BATTERY_REUSE = 300.0  # seconds one battery reading serves Pixer(min_battery=...)


class LowBattery(PixerError):
    """Raised when the frame's battery is below the minimum. Nothing was sent."""

    def __init__(self, battery: int, minimum: int) -> None:
        super().__init__(f"the frame's battery is {battery}%, below {minimum}%; charge the frame")
        self.battery, self.minimum = battery, minimum


class Update(NamedTuple):
    kind: str  # "none", "region" or "full"
    region: Optional[Region]
    waveform: Optional[str]
    sent: int  # bytes of pixels sent


class Shown(NamedTuple):
    picture: bytes  # the packed frame
    full_at: Optional[float]  # when Pixer.show last redrew it with a flash (time.time()), None if unknown
    fast: int  # flash-free updates Pixer.show has sent since then
    reply: Optional[bytes] = None  # the frame's answer to the upload that left it


@dataclass(frozen=True)
class FrameInfo:
    host: str
    port: int
    reachable: bool
    firmware_mode: str
    battery: Optional[int]
    ble_firmware: Optional[str]
    display_firmware: Optional[str]
    mcu_firmware: Optional[str]
    shown_at: Optional[float]
    fast_updates: int
    has_shown: bool


@dataclass(frozen=True)
class PreviewResult:
    update: Update
    png: bytes
    packed: bytes
    width: int
    height: int


_SECTION_KEYS = frozenset({"title", "items", "value", "detail"})


def _parse_battery_field(value: Optional[str]) -> Optional[int]:
    if value is None:
        return None
    digits = value.strip().removesuffix("%").strip()
    if not digits.isdigit():
        return None
    level = int(digits)
    return level if 0 <= level <= 100 else None


def _parse_dashboard_section(entry: Union[DashboardSection, Mapping[str, object]]) -> DashboardSection:
    if isinstance(entry, DashboardSection):
        return entry
    if not isinstance(entry, Mapping):
        raise TypeError("dashboard sections must be DashboardSection instances or mappings")
    unknown = set(entry.keys()) - _SECTION_KEYS
    if unknown:
        raise ValueError(f"unknown dashboard section keys: {', '.join(sorted(map(str, unknown)))}")
    title = entry.get("title")
    if not isinstance(title, str):
        raise ValueError("dashboard section requires a string 'title'")
    raw_items = entry.get("items", ())
    if isinstance(raw_items, (str, bytes, bytearray)) or not isinstance(raw_items, Sequence):
        raise ValueError("dashboard section 'items' must be a sequence of strings")
    items = tuple(raw_items)
    if not all(isinstance(item, str) for item in items):
        raise ValueError("every item in dashboard section 'items' must be a string")
    value = entry.get("value", "")
    detail = entry.get("detail", "")
    if not isinstance(value, str) or not isinstance(detail, str):
        raise ValueError("dashboard section 'value' and 'detail' must be strings")
    return DashboardSection(title=title, items=items, value=value, detail=detail)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def changed_box(previous: bytes, current: bytes) -> Optional[Region]:
    """The panel rectangle, to the pixel pair, where two packed frames differ."""
    if len(previous) != FRAME_BYTES or len(current) != FRAME_BYTES:
        raise ValueError(f"packed frames must be {FRAME_BYTES} bytes")
    row = PANEL[0] // 2
    top = bottom = None
    left, right = row, 0
    for line in range(PANEL[1]):
        old, new = previous[line * row : (line + 1) * row], current[line * row : (line + 1) * row]
        if old == new:
            continue
        diff = int.from_bytes(old, "big") ^ int.from_bytes(new, "big")
        left = min(left, row - (diff.bit_length() + 7) // 8)
        right = max(right, row - ((diff & -diff).bit_length() - 1) // 8)
        top = line if top is None else top
        bottom = line + 1
    if top is None:
        return None
    return Region(left * 2, top, (right - left) * 2, bottom - top)


def plan(
    previous: Optional[bytes],
    current: bytes,
    firmware: str,
    clean: bool = False,
    flash: bool = True,
) -> Update:
    """How to bring the panel from previous to current. Both are packed frames."""
    if firmware not in FIRMWARE:
        raise ValueError(f"firmware must be one of {', '.join(FIRMWARE)}")
    if len(current) != FRAME_BYTES:
        raise ValueError(f"packed frame must be {FRAME_BYTES} bytes")
    if not flash:
        if clean:
            raise ValueError("clean redraws always flash")
        if firmware == "stock":
            raise ValueError("stock firmware always flashes; pass flash=True")
    if clean:
        return Update("full", None, CLEAN, len(current))
    box = None
    if previous is not None and len(previous) == len(current):
        box = changed_box(previous, current)
        if box is None:
            return Update("none", None, None, 0)
    if firmware == "stock":
        return Update("full", None, CLEAN, len(current))
    region = None
    if box is not None:
        try:
            region = _pixer.panel_region(box, *PANEL)
        except ValueError:  # too tall to send as whole blocks
            pass
    if region is None:
        return Update("full", None, REPLACE if flash else FAST, len(current))
    if flash and region.width * region.height > NEW_PICTURE * PANEL[0] * PANEL[1]:
        return Update("full", None, REPLACE, len(current))
    if firmware == "partial":
        if region.width * region.height >= PANEL[0] * PANEL[1]:
            return Update("full", None, FAST, len(current))
        return Update("region", region, FAST, region.width * region.height // 2)
    return Update("full", None, FAST, len(current))


def _region_updates(previous: Optional[bytes], current: bytes, firmware: str, update: Update) -> tuple[Update, ...]:
    if previous is not None and firmware == "partial" and update.waveform == FAST:
        areas = _split_regions(previous, current, update.sent)
        if areas:
            return tuple(Update("region", area, FAST, area.width * area.height // 2) for area in areas)
    return (update,)


def _refresh_due(
    shown: Shown,
    *,
    full_after: Optional[float] = FULL_AFTER,
    full_every: Optional[int] = None,
    now: Optional[float] = None,
) -> bool:
    if full_after is None and full_every is None:
        return False
    current_time = time.time() if now is None else now
    return (
        shown.full_at is None
        or full_after is not None and not 0 <= current_time - shown.full_at < full_after
        or full_every is not None and shown.fast >= full_every
    )


def _plan_for_shown(
    shown: Optional[Shown],
    current: bytes,
    firmware: str,
    clean: bool = False,
    *,
    flash: bool = True,
    full_after: Optional[float] = FULL_AFTER,
    full_every: Optional[int] = None,
    now: Optional[float] = None,
) -> Update:
    update = plan(shown.picture if shown else None, current, firmware, clean, flash=flash)
    if flash and update.waveform == FAST and shown is not None and _refresh_due(
        shown, full_after=full_after, full_every=full_every, now=now
    ):
        return Update("full", None, REPLACE, len(current))
    return update


def shown_frame(frame: str) -> Optional[Shown]:
    """What frame shows, from the copy uploads keep, if it is for that frame."""
    try:
        data = _pixer.SHOWN_PATH.read_bytes()
        chunks, texts, at, pixels = {}, {}, 8, b""
        while at < len(data):
            length, kind = struct.unpack(">I4s", data[at : at + 8])
            body = data[at + 8 : at + 8 + length]
            if kind == b"IDAT":
                pixels += body
            if kind == b"tEXt":
                key, _, value = body.partition(b"\0")
                texts.setdefault(key, value)
            chunks.setdefault(kind, body)
            at += 12 + length
        width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", chunks[b"IHDR"])
        if (
            data[:8] != b"\x89PNG\r\n\x1a\n"
            or texts.get(b"frame") != frame.encode("ascii")
            or (depth, color, interlace) != (8, 0, 0)
            or (width, height) not in (_pixer.LANDSCAPE_SIZE, _pixer.PORTRAIT_SIZE)
        ):
            return None
        stride = width + 1
        limit = stride * height
        decompressor = zlib.decompressobj()
        rows = decompressor.decompress(pixels, limit + 1)
        filter_bytes = rows[::stride]
        if not decompressor.eof or len(rows) != limit or any(filter_bytes):
            return None
        gray = b"".join(rows[y * stride + 1 : (y + 1) * stride] for y in range(height))
        levels = gray.translate(bytes(value // 17 for value in range(256)))
        try:
            full_at, fast = float(texts[b"full-at"]), int(texts[b"fast"])
            if not math.isfinite(full_at) or fast < 0:
                raise ValueError
        except (KeyError, ValueError):  # written by an upload that is not Pixer.show
            full_at, fast = None, 0
        reply = bytes.fromhex(texts[b"mark"].decode("ascii")) if b"mark" in texts else None
        if reply is not None and len(reply) != _pixer.ACK_SIZE:
            return None
        return Shown(_pixer.pack_4bit(levels, width, height), full_at, fast, reply)
    except (OSError, ValueError, KeyError, struct.error, zlib.error):
        return None


def shown_png(frame: str) -> Optional[bytes]:
    """An 8-bit grayscale PNG of what frame currently shows, or None if unknown."""
    shown = shown_frame(frame)
    if shown is None:
        return None
    levels = _pixer.unpack_4bit(shown.picture, *PANEL)
    return _pixer.gray_png(levels, *PANEL, frame=frame)


def encode_image(
    image: Union[str, Path, bytes, bytearray, memoryview, object],
    *,
    dither: str = "none",
    fit: str = "cover",
    orientation: str = "auto",
) -> tuple[bytes, int, int]:
    """Encode a file path, raw image/frame bytes, RenderResult, or PIL-like image into a packed 4-bit payload."""
    if dither not in _pixer.DITHER_METHODS:
        raise ValueError(f"dither must be one of {', '.join(_pixer.DITHER_METHODS)}")
    if fit not in _pixer.FITS:
        raise ValueError(f"fit must be one of {', '.join(_pixer.FITS)}")
    if orientation not in _pixer.ORIENTATIONS:
        raise ValueError(f"orientation must be one of {', '.join(_pixer.ORIENTATIONS)}")
    if isinstance(image, RenderResult):
        return image.packed, image.width, image.height
    if isinstance(image, (bytes, bytearray, memoryview)):
        raw = bytes(image)
        if not raw:
            raise ValueError("image bytes must not be empty")
        looks_encoded = raw.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")) or _pixer.is_heif(raw)
        if not looks_encoded and len(raw) == FRAME_BYTES:
            return raw, PANEL[0], PANEL[1]
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp.write(raw)
                tmp_path = Path(tmp.name)
            return _pixer.build_payload(tmp_path, orientation, fit, dither)
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
    if isinstance(image, (str, Path)):
        return _pixer.build_payload(Path(image), orientation, fit, dither)
    width, height = image.size
    if (width, height) not in (_pixer.LANDSCAPE_SIZE, _pixer.PORTRAIT_SIZE):
        raise ValueError(f"draw the image at 1872x1404 or 1404x1872, not {width}x{height}")
    plain = image.tobytes() if getattr(image, "mode", None) == "L" else b""
    if len(plain) == width * height:  # gray already, a byte a pixel, as pixer.draw draws: no per-pixel conversion
        levels = _pixer.quantize_gray(_pixer.neutral_gray(plain, rounded=dither != "app"), width, height, dither)
    else:
        levels = _pixer.quantize(image.convert("RGB").tobytes(), width, height, dither)
    return _pixer.pack_4bit(levels, width, height), width, height


def discover(network: Optional[str] = None, port: int = _pixer.DEFAULT_PORT) -> list[str]:
    """Frames that answer the greeting on network, such as "10.1.7.0/24"; by default this computer's /24."""
    scanned = _pixer.local_network() if network is None else ipaddress.IPv4Network(network, strict=False)
    return _pixer.discover(scanned, port)


def setup_wifi(ssid: str, password: str) -> str:
    """From the frame's own hotspot, join it to the WPA2 network ssid. Returns the frame's device identifier."""
    return _pixer.setup_wifi(ssid, password).decode("ascii", errors="backslashreplace")


def patch_firmware(stock: bytes, slot: int) -> bytes:
    """The stock MCU image, pixer.bin from the Pixer! app, patched for flash-free and partial updates.

    The image reports slot, the MCU slot it is to be written to, in mcuVersion.
    """
    return _firmware.patch(stock, slot)


class Pixer:
    """One frame on the network. Every method holds the frame lock while it talks to it."""

    def __init__(
        self,
        host: str,
        port: int = _pixer.DEFAULT_PORT,
        *,
        firmware: str,
        dither: str = "none",
        lock_wait: float = _pixer.LOCK_WAIT,
        full_after: Optional[float] = FULL_AFTER,
        full_every: Optional[int] = None,
        min_battery: Optional[int] = None,
    ) -> None:
        if firmware not in FIRMWARE:
            raise ValueError(f"firmware must be one of {', '.join(FIRMWARE)}")
        if dither not in _pixer.DITHER_METHODS:
            raise ValueError(f"dither must be one of {', '.join(_pixer.DITHER_METHODS)}")
        if full_after is not None and not (_is_number(full_after) and 0 < full_after < math.inf):
            raise ValueError("full_after must be a number of seconds above 0, or None")
        if full_every is not None and not (_is_int(full_every) and full_every >= 1):
            raise ValueError("full_every must be a whole number from 1, or None")
        if min_battery is not None and not (_is_int(min_battery) and 0 <= min_battery <= 100):
            raise ValueError("min_battery must be a whole number from 0 to 100, or None")
        self.host, self.port = host, port
        self.full_after, self.full_every = full_after, full_every
        self.min_battery, self._battery = min_battery, None  # (time.monotonic(), percent) of the last reading
        self.firmware, self.dither, self.lock_wait = firmware, dither, lock_wait

    @classmethod
    def from_env(
        cls,
        *,
        host: Optional[str] = None,
        port: Optional[int] = None,
        firmware: Optional[str] = None,
        dither: Optional[str] = None,
        lock_wait: Optional[float] = None,
        full_after: Optional[float] = FULL_AFTER,
        full_every: Optional[int] = None,
        min_battery: Optional[int] = None,
    ) -> Pixer:
        """Build a Pixer client from PIXER_* environment variables with optional overrides."""
        resolved_host = host if host is not None else os.environ.get("PIXER_HOST", "").strip()
        if not resolved_host:
            raise ValueError("PIXER_HOST is not set and no host was provided")

        if port is not None:
            if not (_is_int(port) and 1 <= port <= 65535):
                raise ValueError("port must be an integer between 1 and 65535")
            resolved_port = port
        else:
            env_port = os.environ.get("PIXER_PORT", "").strip()
            if env_port:
                try:
                    resolved_port = int(env_port)
                except ValueError:
                    raise ValueError(f"invalid PIXER_PORT: {env_port!r}") from None
                if not 1 <= resolved_port <= 65535:
                    raise ValueError("PIXER_PORT must be between 1 and 65535")
            else:
                resolved_port = _pixer.DEFAULT_PORT

        resolved_firmware = firmware if firmware is not None else (os.environ.get("PIXER_FIRMWARE", "").strip() or "partial")
        resolved_dither = dither if dither is not None else (os.environ.get("PIXER_DITHER", "").strip() or "none")

        if lock_wait is not None:
            resolved_lock_wait = lock_wait
        else:
            env_lock = os.environ.get("PIXER_LOCK_WAIT", "").strip()
            if env_lock:
                try:
                    resolved_lock_wait = float(env_lock)
                except ValueError:
                    raise ValueError(f"invalid PIXER_LOCK_WAIT: {env_lock!r}") from None
                if not (math.isfinite(resolved_lock_wait) and resolved_lock_wait >= 0):
                    raise ValueError("PIXER_LOCK_WAIT must be a finite non-negative number")
            else:
                resolved_lock_wait = _pixer.LOCK_WAIT

        if min_battery is not None:
            resolved_min_battery: Optional[int] = min_battery
        else:
            env_batt = os.environ.get("PIXER_MIN_BATTERY", "").strip()
            if env_batt:
                try:
                    resolved_min_battery = int(env_batt)
                except ValueError:
                    raise ValueError(f"invalid PIXER_MIN_BATTERY: {env_batt!r}") from None
            else:
                resolved_min_battery = None

        return cls(
            resolved_host,
            resolved_port,
            firmware=resolved_firmware,
            dither=resolved_dither,
            lock_wait=resolved_lock_wait,
            full_after=full_after,
            full_every=full_every,
            min_battery=resolved_min_battery,
        )

    @classmethod
    def connect(
        cls,
        host: Optional[str] = None,
        *,
        network: Optional[str] = None,
        port: int = _pixer.DEFAULT_PORT,
        firmware: str = "partial",
        dither: str = "none",
        lock_wait: float = _pixer.LOCK_WAIT,
        full_after: Optional[float] = FULL_AFTER,
        full_every: Optional[int] = None,
        min_battery: Optional[int] = None,
    ) -> Pixer:
        """Connect to host, or auto-discover a single Pixer frame on the network when host is omitted."""
        if host is None:
            found = discover(network=network, port=port)
            if not found:
                raise PixerError("no Pixer frame found on the network")
            if len(found) > 1:
                raise PixerError(f"multiple Pixer frames found ({', '.join(found)}); specify host")
            host = found[0]
        return cls(
            host,
            port=port,
            firmware=firmware,
            dither=dither,
            lock_wait=lock_wait,
            full_after=full_after,
            full_every=full_every,
            min_battery=min_battery,
        )

    def info(self, *, raise_on_unreachable: bool = False) -> FrameInfo:
        """Typed snapshot of device reachability, battery, firmware versions, and local shown metadata."""
        frame = _pixer.frame_id(self.host, self.port)
        shown = shown_frame(frame)
        has_shown = shown is not None
        shown_at = shown.full_at if shown is not None else None
        fast_updates = shown.fast if shown is not None else 0
        try:
            raw = self.status()
        except FrameBusy:
            raise
        except PixerError:
            if raise_on_unreachable:
                raise
            return FrameInfo(
                host=self.host,
                port=self.port,
                reachable=False,
                firmware_mode=self.firmware,
                battery=None,
                ble_firmware=None,
                display_firmware=None,
                mcu_firmware=None,
                shown_at=shown_at,
                fast_updates=fast_updates,
                has_shown=has_shown,
            )
        return FrameInfo(
            host=self.host,
            port=self.port,
            reachable=True,
            firmware_mode=self.firmware,
            battery=_parse_battery_field(raw.get("Battery")),
            ble_firmware=raw.get("BLE firmware"),
            display_firmware=raw.get("Display firmware"),
            mcu_firmware=raw.get("MCU firmware"),
            shown_at=shown_at,
            fast_updates=fast_updates,
            has_shown=has_shown,
        )

    def shown_png(self) -> Optional[bytes]:
        """An 8-bit grayscale PNG of what this frame currently shows, or None if unknown."""
        return shown_png(_pixer.frame_id(self.host, self.port))

    def preview(
        self,
        image: Union[str, Path, bytes, bytearray, memoryview, object],
        *,
        clean: bool = False,
        flash: bool = True,
        fit: str = "cover",
        orientation: str = "auto",
    ) -> PreviewResult:
        """Dry-run encoding and update planning against the local shown copy without touching the frame."""
        current, width, height = self._frame(image, fit, orientation)
        frame = _pixer.frame_id(self.host, self.port)
        shown = shown_frame(frame)
        update = self._plan_for_shown(shown, current, clean, flash=flash)
        png = _pixer.gray_png(_pixer.unpack_4bit(current, width, height), width, height, frame=frame)
        return PreviewResult(update=update, png=png, packed=current, width=width, height=height)

    def show_text(
        self,
        body: str,
        *,
        title: str = "",
        subtitle: str = "",
        footer: str = "",
        align: str = "left",
        font_size: int = 56,
        invert: bool = False,
        font_path: Optional[str] = None,
        clean: bool = False,
        backend: str = "auto",
    ) -> Update:
        """Render and display a text layout."""
        spec = TextSpec(
            body=body,
            title=title,
            subtitle=subtitle,
            footer=footer,
            align=align,
            font_size=font_size,
            theme=RenderTheme(invert=invert, font_path=font_path),
        )
        rendered = render_text(spec, dither=self.dither, backend=backend)
        return self.show(rendered, clean=clean)

    def show_card(
        self,
        title: str,
        body: str = "",
        *,
        badge: str = "",
        items: Sequence[str] = (),
        progress: Optional[float] = None,
        footer: str = "",
        invert: bool = False,
        font_path: Optional[str] = None,
        clean: bool = False,
        backend: str = "auto",
    ) -> Update:
        """Render and display a framed card layout."""
        spec = CardSpec(
            title=title,
            body=body,
            badge=badge,
            items=tuple(items),
            progress=progress,
            footer=footer,
            theme=RenderTheme(invert=invert, font_path=font_path),
        )
        rendered = render_card(spec, dither=self.dither, backend=backend)
        return self.show(rendered, clean=clean)

    def show_dashboard(
        self,
        title: str,
        sections: Sequence[Union[DashboardSection, Mapping[str, object]]],
        *,
        subtitle: str = "",
        footer: str = "",
        invert: bool = False,
        font_path: Optional[str] = None,
        clean: bool = False,
        backend: str = "auto",
    ) -> Update:
        """Render and display a multi-section dashboard layout."""
        if isinstance(sections, (str, bytes, bytearray)):
            raise ValueError("sections must be a sequence of DashboardSection or mappings")
        parsed = tuple(_parse_dashboard_section(entry) for entry in sections)
        spec = DashboardSpec(
            title=title,
            sections=parsed,
            subtitle=subtitle,
            footer=footer,
            theme=RenderTheme(invert=invert, font_path=font_path),
        )
        rendered = render_dashboard(spec, dither=self.dither, backend=backend)
        return self.show(rendered, clean=clean)

    def status(self) -> dict[str, str]:
        """Battery level and firmware versions."""
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            return _pixer.read_status(self.host, self.port)

    def ping(self) -> bool:
        """Whether a Pixer answers the greeting at this address."""
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            return _pixer.is_pixer(self.host, self.port)

    def battery(self) -> int:
        """The battery level, in percent."""
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            return _pixer.read_battery(self.host, self.port)

    def show(
        self,
        image: Union[str, Path, object],
        *,
        clean: bool = False,
        flash: bool = True,
        fit: str = "cover",
        orientation: str = "auto",
    ) -> Update:
        """Show image: a PIL image at the panel size, in either orientation, or a file path.

        fit ("cover" or "contain") and orientation ("auto", "landscape" or
        "portrait") apply to a file path, as the command line's --fit and
        --orientation. Both "none" (the default) and "bayer" keep changes
        local, so a clock tick on partial firmware can send a small rectangle.
        Bayer uses a fixed pattern to preserve intermediate tones.
        Pass flash=False on partial/waveform firmware to always use the flash-free
        waveform instead of falling back to a flashing redraw.
        """
        if not flash:
            if clean:
                raise ValueError("clean redraws always flash")
            if self.firmware == "stock":
                raise ValueError("stock firmware always flashes; pass flash=True")
        return self._upload(*self._frame(image, fit, orientation), clean=clean, flash=flash)[0]

    def show_regions(
        self,
        image: Union[str, Path, object],
        *,
        clean: bool = False,
        flash: bool = True,
        fit: str = "cover",
        orientation: str = "auto",
    ) -> tuple[Update, ...]:
        """Like show(), splitting sparse partial updates without increasing pixel bytes.

        Return the individual transfers in order, or one "none" update for no change.
        Flash and clean redraws always keep their original full-panel plan.
        """
        return self._upload(*self._frame(image, fit, orientation), clean=clean, flash=flash, multi_region=True)

    def clear(self) -> Update:
        """Turn the whole panel white with the stock redraw, kept as the shown picture like show(..., clean=True)."""
        white = b"\xff" * (PANEL[0] * PANEL[1] // 2)  # level 15, white, in both pixels of every byte
        return self._upload(white, *PANEL, Update("full", None, CLEAN, len(white)))[0]

    def send(
        self,
        image: Union[str, Path, object],
        *,
        waveform: str,
        region: Optional[Region] = None,
        fit: str = "cover",
        orientation: str = "auto",
    ) -> Update:
        """Send image as given, without comparing it with the panel: the whole picture, or only region.

        waveform is "0" to "9", or "d" for the stock redraw, the only one stock
        firmware knows. region is a rectangle of the image, as the command line's
        --region, grown to whole blocks; it needs firmware="partial" and a digit
        waveform, because "d" fills the whole panel white first. A whole
        picture becomes the shown picture, but after a waveform other than "2" or
        "d" its flash-free count is unknown, so while a limit is on the next
        flash-free show flashes. A region forgets the shown picture, because the
        rest of the panel is not known to match it.
        """
        if waveform not in WAVEFORMS:
            raise ValueError(f"waveform must be one of {', '.join(WAVEFORMS)}")
        if self.firmware == "stock" and waveform != CLEAN:
            raise ValueError('stock firmware ignores the waveform; send with waveform="d"')
        if region is not None:
            if self.firmware != "partial":
                raise ValueError('a region needs firmware="partial"')
            if waveform == CLEAN:
                raise ValueError('a region needs a digit waveform: "d" fills the whole panel white first')
            if len(region) != 4 or not all(_is_int(value) for value in region):
                raise ValueError("a region is four whole numbers: x, y, width, height")
            if min(region[:2]) < 0 or min(region[2:]) < 1:
                raise ValueError("a region needs x and y from 0, and a width and height from 1")
        current, width, height = self._frame(image, fit, orientation)
        if region is None:
            return self._upload(current, width, height, Update("full", None, waveform, len(current)))[0]
        area = _pixer.panel_region(Region(*region), width, height)
        return self._upload(current, width, height, Update("region", area, waveform, area.width * area.height // 2))[0]

    def install_firmware(self, stock: bytes, *, slot: Optional[int] = None, restore: bool = False) -> None:
        """Write the patched firmware, made from stock, to MCU slot 2 or 3, and restart the frame into it.

        stock is pixer.bin from the Pixer! app; anything else is refused, so
        only the reviewed patch or, with restore, the stock image itself is written.

        Write only the slot the frame is not running. Left out, slot is found
        from mcuVersion, which names the slot when this method installed the
        image running; otherwise name it: the one not written last, or 3 if only
        the Pixer! app has written it. The frame restarts, so the next show
        sends the whole picture.
        """
        if slot is not None and not (_is_int(slot) and slot in _firmware.SLOTS):
            raise ValueError(f"slot must be one of {', '.join(map(str, _firmware.SLOTS))}")
        stock = bytes(stock)  # a copy, so the image checked is the image written
        _firmware.check_stock(stock)
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            status = _pixer.read_status(self.host, self.port)
            battery = int(status["Battery"].removesuffix("%"))
            if battery < _firmware.MIN_BATTERY:
                raise LowBattery(battery, _firmware.MIN_BATTERY)
            slot = _firmware.choose_slot(status["MCU firmware"], slot)
            image = stock if restore else _firmware.patch(stock, slot)
            _pixer.SHOWN_PATH.unlink(missing_ok=True)  # raises if it stays: after the restart a stale copy would skip the redraw
            _firmware.install(
                image,
                f"/sys/mcuimg{slot}.bin",
                self.host,
                self.port,
                pad_path=_firmware.refuses_short_size(status["MCU firmware"]),
            )

    def _plan_for_shown(
        self, shown: Optional[Shown], current: bytes, clean: bool = False, flash: bool = True
    ) -> Update:
        return _plan_for_shown(
            shown,
            current,
            self.firmware,
            clean,
            flash=flash,
            full_after=self.full_after,
            full_every=self.full_every,
        )

    def _upload(
        self,
        current: bytes,
        width: int,
        height: int,
        update: Optional[Update] = None,
        clean: bool = False,
        flash: bool = True,
        multi_region: bool = False,
    ) -> tuple[Update, ...]:
        """Send update, or with none the change show plans; then keep current as the shown picture, but not after send's rectangle."""
        planned = update is None
        frame = _pixer.frame_id(self.host, self.port)
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            shown = None
            if planned:
                shown = shown_frame(frame)
                update = self._plan_for_shown(shown, current, clean, flash=flash)
                if update.kind == "none":
                    return (update,)
            updates = (update,)
            if multi_region and shown is not None:
                updates = _region_updates(shown.picture, current, self.firmware, update)
            self._check_battery()
            before = shown.reply if shown is not None else None
            # One lock for the whole batch. upload_payload invalidates the old
            # cache before sending; publish the new frame only after every ACK.
            for part in updates:
                data = current if part.region is None else _pixer.region_bytes(current, part.region)
                reply = _pixer.upload_payload(
                    data,
                    self.host,
                    self.port,
                    progress_stream=io.StringIO(),
                    waveform=part.waveform,
                    region=part.region,
                )
                if planned and part.region is not None and not _pixer.panel_kept(reply, before):
                    # The frame restarted, or another computer uploaded: the rest of the panel is gone.
                    # send() keeps to the rectangle it was given; its copy of the panel is already forgotten.
                    update = Update("full", None, REPLACE, len(current))
                    updates = (update,)
                    reply = _pixer.upload_payload(
                        current, self.host, self.port, progress_stream=io.StringIO(), waveform=REPLACE
                    )
                    break
                before = reply
            if update.waveform in (REPLACE, CLEAN):
                notes = {"full-at": repr(time.time()), "fast": "0"}
            elif planned and shown is not None and shown.full_at is not None:  # FAST keeps prior flash timestamp when known
                notes = {"full-at": repr(shown.full_at), "fast": str(shown.fast + len(updates))}
            else:  # not counting: send's other waveforms, or show with no limits on a picture from another upload
                notes = {}
            if planned or update.region is None:  # after send's rectangle, the rest of the panel is not known
                _pixer.remember_shown(current, width, height, frame, {**notes, "mark": reply.hex()})
        return updates

    def _check_battery(self) -> None:
        """Raise LowBattery below min_battery, reading the battery at most every BATTERY_REUSE seconds."""
        if self.min_battery is None:
            return
        now = time.monotonic()
        if self._battery is None or now - self._battery[0] >= BATTERY_REUSE:
            self._battery = (now, _pixer.read_battery(self.host, self.port))
        if self._battery[1] < self.min_battery:
            raise LowBattery(self._battery[1], self.min_battery)

    def _due(self, shown: Shown) -> bool:
        """Whether a flash-free update should redraw the whole panel with a flash instead."""
        return _refresh_due(shown, full_after=self.full_after, full_every=self.full_every)

    def _frame(
        self, image: Union[str, Path, bytes, bytearray, memoryview, object], fit: str, orientation: str
    ) -> tuple[bytes, int, int]:
        return encode_image(image, dither=self.dither, fit=fit, orientation=orientation)
