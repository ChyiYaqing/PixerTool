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
            for demo, *extra in (("clock.py",), ("clock.py", "--seconds"), ("progress.py",), ("dashboard.py", "--notes", str(notes))):
                with self.subTest(demo=demo, extra=extra):
                    out = Path(tmp, demo + ".png")
                    self.run_demo(demo, "--preview", str(out), *extra)
                    with Image.open(out) as image:
                        self.assertEqual(image.size, (1872, 1404))

    def test_a_seconds_tick_changes_only_the_seconds(self):
        from datetime import datetime
        from types import SimpleNamespace

        from PIL import ImageChops

        sys.path.insert(0, str(EXAMPLES))
        import clock

        args = SimpleNamespace(seconds=True, font=None)
        pictures = [clock.render(args, datetime(2026, 12, 7, 10, 51, second)) for second in range(30, 41)]
        line = ImageChops.invert(pictures[0]).getbbox()
        for second, (before, after) in enumerate(zip(pictures, pictures[1:]), start=30):
            with self.subTest(second=second):
                box = ImageChops.difference(before, after).getbbox()
                digits = 2 if second == 39 else 1  # 10:51:39 to :40 changes both seconds digits
                self.assertLess(box[2] - box[0], (line[2] - line[0]) * digits / 6)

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
