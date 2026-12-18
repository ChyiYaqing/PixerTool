import json
import os
import subprocess
import sys
import tempfile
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
        old_ts = _NOW.timestamp() - 30 * 60
        os.utime(stale_sub, (old_ts, old_ts))

        sessions = ab.poll_claude(self.projects, self.known, _NOW, active=timedelta(minutes=15))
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
        dedup = {Path(x.key.split(":", 1)[1]).stem: x for x in ab.poll_claude(self.projects, self.known, _NOW)}["dedup"]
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
            for x in ab.poll_claude(self.projects, self.known, _NOW, active=timedelta(minutes=15))
        }["telemetry"]
        self.assertEqual(s.metrics.context_tokens, 20000)
        self.assertAlmostEqual(s.metrics.cache_hit_rate or 0.0, 27500 / 30000, places=4)

    def test_transcript_extraction_and_failed_tool(self) -> None:
        path = self._path("transcript")
        write_jsonl(
            path,
            claude_prompt("修复排序逻辑", minute=0),
            claude_tool_use("t1", "Read", {"file_path": f"{CWD}/examples/agent_board.py"}, minute=1),
            claude_tool_result("t1", minute=1),
            claude_tool_use("t2", "Bash", {"command": "python3 -m unittest"}, minute=2),
            {
                "type": "user",
                "message": {"content": [{"type": "tool_result", "tool_use_id": "t2", "content": "fail", "is_error": True}]},
                "timestamp": iso(2, 10),
                "cwd": CWD,
            },
            claude_reply("定位到 **排序** 问题，已修复。", minute=3),
            claude_turn_end(minute=4),
        )
        sessions = ab.poll_claude(self.projects, self.known, _NOW)
        self.assertEqual(len(sessions), 1)
        tr = sessions[0].transcript
        self.assertEqual(
            tr,
            (
                ab.TranscriptEntry(role="user", text="修复排序逻辑"),
                ab.TranscriptEntry(role="tool", title="Read", text="examples/agent_board.py", failed=False),
                ab.TranscriptEntry(role="tool", title="Bash", text="python3 -m unittest", failed=True),
                ab.TranscriptEntry(role="assistant", text="定位到 排序 问题，已修复。"),
            ),
        )

        # Capped at MAX_TRANSCRIPT keeping the most recent entries
        capped_path = self._path("capped")
        total_tools = ab.MAX_TRANSCRIPT + 5
        entries = [claude_prompt("批量工具", minute=0)]
        for i in range(total_tools):
            entries.append(claude_tool_use(f"c{i}", "Bash", {"command": f"echo {i}"}, minute=1))
            entries.append(claude_tool_result(f"c{i}", minute=1))
        entries.append(claude_reply("全部完成", minute=2))
        write_jsonl(capped_path, *entries)
        capped = {Path(s.key.split(":", 1)[1]).stem: s for s in ab.poll_claude(self.projects, self.known, _NOW)}["capped"]
        self.assertEqual(len(capped.transcript), ab.MAX_TRANSCRIPT)
        self.assertEqual(capped.transcript[-1], ab.TranscriptEntry(role="assistant", text="全部完成"))
        self.assertEqual(
            capped.transcript[-2],
            ab.TranscriptEntry(role="tool", title="Bash", text=f"echo {total_tools - 1}", failed=False),
        )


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
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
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
        rev_s = {Path(x.key.split(":", 1)[1]).parents[2].name: x for x in ab.poll_antigravity(self.brain, self.known, _NOW)}["conv-rev"]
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
        sessions = {Path(x.key.split(":", 1)[1]).parents[2].name: x for x in ab.poll_antigravity(self.brain, {}, _NOW)}
        b = sessions["conv-metrics-big"]
        self.assertEqual(b.metrics.model, "gemini-4-neon-high")
        self.assertEqual(b.metrics.context_tokens, 10000)
        self.assertAlmostEqual(b.metrics.cache_hit_rate or 0.0, 0.9, places=4)

    def test_transcript_extraction_error_and_revised_reply(self) -> None:
        path = self._transcript("conv-tr")
        write_jsonl(
            path,
            {
                "step_index": 0,
                "type": "USER_INPUT",
                "source": "USER",
                "content": "ctx\n<USER_REQUEST>检查构建日志</USER_REQUEST>",
                "created_at": iso(0),
            },
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": "/work/PixerTool/examples/agent_board.py"}},
                    {"name": "run_command", "args": {"CommandLine": "python3 -m unittest"}},
                ],
                "created_at": iso(1),
            },
            {"step_index": 2, "type": "GENERIC", "status": "ERROR", "created_at": iso(1, 30)},
            {"step_index": 3, "type": "GENERIC", "status": "DONE", "created_at": iso(1, 40)},
            {"step_index": 4, "type": "PLANNER_RESPONSE", "status": "DONE", "content": "初版回复", "created_at": iso(2)},
            {"step_index": 4, "type": "PLANNER_RESPONSE", "status": "DONE", "content": "修订后回复", "created_at": iso(2, 10)},
        )
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual(
            s.transcript,
            (
                ab.TranscriptEntry(role="user", text="检查构建日志"),
                ab.TranscriptEntry(role="tool", title="read_file", text="agent_board.py", failed=True),
                ab.TranscriptEntry(role="tool", title="run_command", text="python3 -m unittest", failed=False),
                ab.TranscriptEntry(role="assistant", text="修订后回复"),
            ),
        )

        # Unclosed <USER_REQUEST> tag from truncated content is stripped cleanly
        unclosed = self._transcript("conv-unclosed")
        write_jsonl(
            unclosed,
            {"step_index": 0, "type": "USER_INPUT", "source": "USER", "content": "ctx\n<USER_REQUEST>帮我看下日志", "created_at": iso(0)},
        )
        u = {Path(x.key.split(":", 1)[1]).parents[2].name: x for x in ab.poll_antigravity(self.brain, {}, _NOW)}["conv-unclosed"]
        self.assertEqual(u.title, "帮我看下日志")
        self.assertEqual(u.transcript[0], ab.TranscriptEntry(role="user", text="帮我看下日志"))

    def test_json_quoted_tool_args_unquoted_for_project_and_transcript(self) -> None:
        path = self._transcript("conv-quoted")
        write_jsonl(
            path,
            {"step_index": 0, "type": "USER_INPUT", "source": "USER", "content": "修参数引号", "created_at": iso(0)},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": '"/Users/dev/github/PixerTool/examples/agent_board.py"'}},
                    {"name": "run_command", "args": {"CommandLine": '"pytest -q"'}},
                ],
                "created_at": iso(1),
            },
        )
        s = ab.poll_antigravity(self.brain, {}, _NOW)[0]
        self.assertEqual(s.project, "PixerTool")
        self.assertEqual(
            s.transcript,
            (
                ab.TranscriptEntry(role="user", text="修参数引号"),
                ab.TranscriptEntry(role="tool", title="read_file", text="agent_board.py", failed=False),
                ab.TranscriptEntry(role="tool", title="run_command", text="pytest -q", failed=False),
            ),
        )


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

    def test_parallel_antigravity_results_match_their_call_by_step(self) -> None:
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
        )
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual((s.state, s.needs_input, s.tool), ("waiting", True, "ask_question"))
        # Step 2 answers the first call, the question; the file read still runs.
        write_jsonl(
            path,
            {"step_index": 2, "source": "MODEL", "type": "GENERIC", "status": "DONE",
             "created_at": iso(1, 5), "content": "A1: 继续"},
        )
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual((s.state, s.needs_input, s.tool), ("running", False, "read_file"))
        # A result for a step no pending call made leaves the file read pending.
        write_jsonl(
            path,
            {"step_index": 9, "source": "MODEL", "type": "GENERIC", "status": "DONE", "created_at": iso(1, 8)},
        )
        s = ab.poll_antigravity(self.brain, self.known, _NOW)[0]
        self.assertEqual((s.state, s.tool), ("running", "read_file"))
        write_jsonl(
            path,
            {"step_index": 3, "source": "MODEL", "type": "GENERIC", "status": "DONE",
             "created_at": iso(2), "content": "File contents"},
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
                "timestamp": iso(2, 15),
                "type": "response_item",
                "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "后台正在核对日志"}]},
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
        self.assertIn(ab.TranscriptEntry(role="assistant", text="后台正在核对日志"), s.transcript)
        self.assertEqual(s.transcript[-1], ab.TranscriptEntry(role="assistant", text="后台检查已完成"))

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
        old_ts = _NOW.timestamp() - 30 * 60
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
            sessions = ab.poll_codex(self.root, self.known, _NOW, active=timedelta(minutes=15))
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
        sessions = ab.poll_codex(self.root, self.known, _NOW, active=timedelta(minutes=15))
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].subagents, 3)
        self.assertIsNone(sessions[0].metrics.context_tokens)
        self.assertAlmostEqual(sessions[0].metrics.cache_hit_rate or 0.0, 0.9, places=4)

        # Single-request total_tokens takes precedence over input_tokens for context_tokens
        write_jsonl(
            parent_path,
            {
                "timestamp": iso(2, 20),
                "type": "token_usage_record",
                "payload": {
                    "model": "gpt-6.2-sol",
                    "usage": {"input_tokens": 110000, "output_tokens": 8000, "total_tokens": 118000},
                },
            },
        )
        s = ab.poll_codex(self.root, self.known, _NOW, active=timedelta(minutes=15))[0]
        self.assertEqual(s.metrics.context_tokens, 118000)

        write_jsonl(
            parent_path,
            {
                "timestamp": iso(2, 30),
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "last_token_usage": {"input_tokens": 120000, "output_tokens": 12000, "total_tokens": 132000},
                        "total_token_usage": {"input_tokens": 570000, "cached_input_tokens": 513000},
                    },
                },
            },
        )
        s = ab.poll_codex(self.root, self.known, _NOW, active=timedelta(minutes=15))[0]
        self.assertEqual(s.metrics.context_tokens, 132000)
        self.assertAlmostEqual(s.metrics.cache_hit_rate or 0.0, 0.9, places=4)

    def test_transcript_extraction_and_task_complete_dedup(self) -> None:
        path = self._path("tr")
        write_jsonl(
            path,
            {"timestamp": iso(0), "type": "session_meta", "payload": {"cwd": CWD}},
            {
                "timestamp": iso(0, 1),
                "type": "response_item",
                "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "# AGENTS.md\nignore"}]},
            },
            {
                "timestamp": iso(0, 2),
                "type": "response_item",
                "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "帮我跑测试"}]},
            },
            {
                "timestamp": iso(1),
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "exec_command",
                    "call_id": "c1",
                    "arguments": json.dumps({"cmd": "pytest -q"}),
                },
            },
            {
                "timestamp": iso(2),
                "type": "response_item",
                "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "测试全部通过"}]},
            },
            {
                "timestamp": iso(2, 5),
                "type": "event_msg",
                "payload": {"type": "task_complete", "last_agent_message": "测试全部通过"},
            },
        )
        s = ab.poll_codex(self.root, self.known, _NOW)[0]
        self.assertEqual(
            s.transcript,
            (
                ab.TranscriptEntry(role="user", text="帮我跑测试"),
                ab.TranscriptEntry(role="tool", title="exec_command", text="pytest -q"),
                ab.TranscriptEntry(role="assistant", text="测试全部通过"),
            ),
        )

        # Distinct last_agent_message is appended
        write_jsonl(
            path,
            {
                "timestamp": iso(3),
                "type": "event_msg",
                "payload": {"type": "task_complete", "last_agent_message": "补充汇总完成"},
            },
        )
        s = ab.poll_codex(self.root, self.known, _NOW)[0]
        self.assertEqual(s.transcript[-1], ab.TranscriptEntry(role="assistant", text="补充汇总完成"))

        # Assistant message without task_complete still advances updated timestamp
        write_jsonl(
            path,
            {
                "timestamp": iso(4),
                "type": "response_item",
                "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "最新进度同步"}]},
            },
        )
        s = ab.poll_codex(self.root, self.known, _NOW)[0]
        self.assertEqual(s.updated, ab._local(iso(4)))
        self.assertEqual(s.message, "最新进度同步")
        self.assertEqual(s.transcript[-1], ab.TranscriptEntry(role="assistant", text="最新进度同步"))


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
        metrics: ab.SessionMetrics = ab.SessionMetrics(),
        subagents: int = 0,
        transcript: tuple = (),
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
            transcript=transcript,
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

        self.assertEqual(ab.format_age(timedelta(seconds=-5)), "now")
        self.assertEqual(ab.format_age(timedelta(seconds=59)), "now")
        self.assertEqual(ab.format_age(timedelta(minutes=7)), "7m")
        self.assertEqual(ab.format_age(timedelta(hours=2)), "2h")
        self.assertEqual(ab.format_age(timedelta(hours=1, minutes=5)), "1h05m")

    def test_sort_sessions_and_preview_selection(self) -> None:
        self.assertEqual(ab.sort_sessions([]), [])

        old_wait = self._session("a", state="waiting", needs_input=True, minute=5)
        mid_think = self._session("b", state="thinking", minute=10)
        newest_run = self._session("c", state="running", tool="Bash", minute=15)
        tie_run = self._session("d", state="running", tool="Read", minute=15)
        self.assertEqual([s.key for s in ab.sort_sessions([old_wait, newest_run, mid_think, tie_run])], ["d", "c", "b", "a"])

        # Preview prefers explicit needs_input question, then newest user/assistant transcript entry
        ask = self._session("ask", state="waiting", needs_input=True, message="要继续部署吗？", minute=10)
        self.assertEqual(ab._preview_for(ask), "要继续部署吗？")
        user_latest = self._session(
            "u",
            state="thinking",
            minute=11,
            transcript=(
                ab.TranscriptEntry(role="assistant", text="旧回复"),
                ab.TranscriptEntry(role="user", text="先修第 0 步"),
                ab.TranscriptEntry(role="tool", title="Bash", text="pytest"),
            ),
        )
        self.assertEqual(ab._preview_for(user_latest), "You: 先修第 0 步")
        asst_latest = self._session(
            "asst",
            state="waiting",
            minute=12,
            transcript=(
                ab.TranscriptEntry(role="user", text="先修第 0 步"),
                ab.TranscriptEntry(role="assistant", text="全部测试已通过。"),
            ),
        )
        self.assertEqual(ab._preview_for(asst_latest), "全部测试已通过。")

    def test_build_board_sessions_ordering_and_cap(self) -> None:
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
        run_tr = (
            ab.TranscriptEntry(role="user", text="跑测试"),
            ab.TranscriptEntry(role="tool", title="exec_command", text="pytest"),
        )
        sessions = [
            self._session(
                "wait_mid",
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
            self._session(
                "run_newest",
                agent="Codex",
                project="Beta",
                state="running",
                tool="exec_command",
                minute=20,
                metrics=hero_metrics,
                subagents=2,
                transcript=run_tr,
            ),
            self._session("think_second", agent="Antigravity", project="Alpha", state="thinking", minute=18),
        ]
        board = ab.build_board(sessions, now)
        self.assertEqual(board.clock, "10:20")
        self.assertEqual(board.waiting_count, 3)
        self.assertEqual(board.working_count, 2)
        self.assertEqual(board.last_active, "now")
        self.assertEqual([c.key for c in board.cards], ["run_newest", "think_second", "wait_new", "wait_mid", "wait_old"])

        c0 = board.cards[0]
        self.assertEqual(c0.state, "running")
        self.assertEqual(c0.status, "运行 exec_command")
        self.assertEqual(c0.time_label, "now")
        self.assertEqual(c0.preview, "You: 跑测试")
        self.assertEqual(c0.model, "claude-opus-5-5")
        self.assertEqual(c0.metrics_text, "ctx 182K (91%) · cache 94%")
        self.assertAlmostEqual(c0.context_ratio or 0.0, 0.91, places=4)
        self.assertEqual(c0.subagents, 2)

        self.assertEqual(board.cards[1].status, "思考中")
        self.assertEqual(board.cards[2].status, "等你回复")
        self.assertEqual(board.cards[2].time_label, "5m")
        self.assertEqual(board.cards[3].status, "需要确认")
        self.assertEqual(board.cards[3].preview, "确认？")
        self.assertEqual(board.cards[4].time_label, "15m")

        # Cap: MAX_SESSIONS (7) sessions on screen, counts preserve full total
        self.assertEqual(ab.MAX_SESSIONS, 7)
        many_working = [self._session(f"r{i:02d}", state="running", tool="Bash", minute=i) for i in range(10)]
        many_board = ab.build_board(many_working, now)
        self.assertEqual(many_board.working_count, 10)
        self.assertEqual([c.key for c in many_board.cards], ["r09", "r08", "r07", "r06", "r05", "r04", "r03"])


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

    def test_render_expanded_waiting_and_working_heroes(self) -> None:
        args = type("Args", (), {"font": None})()
        hero_metrics = ab.SessionMetrics(
            model="gpt-6.2-sol",
            context_tokens=182_000,
            context_window=200_000,
            cache_hit_rate=0.94,
        )
        waiting_sessions = [
            ab.AgentSession(
                agent=ab.AGENT_CODEX,
                key="codex:hero",
                project="PixerTool",
                title="升级 Agent 看板",
                state="waiting",
                needs_input=True,
                tool="request_user_input",
                message="确认合并 elink-ai 风格布局与像素宠物吗？",
                updated=local_dt(14),
                metrics=hero_metrics,
                subagents=2,
                transcript=(
                    ab.TranscriptEntry(role="user", text="升级 Agent 看板到按时间倒序"),
                    ab.TranscriptEntry(role="tool", title="edit_file", text="agent_board.py"),
                    ab.TranscriptEntry(role="tool", title="exec_command", text="python3 -m unittest"),
                    ab.TranscriptEntry(role="tool", title="request_user_input", text="确认合并 elink-ai 风格布局与像素宠物吗？"),
                ),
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
                updated=local_dt(12),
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
                updated=local_dt(8),
                metrics=ab.SessionMetrics(model="gemini-4-neon-high", context_tokens=42_000, cache_hit_rate=0.85),
                subagents=0,
            ),
        ]
        waiting_board = ab.build_board(waiting_sessions, local_dt(15))
        waiting_img = ab.render(args, waiting_board)
        self.assertEqual(waiting_img.size, (1872, 1404))
        self.assertEqual(waiting_img.mode, "L")
        # Clean white background with pixel pet on left and inline progress bar on row 1 right
        self.assertEqual(waiting_img.getpixel((10, 10)), 255)
        self.assertEqual(waiting_img.crop((64, 180, 128, 240)).getextrema()[0], 0)
        self.assertLess(waiting_img.crop((1660, 230, 1815, 270)).getextrema()[0], 80)

        working_sessions = [
            ab.AgentSession(
                agent=ab.AGENT_CLAUDE,
                key="claude:working_hero",
                project="PixerTool",
                title="重构 transcript 渲染",
                state="running",
                needs_input=False,
                tool="Bash",
                message="",
                updated=local_dt(15),
                metrics=ab.SessionMetrics(
                    model="claude-opus-5-5-20251101",
                    context_tokens=96_000,
                    context_window=200_000,
                    cache_hit_rate=0.89,
                ),
                subagents=1,
                transcript=(
                    ab.TranscriptEntry(role="user", text="重构 transcript 渲染并跑完整回归"),
                    ab.TranscriptEntry(role="tool", title="Read", text="examples/agent_board.py"),
                    ab.TranscriptEntry(role="assistant", text="发现一个边界条件，修正后重跑单测。"),
                ),
            ),
            waiting_sessions[0],
            waiting_sessions[1],
        ]
        working_board = ab.build_board(working_sessions, local_dt(15))
        self.assertEqual(working_board.cards[0].key, "claude:working_hero")
        working_img = ab.render(args, working_board)
        self.assertEqual(working_img.size, (1872, 1404))
        self.assertLess(working_img.crop((140, 250, 1700, 420)).getextrema()[0], 100)

        # Render 1, 4, 7, and 9 session lists cleanly without overflow or crash
        for n in (1, 4, 7, 9):
            batch = [
                ab.AgentSession(
                    agent=(ab.AGENT_CLAUDE, ab.AGENT_ANTIGRAVITY, ab.AGENT_CODEX)[i % 3],
                    key=f"s:{i}",
                    project=f"proj-{i}",
                    title=f"任务 {i}",
                    state="waiting" if i % 2 == 0 else "running",
                    needs_input=False,
                    tool="" if i % 2 == 0 else "Bash",
                    message=f"会话 {i} 的回复内容" * 4,
                    updated=local_dt(15 - i),
                )
                for i in range(n)
            ]
            img = ab.render(args, ab.build_board(batch, local_dt(15)))
            self.assertEqual(img.size, (1872, 1404))

    def test_render_list_keeps_identity_and_uses_ascii_preview_prefix(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import patch
        from PIL import ImageDraw

        args = SimpleNamespace(font=None)
        drawn_texts: list[str] = []
        orig_text = ImageDraw.ImageDraw.text

        def capture_text(self_draw, xy, text, *a, **kw):
            drawn_texts.append(str(text))
            return orig_text(self_draw, xy, text, *a, **kw)

        seven = [
            ab.AgentSession(
                agent=ab.AGENT_CLAUDE,
                key=f"t:{i}",
                project=f"Proj{i}",
                title=f"UniqueTask{i}",
                state="running",
                needs_input=False,
                tool="mcp_very_long_enterprise_database_query_and_export_tool",
                message="",
                updated=local_dt(15 - i),
                metrics=ab.SessionMetrics(model="claude-opus-5-5", context_tokens=100_000, cache_hit_rate=0.95),
            )
            for i in range(7)
        ]
        with patch.object(ImageDraw.ImageDraw, "text", capture_text):
            ab.render(args, ab.build_board(seven, local_dt(15)))
        for i in range(7):
            self.assertTrue(any(f"Proj{i}" in t for t in drawn_texts), f"missing project for row {i}")
            self.assertTrue(any(f"> You: UniqueTask{i}" in t for t in drawn_texts), f"missing preview for row {i}")
            self.assertTrue(any("claude-opus-5-5" in t for t in drawn_texts))

        # Very long model name clips model first so status ("需要确认") and age ("now") stay visible
        long_model_session = ab.AgentSession(
            agent=ab.AGENT_CODEX,
            key="m:long",
            project="PixerTool",
            title="等待确认",
            state="waiting",
            needs_input=True,
            tool="request_user_input",
            message="确认合并？",
            updated=local_dt(15),
            metrics=ab.SessionMetrics(
                model="very-long-custom-enterprise-provider-model-name-v99-preview-extended-edition",
                context_tokens=50_000,
            ),
        )
        drawn_texts.clear()
        with patch.object(ImageDraw.ImageDraw, "text", capture_text):
            ab.render(args, ab.build_board([long_model_session], local_dt(15)))
        self.assertTrue(any("需要确认" in t and "now" in t for t in drawn_texts))

        # Waiting sessions emphasize Line 1 with bold weight and pure black (0), darker than working rows
        captured_styles: list[tuple[str, object, int, int]] = []

        def capture_style(self_draw, xy, text, *a, **kw):
            captured_styles.append((str(text), kw.get("font"), int(kw.get("fill", 0)), int(kw.get("stroke_width", 0))))
            return orig_text(self_draw, xy, text, *a, **kw)

        mixed = [
            ab.AgentSession(
                agent=ab.AGENT_CLAUDE, key="m:run", project="RunProj", title="运行中",
                state="running", needs_input=False, tool="Bash", message="", updated=local_dt(15),
            ),
            ab.AgentSession(
                agent=ab.AGENT_CODEX, key="m:wait", project="WaitProj", title="等你回复",
                state="waiting", needs_input=False, tool="", message="请确认", updated=local_dt(14),
            ),
        ]
        with patch.object(ImageDraw.ImageDraw, "text", capture_style):
            ab.render(args, ab.build_board(mixed, local_dt(15)))
        run_head = next(item for item in captured_styles if item[0] == ab.AGENT_CLAUDE)
        wait_head = next(item for item in captured_styles if item[0] == ab.AGENT_CODEX)
        self.assertEqual(wait_head[2], 0)
        self.assertGreater(run_head[2], wait_head[2])
        self.assertTrue(wait_head[1] is not run_head[1] or wait_head[3] > run_head[3])

    def test_send_flash_free_never_uses_flashing_waveforms(self) -> None:
        from PIL import Image
        import pixer as sdk

        class FakeTarget:
            def __init__(self, firmware: str = "partial") -> None:
                self.firmware = firmware
                self.send_calls: list[tuple[str, object]] = []
                self.show_calls: list[dict] = []
                self.fail = False
                self.next_kind = "region"

            def send(self, image, *, waveform: str, region=None):
                if self.fail:
                    raise sdk.PixerError("busy")
                self.send_calls.append((waveform, region))
                return sdk.Update("full" if region is None else "region", region, waveform, 1024)

            def show(self, image, *, clean: bool = False, flash: bool = True):
                if self.fail:
                    raise sdk.PixerError("busy")
                self.show_calls.append({"clean": clean, "flash": flash})
                if self.next_kind == "none":
                    return sdk.Update("none", None, None, 0)
                return sdk.Update(self.next_kind, sdk.Region(0, 0, 64, 64), sdk.FAST, 2048)

        img = Image.new("L", sdk.PANEL, 255)
        target = FakeTarget("partial")

        # First frame ignores stale disk cache and sends a full flash-free FAST sync
        self.assertTrue(ab.send_flash_free(target, img, first=True))
        self.assertEqual(target.send_calls, [(sdk.FAST, None)])
        self.assertEqual(target.show_calls, [])

        # Subsequent frames use target.show(flash=False) under frame_lock so SHOWN_PATH stays synced
        self.assertTrue(ab.send_flash_free(target, img, first=False))
        self.assertEqual(target.show_calls, [{"clean": False, "flash": False}])

        # Unchanged frame returns True cleanly
        target.next_kind = "none"
        self.assertTrue(ab.send_flash_free(target, img, first=False))

        # PixerError returns False so the caller retries
        target.fail = True
        self.assertFalse(ab.send_flash_free(target, img, first=True))
        self.assertFalse(ab.send_flash_free(target, img, first=False))

        # Stock firmware forces first frame sync (clean=True) and skips unchanged subsequent frames (clean=False)
        stock = FakeTarget("stock")
        stock.next_kind = "full"
        self.assertTrue(ab.send_flash_free(stock, img, first=True))
        self.assertTrue(ab.send_flash_free(stock, img, first=False))
        self.assertEqual(
            stock.show_calls,
            [{"clean": True, "flash": True}, {"clean": False, "flash": True}],
        )

    def test_active_minutes_rejects_non_positive(self) -> None:
        result = subprocess.run(
            [sys.executable, str(EXAMPLES / "agent_board.py"), "--active-minutes", "0", "--preview", "unused.png"],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--active-minutes must be at least 1", result.stderr)


if __name__ == "__main__":
    unittest.main()
