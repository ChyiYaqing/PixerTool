"""One local checkpoint for the frame and for the person or agent taking over."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from datetime import datetime
from pathlib import Path

FILENAME = "checkpoint.json"
LIMIT = 8192
FIELDS = {"project": 48, "ref": 88, "next": 80, "verified": 128, "blocker": 128}
# Accept only an explicit public GitHub commit (plus the reserved example domain).
# No query, fragment, credentials, arbitrary payload, redirect link or automatic URL.
COMMIT = re.compile(
    r"https://(?:github\.com|example\.com)/[A-Za-z0-9][-A-Za-z0-9]*/"
    r"[A-Za-z0-9_][-A-Za-z0-9_.]*/commit/[0-9a-fA-F]{40}"
)


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate fields")
    return result


def parse(raw: bytes, *, stored=False) -> dict:
    if len(raw) > LIMIT:
        raise ValueError(f"checkpoint exceeds {LIMIT} bytes")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (UnicodeError, ValueError, RecursionError):
        raise ValueError("expected a single UTF-8 JSON object with unique fields") from None
    allowed = set(FIELDS) | {"evidence", "public_commit"}
    if stored:
        allowed.add("saved_at")
    if not isinstance(data, dict) or set(data) - allowed:
        raise ValueError("expected a checkpoint object without extra fields")

    def check(name, value, length):
        if not (isinstance(value, str) and value.strip() and value.isprintable() and len(value) <= length):
            raise ValueError(f"{name}: provide one non-blank, printable line of at most {length} characters")

    for key, size in FIELDS.items():
        check(key, data.get(key), size)
    items = data.get("evidence")
    if not isinstance(items, list) or not 1 <= len(items) <= 2:
        raise ValueError("evidence: provide one or two pointers")
    for item in items:
        check("evidence", item, 120)
    if "public_commit" in data:
        link = data["public_commit"]
        check("public_commit", link, 106)
        if not COMMIT.fullmatch(link):
            raise ValueError("public_commit: expected HTTPS github.com/owner/repo/commit/<full SHA>")
    if stored:
        check("saved_at", data.get("saved_at"), 32)
        stamp = datetime.fromisoformat(data["saved_at"])
        if stamp.tzinfo is None or stamp.isoformat(timespec="seconds") != data["saved_at"]:
            raise ValueError("saved_at: expected a timestamp with an explicit offset")
    return data


def encode(data: dict) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def short_id(data: dict) -> str:
    return hashlib.sha256(encode(data)).hexdigest()[:10]


def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # A concurrent render sees either the complete old record or the complete new one.
    fd, filename = tempfile.mkstemp(dir=path.parent)
    temp = Path(filename)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(encode(data))
            out.flush()
            os.fsync(out.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def read(path: Path) -> dict:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("expected a regular checkpoint file")
    with path.open("rb") as f:
        return parse(f.read(LIMIT + 1), stored=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("save", help="replace the current checkpoint with JSON read from stdin")
    resume = subs.add_parser("resume", help="print the saved checkpoint as JSON; never run its contents")
    resume.add_argument("id", nargs="?", help="refuse if the on-screen ID is no longer current")
    args = parser.parse_args()
    # Same default as pixer.hub.HubPaths.from_env, even when running this file directly.
    home = os.environ.get("PIXER_HUB_HOME", "").strip()
    root = Path(home) if home else Path.home() / ".local" / "share" / "pixer" / "hub"
    path = root / "data" / "work-savepoint" / FILENAME
    try:
        if args.action == "save":
            data = parse(sys.stdin.buffer.read(LIMIT + 1))
            data["saved_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            save(path, data)
            print(short_id(data))
        else:
            data = read(path)
            if args.id is not None and short_id(data) != args.id.lower():
                raise ValueError("checkpoint changed; refresh the frame before resuming")
            sys.stdout.buffer.write(encode(data))
    except FileNotFoundError:
        parser.error("no checkpoint found; save one first")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


def commit_qr(url: str) -> list[list[int]]:
    """QR Model 2, fixed version 5-L in byte mode, single RS block, mask 0."""
    if not COMMIT.fullmatch(url) or len(url) > 106:
        raise ValueError("not a supported public commit")
    # Mode, byte count, ASCII payload and four zero terminator bits.
    payload = bytes.fromhex(f"4{len(url):02x}{url.encode('ascii').hex()}0")
    words = bytearray((payload + b"\xec\x11" * 54)[:108])

    def multiply(a, b):
        result = 0
        while b:
            if b & 1:
                result ^= a
            a = (a << 1) ^ (0x11D if a >= 128 else 0)
            b >>= 1
        return result

    # The generator has roots alpha^0 to alpha^25 in GF(256).
    generator = [1]
    root = 1
    for _ in range(26):
        generator = [a ^ multiply(b, root) for a, b in zip(generator + [0], [0] + generator)]
        root = multiply(root, 2)
    remainder = [0] * 26
    for word in words:
        factor = word ^ remainder[0]
        remainder = [a ^ multiply(factor, b) for a, b in zip(remainder[1:] + [0], generator[1:])]
    words.extend(remainder)

    # -1 is unallocated. All positions below are in modules, before the quiet zone.
    size = 37
    grid = [[-1] * size for _ in range(size)]
    for i in range(size):
        grid[i][6] = grid[6][i] = 1 - i % 2
    for cx, cy in ((3, 3), (33, 3), (3, 33), (30, 30)):
        radius = 2 if cx == 30 else 4
        for y in range(max(0, cy - radius), min(size, cy + radius + 1)):
            for x in range(max(0, cx - radius), min(size, cx + radius + 1)):
                ring = max(abs(x - cx), abs(y - cy))
                grid[y][x] = int(ring != 1 if radius == 2 else ring not in (2, 4))
    # Precomputed, BCH-protected level L, mask 0 format string, twice.
    near = [(8, y) for y in (0, 1, 2, 3, 4, 5, 7, 8)] + [(x, 8) for x in (7, 5, 4, 3, 2, 1, 0)]
    far = [(x, 8) for x in range(36, 28, -1)] + [(8, y) for y in range(30, 37)]
    for locations in (near, far):
        for i, (x, y) in enumerate(locations):
            grid[y][x] = (0x77C4 >> i) & 1
    grid[29][8] = 1

    # Two-column zigzag, skipping the timing column. Seven remainder bits.
    bits = iter("".join(f"{b:08b}" for b in words) + "0000000")
    for pair, right in enumerate(range(36, 0, -2)):
        right -= int(right <= 6)
        for y in (range(size) if pair % 2 else reversed(range(size))):
            for x in (right, right - 1):
                if grid[y][x] < 0:
                    grid[y][x] = int(next(bits)) ^ int((x + y) % 2 == 0)
    return grid


def render(ctx):
    from PIL import ImageFont
    from pixer.draw import FONTS, canvas, clip, font, wrap

    image, draw = canvas()
    cjk = any(Path(candidate).is_file() for candidate in FONTS)

    def face(size, style="regular"):
        if cjk:
            name = {"regular": "SansCJK-Regular", "bold": "SansCJK-Bold",
                    "title": "SerifCJK-Bold", "mono": "SansCJK-Regular"}[style]
            path = Path(f"/usr/share/fonts/opentype/noto/Noto{name}.ttc")
            if path.is_file():
                try:  # Simplified Chinese; mono Latin is the second family in Noto Sans CJK.
                    return ImageFont.truetype(str(path), size, index=7 if style == "mono" else 2)
                except OSError:
                    pass
            return font(size)
        name = {"regular": "DejaVuSans", "bold": "DejaVuSans-Bold",
                "title": "DejaVuSerif-Bold", "mono": "DejaVuSansMono"}[style]
        try:
            return ImageFont.truetype(name + ".ttf", size)
        except OSError:
            return font(size)

    def text(x, y, value, size, style="regular", color=0, *, right=False, width=None):
        f = face(size, style)
        if width is not None:
            value = clip(value, f, width)
        draw.text((x, y), value, anchor="rm" if right else "lm", font=f, fill=color)

    def paragraph(x, y, value, width, sizes, style="regular"):
        # Reduce type before wrapping or cutting a line. The export never truncates.
        for size in sizes:
            f = face(size, style)
            lines = wrap(value, f, width, max_lines=2)
            if len(lines) == 1 or (size != sizes[0] and not lines[-1].endswith("…")):
                break
        for row, line in enumerate(lines):
            baseline = y + (row - (len(lines) - 1) / 2) * (size * 1.32)
            draw.text((x, baseline), line, anchor="lm", font=f, fill=0)

    def rule(y, width=2, color=0):
        draw.line((96, y, 1776, y), fill=color, width=width)

    def notice(title, detail):
        text(96, 480, "WORK SAVEPOINT", 42, "mono", 85)
        rule(555, 4)
        text(96, 695, title, 76, "title")
        text(96, 845, detail, 42)
        return image

    if ctx.preview:
        data = parse((ctx.assets_dir / "demo.json").read_bytes())
        if not cjk:
            data.update(project="Pine Notes", next="Reuse the draft ID on retry.",
                        verified="All 12 offline tests pass. Draft text survives a disconnect.",
                        blocker="If the receipt is lost, a retry creates a duplicate draft.")
        data["saved_at"] = ctx.now.isoformat(timespec="seconds")
    else:
        try:
            data = read(ctx.data_dir / FILENAME)
        except FileNotFoundError:
            return notice("No checkpoint yet", "Save one first:  python app.py save < handoff.json")
        except (ValueError, OSError):
            return notice("Cannot read checkpoint", "Check your file with:  python app.py resume")
    content = encode(data).decode("utf-8")
    if not cjk and re.search(r"[\u3000-\u9fff\uac00-\ud7af\uff00-\uffef]", content):
        return notice("CJK font required", "Install Noto Sans CJK on the render host, then run again.")
    cn = cjk and re.search(r"[\u4e00-\u9fff]", content)
    stamp = datetime.fromisoformat(data["saved_at"])
    offset = stamp.strftime("%z")
    zone = "UTC" if offset == "+0000" else f"UTC{offset[:3]}:{offset[3:]}"
    link = data.get("public_commit")

    # A black page marker with a negative-space pause glyph.
    draw.polygon([(96, 0), (210, 0), (210, 218), (153, 180), (96, 218)], fill=0)
    # Inset stitched edges, visible at native resolution.
    for x in (104, 201):
        for y in range(3, 198, 13):
            draw.line((x, y, x, y + 6), fill=153, width=2)
    for x in (130, 161):
        draw.rectangle((x, 78, x + 14, 139), fill=255)
    text(256, 91, data["project"], 66, "bold", width=880)
    text(258, 186, data["ref"], 38, "mono", 51, width=880)
    text(1776, 102, "存档时间" if cn else "SAVED AT", 32, "bold", 68, right=True)
    text(1776, 186, f"{stamp:%Y-%m-%d  %H:%M}  {zone}", 37, "mono", right=True)
    rule(265, 4)

    # One stop, one action. Keep the main line large even at desk distance.
    draw.polygon([(101, 326), (101, 368), (134, 347)], fill=0)
    text(161, 344, "从这里继续" if cn else "RESUME HERE", 40, "bold")
    edition = "示例存档" if cn else "EXAMPLE"
    caption = edition if ctx.preview else ("工作存档键" if cn else "LOCAL")
    text(1776, 346, caption + "   /   WORK SAVEPOINT", 32, "mono", 68, right=True)
    paragraph(94, 510, data["next"], 1670, (114, 92, 76, 60, 48, 38), "title")
    rule(660)

    # Two notes along the same thread: what is known and what remains blocked.
    draw.line((129, 757, 129, 925), fill=119, width=3)
    draw.ellipse((100, 728, 158, 786), fill=0)
    draw.line([(114, 756), (126, 768), (145, 744)], fill=255, width=6, joint="curve")
    draw.ellipse((100, 896, 158, 954), fill=255, outline=0, width=5)
    draw.line((116, 925, 142, 925), fill=0, width=6)
    text(191, 753, "已验证" if cn else "VERIFIED", 38, "bold", 51)
    text(191, 921, "卡点" if cn else "BLOCKER", 38, "bold", 51)
    for y, field in ((753, "verified"), (921, "blocker")):
        paragraph(427, y, data[field], 1345, (49, 44, 38, 33))
    rule(1013, 4)

    # Two literal pointers. No commands, paths or links are ever followed.
    text(96, 1091, "接手线索" if cn else "REFERENCES", 38, "bold")
    text(536, 1092, "python app.py resume " + short_id(data), 33, "mono", 68)
    for n, item in enumerate(data["evidence"]):
        y = 1190 + n * 92
        text(96, y, f"{n+1:02d}", 32, "mono", 85)
        draw.line((167, y - 17, 167, y + 19), fill=153, width=3)
        text(198, y, item, 40, "mono", width=1250 if link else 1570)
    if link:
        for row, modules in enumerate(commit_qr(link)):
            for col, module in enumerate(modules):
                if module:
                    x, y = 1517 + col * 7, 1050 + row * 7
                    draw.rectangle((x, y, x + 6, y + 6), fill=0)
        label = "example.com" if link.startswith("https://example.com/") else "github.com"
        text(1776, 1354, label + "  /  " + link.split("/")[-1][:7], 26, "mono", 51, right=True)
    return image


if __name__ == "__main__":
    raise SystemExit(main())
