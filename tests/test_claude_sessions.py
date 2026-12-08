import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
sys.path.insert(0, str(EXAMPLES))
import claude_sessions as cs  # noqa: E402

try:
    import PIL  # noqa: F401
except ImportError:
    PIL = None

CWD = "/work/PixerTool"


def stamp(minute):
    return datetime(2026, 12, 4, 10, minute).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def prompt(text, minute=0, **extra):
    return {"type": "user", "origin": {"kind": "human"}, "message": {"content": text}, "timestamp": stamp(minute), "cwd": CWD, **extra}


def tool_use(id, name, given, minute=1, **extra):
    block = {"type": "tool_use", "id": id, "name": name, "input": given}
    return {"type": "assistant", "isSidechain": False, "message": {"content": [block]}, "timestamp": stamp(minute), "cwd": CWD, **extra}


def tool_result(id, minute=2, error=False):
    block = {"type": "tool_result", "tool_use_id": id, "content": "done", **({"is_error": True} if error else {})}
    return {"type": "user", "message": {"content": [block]}, "timestamp": stamp(minute), "cwd": CWD}


def reply(text, minute=3):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}, "timestamp": stamp(minute), "cwd": CWD}


def turn_end(minute=4):
    return {"type": "system", "subtype": "turn_duration", "durationMs": 1000, "timestamp": stamp(minute)}


class TranscriptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.projects = Path(tmp.name)
        (self.projects / "-work-PixerTool").mkdir()
        self.known = {}

    def path(self, name="a"):
        return self.projects / "-work-PixerTool" / f"{name}.jsonl"

    def write(self, *entries, name="a", tail=""):
        with self.path(name).open("a", encoding="utf-8") as transcript:
            transcript.write("".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in entries) + tail)

    def feed(self, name="a"):
        sessions = cs.poll(self.projects, self.known, datetime.now())
        return cs.view(sessions, self.path(name), 0, datetime.now())[1]

    def test_the_state_follows_the_turn(self):
        self.write(prompt("修一下时钟"))
        self.assertEqual(self.feed().status, "思考中")
        self.write(tool_use("t1", "Bash", {"command": "make test", "description": "Run the tests"}))
        self.assertEqual(self.feed().status, "运行 Bash")
        self.write(tool_result("t1"))
        self.assertEqual(self.feed().status, "思考中")
        self.write(reply("测试都过了。"), turn_end())
        feed = self.feed()
        self.assertEqual(feed.status, "等你回复")
        self.assertEqual(feed.heading, "PixerTool")
        self.assertEqual(
            feed.lines,
            (
                ("10:00", "prompt", "修一下时钟", False),
                ("10:01", "tool", "Bash  Run the tests", False),
                ("10:03", "text", "测试都过了。", False),
            ),
        )

    def test_a_question_or_an_interruption_waits_for_you(self):
        self.write(prompt("部署吗"), tool_use("t1", "AskUserQuestion", {"questions": [{"question": "刷进固件吗？"}]}))
        feed = self.feed()
        self.assertEqual(feed.status, "等你回复")
        self.assertEqual(feed.lines[-1][2], "AskUserQuestion  刷进固件吗？")
        self.write(tool_result("t1"), tool_use("t2", "Bash", {"command": "sleep 60"}))
        self.assertEqual(self.feed().status, "运行 Bash")
        interrupted = {"type": "text", "text": "[Request interrupted by user]"}
        self.write({"type": "user", "message": {"content": [interrupted]}, "timestamp": stamp(5)})
        self.assertEqual(self.feed().status, "等你回复")

    def test_a_slash_command_shows_as_typed(self):
        typed = "<command-message>review</command-message>\n<command-name>/review</command-name>\n<command-args>42</command-args>"
        self.write(prompt(typed), prompt([{"type": "text", "text": "<command-name>/clear</command-name>"}], minute=1))
        self.assertEqual([line[2] for line in self.feed().lines], ["/review 42", "/clear"])

    def test_wrappers_notes_and_subagents_are_not_steps(self):
        self.write(
            prompt("<task-notification>\n<task-id>b1</task-id>"),
            prompt("Base directory for this skill: /x", isMeta=True),
            {**prompt("background finished"), "origin": {"kind": "task-notification"}},
            tool_use("s1", "Bash", {"command": "rm -rf build"}, isSidechain=True),
            prompt("看看日志", minute=5),
        )
        feed = self.feed()
        self.assertEqual([line[2] for line in feed.lines], ["看看日志"])
        self.assertEqual(feed.status, "思考中")

    def test_a_failed_tool_is_marked(self):
        self.write(
            tool_use("t1", "Read", {"file_path": f"{CWD}/pixer/__init__.py"}),
            tool_use("t2", "Read", {"file_path": "/etc/hosts"}),
            tool_result("t1", error=True),
            tool_result("t2"),
        )
        self.assertEqual(
            [(line[2], line[3]) for line in self.feed().lines],
            [("Read  pixer/__init__.py", True), ("Read  hosts", False)],
        )

    def test_each_tool_says_what_it_works_on(self):
        self.write(
            tool_use("t1", "Bash", {"command": "git status\ngit log"}),
            tool_use("t2", "Grep", {"pattern": "def plan", "path": CWD}),
            tool_use("t3", "mcp__vitals__ports", {"port": 6000, "query": "who listens"}),
            tool_use("t4", "Agent", {"description": "Review the diff", "prompt": "long brief " * 50}),
        )
        self.assertEqual(
            [line[2] for line in self.feed().lines],
            ["Bash  git status", "Grep  def plan", "ports  who listens", "Agent  Review the diff"],
        )

    def test_parallel_tools_run_until_the_last_result(self):
        self.write(prompt("查两处"), tool_use("t1", "Read", {"file_path": f"{CWD}/a.py"}), tool_use("t2", "Read", {"file_path": f"{CWD}/b.py"}))
        self.write(tool_result("t1"))
        self.assertEqual(self.feed().status, "运行 Read")
        self.write(tool_result("t2"))
        self.assertEqual(self.feed().status, "思考中")

    def test_an_interruption_beside_a_result_waits_for_you(self):
        self.write(prompt("跑测试"), tool_use("t1", "Bash", {"command": "make test"}))
        interrupted = tool_result("t1", error=True)
        interrupted["message"]["content"].append({"type": "text", "text": "[Request interrupted by user for tool use]"})
        self.write(interrupted)
        self.assertEqual(self.feed().status, "等你回复")

    def test_a_transcript_rewritten_shorter_is_read_again(self):
        self.write(prompt("第一句"), reply("很长的回复 " * 200))
        self.feed()
        self.path().write_text(json.dumps(prompt("重新开始")) + "\n", encoding="utf-8")
        self.assertEqual([line[2] for line in self.feed().lines], ["重新开始"])

    def test_a_record_starting_at_the_tail_cut_is_kept(self):
        first = json.dumps(prompt("被截掉的")) + "\n"
        kept = json.dumps(prompt("留下的")) + "\n"
        self.path().write_text(first + kept, encoding="utf-8")
        original, cs.TAIL = cs.TAIL, len(kept.encode())
        self.addCleanup(setattr, cs, "TAIL", original)
        self.assertEqual([line[2] for line in self.feed().lines], ["留下的"])

    def test_only_whole_lines_are_read_and_each_once(self):
        line = json.dumps(tool_use("t1", "Bash", {"command": "make"}))
        self.write(prompt("构建"), tail=line[:30])
        feed = self.feed()
        self.assertEqual(len(feed.lines), 1)
        self.assertEqual(feed.status, "思考中")
        with self.path().open("a", encoding="utf-8") as transcript:
            transcript.write(line[30:] + "\n")
        feed = self.feed()
        self.assertEqual([line[2] for line in feed.lines], ["构建", "Bash  make"])
        self.assertEqual(feed.status, "运行 Bash")
        self.assertEqual(len(self.feed().lines), 2)

    def test_a_transcript_quiet_for_ten_minutes_is_not_a_session(self):
        self.write(prompt("a"))
        self.write(prompt("b"), name="b")
        old = time.time() - 11 * 60
        os.utime(self.path("b"), (old, old))
        sessions = cs.poll(self.projects, self.known, datetime.now())
        self.assertEqual([session.path for session in sessions], [self.path("a")])
        self.assertEqual(set(self.known), {self.path("a")})

    def test_pending_clears_on_interrupt_and_turn_end_and_preserves_parallel_ask(self):
        self.write(
            prompt("plan", minute=0),
            tool_use("ask1", "AskUserQuestion", {"questions": [{"question": "继续吗？"}]}, minute=1),
            tool_use("read1", "Read", {"file_path": "/work/a.py"}, minute=1),
        )
        session = cs.poll(self.projects, self.known, datetime.now())[0]
        self.assertEqual((session.state, session.tool), ("waiting", "AskUserQuestion"))

        self.write(tool_result("read1", minute=2))
        session = cs.poll(self.projects, self.known, datetime.now())[0]
        self.assertEqual((session.state, session.tool), ("waiting", "AskUserQuestion"))
        self.assertIn("ask1", session.pending)

        self.write(
            {"type": "user", "timestamp": stamp(3), "message": {"content": "[Request interrupted by user for tool use]"}},
        )
        session = cs.poll(self.projects, self.known, datetime.now())[0]
        self.assertEqual(session.state, "waiting")
        self.assertEqual(session.pending, {})

        self.write(
            tool_use("ask2", "AskUserQuestion", {"questions": [{"question": "第二个问题？"}]}, minute=4),
            turn_end(minute=5),
        )
        session = cs.poll(self.projects, self.known, datetime.now())[0]
        self.assertEqual(session.pending, {})

    def test_parse_iso_handles_subsecond_precision_and_malformed_blocks(self):
        self.assertIsNotNone(cs.parse_iso("2026-12-08T10:00:00.1Z"))
        self.assertIsNotNone(cs.parse_iso("2026-12-08T10:00:00.123456789+00:00"))
        self.write(
            {"type": "assistant", "timestamp": "2026-12-08T10:00:00.1Z", "message": {"content": ["not-a-dict", {"type": "text", "text": "ok"}]}},
            tool_use("q1", "AskUserQuestion", {"questions": ["raw-string"]}, minute=2),
        )
        session = cs.poll(self.projects, self.known, datetime.now())[0]
        self.assertTrue(any(step.text == "ok" for step in session.steps))

    def test_focus_stays_on_a_working_session(self):
        self.write(prompt("first", minute=0), name="a")
        self.write(prompt("second", minute=5), name="b")
        sessions = cs.poll(self.projects, self.known, datetime.now())
        self.assertEqual(cs.pick_focus(sessions, None), self.path("b"))
        self.assertEqual(cs.pick_focus(sessions, self.path("a")), self.path("a"))
        self.write(turn_end(minute=6), name="a")
        sessions = cs.poll(self.projects, self.known, datetime.now())
        self.assertEqual(cs.pick_focus(sessions, self.path("a")), self.path("b"))
        self.write(turn_end(minute=7), name="b")
        sessions = cs.poll(self.projects, self.known, datetime.now())
        self.assertEqual(cs.pick_focus(sessions, self.path("a")), self.path("b"))

    def test_a_full_page_turns_to_the_newest_step(self):
        self.write(*(reply(f"step {n}") for n in range(cs.ROWS)))
        now = datetime.now()
        sessions = cs.poll(self.projects, self.known, now)
        full = cs.view(sessions, self.path(), 0, now)[1]
        self.assertEqual(len(full.lines), cs.ROWS)
        self.write(reply("newest"))
        sessions = cs.poll(self.projects, self.known, now)
        turned = cs.view(sessions, self.path(), full.start, now)[1]
        self.assertEqual([line[2] for line in turned.lines], ["newest"])
        self.write(reply("next"))
        sessions = cs.poll(self.projects, self.known, now)
        grown = cs.view(sessions, self.path(), turned.start, now)[1]
        self.assertEqual([line[2] for line in grown.lines], ["newest", "next"])

    def test_a_list_change_waits_while_the_page_grows(self):
        line = ("10:00", "tool", "Bash  make", False)
        shown = (cs.Top("10:00", 2, (("思考中", "b", "", "10:00"),)), cs.Feed("a", 0, (line,), "思考中"))
        grown = cs.Feed("a", 0, (line, line), "运行 Bash")
        other = (("运行 Read", "b", "", "10:00"),)
        self.assertEqual(cs.next_view(shown, (shown[0]._replace(others=other), grown)), (shown[0], grown))
        ticked = cs.Top("10:01", 2, other)
        self.assertEqual(cs.next_view(shown, (ticked, grown)), (ticked, shown[1]))
        turned = (ticked, cs.Feed("a", 1, (line,), "思考中"))
        self.assertEqual(cs.next_view(shown, turned), turned)


@unittest.skipIf(PIL is None, "the demos need Pillow")
class PreviewTests(unittest.TestCase):
    def test_a_preview_is_drawn_at_the_panel_size_with_and_without_sessions(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            projects = Path(tmp, "projects")
            (projects / "-work-PixerTool").mkdir(parents=True)
            for name in ("empty", "busy"):
                if name == "busy":
                    transcript = projects / "-work-PixerTool" / "a.jsonl"
                    transcript.write_text(json.dumps(prompt("修一下时钟")) + "\n", encoding="utf-8")
                with self.subTest(name=name):
                    out = Path(tmp, name + ".png")
                    subprocess.run(
                        [sys.executable, "claude_sessions.py", "--preview", str(out), "--projects", str(projects)],
                        cwd=EXAMPLES, capture_output=True, text=True, check=True,
                    )
                    with Image.open(out) as image:
                        self.assertEqual(image.size, (1872, 1404))
                        self.assertEqual(image.convert("L").getextrema()[0], 0)  # something is drawn


if __name__ == "__main__":
    unittest.main()
