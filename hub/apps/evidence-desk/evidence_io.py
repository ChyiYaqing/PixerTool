"""The only live inputs are a small review and, if explicitly bound, two PNGs."""

from __future__ import annotations

import hashlib
import io
import json
import os
import stat
from datetime import datetime
from pathlib import Path

from PIL import Image

LIMITS = {"review.json": 16 * 1024, "before.png": 4 << 20, "after.png": 4 << 20}
STATES = ("pass", "fail", "skip", "unknown")


def _read(directory: int, name: str) -> bytes:
    limit = LIMITS[name]  # no user-provided paths
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    fd = os.open(name, flags, dir_fd=directory)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise ValueError(f"{name} must be a single regular file of at most {limit} bytes")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(limit + 1)
        if len(raw) != info.st_size:
            raise ValueError(f"{name} changed while reading")
        return raw
    finally:
        os.close(fd)


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate review field")
    return result


def _fields(obj, required, optional=()):
    if not isinstance(obj, dict) or not required <= obj.keys() or obj.keys() - required - set(optional):
        raise ValueError("unknown or missing review fields; see the Evidence Desk README")


def _text(value, limit):
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value) > limit:
        raise ValueError(f"expected 1 to {limit} printable characters")
    return value.strip()


def parse_review(raw: bytes) -> dict:
    try:
        report = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("review.json must be a UTF-8 JSON object") from None
    _fields(report, {"claim", "recorded_at", "before", "after", "checks", "unverified"}, {"demo", "images", "crop"})
    if not isinstance(report.get("demo", False), bool):
        raise ValueError("demo must be a boolean")
    stamp = _text(report["recorded_at"], 20)
    if len(stamp) != 20 or not stamp.isascii():
        raise ValueError("recorded_at must be YYYY-MM-DDTHH:MM:SSZ")
    try:
        datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise ValueError("recorded_at must be YYYY-MM-DDTHH:MM:SSZ") from None
    report["claim"] = _text(report["claim"], 52)
    for side in ("before", "after"):
        report[side] = _text(report[side], 16)
    checks = report["checks"]
    if not isinstance(checks, list) or not 1 <= len(checks) <= 4:
        raise ValueError("expected 1 to 4 checks")
    names = set()
    for check in checks:
        _fields(check, {"name", "before", "after"}, {"observed"})
        check["name"] = _text(check["name"], 28)
        if check["name"] in names:
            raise ValueError("duplicate check name")
        names.add(check["name"])
        if check["before"] not in STATES or check["after"] not in STATES:
            raise ValueError("expected pass, fail, skip or unknown")
        if "observed" in check:
            values = check["observed"]
            if "images" in report or not isinstance(values, list) or len(values) != 2:
                raise ValueError("observed is a pair of test-only readings")
            check["observed"] = [_text(value, 28) for value in values]
    pending = report["unverified"]
    if not isinstance(pending, list) or len(pending) > 3:
        raise ValueError("expected 0 to 3 unverified items")
    report["unverified"] = [_text(item, 36) for item in pending]
    if "images" in report:
        _fields(report["images"], {"before", "after"})
    if "crop" in report:
        box = report["crop"]
        if ("images" not in report or not isinstance(box, list) or len(box) != 4
                or any(type(v) is not int or v < 0 for v in box) or not box[2] or not box[3]):
            raise ValueError("crop requires images and [x, y, width, height]")
    return report


def _image(raw: bytes, digest: str) -> Image.Image:
    if digest != hashlib.sha256(raw).hexdigest():
        raise ValueError("PNG does not match review.json; update the pair and hashes together")
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as src:
        if (max(src.size) > 4096 or src.width * src.height > 8_000_000
                or src.is_animated or src.mode not in ("L", "LA", "P", "RGB", "RGBA")):
            raise ValueError("expected a single PNG of at most 4096 per side and 8 MP")
        src.verify()
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as src:
        rgba = src.convert("RGBA")
        white = Image.new("L", src.size, 255)
        white.paste(rgba.convert("L"), mask=rgba.getchannel("A"))
        return white


def read_bundle(root: Path):
    """Trust the Hub-provided directory; use a pinned descriptor for its three leaves."""
    if not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
        raise OSError("live Evidence Desk requires a POSIX host with no-follow file access")
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        report = parse_review(_read(directory, "review.json"))
        if "images" not in report:
            return report, None
        pair = tuple(_image(_read(directory, side + ".png"), report["images"][side])
                     for side in ("before", "after"))
        if pair[0].size != pair[1].size:
            raise ValueError("the two PNGs must share a pixel grid")
        if "crop" in report:
            x, y, w, h = report["crop"]
            if x + w > pair[0].width or y + h > pair[0].height:
                raise ValueError("crop outside screenshot bounds")
            pair = tuple(src.crop((x, y, x + w, y + h)) for src in pair)
        return report, pair
    finally:
        os.close(directory)
