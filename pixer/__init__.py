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

On the patched firmware, a local change redraws without a flash. A new
picture redraws with one flash (waveform 2), because the flash-free waveform
leaves a ghost of the old picture there. A new picture is one with no copy to
compare with, or one whose change covers over half the panel or is too tall
for a rectangle.

Flash-free updates leave a faint ghost that builds up, and the panel can lose
its picture when the frame restarts or on some Wi-Fi drops, which the frame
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
the same lock. An upload from another computer is not noticed, so run every
sender for a frame on one computer, all with the same address for it. With no
copy for this frame, as on the first run, the next update sends the whole
picture.

The package also does what pixer_upload.py and pixer_firmware.py do:

- discover(network=None, port=6000): the frames that answer on a network, by default this computer's /24.
- setup_wifi(ssid, password): from the frame's hotspot, join it to a WPA2 network.
- patch_firmware(stock): the stock MCU image, patched for flash-free and partial updates.
- Pixer.ping(), Pixer.battery(), and Pixer.status(): reachability, battery level, and firmware versions.
- Pixer.show(path, fit=..., orientation=...): the command line's --fit and --orientation for a file.
- Pixer.clear(): the whole panel white, with the stock redraw.
- Pixer.send(image, waveform=..., region=None, fit=..., orientation=...): the picture or a rectangle of it as given, with that waveform.
- Pixer.install_firmware(stock, slot=..., restore=False): write the patched (or stock) firmware to the MCU slot
  the frame is not running. The frame restarts.
- Pixer(min_battery=...): below it, show, clear, and send raise LowBattery and send nothing.
"""

from __future__ import annotations

import io
import ipaddress
import math
import struct
import time
import zlib
from pathlib import Path
from typing import NamedTuple, Optional, Union

import pixer_firmware as _firmware
import pixer_upload as _pixer
from pixer_upload import FrameBusy, PixerError, Region

__all__ = [
    "FIRMWARE",
    "FrameBusy",
    "LowBattery",
    "Pixer",
    "PixerError",
    "Region",
    "Shown",
    "Update",
    "changed_box",
    "discover",
    "patch_firmware",
    "plan",
    "setup_wifi",
    "shown_frame",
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
        return Shown(_pixer.pack_4bit(levels, width, height), full_at, fast)
    except (OSError, ValueError, KeyError, struct.error, zlib.error):
        return None


def discover(network: Optional[str] = None, port: int = _pixer.DEFAULT_PORT) -> list[str]:
    """Frames that answer the greeting on network, such as "10.1.7.0/24"; by default this computer's /24."""
    scanned = _pixer.local_network() if network is None else ipaddress.IPv4Network(network, strict=False)
    return _pixer.discover(scanned, port)


def setup_wifi(ssid: str, password: str) -> str:
    """From the frame's own hotspot, join it to the WPA2 network ssid. Returns the frame's device identifier."""
    return _pixer.setup_wifi(ssid, password).decode("ascii", errors="backslashreplace")


def patch_firmware(stock: bytes) -> bytes:
    """The stock MCU image, pixer.bin from the Pixer! app, patched for flash-free and partial updates."""
    return _firmware.patch(stock)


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
        return self._upload(*self._frame(image, fit, orientation), clean=clean, flash=flash)

    def clear(self) -> Update:
        """Turn the whole panel white with the stock redraw, kept as the shown picture like show(..., clean=True)."""
        white = b"\xff" * (PANEL[0] * PANEL[1] // 2)  # level 15, white, in both pixels of every byte
        return self._upload(white, *PANEL, Update("full", None, CLEAN, len(white)))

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
            return self._upload(current, width, height, Update("full", None, waveform, len(current)))
        area = _pixer.panel_region(Region(*region), width, height)
        return self._upload(current, width, height, Update("region", area, waveform, area.width * area.height // 2))

    def install_firmware(self, stock: bytes, *, slot: int, restore: bool = False) -> None:
        """Write the patched firmware, made from stock, to MCU slot 2 or 3, and restart the frame into it.

        stock is pixer.bin from the Pixer! app; anything else is refused, so
        only the reviewed patch or, with restore, the stock image itself is written.

        Write only the slot the frame is not running: the one not written last,
        or 3 if only the Pixer! app has written it. The frame restarts, so the
        next show sends the whole picture. On the 7.8" frame a restart can drop
        it off the LAN until a 15 s reset (hold the power button) and setup_wifi.
        """
        if not (_is_int(slot) and slot in _firmware.SLOTS):
            raise ValueError(f"slot must be one of {', '.join(map(str, _firmware.SLOTS))}")
        stock = bytes(stock)  # a copy, so the image checked is the image written
        _firmware.check_stock(stock)
        image = stock if restore else _firmware.patch(stock)
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            battery = _pixer.read_battery(self.host, self.port)
            if battery < _firmware.MIN_BATTERY:
                raise LowBattery(battery, _firmware.MIN_BATTERY)
            _pixer.SHOWN_PATH.unlink(missing_ok=True)  # raises if it stays: after the restart a stale copy would skip the redraw
            _firmware.install(image, f"/sys/mcuimg{slot}.bin", self.host, self.port)

    def _upload(
        self,
        current: bytes,
        width: int,
        height: int,
        update: Optional[Update] = None,
        clean: bool = False,
        flash: bool = True,
    ) -> Update:
        """Send update, or with none the change show plans; then keep current as the shown picture, but not after send's rectangle."""
        planned = update is None
        frame = _pixer.frame_id(self.host, self.port)
        with _pixer.frame_lock(self.host, self.port, self.lock_wait):
            shown = None
            if planned:
                shown = shown_frame(frame)
                update = plan(shown.picture if shown else None, current, self.firmware, clean, flash=flash)
                if update.kind == "none":
                    return update
                if flash and update.waveform == FAST and self._due(shown):
                    update = Update("full", None, REPLACE, len(current))
            self._check_battery()
            data = current if update.region is None else _pixer.region_bytes(current, update.region)
            _pixer.upload_payload(
                data,
                self.host,
                self.port,
                progress_stream=io.StringIO(),
                waveform=update.waveform,
                region=update.region,
            )
            if update.waveform in (REPLACE, CLEAN):
                notes = {"full-at": repr(time.time()), "fast": "0"}
            elif planned and shown is not None and shown.full_at is not None:  # FAST keeps prior flash timestamp when known
                notes = {"full-at": repr(shown.full_at), "fast": str(shown.fast + 1)}
            else:  # not counting: send's other waveforms, or show with no limits on a picture from another upload
                notes = None
            if planned or update.region is None:  # after send's rectangle, the rest of the panel is not known
                _pixer.remember_shown(current, width, height, frame, notes)
        return update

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
        if self.full_after is None and self.full_every is None:
            return False
        return (
            shown.full_at is None
            or self.full_after is not None and not 0 <= time.time() - shown.full_at < self.full_after  # or the clock went back
            or self.full_every is not None and shown.fast >= self.full_every
        )

    def _frame(self, image: Union[str, Path, object], fit: str, orientation: str) -> tuple[bytes, int, int]:
        if fit not in _pixer.FITS:
            raise ValueError(f"fit must be one of {', '.join(_pixer.FITS)}")
        if orientation not in _pixer.ORIENTATIONS:
            raise ValueError(f"orientation must be one of {', '.join(_pixer.ORIENTATIONS)}")
        if isinstance(image, (str, Path)):
            return _pixer.build_payload(Path(image), orientation, fit, self.dither)
        width, height = image.size
        if (width, height) not in (_pixer.LANDSCAPE_SIZE, _pixer.PORTRAIT_SIZE):
            raise ValueError(f"draw the image at 1872x1404 or 1404x1872, not {width}x{height}")
        plain = image.tobytes() if getattr(image, "mode", None) == "L" else b""
        if len(plain) == width * height:  # gray already, a byte a pixel, as pixer.draw draws: no per-pixel conversion
            levels = _pixer.quantize_gray(_pixer.neutral_gray(plain, rounded=self.dither != "app"), width, height, self.dither)
        else:
            levels = _pixer.quantize(image.convert("RGB").tobytes(), width, height, self.dither)
        return _pixer.pack_4bit(levels, width, height), width, height
