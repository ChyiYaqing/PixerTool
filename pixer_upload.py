#!/usr/bin/env python3
"""Configure Wi-Fi or upload an image to a G+ Pixer frame."""

from __future__ import annotations

import argparse
import contextlib
import errno
import fcntl
import getpass
import ipaddress
import json
import math
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import warnings
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Iterator, NamedTuple, Optional


DEFAULT_HOST = "192.168.1.1"
DEFAULT_PORT = 6000
PROBE_TIMEOUT = 5.0
PAIRING_TIMEOUT = 30.0
CHUNK_SIZE = 32 * 1024
# How long an upload waits for the frame to take more data. Wi-Fi loss on the
# frame's link makes TCP retransmit with growing gaps (1.3 s, 2.6 s, ...), so a
# stall can outlast a connect timeout and still finish.
STALL_TIMEOUT = 30.0
BAR_WIDTH = 28
REDRAW_INTERVAL = 0.1
MEGABYTE = 1024 * 1024
WIFI_HINT = 'Join the frame\'s own Wi-Fi network (for example "Pixer 0939"), then retry.'
STA_CLOSED_HINT = (
    "After a router or frame restart, stock firmware (such as GBT_170206-1_7.8A) "
    "accepts LAN connections on port 6000 and closes them immediately. Hold the "
    "power button for 15 seconds to factory-reset into hotspot mode, then re-run "
    "--setup-wifi."
)
LANDSCAPE_SIZE = (1872, 1404)
PORTRAIT_SIZE = (1404, 1872)
ACK_SIZE = 6
# Firmware from pixer_firmware.py answers this instead of #end1# until a whole
# picture has been loaded since the frame started: the display controller then
# held nothing of the panel's picture, so a rectangle leaves the rest unknown.
RESTARTED_ACK = b"#end0#"
# Firmware that marks each upload and sleeps on "resetin" (pixer_firmware.py, PXV).
SLEEPS = re.compile(r"GBT_170206-1_PXV[23]")
# The frame counts seconds in 17 bits and adds one: 36 hours.
MAX_SLEEP_MINUTES = 131070 // 60
STATUS_REPLY_SIZE = 64
STATUS_GREETING = "Hello PC!"
STATUS_QUIET_GAP = 0.3
DISCOVER_TIMEOUT = 1.0
DISCOVER_WORKERS = 64
DISCOVER_MAX_HOSTS = 1024
# Error-diffusion kernels as (dx, dy, weight); Atkinson drops 2/8 of the error.
DIFFUSION_KERNELS = {
    "floyd-steinberg": ((1, 0, 7 / 16), (-1, 1, 3 / 16), (0, 1, 5 / 16), (1, 1, 1 / 16)),
    "atkinson": tuple((dx, dy, 1 / 8) for dx, dy in ((1, 0), (2, 0), (-1, 1), (0, 1), (1, 1), (0, 2))),
    "none": (),
}
DITHER_METHODS = ("app", *DIFFUSION_KERNELS, "bayer")
# A 4 x 4 Bayer matrix. Compare the fraction between adjacent gray levels
# to the midpoint of each threshold bin, using integer arithmetic.
BAYER_TABLES = tuple(
    tuple(bytes(value // 17 + (32 * (value % 17) > 17 * (2 * rank + 1))
                for value in range(256)) for rank in row)
    for row in ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
)
WAVEFORMS = (*"0123456789", "d")
FITS = ("cover", "contain")
ORIENTATIONS = ("auto", "landscape", "portrait")
# Refuses decompression bombs while allowing 48-megapixel phone photos.
MAX_PIXELS = 100_000_000
HEIF_BRANDS = (b"heic", b"heix", b"mif1")
AVIF_BRANDS = (b"avif", b"avis")
MAX_FTYP_SIZE = 4096
MAX_HEIF_TILES = 512
HEIF_INPUT = ("-f", "mov", "-enable_drefs", "0")
FFMPEG_TIMEOUT = 60.0
# Not tempfile.gettempdir(): TMPDIR differs between a macOS shell and cron, and
# every process that talks to the frame must find the same lock.
LOCK_DIR = Path("/tmp")
# Long enough for another upload to finish: a few seconds of sending, then the redraw.
LOCK_WAIT = 300.0
LOCK_POLL = 0.5
# A picture of what the frame shows since the last upload that worked; pixer_web.py serves it.
SHOWN_PATH = Path.home() / ".cache" / "pixer" / "shown.png"


class PixerError(RuntimeError):
    """Raised for image conversion or device communication failures."""


class RetryableNetworkError(PixerError):
    """A temporary network failure or missing upload acknowledgement."""


class ConnectTimeout(RetryableNetworkError):
    """Raised when the TCP connection times out before any data is sent."""


class ConnectionClosedBeforeAck(RetryableNetworkError):
    """Raised when the frame closes the connection before the full ACK arrives."""


class FrameBusy(PixerError):
    """Raised when another PixerTool process on this computer holds the frame."""


@contextmanager
def frame_lock(host: str, port: int, wait: float) -> Iterator[None]:
    """Hold the frame, so a scheduled upload and a phone upload never overlap.

    The lock is a file shared by every PixerTool process on this computer.
    Waits up to `wait` seconds for another holder to finish.
    """
    if not host or "/" in host or "\\" in host or "\x00" in host:
        raise ValueError(f"invalid host for frame lock: {host!r}")
    path = LOCK_DIR / f"pixer-{host}-{port}.lock"
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise FrameBusy(
                        f"another PixerTool upload to {host}:{port} is still running; "
                        "try again in a few minutes"
                    ) from None
                time.sleep(min(LOCK_POLL, remaining))
        yield
    finally:
        os.close(descriptor)


def java_div(value: int, divisor: int) -> int:
    """Integer division truncated toward zero, matching Java."""
    quotient = abs(value) // abs(divisor)
    return -quotient if (value < 0) != (divisor < 0) else quotient


def run_tool(command: list[str], text: bool = False) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            command, capture_output=True, text=text, check=False, timeout=FFMPEG_TIMEOUT
        )
    except subprocess.TimeoutExpired as exc:
        name = Path(command[0]).name
        raise PixerError(f"{name} took longer than {FFMPEG_TIMEOUT:.0f} seconds") from exc


def _ffmpeg_input(image_path: Path) -> str:
    text = str(image_path)
    return f"./{text}" if text.startswith("-") else text


def is_heif(data: bytes) -> bool:
    """Recognize still HEIF/HEIC brands within a complete leading ISO BMFF ftyp box."""
    if data[4:8] != b"ftyp":
        return False
    size = int.from_bytes(data[:4], "big")
    header = 8
    if size == 1:
        size = int.from_bytes(data[8:16], "big")
        header = 16
    if not header + 8 <= size <= min(len(data), MAX_FTYP_SIZE) or (size - header) % 4:
        return False
    major = data[header:header + 4]
    if major in (b"isom", b"mp42", b"qt  ", *AVIF_BRANDS):
        return False
    brands = {major, *(data[offset:offset + 4] for offset in range(header + 8, size, 4))}
    if brands.intersection(AVIF_BRANDS) and not brands.intersection((b"heic", b"heix")):
        return False
    return bool(brands.intersection(HEIF_BRANDS))


def _is_heif_file(image_path: Path) -> bool:
    try:
        with image_path.open("rb") as image:
            return is_heif(image.read(MAX_FTYP_SIZE))
    except OSError:
        return False  # keep the normal ffmpeg error for missing or unreadable files


def _probe_heif(ffprobe: str, image_path: Path) -> tuple[str, int, int]:
    """Get the primary still image or grid and its displayed dimensions."""
    result = run_tool([
        ffprobe, "-v", "error", "-protocol_whitelist", "file", *HEIF_INPUT,
        "-max_pixels", str(MAX_PIXELS), "-show_entries",
        "stream=index,codec_type,width,height,nb_frames,duration_ts:stream_disposition=default:"
        "stream_side_data=rotation:stream_group=index,type:stream_group_components:"
        "stream_group_disposition=default:stream_group_side_data=rotation",
        "-of", "json", "-i", _ffmpeg_input(image_path),
    ], text=True)
    error = "could not read HEIC/HEIF image; install ffmpeg 7.1+ with HEIF grid and HEVC support"
    if result.returncode:
        detail = result.stderr.strip()
        raise PixerError(f"{error}: {detail}" if detail else error)
    try:
        metadata = json.loads(result.stdout)
        groups = metadata.get("stream_groups", ())
        primary = next((g for g in groups if g.get("disposition", {}).get("default")), None)
        if primary is not None:
            if primary["type"] != "Tile Grid":
                raise ValueError("unsupported HEIF stream group")
            selector = f"g:{int(primary['index'])}"
            dimensions = primary["components"][0]
            nb_tiles = int(dimensions["nb_tiles"])
            if nb_tiles <= 0 or nb_tiles > MAX_HEIF_TILES:
                raise PixerError(
                    f"HEIC/HEIF tile grid has {nb_tiles} tiles; limit is {MAX_HEIF_TILES}"
                )
            coded_width, coded_height = int(dimensions["coded_width"]), int(dimensions["coded_height"])
            if coded_width <= 0 or coded_height <= 0:
                raise ValueError("invalid HEIF coded dimensions")
            coded = coded_width * coded_height
        else:
            primary = next(s for s in metadata["streams"] if s["codec_type"] == "video"
                           and s.get("disposition", {}).get("default")
                           and s.get("nb_frames") == "1" and "duration_ts" not in s)
            selector = str(int(primary["index"]))
            dimensions, coded = primary, 0
        width, height = int(dimensions["width"]), int(dimensions["height"])
        rotation = next((float(side["rotation"]) for side in primary.get("side_data_list", ())
                         if "rotation" in side), 0.0)
        if not math.isfinite(rotation):
            raise ValueError("non-finite HEIF rotation")
    except (KeyError, IndexError, TypeError, ValueError, StopIteration) as exc:
        raise PixerError(error) from exc
    if width <= 0 or height <= 0 or max(width * height, coded) > MAX_PIXELS:
        raise PixerError(f"HEIC/HEIF image dimensions exceed the {MAX_PIXELS}-pixel limit or are invalid")
    if abs(rotation) % 180 == 90:
        width, height = height, width
    return selector, width, height


def probe_image_size(image_path: Path) -> tuple[int, int]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise PixerError("ffprobe was not found; install ffmpeg first")
    if _is_heif_file(image_path):
        _, width, height = _probe_heif(ffprobe, image_path)
        return width, height
    command = [
        ffprobe,
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-max_pixels",
        str(MAX_PIXELS),
        "-select_streams",
        "v:0",
        "-read_intervals",
        "%+#1",
        "-show_entries",
        "frame=width,height:frame_side_data=rotation",
        "-of",
        "default=noprint_wrappers=1",
        "-i",
        _ffmpeg_input(image_path),
    ]
    result = run_tool(command, text=True)
    if result.returncode != 0:
        detail = result.stderr.strip() or "unsupported or unreadable image"
        raise PixerError(f"could not read image dimensions: {detail}")
    fields = dict(
        line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
    )
    try:
        width, height = int(fields["width"]), int(fields["height"])
        raw_rotation = fields.get("rotation", "0").strip()
        rotation = 0 if raw_rotation in ("", "N/A") else int(float(raw_rotation))
    except (KeyError, ValueError, OverflowError) as exc:
        detail = result.stderr.strip() or "unsupported or unreadable image"
        raise PixerError(f"could not read image dimensions: {detail}") from exc
    if width <= 0 or height <= 0:
        raise PixerError("image dimensions must be positive")
    # ffmpeg applies EXIF orientation when converting, so report the shown size.
    if abs(rotation) % 180 == 90:
        width, height = height, width
    return width, height


def target_size(image_path: Path, orientation: str) -> tuple[int, int]:
    if orientation == "landscape":
        return LANDSCAPE_SIZE
    if orientation == "portrait":
        return PORTRAIT_SIZE
    width, height = probe_image_size(image_path)
    return LANDSCAPE_SIZE if width >= height else PORTRAIT_SIZE


def convert_to_rgb(
    image_path: Path, width: int, height: int, fit: str = "cover"
) -> bytes:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise PixerError("ffmpeg was not found")
    if fit == "cover":
        transform = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},format=rgb24"
        )
    else:
        transform = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=white,format=rgb24"
        )
    input_format = ()
    filters = ("-vf", transform)
    if _is_heif_file(image_path):
        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            raise PixerError("ffprobe was not found; install ffmpeg first")
        selector, _, _ = _probe_heif(ffprobe, image_path)
        input_format = HEIF_INPUT
        # ffmpeg builds its own complex filtergraph for a grid, so connect
        # the resize to its output instead of using a simple -vf filter.
        filters = ("-filter_complex", f"[0:{selector}]{transform}[photo]", "-map", "[photo]")
    command = [
        ffmpeg,
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        *input_format,
        "-max_pixels",
        str(MAX_PIXELS),
        "-i",
        _ffmpeg_input(image_path),
        *filters,
        "-frames:v",
        "1",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    result = run_tool(command)
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        if input_format:
            raise PixerError(f"could not decode HEIC/HEIF with this ffmpeg build: {detail}")
        raise PixerError(f"ffmpeg conversion failed: {detail}")
    expected = width * height * 3
    if len(result.stdout) != expected:
        raise PixerError(
            f"ffmpeg returned {len(result.stdout)} bytes; expected {expected}"
        )
    return result.stdout


def rgb_to_gray(rgb: bytes, width: int, height: int, rounded: bool = False) -> bytes:
    """Match the app's integer Rec. 601 grayscale conversion.

    The app's weights sum to 65535 and truncate, so white becomes 254. The
    rounded variant keeps neutral grays exact.
    """
    expected = width * height * 3
    if len(rgb) != expected:
        raise ValueError(f"RGB buffer is {len(rgb)} bytes; expected {expected}")
    # Each pixel gets 32 bits of one long integer, so a few long multiplications do them all.
    count = width * height
    total = int.from_bytes((32768).to_bytes(4, "little") * count, "little") if rounded else 0
    for channel, weight in enumerate((19595, 38469, 7471)):
        lanes = bytearray(4 * count)
        lanes[0::4] = rgb[channel::3]
        total += int.from_bytes(lanes, "little") * weight
    return total.to_bytes(4 * count, "little")[2::4]


def dither_16_levels(gray: bytes, width: int, height: int) -> bytearray:
    """Replicate EditActivity.eternityImage's 16-level error diffusion."""
    expected = width * height
    if len(gray) != expected:
        raise ValueError(f"gray buffer is {len(gray)} bytes; expected {expected}")
    # A pixel's level and remainder depend only on its gray plus its share of the error,
    # a sum from -7 to 263. The tables hold both for every sum, which is stored plus 7.
    level_of, remainder_of = [], []
    for component in range(-7, 264):
        level = java_div(component, 17)
        remainder = component - (level * 17)
        if remainder > 8:
            level += 1
            remainder -= 17
        level_of.append(min(15, max(0, level)))
        remainder_of.append(remainder)
    # The share is a quarter of: twice the left pixel's remainder, plus the remainders above
    # and above right, plus 2. A remainder is -8 to 8 and is stored plus 8.
    share = [java_div(total - 32 + 2, 4) + 7 for total in range(65)]
    left = [2 * (remainder + 8) for remainder in remainder_of]
    stored = [remainder + 8 for remainder in remainder_of]
    levels = bytearray(expected)
    above = bytes([16]) * width
    for start in range(0, expected, width):
        component = 7  # no remainder
        row = [
            component := value + share[error + left[component]]
            for value, error in zip(gray[start:start + width], above)
        ]
        levels[start:start + width] = map(level_of.__getitem__, row)
        remainders = bytes(map(stored.__getitem__, row))
        above = (
            int.from_bytes(remainders, "little") + int.from_bytes(remainders[1:] + b"\x08", "little")
        ).to_bytes(width, "little")
    return levels


def diffuse_16_levels(gray: bytes, width: int, height: int, method: str) -> bytearray:
    """Quantize to 16 levels, spreading each pixel's error over a 2-D kernel."""
    expected = width * height
    if len(gray) != expected:
        raise ValueError(f"gray buffer is {len(gray)} bytes; expected {expected}")
    kernel = DIFFUSION_KERNELS[method]
    if not kernel:  # each pixel on its own: the nearest level, as below
        return bytearray(gray.translate(bytes(min(15, int(value / 17 + 0.5)) for value in range(256))))
    pad = 2
    rows = [[0.0] * (width + 2 * pad) for _ in range(3)]
    levels = bytearray(expected)
    for row in range(height):
        errors = rows[0]
        row_offset = row * width
        for column in range(width):
            value = gray[row_offset + column] + errors[column + pad]
            level = min(15, max(0, int(value / 17 + 0.5)))
            levels[row_offset + column] = level
            error = value - level * 17
            for dx, dy, weight in kernel:
                rows[dy][column + pad + dx] += error * weight
        rows = rows[1:] + [[0.0] * (width + 2 * pad)]
    return levels


def pack_4bit(levels: bytes, width: int, height: int) -> bytes:
    """Pack pixels exactly as the Android app, rotating portrait data."""
    if len(levels) != width * height:
        raise ValueError("level buffer does not match dimensions")
    if width % 2 != 0 or height % 2 != 0:
        raise ValueError("Pixer image dimensions must be even")
    levels = bytes(levels)
    if width > height:  # each byte is two pixels of a row, the left one low
        low, high = levels[0::2], levels[1::2]
    else:  # each run of height // 2 bytes is one column, from the right, two rows to a byte
        half = height // 2
        low, high = bytearray(width * half), bytearray(width * half)
        for run in range(width):
            column = width - 1 - run
            low[run * half:(run + 1) * half] = levels[column::2 * width]
            high[run * half:(run + 1) * half] = levels[column + width::2 * width]
    shifted = bytes(high).translate(bytes((level << 4) & 0xFF for level in range(256)))
    size = width * height // 2
    return (int.from_bytes(low, "little") | int.from_bytes(shifted, "little")).to_bytes(size, "little")


def unpack_4bit(packed: bytes, width: int, height: int) -> bytes:
    """The levels pack_4bit packed, in the image's own orientation."""
    if len(packed) * 2 != width * height:
        raise ValueError("packed buffer does not match dimensions")
    low, high = bytes(b & 15 for b in range(256)), bytes(b >> 4 for b in range(256))
    levels = bytearray(width * height)
    if width > height:
        levels[0::2], levels[1::2] = packed.translate(low), packed.translate(high)
    else:  # each run of height // 2 bytes is one column, from the right, two rows to a byte
        half = height // 2
        for run in range(width):
            column, pairs = width - 1 - run, packed[run * half:(run + 1) * half]
            levels[column::2 * width] = pairs.translate(low)
            levels[column + width::2 * width] = pairs.translate(high)
    return bytes(levels)


def gray_png(
    levels: bytes, width: int, height: int, frame: str = "", notes: Optional[dict[str, str]] = None
) -> bytes:
    """An 8-bit grayscale PNG of 16-level pixels (0 is black), naming the frame it shows, with notes as more
    text chunks."""
    gray = levels.translate(bytes(min(v, 15) * 17 for v in range(256)))
    rows = b"".join(b"\0" + gray[y * width:(y + 1) * width] for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    texts = {**({"frame": frame} if frame else {}), **(notes or {})}
    text = b"".join(chunk(b"tEXt", key.encode("ascii") + b"\0" + value.encode("ascii")) for key, value in texts.items())
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + text
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def frame_id(host: str, port: int) -> str:
    return f"{host}:{port}"


def forget_shown() -> None:
    """The panel is about to change: drop the picture of what it showed."""
    with contextlib.suppress(OSError):
        SHOWN_PATH.unlink(missing_ok=True)


def remember_shown(
    payload: bytes, width: int, height: int, frame: str = "", notes: Optional[dict[str, str]] = None
) -> None:
    """Keep a picture of what was just uploaded, as frame shows it. Never fails the upload."""
    fresh = SHOWN_PATH.with_name(f"{SHOWN_PATH.name}.{os.getpid()}.{threading.get_ident()}.new")
    try:
        SHOWN_PATH.parent.mkdir(parents=True, exist_ok=True)
        fresh.write_bytes(gray_png(unpack_4bit(payload, width, height), width, height, frame, notes))
        fresh.replace(SHOWN_PATH)
    except (OSError, ValueError) as exc:
        for stale in (fresh, SHOWN_PATH):  # no picture is better than the one before this upload
            try:
                stale.unlink(missing_ok=True)
            except OSError:
                pass
        print(f"warning: could not keep a copy of the shown image: {exc}", file=sys.stderr)


def build_payload(
    image_path: Path, orientation: str, fit: str, dither: str = "app"
) -> tuple[bytes, int, int]:
    width, height = target_size(image_path, orientation)
    rgb = convert_to_rgb(image_path, width, height, fit)
    return pack_4bit(quantize(rgb, width, height, dither), width, height), width, height


def quantize(rgb: bytes, width: int, height: int, dither: str = "app") -> bytearray:
    """Reduce RGB pixels to the panel's 16 gray levels."""
    return quantize_gray(rgb_to_gray(rgb, width, height, rounded=dither != "app"), width, height, dither)


def quantize_gray(gray: bytes, width: int, height: int, dither: str = "app") -> bytearray:
    """Reduce gray pixels, as rgb_to_gray gives them for this dither, to the panel's 16 gray levels."""
    if dither == "app":
        return dither_16_levels(gray, width, height)
    if dither == "bayer":
        expected = width * height
        if len(gray) != expected:
            raise ValueError(f"gray buffer is {len(gray)} bytes; expected {expected}")
        levels = bytearray(expected)
        for row in range(height):
            start = row * width
            end = start + width
            for column, table in enumerate(BAYER_TABLES[row % 4]):
                levels[start + column:end:4] = gray[start + column:end:4].translate(table)
        return levels
    return diffuse_16_levels(gray, width, height, dither)


def neutral_gray(values: bytes, rounded: bool = False) -> bytes:
    """What rgb_to_gray gives for pixels whose red, green and blue are each one of values, without its loop."""
    bias = 32768 if rounded else 0
    return values.translate(bytes(((value * 65535) + bias) >> 16 for value in range(256)))


class Region(NamedTuple):
    x: int
    y: int
    width: int
    height: int


# Firmware from pixer_firmware.py reads the 8-byte file name as a Region and
# loads the pixels into just that area. It writes every received block as
# 1024 bytes, so a region must be whole blocks, and keeps 16-pixel columns.
# The name waits in one RAM slot until the display task takes the first block.
# The MCU has four block buffers, freed in order, so a fifth block cannot
# arrive before then, nor can the next upload's name if this one completes.
REGION_BLOCK = 1024
REGION_MIN_BLOCKS = 5
REGION_ALIGN = 16


def check_region(region: Region, payload_length: int) -> None:
    """Refuse a region the patched firmware would load wrongly."""
    x, y, w, h = region
    panel_width, panel_height = LANDSCAPE_SIZE
    if (
        min(x, y) < 0
        or x % REGION_ALIGN
        or w % REGION_ALIGN
        or min(w, h) < 1
        or x + w > panel_width
        or y + h > panel_height
        or payload_length != w * h // 2
        or payload_length % REGION_BLOCK
        or payload_length < REGION_MIN_BLOCKS * REGION_BLOCK
    ):
        raise ValueError(f"{region} with {payload_length} bytes is not a region the firmware can load")


def parse_region(text: str) -> Region:
    try:
        x, y, width, height = (int(part) for part in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("use X,Y,WIDTH,HEIGHT in pixels") from None
    if min(x, y) < 0 or min(width, height) < 1:
        raise argparse.ArgumentTypeError("X and Y must be 0 or more, WIDTH and HEIGHT 1 or more")
    return Region(x, y, width, height)


def panel_region(region: Region, width: int, height: int) -> Region:
    """Map a rectangle of a width x height image onto the packed panel, grown to what the firmware loads."""
    x, y, w, h = region
    if min(x, y) < 0 or min(w, h) < 1:
        raise ValueError("region needs x and y from 0, and width and height from 1")
    if x + w > width or y + h > height:
        raise ValueError(f"region {x},{y},{w},{h} does not fit the {width}x{height} image")
    if width < height:  # pack_4bit turns image column c into panel row width - 1 - c
        x, y, w, h = y, width - x - w, h, w
    panel_height = LANDSCAPE_SIZE[1]
    left = x - x % REGION_ALIGN
    w = -(-(x + w) // REGION_ALIGN) * REGION_ALIGN - left
    rows = 2 * REGION_BLOCK // math.gcd(w, 2 * REGION_BLOCK)  # w * h / 2 bytes, whole blocks
    h = max(h, -(-2 * REGION_MIN_BLOCKS * REGION_BLOCK // w))
    h = -(-h // rows) * rows
    if h > panel_height:
        raise ValueError("region is too tall to send as whole blocks; upload without --region")
    return Region(left, min(y, panel_height - h), w, h)


def region_bytes(payload: bytes, region: Region) -> bytes:
    row = LANDSCAPE_SIZE[0] // 2
    start, end = region.x // 2, (region.x + region.width) // 2
    return b"".join(
        payload[line * row + start : line * row + end]
        for line in range(region.y, region.y + region.height)
    )


def new_mark() -> bytes:
    """Two random bytes for a whole picture, which PXV firmware answers with (see panel_kept).

    The first is neither 0 nor "0", which stands for a restart. The second is odd.
    """
    first = secrets.choice([value for value in range(1, 256) if value != ord("0")])
    return bytes((first, secrets.randbelow(128) * 2 + 1))


def panel_kept(reply: bytes, before: Optional[bytes]) -> bool:
    """Whether the panel still showed our picture around the rectangle that reply acknowledges.

    before is the reply to our upload before it, or None if unknown. PXV firmware
    ends its replies with a mark: two bytes from the last whole picture, the second
    raised by 2 for every upload. Any other mark means someone else uploaded in
    between. Older firmware always answers "#end1#" and cannot tell.
    """
    if reply[4:5] == RESTARTED_ACK[4:5]:
        return False
    if before is None or reply == before == b"#end1#":
        return True
    return reply == before[:5] + bytes(((before[5] + 2) % 256,))


def file_header(payload_length: int, region: Optional[Region] = None, mark: bytes = b"ag") -> bytes:
    """The start of an upload. mark goes into a whole picture's name; the default gives the app's "imagebin"."""
    if payload_length < 0 or payload_length > 99_999_999:
        raise ValueError("payload length does not fit the Pixer header")
    if region is not None:
        check_region(region, payload_length)
    name = b"im" + mark + b"ebin" if region is None else struct.pack("<4H", *region)
    return f"#file#0008{payload_length:08d}".encode("ascii") + name


class Progress:
    """Draw upload progress on one line, or as plain lines when redirected."""

    def __init__(self, total: int, stream=None) -> None:
        self.total = max(total, 1)
        self.stream = sys.stderr if stream is None else stream
        self.interactive = self.stream.isatty()
        self.started = time.monotonic()
        self.last_draw = 0.0
        self.next_percent = 10
        self.announced_wait = False
        self.dirty = False

    def _redraw(self, text: str) -> None:
        self.stream.write(f"\r{text}\x1b[K")
        self.stream.flush()
        self.dirty = True

    def sent(self, count: int) -> None:
        now = time.monotonic()
        percent = (count * 100) // self.total
        if not self.interactive:
            if percent >= self.next_percent:
                self.next_percent = percent - (percent % 10) + 10
                print(
                    f"Sent {percent}% "
                    f"({count / MEGABYTE:.2f}/{self.total / MEGABYTE:.2f} MB)",
                    file=self.stream,
                    flush=True,
                )
            return
        if count < self.total and now - self.last_draw < REDRAW_INTERVAL:
            return
        self.last_draw = now
        filled = (BAR_WIDTH * count) // self.total
        bar = ("\u2588" * filled) + ("\u2591" * (BAR_WIDTH - filled))
        rate = count / max(now - self.started, 0.001) / MEGABYTE
        self._redraw(
            f"  [{bar}] {percent:3d}%  "
            f"{count / MEGABYTE:.2f}/{self.total / MEGABYTE:.2f} MB  {rate:.1f} MB/s"
        )

    def waiting(self) -> None:
        """Show that the frame is refreshing, which can take tens of seconds."""
        elapsed = time.monotonic() - self.started
        if not self.interactive:
            if not self.announced_wait:
                self.announced_wait = True
                print("Waiting for the frame to refresh", file=self.stream, flush=True)
            return
        if time.monotonic() - self.last_draw < REDRAW_INTERVAL:
            return
        self.last_draw = time.monotonic()
        self._redraw(f"  Waiting for the frame to refresh... {elapsed:.0f}s")

    def close(self) -> None:
        """End the current line so the next stage starts a fresh one."""
        self.last_draw = 0.0
        if self.dirty:
            self.stream.write("\n")
            self.stream.flush()
            self.dirty = False


def local_source_address(host: str) -> Optional[str]:
    """Address this computer would use to reach host; no packets are sent."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect((host, 9))
        return probe.getsockname()[0]
    except OSError:
        return None
    finally:
        probe.close()


def network_advice(host: str) -> str:
    """Explain, from the local routing table, why the frame is out of reach."""
    if host != DEFAULT_HOST:
        return (
            "Check the frame's current IP address and whether the network allows "
            "this computer to reach it. The frame may also be asleep."
        )
    try:
        target = ipaddress.IPv4Address(host)
    except ipaddress.AddressValueError:
        return WIFI_HINT
    source = local_source_address(host)
    if source is None:
        return f"This computer has no route to {host}. {WIFI_HINT}"
    if ipaddress.IPv4Address(source) not in ipaddress.ip_network(
        f"{target}/24", strict=False
    ):
        return (
            f"This computer is at {source}, a different network from {host}. "
            f"{WIFI_HINT}"
        )
    return (
        f"This computer is at {source}, on the same network as {host}, so the "
        "frame is probably asleep. Press its button once and try again."
    )


def unreachable_message(host: str, port: int, timeout: float, exc: OSError) -> str:
    if isinstance(exc, ConnectionRefusedError):
        reason = f"something answered at {host}, but nothing is listening on port {port}"
    elif isinstance(exc, (socket.timeout, TimeoutError)):
        reason = f"no response within {timeout:.0f} seconds"
    else:
        reason = str(exc)
    return (
        f"cannot reach Pixer at {host}:{port}: {reason}.\n"
        f"  {network_advice(host)}"
    )


def _network_error_type(exc: OSError) -> type[PixerError]:
    if isinstance(exc, socket.gaierror):
        return RetryableNetworkError if exc.errno == socket.EAI_AGAIN else PixerError
    if isinstance(exc, (ConnectionError, socket.timeout, TimeoutError)) or exc.errno in (
        errno.ENETDOWN, errno.ENETUNREACH, errno.ENETRESET, errno.EHOSTDOWN, errno.EHOSTUNREACH, errno.ENOTCONN,
    ):
        return RetryableNetworkError
    return PixerError


def connect_to_pixer(host: str, port: int, timeout: float) -> socket.socket:
    try:
        return socket.create_connection((host, port), timeout=timeout)
    except (socket.timeout, TimeoutError) as exc:
        raise ConnectTimeout(unreachable_message(host, port, timeout, exc)) from exc
    except OSError as exc:
        error = _network_error_type(exc)
        raise error(unreachable_message(host, port, timeout, exc)) from exc


def probe_device(host: str, port: int, timeout: float = PROBE_TIMEOUT) -> None:
    connect_to_pixer(host, port, timeout).close()


def printable(reply: bytes) -> str:
    """Decode a device reply with control and non-ASCII bytes escaped."""
    text = reply.strip(b"\x00\r\n ").decode("latin-1")
    return text.encode("unicode_escape").decode("ascii")


def read_reply(sock: socket.socket, wait: float) -> bytes:
    """Read one status reply. TCP has no message boundaries, so after the first
    bytes arrive, keep collecting until the frame goes quiet."""
    reply = bytearray()
    sock.settimeout(wait)
    try:
        while len(reply) < STATUS_REPLY_SIZE:
            chunk = sock.recv(STATUS_REPLY_SIZE - len(reply))
            if not chunk:
                break
            reply.extend(chunk)
            sock.settimeout(STATUS_QUIET_GAP)
    except socket.timeout:
        if not reply:
            raise
    finally:
        sock.settimeout(wait)
    return bytes(reply)


def discard_reply(sock: socket.socket, window: float) -> None:
    """Read and drop whatever arrives within window seconds."""
    deadline = time.monotonic() + window
    try:
        while (remaining := deadline - time.monotonic()) > 0:
            sock.settimeout(remaining)
            if not sock.recv(STATUS_REPLY_SIZE):
                return
    except socket.timeout:
        pass


def query(sock: socket.socket, command: bytes, timeout: float, closed_hint: str = "") -> str:
    name = command.decode("ascii")
    try:
        sock.sendall(command)
        reply = read_reply(sock, timeout)
    except socket.timeout as exc:
        raise PixerError(f"Pixer did not answer {name} within {timeout:.0f} seconds") from exc
    except OSError as exc:
        raise PixerError(f"the connection to Pixer failed during {name}: {exc}") from exc
    if not reply:
        message = f"Pixer closed the connection after {name}"
        if closed_hint:
            message = f"{message}.\n  {closed_hint}"
        raise PixerError(message)
    return printable(reply)


def battery_percent(text: str) -> str:
    if not text.isdigit() or int(text) > 100:
        raise PixerError(f"Pixer returned an unreadable battery level: {text!r}")
    return f"{int(text)}%"


def read_status(host: str, port: int, timeout: float = PROBE_TIMEOUT) -> dict[str, str]:
    """Query firmware versions and battery, as MainActivityV2.checkPixer does."""
    closed_hint = "" if host == DEFAULT_HOST else STA_CLOSED_HINT
    with connect_to_pixer(host, port, timeout) as sock:
        greeting = query(sock, b"#TEST#", timeout, closed_hint=closed_hint)
        if greeting == STATUS_GREETING:
            ble = query(sock, b"bleVersion", timeout)
        elif greeting.startswith(STATUS_GREETING):
            # The app reads the BLE version from a longer greeting, then still
            # sends bleVersion without reading. Discard any reply so it cannot
            # be mistaken for the next answer.
            ble = greeting[len(STATUS_GREETING):]
            try:
                sock.sendall(b"bleVersion")
                discard_reply(sock, STATUS_QUIET_GAP)
                sock.settimeout(timeout)
            except OSError as exc:
                raise PixerError(f"the connection to Pixer failed during bleVersion: {exc}") from exc
        else:
            raise PixerError(f"unexpected reply to #TEST#: {greeting!r}")
        status = {
            "BLE firmware": ble,
            "Display firmware": query(sock, b"iteVersion", timeout),
            "MCU firmware": query(sock, b"mcuVersion", timeout),
        }
        battery = query(sock, b"batteryLevel", timeout)
    return {"Battery": battery_percent(battery), **status}


def read_battery(host: str, port: int) -> int:
    """Read the frame's battery level as a percentage."""
    return int(read_status(host, port)["Battery"].removesuffix("%"))


def is_pixer(host: str, port: int, timeout: float = DISCOVER_TIMEOUT) -> bool:
    """Tell a Pixer from any other service on the port by its #TEST# greeting."""
    expected = STATUS_GREETING.encode("ascii")
    reply = b""
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.sendall(b"#TEST#")
            deadline = time.monotonic() + timeout
            while len(reply) < len(expected):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                sock.settimeout(remaining)
                chunk = sock.recv(len(expected) - len(reply))
                if not chunk:
                    break
                reply += chunk
    except OSError:
        return False
    return reply == expected


def local_network() -> ipaddress.IPv4Network:
    """The /24 around the address this computer uses for its default route,
    or for the frame's hotspot when there is no default route."""
    source = local_source_address("192.0.2.1") or local_source_address(DEFAULT_HOST)
    if source is None:
        raise PixerError("this computer has no network route; pass a network such as 10.1.7.0/24")
    return ipaddress.ip_network(f"{source}/24", strict=False)


def discover(network: ipaddress.IPv4Network, port: int, timeout: float = DISCOVER_TIMEOUT) -> list[str]:
    if network.num_addresses > DISCOVER_MAX_HOSTS:
        raise PixerError(
            f"{network} has {network.num_addresses} addresses; scan at most {DISCOVER_MAX_HOSTS}"
        )
    hosts = [str(host) for host in network.hosts()]
    with ThreadPoolExecutor(DISCOVER_WORKERS) as pool:
        answers = pool.map(lambda host: is_pixer(host, port, timeout), hosts)
        return [host for host, answered in zip(hosts, answers) if answered]


def wifi_field(value: str, name: str) -> bytes:
    encoded = value.encode("utf-8")
    if not 1 <= len(encoded) <= 32 or b"\x00" in encoded:
        raise PixerError(f"{name} must be 1 to 32 UTF-8 bytes with no NUL bytes")
    return encoded.ljust(32, b"\x00")


def setup_wifi(ssid: str, password: str) -> bytes:
    ssid_field = wifi_field(ssid, "Wi-Fi name")
    if len(password.encode("utf-8")) < 8:
        raise PixerError("the WPA2 password must be at least 8 bytes long")
    password_field = wifi_field(password, "Wi-Fi password")
    account = b"pixer@pixer.invalid".ljust(50, b"\x00")
    token = f"{secrets.randbelow(10_000):04d}{secrets.randbits(32):08x}".encode("ascii")
    settings = b"#UPDT#" + ssid_field + password_field + account + b"2" + token + b"1"

    with connect_to_pixer(DEFAULT_HOST, DEFAULT_PORT, PROBE_TIMEOUT) as sock, sock.makefile("rb") as reply:
        sock.settimeout(PAIRING_TIMEOUT)
        try:
            sock.sendall(b"#SSID#")
            count = reply.read(2)
            if len(count) != 2 or not count.isdigit():
                raise PixerError("Pixer did not return a valid Wi-Fi scan count")
            # Stock direct-mode firmware sends one blank record with count 00.
            scan_size = 33 * max(1, int(count))
            scan = reply.read(scan_size)
            if len(scan) != scan_size or (count == b"00" and scan != bytes(32) + b"0"):
                raise PixerError("Pixer did not return the expected Wi-Fi scan response")
        except OSError as exc:
            raise PixerError("could not read the Pixer Wi-Fi scan response") from exc
        try:
            sock.sendall(settings)
            if reply.read(6) != b"#SMAC#":
                raise PixerError("missing #SMAC# response")
            device_id = reply.read(25)
            if len(device_id) != 25 or device_id[12:13] != b"@":
                raise PixerError("incomplete device identifier")
            sock.sendall(b"#MACS#")
        except (OSError, PixerError) as exc:
            raise PixerError(
                f"Wi-Fi setup could not be confirmed ({exc}). Check whether the "
                "frame joined the target network before trying again."
            ) from exc
        return device_id


def sleep_frame(host: str, port: int, minutes: int, timeout: float = PROBE_TIMEOUT) -> None:
    """Turn the frame's MCU and Wi-Fi off for minutes; it then starts by itself and rejoins its network."""
    if not 1 <= minutes <= MAX_SLEEP_MINUTES:
        raise ValueError(f"the frame can sleep for 1 to {MAX_SLEEP_MINUTES} minutes")
    version = read_status(host, port, timeout)["MCU firmware"]
    if not SLEEPS.fullmatch(version):  # any other firmware would restart at once
        raise PixerError(f"the frame runs {version!r}; sleeping needs firmware PXV from pixer_firmware.py")
    with connect_to_pixer(host, port, timeout) as sock:
        greeting = query(sock, b"#TEST#", timeout)
        if greeting != STATUS_GREETING:
            raise PixerError(f"unexpected reply to #TEST#: {greeting!r}")
        sock.sendall(b"resetin %d" % (minutes * 60))


def upload_payload(
    payload: bytes,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    connect_timeout: float = 10.0,
    stall_timeout: float = STALL_TIMEOUT,
    ack_timeout: float = 180.0,
    progress_stream=None,
    waveform: str = "d",
    region: Optional[Region] = None,
) -> bytes:
    if waveform not in WAVEFORMS:
        raise ValueError(f"waveform must be one of {', '.join(WAVEFORMS)}")
    header = file_header(len(payload), region, new_mark())
    sent = 0
    progress = Progress(len(payload), stream=progress_stream)
    try:
        with connect_to_pixer(host, port, connect_timeout) as sock:
            forget_shown()  # whatever happens next, the old picture may be gone
            sock.settimeout(stall_timeout)
            sock.sendall(header)
            view = memoryview(payload)
            while sent < len(payload):
                end = min(sent + CHUNK_SIZE, len(payload))
                sock.sendall(view[sent:end])
                sent = end
                progress.sent(sent)
            sock.sendall(b"#MOVE#" + waveform.encode("ascii"))
            progress.close()
            progress.started = time.monotonic()

            deadline = time.monotonic() + ack_timeout
            acknowledgement = bytearray()
            while len(acknowledgement) < ACK_SIZE:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RetryableNetworkError(
                        "image data was sent, but Pixer did not acknowledge "
                        f"completion within {ack_timeout:.0f} seconds.\n"
                        "  The frame may still be refreshing; look at it before "
                        "uploading again."
                    )
                progress.waiting()
                sock.settimeout(min(1.0, remaining))
                try:
                    chunk = sock.recv(ACK_SIZE - len(acknowledgement))
                except socket.timeout:
                    continue
                if not chunk:
                    message = "Pixer closed the connection before acknowledging"
                    if host != DEFAULT_HOST:
                        message = f"{message}.\n  {STA_CLOSED_HINT}"
                    raise ConnectionClosedBeforeAck(message)
                acknowledgement.extend(chunk)
            return bytes(acknowledgement)
    except PixerError:
        raise
    except OSError as exc:
        percent = (sent * 100) // len(payload) if payload else 0
        network = "its Wi-Fi" if host == DEFAULT_HOST else "a network that can reach it"
        advice = f"Keep the frame powered and stay on {network}, then upload again."
        if host != DEFAULT_HOST and isinstance(exc, (BrokenPipeError, ConnectionResetError)):
            advice = f"{advice}\n  {STA_CLOSED_HINT}"
        error = _network_error_type(exc)
        raise error(
            f"the connection to Pixer was lost after sending {sent} of "
            f"{len(payload)} bytes ({percent}%): {exc}\n"
            f"  {advice}"
        ) from exc
    finally:
        progress.close()


def tcp_port(text: str) -> int:
    port = int(text)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("must be between 1 and 65535")
    return port


def battery_threshold(text: str) -> int:
    level = int(text)
    if not 1 <= level <= 100:
        raise argparse.ArgumentTypeError("must be between 1 and 100")
    return level


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Upload an image directly to a G+ Pixer frame"
    )
    parser.add_argument("image", nargs="?", type=Path, help="JPEG, PNG, or other ffmpeg-readable image")
    parser.add_argument("--host", help=f"frame address (default: {DEFAULT_HOST})")
    parser.add_argument("--port", type=tcp_port, default=DEFAULT_PORT)
    parser.add_argument("--orientation", choices=ORIENTATIONS, default="auto")
    parser.add_argument("--fit", choices=FITS, default="cover")
    parser.add_argument(
        "--dither",
        choices=DITHER_METHODS,
        default="app",
        help="how to reduce the image to 16 grays (default: app, the original app's)",
    )
    parser.add_argument(
        "--waveform",
        choices=tuple("0123456789"),
        default="d",
        help="redraw with this display waveform and no white fill first; "
        "needs firmware installed by pixer_firmware.py (stock firmware ignores it)",
    )
    parser.add_argument(
        "--region",
        type=parse_region,
        metavar="X,Y,W,H",
        help="send only this rectangle of the image, grown to whole 1 KiB blocks; "
        "needs firmware installed by pixer_firmware.py",
    )
    parser.add_argument("--output-bin", type=Path, help="save converted imagebin data")
    parser.add_argument("--dry-run", action="store_true", help="convert only; do not contact Pixer")
    parser.add_argument(
        "--min-battery",
        type=battery_threshold,
        metavar="PERCENT",
        help="skip the upload when the frame's battery is below PERCENT",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--probe", action="store_true", help="only test the TCP upload port")
    mode.add_argument("--status", action="store_true", help="read battery level and firmware versions")
    mode.add_argument(
        "--discover",
        nargs="?",
        const="",
        metavar="NETWORK",
        help="find frames on NETWORK (default: this computer's /24)",
    )
    mode.add_argument("--setup-wifi", metavar="SSID", help="join a WPA2 network from the frame's hotspot")
    mode.add_argument(
        "--sleep",
        type=int,
        metavar="MINUTES",
        help="turn the frame off for MINUTES; it wakes and rejoins Wi-Fi by itself (patched firmware PXV)",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    host_given = args.host is not None
    if not host_given:
        args.host = DEFAULT_HOST
    try:
        if args.min_battery is not None and (
            args.dry_run
            or args.probe
            or args.status
            or args.discover is not None
            or args.setup_wifi is not None
            or args.sleep is not None
        ):
            raise PixerError("--min-battery only applies to uploads")
        if args.setup_wifi is not None:
            if args.image is not None or args.dry_run or args.output_bin is not None:
                raise PixerError("--setup-wifi cannot be combined with image conversion")
            if (args.host, args.port) != (DEFAULT_HOST, DEFAULT_PORT):
                raise PixerError("--setup-wifi requires the frame's default hotspot address")
            wifi_field(args.setup_wifi, "Wi-Fi name")  # before asking for the password
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", getpass.GetPassWarning)
                    password = getpass.getpass(f"WPA2 password for {args.setup_wifi!r}: ")
            except (EOFError, getpass.GetPassWarning) as exc:
                raise PixerError("enter the Wi-Fi password in an interactive terminal") from exc
            device_id = setup_wifi(args.setup_wifi, password)
            print(f"Pixer acknowledged the Wi-Fi settings (ID {device_id!r}).")
            print("Join that network and run --discover to find the frame's IP address.")
            return 0
        if args.probe:
            probe_device(args.host, args.port)
            print(f"Pixer upload service is reachable at {args.host}:{args.port}")
            return 0
        if args.status or args.discover is not None or args.sleep is not None:
            if args.image is not None or args.dry_run or args.output_bin is not None:
                flag = "--status" if args.status else "--sleep" if args.sleep is not None else "--discover"
                raise PixerError(f"{flag} cannot be combined with image conversion")
        if args.discover is not None:
            if host_given:
                raise PixerError("--discover finds the host itself; use --discover NETWORK instead of --host")
            try:
                network = (
                    ipaddress.IPv4Network(args.discover, strict=False)
                    if args.discover
                    else local_network()
                )
            except ValueError as exc:
                raise PixerError(f"not an IPv4 network: {args.discover!r}") from exc
            print(f"Scanning {network} for Pixer frames on port {args.port}...", flush=True)
            found = discover(network, args.port)
            if not found:
                raise PixerError(
                    f"no Pixer frame answered on {network}. Wake the frame with one "
                    f"short press and try again.\n  {STA_CLOSED_HINT}"
                )
            for host in found:
                print(f"Found Pixer at {host}")
            return 0
        if args.status:
            status = read_status(args.host, args.port)
            print(f"Pixer at {args.host}:{args.port}")
            for label, value in status.items():
                print(f"  {label}: {value}")
            return 0
        if args.sleep is not None:
            with frame_lock(args.host, args.port, LOCK_WAIT):
                sleep_frame(args.host, args.port, args.sleep)
            print(f"Pixer sleeps for {args.sleep} minutes, then starts and rejoins its network.")
            return 0
        if args.image is None:
            raise PixerError(
                "an image path is required unless --probe, --status, --discover, --setup-wifi, or --sleep is used"
            )
        if not args.image.is_file():
            raise PixerError(f"image does not exist: {args.image}")
        with nullcontext() if args.dry_run else frame_lock(args.host, args.port, LOCK_WAIT):
            if args.min_battery is not None:
                battery = read_battery(args.host, args.port)
                if battery < args.min_battery:
                    raise PixerError(
                        f"the frame's battery is {battery}%, below --min-battery "
                        f"{args.min_battery}%; upload skipped. Charge the frame."
                    )
                print(f"Battery {battery}%", flush=True)
            elif not args.dry_run:
                probe_device(args.host, args.port)

            payload, width, height = build_payload(
                args.image, args.orientation, args.fit, args.dither
            )
            print(f"Prepared {width}x{height}, {len(payload)} bytes", flush=True)
            region = None
            if args.region:
                region = panel_region(args.region, width, height)
                payload = region_bytes(payload, region)
                check_region(region, len(payload))
                print(
                    f"Region {region.width}x{region.height} at {region.x},{region.y} "
                    f"of the panel, {len(payload)} bytes",
                    flush=True,
                )
            if args.output_bin:
                args.output_bin.write_bytes(payload)
                print(f"Saved {'region' if region else 'imagebin'} data: {args.output_bin}", flush=True)
            if args.dry_run:
                return 0

            acknowledgement = upload_payload(
                payload, args.host, args.port, waveform=args.waveform, region=region
            )
            if region is None:  # with a region, the rest of the panel is not known here
                notes = {"mark": acknowledgement.hex()}
                remember_shown(payload, width, height, frame_id(args.host, args.port), notes)
        print(
            "Pixer acknowledged the upload: "
            + acknowledgement.decode("ascii", errors="backslashreplace")
        )
        if region is not None and acknowledgement[4:5] == RESTARTED_ACK[4:5]:
            print(
                "The frame restarted since its last whole picture, so only this "
                "rectangle is on the panel. Upload the whole picture to restore the rest."
            )
        return 0
    except (PixerError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        if args.setup_wifi is not None:
            operation = "Wi-Fi setup"
        elif args.discover is not None:
            operation = "scan"
        else:
            operation = "upload"
        print(f"\ninterrupted before the {operation} finished", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
