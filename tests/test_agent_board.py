import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
sys.path.insert(0, str(EXAMPLES))
import agent_board as ab  # noqa: E402
import claude_sessions as cs  # noqa: E402

try:
    import PIL  # noqa: F401
except ImportError:
    PIL = None

CWD = "/work/PixerTool"


_NOW = datetime.now().replace(microsecond=0)
_BASE = _NOW - timedelta(minutes=5)


def iso(minute: int, second: int = 0) -> str:
    return (_BASE + timedelta(minutes=minute, seconds=second)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def local_dt(minute: int, second: int = 0) -> datetime:
    return datetime(2026, 12, 8, 10, minute, second)


def write_jsonl(path: Path, *entries: dict, tail: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write("".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in entries) + tail)


def claude_prompt(text: str, minute: int = 0) -> dict:
    return {
        "type": "user",
        "origin": {"kind": "human"},
        "message": {"content": text},
        "timestamp": iso(minute),
        "cwd": CWD,
    }


def claude_tool_use(call_id: str, name: str, given: dict, minute: int = 1) -> dict:
    return {
        "type": "assistant",
        "isSidechain": False,
        "message": {"content": [{"type": "tool_use", "id": call_id, "name": name, "input": given}]},
        "timestamp": iso(minute),
        "cwd": CWD,
    }


def claude_tool_result(call_id: str, minute: int = 2) -> dict:
    return {
        "type": "user",
        "message": {"content": [{"type": "tool_result", "tool_use_id": call_id, "content": "ok"}]},
        "timestamp": iso(minute),
        "cwd": CWD,
    }


def claude_reply(text: str, minute: int = 3) -> dict:
    return {
        "type": "assistant",
        "message": {"content": [{"type": "text", "text": text}]},
        "timestamp": iso(minute),
        "cwd": CWD,
    }


def claude_turn_end(minute: int = 4) -> dict:
    return {"type": "system", "subtype": "turn_duration", "durationMs": 800, "timestamp": iso(minute)}


class ClaudeAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.projects = Path(tmp.name) / "projects"
        self.projects.mkdir()
        self.known: dict = {}

    def _path(self, name: str) -> Path:
        return self.projects / "-work-PixerTool" / f"{name}.jsonl"

    def test_missing_root_returns_empty(self) -> None:
        self.assertEqual(ab.poll_claude(self.projects / "missing", {}, _NOW), [])

    def test_ask_user_question_and_exit_plan_mode(self) -> None:
        write_jsonl(
            self._path("ask"),
            claude_prompt("准备发版", minute=0),
            claude_tool_use("q1", "AskUserQuestion", {"questions": [{"question": "刷进固件吗？"}]}, minute=1),
        )
        write_jsonl(
            self._path("plan_plain"),
            claude_prompt("写个方案", minute=0),
            claude_tool_use("p1", "ExitPlanMode", {}, minute=2),
        )
        write_jsonl(
            self._path("plan_with_text"),
            claude_prompt("重构看板", minute=0),
            claude_reply("先拆 adapter 再写纯函数", minute=1),
            claude_tool_use("p2", "ExitPlanMode", {}, minute=2),
        )

        sessions = {Path(s.key.split(":", 1)[1]).stem: s for s in ab.poll_claude(self.projects, self.known, _NOW)}
        self.assertEqual(sessions["ask"].state, "waiting")
        self.assertTrue(sessions["ask"].needs_input)
        self.assertEqual(sessions["ask"].tool, "AskUserQuestion")
        self.assertEqual(sessions["ask"].message, "刷进固件吗？")
        self.assertEqual(sessions["ask"].project, "PixerTool")

        self.assertEqual(sessions["plan_plain"].state, "waiting")
        self.assertTrue(sessions["plan_plain"].needs_input)
        self.assertEqual(sessions["plan_plain"].message, "计划待批准")

        self.assertTrue(sessions["plan_with_text"].needs_input)
        self.assertEqual(sessions["plan_with_text"].message, "计划待批准：先拆 adapter 再写纯函数")

    def test_turn_duration_clears_needs_input_after_answered_question(self) -> None:
        write_jsonl(
            self._path("done"),
            claude_prompt("部署", minute=0),
            claude_tool_use("q1", "AskUserQuestion", {"questions": [{"question": "继续吗？"}]}, minute=1),
            claude_tool_result("q1", minute=2),
            claude_reply("已经部署完成。", minute=3),
            claude_turn_end(minute=4),
        )
        sessions = ab.poll_claude(self.projects, self.known, _NOW)
        self.assertEqual(len(sessions), 1)
        s = sessions[0]
        self.assertEqual(s.state, "waiting")
        self.assertFalse(s.needs_input)
        self.assertEqual(s.tool, "")
        self.assertEqual(s.message, "已经部署完成。")

    def test_running_tool_and_stale_transcript_filtered_without_mutating_cs_active(self) -> None:
        original_active = cs.ACTIVE
        write_jsonl(
            self._path("active"),
            claude_prompt("跑测试", minute=0),
            claude_tool_use("t1", "Bash", {"command": "pytest"}, minute=1),
        )
        stale_path = self._path("stale")
        write_jsonl(stale_path, claude_prompt("旧会话", minute=0), claude_turn_end(minute=1))
        old_ts = _NOW.timestamp() - 20 * 60
        os.utime(stale_path, (old_ts, old_ts))

        sessions = ab.poll_claude(self.projects, self.known, _NOW, active=timedelta(minutes=5))
        self.assertEqual(cs.ACTIVE, original_active)
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].state, "running")
        self.assertFalse(sessions[0].needs_input)
        self.assertEqual(sessions[0].tool, "Bash")

    def test_recently_touched_file_with_old_turn_is_excluded_and_markdown_is_cleaned(self) -> None:
        old_turn = (_NOW - timedelta(hours=3)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        stale_content = self._path("touched_old")
        write_jsonl(
            stale_content,
            {
                "type": "assistant",
                "isSidechain": False,
                "message": {"content": [{"type": "text", "text": "旧回复"}]},
                "timestamp": old_turn,
                "cwd": CWD,
            },
            {"type": "system", "subtype": "turn_duration", "durationMs": 500, "timestamp": old_turn},
        )
        fresh_md = self._path("fresh_md")
        write_jsonl(
            fresh_md,
            claude_prompt("看摘要", minute=0),
            claude_reply("## 结论 **通过** 见 `pixer_upload.py`", minute=1),
            claude_turn_end(minute=2),
        )
        sessions = ab.poll_claude(self.projects, self.known, _NOW, active=timedelta(minutes=15))
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].message, "结论 通过 见 pixer_upload.py")


class AntigravityAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.brain = Path(tmp.name) / "brain"
        self.brain.mkdir()
        self.known: dict = {}

    def _transcript(self, conv_id: str) -> Path:
        return self.brain / conv_id / ".system_generated" / "logs" / "transcript.jsonl"

    def test_missing_root_returns_empty(self) -> None:
        self.assertEqual(ab.poll_antigravity(self.brain / "missing", {}, _NOW), [])

    def test_top_level_lifecycle_and_ask_question(self) -> None:
        path = self._transcript("conv-main")
        write_jsonl(
            path,
            {
                "step_index": 0,
                "type": "USER_INPUT",
                "source": "USER",
                "content": "ctx\n<USER_REQUEST>构建 Agent 等待板</USER_REQUEST>",
                "created_at": iso(0),
            },
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "tool_calls": [{"name": "read_file", "args": {"Path": "/work/PixerTool/examples/common.py"}}],
                "created_at": iso(1),
            },
        )
        sessions = ab.poll_antigravity(self.brain, self.known, _NOW)
        self.assertEqual(len(sessions), 1)
        s = sessions[0]
        self.assertEqual(s.agent, "Antigravity")
        self.assertEqual(s.title, "构建 Agent 等待板")
        self.assertEqual(s.project, "PixerTool")
        self.assertEqual(s.state, "running")
        self.assertEqual(s.tool, "read_file")
        self.assertFalse(s.needs_input)

        # Tool completes -> thinking
        write_jsonl(path, {"step_index": 2, "type": "GENERIC", "status": "DONE", "created_at": iso(2)})
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual(s.state, "thinking")

        # Planner asks a question (JSON-encoded questions string) and GENERIC RUNNING does not clobber it
        write_jsonl(
            path,
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "tool_calls": [
                    {
                        "name": "ask_question",
                        "args": {"questions": json.dumps([{"question": "是否启用局部刷新？"}])},
                    }
                ],
                "created_at": iso(3),
            },
            {"step_index": 4, "type": "GENERIC", "status": "RUNNING", "created_at": iso(3, 5)},
        )
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual(s.state, "waiting")
        self.assertTrue(s.needs_input)
        self.assertEqual(s.tool, "ask_question")
        self.assertEqual(s.message, "是否启用局部刷新？")

        # User answers -> GENERIC DONE -> final reply DONE
        write_jsonl(
            path,
            {"step_index": 5, "type": "GENERIC", "status": "DONE", "created_at": iso(4)},
            {
                "step_index": 6,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "content": "### 完成\n已更新 [agent_board.py](file:///work/PixerTool/examples/agent_board.py)。",
                "created_at": iso(5),
            },
        )
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual(s.state, "waiting")
        self.assertFalse(s.needs_input)
        self.assertEqual(s.tool, "")
        self.assertEqual(s.message, "完成\n已更新 agent_board.py。")

    def test_subagent_transcripts_are_skipped(self) -> None:
        write_jsonl(
            self._transcript("sub-sys"),
            {"step_index": 0, "type": "SYSTEM_MESSAGE", "source": "SYSTEM", "content": "worker task", "created_at": iso(0)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "content": "done", "created_at": iso(1)},
        )
        write_jsonl(
            self._transcript("sub-src"),
            {"step_index": 0, "type": "GENERIC", "source": "SYSTEM", "content": "internal", "created_at": iso(0)},
        )
        self.assertEqual(ab.poll_antigravity(self.brain, self.known, _NOW), [])

    def test_incremental_partial_line_and_truncation(self) -> None:
        path = self._transcript("conv-inc")
        first = {"step_index": 0, "type": "USER_INPUT", "source": "USER", "content": "开始", "created_at": iso(0)}
        second = {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "content": "完成了", "created_at": iso(1)}
        encoded = json.dumps(second, ensure_ascii=False)
        write_jsonl(path, first, tail=encoded[:25])
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual(s.state, "thinking")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(encoded[25:] + "\n")
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual(s.state, "waiting")
        self.assertEqual(s.message, "完成了")

        # Rewritten shorter is re-read cleanly
        path.write_text(json.dumps({"step_index": 0, "type": "USER_INPUT", "source": "USER", "content": "重来", "created_at": iso(2)}) + "\n", encoding="utf-8")
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual(s.title, "重来")
        self.assertEqual(s.state, "thinking")

    def test_parallel_ask_question_and_error_or_canceled_tools(self) -> None:
        path = self._transcript("conv-par")
        write_jsonl(
            path,
            {"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "检查部署", "created_at": iso(0)},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "tool_calls": [
                    {"name": "run_command", "args": {"CommandLine": "git status"}},
                    {"name": "ask_question", "args": {"questions": [{"question": "是否合并 PR？"}]}},
                ],
                "created_at": iso(1),
            },
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "created_at": iso(1, 5)},
        )
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual(s.state, "waiting")
        self.assertTrue(s.needs_input)
        self.assertEqual(s.message, "是否合并 PR？")

        write_jsonl(path, {"step_index": 3, "type": "GENERIC", "status": "DONE", "created_at": iso(2)})
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual(s.state, "thinking")
        self.assertFalse(s.needs_input)

        write_jsonl(
            path,
            {
                "step_index": 4,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "tool_calls": [{"name": "run_command", "args": {"CommandLine": "make"}}],
                "created_at": iso(2, 10),
            },
            {"step_index": 5, "type": "GENERIC", "status": "ERROR", "created_at": iso(2, 20)},
        )
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual(s.state, "thinking")
        self.assertEqual(s.tool, "")

        write_jsonl(
            path,
            {
                "step_index": 6,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "tool_calls": [{"name": "run_command", "args": {"CommandLine": "sleep 60"}}],
                "created_at": iso(2, 30),
            },
            {"step_index": 7, "type": "GENERIC", "status": "CANCELED", "created_at": iso(2, 40)},
        )
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual(s.state, "waiting")
        self.assertEqual(s.tool, "")

    def test_large_transcript_header_tools_do_not_leak_into_tail_queue(self) -> None:
        path = self._transcript("conv-big")
        write_jsonl(
            path,
            {"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "大任务", "created_at": iso(0)},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "tool_calls": [{"name": "run_command", "args": {"Cwd": CWD, "CommandLine": "echo 1"}}],
                "created_at": iso(0, 10),
            },
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "content": "x" * 600, "created_at": iso(0, 20)},
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "tool_calls": [{"name": "ask_question", "args": {"questions": [{"question": "旧问题？"}]}}],
                "created_at": iso(1),
            },
            {"step_index": 4, "type": "GENERIC", "status": "DONE", "created_at": iso(2)},
        )
        original_tail = ab.TAIL
        ab.TAIL = 350
        self.addCleanup(setattr, ab, "TAIL", original_tail)
        s = ab.poll_antigravity(self.brain, {}, _NOW)[0]
        self.assertEqual(s.title, "大任务")
        self.assertEqual(s.project, "PixerTool")
        self.assertEqual(s.state, "thinking")
        self.assertFalse(s.needs_input)

    def test_large_transcript_header_timestamp_does_not_drop_active_session(self) -> None:
        path = self._transcript("conv-old-header")
        old_iso = (_NOW.astimezone() - timedelta(hours=3)).isoformat()
        write_jsonl(
            path,
            {"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "长会话", "created_at": old_iso},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "tool_calls": [{"name": "run_command", "args": {"Cwd": CWD}}],
                "created_at": old_iso,
            },
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "content": "x" * 600, "created_at": old_iso},
            {"step_index": 3, "type": "GENERIC", "status": "RUNNING"},
        )
        original_tail = ab.TAIL
        ab.TAIL = 200
        self.addCleanup(setattr, ab, "TAIL", original_tail)
        sessions = ab.poll_antigravity(self.brain, {}, _NOW)
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].title, "长会话")

    def test_parallel_antigravity_tool_completion_does_not_clear_pending_ask(self) -> None:
        path = self._transcript("conv-parallel-ask")
        write_jsonl(
            path,
            {"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "并行提问", "created_at": iso(0)},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "tool_calls": [
                    {"name": "ask_question", "args": {"questions": [{"question": "要继续吗？"}]}},
                    {"name": "read_file", "args": {"Path": f"{CWD}/README.md"}},
                ],
                "created_at": iso(1),
            },
            {"step_index": 2, "source": "MODEL", "type": "GENERIC", "status": "DONE",
             "created_at": iso(1, 5), "content": "File contents"},
        )
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual(s.state, "waiting")
        self.assertTrue(s.needs_input)
        self.assertEqual(s.tool, "ask_question")
        write_jsonl(
            path,
            {"step_index": 3, "source": "MODEL", "type": "GENERIC", "status": "DONE",
             "created_at": iso(2), "content": "A1: 继续"},
        )
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual((s.state, s.needs_input, s.tool), ("thinking", False, ""))


class CodexAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "sessions"
        self.root.mkdir()
        self.known: dict = {}

    def _path(self, name: str) -> Path:
        return self.root / "2026" / "12" / "08" / f"{name}.jsonl"

    def test_missing_root_returns_empty(self) -> None:
        self.assertEqual(ab.poll_codex(self.root / "missing", {}, _NOW), [])

    def test_codex_lifecycle_and_child_thread_skipped(self) -> None:
        main_path = self._path("main")
        child_path = self._path("child")
        write_jsonl(
            child_path,
            {"timestamp": iso(0), "type": "session_meta", "payload": {"cwd": CWD, "parent_thread_id": "parent-1"}},
            {"timestamp": iso(1), "type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "sub"}},
        )
        write_jsonl(
            main_path,
            {"timestamp": iso(0), "type": "session_meta", "payload": {"cwd": CWD}},
            {
                "timestamp": iso(0, 1),
                "type": "response_item",
                "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "# AGENTS.md\nrules"}]},
            },
            {
                "timestamp": iso(0, 2),
                "type": "response_item",
                "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "优化局部刷新"}]},
            },
            {"timestamp": iso(1), "type": "event_msg", "payload": {"type": "task_started"}},
            {
                "timestamp": iso(2),
                "type": "response_item",
                "payload": {"type": "function_call", "name": "exec_command", "call_id": "c1", "arguments": "{}"},
            },
        )
        sessions = ab.poll_codex(self.root, self.known, _NOW)
        self.assertEqual(len(sessions), 1)
        s = sessions[0]
        self.assertEqual(s.agent, "Codex")
        self.assertEqual(s.project, "PixerTool")
        self.assertEqual(s.title, "优化局部刷新")
        self.assertEqual(s.state, "running")
        self.assertEqual(s.tool, "exec_command")
        self.assertFalse(s.needs_input)

        # Tool output -> thinking, then request_user_input -> waiting + needs_input
        write_jsonl(
            main_path,
            {"timestamp": iso(2, 30), "type": "response_item", "payload": {"type": "function_call_output", "call_id": "c1"}},
            {
                "timestamp": iso(3),
                "type": "response_item",
                "payload": {
                    "type": "custom_tool_call",
                    "name": "request_user_input",
                    "call_id": "c2",
                    "input": json.dumps({"questions": [{"question": "要覆盖现有配置吗？"}]}),
                },
            },
        )
        s = ab.poll_codex(self.root, self.known, _NOW)[0]
        self.assertEqual(s.state, "waiting")
        self.assertTrue(s.needs_input)
        self.assertEqual(s.tool, "request_user_input")
        self.assertEqual(s.message, "要覆盖现有配置吗？")

        # Answered -> task_complete
        write_jsonl(
            main_path,
            {"timestamp": iso(4), "type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "c2"}},
            {
                "timestamp": iso(5),
                "type": "event_msg",
                "payload": {"type": "task_complete", "last_agent_message": "全部单元测试已通过。"},
            },
        )
        s = ab.poll_codex(self.root, self.known, _NOW)[0]
        self.assertEqual(s.state, "waiting")
        self.assertFalse(s.needs_input)
        self.assertEqual(s.tool, "")
        self.assertEqual(s.message, "全部单元测试已通过。")

    def test_async_user_input_and_large_transcript_original_title(self) -> None:
        path = self._path("async")
        write_jsonl(
            path,
            {"timestamp": iso(0), "type": "session_meta", "payload": {"cwd": CWD}},
            {
                "timestamp": iso(0, 1),
                "type": "response_item",
                "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "初始标题"}]},
            },
            {"timestamp": iso(1), "type": "event_msg", "payload": {"type": "task_started"}},
            {
                "timestamp": iso(2),
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "request_user_input_async",
                    "call_id": "call_async",
                    "arguments": json.dumps({"questions": [{"title": "采用哪种迁移方式？", "options": ["A", "B"]}]}, ensure_ascii=False),
                },
            },
            {
                "timestamp": iso(2, 5),
                "type": "response_item",
                "payload": {"type": "function_call_output", "call_id": "call_async", "output": '{"accepted":true}'},
            },
            {
                "timestamp": iso(2, 10),
                "type": "response_item",
                "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c_bg", "input": "ls"},
            },
            {
                "timestamp": iso(2, 20),
                "type": "event_msg",
                "payload": {"type": "task_complete", "last_agent_message": "后台检查已完成"},
            },
        )
        s = ab.poll_codex(self.root, self.known, _NOW)[0]
        self.assertEqual(s.state, "waiting")
        self.assertTrue(s.needs_input)
        self.assertEqual(s.message, "采用哪种迁移方式？")
        self.assertEqual(s.updated, ab._local(iso(2)))

        write_jsonl(
            path,
            {
                "timestamp": iso(3),
                "type": "response_item",
                "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "选方案 A"}]},
            },
        )
        s = ab.poll_codex(self.root, self.known, _NOW)[0]
        self.assertEqual(s.state, "thinking")
        self.assertFalse(s.needs_input)

        big = self._path("big")
        write_jsonl(
            big,
            {"timestamp": iso(0), "type": "session_meta", "payload": {"cwd": CWD}},
            {
                "timestamp": iso(0, 1),
                "type": "response_item",
                "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "最初的任务标题"}]},
            },
            {
                "timestamp": iso(1),
                "type": "response_item",
                "payload": {"type": "message", "role": "assistant", "content": [{"type": "text", "text": "x" * 600}]},
            },
            {"timestamp": iso(2), "type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "尾部完成"}},
        )
        original_tail = ab.TAIL
        ab.TAIL = 300
        self.addCleanup(setattr, ab, "TAIL", original_tail)
        fresh_known: dict = {}
        sessions = {Path(x.key.split(":", 1)[1]).stem: x for x in ab.poll_codex(self.root, fresh_known, _NOW)}
        self.assertEqual(sessions["big"].title, "最初的任务标题")
        self.assertEqual(sessions["big"].message, "尾部完成")

        big.unlink()
        ab.poll_codex(self.root, fresh_known, _NOW)
        self.assertNotIn(big, fresh_known)

    def test_turn_aborted_fallback_assistant_message_and_stale_filtered(self) -> None:
        active_path = self._path("aborted")
        write_jsonl(
            active_path,
            {"timestamp": iso(0), "type": "session_meta", "payload": {"cwd": CWD}},
            {"timestamp": iso(1), "type": "event_msg", "payload": {"type": "task_started"}},
            {
                "timestamp": iso(2),
                "type": "response_item",
                "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "先停在这里"}]},
            },
            {"timestamp": iso(3), "type": "event_msg", "payload": {"type": "turn_aborted"}},
        )
        stale_path = self._path("stale")
        write_jsonl(
            stale_path,
            {"timestamp": iso(0), "type": "session_meta", "payload": {"cwd": CWD}},
            {"timestamp": iso(1), "type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "old"}},
        )
        old_ts = _NOW.timestamp() - 30 * 60
        os.utime(stale_path, (old_ts, old_ts))

        sessions = ab.poll_codex(self.root, self.known, _NOW, active=timedelta(minutes=15))
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].state, "waiting")
        self.assertFalse(sessions[0].needs_input)
        self.assertEqual(sessions[0].message, "先停在这里")


class MonitorIntegrationTests(unittest.TestCase):
    def test_monitor_combines_all_three_adapters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            c_dir, a_dir, x_dir = base / "claude", base / "ag", base / "codex"
            write_jsonl(c_dir / "-work-PixerTool" / "c.jsonl", claude_prompt("c", minute=0), claude_turn_end(minute=1))
            write_jsonl(
                a_dir / "conv1" / ".system_generated" / "logs" / "transcript.jsonl",
                {"step_index": 0, "type": "USER_INPUT", "source": "USER", "content": "a", "created_at": iso(0)},
            )
            write_jsonl(
                x_dir / "2026" / "12" / "08" / "x.jsonl",
                {"timestamp": iso(0), "type": "session_meta", "payload": {"cwd": CWD}},
                {"timestamp": iso(1), "type": "event_msg", "payload": {"type": "task_started"}},
            )
            monitor = ab.Monitor(claude_projects=c_dir, antigravity=a_dir, codex=x_dir)
            sessions = monitor.poll(_NOW)
            self.assertEqual({s.agent for s in sessions}, {"Claude Code", "Antigravity", "Codex"})


class BoardLogicTests(unittest.TestCase):
    def _session(
        self,
        key: str,
        *,
        agent: str = "Claude Code",
        project: str = "PixerTool",
        title: str = "task",
        state: str = "waiting",
        needs_input: bool = False,
        tool: str = "",
        message: str = "hi",
        minute: int = 0,
    ) -> ab.AgentSession:
        return ab.AgentSession(
            agent=agent,
            key=key,
            project=project,
            title=title,
            state=state,
            needs_input=needs_input,
            tool=tool,
            message=message,
            updated=local_dt(minute),
        )

    def test_wait_formatting(self) -> None:
        self.assertEqual(ab.format_wait(timedelta(seconds=-5)), "刚刚")
        self.assertEqual(ab.format_wait(timedelta(seconds=59)), "刚刚")
        self.assertEqual(ab.format_wait(timedelta(minutes=7)), "已等 7 分钟")
        self.assertEqual(ab.format_wait(timedelta(hours=2)), "已等 2 小时")
        self.assertEqual(ab.format_wait(timedelta(hours=1, minutes=5)), "已等 1 小时 5 分")

        self.assertEqual(ab.format_short_wait(timedelta(seconds=30)), "刚刚")
        self.assertEqual(ab.format_short_wait(timedelta(minutes=3)), "已等 3m")
        self.assertEqual(ab.format_short_wait(timedelta(hours=1, minutes=5)), "已等 1h05m")

    def test_pick_hero_prioritizes_needs_input_then_longest_wait(self) -> None:
        self.assertIsNone(ab.pick_hero([]))
        working = [self._session("w1", state="running", tool="Bash"), self._session("w2", state="thinking")]
        self.assertIsNone(ab.pick_hero(working))

        older_plain = self._session("a", state="waiting", needs_input=False, minute=1)
        newer_ask = self._session("b", state="waiting", needs_input=True, minute=8)
        older_ask = self._session("c", state="waiting", needs_input=True, minute=4)

        self.assertEqual(ab.pick_hero([older_plain, newer_ask]), newer_ask)
        self.assertEqual(ab.pick_hero([older_plain, newer_ask, older_ask]), older_ask)
        self.assertEqual(ab.pick_hero([older_plain, self._session("z", state="waiting", minute=5)]), older_plain)

    def test_build_board_row_ordering_and_caps(self) -> None:
        now = local_dt(20)
        sessions = [
            self._session("hero", agent="Claude Code", state="waiting", needs_input=True, message="确认？", minute=10),
            self._session("wait_old", agent="Codex", state="waiting", needs_input=False, message="完成", minute=5),
            self._session("wait_new", agent="Antigravity", state="waiting", needs_input=False, message="请看", minute=15),
            self._session("run_z", agent="Codex", project="Beta", state="running", tool="exec_command", minute=19),
            self._session("run_a", agent="Antigravity", project="Alpha", state="thinking", minute=18),
        ]
        board = ab.build_board(sessions, now)
        self.assertEqual(board.clock, "10:20")
        self.assertEqual(board.waiting_count, 3)
        self.assertEqual(board.working_count, 2)
        self.assertIsNotNone(board.hero)
        assert board.hero is not None
        self.assertEqual(board.hero.key, "hero")
        self.assertEqual(board.hero.wait, "已等 10 分钟")
        self.assertEqual(board.hero.extra_waiting, 2)
        self.assertEqual([r.key for r in board.rows], ["wait_old", "wait_new", "run_a", "run_z"])
        self.assertTrue(board.rows[0].waiting)
        self.assertEqual(board.rows[0].right, "已等 15m")
        self.assertFalse(board.rows[2].waiting)
        self.assertEqual(board.rows[2].status, "思考中")
        self.assertEqual(board.rows[3].status, "运行 exec_command")

        # Caps: 7 with hero, 12 without hero
        many_working = [self._session(f"r{i:02d}", state="running", tool="Bash", minute=19) for i in range(15)]
        self.assertEqual(len(ab.build_board(many_working, now).rows), ab.MAX_ROWS_NO_HERO)
        with_hero = [self._session("h", state="waiting", minute=10)] + many_working
        self.assertEqual(len(ab.build_board(with_hero, now).rows), ab.MAX_ROWS_WITH_HERO)

    def test_needs_clean_transitions(self) -> None:
        empty_1000 = ab.build_board([], local_dt(0))
        empty_1001 = ab.build_board([], local_dt(1))
        work_a = ab.build_board([self._session("w1", state="thinking", minute=1)], local_dt(2))
        work_b = ab.build_board([self._session("w1", state="running", tool="Bash", minute=2)], local_dt(3))
        hero_a_t1 = ab.build_board([self._session("h1", state="waiting", minute=1)], local_dt(3))
        hero_a_t2 = ab.build_board([self._session("h1", state="waiting", minute=1)], local_dt(4))
        hero_b = ab.build_board([self._session("h2", state="waiting", minute=1)], local_dt(4))

        self.assertTrue(ab.needs_clean(None, empty_1000))
        self.assertFalse(ab.needs_clean(empty_1000, empty_1001))
        self.assertTrue(ab.needs_clean(empty_1001, work_a))
        self.assertFalse(ab.needs_clean(work_a, work_b))
        self.assertTrue(ab.needs_clean(work_b, hero_a_t1))
        self.assertFalse(ab.needs_clean(hero_a_t1, hero_a_t2))
        self.assertTrue(ab.needs_clean(hero_a_t2, hero_b))
        self.assertTrue(ab.needs_clean(hero_b, work_a))
        self.assertTrue(ab.needs_clean(work_a, empty_1001))


@unittest.skipIf(PIL is None, "the demos need Pillow")
class PreviewTests(unittest.TestCase):
    def test_preview_renders_empty_working_and_waiting_states(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            claude_dir = base / "claude"
            ag_dir = base / "antigravity"
            codex_dir = base / "codex"
            for d in (claude_dir, ag_dir, codex_dir):
                d.mkdir()

            cases = ("empty", "working", "waiting")
            for case in cases:
                if case == "working":
                    write_jsonl(
                        claude_dir / "-work-PixerTool" / "run.jsonl",
                        claude_prompt("跑回归测试", minute=0),
                        claude_tool_use("t1", "Bash", {"command": "python3 -m unittest"}, minute=1),
                    )
                elif case == "waiting":
                    write_jsonl(
                        ag_dir / "conv1" / ".system_generated" / "logs" / "transcript.jsonl",
                        {
                            "step_index": 0,
                            "type": "USER_INPUT",
                            "source": "USER",
                            "content": "<USER_REQUEST>检查设备状态</USER_REQUEST>",
                            "created_at": iso(0),
                        },
                        {
                            "step_index": 1,
                            "type": "PLANNER_RESPONSE",
                            "status": "DONE",
                            "tool_calls": [
                                {
                                    "name": "ask_question",
                                    "args": {
                                        "Path": "/work/PixerTool/examples/agent_board.py",
                                        "questions": [{"question": "确认要刷入局部刷新固件吗？"}],
                                    },
                                }
                            ],
                            "created_at": iso(1),
                        },
                    )
                    write_jsonl(
                        codex_dir / "2026" / "12" / "08" / "wait.jsonl",
                        {"timestamp": iso(0), "type": "session_meta", "payload": {"cwd": CWD}},
                        {
                            "timestamp": iso(2),
                            "type": "event_msg",
                            "payload": {"type": "task_complete", "last_agent_message": "修改已完成，请审阅。"},
                        },
                    )
                with self.subTest(case=case):
                    out = base / f"{case}.png"
                    subprocess.run(
                        [
                            sys.executable,
                            "agent_board.py",
                            "--preview",
                            str(out),
                            "--claude-projects",
                            str(claude_dir),
                            "--antigravity",
                            str(ag_dir),
                            "--codex",
                            str(codex_dir),
                        ],
                        cwd=EXAMPLES,
                        capture_output=True,
                        text=True,
                        check=True,
                    )
                    with Image.open(out) as image:
                        self.assertEqual(image.size, (1872, 1404))
                        self.assertEqual(image.convert("L").getextrema()[0], 0)

    def test_active_minutes_rejects_non_positive(self) -> None:
        result = subprocess.run(
            [sys.executable, str(EXAMPLES / "agent_board.py"), "--active-minutes", "0", "--preview", "unused.png"],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--active-minutes must be at least 1", result.stderr)


if __name__ == "__main__":
    unittest.main()
