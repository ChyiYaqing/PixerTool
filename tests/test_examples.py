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

    def test_a_demo_without_a_frame_or_preview_stops(self):
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            self.run_demo("clock.py")
        self.assertIn("--host and --firmware are required", caught.exception.stderr)


if __name__ == "__main__":
    unittest.main()
