#!/usr/bin/env python3
"""Waiting-first dashboard for Claude Code, Antigravity, and Codex sessions.

    python3 examples/agent_board.py --host 10.1.7.102 --firmware partial

The agent waiting for your reply takes the top half of the screen (who is waiting,
for how long, and what it is asking). Remaining waiting and running sessions sit
compactly below. Routine ticks redraw with partial refresh; layout switches clean.
"""

from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

_EXAMPLES_DIR = str(Path(__file__).resolve().parent)
if _EXAMPLES_DIR not in sys.path:
    sys.path.insert(0, _EXAMPLES_DIR)

import claude_sessions as cs  # noqa: E402

DEFAULT_CLAUDE = Path.home() / ".claude" / "projects"
DEFAULT_ANTIGRAVITY = Path.home() / ".gemini" / "antigravity-cli" / "brain"
DEFAULT_CODEX = Path.home() / ".codex" / "sessions"
DEFAULT_ACTIVE = timedelta(minutes=15)
TAIL = 2 << 20

MAX_ROWS_WITH_HERO = 7
MAX_ROWS_NO_HERO = 12
MARGIN = 72

AGENT_CLAUDE = "Claude Code"
AGENT_ANTIGRAVITY = "Antigravity"
AGENT_CODEX = "Codex"
AGENT_SHORT = {
    AGENT_CLAUDE: "Claude",
    AGENT_ANTIGRAVITY: "Antigravity",
    AGENT_CODEX: "Codex",
}

_FRAC_RE = re.compile(r"\.(\d+)")
_USER_REQUEST_RE = re.compile(r"<USER_REQUEST>(.*?)</USER_REQUEST>", re.S)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_HEADING_RE = re.compile(r"(?:^|\s)#{1,6}\s+")
_MD_BOLD_RE = re.compile(r"(\*\*|__)(.+?)\1")
_GENERIC_DIRS = frozenset({"src", "tests", "test", "examples", "docs", "lib", "pkg", "cmd", "app", "scripts"})
_CONTAINER_DIRS = frozenset({"", "/", "Users", "home", "work", "github", "projects", "repos", "workspace", "tmp", "var"})
_CODEX_SKIP_PREFIXES = ("# AGENTS.md", "<user_action>", "<environment_context>")


@dataclass(frozen=True)
class AgentSession:
    agent: str
    key: str
    project: str
    title: str
    state: str
    needs_input: bool
    tool: str
    message: str
    updated: datetime


@dataclass(frozen=True)
class Hero:
    key: str
    agent: str
    project: str
    title: str
    wait: str
    message: str
    needs_input: bool
    extra_waiting: int


@dataclass(frozen=True)
class Row:
    key: str
    status: str
    waiting: bool
    agent: str
    project: str
    summary: str
    right: str


@dataclass(frozen=True)
class Board:
    clock: str
    waiting_count: int
    working_count: int
    hero: Optional[Hero]
    rows: tuple[Row, ...]


@dataclass
class _Transcript:
    path: Path
    updated: datetime
    offset: int
    project: str = ""
    title: str = ""
    state: str = "thinking"
    needs_input: bool = False
    tool: str = ""
    message: str = ""
    ignored: bool = False
    seen_any: bool = False
    input_call_id: str = ""
    async_question: str = ""
    ag_pending: list[str] = field(default_factory=list)


def _line(text: str) -> str:
    return " ".join(text.split())[:160]


def _clean_text(text: str) -> str:
    cleaned_lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("```"):
            continue
        line = _MD_LINK_RE.sub(r"\1", line)
        line = _MD_HEADING_RE.sub(" ", line)
        line = _MD_BOLD_RE.sub(r"\2", line)
        line = line.replace("`", "")
        line = " ".join(line.split())
        if line:
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines)[:500]


def _local(stamp: str) -> Optional[datetime]:
    if not isinstance(stamp, str) or not stamp.strip():
        return None
    try:
        norm = _FRAC_RE.sub(lambda m: "." + (m.group(1) + "000000")[:6], stamp.strip())
        if norm.endswith("Z"):
            norm = norm[:-1] + "+00:00"
        return datetime.fromisoformat(norm).astimezone().replace(tzinfo=None)
    except ValueError:
        return None


def _extract_question(raw: object) -> str:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return raw.strip()
    if not isinstance(raw, dict):
        return ""
    questions = raw.get("questions")
    if isinstance(questions, str):
        try:
            questions = json.loads(questions)
        except ValueError:
            return questions.strip()
    if isinstance(questions, list):
        for item in questions:
            if isinstance(item, dict):
                for key in ("question", "title", "prompt", "header"):
                    val = item.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip()
            elif isinstance(item, str) and item.strip():
                return item.strip()
    for key in ("question", "title", "prompt", "message"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _project_from_path(raw_path: str, is_dir: bool = False) -> str:
    if not raw_path or not raw_path.startswith("/"):
        return ""
    if any(part in raw_path for part in ("/.gemini/", "/.claude/", "/.codex/", "/tmp/", "/var/", "/System/", "/usr/")):
        return ""
    path = Path(raw_path)
    if is_dir:
        return path.name if path.name not in _CONTAINER_DIRS else ""
    candidate = path if (path.is_dir() or (not path.exists() and not path.suffix)) else path.parent
    cur = candidate
    for _ in range(6):
        if (cur / ".git").exists():
            return cur.name
        if cur.parent == cur:
            break
        cur = cur.parent
    if candidate.name in _GENERIC_DIRS and candidate.parent.name not in _CONTAINER_DIRS:
        return candidate.parent.name
    return candidate.name if candidate.name not in _CONTAINER_DIRS else ""


def _project_from_args(args: object) -> str:
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return ""
    if not isinstance(args, dict):
        return ""
    for key in ("Cwd", "cwd", "Directory", "directory"):
        val = args.get(key)
        if isinstance(val, str):
            project = _project_from_path(val, is_dir=True)
            if project:
                return project
    for key in ("Path", "path", "TargetFile", "SearchPath", "file_path"):
        val = args.get(key)
        if isinstance(val, str):
            project = _project_from_path(val, is_dir=False)
            if project:
                return project
    return ""


def _read_transcript(
    tracked: _Transcript,
    apply_entry: Callable[[_Transcript, dict], None],
    size: int,
) -> None:
    if tracked.ignored:
        return
    with tracked.path.open("rb") as fh:
        if tracked.offset == 0 and size > TAIL:
            tail_start = size - TAIL - 1
            for _ in range(25):
                if fh.tell() >= tail_start:
                    break
                header_line = fh.readline()
                if not header_line.endswith(b"\n"):
                    break
                try:
                    apply_entry(tracked, json.loads(header_line))
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                if tracked.ignored:
                    tracked.offset = size
                    return
                if tracked.title and tracked.project:
                    break
            tracked.state = "thinking"
            tracked.needs_input = False
            tracked.tool = ""
            tracked.message = ""
            tracked.input_call_id = ""
            tracked.async_question = ""
            tracked.ag_pending.clear()
            fh.seek(tail_start)
            fh.readline()
            tracked.offset = fh.tell()
        else:
            fh.seek(tracked.offset)
        data = fh.read()
    end = data.rfind(b"\n") + 1
    tracked.offset += end
    for raw in data[:end].split(b"\n"):
        if not raw or tracked.ignored:
            continue
        try:
            apply_entry(tracked, json.loads(raw))
        except (ValueError, KeyError, TypeError, AttributeError):
            continue


def _claude_to_agent(session: cs.Session) -> AgentSession:
    last_text = ""
    last_prompt = ""
    first_prompt = ""
    for step in session.steps:
        if step.kind == "text" and step.text:
            last_text = step.text
        elif step.kind == "prompt" and step.text:
            if not first_prompt:
                first_prompt = step.text
            last_prompt = step.text

    pending_ask: Optional[cs.Step] = None
    ask_tool = ""
    if session.state == "waiting":
        for idx in reversed(list(session.pending.values())):
            if 0 <= idx < len(session.steps):
                step = session.steps[idx]
                tool_name = step.text.split("  ", 1)[0]
                if tool_name in cs.ASKS:
                    pending_ask = step
                    ask_tool = tool_name
                    break

    needs_input = pending_ask is not None
    if needs_input and pending_ask is not None:
        if ask_tool == "AskUserQuestion":
            question = pending_ask.text.split("  ", 1)[1].strip() if "  " in pending_ask.text else ""
            message = _clean_text(question or last_text or last_prompt)
        else:
            cleaned_last = _clean_text(last_text)
            message = f"计划待批准：{cleaned_last}" if cleaned_last else "计划待批准"
        tool = ask_tool
    else:
        message = _clean_text(last_text or last_prompt)
        tool = session.tool if session.state == "running" else ""

    return AgentSession(
        agent=AGENT_CLAUDE,
        key=f"claude:{session.path}",
        project=session.project,
        title=session.title or first_prompt,
        state=session.state,
        needs_input=needs_input,
        tool=tool,
        message=message,
        updated=session.updated,
    )


def poll_claude(
    projects: Path,
    known: dict[Path, cs.Session],
    now: datetime,
    active: timedelta = DEFAULT_ACTIVE,
) -> list[AgentSession]:
    """Read active Claude Code sessions without mutating claude_sessions.ACTIVE."""
    if not projects.is_dir():
        known.clear()
        return []
    sessions: list[AgentSession] = []
    seen_paths: set[Path] = set()
    for path in projects.glob("*/*.jsonl"):
        try:
            stat = path.stat()
            changed = datetime.fromtimestamp(stat.st_mtime)
            if now - changed > active:
                continue
            seen_paths.add(path)
            if path not in known or stat.st_size < known[path].offset:
                known[path] = cs.Session(path, changed, cs._first_line(path, stat.st_size))
            cs.read(known[path])
        except OSError:
            continue
        session = known[path]
        if now - session.updated > active:
            continue
        sessions.append(_claude_to_agent(session))
    for stale in list(known):
        if stale not in seen_paths:
            del known[stale]
    return sessions


def _apply_antigravity(tracked: _Transcript, entry: dict) -> None:
    entry_type = entry.get("type")
    if not tracked.seen_any:
        tracked.seen_any = True
        if entry.get("step_index") in (None, 0) and (
            entry.get("source") == "SYSTEM" or entry_type == "SYSTEM_MESSAGE"
        ):
            tracked.ignored = True
            return

    at = _local(entry.get("created_at", ""))
    if entry_type == "USER_INPUT":
        raw = str(entry.get("content") or "")
        match = _USER_REQUEST_RE.search(raw)
        prompt_text = match.group(1) if match else raw
        if not tracked.title and prompt_text.strip():
            tracked.title = _line(prompt_text)
        tracked.state = "thinking"
        tracked.needs_input = False
        tracked.tool = ""
        tracked.ag_pending.clear()
        if at is not None:
            tracked.updated = at
    elif entry_type == "PLANNER_RESPONSE":
        tool_calls = entry.get("tool_calls")
        if isinstance(tool_calls, list) and tool_calls:
            if not tracked.project:
                for call in tool_calls:
                    if isinstance(call, dict):
                        project = _project_from_args(call.get("args"))
                        if project:
                            tracked.project = project
                            break
            names = [str(call.get("name", "")) for call in tool_calls if isinstance(call, dict)]
            tracked.ag_pending.extend(names)
            ask_call = next(
                (call for call in tool_calls if isinstance(call, dict) and call.get("name") == "ask_question"),
                None,
            )
            if ask_call is not None:
                tracked.state = "waiting"
                tracked.needs_input = True
                tracked.tool = "ask_question"
                question = _extract_question(ask_call.get("args"))
                if question:
                    tracked.message = _clean_text(question)
            elif not tracked.needs_input:
                tracked.state = "running"
                tracked.tool = names[-1] if names else ""
            if at is not None:
                tracked.updated = at
        elif entry.get("status") == "DONE":
            tracked.ag_pending.clear()
            tracked.state = "waiting"
            tracked.needs_input = False
            tracked.tool = ""
            msg = _clean_text(str(entry.get("content") or ""))
            if msg:
                tracked.message = msg
            if at is not None:
                tracked.updated = at
    elif entry_type == "GENERIC":
        status = entry.get("status")
        if status == "RUNNING":
            if not tracked.needs_input:
                tracked.state = "running"
                if at is not None:
                    tracked.updated = at
        elif status in ("CANCELED", "CANCELLED"):
            tracked.ag_pending.clear()
            tracked.state = "waiting"
            tracked.needs_input = False
            tracked.tool = ""
            if at is not None:
                tracked.updated = at
        elif status in ("DONE", "ERROR"):
            if tracked.ag_pending:
                tracked.ag_pending.pop(0)
            if "ask_question" in tracked.ag_pending:
                tracked.state = "waiting"
                tracked.needs_input = True
                tracked.tool = "ask_question"
            elif tracked.ag_pending:
                tracked.state = "running"
                tracked.needs_input = False
                tracked.tool = tracked.ag_pending[-1]
                if at is not None:
                    tracked.updated = at
            elif tracked.state == "running" or tracked.needs_input:
                tracked.state = "thinking"
                tracked.needs_input = False
                tracked.tool = ""
                if at is not None:
                    tracked.updated = at


def poll_antigravity(
    brain: Path,
    known: dict[Path, _Transcript],
    now: datetime,
    active: timedelta = DEFAULT_ACTIVE,
) -> list[AgentSession]:
    """Read active top-level Antigravity transcripts, skipping subagents."""
    if not brain.is_dir():
        known.clear()
        return []
    sessions: list[AgentSession] = []
    seen_paths: set[Path] = set()
    for path in brain.glob("*/.system_generated/logs/transcript.jsonl"):
        try:
            stat = path.stat()
            changed = datetime.fromtimestamp(stat.st_mtime)
            if now - changed > active:
                continue
            seen_paths.add(path)
            if path not in known or stat.st_size < known[path].offset:
                known[path] = _Transcript(path, changed, 0)
            tracked = known[path]
            _read_transcript(tracked, _apply_antigravity, stat.st_size)
        except OSError:
            continue
        if tracked.ignored or not tracked.seen_any or now - tracked.updated > active:
            continue
        sessions.append(
            AgentSession(
                agent=AGENT_ANTIGRAVITY,
                key=f"antigravity:{path}",
                project=tracked.project,
                title=tracked.title,
                state=tracked.state,
                needs_input=tracked.needs_input,
                tool=tracked.tool if tracked.state == "running" or tracked.needs_input else "",
                message=tracked.message,
                updated=tracked.updated,
            )
        )
    for stale in list(known):
        if stale not in seen_paths:
            del known[stale]
    return sessions


def _codex_message_text(content: object) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
        return "\n".join(parts)
    return ""


def _apply_codex(tracked: _Transcript, entry: dict) -> None:
    tracked.seen_any = True
    entry_type = entry.get("type")
    payload = entry.get("payload")
    if not isinstance(payload, dict):
        return
    at = _local(entry.get("timestamp", ""))

    if entry_type == "session_meta":
        if payload.get("parent_thread_id"):
            tracked.ignored = True
            return
        cwd = payload.get("cwd")
        if isinstance(cwd, str) and cwd.strip():
            tracked.project = Path(cwd).name
        return

    ptype = payload.get("type")
    if entry_type == "event_msg":
        if ptype == "task_started":
            tracked.state = "thinking"
            tracked.needs_input = False
            tracked.tool = ""
            tracked.input_call_id = ""
            tracked.async_question = ""
            if at is not None:
                tracked.updated = at
        elif ptype == "task_complete":
            tracked.state = "waiting"
            tracked.input_call_id = ""
            if tracked.async_question:
                tracked.needs_input = True
                tracked.tool = "request_user_input_async"
                tracked.message = tracked.async_question
            else:
                tracked.needs_input = False
                tracked.tool = ""
                msg = _clean_text(str(payload.get("last_agent_message") or ""))
                if msg:
                    tracked.message = msg
                if at is not None:
                    tracked.updated = at
        elif ptype == "turn_aborted":
            tracked.state = "waiting"
            tracked.needs_input = False
            tracked.tool = ""
            tracked.input_call_id = ""
            tracked.async_question = ""
            if at is not None:
                tracked.updated = at
    elif entry_type == "response_item":
        if ptype in ("function_call", "custom_tool_call"):
            name = str(payload.get("name", ""))
            if name in ("request_user_input", "request_user_input_async"):
                tracked.state = "waiting"
                tracked.needs_input = True
                tracked.tool = name
                tracked.input_call_id = str(payload.get("call_id", ""))
                question = _extract_question(payload.get("arguments")) or _extract_question(payload.get("input"))
                cleaned_q = _clean_text(question) if question else ""
                if cleaned_q:
                    tracked.message = cleaned_q
                if name == "request_user_input_async":
                    tracked.async_question = cleaned_q or tracked.message or "等待你的选择"
                if at is not None:
                    tracked.updated = at
            elif not tracked.async_question:
                tracked.state = "running"
                tracked.needs_input = False
                tracked.tool = name
                if at is not None:
                    tracked.updated = at
        elif ptype in ("function_call_output", "custom_tool_call_output"):
            call_id = str(payload.get("call_id", ""))
            if tracked.async_question:
                return
            if tracked.needs_input and (not tracked.input_call_id or call_id == tracked.input_call_id):
                tracked.state = "thinking"
                tracked.needs_input = False
                tracked.tool = ""
                tracked.input_call_id = ""
                if at is not None:
                    tracked.updated = at
            elif tracked.state != "waiting":
                tracked.state = "thinking"
                tracked.tool = ""
                if at is not None:
                    tracked.updated = at
        elif ptype == "message":
            text = _codex_message_text(payload.get("content"))
            role = payload.get("role")
            if role == "user":
                if text and not text.startswith(_CODEX_SKIP_PREFIXES):
                    if not tracked.title:
                        tracked.title = _line(text)
                    if tracked.async_question:
                        tracked.async_question = ""
                        tracked.needs_input = False
                        tracked.tool = ""
                        tracked.state = "thinking"
                        if at is not None:
                            tracked.updated = at
            elif role == "assistant" and text and not tracked.async_question:
                cleaned = _clean_text(text)
                if cleaned:
                    tracked.message = cleaned


def poll_codex(
    sessions_root: Path,
    known: dict[Path, _Transcript],
    now: datetime,
    active: timedelta = DEFAULT_ACTIVE,
) -> list[AgentSession]:
    """Read active top-level Codex transcripts, skipping child threads."""
    if not sessions_root.is_dir():
        known.clear()
        return []
    sessions: list[AgentSession] = []
    seen_paths: set[Path] = set()
    for path in sessions_root.rglob("*.jsonl"):
        try:
            stat = path.stat()
            changed = datetime.fromtimestamp(stat.st_mtime)
            if now - changed > active:
                continue
            seen_paths.add(path)
            if path not in known or stat.st_size < known[path].offset:
                known[path] = _Transcript(path, changed, 0)
            tracked = known[path]
            _read_transcript(tracked, _apply_codex, stat.st_size)
        except OSError:
            continue
        if tracked.ignored or not tracked.seen_any or now - tracked.updated > active:
            continue
        sessions.append(
            AgentSession(
                agent=AGENT_CODEX,
                key=f"codex:{path}",
                project=tracked.project,
                title=tracked.title,
                state=tracked.state,
                needs_input=tracked.needs_input,
                tool=tracked.tool if tracked.state == "running" or tracked.needs_input else "",
                message=tracked.message,
                updated=tracked.updated,
            )
        )
    for stale in list(known):
        if stale not in seen_paths:
            del known[stale]
    return sessions


def format_wait(delta: timedelta) -> str:
    seconds = max(0, int(delta.total_seconds()))
    if seconds < 60:
        return "刚刚"
    minutes = seconds // 60
    if minutes < 60:
        return f"已等 {minutes} 分钟"
    hours, rem = divmod(minutes, 60)
    return f"已等 {hours} 小时 {rem} 分" if rem else f"已等 {hours} 小时"


def format_short_wait(delta: timedelta) -> str:
    seconds = max(0, int(delta.total_seconds()))
    if seconds < 60:
        return "刚刚"
    minutes = seconds // 60
    if minutes < 60:
        return f"已等 {minutes}m"
    hours, rem = divmod(minutes, 60)
    return f"已等 {hours}h{rem:02d}m"


def pick_hero(sessions: list[AgentSession]) -> Optional[AgentSession]:
    """Pick the highest-priority waiting session: needs_input first, then longest wait."""
    waiting = [session for session in sessions if session.state == "waiting"]
    if not waiting:
        return None
    return min(waiting, key=lambda session: (not session.needs_input, session.updated, session.key))


def _row_for(session: AgentSession, now: datetime) -> Row:
    is_waiting = session.state == "waiting"
    if is_waiting:
        status = "需要确认" if session.needs_input else "等你回复"
        summary = _line(session.message or session.title)
        right = format_short_wait(now - session.updated)
    else:
        status = f"运行 {session.tool}" if session.state == "running" and session.tool else "思考中"
        summary = _line(session.title or session.message)
        right = f"{session.updated:%H:%M}"
    return Row(
        key=session.key,
        status=status,
        waiting=is_waiting,
        agent=AGENT_SHORT.get(session.agent, session.agent),
        project=session.project,
        summary=summary,
        right=right,
    )


def build_board(sessions: list[AgentSession], now: datetime) -> Board:
    """Build the immutable screen state for the current poll."""
    waiting = [session for session in sessions if session.state == "waiting"]
    working = [session for session in sessions if session.state != "waiting"]
    hero_session = pick_hero(sessions)

    hero: Optional[Hero] = None
    if hero_session is not None:
        hero = Hero(
            key=hero_session.key,
            agent=hero_session.agent,
            project=hero_session.project,
            title=hero_session.title,
            wait=format_wait(now - hero_session.updated),
            message=hero_session.message,
            needs_input=hero_session.needs_input,
            extra_waiting=max(0, len(waiting) - 1),
        )

    other_waiting = sorted(
        (session for session in waiting if session is not hero_session),
        key=lambda session: (not session.needs_input, session.updated, session.key),
    )
    other_working = sorted(working, key=lambda session: (session.agent, session.project, session.key))
    limit = MAX_ROWS_WITH_HERO if hero is not None else MAX_ROWS_NO_HERO
    rows = tuple(_row_for(session, now) for session in (other_waiting + other_working)[:limit])

    return Board(
        clock=f"{now:%H:%M}",
        waiting_count=len(waiting),
        working_count=len(working),
        hero=hero,
        rows=rows,
    )


def needs_clean(prev: Optional[Board], curr: Board) -> bool:
    """Full GC16 clean refresh on first frame or layout/hero switch; partial refresh otherwise."""
    if prev is None:
        return True
    if (prev.hero is None) != (curr.hero is None):
        return True
    if prev.hero is not None and curr.hero is not None and prev.hero.key != curr.hero.key:
        return True
    prev_empty = (prev.waiting_count + prev.working_count) == 0
    curr_empty = (curr.waiting_count + curr.working_count) == 0
    return prev_empty != curr_empty


class Monitor:
    """Stateful multi-agent poller holding incremental transcript cursors."""

    def __init__(
        self,
        claude_projects: Path = DEFAULT_CLAUDE,
        antigravity: Path = DEFAULT_ANTIGRAVITY,
        codex: Path = DEFAULT_CODEX,
        active: timedelta = DEFAULT_ACTIVE,
    ) -> None:
        self.claude_projects = claude_projects
        self.antigravity = antigravity
        self.codex = codex
        self.active = active
        self.claude_known: dict[Path, cs.Session] = {}
        self.antigravity_known: dict[Path, _Transcript] = {}
        self.codex_known: dict[Path, _Transcript] = {}

    def poll(self, now: datetime) -> list[AgentSession]:
        return (
            poll_claude(self.claude_projects, self.claude_known, now, self.active)
            + poll_antigravity(self.antigravity, self.antigravity_known, now, self.active)
            + poll_codex(self.codex, self.codex_known, now, self.active)
        )


def _draw_rows(draw, rows: tuple[Row, ...], start_y: int, row_h: int, width: int, font_path) -> None:
    from pixer.draw import clip, font

    row_font = font(36, font_path)
    pill_font = font(32, font_path)
    for idx, row in enumerate(rows):
        y = start_y + idx * row_h
        text_y = y + (row_h - 42) // 2
        if row.waiting:
            pill_top = y + 8
            pill_bottom = y + row_h - 10
            draw.rounded_rectangle((MARGIN, pill_top, MARGIN + 224, pill_bottom), radius=8, fill=0)
            draw.text(
                (MARGIN + 112, (pill_top + pill_bottom) // 2),
                clip(row.status, pill_font, 200),
                font=pill_font,
                fill=255,
                anchor="mm",
            )
        else:
            draw.text((MARGIN, text_y), clip(row.status, row_font, 240), font=row_font, fill=64)

        draw.text((MARGIN + 260, text_y), clip(row.agent, row_font, 210), font=row_font, fill=64)

        right_fill = 0 if row.waiting else 96
        draw.text((width - MARGIN, text_y), row.right, font=row_font, fill=right_fill, anchor="ra")
        right_w = int(row_font.getlength(row.right)) + 28
        avail = (width - MARGIN - right_w) - (MARGIN + 485)
        if avail > 60:
            if row.project:
                proj = clip(row.project, row_font, min(300, avail))
                draw.text((MARGIN + 485, text_y), proj, font=row_font, fill=0)
                proj_w = int(row_font.getlength(proj)) + 20
                rem = avail - proj_w
                if row.summary and rem > 60:
                    draw.text((MARGIN + 485 + proj_w, text_y), clip(row.summary, row_font, rem), font=row_font, fill=96)
            elif row.summary:
                draw.text((MARGIN + 485, text_y), clip(row.summary, row_font, avail), font=row_font, fill=64)

        if idx + 1 < len(rows):
            draw.line((MARGIN, y + row_h - 1, width - MARGIN, y + row_h - 1), fill=220, width=1)


def render(args, board: Board):
    import common  # noqa: F401
    from pixer.draw import SIZE, canvas, clip, font, wrap

    image, draw = canvas()
    width, height = SIZE
    font_path = getattr(args, "font", None)

    title_font = font(56, font_path)
    meta_font = font(44, font_path)
    draw.text((MARGIN, 40), "Agent 等待板", font=title_font, fill=0)
    if board.waiting_count > 0:
        header_right = f"{board.waiting_count} 等你回复 · {board.working_count} 运行中   {board.clock}"
    elif board.working_count > 0:
        header_right = f"{board.working_count} 运行中   {board.clock}"
    else:
        header_right = board.clock
    draw.text((width - MARGIN, 48), header_right, font=meta_font, fill=0, anchor="ra")
    draw.line((MARGIN, 128, width - MARGIN, 128), fill=0, width=3)

    if board.waiting_count == 0 and board.working_count == 0:
        draw.text((width // 2, height // 2 - 28), "没有进行中的 Agent 会话", font=font(64, font_path), fill=80, anchor="mm")
        draw.text(
            (width // 2, height // 2 + 52),
            "监控 Claude Code · Antigravity · Codex",
            font=font(36, font_path),
            fill=128,
            anchor="mm",
        )
        return image

    if board.hero is not None:
        hero = board.hero
        draw.rectangle((MARGIN, 152, width - MARGIN, 244), fill=0)
        banner_font = font(44, font_path)
        draw.text((width - MARGIN - 28, 198), hero.wait, font=banner_font, fill=255, anchor="rm")
        wait_w = int(banner_font.getlength(hero.wait))
        tag = "需要确认" if hero.needs_input else "等你回复"
        banner_parts = [tag, hero.agent] + ([hero.project] if hero.project else [])
        banner_left = clip("  ·  ".join(banner_parts), banner_font, width - 2 * MARGIN - 84 - wait_w)
        draw.text((MARGIN + 28, 198), banner_left, font=banner_font, fill=255, anchor="lm")

        y = 266
        body_text = hero.message or "等待你的下一步指令"
        if hero.title and hero.title != body_text:
            sub_font = font(36, font_path)
            draw.text((MARGIN, y), clip(hero.title, sub_font, width - 2 * MARGIN), font=sub_font, fill=80)
            y += 54

        body_font = font(50, font_path)
        body_bottom = 700 if hero.extra_waiting > 0 else 772
        max_lines = max(1, (body_bottom - y) // 66)
        for idx, line in enumerate(wrap(body_text, body_font, width - 2 * MARGIN, max_lines=max_lines)):
            draw.text((MARGIN, y + idx * 66), line, font=body_font, fill=0)

        if hero.extra_waiting > 0:
            badge_font = font(32, font_path)
            badge = f"另有 {hero.extra_waiting} 个会话正在等你回复"
            badge_w = int(badge_font.getlength(badge)) + 40
            draw.rounded_rectangle((MARGIN, 716, MARGIN + badge_w, 768), radius=10, outline=64, width=2, fill=255)
            draw.text((MARGIN + 20, 742), badge, font=badge_font, fill=0, anchor="lm")

        draw.line((MARGIN, 788, width - MARGIN, 788), fill=160, width=2)
        draw.text((MARGIN, 804), "其他会话", font=font(34, font_path), fill=96)
        if board.rows:
            _draw_rows(draw, board.rows, 860, 68, width, font_path)
        else:
            draw.text((MARGIN, 868), "没有其他活跃会话", font=font(36, font_path), fill=128)
        return image

    draw.rectangle((MARGIN, 156, width - MARGIN, 340), outline=160, width=2, fill=255)
    draw.text((width // 2, 224), "暂无需要回复的 Agent", font=font(52, font_path), fill=64, anchor="mm")
    draw.text((width // 2, 290), f"{board.working_count} 个正在后台工作", font=font(36, font_path), fill=112, anchor="mm")
    draw.text((MARGIN, 376), "进行中的会话", font=font(34, font_path), fill=96)
    _draw_rows(draw, board.rows, 436, 72, width, font_path)
    return image


def main() -> None:
    from common import frame, parser, preview, send

    cli = parser(__doc__.splitlines()[0])
    cli.add_argument(
        "--claude-projects",
        type=Path,
        default=DEFAULT_CLAUDE,
        help=f"Claude Code transcripts (default: {DEFAULT_CLAUDE})",
    )
    cli.add_argument(
        "--antigravity",
        type=Path,
        default=DEFAULT_ANTIGRAVITY,
        help=f"Antigravity brain directory (default: {DEFAULT_ANTIGRAVITY})",
    )
    cli.add_argument(
        "--codex",
        type=Path,
        default=DEFAULT_CODEX,
        help=f"Codex sessions directory (default: {DEFAULT_CODEX})",
    )
    cli.add_argument(
        "--active-minutes",
        type=int,
        default=15,
        help="show transcripts changed within this many minutes (default: 15)",
    )
    args = cli.parse_args()
    target = frame(args)
    monitor = Monitor(
        claude_projects=args.claude_projects,
        antigravity=args.antigravity,
        codex=args.codex,
        active=timedelta(minutes=args.active_minutes),
    )
    shown: Optional[Board] = None
    while True:
        now = datetime.now()
        current = build_board(monitor.poll(now), now)
        if target is None:
            return preview(render(args, current), args.preview)
        if current != shown and send(target, render(args, current), clean=needs_clean(shown, current)):
            shown = current
        time.sleep(2)


if __name__ == "__main__":
    main()
