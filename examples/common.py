"""What the demos share: the command line, fonts and text wrapping. Needs Pillow."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run from a checkout without installing
from pixer import FIRMWARE, Pixer, PixerError  # noqa: E402

SIZE = (1872, 1404)
WEEKDAYS = "一二三四五六日"
FONTS = (  # fonts with Chinese, on Raspberry Pi OS and on macOS
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
)


def parser(description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--host", help="frame address, such as 10.1.7.102")
    parser.add_argument("--firmware", choices=FIRMWARE, help="what the frame runs (see pixer_firmware.py)")
    parser.add_argument("--font", help="a TrueType font file; by default the first Chinese font found")
    parser.add_argument("--preview", type=Path, help="save the first picture here instead of sending it")
    return parser


def frame(args: argparse.Namespace) -> Pixer | None:
    """The frame to send to, or None with --preview."""
    if args.preview:
        return None
    if not (args.host and args.firmware):
        sys.exit("--host and --firmware are required unless --preview is given")
    return Pixer(args.host, firmware=args.firmware)


def send(target: Pixer | None, image: Image.Image, args: argparse.Namespace) -> bool:
    """Show image, or save it with --preview. False when the demo should stop."""
    if target is None:
        image.save(args.preview)
        print(f"Saved {args.preview}")
        return False
    try:
        update = target.show(image)
    except PixerError as exc:  # a busy or unreachable frame: try again next time
        print(f"not shown: {exc}", file=sys.stderr, flush=True)
        return True
    where = f" at {tuple(update.region)}" if update.region else ""
    print(f"{update.kind}{where}: {update.sent} bytes", flush=True)
    return True


def font(args: argparse.Namespace, size: int) -> ImageFont.FreeTypeFont:
    for path in (args.font, *FONTS):
        if path and Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("L", SIZE, 255)
    return image, ImageDraw.Draw(image)


def wrap(draw: ImageDraw.ImageDraw, text: str, face: ImageFont.FreeTypeFont, width: int) -> list[str]:
    """Break text into lines no wider than width, keeping English words whole."""
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        line = ""
        for char in paragraph:
            if draw.textlength(line + char, font=face) <= width:
                line += char
                continue
            word = re.search(r"[A-Za-z0-9'-]+$", line) if re.match(r"[A-Za-z0-9'-]", char) else None
            if word and word.start() > 0:  # move the unfinished English word down
                lines.append(line[: word.start()].rstrip())
                line = word.group() + char
            else:
                lines.append(line)
                line = char.lstrip()
        lines.append(line)
    return lines
