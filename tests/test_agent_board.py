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


_BASE = datetime.now().replace(microsecond=0) - timedelta(minutes=5)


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
        self.assertEqual(ab.poll_claude(self.projects / "missing", {}, datetime.now()), [])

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

        sessions = {Path(s.key.split(":", 1)[1]).stem: s for s in ab.poll_claude(self.projects, self.known, datetime.now())}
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
        sessions = ab.poll_claude(self.projects, self.known, datetime.now())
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
        old_ts = time.time() - 20 * 60
        os.utime(stale_path, (old_ts, old_ts))

        sessions = ab.poll_claude(self.projects, self.known, datetime.now(), active=timedelta(minutes=5))
        self.assertEqual(cs.ACTIVE, original_active)
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].state, "running")
        self.assertFalse(sessions[0].needs_input)
        self.assertEqual(sessions[0].tool, "Bash")

    def test_recently_touched_file_with_old_turn_is_excluded_and_markdown_is_cleaned(self) -> None:
        old_turn = (datetime.now() - timedelta(hours=3)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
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
        sessions = ab.poll_claude(self.projects, self.known, datetime.now(), active=timedelta(minutes=15))
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].message, "结论 通过 见 pixer_upload.py")

    def test_telemetry_and_subagent_counting(self) -> None:
        session_path = self._path("telemetry")
        write_jsonl(
            session_path,
            claude_prompt("加 telemetry", minute=0),
            {
                "type": "assistant",
                "isSidechain": False,
                "message": {
                    "model": "claude-opus-5-5-20251101",
                    "usage": {
                        "input_tokens": 1000,
                        "cache_read_input_tokens": 8000,
                        "cache_creation_input_tokens": 1000,
                    },
                    "content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "pytest"}}],
                },
                "timestamp": iso(1),
                "cwd": CWD,
            },
            {
                "type": "assistant",
                "isSidechain": True,
                "message": {
                    "model": "sidechain-ignored",
                    "usage": {"input_tokens": 99999, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
                    "content": [{"type": "text", "text": "side"}],
                },
                "timestamp": iso(1, 5),
                "cwd": CWD,
            },
            claude_tool_result("t1", minute=2),
        )
        sub_dir = session_path.parent / session_path.stem / "subagents"
        write_jsonl(sub_dir / "agent-a.jsonl", {"type": "user", "timestamp": iso(1)})
        write_jsonl(sub_dir / "agent-b.jsonl", {"type": "user", "timestamp": iso(2)})
        stale_sub = sub_dir / "agent-old.jsonl"
        write_jsonl(stale_sub, {"type": "user", "timestamp": iso(0)})
        old_ts = time.time() - 30 * 60
        os.utime(stale_sub, (old_ts, old_ts))

        sessions = ab.poll_claude(self.projects, self.known, datetime.now(), active=timedelta(minutes=15))
        self.assertEqual(len(sessions), 1)
        s = sessions[0]
        self.assertEqual(s.metrics.model, "claude-opus-5-5-20251101")
        self.assertEqual(s.metrics.context_tokens, 10000)
        self.assertIsNone(s.metrics.context_window)
        self.assertAlmostEqual(s.metrics.cache_hit_rate or 0.0, 0.8, places=4)
        self.assertEqual(s.subagents, 2)

        # Duplicate message.id blocks are deduplicated, and <synthetic> never clobbers model
        dup_path = self._path("dedup")
        write_jsonl(
            dup_path,
            claude_prompt("去重测试", minute=0),
            {
                "type": "assistant",
                "isSidechain": False,
                "message": {
                    "id": "msg_1",
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 100, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
                    "content": [{"type": "thinking", "thinking": "..."}],
                },
                "timestamp": iso(1),
                "cwd": CWD,
            },
            {
                "type": "assistant",
                "isSidechain": False,
                "message": {
                    "id": "msg_1",
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 100, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
                    "content": [{"type": "text", "text": "ok"}],
                },
                "timestamp": iso(1, 5),
                "cwd": CWD,
            },
            {
                "type": "assistant",
                "isSidechain": False,
                "message": {
                    "id": "msg_2",
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 0, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 0},
                    "content": [{"type": "text", "text": "done"}],
                },
                "timestamp": iso(2),
                "cwd": CWD,
            },
            {
                "type": "assistant",
                "isSidechain": False,
                "message": {"id": "msg_err", "model": "<synthetic>", "usage": {"input_tokens": 0}, "content": []},
                "timestamp": iso(2, 5),
                "cwd": CWD,
            },
        )
        dedup = {Path(x.key.split(":", 1)[1]).stem: x for x in ab.poll_claude(self.projects, self.known, datetime.now())}["dedup"]
        self.assertEqual(dedup.metrics.model, "claude-opus-5-5")
        self.assertAlmostEqual(dedup.metrics.cache_hit_rate or 0.0, 0.5, places=4)

        # Incremental second turn accumulates cache rate and updates latest context_tokens
        write_jsonl(
            session_path,
            {
                "type": "assistant",
                "isSidechain": False,
                "message": {
                    "model": "claude-opus-5-5-20251101",
                    "usage": {
                        "input_tokens": 500,
                        "cache_read_input_tokens": 19500,
                        "cache_creation_input_tokens": 0,
                    },
                    "content": [{"type": "text", "text": "完成"}],
                },
                "timestamp": iso(3),
                "cwd": CWD,
            },
            claude_turn_end(minute=4),
        )
        s = {
            Path(x.key.split(":", 1)[1]).stem: x
            for x in ab.poll_claude(self.projects, self.known, datetime.now(), active=timedelta(minutes=15))
        }["telemetry"]
        self.assertEqual(s.metrics.context_tokens, 20000)
        self.assertAlmostEqual(s.metrics.cache_hit_rate or 0.0, 27500 / 30000, places=4)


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
        self.assertEqual(ab.poll_antigravity(self.brain / "missing", {}, datetime.now()), [])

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
        sessions = ab.poll_antigravity(self.brain, self.known, datetime.now())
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
        s = ab.poll_antigravity(self.brain, self.known, datetime.now())[0]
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
        s = ab.poll_antigravity(self.brain, self.known, datetime.now())[0]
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
        s = ab.poll_antigravity(self.brain, self.known, datetime.now())[0]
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
        self.assertEqual(ab.poll_antigravity(self.brain, self.known, datetime.now()), [])

    def test_incremental_partial_line_and_truncation(self) -> None:
        path = self._transcript("conv-inc")
        first = {"step_index": 0, "type": "USER_INPUT", "source": "USER", "content": "开始", "created_at": iso(0)}
        second = {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "content": "完成了", "created_at": iso(1)}
        encoded = json.dumps(second, ensure_ascii=False)
        write_jsonl(path, first, tail=encoded[:25])
        s = ab.poll_antigravity(self.brain, self.known, datetime.now())[0]
        self.assertEqual(s.state, "thinking")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(encoded[25:] + "\n")
        s = ab.poll_antigravity(self.brain, self.known, datetime.now())[0]
        self.assertEqual(s.state, "waiting")
        self.assertEqual(s.message, "完成了")

        # Rewritten shorter is re-read cleanly
        path.write_text(json.dumps({"step_index": 0, "type": "USER_INPUT", "source": "USER", "content": "重来", "created_at": iso(2)}) + "\n", encoding="utf-8")
        s = ab.poll_antigravity(self.brain, self.known, datetime.now())[0]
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
        s = ab.poll_antigravity(self.brain, self.known, datetime.now())[0]
        self.assertEqual(s.state, "waiting")
        self.assertTrue(s.needs_input)
        self.assertEqual(s.message, "是否合并 PR？")

        write_jsonl(path, {"step_index": 3, "type": "GENERIC", "status": "DONE", "created_at": iso(2)})
        s = ab.poll_antigravity(self.brain, self.known, datetime.now())[0]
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
        s = ab.poll_antigravity(self.brain, self.known, datetime.now())[0]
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
        s = ab.poll_antigravity(self.brain, self.known, datetime.now())[0]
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
        s = ab.poll_antigravity(self.brain, {}, datetime.now())[0]
        self.assertEqual(s.title, "大任务")
        self.assertEqual(s.project, "PixerTool")
        self.assertEqual(s.state, "thinking")
        self.assertFalse(s.needs_input)

    def test_telemetry_extraction_and_tail_reset(self) -> None:
        path = self._transcript("conv-metrics")
        write_jsonl(
            path,
            {"step_index": 0, "type": "USER_INPUT", "source": "USER", "content": "分析性能", "created_at": iso(0)},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "model": "gemini-4-neon-high",
                "input_tokens": 2000,
                "cache_read_tokens": 8000,
                "tool_calls": [{"name": "read_file", "args": {"Path": "/work/PixerTool/pixer_upload.py"}}],
                "created_at": iso(1),
            },
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "created_at": iso(1, 30)},
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "model": "gemini-4-neon-high",
                "input_tokens": 1000,
                "cache_read_tokens": 19000,
                "content": "分析完成",
                "created_at": iso(2),
            },
        )
        s = ab.poll_antigravity(self.brain, self.known, datetime.now())[0]
        self.assertEqual(s.metrics.model, "gemini-4-neon-high")
        self.assertEqual(s.metrics.context_tokens, 20000)
        self.assertAlmostEqual(s.metrics.cache_hit_rate or 0.0, 27000 / 30000, places=4)

        # Revised DONE for same step_index replaces prior usage instead of double-counting
        rev = self._transcript("conv-rev")
        write_jsonl(
            rev,
            {"step_index": 0, "type": "USER_INPUT", "source": "USER", "content": "修订", "created_at": iso(0)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "input_tokens": 1000, "cache_read_tokens": 2000, "created_at": iso(1)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "input_tokens": 1000, "cache_read_tokens": 4000, "content": "ok", "created_at": iso(2)},
        )
        rev_s = {Path(x.key.split(":", 1)[1]).parents[2].name: x for x in ab.poll_antigravity(self.brain, self.known, datetime.now())}["conv-rev"]
        self.assertEqual(rev_s.metrics.context_tokens, 5000)
        self.assertAlmostEqual(rev_s.metrics.cache_hit_rate or 0.0, 0.8, places=4)

        big = self._transcript("conv-metrics-big")
        write_jsonl(
            big,
            {"step_index": 0, "type": "USER_INPUT", "source": "USER", "content": "大文件", "created_at": iso(0)},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "model": "gemini-4-neon-high",
                "input_tokens": 50000,
                "cache_read_tokens": 0,
                "tool_calls": [{"name": "read_file", "args": {"Path": "/work/PixerTool/README.md"}}],
                "created_at": iso(0, 10),
            },
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "content": "y" * 600, "created_at": iso(0, 20)},
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "input_tokens": 1000,
                "cache_read_tokens": 9000,
                "content": "尾部结论",
                "created_at": iso(2),
            },
        )
        original_tail = ab.TAIL
        ab.TAIL = 300
        self.addCleanup(setattr, ab, "TAIL", original_tail)
        sessions = {Path(x.key.split(":", 1)[1]).parents[2].name: x for x in ab.poll_antigravity(self.brain, {}, datetime.now())}
        b = sessions["conv-metrics-big"]
        self.assertEqual(b.metrics.model, "gemini-4-neon-high")
        self.assertEqual(b.metrics.context_tokens, 10000)
        self.assertAlmostEqual(b.metrics.cache_hit_rate or 0.0, 0.9, places=4)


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
        self.assertEqual(ab.poll_codex(self.root / "missing", {}, datetime.now()), [])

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
        sessions = ab.poll_codex(self.root, self.known, datetime.now())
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
        s = ab.poll_codex(self.root, self.known, datetime.now())[0]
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
        s = ab.poll_codex(self.root, self.known, datetime.now())[0]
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
        s = ab.poll_codex(self.root, self.known, datetime.now())[0]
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
        s = ab.poll_codex(self.root, self.known, datetime.now())[0]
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
        sessions = {Path(x.key.split(":", 1)[1]).stem: x for x in ab.poll_codex(self.root, fresh_known, datetime.now())}
        self.assertEqual(sessions["big"].title, "最初的任务标题")
        self.assertEqual(sessions["big"].message, "尾部完成")

        big.unlink()
        ab.poll_codex(self.root, fresh_known, datetime.now())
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
        old_ts = time.time() - 30 * 60
        os.utime(stale_path, (old_ts, old_ts))

        sessions = ab.poll_codex(self.root, self.known, datetime.now(), active=timedelta(minutes=15))
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].state, "waiting")
        self.assertFalse(sessions[0].needs_input)
        self.assertEqual(sessions[0].message, "先停在这里")

    def test_telemetry_and_child_subagents_counting(self) -> None:
        parent_path = self._path("z_parent")
        child_a = self._path("a_child1")
        child_b = self._path("m_child2")
        stale_child = self._path("b_child_old")

        write_jsonl(
            child_a,
            {"timestamp": iso(0), "type": "session_meta", "payload": {"id": "c-1", "parent_thread_id": "parent-42", "cwd": CWD}},
        )
        write_jsonl(
            child_b,
            {"timestamp": iso(1), "type": "session_meta", "payload": {"id": "c-2", "parent_thread_id": "parent-42", "cwd": CWD}},
        )
        write_jsonl(
            stale_child,
            {"timestamp": iso(0), "type": "session_meta", "payload": {"id": "c-old", "parent_thread_id": "parent-42", "cwd": CWD}},
        )
        old_ts = time.time() - 30 * 60
        os.utime(stale_child, (old_ts, old_ts))

        write_jsonl(
            parent_path,
            {"timestamp": iso(0), "type": "session_meta", "payload": {"id": "parent-42", "cwd": CWD}},
            {"timestamp": iso(0, 1), "type": "turn_context", "payload": {"model": "gpt-6.2-sol"}},
            {"timestamp": iso(1), "type": "event_msg", "payload": {"type": "task_started", "model_context_window": 200000}},
            {
                "timestamp": iso(1, 30),
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "model_context_window": 200000,
                        "last_token_usage": {"input_tokens": 182000},
                        "total_token_usage": {"input_tokens": 400000, "cached_input_tokens": 376000},
                    },
                },
            },
            {"timestamp": iso(2), "type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "准备好了"}},
        )

        # Two consecutive polls verify incremental known cache keeps child counts
        for _ in range(2):
            sessions = ab.poll_codex(self.root, self.known, datetime.now(), active=timedelta(minutes=15))
            self.assertEqual(len(sessions), 1)
            s = sessions[0]
            self.assertEqual(s.metrics.model, "gpt-6.2-sol")
            self.assertEqual(s.metrics.context_tokens, 182000)
            self.assertEqual(s.metrics.context_window, 200000)
            self.assertAlmostEqual(s.metrics.cache_hit_rate or 0.0, 0.94, places=4)
            self.assertEqual(s.subagents, 2)

        # Nested source.subagent.thread_spawn.parent_thread_id counts as child and is excluded
        nested_child = self._path("n_child3")
        write_jsonl(
            nested_child,
            {
                "timestamp": iso(2),
                "type": "session_meta",
                "payload": {
                    "id": "c-3",
                    "cwd": CWD,
                    "source": {"subagent": {"thread_spawn": {"parent_thread_id": "parent-42", "depth": 1}}},
                },
            },
        )
        # Advancing total_token_usage without last_token_usage clears stale context_tokens
        write_jsonl(
            parent_path,
            {
                "timestamp": iso(2, 10),
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {"total_token_usage": {"input_tokens": 450000, "cached_input_tokens": 405000}},
                },
            },
        )
        sessions = ab.poll_codex(self.root, self.known, datetime.now(), active=timedelta(minutes=15))
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].subagents, 3)
        self.assertIsNone(sessions[0].metrics.context_tokens)
        self.assertAlmostEqual(sessions[0].metrics.cache_hit_rate or 0.0, 0.9, places=4)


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
            sessions = monitor.poll(datetime.now())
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
        metrics: ab.SessionMetrics = ab.SessionMetrics(),
        subagents: int = 0,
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
            metrics=metrics,
            subagents=subagents,
        )

    def test_formatting_helpers(self) -> None:
        self.assertEqual(ab.format_tokens(0), "0")
        self.assertEqual(ab.format_tokens(999), "999")
        self.assertEqual(ab.format_tokens(1200), "1.2K")
        self.assertEqual(ab.format_tokens(9500), "9.5K")
        self.assertEqual(ab.format_tokens(10_000), "10K")
        self.assertEqual(ab.format_tokens(182_000), "182K")
        self.assertEqual(ab.format_tokens(1_200_000), "1.2M")

        self.assertEqual(ab.short_model("claude-opus-5-5-20251101"), "claude-opus-5-5")
        self.assertEqual(ab.short_model("gpt-5-2025-11-01"), "gpt-5")
        self.assertEqual(ab.short_model("models/gemini-4-neon-high"), "gemini-4-neon-high")
        self.assertEqual(ab.short_model("gpt-6.2-sol"), "gpt-6.2-sol")
        self.assertEqual(ab.short_model("   "), "")

        full = ab.SessionMetrics(model="gpt-6.2-sol", context_tokens=182_000, context_window=200_000, cache_hit_rate=0.94)
        self.assertAlmostEqual(ab.context_ratio(full) or 0.0, 0.91, places=4)
        self.assertEqual(ab.format_metrics(full), "ctx 182K (91%) · cache 94%")

        no_window = ab.SessionMetrics(context_tokens=45_000, cache_hit_rate=0.8)
        self.assertIsNone(ab.context_ratio(no_window))
        self.assertEqual(ab.format_metrics(no_window), "ctx 45K · cache 80%")

        over_window = ab.SessionMetrics(context_tokens=250_000, context_window=200_000)
        self.assertIsNone(ab.context_ratio(over_window))
        self.assertEqual(ab.format_metrics(over_window), "ctx 250K")

        cache_only = ab.SessionMetrics(cache_hit_rate=0.5)
        self.assertEqual(ab.format_metrics(cache_only), "cache 50%")
        self.assertEqual(ab.format_metrics(ab.SessionMetrics()), "")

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
        hero_metrics = ab.SessionMetrics(
            model="claude-opus-5-5-20251101",
            context_tokens=182_000,
            context_window=200_000,
            cache_hit_rate=0.94,
        )
        row_metrics = ab.SessionMetrics(
            model="gpt-6.2-sol",
            context_tokens=45_000,
            cache_hit_rate=0.88,
        )
        sessions = [
            self._session(
                "hero",
                agent="Claude Code",
                state="waiting",
                needs_input=True,
                message="确认？",
                minute=10,
                metrics=hero_metrics,
                subagents=3,
            ),
            self._session(
                "wait_old",
                agent="Codex",
                state="waiting",
                needs_input=False,
                message="完成",
                minute=5,
                metrics=row_metrics,
                subagents=1,
            ),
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
        self.assertEqual(board.hero.model, "claude-opus-5-5")
        self.assertEqual(board.hero.metrics_text, "ctx 182K (91%) · cache 94%")
        self.assertAlmostEqual(board.hero.context_ratio or 0.0, 0.91, places=4)
        self.assertEqual(board.hero.subagents, 3)
        self.assertEqual([r.key for r in board.rows], ["wait_old", "wait_new", "run_a", "run_z"])
        self.assertTrue(board.rows[0].waiting)
        self.assertEqual(board.rows[0].agent_kind, ab.AGENT_CODEX)
        self.assertEqual(board.rows[0].model, "gpt-6.2-sol")
        self.assertEqual(board.rows[0].metrics_text, "ctx 45K · cache 88%")
        self.assertEqual(board.rows[0].subagents, 1)
        self.assertEqual(board.rows[0].right, "已等 15m")
        self.assertFalse(board.rows[2].waiting)
        self.assertEqual(board.rows[2].agent_kind, ab.AGENT_ANTIGRAVITY)
        self.assertEqual(board.rows[2].status, "思考中")
        self.assertEqual(board.rows[3].status, "运行 exec_command")

        # Caps: 5 with hero, 8 without hero
        self.assertEqual(ab.MAX_ROWS_WITH_HERO, 5)
        self.assertEqual(ab.MAX_ROWS_NO_HERO, 8)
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
                    claude_run = claude_dir / "-work-PixerTool" / "run.jsonl"
                    write_jsonl(
                        claude_run,
                        claude_prompt("跑回归测试", minute=0),
                        {
                            "type": "assistant",
                            "isSidechain": False,
                            "message": {
                                "model": "claude-opus-5-5-20251101",
                                "usage": {
                                    "input_tokens": 2000,
                                    "cache_read_input_tokens": 48000,
                                    "cache_creation_input_tokens": 0,
                                },
                                "content": [
                                    {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "python3 -m unittest"}}
                                ],
                            },
                            "timestamp": iso(1),
                            "cwd": CWD,
                        },
                    )
                    write_jsonl(claude_run.parent / "run" / "subagents" / "sub1.jsonl", {"type": "user", "timestamp": iso(1)})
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
                            "model": "gemini-4-neon-high",
                            "input_tokens": 3000,
                            "cache_read_tokens": 57000,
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
                        {"timestamp": iso(0), "type": "session_meta", "payload": {"id": "p1", "cwd": CWD}},
                        {"timestamp": iso(0, 1), "type": "turn_context", "payload": {"model": "gpt-6.2-sol"}},
                        {"timestamp": iso(0, 2), "type": "event_msg", "payload": {"type": "task_started", "model_context_window": 200000}},
                        {
                            "timestamp": iso(1, 5),
                            "type": "event_msg",
                            "payload": {
                                "type": "token_count",
                                "info": {
                                    "model_context_window": 200000,
                                    "last_token_usage": {"input_tokens": 182000},
                                    "total_token_usage": {"input_tokens": 300000, "cached_input_tokens": 282000},
                                },
                            },
                        },
                        {
                            "timestamp": iso(2),
                            "type": "event_msg",
                            "payload": {"type": "task_complete", "last_agent_message": "修改已完成，请审阅。"},
                        },
                    )
                    write_jsonl(
                        codex_dir / "2026" / "12" / "08" / "child1.jsonl",
                        {"timestamp": iso(1), "type": "session_meta", "payload": {"id": "c1", "parent_thread_id": "p1", "cwd": CWD}},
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
                        self.assertEqual(image.mode, "L")
                        extrema = image.getextrema()
                        self.assertLess(extrema[0], extrema[1])

    def test_render_hero_with_progress_bar_and_all_pets(self) -> None:
        args = type("Args", (), {"font": None})()
        hero_metrics = ab.SessionMetrics(
            model="gpt-6.2-sol",
            context_tokens=182_000,
            context_window=200_000,
            cache_hit_rate=0.94,
        )
        sessions = [
            ab.AgentSession(
                agent=ab.AGENT_CODEX,
                key="codex:hero",
                project="PixerTool",
                title="升级 Agent 看板",
                state="waiting",
                needs_input=True,
                tool="request_user_input",
                message="确认合并 elink-ai 风格布局与像素宠物吗？",
                updated=local_dt(5),
                metrics=hero_metrics,
                subagents=2,
            ),
            ab.AgentSession(
                agent=ab.AGENT_CLAUDE,
                key="claude:row",
                project="PixerTool",
                title="编写单元测试",
                state="waiting",
                needs_input=False,
                tool="",
                message="26 项测试全部通过",
                updated=local_dt(8),
                metrics=ab.SessionMetrics(model="claude-opus-5-5-20251101", context_tokens=64_000, cache_hit_rate=0.91),
                subagents=1,
            ),
            ab.AgentSession(
                agent=ab.AGENT_ANTIGRAVITY,
                key="ag:row",
                project="PixerTool",
                title="渲染预览",
                state="running",
                tool="run_command",
                needs_input=False,
                message="",
                updated=local_dt(14),
                metrics=ab.SessionMetrics(model="gemini-4-neon-high", context_tokens=42_000, cache_hit_rate=0.85),
                subagents=0,
            ),
        ]
        board = ab.build_board(sessions, local_dt(15))
        image = ab.render(args, board)
        self.assertEqual(image.size, (1872, 1404))
        self.assertEqual(image.mode, "L")
        # Progress bar region inside hero telemetry strip should contain black fill pixels
        strip_crop = image.crop((1500, 250, 1780, 290))
        self.assertEqual(strip_crop.getextrema()[0], 0)


if __name__ == "__main__":
    unittest.main()
