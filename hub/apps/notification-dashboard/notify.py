#!/usr/bin/env python3
"""Queue a notification for the notification-dashboard app, which shows it at its next refresh.

    python3 notify.py "Build passed" "#42 on main passed all checks"
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

NOTES = Path.home() / ".cache" / "pixer" / "notes.jsonl"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("title")
    parser.add_argument("body", nargs="?", default="")
    parser.add_argument("--notes", type=Path, default=NOTES, help=f"queue file (default: {NOTES})")
    args = parser.parse_args()
    args.notes.parent.mkdir(parents=True, exist_ok=True)
    note = {"time": datetime.now().isoformat(timespec="seconds"), "title": args.title, "body": args.body}
    with args.notes.open("a", encoding="utf-8") as queue:
        queue.write(json.dumps(note, ensure_ascii=False) + "\n")
    print(f"Queued: {args.title}")


if __name__ == "__main__":
    main()
