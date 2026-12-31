"""Behavioral tests for Pixer Community Hub (pixer.hub)."""

from __future__ import annotations

import contextlib
import dataclasses
import errno
import hashlib
import inspect
import io
import json
import os
import shutil
import stat
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock
import urllib.request
import zipfile
import zlib
from pathlib import Path
from typing import Mapping, Optional

import pixer.hub as hub_mod
import pixer_upload as _pixer
from pixer import FRAME_BYTES
from pixer.hub import (
    MAX_FILES,
    MAX_FILE_BYTES,
    MAX_TOTAL_BYTES,
    AppManifest,
    CatalogError,
    ConfigField,
    HubError,
    HubPaths,
    InstalledApp,
    InstalledStore,
    MANIFEST_FILENAME,
    ManifestError,
    RenderError,
    SecurityError,
    TrustError,
    TrustStore,
    _SafeRedirectHandler,
    build_catalog,
    check_app,
    ensure_trusted,
    fetch_artifact,
    fetch_preview,
    format_cron_line,
    install_app,
    load_catalog,
    main,
    pack_app_zip,
    parse_manifest,
    remove_app,
    resolve_catalog_source,
    run_app_render,
    run_installed_app,
    safe_extract_zip,
    scaffold_app,
    scan_python_advisories,
    validate_app_dir,
)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _base_manifest_dict(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "schema_version": 1,
        "id": "demo-app",
        "name": "Demo App",
        "version": "1.0.0",
        "summary": "A concise demo summary.",
        "description": "Longer description for the demo app.",
        "author": "Alice",
        "license": "MIT",
        "entry": "app.py:render",
        "min_pixertool": "0.1.0",
        "requires": [],
        "network": [],
        "orientation": "landscape",
        "refresh_minutes": 30,
        "preview_at": "2026-01-01T09:00:00Z",
        "config": [
            {"name": "city", "type": "string", "default": "Tokyo", "help": "City name"},
            {"name": "days", "type": "integer", "default": 3, "help": "Forecast days"},
            {"name": "scale", "type": "number", "default": 1.5, "help": "Scale factor"},
            {"name": "invert", "type": "boolean", "default": False, "help": "Invert colors"},
        ],
        "tags": ["demo", "utility"],
    }
    data.update(overrides)
    return data


def _make_zip_bytes(entries: list[tuple[zipfile.ZipInfo, bytes]]) -> tuple[bytes, str]:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for info, data in entries:
            zf.writestr(info, data)
    raw = buf.getvalue()
    return raw, hashlib.sha256(raw).hexdigest()


def _zip_info(filename: str, *, mode: int = 0o100644) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(filename=filename, date_time=(2026, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = mode << 16
    return info


@contextlib.contextmanager
def _env_override(updates: Mapping[str, Optional[str]]):
    previous: dict[str, Optional[str]] = {k: os.environ.get(k) for k in updates}
    try:
        for k, v in updates.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        yield
    finally:
        for k, v in previous.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _run_cli(argv: list[str], env: Optional[Mapping[str, Optional[str]]] = None) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    ctx = _env_override(env) if env else contextlib.nullcontext()
    old_stdin = sys.stdin
    sys.stdin = io.StringIO("")
    try:
        with ctx, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
    finally:
        sys.stdin = old_stdin
    return code, out.getvalue(), err.getvalue()


class TestManifestAndConfig(unittest.TestCase):
    def test_valid_manifest_roundtrip_and_helpers(self) -> None:
        raw = _base_manifest_dict(entry="screen.py")
        manifest = parse_manifest(raw, expected_id="demo-app")
        self.assertEqual(manifest.entry_parts(), ("screen.py", "render"))
        self.assertEqual(manifest.parse_preview_time().year, 2026)
        self.assertEqual(manifest.parse_preview_time().tzname(), "UTC")
        self.assertEqual(parse_manifest(manifest.to_dict()), manifest)

    def test_config_field_rejects_bool_as_int_or_number(self) -> None:
        with self.assertRaises(ManifestError):
            ConfigField(name="count", field_type="integer", default=True)
        with self.assertRaises(ManifestError):
            ConfigField(name="ratio", field_type="number", default=False)
        with self.assertRaises(ManifestError):
            ConfigField(name="flag", field_type="boolean", default=1)
        with self.assertRaises(ManifestError):
            ConfigField(name="ratio", field_type="number", default=float("nan"))

    def test_resolve_config_strict_coercion(self) -> None:
        manifest = parse_manifest(_base_manifest_dict())
        resolved = manifest.resolve_config(
            {"city": "Kyoto", "days": "7", "scale": "2.25", "invert": "yes"}
        )
        self.assertEqual(resolved, {"city": "Kyoto", "days": 7, "scale": 2.25, "invert": True})
        self.assertIs(type(resolved["days"]), int)
        self.assertIs(type(resolved["scale"]), float)
        self.assertIs(type(resolved["invert"]), bool)

        for bad_override in (
            {"unknown": "1"},
            {"days": "3.5"},
            {"days": "true"},
            {"scale": "inf"},
            {"invert": "maybe"},
        ):
            with self.assertRaises(ManifestError):
                manifest.resolve_config(bad_override)

    def test_manifest_rejects_invalid_fields(self) -> None:
        bad_cases = [
            {"schema_version": 2},
            {"schema_version": True},
            {"id": "Bad_ID"},
            {"id": "a"},
            {"version": "1.0"},
            {"name": "   "},
            {"name": "x" * 61},
            {"summary": ""},
            {"description": "d" * 1001},
            {"author": ""},
            {"license": ""},
            {"entry": "../escape.py:render"},
            {"entry": "/abs.py:render"},
            {"entry": "sub\\app.py:render"},
            {"entry": "app.txt:render"},
            {"entry": "app.py:_private"},
            {"min_pixertool": "0.1"},
            {"requires": ["requests"]},
            {"network": ["https://api.open-meteo.com"]},
            {"network": ["bad host"]},
            {"network": ["api.example.com/path"]},
            {"orientation": "square"},
            {"refresh_minutes": 0},
            {"refresh_minutes": True},
            {"preview_at": "2026-01-01T09:00:00"},
            {"preview_at": "2026-01-01"},
            {"tags": []},
            {"tags": ["a", "b", "c", "d", "e", "f", "g"]},
            {"tags": ["UPPER"]},
            {"unknown_field": 123},
        ]
        for patch in bad_cases:
            with self.subTest(patch=patch):
                with self.assertRaises(ManifestError):
                    parse_manifest(_base_manifest_dict(**patch))

        with self.assertRaises(ManifestError):
            parse_manifest(_base_manifest_dict(), expected_id="other-id")


class TestPackagingAndSafeExtract(unittest.TestCase):
    def test_deterministic_zip_and_valid_extract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_dir = scaffold_app("det-app", parent_dir=root / "apps")
            zip1 = root / "out1.zip"
            zip2 = root / "out2.zip"
            sha1, files1 = pack_app_zip(app_dir, zip1, expected_id="det-app")
            sha2, files2 = pack_app_zip(app_dir, zip2, expected_id="det-app")
            self.assertEqual(sha1, sha2)
            self.assertEqual(files1, files2)
            self.assertEqual(zip1.read_bytes(), zip2.read_bytes())

            dest = root / "installed" / "det-app"
            safe_extract_zip(zip1.read_bytes(), sha1, files1, dest)
            self.assertTrue((dest / "app.py").is_file())
            self.assertTrue((dest / MANIFEST_FILENAME).is_file())

    def test_safe_extract_rejects_hash_and_path_attacks(self) -> None:
        payload = b"x = 1\n"
        payload_sha = hashlib.sha256(payload).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good_zip, good_sha = _make_zip_bytes([(_zip_info("app.py"), payload)])
            with self.assertRaises(SecurityError):
                safe_extract_zip(good_zip, "0" * 64, {"app.py": payload_sha}, root / "d1")

            with self.assertRaises(SecurityError):
                safe_extract_zip(good_zip, good_sha, {"app.py": "f" * 64}, root / "d2")

            with self.assertRaises(SecurityError):
                safe_extract_zip(
                    good_zip,
                    good_sha,
                    {"app.py": payload_sha, "missing.txt": payload_sha},
                    root / "d3",
                )

            attack_names = [
                "../evil.py",
                "/etc/evil.py",
                "sub\\evil.py",
                "C:evil.py",
                "setup.py",
                "pixer.py",
                "pyproject.toml",
                "hook.pth",
                "json.py",
                "run.sh",
            ]
            for bad_name in attack_names:
                with self.subTest(bad_name=bad_name):
                    zbytes, zsha = _make_zip_bytes([(_zip_info(bad_name), payload)])
                    with self.assertRaises(SecurityError):
                        safe_extract_zip(zbytes, zsha, {bad_name: payload_sha}, root / "dest")

            sym_zip, sym_sha = _make_zip_bytes([(_zip_info("link.py", mode=stat.S_IFLNK | 0o777), b"/etc/passwd")])
            with self.assertRaises(SecurityError):
                safe_extract_zip(sym_zip, sym_sha, {"link.py": hashlib.sha256(b"/etc/passwd").hexdigest()}, root / "sym")

            col_zip, col_sha = _make_zip_bytes([(_zip_info("app.py"), payload), (_zip_info("App.py"), payload)])
            with self.assertRaises(SecurityError):
                safe_extract_zip(col_zip, col_sha, {"app.py": payload_sha, "App.py": payload_sha}, root / "col")

            many_entries = [(_zip_info(f"f{i}.txt"), b"a") for i in range(MAX_FILES + 1)]
            many_zip, many_sha = _make_zip_bytes(many_entries)
            many_expected = {f"f{i}.txt": hashlib.sha256(b"a").hexdigest() for i in range(MAX_FILES + 1)}
            with self.assertRaises(SecurityError):
                safe_extract_zip(many_zip, many_sha, many_expected, root / "many")

            big_data = b"0" * (MAX_FILE_BYTES + 1)
            big_zip, big_sha = _make_zip_bytes([(_zip_info("huge.txt"), big_data)])
            with self.assertRaises(SecurityError):
                safe_extract_zip(big_zip, big_sha, {"huge.txt": hashlib.sha256(big_data).hexdigest()}, root / "big")

    def test_validate_app_dir_rejects_on_disk_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_dir = scaffold_app("sym-app", parent_dir=root)
            outside = root / "outside.txt"
            outside.write_text("secret", encoding="utf-8")
            (app_dir / "leak.txt").symlink_to(outside)
            with self.assertRaises(SecurityError):
                validate_app_dir(app_dir, expected_id="sym-app")


class TestAstAdvisories(unittest.TestCase):
    def test_detects_risky_imports_and_calls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "adv-app"
            app_dir.mkdir()
            (app_dir / "app.py").write_text(
                "\n".join(
                    [
                        "import subprocess",
                        "import socket",
                        "import os as _os",
                        "def render(ctx):",
                        "    eval('1+1')",
                        "    _os.system('echo hi')",
                        "    ctx.install_firmware(b'')",
                        "    read = ctx.now_playing",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            advisories = scan_python_advisories(app_dir)
            self.assertIn("uses subprocess", advisories)
            self.assertIn("uses socket", advisories)
            self.assertIn("calls eval", advisories)
            self.assertIn("calls os.system", advisories)
            self.assertIn("calls install_firmware", advisories)
            self.assertIn("reads now playing", advisories)

    def test_every_way_to_read_now_playing_is_an_advisory(self) -> None:
        for source in (
            "def render(ctx): return ctx.now_playing()",
            "import pixer.nowplaying as player",
            "from pixer import nowplaying as player",
            "from pixer.nowplaying import read",
            "import pixer; pixer.nowplaying.read()",
        ):
            with self.subTest(source=source), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "app.py").write_text(source + "\n", encoding="utf-8")
                self.assertEqual(scan_python_advisories(Path(tmp)), ("reads now playing",))

    def test_syntax_error_is_hard_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "broken-app"
            app_dir.mkdir()
            (app_dir / "app.py").write_text("def render(:\n", encoding="utf-8")
            with self.assertRaises(ManifestError):
                scan_python_advisories(app_dir)


class TestIsolatedWorker(unittest.TestCase):
    def _create_app(self, root: Path, app_id: str, code: str, **manifest_overrides: object) -> tuple[Path, AppManifest]:
        app_dir = root / app_id
        app_dir.mkdir(parents=True, exist_ok=True)
        manifest = parse_manifest(_base_manifest_dict(id=app_id, **manifest_overrides))
        (app_dir / MANIFEST_FILENAME).write_text(json.dumps(manifest.to_dict()), encoding="utf-8")
        (app_dir / "app.py").write_text(code, encoding="utf-8")
        return app_dir, manifest

    def test_renders_raw_frame_bytes_and_portrait_dimensions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = """
from pixer import FRAME_BYTES
def render(ctx):
    assert (ctx.width, ctx.height) == (1404, 1872)
    return b"\\xff" * FRAME_BYTES
"""
            app_dir, manifest = self._create_app(Path(tmp), "raw-bytes", code, orientation="portrait")
            packed = run_app_render(app_dir, manifest, preview=True)
            self.assertEqual(len(packed), FRAME_BYTES)
            self.assertEqual(packed, b"\xff" * FRAME_BYTES)
            self.assertFalse((app_dir / "__pycache__").exists())

    def test_preview_mode_blocks_outbound_network(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = """
import socket
from pixer import FRAME_BYTES
def render(ctx):
    socket.create_connection(("127.0.0.1", 9), timeout=1)
    return b"\\xff" * FRAME_BYTES
"""
            app_dir, manifest = self._create_app(Path(tmp), "net-app", code)
            with self.assertRaises(RenderError) as ctx_err:
                run_app_render(app_dir, manifest, preview=True)
            self.assertIn("PermissionError", str(ctx_err.exception))

    def test_worker_strips_secrets_and_prevents_module_shadowing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = """
import csv
import os
import pixer
from pixer import FRAME_BYTES

def render(ctx):
    assert "GITHUB_TOKEN" not in os.environ
    assert "AWS_SECRET_ACCESS_KEY" not in os.environ
    assert not hasattr(csv, "POISONED")
    assert not hasattr(pixer, "POISONED")
    return b"\\xee" * FRAME_BYTES
"""
            app_dir, manifest = self._create_app(Path(tmp), "iso-app", code)
            (app_dir / "csv.py").write_text("POISONED = True\n", encoding="utf-8")
            (app_dir / "pixer.py").write_text("POISONED = True\n", encoding="utf-8")
            with _env_override({"GITHUB_TOKEN": "ghp_secret", "AWS_SECRET_ACCESS_KEY": "aws_secret"}):
                packed = run_app_render(app_dir, manifest, preview=True)
            self.assertEqual(len(packed), FRAME_BYTES)


class TestCatalogSecurity(unittest.TestCase):
    def test_rejects_remote_plain_http_and_local_artifact_escape(self) -> None:
        with self.assertRaises(SecurityError):
            load_catalog("http://example.com/index.json")
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            site.mkdir()
            (Path(tmp) / "secret.txt").write_text("nope", encoding="utf-8")
            with self.assertRaises(SecurityError):
                fetch_artifact(str(site), "../secret.txt", max_bytes=1024)


class TestEndToEndLifecycle(unittest.TestCase):
    def test_full_cli_lifecycle_trust_retrust_and_zero_exec_preview(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apps_dir = root / "hub" / "apps"
            site_dir = root / "hub" / "site"
            tmpl_dir = root / "hub" / "template"
            tmpl_dir.mkdir(parents=True)
            (tmpl_dir / "index.html").write_text("<html>Pixer Hub</html>\n", encoding="utf-8")
            sim_dir = root / "sim"
            hub_env = {
                "PIXER_HUB_HOME": str(root / "home"),
                "PIXER_HUB_CONFIG": str(root / "config"),
                "PIXER_HUB_CATALOG": str(site_dir / "index.json"),
            }

            code, out, err = _run_cli(["new", "hello-clock", "--dir", str(apps_dir), "--author", "Bob"], hub_env)
            self.assertEqual(code, 0, err)
            app_dir = apps_dir / "hello-clock"
            self.assertTrue((app_dir / "app.py").is_file())

            canary_file = root / "canary.txt"
            (app_dir / "app.py").write_text(
                f"""from pathlib import Path
from pixer.render import CardSpec, render_card

def render(ctx):
    if not ctx.preview:
        Path({str(canary_file)!r}).write_text(str(ctx.config.get("headline", "")), encoding="utf-8")
    return render_card(CardSpec(title=str(ctx.config.get("headline", "Hi")), body="ok"), backend="bitmap")
""",
                encoding="utf-8",
            )

            check_png = root / "check-preview.png"
            code, out, err = _run_cli(["check", str(app_dir), "--out-png", str(check_png)], hub_env)
            self.assertEqual(code, 0, err)
            self.assertTrue(check_png.read_bytes().startswith(PNG_MAGIC))

            code, out, err = _run_cli(["check", str(apps_dir), "--all"], hub_env)
            self.assertEqual(code, 0, err)

            code, out, err = _run_cli(
                ["build", "--apps-dir", str(apps_dir), "--out-dir", str(site_dir), "--template-dir", str(tmpl_dir)],
                hub_env,
            )
            self.assertEqual(code, 0, err)
            self.assertTrue((site_dir / "index.json").is_file())
            self.assertTrue((site_dir / "index.html").is_file())

            code, out, err = _run_cli(["list", "--tag", "starter", "--offline-only", "--no-pillow", "--json"], hub_env)
            self.assertEqual(code, 0, err)
            listed = json.loads(out)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["manifest"]["id"], "hello-clock")
            zip_sha_v1 = listed[0]["zip_sha256"]

            code, out, err = _run_cli(["search", "Bob", "--json"], hub_env)
            self.assertEqual(code, 0, err)
            self.assertEqual(len(json.loads(out)), 1)

            code, out, err = _run_cli(["info", "hello-clock"], hub_env)
            self.assertEqual(code, 0, err)
            self.assertIn(zip_sha_v1, out)

            preview_out = root / "static-preview.png"
            code, out, err = _run_cli(["preview", "hello-clock", "-o", str(preview_out)], hub_env)
            self.assertEqual(code, 0, err)
            self.assertTrue(preview_out.read_bytes().startswith(PNG_MAGIC))
            self.assertFalse(canary_file.exists())

            preview_src = site_dir / "previews" / "hello-clock.png"
            orig_preview = preview_src.read_bytes()
            preview_src.write_bytes(orig_preview + b"tampered")
            with self.assertRaises(SecurityError):
                fetch_preview("hello-clock", catalog_source=str(site_dir))
            preview_src.write_bytes(orig_preview)

            code, out, err = _run_cli(["install", "hello-clock"], hub_env)
            self.assertEqual(code, 0, err)
            self.assertFalse(canary_file.exists())

            code, out, err = _run_cli(["installed", "--json"], hub_env)
            self.assertEqual(code, 0, err)
            inst_list = json.loads(out)
            self.assertEqual(len(inst_list), 1)
            self.assertFalse(inst_list[0]["trusted"])

            code, out, err = _run_cli(["run", "hello-clock", "--sim-dir", str(sim_dir), "--yes"], hub_env)
            self.assertEqual(code, 1)
            self.assertFalse(canary_file.exists())

            code, out, err = _run_cli(
                ["run", "hello-clock", "--sim-dir", str(sim_dir), "--trust-sha256", "0" * 64],
                hub_env,
            )
            self.assertEqual(code, 1)
            self.assertFalse(canary_file.exists())

            code, out, err = _run_cli(
                [
                    "run",
                    "hello-clock",
                    "--sim-dir",
                    str(sim_dir),
                    "--set",
                    "headline=Custom Title",
                    "--trust-sha256",
                    zip_sha_v1,
                ],
                hub_env,
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(canary_file.read_text(encoding="utf-8"), "Custom Title")
            sim_pngs = list(sim_dir.glob("*.png"))
            self.assertEqual(len(sim_pngs), 1)
            self.assertTrue(sim_pngs[0].read_bytes().startswith(PNG_MAGIC))

            code, out, err = _run_cli(["run", "hello-clock", "--sim-dir", str(sim_dir)], hub_env)
            self.assertEqual(code, 0, err)

            code, out, err = _run_cli(
                ["cron", "hello-clock", "--host", "192.0.2.42", "--firmware", "partial", "--multi-region",
                 "--schedule", "*/15 * * * *"],
                hub_env,
            )
            self.assertEqual(code, 0, err)
            self.assertIn("*/15 * * * *", out)
            self.assertIn("--multi-region", out)
            self.assertIn(f"--trust-sha256 {zip_sha_v1}", out)

            manifest_path = app_dir / MANIFEST_FILENAME
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest_data["version"] = "0.2.0"
            manifest_path.write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8")
            build_catalog(apps_dir, site_dir)

            code, out, err = _run_cli(["install", "hello-clock"], hub_env)
            self.assertEqual(code, 0, err)
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            installed_v2 = InstalledStore(paths.installed_index).get("hello-clock")
            self.assertIsNotNone(installed_v2)
            assert installed_v2 is not None
            self.assertNotEqual(installed_v2.zip_sha256, zip_sha_v1)

            code, out, err = _run_cli(["run", "hello-clock", "--sim-dir", str(sim_dir)], hub_env)
            self.assertEqual(code, 1)

            trust_store = TrustStore(paths.trust_file)
            prompt_log = io.StringIO()
            with self.assertRaises(TrustError):
                ensure_trusted(
                    installed_v2,
                    trust_store,
                    interactive=True,
                    input_fn=lambda _p: "n",
                    out_stream=prompt_log,
                )
            self.assertIn(installed_v2.zip_sha256, prompt_log.getvalue())

            ensure_trusted(
                installed_v2,
                trust_store,
                interactive=True,
                input_fn=lambda _p: "y",
                out_stream=io.StringIO(),
            )
            self.assertTrue(trust_store.is_trusted("hello-clock", installed_v2.zip_sha256))

            code, out, err = _run_cli(["remove", "hello-clock"], hub_env)
            self.assertEqual(code, 0, err)
            self.assertFalse(trust_store.is_trusted("hello-clock", installed_v2.zip_sha256))
            self.assertIsNone(InstalledStore(paths.installed_index).get("hello-clock"))
            self.assertFalse((paths.apps_dir / "hello-clock").exists())

            code, out, err = _run_cli(["remove", "hello-clock"], hub_env)
            self.assertEqual(code, 1)


def _decode_gray_png(png_bytes: bytes) -> tuple[int, int, bytes]:
    assert png_bytes.startswith(PNG_MAGIC)
    pos = 8
    width = height = 0
    idat_parts: list[bytes] = []
    while pos < len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        kind = png_bytes[pos + 4 : pos + 8]
        chunk_data = png_bytes[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, bit_depth, color_type, _, _, _ = struct.unpack(">IIBBBBB", chunk_data)
            assert bit_depth == 8 and color_type == 0
        elif kind == b"IDAT":
            idat_parts.append(chunk_data)
    raw = zlib.decompress(b"".join(idat_parts))
    stride = width + 1
    pixels = bytearray(width * height)
    for y in range(height):
        assert raw[y * stride] == 0
        pixels[y * width : (y + 1) * width] = raw[y * stride + 1 : (y + 1) * stride]
    return width, height, bytes(pixels)


class TestSecurityAndRegressionFixes(unittest.TestCase):
    def _create_app(self, root: Path, app_id: str, code: str, **manifest_overrides: object) -> tuple[Path, AppManifest]:
        app_dir = root / app_id
        app_dir.mkdir(parents=True, exist_ok=True)
        manifest = parse_manifest(_base_manifest_dict(id=app_id, **manifest_overrides))
        (app_dir / MANIFEST_FILENAME).write_text(json.dumps(manifest.to_dict(), indent=2) + "\n", encoding="utf-8")
        (app_dir / "app.py").write_text(code, encoding="utf-8")
        return app_dir, manifest

    def test_worker_registers_sys_modules_for_dataclass_and_starter_apps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = """from __future__ import annotations
import sys
import typing
from dataclasses import dataclass
from pixer import FRAME_BYTES

@dataclass(frozen=True)
class Entry:
    label: str
    count: int

def render(ctx):
    assert __name__ in sys.modules
    assert sys.modules[Entry.__module__] is sys.modules[__name__]
    hints = typing.get_type_hints(Entry)
    assert hints["label"] is str and hints["count"] is int
    _ = Entry("ok", 1)
    return b"\\xff" * FRAME_BYTES
"""
            app_dir, manifest = self._create_app(Path(tmp), "dc-app", code)
            packed = run_app_render(app_dir, manifest, preview=True)
            self.assertEqual(len(packed), FRAME_BYTES)

        repo_apps = Path(__file__).resolve().parents[1] / "hub" / "apps"
        expected_starters = {"daily-haiku", "dev-pomodoro", "pixel-garden", "year-progress"}
        found = {p.name for p in repo_apps.iterdir() if p.is_dir() and not p.name.startswith(".")}
        self.assertTrue(expected_starters.issubset(found))
        for starter in sorted(expected_starters):
            with self.subTest(starter=starter):
                report = check_app(repo_apps / starter, expected_id=starter)
                self.assertTrue(report.ok, f"{starter} failed: {report.errors}")
                self.assertIsNotNone(report.preview_png)

    def test_remove_app_rejects_traversal_and_symlinks_without_deleting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            paths.apps_dir.mkdir(parents=True)
            victim_dir = root / "victim"
            victim_dir.mkdir()
            victim_file = victim_dir / "keep.txt"
            victim_file.write_text("important", encoding="utf-8")

            for bad_id in ("..", "../victim", "/tmp/victim", "foo/bar", ""):
                with self.subTest(bad_id=bad_id):
                    with self.assertRaises(HubError):
                        remove_app(bad_id, paths=paths)
            self.assertTrue(victim_file.is_file())

            sym_app = paths.apps_dir / "sym-app"
            sym_app.symlink_to(victim_dir)
            with self.assertRaises(SecurityError):
                remove_app("sym-app", paths=paths)
            self.assertTrue(victim_file.is_file())
            self.assertTrue(sym_app.is_symlink())

    def test_ensure_trusted_explicit_sha_mismatch_overrides_existing_trust(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apps_dir = root / "apps"
            site_dir = root / "site"
            scaffold_app("trust-demo", parent_dir=apps_dir)
            build_catalog(apps_dir, site_dir)
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            installed = install_app("trust-demo", catalog_source=str(site_dir), paths=paths)
            trust_store = TrustStore(paths.trust_file)
            trust_store.approve(installed.app_id, installed.zip_sha256, version=installed.version)
            self.assertTrue(trust_store.is_trusted(installed.app_id, installed.zip_sha256))

            with self.assertRaises(TrustError):
                ensure_trusted(installed, trust_store, trust_sha256="0" * 64)

            ensure_trusted(installed, trust_store, trust_sha256=installed.zip_sha256)

    def test_install_verifies_on_disk_manifest_advisories_min_pixertool_and_force_readonly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apps_dir = root / "apps"
            site_dir = root / "site"
            code = """import subprocess
from pixer import FRAME_BYTES
def render(ctx):
    return b"\\xff" * FRAME_BYTES
"""
            self._create_app(apps_dir, "adv-check", code)
            build_catalog(apps_dir, site_dir)

            index_path = site_dir / "index.json"
            index_data = json.loads(index_path.read_text(encoding="utf-8"))
            index_data["apps"][0]["advisories"] = []
            index_path.write_text(json.dumps(index_data, indent=2), encoding="utf-8")

            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            installed = install_app("adv-check", catalog_source=str(site_dir), paths=paths)
            self.assertIn("uses subprocess", installed.advisories)
            app_py_mode = stat.S_IMODE((installed.install_dir / "app.py").stat().st_mode)
            self.assertEqual(app_py_mode, 0o444)

            reinstalled = install_app("adv-check", catalog_source=str(site_dir), paths=paths, force=True)
            self.assertEqual(reinstalled.zip_sha256, installed.zip_sha256)

            tampered = json.loads(index_path.read_text(encoding="utf-8"))
            tampered["apps"][0]["manifest"]["summary"] = "Catalog lied about summary"
            index_path.write_text(json.dumps(tampered, indent=2), encoding="utf-8")
            with self.assertRaises(SecurityError):
                install_app("adv-check", catalog_source=str(site_dir), paths=paths, force=True)

            future_data = json.loads(index_path.read_text(encoding="utf-8"))
            future_data["apps"][0]["manifest"]["summary"] = "A concise demo summary."
            future_data["apps"][0]["manifest"]["min_pixertool"] = "99.0.0"
            index_path.write_text(json.dumps(future_data, indent=2), encoding="utf-8")
            with self.assertRaises(HubError) as ctx_err:
                install_app("adv-check", catalog_source=str(site_dir), paths=paths, force=True)
            self.assertIn("99.0.0", str(ctx_err.exception))

    def test_run_installed_app_verifies_full_file_integrity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apps_dir = root / "apps"
            site_dir = root / "site"
            sim_dir = root / "sim"
            code = """from pixer import FRAME_BYTES
def render(ctx):
    return b"\\xff" * FRAME_BYTES
"""
            self._create_app(apps_dir, "int-app", code)
            build_catalog(apps_dir, site_dir)
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            installed = install_app("int-app", catalog_source=str(site_dir), paths=paths)
            TrustStore(paths.trust_file).approve(installed.app_id, installed.zip_sha256, version=installed.version)

            extra = installed.install_dir / "extra.txt"
            extra.write_text("sneaky", encoding="utf-8")
            with self.assertRaises(SecurityError):
                run_installed_app("int-app", paths=paths, sim_dir=sim_dir)
            extra.unlink()

            sym = installed.install_dir / "link.txt"
            sym.symlink_to(root)
            with self.assertRaises(SecurityError):
                run_installed_app("int-app", paths=paths, sim_dir=sim_dir)
            sym.unlink()

            app_py = installed.install_dir / "app.py"
            orig_bytes = app_py.read_bytes()
            os.chmod(app_py, 0o600)
            app_py.write_bytes(orig_bytes + b"# tampered\n")
            os.chmod(app_py, 0o444)
            with self.assertRaises(SecurityError):
                run_installed_app("int-app", paths=paths, sim_dir=sim_dir)

            os.chmod(app_py, 0o600)
            app_py.write_bytes(orig_bytes)
            os.chmod(app_py, 0o444)
            outputs = run_installed_app("int-app", paths=paths, sim_dir=sim_dir)
            self.assertEqual(len(outputs), 1)
            self.assertTrue(remove_app("int-app", paths=paths))

    def test_safe_redirect_handler_blocks_https_downgrade(self) -> None:
        handler = _SafeRedirectHandler()
        req = urllib.request.Request("https://example.com/index.json")
        with self.assertRaises(SecurityError):
            handler.redirect_request(req, None, 302, "Found", {}, "http://example.com/index.json")
        with self.assertRaises(SecurityError):
            handler.redirect_request(req, None, 302, "Found", {}, "http://127.0.0.1/index.json")
        ok = handler.redirect_request(req, None, 302, "Found", {}, "https://cdn.example.com/index.json")
        self.assertIsNotNone(ok)
        assert ok is not None
        self.assertEqual(ok.full_url, "https://cdn.example.com/index.json")

    def test_safe_extract_zip_rejects_disallowed_compression_oversize_and_unicode_collision(self) -> None:
        payload = b"hello\n"
        payload_sha = hashlib.sha256(payload).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for comp_type in (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
                with self.subTest(compress_type=comp_type):
                    buf = io.BytesIO()
                    with zipfile.ZipFile(buf, "w", compression=comp_type) as zf:
                        info = _zip_info("app.py")
                        info.compress_type = comp_type
                        zf.writestr(info, payload, compress_type=comp_type)
                    zbytes = buf.getvalue()
                    zsha = hashlib.sha256(zbytes).hexdigest()
                    with self.assertRaises(SecurityError):
                        safe_extract_zip(zbytes, zsha, {"app.py": payload_sha}, root / f"c{comp_type}")

            chunk_data = b"\x00" * (2 * 1024 * 1024)
            chunk_sha = hashlib.sha256(chunk_data).hexdigest()
            entries = [(_zip_info(f"p{i}.txt"), chunk_data) for i in range(3)]
            total_zip, total_sha = _make_zip_bytes(entries)
            self.assertGreater(3 * len(chunk_data), MAX_TOTAL_BYTES)
            with self.assertRaises(SecurityError):
                safe_extract_zip(
                    total_zip,
                    total_sha,
                    {f"p{i}.txt": chunk_sha for i in range(3)},
                    root / "oversize",
                )

            nfc_name = "caf\u00e9.txt"
            nfd_name = "cafe\u0301.txt"
            uni_zip, uni_sha = _make_zip_bytes([(_zip_info(nfc_name), payload), (_zip_info(nfd_name), payload)])
            with self.assertRaises(SecurityError):
                safe_extract_zip(
                    uni_zip,
                    uni_sha,
                    {nfc_name: payload_sha, nfd_name: payload_sha},
                    root / "uni",
                )

    def test_portrait_preview_png_exports_1404x1872_with_correct_orientation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = """import pixer_upload as _pixer

def render(ctx):
    assert (ctx.width, ctx.height) == (1404, 1872)
    levels = bytearray([15] * (ctx.width * ctx.height))
    for y in range(20, 60):
        for x in range(100, 140):
            levels[y * ctx.width + x] = 0
    return _pixer.pack_4bit(bytes(levels), ctx.width, ctx.height)
"""
            app_dir, _ = self._create_app(Path(tmp), "portrait-app", code, orientation="portrait")
            report = check_app(app_dir, expected_id="portrait-app")
            self.assertTrue(report.ok, report.errors)
            self.assertIsNotNone(report.preview_png)
            assert report.preview_png is not None

            width, height, pixels = _decode_gray_png(report.preview_png)
            self.assertEqual((width, height), _pixer.PORTRAIT_SIZE)
            self.assertEqual(pixels[30 * width + 110], 0)
            self.assertEqual(pixels[110 * width + 30], 255)
            self.assertEqual(pixels[(height - 30) * width + (width - 110)], 255)

    def test_validate_app_dir_rejects_symlink_root_and_ignores_ds_store_and_pycache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_dir = scaffold_app("clean-app", parent_dir=root)
            (app_dir / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")
            pycache = app_dir / "__pycache__"
            pycache.mkdir()
            (pycache / "app.cpython-313.pyc").write_bytes(b"bytecode")

            _, hashes = validate_app_dir(app_dir, expected_id="clean-app")
            self.assertNotIn(".DS_Store", hashes)
            self.assertFalse(any("__pycache__" in k for k in hashes))

            out_zip = root / "clean-app.zip"
            _, packed_hashes = pack_app_zip(app_dir, out_zip, expected_id="clean-app")
            self.assertEqual(hashes, packed_hashes)
            with zipfile.ZipFile(out_zip, "r") as zf:
                names = zf.namelist()
            self.assertNotIn(".DS_Store", names)
            self.assertFalse(any("__pycache__" in n for n in names))

            sym_root = root / "sym-root"
            sym_root.symlink_to(app_dir)
            with self.assertRaises(SecurityError):
                validate_app_dir(sym_root, expected_id="clean-app")

    def test_check_app_rejects_nondeterministic_preview(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = """import random
from pixer import FRAME_BYTES

def render(ctx):
    return random.randbytes(FRAME_BYTES)
"""
            app_dir, _ = self._create_app(Path(tmp), "noisy-app", code)
            report = check_app(app_dir, expected_id="noisy-app")
            self.assertFalse(report.ok)
            self.assertTrue(any("non-deterministic" in err for err in report.errors), report.errors)

    def test_cron_escaping_newlines_python_path_env_and_non_exact_schedule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apps_dir = root / "apps"
            site_dir = root / "site"
            code = """from pixer import FRAME_BYTES
def render(ctx):
    return b"\\xff" * FRAME_BYTES
"""
            self._create_app(apps_dir, "cron-app", code, refresh_minutes=90)
            build_catalog(apps_dir, site_dir)
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            installed = install_app("cron-app", catalog_source=str(site_dir), paths=paths)

            with self.assertRaises(HubError):
                format_cron_line(installed, host="10.1.7.102")

            with self.assertRaises(HubError):
                format_cron_line(installed, host="10.1.7.102", schedule="0 * * * *\necho pwned")

            with self.assertRaises(HubError):
                format_cron_line(installed, host="10.1.7.102", schedule="0 * * * *", set_overrides=["city=Tokyo\n* * * * * id"])

            with _env_override({"PIXER_HUB_HOME": str(paths.data_home), "PIXER_HUB_CONFIG": str(paths.config_home)}):
                line = format_cron_line(
                    installed,
                    host="10.1.7.102",
                    schedule="0 */2 * * *",
                    set_overrides=["city=100% Rain"],
                )
            self.assertTrue(line.startswith("0 */2 * * * "))
            self.assertIn(f"PIXER_HUB_HOME={paths.data_home}", line)
            self.assertIn(f"PIXER_HUB_CONFIG={paths.config_home}", line)
            self.assertIn(sys.executable, line)
            self.assertIn("-m pixer.hub run cron-app", line)
            self.assertIn(r"100\% Rain", line)

    def test_build_catalog_staged_matches_single_shot_and_pack_does_not_execute(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apps_dir = root / "apps"
            tmpl_dir = root / "template"
            tmpl_dir.mkdir()
            (tmpl_dir / "index.html").write_text("<html>Hub</html>\n", encoding="utf-8")
            marker = root / "executed.flag"
            code = f"""from pathlib import Path
from pixer import FRAME_BYTES

def render(ctx):
    Path({str(marker)!r}).write_text("ran", encoding="utf-8")
    return b"\\xaa" * FRAME_BYTES
"""
            self._create_app(apps_dir, "stage-app", code)

            staged_out = root / "site-staged"
            code_pack, _, err_pack = _run_cli(
                [
                    "build",
                    "--stage",
                    "pack",
                    "--apps-dir",
                    str(apps_dir),
                    "--out-dir",
                    str(staged_out),
                    "--repo-url",
                    "https://github.com/example/repo",
                ]
            )
            self.assertEqual(code_pack, 0, err_pack)
            self.assertFalse(marker.exists())
            self.assertTrue((staged_out / "pack-manifest.json").is_file())

            code_render, _, err_render = _run_cli(
                ["build", "--stage", "render", "--out-dir", str(staged_out)]
            )
            self.assertEqual(code_render, 0, err_render)
            self.assertTrue(marker.exists())
            self.assertTrue((staged_out / "previews" / "stage-app.png").is_file())

            marker.unlink()
            code_asm, _, err_asm = _run_cli(
                [
                    "build",
                    "--stage",
                    "assemble",
                    "--out-dir",
                    str(staged_out),
                    "--template-dir",
                    str(tmpl_dir),
                ]
            )
            self.assertEqual(code_asm, 0, err_asm)
            self.assertFalse(marker.exists())
            self.assertFalse((staged_out / "pack-manifest.json").exists())

            all_out = root / "site-all"
            build_catalog(
                apps_dir,
                all_out,
                template_dir=tmpl_dir,
                repo_url="https://github.com/example/repo",
                stage="all",
            )

            staged_files = {
                p.relative_to(staged_out).as_posix(): p.read_bytes()
                for p in sorted(staged_out.rglob("*"))
                if p.is_file()
            }
            all_files = {
                p.relative_to(all_out).as_posix(): p.read_bytes()
                for p in sorted(all_out.rglob("*"))
                if p.is_file()
            }
            self.assertEqual(staged_files, all_files)

    def test_resolve_catalog_source_emits_local_fallback_notice_and_cli_catches_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            local_index = root / "hub" / "site" / "index.json"
            local_index.parent.mkdir(parents=True)
            local_index.write_text('{"schema_version": 1, "apps": []}\n', encoding="utf-8")

            old_cwd = Path.cwd()
            err = io.StringIO()
            try:
                os.chdir(root)
                with _env_override({"PIXER_HUB_CATALOG": None}), contextlib.redirect_stderr(err):
                    resolved = resolve_catalog_source()
            finally:
                os.chdir(old_cwd)
            self.assertEqual(resolved, str(Path("hub") / "site" / "index.json"))
            self.assertIn("using local catalog", err.getvalue())

            code, _, cli_err = _run_cli(["remove", "../escape"])
            self.assertEqual(code, 1)
            self.assertIn("pixer-hub:", cli_err)

    def test_assemble_previews_dir_isolation_and_strict_png_reencode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apps_dir = root / "apps"
            code = """from pixer import FRAME_BYTES
def render(ctx):
    return b"\\xaa" * FRAME_BYTES
"""
            self._create_app(apps_dir, "iso-preview", code, orientation="landscape")

            def _fresh_pack_and_render(name: str) -> tuple[Path, Path]:
                out_dir = root / f"site-{name}"
                previews_dir = root / f"untrusted-{name}"
                build_catalog(apps_dir, out_dir, stage="pack")
                build_catalog(apps_dir, out_dir, stage="render")
                shutil.move(str(out_dir / "previews"), str(previews_dir))
                self.assertFalse((out_dir / "previews").exists())
                return out_dir, previews_dir

            out_dir, previews_dir = _fresh_pack_and_render("evil-html")
            (previews_dir / "evil.html").write_text("<script>alert(1)</script>", encoding="utf-8")
            with self.assertRaises(SecurityError):
                build_catalog(apps_dir, out_dir, previews_dir=previews_dir, stage="assemble")
            self.assertFalse((out_dir / "previews" / "evil.html").exists())

            out_dir, previews_dir = _fresh_pack_and_render("symlink")
            (previews_dir / "link.png").symlink_to(previews_dir / "iso-preview.png")
            with self.assertRaises(SecurityError):
                build_catalog(apps_dir, out_dir, previews_dir=previews_dir, stage="assemble")

            out_dir, previews_dir = _fresh_pack_and_render("wrong-dims")
            wrong_png = _pixer.gray_png(b"\x0f" * (1404 * 1872), 1404, 1872, frame="iso-preview")
            (previews_dir / "iso-preview.png").write_bytes(wrong_png)
            with self.assertRaises(SecurityError):
                build_catalog(apps_dir, out_dir, previews_dir=previews_dir, stage="assemble")

            out_dir, previews_dir = _fresh_pack_and_render("truncated")
            raw_valid = (previews_dir / "iso-preview.png").read_bytes()
            (previews_dir / "iso-preview.png").write_bytes(raw_valid[:40])
            with self.assertRaises(SecurityError):
                build_catalog(apps_dir, out_dir, previews_dir=previews_dir, stage="assemble")

            out_dir, previews_dir = _fresh_pack_and_render("reencode-clean")
            noisy_png = _pixer.gray_png(
                _pixer.unpack_4bit(b"\xaa" * FRAME_BYTES, 1872, 1404),
                1872,
                1404,
                frame="iso-preview",
                notes={"untrusted": "strip-me"},
            )
            self.assertIn(b"strip-me", noisy_png)
            (previews_dir / "iso-preview.png").write_bytes(noisy_png)

            code_asm, _, err_asm = _run_cli(
                [
                    "build",
                    "--stage",
                    "assemble",
                    "--apps-dir",
                    str(apps_dir),
                    "--out-dir",
                    str(out_dir),
                    "--previews-dir",
                    str(previews_dir),
                ]
            )
            self.assertEqual(code_asm, 0, err_asm)
            canonical_path = out_dir / "previews" / "iso-preview.png"
            self.assertTrue(canonical_path.is_file())
            canonical_bytes = canonical_path.read_bytes()
            self.assertNotIn(b"strip-me", canonical_bytes)
            index_data = json.loads((out_dir / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(
                index_data["apps"][0]["preview_sha256"],
                hashlib.sha256(canonical_bytes).hexdigest(),
            )

    def test_installed_app_default_files_and_no_mappingproxy_dataclass_defaults(self) -> None:
        manifest = parse_manifest(_base_manifest_dict())
        rec = InstalledApp(
            app_id=manifest.id,
            version=manifest.version,
            zip_sha256="a" * 64,
            install_dir=Path("/tmp/demo"),
            installed_at="2026-01-01T00:00:00Z",
            advisories=(),
            catalog_source="local",
            manifest=manifest,
        )
        self.assertIsInstance(rec.files, types.MappingProxyType)
        self.assertEqual(dict(rec.files), {})

        for _, obj in inspect.getmembers(hub_mod, inspect.isclass):
            if obj.__module__ == hub_mod.__name__ and dataclasses.is_dataclass(obj):
                for dc_field in dataclasses.fields(obj):
                    self.assertNotIsInstance(
                        dc_field.default,
                        types.MappingProxyType,
                        f"{obj.__name__}.{dc_field.name} must not use MappingProxyType as default",
                    )

    def test_multi_region_simulator_exports_only_the_changed_areas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            self._create_app(root / "apps", "diff-app", 'def render(ctx): return b"\\xff" * 1314144')
            build_catalog(root / "apps", root / "site")
            app = install_app("diff-app", catalog_source=str(root / "site"), paths=paths)
            blank = b"\xff" * FRAME_BYTES
            target = bytearray(blank)
            target[936 * 90 + 700] = target[936 * 1320 + 700] = 0
            frames = [blank, bytes(target), bytes(target)]
            with mock.patch.object(hub_mod, "run_app_render", side_effect=frames), \
                    mock.patch.object(hub_mod.time, "sleep", side_effect=[None, None, StopIteration()]):
                with self.assertRaises(StopIteration):
                    run_installed_app("diff-app", paths=paths, sim_dir=root / "sim", every=1, multi_region=True,
                                      trust_sha256=app.zip_sha256)
            files = sorted((root / "sim").glob("*.png"))
            self.assertEqual([f.stem.split("_")[-1] for f in files], ["full", "partial", "partial"])
            width, height, pixels = _decode_gray_png(files[-1].read_bytes())
            self.assertEqual(_pixer.pack_4bit(bytes(p // 17 for p in pixels), width, height), bytes(target))

    def test_run_and_cron_reject_invalid_frame_ports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            self._create_app(root / "apps", "loop-app", 'def render(ctx): return b"\\xff" * 1314144')
            build_catalog(root / "apps", root / "site")
            app = install_app("loop-app", catalog_source=str(root / "site"), paths=paths)
            for port in (-1, 0, 65536, True):
                with self.subTest(port=port), self.assertRaisesRegex(HubError, "port"):
                    format_cron_line(app, host="frame", port=port)
                with self.subTest(port=port), mock.patch.object(hub_mod, "run_app_render", side_effect=AssertionError), \
                        self.assertRaisesRegex(HubError, "port"):
                    run_installed_app("loop-app", paths=paths, host="frame", port=port, every=1,
                                      trust_sha256=app.zip_sha256)

    def test_frame_commands_validate_tcp_port(self) -> None:
        parser = hub_mod.build_parser()
        for command in ("run", "preview", "cron"):
            args = [command, "loop-app", "--host", "frame", "--port"]
            for port in (-1, 0, 65536):
                with self.subTest(command=command, port=port), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as caught:
                        parser.parse_args([*args, str(port)])
                    self.assertEqual(caught.exception.code, 2)
            for port in (1, 65535):
                with self.subTest(command=command, port=port):
                    self.assertEqual(parser.parse_args([*args, str(port)]).port, port)

    def test_run_every_sends_fresh_frame_after_connect_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            self._create_app(root / "apps", "loop-app", 'def render(ctx): return b"\\xff" * 1314144')
            build_catalog(root / "apps", root / "site")
            app = install_app("loop-app", catalog_source=str(root / "site"), paths=paths)
            sent = io.BytesIO()
            connection = mock.MagicMock()
            sock = connection.__enter__.return_value
            sock.sendall.side_effect = sent.write
            sock.recv.return_value = b"#end1#"
            cached = b"\xff" * FRAME_BYTES
            stale = b"\x11" * FRAME_BYTES
            fresh = b"\x00" + cached[1:]
            frames = [cached, stale, fresh, fresh]
            with mock.patch.object(_pixer, "SHOWN_PATH", root / "shown.png"), \
                    mock.patch.object(_pixer.socket, "create_connection",
                                      side_effect=[connection, TimeoutError(), connection]) as connect, \
                    mock.patch.object(hub_mod, "run_app_render", side_effect=frames), \
                    mock.patch.object(hub_mod.time, "sleep", side_effect=[None] * 3 + [KeyboardInterrupt()]) as sleep, \
                    contextlib.redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(KeyboardInterrupt):
                    run_installed_app("loop-app", paths=paths, host="frame", every=0.01, multi_region=True,
                                      flash=False, trust_sha256=app.zip_sha256)
            self.assertIn("frame:6000", errors.getvalue())
            self.assertTrue(sent.getvalue().endswith(fresh + b"#MOVE#3"))
            self.assertEqual(sleep.call_args_list, [mock.call(n) for n in (0.01, 1, 0.01, 0.01)])
            self.assertEqual(connect.call_count, 3)

    def test_run_every_backs_off_until_a_successful_upload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            self._create_app(root / "apps", "loop-app", 'def render(ctx): return b"\\xff" * 1314144')
            build_catalog(root / "apps", root / "site")
            app = install_app("loop-app", catalog_source=str(root / "site"), paths=paths)
            env = {"PIXER_HUB_HOME": str(paths.data_home), "PIXER_HUB_CONFIG": str(paths.config_home)}
            args = ["run", "loop-app", "--host", "frame", "--port", "6001", "--trust-sha256", app.zip_sha256]
            connection = mock.MagicMock()
            sock = connection.__enter__.return_value
            stalled = mock.MagicMock()
            stalled.__enter__.return_value.sendall.side_effect = [BrokenPipeError("broken pipe"), TimeoutError("send timeout")]
            sock.recv.side_effect = [ConnectionResetError("reset"), b"#end1#"]
            attempts = [
                ConnectionRefusedError("refused"), OSError(errno.ENETUNREACH, "network unreachable"),
                stalled, stalled, connection, connection, TimeoutError(), PermissionError("denied"),
            ]
            with mock.patch.object(_pixer, "SHOWN_PATH", root / "shown.png"), \
                    mock.patch.object(_pixer.socket, "create_connection", side_effect=attempts), \
                    mock.patch.object(hub_mod, "run_app_render", return_value=b"\xff" * FRAME_BYTES), \
                    mock.patch.object(hub_mod.time, "sleep") as sleep:
                code, _, errors = _run_cli(args + ["--every", "10", "--clean"], env)
            self.assertEqual(code, 1)
            self.assertIn("denied", errors)
            self.assertEqual(sleep.call_args_list, [mock.call(n) for n in (10, 20, 40, 60, 60, 10, 10)])
            warnings = [line for line in errors.splitlines() if "Retrying" in line]
            self.assertEqual(len(warnings), 6)
            self.assertTrue(all("frame:6001" in line for line in warnings))
            self.assertIn("send timeout", warnings[3])
            self.assertIn("60", warnings[3])
            self.assertIn("connection timed out", warnings[-1])
            self.assertEqual(errors.count("connection restored"), 1)
            self.assertNotIn("factory-reset", errors)
            self.assertEqual(sock.sendall.call_args, mock.call(b"#MOVE#d"))

    def test_ctrl_c_stops_without_a_traceback(self) -> None:
        with mock.patch.object(hub_mod, "run_installed_app", side_effect=KeyboardInterrupt), \
                contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(main(["run", "loop-app", "--host", "frame", "--every", "1"]), 130)
        self.assertEqual(errors.getvalue(), "\npixer-hub: stopped\n")

    def test_upload_disconnect_only_recovers_with_every(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            self._create_app(root / "apps", "loop-app", 'def render(ctx): return b"\\xff" * 1314144')
            build_catalog(root / "apps", root / "site")
            app = install_app("loop-app", catalog_source=str(root / "site"), paths=paths)
            blank = b"\xff" * FRAME_BYTES
            fresh = b"\x11" * FRAME_BYTES
            for failure in ("close", "send", "partial_ack"):
                failed = mock.MagicMock()
                sock = failed.__enter__.return_value
                disconnected = OSError(errno.ENOTCONN, "not connected")
                if failure == "send":
                    sock.sendall.side_effect = disconnected
                elif failure == "partial_ack":
                    sock.recv.side_effect = [b"#en", disconnected] * 2
                else:
                    sock.recv.side_effect = [b"", b"#en", b""]
                sent = io.BytesIO()
                restored = mock.MagicMock()
                restored.__enter__.return_value.sendall.side_effect = sent.write
                restored.__enter__.return_value.recv.return_value = b"#end1#"
                with self.subTest(failure=failure), \
                        mock.patch.object(_pixer, "SHOWN_PATH", root / f"{failure}.png"), \
                        mock.patch.object(_pixer.socket, "create_connection", side_effect=[failed, failed, restored]), \
                        mock.patch.object(hub_mod, "run_app_render", side_effect=[blank, blank, fresh]), \
                        mock.patch.object(hub_mod.time, "sleep", side_effect=[None, KeyboardInterrupt()]) as sleep, \
                        contextlib.redirect_stderr(io.StringIO()) as errors:
                    with self.assertRaises(_pixer.PixerError):
                        run_installed_app("loop-app", paths=paths, host="frame", trust_sha256=app.zip_sha256)
                    with self.assertRaises(KeyboardInterrupt):
                        run_installed_app("loop-app", paths=paths, host="frame", every=90, multi_region=True,
                                          trust_sha256=app.zip_sha256)
                    self.assertEqual(sleep.call_args_list, [mock.call(90), mock.call(90)])
                    self.assertIn("Retrying", errors.getvalue())
                    self.assertNotIn("factory-reset", errors.getvalue())
                    self.assertIn(fresh, sent.getvalue())

    def test_run_every_rechecks_integrity_before_each_iteration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            apps_dir = root / "apps"
            site_dir = root / "site"
            sim_dir = root / "sim"
            code = """from pixer import FRAME_BYTES
def render(ctx):
    return b"\\xff" * FRAME_BYTES
"""
            self._create_app(apps_dir, "loop-app", code)
            build_catalog(apps_dir, site_dir)
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            installed = install_app("loop-app", catalog_source=str(site_dir), paths=paths)
            TrustStore(paths.trust_file).approve(installed.app_id, installed.zip_sha256, version=installed.version)

            app_py = installed.install_dir / "app.py"
            orig_bytes = app_py.read_bytes()

            def _tamper_on_sleep(_seconds: float) -> None:
                os.chmod(app_py, 0o600)
                app_py.write_bytes(orig_bytes + b"# tampered between ticks\n")
                os.chmod(app_py, 0o444)

            with mock.patch("pixer.hub.time.sleep", side_effect=_tamper_on_sleep):
                with self.assertRaises(SecurityError):
                    run_installed_app("loop-app", paths=paths, sim_dir=sim_dir, every=0.1)
            self.assertEqual(len(list(sim_dir.glob("*.png"))), 1)

            os.chmod(app_py, 0o600)
            app_py.write_bytes(orig_bytes)
            os.chmod(app_py, 0o444)

            fake_update = mock.Mock(kind="full", sent=FRAME_BYTES)
            fake_frame = mock.Mock()
            fake_frame.show.return_value = fake_update
            with mock.patch("pixer.hub.Pixer", return_value=fake_frame):
                with mock.patch("pixer.hub.time.sleep", side_effect=_tamper_on_sleep):
                    with self.assertRaises(SecurityError):
                        run_installed_app("loop-app", paths=paths, host="127.0.0.1", every=0.1)
            self.assertEqual(fake_frame.show.call_count, 1)

    def test_trailing_newline_rejected_on_ids_semver_tags_and_sha256(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            with self.assertRaises(HubError):
                remove_app("demo-app\n", paths=paths)
            with self.assertRaises(HubError):
                install_app("demo-app\n", catalog_source=str(root), paths=paths)
            for patch in (
                {"id": "demo-app\n"},
                {"version": "1.0.0\n"},
                {"min_pixertool": "0.1.0\n"},
                {"tags": ["demo\n"]},
                {"license": "MIT\n"},
            ):
                with self.subTest(patch=patch):
                    with self.assertRaises(ManifestError):
                        parse_manifest(_base_manifest_dict(**patch))

            trust = TrustStore(paths.trust_file)
            with self.assertRaises(SecurityError):
                trust.approve("demo-app", ("a" * 64) + "\n", version="1.0.0")

    def test_directory_component_case_collision_rejected_in_dir_and_zip(self) -> None:
        payload = b"hello\n"
        payload_sha = hashlib.sha256(payload).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            col_zip, col_sha = _make_zip_bytes(
                [(_zip_info("Assets/a.txt"), payload), (_zip_info("assets/b.txt"), payload)]
            )
            with self.assertRaises(SecurityError):
                safe_extract_zip(
                    col_zip,
                    col_sha,
                    {"Assets/a.txt": payload_sha, "assets/b.txt": payload_sha},
                    root / "zip-dir-col",
                )

            app_dir = scaffold_app("dir-col", parent_dir=root / "apps")
            upper_dir = app_dir / "Assets"
            lower_dir = app_dir / "assets"
            upper_dir.mkdir()
            (upper_dir / "a.txt").write_bytes(payload)
            if not lower_dir.exists():
                lower_dir.mkdir()
                (lower_dir / "b.txt").write_bytes(payload)
                with self.assertRaises(SecurityError):
                    validate_app_dir(app_dir, expected_id="dir-col")
            else:
                alt_dir = root / "alt-lower"
                alt_dir.mkdir()
                (alt_dir / "b.txt").write_bytes(payload)
                real_scandir = os.scandir

                class _FakeDirEntry:
                    def __init__(self, name: str, path: Path) -> None:
                        self.name = name
                        self.path = str(path)

                    def is_symlink(self) -> bool:
                        return False

                    def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
                        return os.stat(self.path, follow_symlinks=follow_symlinks)

                def _fake_scandir(path: object):
                    entries = list(real_scandir(path))
                    if Path(path) == app_dir:
                        entries.append(_FakeDirEntry("assets", alt_dir))
                    return entries

                with mock.patch("pixer.hub.os.scandir", side_effect=_fake_scandir):
                    with self.assertRaises(SecurityError):
                        validate_app_dir(app_dir, expected_id="dir-col")

    def test_zip_encrypted_corrupt_crc_installed_store_and_stale_version_cleanup(self) -> None:
        payload = b"x = 1\n"
        payload_sha = hashlib.sha256(payload).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            good_zip, _ = _make_zip_bytes([(_zip_info("app.py"), payload)])
            enc_buf = bytearray(good_zip)
            lfh_idx = enc_buf.find(b"PK\x03\x04")
            cd_idx = enc_buf.find(b"PK\x01\x02")
            self.assertNotEqual(lfh_idx, -1)
            self.assertNotEqual(cd_idx, -1)
            enc_buf[lfh_idx + 6] |= 0x01
            enc_buf[cd_idx + 8] |= 0x01
            enc_zip = bytes(enc_buf)
            enc_sha = hashlib.sha256(enc_zip).hexdigest()
            with self.assertRaises(SecurityError) as enc_err:
                safe_extract_zip(enc_zip, enc_sha, {"app.py": payload_sha}, root / "enc")
            self.assertIn("encrypted", str(enc_err.exception))

            corrupt_buf = bytearray(good_zip)
            corrupt_buf[cd_idx + 16] ^= 0xFF
            bad_crc_zip = bytes(corrupt_buf)
            bad_crc_sha = hashlib.sha256(bad_crc_zip).hexdigest()
            with self.assertRaises(SecurityError) as crc_err:
                safe_extract_zip(bad_crc_zip, bad_crc_sha, {"app.py": payload_sha}, root / "crc")
            self.assertIn("Bad CRC-32", str(crc_err.exception))

            bad_index = root / "installed.json"
            bad_index.write_text(
                json.dumps({"schema_version": 1, "apps": {"demo-app": {"manifest": _base_manifest_dict()}}}),
                encoding="utf-8",
            )
            with self.assertRaises(HubError) as ctx_err:
                InstalledStore(bad_index).list_all()
            self.assertIn("corrupt installed index", str(ctx_err.exception))

            apps_dir = root / "apps"
            site_dir = root / "site"
            paths = HubPaths(data_home=root / "home", config_home=root / "config")
            app_dir = scaffold_app("up-app", parent_dir=apps_dir)
            build_catalog(apps_dir, site_dir)
            v1 = install_app("up-app", catalog_source=str(site_dir), paths=paths)
            self.assertTrue(v1.install_dir.is_dir())

            manifest_path = app_dir / MANIFEST_FILENAME
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest_data["version"] = "0.2.0"
            manifest_path.write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8")
            build_catalog(apps_dir, site_dir)
            v2 = install_app("up-app", catalog_source=str(site_dir), paths=paths)

            self.assertNotEqual(v1.install_dir, v2.install_dir)
            self.assertTrue(v2.install_dir.is_dir())
            self.assertFalse(v1.install_dir.exists())
            remaining = [p.name for p in (paths.apps_dir / "up-app").iterdir()]
            self.assertEqual(remaining, [v2.install_dir.name])


if __name__ == "__main__":
    unittest.main()
