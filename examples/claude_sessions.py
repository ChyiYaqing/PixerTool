#!/usr/bin/env python3
"""What the Claude Code sessions on this computer are doing. On partial firmware each new step sends only a short rectangle.

    python3 examples/claude_sessions.py --host 10.1.7.102 --firmware partial

Sessions whose transcript changed in the last ten minutes are listed, and one
of them is followed: a line per prompt, tool call and reply, appended to a page.
A new line changes only the bottom of the page; a full page turns with one flash.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple, Optional

PROJECTS = Path.home() / ".claude" / "projects"
ACTIVE = timedelta(minutes=10)  # a transcript changed this recently is a session in progress
TAIL = 2 << 20  # bytes read from the end of a transcript seen for the first time
LABELS = {"thinking": "思考中", "running": "运行 {tool}", "waiting": "等你回复"}
ASKS = {"AskUserQuestion", "ExitPlanMode"}  # tools that wait for your answer
MARKS = {"prompt": "＞", "tool": "→", "text": "·"}  # glyphs both Hiragino Sans GB and Noto Sans CJK have
_FRAC_RE = re.compile(r"\.(\d+)")

# Layout: the header, the other sessions, then the followed session's page with a row left for its state.
MARGIN, LIST_TOP, LIST_ROW, OTHERS = 72, 152, 60, 4
HEADING_TOP, FEED_TOP, LINE = 410, 508, 58
ROWS = (1404 - 30 - FEED_TOP) // LINE - 1  # steps on a page


class Step(NamedTuple):
    at: datetime  # local time
    kind: str  # a key of MARKS
    text: str
    failed: bool = False  # a tool whose result was an error


@dataclass
class Session:
    path: Path
    updated: datetime
    offset: int  # bytes of the transcript read
    project: str = ""
    title: str = ""
    state: str = "waiting"  # a key of LABELS
    tool: str = ""  # the tool running
    steps: list[Step] = field(default_factory=list)
    pending: dict[str, int] = field(default_factory=dict)  # tool_use id -> its step, until the result comes


def _line(text: str) -> str:
    return " ".join(text.split())[:160]


def _field(name: str):
    return lambda given, cwd: str(given.get(name, ""))


def _file(name: str):
    def summary(given: dict, cwd: str) -> str:
        path = str(given.get(name, ""))
        inside = cwd and path.startswith(cwd.rstrip("/") + "/")
        return os.path.relpath(path, cwd) if inside else os.path.basename(path)

    return summary


def _first_short(given: dict, cwd: str) -> str:
    return next((value for value in given.values() if isinstance(value, str) and len(value) <= 120), "")


def _ask_question(given: dict, _cwd: str) -> str:
    questions = given.get("questions")
    if isinstance(questions, list):
        for item in questions:
            if isinstance(item, dict) and isinstance(item.get("question"), str):
                return item["question"]
    return ""


SUMMARIES = {  # tool name -> what its input says about the call
    "Bash": lambda given, cwd: given.get("description") or str(given.get("command", "")).strip().split("\n")[0],
    "Read": _file("file_path"),
    "Edit": _file("file_path"),
    "Write": _file("file_path"),
    "NotebookEdit": _file("notebook_path"),
    "Grep": _field("pattern"),
    "Glob": _field("pattern"),
    "Agent": _field("description"),
    "WebFetch": _field("url"),
    "WebSearch": _field("query"),
    "Skill": _field("skill"),
    "AskUserQuestion": _ask_question,
}


def parse_iso(stamp: str) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp into naive local time, tolerating Z and arbitrary fractional digits on 3.9+."""
    if not isinstance(stamp, str) or not stamp.strip():
        return None
    try:
        norm = _FRAC_RE.sub(lambda m: "." + (m.group(1) + "000000")[:6], stamp.strip())
        if norm.endswith("Z"):
            norm = norm[:-1] + "+00:00"
        return datetime.fromisoformat(norm).astimezone().replace(tzinfo=None)
    except ValueError:
        return None


def _local(stamp: str) -> datetime:
    parsed = parse_iso(stamp)
    if parsed is None:
        raise ValueError(f"invalid timestamp: {stamp!r}")
    return parsed


def _prompt(text: str) -> str:
    """What a person typed: the text, "/name args" for a slash command, or "" for a wrapper Claude Code added."""
    if not text.startswith("<"):
        return _line(text)
    name = re.search(r"<command-name>/?(.*?)</command-name>", text, re.S)
    args = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
    return _line(f"/{name.group(1)} {args.group(1) if args else ''}") if name else ""


def _pending_ask_tool(session: Session) -> str:
    for idx in reversed(list(session.pending.values())):
        if 0 <= idx < len(session.steps):
            tool_name = session.steps[idx].text.split("  ", 1)[0]
            if tool_name in ASKS:
                return tool_name
    return ""


def _user(session: Session, entry: dict) -> None:
    content = entry["message"]["content"]
    blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
    dict_blocks = [block for block in blocks if isinstance(block, dict)]
    results = [block for block in dict_blocks if block.get("type") == "tool_result"]
    for block in results:
        step = session.pending.pop(block["tool_use_id"], None)
        if step is not None and block.get("is_error"):
            session.steps[step] = session.steps[step]._replace(failed=True)
    text = " ".join(
        block["text"] for block in dict_blocks if block.get("type") == "text" and isinstance(block.get("text"), str)
    )
    at = _local(entry["timestamp"])
    if text.startswith("[Request interrupted by user"):  # no turn_duration follows
        session.pending.clear()
        session.state = "waiting"
    elif results:
        ask = _pending_ask_tool(session)
        if ask:
            session.state, session.tool = "waiting", ask
        else:
            session.state = "running" if session.pending else "thinking"
    elif (entry.get("origin") or {}).get("kind") == "human" and not entry.get("isMeta"):
        session.pending.clear()
        session.state = "thinking"
        prompt = _prompt(text)
        if prompt:
            session.steps.append(Step(at, "prompt", prompt))
    else:
        return
    session.updated = at


def _assistant(session: Session, entry: dict) -> None:
    at = _local(entry["timestamp"])
    content = entry["message"]["content"]
    blocks = content if isinstance(content, list) else []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_use":
            name, short = block["name"], block["name"].split("__")[-1]  # mcp__server__tool -> tool
            given = block.get("input") if isinstance(block.get("input"), dict) else {}
            summary = _line(str(SUMMARIES.get(name, _first_short)(given, entry.get("cwd", ""))))
            session.pending[block["id"]] = len(session.steps)
            session.steps.append(Step(at, "tool", f"{short}  {summary}".rstrip()))
            if name in ASKS:
                session.state, session.tool = "waiting", short
            elif not _pending_ask_tool(session):
                session.state, session.tool = "running", short
        elif block.get("type") == "text" and isinstance(block.get("text"), str) and block["text"].strip():
            session.steps.append(Step(at, "text", _line(block["text"])))
    session.updated = at


def _system(session: Session, entry: dict) -> None:
    if entry.get("subtype") == "turn_duration":  # the turn ended
        session.pending.clear()
        session.state, session.updated = "waiting", _local(entry["timestamp"])


def _title(session: Session, entry: dict) -> None:
    session.title = entry["aiTitle"]


HANDLERS = {"user": _user, "assistant": _assistant, "system": _system, "ai-title": _title}


def apply(session: Session, entry: dict) -> None:
    """Advance session by one transcript entry. Entries the display does not use change nothing."""
    handle = HANDLERS.get(entry.get("type"))
    if handle is None or entry.get("isSidechain"):
        return
    if entry.get("cwd"):
        session.project = Path(entry["cwd"]).name
    handle(session, entry)


def _first_line(path: Path, size: int) -> int:
    """Where to start reading a transcript seen for the first time: the first whole line of its last TAIL bytes."""
    if size <= TAIL:
        return 0
    with path.open("rb") as transcript:
        transcript.seek(size - TAIL - 1)  # from the byte before, so a line starting at the cut is kept
        transcript.readline()
        return transcript.tell()


def read(session: Session) -> None:
    """Apply the whole lines the transcript gained since the last read."""
    with session.path.open("rb") as transcript:
        transcript.seek(session.offset)
        data = transcript.read()
    end = data.rfind(b"\n") + 1  # a line still being written waits for the next read
    session.offset += end
    for line in data[:end].split(b"\n"):
        try:
            apply(session, json.loads(line))
        except (ValueError, KeyError, TypeError, AttributeError):  # not JSON, or a shape this display does not know
            continue


def poll(projects: Path, known: dict[Path, Session], now: datetime) -> list[Session]:
    """The sessions whose transcript changed lately, each brought up to date. known keeps them between polls."""
    active = []
    seen_paths: set[Path] = set()
    for path in projects.glob("*/*.jsonl"):  # subagents' transcripts sit a folder deeper
        try:
            stat = path.stat()
            changed = datetime.fromtimestamp(stat.st_mtime)
            if now - changed > ACTIVE:
                continue
            seen_paths.add(path)
            if path not in known or stat.st_size < known[path].offset:  # new, or rewritten shorter
                known[path] = Session(path, changed, _first_line(path, stat.st_size))
            read(known[path])
        except OSError:  # removed since the listing
            continue
        active.append(known[path])
    for stale in list(known):
        if stale not in seen_paths:
            del known[stale]
    return active


def label(session: Session) -> str:
    return LABELS[session.state].format(tool=session.tool)


def pick_focus(sessions: list[Session], focus: Optional[Path]) -> Optional[Path]:
    """The session to follow: the followed one while it works, else the latest one working, else the latest."""
    if any(session.path == focus and session.state != "waiting" for session in sessions):
        return focus
    working = [session for session in sessions if session.state != "waiting"]
    latest = max(working or sessions, key=lambda session: session.updated, default=None)
    return latest.path if latest else None


def page(count: int, start: Optional[int]) -> int:
    """The first step on the page. A session newly followed starts half a page back; a full page turns to the newest step."""
    if start is None:
        return max(0, count - ROWS // 2)
    while count - start > ROWS:
        start += ROWS
    return start


class Top(NamedTuple):
    clock: str
    count: int  # active sessions
    others: tuple  # (label, project, title, HH:MM) for each session not followed


class Feed(NamedTuple):
    heading: str
    start: int  # the page's first step
    lines: tuple  # (HH:MM, kind, text, failed) for each step on the page
    status: str


def view(sessions: list[Session], focus: Optional[Path], page_start: Optional[int], now: datetime) -> tuple[Top, Feed]:
    """Everything the panel shows, so the loop can tell when it changed."""
    followed = next((session for session in sessions if session.path == focus), None)
    others = sorted((s for s in sessions if s is not followed), key=lambda s: s.updated, reverse=True)[:OTHERS]
    others.sort(key=lambda s: (s.project, str(s.path)))  # rows keep their place while sessions take turns
    top = Top(f"{now:%H:%M}", len(sessions), tuple((label(s), s.project, s.title, f"{s.updated:%H:%M}") for s in others))
    if followed is None:
        return top, Feed("", 0, (), "")
    start = page(len(followed.steps), page_start)
    lines = tuple((f"{step.at:%H:%M}", step.kind, step.text, step.failed) for step in followed.steps[start:])
    heading = " · ".join(part for part in (followed.project, followed.title) if part)
    return top, Feed(heading, start, lines, label(followed))


def next_view(shown: Optional[tuple[Top, Feed]], current: tuple[Top, Feed]) -> tuple[Top, Feed]:
    """What to send next. Pixer.show sends one rectangle around every change, so a list row and a line at the
    bottom of the page would travel as one tall rectangle and flash. While a page grows, the two go one at a
    time: the page first, the list when the minute turns or the page is still."""
    if shown is None or shown[1][:2] != current[1][:2] or shown[0] == current[0] or shown[1] == current[1]:
        return current
    return (current[0], shown[1]) if current[0].clock != shown[0].clock else (shown[0], current[1])


def render(args, view: tuple[Top, Feed]):
    import common  # noqa: F401  (here, so reading transcripts needs no Pillow; it finds the checkout's pixer)
    from pixer.draw import SIZE, canvas, clip, font

    top, feed = view
    image, draw = canvas()
    width, height = SIZE
    big, small = font(56, args.font), font(40, args.font)
    draw.text((MARGIN, 40), "Claude Code", font=big, fill=0)
    draw.text((width - MARGIN, 40), f"{top.count} 个会话   {top.clock}", font=big, fill=0, anchor="ra")
    draw.line((MARGIN, 128, width - MARGIN, 128), fill=0, width=3)
    if not top.count:
        draw.text((width // 2, height // 2), "没有进行中的 Claude 会话", font=font(72, args.font), fill=96, anchor="mm")
        return image
    if not top.others:
        draw.text((MARGIN, LIST_TOP), "没有其他会话", font=small, fill=128)
    for row, (state, project, title, at) in enumerate(top.others):
        y = LIST_TOP + row * LIST_ROW
        draw.text((MARGIN, y), clip(state, small, 280), font=small, fill=0)
        draw.text((MARGIN + 300, y), clip(project, small, 340), font=small, fill=0)
        draw.text((MARGIN + 660, y), clip(title, small, width - 2 * MARGIN - 800), font=small, fill=64)
        draw.text((width - MARGIN, y), at, font=small, fill=96, anchor="ra")
    draw.rectangle((0, HEADING_TOP, width, HEADING_TOP + 72), fill=0)
    heading = font(44, args.font)
    draw.text((MARGIN, HEADING_TOP + 36), clip(feed.heading, heading, width - 2 * MARGIN), font=heading, fill=255, anchor="lm")
    for row, (at, kind, text, failed) in enumerate(feed.lines):
        y = FEED_TOP + row * LINE
        draw.text((MARGIN, y), "×" if failed else MARKS[kind], font=small, fill=0)
        draw.text((MARGIN + 50, y), clip(text, small, width - 2 * MARGIN - 200), font=small, fill=64 if kind == "text" else 0)
        draw.text((width - MARGIN, y), at, font=small, fill=96, anchor="ra")
    draw.text((MARGIN, FEED_TOP + len(feed.lines) * LINE), f"● {feed.status}", font=small, fill=0)
    return image


def main() -> None:
    from common import frame, parser, preview, send

    cli = parser(__doc__.splitlines()[0])
    cli.add_argument("--projects", type=Path, default=PROJECTS, help=f"Claude Code's transcripts (default: {PROJECTS})")
    args = cli.parse_args()
    target = frame(args)
    known: dict[Path, Session] = {}
    focus, start, shown = None, None, None
    while True:
        now = datetime.now()
        sessions = poll(args.projects, known, now)
        followed = pick_focus(sessions, focus)
        if followed != focus:
            focus, start = followed, None
        current = view(sessions, focus, start, now)
        start = current[1].start
        if target is None:
            return preview(render(args, current), args.preview)
        update = next_view(shown, current)
        # A new page or a new session replaces the whole feed: redraw it clean, whatever the plan would guess.
        turned = shown is not None and shown[1][:2] != update[1][:2]
        if update != shown and send(target, render(args, update), clean=turned):
            shown = update
        time.sleep(2)


if __name__ == "__main__":
    main()
