import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

try:
    import PIL  # noqa: F401
except ImportError:
    PIL = None


@unittest.skipIf(PIL is None, "the demos need Pillow")
class ExampleTests(unittest.TestCase):
    def run_demo(self, *args):
        return subprocess.run([sys.executable, *args], cwd=EXAMPLES, capture_output=True, text=True, check=True)

    def test_each_demo_draws_a_preview_at_the_panel_size(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            notes = Path(tmp, "notes.jsonl")
            self.run_demo("notify.py", "构建完成", "main 上的 #42 已通过 Thanks!", "--notes", str(notes))
            for demo in ("clock.py", "progress.py", "dashboard.py"):
                with self.subTest(demo=demo):
                    out = Path(tmp, demo + ".png")
                    self.run_demo(demo, "--preview", str(out), *(["--notes", str(notes)] * (demo == "dashboard.py")))
                    with Image.open(out) as image:
                        self.assertEqual(image.size, (1872, 1404))

    def test_a_line_separator_in_a_notification_keeps_the_queue_readable(self):
        import json

        sys.path.insert(0, str(EXAMPLES))
        import dashboard

        with tempfile.TemporaryDirectory() as tmp:
            notes = Path(tmp, "notes.jsonl")
            self.run_demo("notify.py", "a", "line one\u2028line two", "--notes", str(notes))
            note, count = dashboard.latest(notes)
        self.assertEqual(note["body"], "line one\u2028line two")
        self.assertEqual(json.loads(json.dumps(note)), note)

    def test_wrapped_lines_fit_and_keep_every_letter(self):
        from PIL import Image, ImageDraw

        sys.path.insert(0, str(EXAMPLES))
        import common

        draw = ImageDraw.Draw(Image.new("L", (1, 1)))
        face = common.font(type("Args", (), {"font": None})(), 72)
        for text in ("", "a" * 80, "hello world " * 20, "中文" * 60, "请确认。Thanks for the reply" * 4):
            with self.subTest(text=text[:12]):
                lines = common.wrap(draw, text, face, 600)
                self.assertTrue(all(draw.textlength(line, font=face) <= 600 for line in lines))
                self.assertEqual("".join(lines).replace(" ", ""), text.replace(" ", ""))

    def test_progress_needs_a_step(self):
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            self.run_demo("progress.py", "--steps", "0", "--preview", "unused.png")
        self.assertIn("--steps must be at least 1", caught.exception.stderr)

    def test_a_demo_without_a_frame_or_preview_stops(self):
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            self.run_demo("clock.py")
        self.assertIn("--host and --firmware are required", caught.exception.stderr)


if __name__ == "__main__":
    unittest.main()
