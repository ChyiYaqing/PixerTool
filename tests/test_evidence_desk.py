"""Offline regression coverage for the Evidence Desk review contract and Hub worker."""

import hashlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from pixer import hub
from pixer_upload import unpack_4bit

APP = Path(__file__).resolve().parents[1] / "hub" / "apps" / "evidence-desk"
try:
    from PIL import Image
except ImportError:
    Image = None
else:
    spec = importlib.util.spec_from_file_location("evidence_io", APP / "evidence_io.py")
    reviews = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reviews)


@unittest.skipUnless(Image and os.open in os.supports_dir_fd, "needs Pillow and POSIX descriptor access")
class EvidenceDeskTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "review.json"
        self.report = dict(claim="Both markers are visible", before="one", after="two",
                           recorded_at="2026-10-18T09:40:00Z", unverified=["Night mode"],
                           checks=[dict(name="Marker count", before="fail", after="pass")])

    def save(self):
        self.path.write_text(json.dumps(self.report), encoding="utf-8")

    def png(self, side, image, fmt="PNG"):
        buf = io.BytesIO()
        image.save(buf, format=fmt)
        data = buf.getvalue()
        (self.root / (side + ".png")).write_bytes(data)
        self.report.setdefault("images", {})[side] = hashlib.sha256(data).hexdigest()

    def run_worker(self, preview=False):
        return hub.run_app_render(APP, hub.load_manifest(APP), preview=preview, data_dir=self.root,
                                  config_overrides={"language": "en"})

    def test_preview_ignores_live_input_and_invalid_live_input_never_generates_demo(self):
        self.path.write_bytes(b"not JSON")
        self.assertEqual(len(self.run_worker(preview=True)), hub.FRAME_BYTES)
        with self.assertRaises(hub.RenderError):
            self.run_worker()

    def test_test_only_report_ignores_unreferenced_screenshots(self):
        self.path.write_bytes((APP / "sample.json").read_bytes())
        (self.root / "before.png").write_bytes(b"stale")
        report, pair = reviews.read_bundle(self.root)
        self.assertIsNone(pair)
        self.assertEqual(report["checks"][-1]["after"], "fail")
        self.assertEqual(len(self.run_worker()), hub.FRAME_BYTES)

    def test_worker_keeps_the_same_native_pixels_and_crop_in_both_plates(self):
        self.report["crop"] = [13, 7, 848, 456]
        for n, side in enumerate(("before", "after")):
            image = Image.new("RGBA", (870, 480), (0, 0, 0, 0))
            image.putpixel((13, 7), (n * 85,) * 3 + (255,))
            image.putpixel((860, 462), (34, 34, 34, 255))
            self.png(side, image)
        self.save()
        pixels = unpack_4bit(self.run_worker(), 1872, 1404)
        for n, x in enumerate((64, 960)):
            self.assertEqual(pixels[336*1872+x], n * 5)
            self.assertEqual(pixels[336*1872+x+1], 15)  # alpha on paper white
            self.assertEqual(pixels[791*1872+x+847], 2)

    def test_malformed_or_ambiguous_reports_are_rejected(self):
        for raw in (b'{"claim":1,"claim":2}', b'[]', b'\xff', b'[' * 3000):
            with self.assertRaises(ValueError):
                reviews.parse_review(raw)
        for fragment in (
            {"claim": "a\nb"}, {"claim": "a" * 53}, {"unverified": None},
            {"unverified": ["check"] * 4}, {"recorded_at": "2026-10-18"},
            {"demo": "false"}, {"before_path": "../other.png"}, {"crop": [0, 0, 1, 1]},
            {"images": {"before": "https://example.invalid"}}, {"checks": []},
            {"checks": self.report["checks"] * 2},
            {"checks": [{"name": "test", "before": "unknown", "after": True}]},
            {"checks": [{"name": "test", "before": "skip", "after": "pass", "observed": ["one"]}]},
        ):
            with self.subTest(fragment=fragment), self.assertRaises(ValueError):
                reviews.parse_review(json.dumps(dict(self.report, **fragment)).encode())

    def test_missing_stale_and_misaligned_pairs_never_become_test_only(self):
        self.png("before", Image.new("L", (50, 50)))
        self.png("after", Image.new("L", (51, 50)))
        self.save()
        with self.assertRaisesRegex(ValueError, "pixel grid"):
            reviews.read_bundle(self.root)
        self.png("after", Image.new("L", (50, 50)))
        with self.assertRaisesRegex(ValueError, "match"):
            reviews.read_bundle(self.root)
        for crop in ([0, 0, 51, 50], [-1, 0, 2, 2], [0, 0, True, 2], [0, 0, 0, 2]):
            self.report["crop"] = crop
            self.save()
            with self.assertRaisesRegex(ValueError, "crop"):
                reviews.read_bundle(self.root)
        self.report.pop("crop")
        self.save()
        (self.root / "after.png").unlink()
        with self.assertRaises(FileNotFoundError):
            reviews.read_bundle(self.root)

    def test_non_png_and_oversize_inputs(self):
        self.path.write_bytes(b" " * (16 * 1024 + 1))
        with self.assertRaises(ValueError):
            reviews.read_bundle(self.root)
        self.png("after", Image.new("L", (1, 1)))
        for size, fmt in (((1, 1), "JPEG"), ((4097, 1), "PNG")):
            self.png("before", Image.new("L", size), fmt)
            self.save()
            with self.assertRaises((OSError, ValueError)):
                reviews.read_bundle(self.root)

    def test_no_symlink_hardlink_or_fifo_input(self):
        target = self.root / "unrelated.json"
        target.write_text(json.dumps(self.report), encoding="utf-8")
        self.path.symlink_to(target)
        with self.assertRaises(OSError):
            reviews.read_bundle(self.root)
        self.path.unlink()
        os.link(target, self.path)
        with self.assertRaises(ValueError):
            reviews.read_bundle(self.root)
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaises(ValueError):
            reviews.read_bundle(self.root)
