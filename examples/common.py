"""What the demos share: the command line, previews and sending. Drawing helpers are in pixer.draw."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run from a checkout without installing
from pixer import FIRMWARE, Pixer, PixerError  # noqa: E402

WEEKDAYS = "一二三四五六日"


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


def preview(image: Image.Image, path: Path) -> None:
    image.save(path)
    print(f"Saved {path}")


def send(target: Pixer, image: Image.Image, clean: bool = False) -> bool:
    """Show image on the frame. False when the frame was busy or unreachable."""
    try:
        update = target.show(image, clean=clean)
    except PixerError as exc:
        print(f"not shown: {exc}", file=sys.stderr, flush=True)
        return False
    where = f" at {tuple(update.region)}" if update.region else ""
    print(f"{update.kind}{where}: {update.sent} bytes", flush=True)
    return True

