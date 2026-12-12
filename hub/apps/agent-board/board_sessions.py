"""How a Claude Code transcript becomes steps and a state: the parsing half of the Claude Code Sessions app."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, Optional

TAIL = 2 << 20  # bytes read from the end of a transcript seen for the first time
ASKS = {"AskUserQuestion", "ExitPlanMode"}  # tools that wait for your answer
_FRAC_RE = re.compile(r"\.(\d+)")


class Step(NamedTuple):
    at: datetime  # local time
    kind: str  # "prompt", "tool" or "text"
    text: str
    failed: bool = False  # a tool whose result was an error


@dataclass
class Session:
    path: Path
    updated: datetime
    offset: int  # bytes of the transcript read
    project: str = ""
    title: str = ""
    state: str = "waiting"  # "thinking", "running" or "waiting"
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
