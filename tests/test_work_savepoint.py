"""Exercise the bundled Work Savepoint CLI, its local store and the Hub render hook."""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "hub" / "apps" / "work-savepoint"
SPEC = importlib.util.spec_from_file_location("work_savepoint", APP / "app.py")
app = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(app)
DEMO = json.loads((APP / "demo.json").read_text(encoding="utf-8"))
STAMP = dt.datetime(2026, 6, 15, 9, 42, tzinfo=dt.timezone.utc)


class SavepointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.path = self.home / "data" / "work-savepoint" / "checkpoint.json"

    def cli(self, *args, payload=b"", ok=True):
        result = subprocess.run(
            [sys.executable, str(APP / "app.py"), *args],
            input=payload, capture_output=True, cwd=self.home,
            env={**os.environ, "PIXER_HUB_HOME": str(self.home)}, timeout=10,
        )
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
        return result.stdout

    def test_save_resume_and_reject_stale_id(self):
        self.assertFalse(self.cli("resume", ok=False))
        key = self.cli("save", payload=app.encode(DEMO)).decode().strip()
        export = self.cli("resume", key)
        self.assertEqual(export, self.path.read_bytes())
        self.assertEqual(key, hashlib.sha256(export).hexdigest()[:10])
        data = json.loads(export)
        self.assertIsNotNone(dt.datetime.fromisoformat(data.pop("saved_at")).tzinfo)
        self.assertEqual(data, DEMO)
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        revised = dict(DEMO, next="Review the test.")
        self.cli("save", payload=app.encode(revised))
        self.assertFalse(self.cli("resume", key, ok=False))
        self.assertEqual(json.loads(self.cli("resume"))["next"], revised["next"])

    def test_invalid_update_preserves_checkpoint(self):
        self.cli("save", payload=app.encode(DEMO))
        before = self.path.read_bytes()
        self.assertFalse(self.cli("save", payload=app.encode(dict(DEMO, evidence=[])), ok=False))
        with patch.object(Path, "replace", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                app.save(self.path, dict(DEMO, project="Another"))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_schema_rejects_bad_inputs(self):
        for raw in (b"{", b"\xff", b"[]" + b" " * app.LIMIT, b'{"a":1,"a":2}',
                    b"[" * 2000 + b"]" * 2000):
            with self.assertRaises(ValueError):
                app.parse(raw)
        for change in ({"next": " "}, {"next": "a" * 81}, {"ref": "\nnext line"},
                       {"blocker": "\x1b[31m"}, {"verified": 0}, {"project": "\u202eproject"},
                       {"evidence": None}, {"evidence": ["a", "b", "c"]},
                       {"saved_at": "yesterday"}, {"unknown": "abc"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                app.parse(app.encode(dict(DEMO, **change)))

    def test_public_commit_only(self):
        url = DEMO["public_commit"]
        for bad in ("", url + "?token=no", url + "#part", url.replace("https:", "http:"),
                    url.replace("example.com", "user@example.com"),
                    url.replace("example.com", "github.com.example.com"), url[:-1],
                    url.replace("pine", "x" * 64)):
            with self.subTest(url=bad), self.assertRaises(ValueError):
                app.parse(app.encode(dict(DEMO, public_commit=bad)))

    def test_qr_matches_reference_at_demo_and_capacity(self):
        # Row-major bits, one byte per module. Independent ReportLab reference:
        # QRCode(5, QRErrorCorrectLevel.L), QR8bitByte payload, makeImpl(False, 0).
        limit = "https://github.com/owner/" + "x" * 33 + "/commit/" + "a" * 40
        for url, digest in (
            (DEMO["public_commit"], "7c34109e3ef4fc19e3c4a9c9de6561b6a3255dc33ddf27a53cb38fcaf7a47d1f"),
            (limit, "4771f5c2a785c35feba0b3b54234e8cf06772be7dee91f2605f0ee2fa43079c9"),
        ):
            bits = bytes(cell for row in app.commit_qr(url) for cell in row)
            self.assertEqual(hashlib.sha256(bits).hexdigest(), digest)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow optional")
    def test_render_only_reads_local_checkpoint_in_live_mode(self):
        ctx = SimpleNamespace(preview=False, assets_dir=APP, data_dir=self.path.parent, now=STAMP)
        empty = app.render(ctx)
        self.assertFalse(self.path.exists())
        payload = dict(project="Pine", ref="test", next="Check the draft.",
                       verified="One note.", blocker="Missing receipt.", evidence=["sync.go:84"])
        key = self.cli("save", payload=app.encode(payload)).decode().strip()
        with patch.object(app, "short_id", wraps=app.short_id) as fingerprint:
            live = app.render(ctx)
        self.assertEqual(live.size, (1872, 1404))
        self.assertNotEqual(live.tobytes(), empty.tobytes())
        self.assertEqual(app.short_id(fingerprint.call_args.args[0]), key)
        self.path.write_bytes(b"not json")
        self.assertFalse(self.cli("resume", ok=False))
        self.assertNotEqual(app.render(ctx).tobytes(), live.tobytes())
        ctx.preview = True
        with patch.object(app, "read", side_effect=AssertionError("read private data")):
            self.assertEqual(app.render(ctx).tobytes(), app.render(ctx).tobytes())
