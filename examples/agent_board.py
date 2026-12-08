#!/usr/bin/env python3
"""Desk-readable multi-card dashboard for Claude Code, Antigravity, and Codex sessions.

    python3 examples/agent_board.py --host 10.1.7.102 --firmware partial

Sessions are sorted in reverse chronological order (most recently active first).
Up to 3 active sessions are expanded simultaneously as full-width, large-font
cards filling the 1872x1404 screen (1 full, 2 stacked, 3 stacked); additional
sessions sit in a readable summary bar at the bottom. On partial or waveform
firmware, every update uses the flash-free waveform.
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
_ROOT_DIR = str(Path(__file__).resolve().parents[1])
for _path in (_ROOT_DIR, _EXAMPLES_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import claude_sessions as cs  # noqa: E402

DEFAULT_CLAUDE = Path.home() / ".claude" / "projects"
DEFAULT_ANTIGRAVITY = Path.home() / ".gemini" / "antigravity-cli" / "brain"
DEFAULT_CODEX = Path.home() / ".codex" / "sessions"
DEFAULT_ACTIVE = timedelta(minutes=15)
TAIL = 2 << 20

MAX_CARDS = 3
MAX_TRANSCRIPT = 24
MARGIN = 44

AGENT_CLAUDE = "Claude Code"
AGENT_ANTIGRAVITY = "Antigravity"
AGENT_CODEX = "Codex"
AGENT_SHORT = {
    AGENT_CLAUDE: "Claude",
    AGENT_ANTIGRAVITY: "Antigravity",
    AGENT_CODEX: "Codex",
}

PIXEL_PETS: dict[str, tuple[str, ...]] = {
    AGENT_CLAUDE: (
        "..##########..",
        ".############.",
        ".###E####E###.",
        ".###E####E###.",
        "##############",
        "##############",
        ".############.",
        ".############.",
        "..#.#....#.#..",
        "..#.#....#.#..",
    ),
    AGENT_CODEX: (
        ".##........##.",
        ".#E#......#E#.",
        ".############.",
        "##############",
        "##############",
        "##############",
        ".############.",
        "..###....###..",
    ),
    AGENT_ANTIGRAVITY: (
        "......##......",
        ".....####.....",
        "....######....",
        "..##########..",
        "##############",
        "..##########..",
        "....######....",
        ".....####.....",
        "......##......",
    ),
}

_FRAC_RE = re.compile(r"\.(\d+)")
_MODEL_DATE_RE = re.compile(r"-(?:20\d{6}|20\d{2}-\d{2}-\d{2})$")
_USER_REQUEST_RE = re.compile(r"<USER_REQUEST>(.*?)</USER_REQUEST>", re.S)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_HEADING_RE = re.compile(r"(?:^|\s)#{1,6}\s+")
_MD_BOLD_RE = re.compile(r"(\*\*|__)(.+?)\1")
_GENERIC_DIRS = frozenset({"src", "tests", "test", "examples", "docs", "lib", "pkg", "cmd", "app", "scripts"})
_CONTAINER_DIRS = frozenset({"", "/", "Users", "home", "work", "github", "projects", "repos", "workspace", "tmp", "var"})
_CODEX_SKIP_PREFIXES = ("# AGENTS.md", "<user_action>", "<environment_context>")


_ASK_TOOLS = frozenset(
    {"AskUserQuestion", "ExitPlanMode", "ask_question", "request_user_input", "request_user_input_async"}
)


@dataclass(frozen=True)
class TranscriptEntry:
    role: str
    title: str = ""
    text: str = ""
    failed: bool = False


@dataclass(frozen=True)
class SessionMetrics:
    model: str = ""
    context_tokens: Optional[int] = None
    context_window: Optional[int] = None
    cache_hit_rate: Optional[float] = None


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
    metrics: SessionMetrics = SessionMetrics()
    subagents: int = 0
    transcript: tuple[TranscriptEntry, ...] = ()


@dataclass(frozen=True)
class SessionCard:
    key: str
    agent: str
    agent_short: str
    project: str
    title: str
    state: str
    status: str
    time_label: str
    message: str
    needs_input: bool
    model: str = ""
    metrics_text: str = ""
    context_ratio: Optional[float] = None
    subagents: int = 0
    transcript: tuple[TranscriptEntry, ...] = ()


@dataclass(frozen=True)
class OverflowItem:
    key: str
    agent: str
    agent_kind: str
    project: str
    status: str
    waiting: bool
    summary: str
    right: str


@dataclass(frozen=True)
class Board:
    clock: str
    waiting_count: int
    working_count: int
    cards: tuple[SessionCard, ...]
    overflow: tuple[OverflowItem, ...] = ()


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
    ag_pending: list[tuple[str, Optional[TranscriptEntry]]] = field(default_factory=list)
    model: str = ""
    context_tokens: Optional[int] = None
    context_window: Optional[int] = None
    prompt_total: int = 0
    cache_read_total: int = 0
    thread_id: str = ""
    parent_thread_id: str = ""
    codex_record_ctx: bool = False
    step_usage: dict[int, tuple[int, int]] = field(default_factory=dict)
    transcript: list[TranscriptEntry] = field(default_factory=list)
    ag_last_reply_step: Optional[int] = None


@dataclass
class _ClaudeTracked:
    session: cs.Session
    model: str = ""
    context_tokens: Optional[int] = None
    context_window: Optional[int] = None
    prompt_total: int = 0
    cache_read_total: int = 0
    msg_usage: dict[str, tuple[int, int]] = field(default_factory=dict)


def _append_transcript(items: list[TranscriptEntry], entry: TranscriptEntry) -> None:
    items.append(entry)
    if len(items) > MAX_TRANSCRIPT:
        del items[:-MAX_TRANSCRIPT]


def _unquote_str(value: str) -> str:
    stripped = value.strip()
    if len(stripped) >= 2 and stripped[0] == '"' and stripped[-1] == '"':
        try:
            decoded = json.loads(stripped)
            if isinstance(decoded, str):
                return decoded
        except ValueError:
            pass
    return value


def _summarize_tool_args(raw: object) -> str:
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return ""
        try:
            raw = json.loads(stripped)
        except ValueError:
            first_line = next((ln.strip() for ln in stripped.splitlines() if ln.strip()), "")
            return _line(first_line)
    if not isinstance(raw, dict):
        return ""
    for key in ("CommandLine", "command", "cmd"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            return _line(_unquote_str(val))
    for key in ("Path", "path", "TargetFile", "SearchPath", "file_path"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            clean = _unquote_str(val).strip()
            return _line(Path(clean).name or clean)
    for key in ("question", "query", "Query", "pattern", "Pattern", "url", "Url", "Prompt", "prompt", "Description", "description", "Action"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            return _line(_unquote_str(val))
    for val in raw.values():
        if isinstance(val, str) and val.strip() and len(val) <= 120:
            return _line(_unquote_str(val))
    return ""


def _summarize_ag_call(call: dict) -> str:
    args = call.get("args")
    if call.get("name") == "ask_question":
        q = _extract_question(args)
        if q:
            return _line(q)
    return _summarize_tool_args(args)


def _summarize_codex_call(payload: dict) -> str:
    name = str(payload.get("name", ""))
    if name in ("request_user_input", "request_user_input_async"):
        q = _extract_question(payload.get("arguments")) or _extract_question(payload.get("input"))
        if q:
            return _line(q)
    return _summarize_tool_args(payload.get("arguments")) or _summarize_tool_args(payload.get("input"))


def _nonneg_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value if value > 0 else 0


def _build_metrics(
    model: str,
    context_tokens: Optional[int],
    context_window: Optional[int],
    prompt_total: int,
    cache_read_total: int,
) -> SessionMetrics:
    rate: Optional[float] = None
    if prompt_total > 0:
        rate = min(1.0, max(0.0, cache_read_total / prompt_total))
    return SessionMetrics(
        model=model,
        context_tokens=context_tokens,
        context_window=context_window,
        cache_hit_rate=rate,
    )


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
    joined = "\n".join(cleaned_lines)
    return joined if len(joined) <= 1600 else f"{joined[:1599]}…"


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
            project = _project_from_path(_unquote_str(val).strip(), is_dir=True)
            if project:
                return project
    for key in ("Path", "path", "TargetFile", "SearchPath", "file_path"):
        val = args.get(key)
        if isinstance(val, str):
            project = _project_from_path(_unquote_str(val).strip(), is_dir=False)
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
            tracked.context_tokens = None
            tracked.prompt_total = 0
            tracked.cache_read_total = 0
            tracked.codex_record_ctx = False
            tracked.step_usage.clear()
            tracked.transcript.clear()
            tracked.ag_last_reply_step = None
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


def _apply_claude_telemetry(tracked: _ClaudeTracked, entry: dict) -> None:
    if entry.get("type") != "assistant" or entry.get("isSidechain"):
        return
    msg = entry.get("message")
    if not isinstance(msg, dict):
        return
    model = msg.get("model")
    if isinstance(model, str):
        cleaned_model = model.strip()
        if cleaned_model.startswith("<"):
            return
        if cleaned_model:
            tracked.model = cleaned_model
    usage = msg.get("usage")
    if isinstance(usage, dict):
        inp = _nonneg_int(usage.get("input_tokens"))
        cread = _nonneg_int(usage.get("cache_read_input_tokens"))
        cwrite = _nonneg_int(usage.get("cache_creation_input_tokens"))
        turn_ctx = inp + cread + cwrite
        if turn_ctx > 0:
            tracked.context_tokens = turn_ctx
            msg_id = msg.get("id")
            if isinstance(msg_id, str) and msg_id:
                old_ctx, old_cread = tracked.msg_usage.get(msg_id, (0, 0))
                tracked.prompt_total += turn_ctx - old_ctx
                tracked.cache_read_total += cread - old_cread
                tracked.msg_usage[msg_id] = (turn_ctx, cread)
            else:
                tracked.prompt_total += turn_ctx
                tracked.cache_read_total += cread


def _read_claude(tracked: _ClaudeTracked) -> None:
    session = tracked.session
    with session.path.open("rb") as transcript:
        transcript.seek(session.offset)
        data = transcript.read()
    end = data.rfind(b"\n") + 1
    session.offset += end
    for raw in data[:end].split(b"\n"):
        if not raw:
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        _apply_claude_telemetry(tracked, entry)
        try:
            cs.apply(session, entry)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue


def _count_claude_subagents(path: Path, now: datetime, active: timedelta) -> int:
    sub_dir = path.parent / path.stem / "subagents"
    if not sub_dir.is_dir():
        return 0
    count = 0
    for sub in sub_dir.rglob("*.jsonl"):
        try:
            if now - datetime.fromtimestamp(sub.stat().st_mtime) <= active:
                count += 1
        except OSError:
            continue
    return count


def _claude_to_agent(tracked: _ClaudeTracked, subagents: int = 0) -> AgentSession:
    session = tracked.session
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

    transcript_entries: list[TranscriptEntry] = []
    for step in session.steps[-MAX_TRANSCRIPT:]:
        if step.kind == "prompt":
            cleaned = _clean_text(step.text)
            if cleaned:
                transcript_entries.append(TranscriptEntry(role="user", text=cleaned))
        elif step.kind == "tool":
            tool_name, _, summary = step.text.partition("  ")
            if tool_name.strip():
                transcript_entries.append(
                    TranscriptEntry(role="tool", title=tool_name.strip(), text=_line(summary), failed=step.failed)
                )
        elif step.kind == "text":
            cleaned = _clean_text(step.text)
            if cleaned:
                transcript_entries.append(TranscriptEntry(role="assistant", text=cleaned))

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
        metrics=_build_metrics(
            tracked.model,
            tracked.context_tokens,
            tracked.context_window,
            tracked.prompt_total,
            tracked.cache_read_total,
        ),
        subagents=subagents,
        transcript=tuple(transcript_entries),
    )


def poll_claude(
    projects: Path,
    known: dict[Path, _ClaudeTracked],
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
            if path not in known or stat.st_size < known[path].session.offset:
                known[path] = _ClaudeTracked(cs.Session(path, changed, cs._first_line(path, stat.st_size)))
            tracked = known[path]
            _read_claude(tracked)
        except OSError:
            continue
        if now - tracked.session.updated > active:
            continue
        subagents = _count_claude_subagents(path, now, active)
        sessions.append(_claude_to_agent(tracked, subagents=subagents))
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
        if match:
            prompt_text = match.group(1)
        elif "<USER_REQUEST>" in raw:
            prompt_text = raw.split("<USER_REQUEST>", 1)[1].replace("</USER_REQUEST>", "")
        else:
            prompt_text = raw
        if not tracked.title and prompt_text.strip():
            tracked.title = _line(prompt_text)
        cleaned_prompt = _clean_text(prompt_text)
        if cleaned_prompt:
            _append_transcript(tracked.transcript, TranscriptEntry(role="user", text=cleaned_prompt))
            tracked.ag_last_reply_step = None
        tracked.state = "thinking"
        tracked.needs_input = False
        tracked.tool = ""
        tracked.ag_pending.clear()
        if at is not None:
            tracked.updated = at
    elif entry_type == "PLANNER_RESPONSE":
        model = entry.get("model")
        if isinstance(model, str) and model.strip():
            tracked.model = model.strip()
        inp = _nonneg_int(entry.get("input_tokens"))
        cread = _nonneg_int(entry.get("cache_read_tokens"))
        turn_ctx = inp + cread
        if turn_ctx > 0:
            tracked.context_tokens = turn_ctx
            step_idx = entry.get("step_index")
            if isinstance(step_idx, int) and not isinstance(step_idx, bool):
                old_ctx, old_cread = tracked.step_usage.get(step_idx, (0, 0))
                tracked.prompt_total += turn_ctx - old_ctx
                tracked.cache_read_total += cread - old_cread
                tracked.step_usage[step_idx] = (turn_ctx, cread)
            else:
                tracked.prompt_total += turn_ctx
                tracked.cache_read_total += cread
        tool_calls = entry.get("tool_calls")
        if isinstance(tool_calls, list) and tool_calls:
            if not tracked.project:
                for call in tool_calls:
                    if isinstance(call, dict):
                        project = _project_from_args(call.get("args"))
                        if project:
                            tracked.project = project
                            break
            names: list[str] = []
            for call in tool_calls:
                if isinstance(call, dict):
                    call_name = str(call.get("name", ""))
                    names.append(call_name)
                    entry_obj: Optional[TranscriptEntry] = None
                    if call_name:
                        entry_obj = TranscriptEntry(role="tool", title=call_name, text=_summarize_ag_call(call))
                        _append_transcript(tracked.transcript, entry_obj)
                    tracked.ag_pending.append((call_name, entry_obj))
            tracked.ag_last_reply_step = None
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
                step_idx = entry.get("step_index")
                has_step = isinstance(step_idx, int) and not isinstance(step_idx, bool)
                if (
                    has_step
                    and tracked.ag_last_reply_step == step_idx
                    and tracked.transcript
                    and tracked.transcript[-1].role == "assistant"
                ):
                    tracked.transcript[-1] = TranscriptEntry(role="assistant", text=msg)
                else:
                    _append_transcript(tracked.transcript, TranscriptEntry(role="assistant", text=msg))
                    tracked.ag_last_reply_step = step_idx if has_step else None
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
            had_pending = bool(tracked.ag_pending)
            popped_entry: Optional[TranscriptEntry] = None
            if had_pending:
                _, popped_entry = tracked.ag_pending.pop(0)
            if status == "ERROR":
                target_idx: Optional[int] = None
                if popped_entry is not None:
                    for idx, item in enumerate(tracked.transcript):
                        if item is popped_entry:
                            target_idx = idx
                            break
                elif not had_pending and tracked.transcript and tracked.transcript[-1].role == "tool":
                    target_idx = len(tracked.transcript) - 1
                if target_idx is not None:
                    target = tracked.transcript[target_idx]
                    tracked.transcript[target_idx] = TranscriptEntry(
                        role=target.role,
                        title=target.title,
                        text=target.text,
                        failed=True,
                    )
            if any(name == "ask_question" for name, _ in tracked.ag_pending):
                tracked.state = "waiting"
                tracked.needs_input = True
                tracked.tool = "ask_question"
            elif tracked.ag_pending:
                tracked.state = "running"
                tracked.needs_input = False
                tracked.tool = tracked.ag_pending[-1][0]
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
                metrics=_build_metrics(
                    tracked.model,
                    tracked.context_tokens,
                    tracked.context_window,
                    tracked.prompt_total,
                    tracked.cache_read_total,
                ),
                transcript=tuple(tracked.transcript),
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
        thread_id = payload.get("session_id") or payload.get("id") or ""
        if isinstance(thread_id, str) and thread_id.strip():
            tracked.thread_id = thread_id.strip()
        parent_id = payload.get("parent_thread_id") or ""
        if not parent_id:
            source = payload.get("source")
            if isinstance(source, dict):
                subagent = source.get("subagent")
                if isinstance(subagent, dict):
                    spawn = subagent.get("thread_spawn")
                    if isinstance(spawn, dict):
                        parent_id = spawn.get("parent_thread_id") or ""
        if isinstance(parent_id, str) and parent_id.strip():
            tracked.parent_thread_id = parent_id.strip()
            tracked.ignored = True
            return
        cwd = payload.get("cwd")
        if isinstance(cwd, str) and cwd.strip():
            tracked.project = Path(cwd).name
        return

    if entry_type in ("turn_context", "token_usage_record"):
        model = payload.get("model")
        if isinstance(model, str) and model.strip():
            tracked.model = model.strip()
        if entry_type == "token_usage_record":
            usage = payload.get("usage")
            if isinstance(usage, dict):
                inp = _nonneg_int(usage.get("input_tokens"))
                if inp > 0:
                    tracked.context_tokens = inp
                    tracked.codex_record_ctx = True
        return

    ptype = payload.get("type")
    if entry_type == "event_msg":
        if ptype == "task_started":
            ctx_win = _nonneg_int(payload.get("model_context_window"))
            if ctx_win > 0:
                tracked.context_window = ctx_win
            tracked.state = "thinking"
            tracked.needs_input = False
            tracked.tool = ""
            tracked.input_call_id = ""
            tracked.async_question = ""
            if at is not None:
                tracked.updated = at
        elif ptype == "token_count":
            info = payload.get("info")
            if isinstance(info, dict):
                ctx_win = _nonneg_int(info.get("model_context_window"))
                if ctx_win > 0:
                    tracked.context_window = ctx_win
                last = info.get("last_token_usage")
                has_last_ctx = False
                if isinstance(last, dict):
                    inp = _nonneg_int(last.get("input_tokens"))
                    if inp > 0:
                        tracked.context_tokens = inp
                        has_last_ctx = True
                tot = info.get("total_token_usage")
                if isinstance(tot, dict):
                    tot_in = _nonneg_int(tot.get("input_tokens"))
                    tot_cached = _nonneg_int(tot.get("cached_input_tokens"))
                    if tot_in > 0:
                        if not has_last_ctx and tot_in > tracked.prompt_total and not tracked.codex_record_ctx:
                            tracked.context_tokens = None
                        tracked.prompt_total = tot_in
                        tracked.cache_read_total = min(tot_cached, tot_in)
                tracked.codex_record_ctx = False
        elif ptype == "task_complete":
            tracked.state = "waiting"
            tracked.input_call_id = ""
            msg = _clean_text(str(payload.get("last_agent_message") or ""))
            if msg and not (
                tracked.transcript
                and tracked.transcript[-1].role == "assistant"
                and tracked.transcript[-1].text == msg
            ):
                _append_transcript(tracked.transcript, TranscriptEntry(role="assistant", text=msg))
            if tracked.async_question:
                tracked.needs_input = True
                tracked.tool = "request_user_input_async"
                tracked.message = tracked.async_question
            else:
                tracked.needs_input = False
                tracked.tool = ""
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
            if name:
                _append_transcript(
                    tracked.transcript,
                    TranscriptEntry(role="tool", title=name, text=_summarize_codex_call(payload)),
                )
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
                    cleaned_user = _clean_text(text)
                    if cleaned_user:
                        _append_transcript(tracked.transcript, TranscriptEntry(role="user", text=cleaned_user))
                    if tracked.async_question:
                        tracked.async_question = ""
                        tracked.needs_input = False
                        tracked.tool = ""
                        tracked.state = "thinking"
                    if at is not None and not tracked.needs_input:
                        tracked.updated = at
            elif role == "assistant" and text:
                cleaned = _clean_text(text)
                if cleaned:
                    _append_transcript(tracked.transcript, TranscriptEntry(role="assistant", text=cleaned))
                    if not tracked.async_question:
                        tracked.message = cleaned
                        if at is not None and not tracked.needs_input:
                            tracked.updated = at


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
    candidates: list[_Transcript] = []
    child_counts: dict[str, int] = {}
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
        if tracked.parent_thread_id:
            child_counts[tracked.parent_thread_id] = child_counts.get(tracked.parent_thread_id, 0) + 1
            continue
        if tracked.ignored or not tracked.seen_any or now - tracked.updated > active:
            continue
        candidates.append(tracked)
    sessions = [
        AgentSession(
            agent=AGENT_CODEX,
            key=f"codex:{tracked.path}",
            project=tracked.project,
            title=tracked.title,
            state=tracked.state,
            needs_input=tracked.needs_input,
            tool=tracked.tool if tracked.state == "running" or tracked.needs_input else "",
            message=tracked.message,
            updated=tracked.updated,
            metrics=_build_metrics(
                tracked.model,
                tracked.context_tokens,
                tracked.context_window,
                tracked.prompt_total,
                tracked.cache_read_total,
            ),
            subagents=child_counts.get(tracked.thread_id, 0) if tracked.thread_id else 0,
            transcript=tuple(tracked.transcript),
        )
        for tracked in candidates
    ]
    for stale in list(known):
        if stale not in seen_paths:
            del known[stale]
    return sessions


def format_tokens(count: int) -> str:
    value = max(0, int(count))
    if value < 1000:
        return str(value)
    if value < 10_000:
        return f"{value / 1000:.1f}K"
    if value < 1_000_000:
        return f"{value / 1000:.0f}K"
    return f"{value / 1_000_000:.1f}M"


def short_model(model: str) -> str:
    name = model.strip()
    if not name:
        return ""
    if "/" in name:
        name = name.rsplit("/", 1)[-1]
    return _MODEL_DATE_RE.sub("", name)


def context_ratio(metrics: SessionMetrics) -> Optional[float]:
    if (
        metrics.context_tokens is None
        or metrics.context_window is None
        or metrics.context_tokens <= 0
        or metrics.context_window <= 0
        or metrics.context_tokens > metrics.context_window
    ):
        return None
    return metrics.context_tokens / metrics.context_window


def format_metrics(metrics: SessionMetrics) -> str:
    parts: list[str] = []
    if metrics.context_tokens is not None and metrics.context_tokens > 0:
        ratio = context_ratio(metrics)
        if ratio is not None:
            parts.append(f"ctx {format_tokens(metrics.context_tokens)} ({round(ratio * 100)}%)")
        else:
            parts.append(f"ctx {format_tokens(metrics.context_tokens)}")
    if metrics.cache_hit_rate is not None:
        parts.append(f"cache {round(metrics.cache_hit_rate * 100)}%")
    return " · ".join(parts)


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


def _status_for(session: AgentSession) -> str:
    if session.state == "waiting":
        return "需要确认" if session.needs_input else "等你回复"
    return f"运行 {session.tool}" if session.state == "running" and session.tool else "思考中"


def sort_sessions(sessions: list[AgentSession]) -> list[AgentSession]:
    """Sort all active sessions in reverse chronological order (most recently active first)."""
    return sorted(sessions, key=lambda session: (session.updated, session.key), reverse=True)


def _card_for(session: AgentSession, now: datetime) -> SessionCard:
    is_waiting = session.state == "waiting"
    return SessionCard(
        key=session.key,
        agent=session.agent,
        agent_short=AGENT_SHORT.get(session.agent, session.agent),
        project=session.project,
        title=session.title,
        state=session.state,
        status=_status_for(session),
        time_label=format_short_wait(now - session.updated) if is_waiting else f"{session.updated:%H:%M}",
        message=session.message,
        needs_input=session.needs_input,
        model=short_model(session.metrics.model),
        metrics_text=format_metrics(session.metrics),
        context_ratio=context_ratio(session.metrics),
        subagents=session.subagents,
        transcript=session.transcript,
    )


def _overflow_for(session: AgentSession, now: datetime) -> OverflowItem:
    is_waiting = session.state == "waiting"
    return OverflowItem(
        key=session.key,
        agent=AGENT_SHORT.get(session.agent, session.agent),
        agent_kind=session.agent,
        project=session.project,
        status=_status_for(session),
        waiting=is_waiting,
        summary=_line(session.message or session.title),
        right=format_short_wait(now - session.updated) if is_waiting else f"{session.updated:%H:%M}",
    )


def build_board(sessions: list[AgentSession], now: datetime) -> Board:
    """Build the immutable screen state for the current poll."""
    ordered = sort_sessions(sessions)
    waiting_count = sum(1 for session in ordered if session.state == "waiting")
    working_count = len(ordered) - waiting_count
    cards = tuple(_card_for(session, now) for session in ordered[:MAX_CARDS])
    overflow = tuple(_overflow_for(session, now) for session in ordered[MAX_CARDS:])
    return Board(
        clock=f"{now:%H:%M}",
        waiting_count=waiting_count,
        working_count=working_count,
        cards=cards,
        overflow=overflow,
    )


def layout_rects(
    count: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    gap: int = 18,
) -> list[tuple[int, int, int, int]]:
    """Compute full-width vertical card rectangles for 0..3 desk-readable cards."""
    if count <= 0:
        return []
    if count == 1:
        return [(x0, y0, x1, y1)]
    height = y1 - y0
    if count == 2:
        top_h = int((height - gap) * 0.54)
        return [(x0, y0, x1, y0 + top_h), (x0, y0 + top_h + gap, x1, y1)]
    avail = height - 2 * gap
    h0 = int(avail * 0.37)
    h1 = (avail - h0) // 2
    y1_end = y0 + h0
    y2_start = y1_end + gap
    y2_end = y2_start + h1
    y3_start = y2_end + gap
    return [
        (x0, y0, x1, y1_end),
        (x0, y2_start, x1, y2_end),
        (x0, y3_start, x1, y1),
    ]


def send_flash_free(target, image, *, first: bool = False) -> bool:
    """Push image without flashing full redraws on partial/waveform firmware."""
    import pixer as _sdk

    if target.firmware == "stock":
        from common import send

        return send(target, image, clean=False)

    try:
        if first:
            update = target.send(image, waveform=_sdk.FAST)
        else:
            update = target.show(image, flash=False)
    except _sdk.PixerError as exc:
        print(f"not shown: {exc}", file=sys.stderr, flush=True)
        return False
    if update.kind == "none":
        return True
    where = f" at {tuple(update.region)}" if update.region else ""
    wf = f" (wf {update.waveform})" if update.waveform else ""
    print(f"{update.kind}{where}: {update.sent} bytes{wf}", flush=True)
    return True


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
        self.claude_known: dict[Path, _ClaudeTracked] = {}
        self.antigravity_known: dict[Path, _Transcript] = {}
        self.codex_known: dict[Path, _Transcript] = {}

    def poll(self, now: datetime) -> list[AgentSession]:
        return (
            poll_claude(self.claude_projects, self.claude_known, now, self.active)
            + poll_antigravity(self.antigravity, self.antigravity_known, now, self.active)
            + poll_codex(self.codex, self.codex_known, now, self.active)
        )


def _draw_pet(draw, agent: str, x: int, y: int, cell: int, body_fill: int, eye_fill: int) -> None:
    bitmap = PIXEL_PETS.get(agent)
    if not bitmap:
        return
    box_w, box_h = 14 * cell, 10 * cell
    cols, rows = len(bitmap[0]), len(bitmap)
    ox = x + (box_w - cols * cell) // 2
    oy = y + (box_h - rows * cell) // 2
    for row_idx, line in enumerate(bitmap):
        py = oy + row_idx * cell
        for col_idx, ch in enumerate(line):
            if ch == "#":
                fill = body_fill
            elif ch == "E":
                fill = eye_fill
            else:
                continue
            px = ox + col_idx * cell
            draw.rectangle((px, py, px + cell - 1, py + cell - 1), fill=fill)


@dataclass(frozen=True)
class _TranscriptBlock:
    entry_idx: int
    kind: str
    height: int
    gap: int
    lines: tuple[str, ...] = ()
    title: str = ""
    args: str = ""
    failed: bool = False
    font_size: int = 26
    line_h: int = 34
    fill: int = 0


def _draw_card_transcript(
    draw,
    card: SessionCard,
    x: int,
    top: int,
    bottom: int,
    width: int,
    get_font,
    *,
    spacious: bool,
) -> None:
    from pixer.draw import clip, wrap

    entries = list(card.transcript)
    if card.needs_input and card.message:
        if entries and entries[-1].role == "tool" and entries[-1].title in _ASK_TOOLS:
            entries[-1] = TranscriptEntry(role="assistant", text=card.message)
        elif not (entries and entries[-1].role == "assistant" and entries[-1].text == card.message):
            entries.append(TranscriptEntry(role="assistant", text=card.message))

    if not entries:
        fallback_msg = card.message or ("等待你的下一步指令" if card.state == "waiting" else "正在处理任务…")
        if card.title and card.title != fallback_msg:
            entries.append(TranscriptEntry(role="user", text=card.title))
        entries.append(TranscriptEntry(role="assistant", text=fallback_msg))

    latest_asst_idx = next(
        (i for i in range(len(entries) - 1, -1, -1) if entries[i].role == "assistant"),
        None,
    )

    if spacious:
        u_fs, u_lh, t_fs, t_lh, a_fs, a_lh, ao_fs, ao_lh = 36, 46, 34, 43, 44, 56, 36, 46
    else:
        u_fs, u_lh, t_fs, t_lh, a_fs, a_lh, ao_fs, ao_lh = 34, 43, 32, 40, 40, 50, 34, 43

    def make_block(
        idx: int,
        entry: TranscriptEntry,
        max_h: Optional[int] = None,
        expand: bool = False,
    ) -> _TranscriptBlock:
        if entry.role == "user":
            max_l = max(2, max_h // u_lh) if (expand and max_h is not None) else 2
            if max_h is not None and not expand:
                max_l = min(max_l, max(1, max_h // u_lh))
            lines = tuple(wrap(f"You: {entry.text}", get_font(u_fs), width, max_lines=max_l))
            return _TranscriptBlock(idx, "user", len(lines) * u_lh, 6, lines=lines, font_size=u_fs, line_h=u_lh, fill=64)
        if entry.role == "tool":
            return _TranscriptBlock(
                idx,
                "tool",
                t_lh,
                5,
                title=entry.title,
                args=entry.text,
                failed=entry.failed,
                font_size=t_fs,
                line_h=t_lh,
            )
        if idx == latest_asst_idx:
            fsize, lh, fill = a_fs, a_lh, 0
            default_max = 4 if (idx == len(entries) - 1 and card.state == "waiting") else 3
            max_l = max(1, max_h // lh) if (expand and max_h is not None) else default_max
        else:
            fsize, lh, fill = ao_fs, ao_lh, 48
            max_l = 2
        if max_h is not None and not expand:
            max_l = min(max_l, max(1, max_h // lh))
        lines = tuple(wrap(entry.text, get_font(fsize), width, max_lines=max_l))
        return _TranscriptBlock(idx, "assistant", len(lines) * lh, 7, lines=lines, font_size=fsize, line_h=lh, fill=fill)

    avail_h = max(40, bottom - top)
    chosen: list[_TranscriptBlock] = []
    used_h = 0
    for idx in range(len(entries) - 1, -1, -1):
        if idx == len(entries) - 1:
            blk = make_block(idx, entries[idx], max_h=avail_h)
            chosen.append(blk)
            used_h = blk.height
        else:
            blk = make_block(idx, entries[idx])
            needed = blk.height + blk.gap
            if used_h + needed <= avail_h:
                chosen.append(blk)
                used_h += needed
            else:
                break
    chosen.reverse()

    if not any(blk.kind == "user" for blk in chosen) and card.title and card.title != card.message:
        hdr_line = clip(f"You: {card.title}", get_font(u_fs), width)
        hdr_blk = _TranscriptBlock(-1, "user", u_lh, 6, lines=(hdr_line,), font_size=u_fs, line_h=u_lh, fill=80)
        while len(chosen) > 1 and used_h + hdr_blk.height + hdr_blk.gap > avail_h:
            dropped = chosen.pop(0)
            used_h -= dropped.height + dropped.gap
        if used_h + hdr_blk.height + hdr_blk.gap <= avail_h:
            chosen.insert(0, hdr_blk)
            used_h += hdr_blk.height + hdr_blk.gap

    # Fill leftover vertical space by expanding the newest visible user/assistant message if it was truncated
    leftover = avail_h - used_h
    expand_pos = next(
        (pos for pos in range(len(chosen) - 1, -1, -1) if chosen[pos].kind in ("user", "assistant") and chosen[pos].entry_idx >= 0),
        None,
    )
    if expand_pos is not None:
        blk = chosen[expand_pos]
        if leftover >= blk.line_h and blk.lines and blk.lines[-1].endswith("…"):
            expanded = make_block(blk.entry_idx, entries[blk.entry_idx], max_h=blk.height + leftover, expand=True)
            if expanded.height > blk.height:
                chosen[expand_pos] = expanded

    cur_y = top
    for blk in chosen:
        if blk.kind == "tool":
            tool_font = get_font(blk.font_size)
            prefix = "× " if blk.failed else "→ "
            head = f"{prefix}{blk.title}" if blk.title else prefix.strip()
            shown_head = clip(head, tool_font, width)
            draw.text((x, cur_y), shown_head, font=tool_font, fill=0)
            if blk.args and shown_head:
                head_w = int(tool_font.getlength(shown_head))
                rest_x = x + head_w + 14
                rest_w = (x + width) - rest_x
                if rest_w > 40:
                    draw.text((rest_x, cur_y), clip(blk.args, tool_font, rest_w), font=tool_font, fill=80)
            cur_y += blk.height + blk.gap
        else:
            block_font = get_font(blk.font_size)
            for line in blk.lines:
                draw.text((x, cur_y), line, font=block_font, fill=blk.fill)
                cur_y += blk.line_h
            cur_y += blk.gap


def _draw_card(
    draw,
    card: SessionCard,
    rect: tuple[int, int, int, int],
    get_font,
    *,
    primary: bool,
) -> None:
    from pixer.draw import clip

    x0, y0, x1, y1 = rect
    card_h = y1 - y0
    spacious = card_h >= 520

    shadow = 5 if primary else 4
    draw.rounded_rectangle((x0 + shadow, y0 + shadow, x1 + shadow, y1 + shadow), radius=16, fill=0 if primary else 96)
    draw.rounded_rectangle((x0, y0, x1, y1), radius=16, fill=255, outline=0, width=3 if primary else 2)

    header_h = 74 if spacious else 68
    header_y1 = y0 + header_h
    banner_fill = 0 if card.state == "waiting" else 48
    draw.rounded_rectangle((x0, y0, x1, header_y1), radius=16, fill=banner_fill)
    draw.rectangle((x0, header_y1 - 16, x1, header_y1), fill=banner_fill)
    banner_mid = (y0 + header_y1) // 2

    pet_cell = 4
    pet_w = 14 * pet_cell
    _draw_pet(draw, card.agent, x0 + 20, banner_mid - 20, cell=pet_cell, body_fill=255, eye_fill=banner_fill)

    banner_font = get_font(40 if spacious else 38)
    draw.text((x1 - 22, banner_mid), card.time_label, font=banner_font, fill=255, anchor="rm")
    time_w = int(banner_font.getlength(card.time_label))

    identity = f"{card.agent} · {card.project}" if card.project else card.agent
    banner_x = x0 + 20 + pet_w + 18
    banner_avail = (x1 - 22 - time_w - 20) - banner_x
    if banner_avail > 40:
        sep = " · "
        sep_w = int(banner_font.getlength(sep))
        id_w = int(banner_font.getlength(identity))
        id_budget = min(id_w, max(180, int(banner_avail * 0.55)))
        status_budget = max(120, banner_avail - id_budget - sep_w)
        shown_status = clip(card.status, banner_font, status_budget)
        status_w = int(banner_font.getlength(shown_status)) if shown_status else 0
        rem_w = max(0, banner_avail - (status_w + sep_w if shown_status else 0))
        shown_id = clip(identity, banner_font, rem_w)
        banner_text = f"{shown_status}{sep}{shown_id}" if (shown_status and shown_id) else (shown_id or shown_status)
        draw.text((banner_x, banner_mid), banner_text, font=banner_font, fill=255, anchor="lm")

    telemetry_parts: list[str] = []
    if card.model:
        telemetry_parts.append(card.model)
    if card.metrics_text:
        telemetry_parts.append(card.metrics_text)
    if card.subagents > 0:
        telemetry_parts.append(f"→ {card.subagents} 子任务")

    if telemetry_parts or card.context_ratio is not None:
        strip_h = 46 if spacious else 42
        strip_y1 = header_y1 + strip_h
        strip_mid = (header_y1 + strip_y1) // 2
        draw.rectangle((x0 + 2, header_y1, x1 - 2, strip_y1), fill=244)
        draw.line((x0 + 2, strip_y1, x1 - 2, strip_y1), fill=210, width=1)

        right_limit = x1 - 22
        if card.context_ratio is not None:
            bar_w, bar_h = (170 if spacious else 160), 14
            bar_x1 = x1 - 22
            bar_x0 = bar_x1 - bar_w
            bar_y0 = strip_mid - bar_h // 2
            draw.rectangle((bar_x0, bar_y0, bar_x1, bar_y0 + bar_h), fill=255, outline=0, width=2)
            ratio = min(1.0, max(0.0, card.context_ratio))
            fill_w = round((bar_w - 4) * ratio)
            if fill_w > 0:
                draw.rectangle((bar_x0 + 2, bar_y0 + 2, bar_x0 + 2 + fill_w - 1, bar_y0 + bar_h - 2), fill=0)
            right_limit = bar_x0 - 16

        if telemetry_parts:
            telemetry_font = get_font(28)
            telemetry_avail = right_limit - (x0 + 24)
            draw.text(
                (x0 + 24, strip_mid),
                clip(" · ".join(telemetry_parts), telemetry_font, telemetry_avail),
                font=telemetry_font,
                fill=48,
                anchor="lm",
            )
        body_top = strip_y1 + 10
    else:
        body_top = header_y1 + 12

    body_x = x0 + 24
    body_w = (x1 - 24) - body_x
    body_bottom = y1 - 12
    _draw_card_transcript(draw, card, body_x, body_top, body_bottom, body_w, get_font, spacious=spacious)
    draw.rounded_rectangle((x0, y0, x1, y1), radius=16, outline=0, width=3 if primary else 2)


def _draw_overflow_bar(draw, overflow: tuple[OverflowItem, ...], y0: int, y1: int, width: int, get_font) -> None:
    from pixer.draw import clip

    first = overflow[0]
    x0, x1 = MARGIN, width - MARGIN - 5
    mid = (y0 + y1) // 2
    draw.rounded_rectangle((x0, y0, x1, y1), radius=12, fill=244, outline=0, width=2)
    _draw_pet(draw, first.agent_kind or first.agent, x0 + 16, mid - 15, cell=3, body_fill=0, eye_fill=244)

    pill_x0 = x0 + 70
    pill_w = 160
    pill_fill = 0 if first.waiting else 64
    draw.rounded_rectangle((pill_x0, mid - 20, pill_x0 + pill_w, mid + 20), radius=8, fill=pill_fill)
    draw.text(
        (pill_x0 + pill_w // 2, mid),
        clip(first.status, get_font(26), pill_w - 14),
        font=get_font(26),
        fill=255,
        anchor="mm",
    )

    body_font = get_font(30)
    extra = len(overflow) - 1
    right_text = f"{first.right} · +{extra} 更多" if extra > 0 else first.right
    draw.text((x1 - 18, mid), right_text, font=body_font, fill=0, anchor="rm")
    right_w = int(body_font.getlength(right_text)) + 20

    label = f"{first.agent} · {first.project}" if first.project else first.agent
    text = f"{label}  {first.summary}" if first.summary else label
    tx = pill_x0 + pill_w + 18
    avail = (x1 - 18 - right_w) - tx
    if avail > 40:
        draw.text((tx, mid), clip(text, body_font, avail), font=body_font, fill=0, anchor="lm")


def render(args, board: Board):
    import common  # noqa: F401
    from pixer.draw import SIZE, canvas, font

    image, draw = canvas()
    width, height = SIZE
    font_path = getattr(args, "font", None)
    fonts: dict[int, object] = {}

    def get_font(size: int):
        cached = fonts.get(size)
        if cached is None:
            cached = font(size, font_path)
            fonts[size] = cached
        return cached

    header_mid = 50
    draw.text((MARGIN, header_mid), "Agent 看板", font=get_font(46), fill=0, anchor="lm")

    clock_font = get_font(40)
    draw.text((width - MARGIN, header_mid), board.clock, font=clock_font, fill=0, anchor="rm")
    clock_w = int(clock_font.getlength(board.clock))

    live_x1 = width - MARGIN - clock_w - 18
    live_x0 = live_x1 - 80
    draw.rounded_rectangle((live_x0, header_mid - 16, live_x1, header_mid + 16), radius=8, fill=0)
    draw.text(((live_x0 + live_x1) // 2, header_mid), "LIVE", font=get_font(21), fill=255, anchor="mm")

    total = board.waiting_count + board.working_count
    summary_text = (
        "空闲"
        if total == 0
        else f"{total} 个会话 · {board.waiting_count} 等你回复 · {board.working_count} 运行中"
    )
    draw.text((live_x0 - 22, header_mid), summary_text, font=get_font(32), fill=64, anchor="rm")
    draw.line((MARGIN, 94, width - MARGIN, 94), fill=0, width=3)

    if total == 0 or not board.cards:
        pet_cell = 4
        pet_w = 14 * pet_cell
        pet_gap = 40
        pets = (AGENT_CLAUDE, AGENT_ANTIGRAVITY, AGENT_CODEX)
        start_x = (width - (len(pets) * pet_w + (len(pets) - 1) * pet_gap)) // 2
        for i, agent_kind in enumerate(pets):
            _draw_pet(draw, agent_kind, start_x + i * (pet_w + pet_gap), height // 2 - 126, pet_cell, 80, 255)
        draw.text((width // 2, height // 2 - 16), "没有进行中的 Agent 会话", font=get_font(60), fill=64, anchor="mm")
        draw.text(
            (width // 2, height // 2 + 56),
            "监控 Claude Code · Antigravity · Codex",
            font=get_font(36),
            fill=112,
            anchor="mm",
        )
        return image

    grid_top = 110
    footer_h = 84
    grid_bottom = height - (24 + footer_h + 14) if board.overflow else height - 28
    gap = 16 if board.overflow else 18
    rects = layout_rects(len(board.cards), MARGIN, grid_top, width - MARGIN - 5, grid_bottom, gap=gap)
    for idx, (card, rect) in enumerate(zip(board.cards, rects)):
        _draw_card(draw, card, rect, get_font, primary=(idx == 0))

    if board.overflow:
        _draw_overflow_bar(draw, board.overflow, height - 24 - footer_h, height - 24, width, get_font)
    return image


def main() -> None:
    from common import frame, parser, preview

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
        if current != shown and send_flash_free(target, render(args, current), first=shown is None):
            shown = current
        time.sleep(2)


if __name__ == "__main__":
    main()
