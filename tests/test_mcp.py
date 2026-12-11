from __future__ import annotations

import base64
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pixer  # noqa: E402
import pixer_upload  # noqa: E402
from pixer import mcp  # noqa: E402


def decode_gray_png(data: bytes) -> tuple[int, int, bytes]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    chunks, at = {}, 8
    while at < len(data):
        length, kind = struct.unpack(">I4s", data[at : at + 8])
        chunks[kind] = data[at + 8 : at + 8 + length]
        at += 12 + length
    width, height, depth, color = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    assert (depth, color) == (8, 0)
    raw = zlib.decompress(chunks[b"IDAT"])
    stride = width + 1
    pixels = b"".join(raw[y * stride + 1 : (y + 1) * stride] for y in range(height))
    return width, height, pixels


def call_tool(server: mcp.McpServer, name: str, arguments: dict, req_id: int = 1) -> tuple[dict, dict, Optional[bytes]]:
    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    assert response is not None and "result" in response, response
    result = response["result"]
    content = result["content"]
    payload = json.loads(content[0]["text"])
    image_bytes = None
    if len(content) > 1:
        assert content[1]["type"] == "image"
        assert content[1]["mimeType"] == "image/png"
        image_bytes = base64.b64decode(content[1]["data"])
    return result, payload, image_bytes


class ConfigTests(unittest.TestCase):
    def test_from_env_reads_variables_and_honors_overrides(self):
        env = {
            "PIXER_HOST": "10.1.7.102",
            "PIXER_PORT": "6001",
            "PIXER_FIRMWARE": "waveform",
            "PIXER_DITHER": "bayer",
            "PIXER_MIN_BATTERY": "25",
            "PIXER_SIM_DIR": "/tmp/pixer-sim-test",
            "PIXER_LOCK_WAIT": "15.5",
        }
        with unittest.mock.patch.dict(os.environ, env, clear=False):
            cfg = mcp.McpConfig.from_env()
            self.assertEqual(cfg.host, "10.1.7.102")
            self.assertEqual(cfg.port, 6001)
            self.assertEqual(cfg.firmware, "waveform")
            self.assertEqual(cfg.dither, "bayer")
            self.assertEqual(cfg.min_battery, 25)
            self.assertEqual(cfg.sim_dir, Path("/tmp/pixer-sim-test"))
            self.assertEqual(cfg.lock_wait, 15.5)

            overridden = mcp.McpConfig.from_env(
                host="10.0.0.5", port=6000, firmware="partial", min_battery=10, lock_wait=12.0
            )
            self.assertEqual(overridden.host, "10.0.0.5")
            self.assertEqual(overridden.port, 6000)
            self.assertEqual(overridden.firmware, "partial")
            self.assertEqual(overridden.min_battery, 10)
            self.assertEqual(overridden.lock_wait, 12.0)

    def test_config_rejects_invalid_values(self):
        self.assertEqual(mcp.McpConfig().lock_wait, mcp.DEFAULT_MCP_LOCK_WAIT)
        with self.assertRaises(ValueError):
            mcp.McpConfig(port=0)
        with self.assertRaises(ValueError):
            mcp.McpConfig(firmware="custom")
        with self.assertRaises(ValueError):
            mcp.McpConfig(dither="invalid")
        with self.assertRaises(ValueError):
            mcp.McpConfig(min_battery=101)
        for bad_wait in (0, -1, float("nan"), float("inf"), True):
            with self.subTest(lock_wait=bad_wait), self.assertRaises(ValueError):
                mcp.McpConfig(lock_wait=bad_wait)


class ProtocolLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = mcp.McpServer(mcp.McpConfig(sim_dir=Path(self.tmp.name)))

    def tearDown(self):
        self.tmp.cleanup()

    def test_initialize_negotiates_version_and_capabilities(self):
        for requested, expected in (
            ("2025-03-26", "2025-03-26"),
            ("2024-11-05", "2024-11-05"),
            ("2099-01-01", "2025-03-26"),
        ):
            with self.subTest(requested=requested):
                resp = self.server.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {"protocolVersion": requested, "capabilities": {}},
                    }
                )
                assert resp is not None
                result = resp["result"]
                self.assertEqual(result["protocolVersion"], expected)
                self.assertEqual(result["serverInfo"]["name"], "pixer")
                self.assertIn("tools", result["capabilities"])
                self.assertIn("resources", result["capabilities"])
                self.assertIn("prompts", result["capabilities"])
                self.assertIn("1872x1404", result["instructions"])

    def test_notifications_return_none_and_ping_succeeds(self):
        self.assertIsNone(
            self.server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )
        self.assertIsNone(
            self.server.handle_message({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}})
        )
        ping = self.server.handle_message({"jsonrpc": "2.0", "id": "p1", "method": "ping"})
        self.assertEqual(ping, {"jsonrpc": "2.0", "id": "p1", "result": {}})

    def test_unknown_method_and_invalid_params_return_jsonrpc_errors(self):
        unknown = self.server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "no/such/method"})
        self.assertEqual(unknown["error"]["code"], -32601)

        bad_params = self.server.handle_message(
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "nonexistent_tool"}}
        )
        self.assertEqual(bad_params["error"]["code"], -32602)

        bad_envelope = self.server.handle_message({"jsonrpc": "1.0", "id": 4, "method": "ping"})
        self.assertEqual(bad_envelope["error"]["code"], -32600)

        bad_type_params = self.server.handle_message({"jsonrpc": "2.0", "id": 5, "method": "ping", "params": [1, 2]})
        self.assertEqual(bad_type_params["error"]["code"], -32602)

    def test_tools_list_exposes_all_ten_safe_tools_with_schemas(self):
        resp = self.server.handle_message({"jsonrpc": "2.0", "id": 10, "method": "tools/list"})
        tools = resp["result"]["tools"]
        names = [tool["name"] for tool in tools]
        expected = [
            "pixer_discover",
            "pixer_status",
            "pixer_get_screen",
            "pixer_show_text",
            "pixer_show_card",
            "pixer_show_dashboard",
            "pixer_show_image",
            "pixer_send_region",
            "pixer_clear",
            "pixer_plan_update",
        ]
        self.assertEqual(names, expected)
        for forbidden in ("install_firmware", "pixer_install_firmware", "setup_wifi", "pixer_setup_wifi"):
            self.assertNotIn(forbidden, names)
        for tool in tools:
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertIn("annotations", tool)
            self.assertIn("readOnlyHint", tool["annotations"])

    def test_jsonrpc_batch_requests_and_internal_error_resilience(self):
        mixed = self.server.handle_message(
            [
                {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            ]
        )
        self.assertEqual(
            mixed,
            [
                {"jsonrpc": "2.0", "id": 1, "result": {}},
                {"jsonrpc": "2.0", "id": 2, "result": {}},
            ],
        )

        only_notifications = self.server.handle_message(
            [
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "method": "notifications/cancelled"},
            ]
        )
        self.assertIsNone(only_notifications)

        empty_batch = self.server.handle_message([])
        self.assertEqual(empty_batch["error"]["code"], -32600)

        with unittest.mock.patch.dict(self.server._rpc_handlers, {"ping": unittest.mock.Mock(side_effect=RuntimeError("boom"))}):
            err = self.server.handle_message({"jsonrpc": "2.0", "id": 99, "method": "ping"})
        self.assertEqual(err, {"jsonrpc": "2.0", "id": 99, "error": {"code": -32603, "message": "internal server error"}})


class SimBackendParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sim_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_full_after_expiry_forces_replace_in_preview_and_show(self):
        backend = mcp.SimBackend(self.sim_dir, firmware="partial", full_after=60.0)
        img1 = pixer.render_text(pixer.TextSpec(body="12:00"), backend="bitmap")
        img2 = pixer.render_text(pixer.TextSpec(body="12:01"), backend="bitmap")
        img3 = pixer.render_text(pixer.TextSpec(body="12:02"), backend="bitmap")

        with unittest.mock.patch.object(pixer.time, "time", return_value=1000.0), \
                unittest.mock.patch.object(mcp.time, "time", return_value=1000.0):
            first = backend.show(img1)
            self.assertEqual((first.kind, first.waveform), ("full", pixer.REPLACE))
            early_preview = backend.preview(img2)
            self.assertEqual((early_preview.update.kind, early_preview.update.waveform), ("region", pixer.FAST))
            early_show = backend.show(img2)
            self.assertEqual((early_show.kind, early_show.waveform), ("region", pixer.FAST))

        with unittest.mock.patch.object(pixer.time, "time", return_value=1060.0), \
                unittest.mock.patch.object(mcp.time, "time", return_value=1060.0):
            due_preview = backend.preview(img3)
            self.assertEqual((due_preview.update.kind, due_preview.update.waveform), ("full", pixer.REPLACE))
            due_show = backend.show(img3)
            self.assertEqual((due_show.kind, due_show.waveform), ("full", pixer.REPLACE))
            self.assertEqual(backend.info().fast_updates, 0)

    def test_send_fast_full_frame_clears_full_at_so_next_show_flashes_replace(self):
        backend = mcp.SimBackend(self.sim_dir, firmware="partial", full_after=60.0)
        img1 = pixer.render_text(pixer.TextSpec(body="A"), backend="bitmap")
        img2 = pixer.render_text(pixer.TextSpec(body="B"), backend="bitmap")

        backend.send(img1, waveform="3")
        self.assertIsNone(backend.info().shown_at)
        planned = backend.preview(img2)
        self.assertEqual((planned.update.kind, planned.update.waveform), ("full", pixer.REPLACE))
        updated = backend.show(img2)
        self.assertEqual((updated.kind, updated.waveform), ("full", pixer.REPLACE))
        self.assertIsNotNone(backend.info().shown_at)

    def test_waveform_firmware_fast_full_increments_fast_updates_and_respects_full_every(self):
        backend = mcp.SimBackend(self.sim_dir, firmware="waveform", full_after=None, full_every=2)
        frames = [
            pixer.render_text(pixer.TextSpec(body=f"12:0{idx}"), backend="bitmap")
            for idx in range(4)
        ]
        u0 = backend.show(frames[0])
        self.assertEqual((u0.kind, u0.waveform, backend.info().fast_updates), ("full", pixer.REPLACE, 0))
        u1 = backend.show(frames[1])
        self.assertEqual((u1.kind, u1.waveform, backend.info().fast_updates), ("full", pixer.FAST, 1))
        u2 = backend.show(frames[2])
        self.assertEqual((u2.kind, u2.waveform, backend.info().fast_updates), ("full", pixer.FAST, 2))
        u3 = backend.show(frames[3])
        self.assertEqual((u3.kind, u3.waveform, backend.info().fast_updates), ("full", pixer.REPLACE, 0))


class HardwareBackendAndInfoTests(unittest.TestCase):
    def test_hardware_backend_caches_pixer_clients_and_passes_lock_wait(self):
        cfg = mcp.McpConfig(host="10.1.7.102", port=6000, firmware="partial", dither="none", lock_wait=12.5)
        backend = mcp.HardwareBackend(cfg)

        c1 = backend._client()
        c2 = backend._client()
        self.assertIs(c1, c2)
        self.assertEqual(c1.lock_wait, 12.5)

        c_bayer = backend._client(dither="bayer")
        self.assertIsNot(c1, c_bayer)
        self.assertIs(c_bayer, backend._client(dither="bayer"))
        self.assertEqual(c_bayer.lock_wait, 12.5)

        c_other = backend._client(host="10.1.7.103", port=6001)
        self.assertIsNot(c1, c_other)
        self.assertEqual((c_other.host, c_other.port, c_other.lock_wait), ("10.1.7.103", 6001, 12.5))

    def test_device_info_distinguishes_unconfigured_busy_and_error(self):
        unconfigured = mcp.McpServer(mcp.McpConfig())
        unconf_res = unconfigured.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": "pixer://device/info"}}
        )["result"]["contents"][0]
        unconf_data = json.loads(unconf_res["text"])
        self.assertEqual(unconf_data["mode"], "hardware")
        self.assertFalse(unconf_data["configured"])
        self.assertIn("PIXER_HOST", unconf_data["error"])

        configured = mcp.McpServer(mcp.McpConfig(host="10.1.7.102"))
        with unittest.mock.patch.object(configured.backend, "info", side_effect=pixer.FrameBusy("frame is busy")):
            busy_res = configured.handle_message(
                {"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "pixer://device/info"}}
            )["result"]["contents"][0]
        busy_data = json.loads(busy_res["text"])
        self.assertTrue(busy_data["configured"])
        self.assertTrue(busy_data["busy"])
        self.assertFalse(busy_data["reachable"])
        self.assertIn("busy", busy_data["error"])

        with unittest.mock.patch.object(configured.backend, "info", side_effect=pixer.PixerError("connection reset")):
            err_res = configured.handle_message(
                {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "pixer://device/info"}}
            )["result"]["contents"][0]
        err_data = json.loads(err_res["text"])
        self.assertTrue(err_data["configured"])
        self.assertFalse(err_data["reachable"])
        self.assertNotIn("busy", err_data)


class SimulatorWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sim_dir = Path(self.tmp.name)
        self.server = mcp.McpServer(mcp.McpConfig(sim_dir=self.sim_dir, firmware="partial"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_status_dry_run_partial_noop_and_screen_resources(self):
        _, status, _ = call_tool(self.server, "pixer_status", {})
        self.assertEqual(status["mode"], "sim")
        self.assertTrue(status["reachable"])
        self.assertFalse(status["has_shown"])
        self.assertEqual(status["battery"], 100)

        _, screen_empty, img_empty = call_tool(self.server, "pixer_get_screen", {})
        self.assertFalse(screen_empty["has_screen"])
        self.assertIsNone(img_empty)

        empty_res = self.server.handle_message(
            {"jsonrpc": "2.0", "id": 20, "method": "resources/read", "params": {"uri": "pixer://screen/current"}}
        )
        self.assertIn("error", empty_res)

        _, dry, dry_png = call_tool(
            self.server,
            "pixer_show_text",
            {"title": "Clock", "body": "12:00", "dry_run": True, "backend": "bitmap"},
        )
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["render_backend"], "bitmap")
        self.assertEqual(dry["update"]["kind"], "full")
        self.assertIsNotNone(dry_png)
        w, h, _ = decode_gray_png(dry_png)
        self.assertEqual((w, h), (1872, 1404))
        self.assertEqual(list(self.sim_dir.glob("*.png")), [])
        self.assertFalse(self.server.backend.info().has_shown)

        _, first, first_png = call_tool(
            self.server,
            "pixer_show_text",
            {"title": "Clock", "body": "12:00", "backend": "bitmap"},
        )
        self.assertFalse(first["dry_run"])
        self.assertEqual(first["update"]["kind"], "full")
        self.assertIsNone(first_png)
        self.assertTrue(first["output_path"].endswith("frame_001_full.png"))
        self.assertTrue(Path(first["output_path"]).is_file())

        _, second, _ = call_tool(
            self.server,
            "pixer_show_text",
            {"title": "Clock", "body": "12:01", "backend": "bitmap"},
        )
        self.assertEqual(second["update"]["kind"], "region")
        self.assertEqual(second["update"]["waveform"], "3")
        self.assertIsNotNone(second["update"]["region"])
        self.assertTrue(second["output_path"].endswith("frame_002_partial.png"))
        self.assertTrue(Path(second["output_path"]).is_file())

        _, third, _ = call_tool(
            self.server,
            "pixer_show_text",
            {"title": "Clock", "body": "12:01", "backend": "bitmap"},
        )
        self.assertEqual(third["update"]["kind"], "none")
        self.assertEqual(third["update"]["sent"], 0)
        self.assertNotIn("output_path", third)
        self.assertEqual(len(list(self.sim_dir.glob("*.png"))), 2)

        _, screen, screen_png = call_tool(self.server, "pixer_get_screen", {})
        self.assertTrue(screen["has_screen"])
        self.assertIsNotNone(screen_png)
        sw, sh, spixels = decode_gray_png(screen_png)
        self.assertEqual((sw, sh), (1872, 1404))
        self.assertIn(0, spixels)

        res_list = self.server.handle_message({"jsonrpc": "2.0", "id": 21, "method": "resources/list"})
        uris = [item["uri"] for item in res_list["result"]["resources"]]
        self.assertEqual(uris, ["pixer://device/info", "pixer://device/capabilities", "pixer://screen/current"])

        info_res = self.server.handle_message(
            {"jsonrpc": "2.0", "id": 22, "method": "resources/read", "params": {"uri": "pixer://device/info"}}
        )["result"]["contents"][0]
        info_data = json.loads(info_res["text"])
        self.assertTrue(info_data["has_shown"])
        self.assertEqual(info_data["fast_updates"], 1)

        cap_res = self.server.handle_message(
            {"jsonrpc": "2.0", "id": 23, "method": "resources/read", "params": {"uri": "pixer://device/capabilities"}}
        )["result"]["contents"][0]
        cap_data = json.loads(cap_res["text"])
        self.assertEqual(cap_data["panel"]["width"], 1872)
        self.assertEqual(cap_data["panel"]["height"], 1404)

        screen_res = self.server.handle_message(
            {"jsonrpc": "2.0", "id": 24, "method": "resources/read", "params": {"uri": "pixer://screen/current"}}
        )["result"]["contents"][0]
        self.assertEqual(screen_res["mimeType"], "image/png")
        rw, rh, _ = decode_gray_png(base64.b64decode(screen_res["blob"]))
        self.assertEqual((rw, rh), (1872, 1404))

    def test_card_dashboard_and_non_ascii_warning(self):
        _, card, card_png = call_tool(
            self.server,
            "pixer_show_card",
            {
                "title": "Build #42",
                "badge": "PASS",
                "body": "All checks succeeded.",
                "items": ["Unit tests: 48/48", "Lint clean"],
                "progress": 0.75,
                "footer": "main",
                "include_image": True,
                "backend": "bitmap",
            },
        )
        self.assertEqual(card["render_backend"], "bitmap")
        self.assertNotIn("warning", card)
        self.assertIsNotNone(card_png)
        self.assertEqual(decode_gray_png(card_png)[:2], (1872, 1404))

        _, dash, dash_png = call_tool(
            self.server,
            "pixer_show_dashboard",
            {
                "title": "系统状态",
                "subtitle": "早间看板",
                "sections": [
                    {"title": "CPU", "value": "24%", "detail": "4 cores"},
                    {"title": "Tasks", "items": ["Deploy", "Verify"]},
                ],
                "include_image": True,
                "backend": "bitmap",
            },
        )
        self.assertEqual(dash["render_backend"], "bitmap")
        self.assertIn("warning", dash)
        self.assertIn("Pillow", dash["warning"])
        self.assertIsNotNone(dash_png)
        self.assertEqual(decode_gray_png(dash_png)[:2], (1872, 1404))

    def test_show_image_base64_send_region_plan_update_and_clear(self):
        raw_dark = b"\x22" * pixer.FRAME_BYTES
        b64_raw = base64.b64encode(raw_dark).decode("ascii")

        _, planned, plan_png = call_tool(
            self.server,
            "pixer_plan_update",
            {"image_base64": b64_raw},
        )
        self.assertTrue(planned["dry_run"])
        self.assertEqual(planned["update"]["kind"], "full")
        self.assertIsNone(plan_png)
        self.assertFalse(self.server.backend.info().has_shown)

        fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        data_url = "data:image/png;base64," + base64.b64encode(fake_png).decode("ascii")
        with unittest.mock.patch.object(
            pixer_upload, "build_payload", return_value=(raw_dark, 1872, 1404)
        ) as mocked_build:
            _, shown, _ = call_tool(
                self.server,
                "pixer_show_image",
                {"image_base64": data_url, "dither": "none"},
            )
            mocked_build.assert_called_once()
        self.assertEqual(shown["update"]["kind"], "full")
        self.assertTrue(self.server.backend.info().has_shown)

        _, text_plan, text_plan_png = call_tool(
            self.server,
            "pixer_plan_update",
            {"text": {"body": "Preview only", "backend": "bitmap"}, "include_image": True},
        )
        self.assertEqual(text_plan["render_backend"], "bitmap")
        self.assertIsNotNone(text_plan_png)
        self.assertEqual(len(list(self.sim_dir.glob("*.png"))), 1)

        _, sent, _ = call_tool(
            self.server,
            "pixer_send_region",
            {
                "image_base64": base64.b64encode(b"\xff" * pixer.FRAME_BYTES).decode("ascii"),
                "waveform": "3",
                "region": {"x": 64, "y": 64, "width": 256, "height": 128},
            },
        )
        self.assertEqual(sent["update"]["kind"], "region")
        self.assertEqual(sent["update"]["waveform"], "3")
        self.assertFalse(self.server.backend.info().has_shown)

        _, after_region, _ = call_tool(
            self.server,
            "pixer_show_text",
            {"body": "After region", "backend": "bitmap"},
        )
        self.assertEqual(after_region["update"]["kind"], "full")

        _, cleared, _ = call_tool(self.server, "pixer_clear", {})
        self.assertEqual(cleared["update"]["kind"], "full")
        self.assertEqual(cleared["update"]["waveform"], "d")
        png = self.server.backend.shown_png()
        assert png is not None
        _, _, pixels = decode_gray_png(png)
        self.assertEqual(set(pixels), {255})

    def test_discover_and_error_handling(self):
        with unittest.mock.patch.object(mcp, "discover", return_value=["10.1.7.102", "10.1.7.103"]):
            _, found, _ = call_tool(self.server, "pixer_discover", {"network": "10.1.7.0/24", "port": 6000})
        self.assertEqual(found["hosts"], ["10.1.7.102", "10.1.7.103"])
        self.assertEqual(found["count"], 2)

        res_bad_font, err_font, _ = call_tool(
            self.server, "pixer_show_text", {"body": "Hi", "font_size": 0, "backend": "bitmap"}
        )
        self.assertTrue(res_bad_font.get("isError"))
        self.assertIn("error", err_font)

        _, status_data, _ = call_tool(self.server, "pixer_status", {})
        self.assertIsInstance(status_data["pillow_available"], bool)
        self.assertEqual(status_data["sim_dir"], str(self.sim_dir))

        res_bad_progress, err_progress, _ = call_tool(
            self.server, "pixer_show_card", {"title": "Bad", "progress": 1.5, "backend": "bitmap"}
        )
        self.assertTrue(res_bad_progress.get("isError"))
        self.assertIn("error", err_progress)

        res_bad_b64, err_b64, _ = call_tool(
            self.server, "pixer_show_image", {"image_base64": "%%%not-base64%%%"}
        )
        self.assertTrue(res_bad_b64.get("isError"))
        self.assertIn("error", err_b64)

        hw_server = mcp.McpServer(mcp.McpConfig())
        res_no_host, err_no_host, _ = call_tool(hw_server, "pixer_status", {})
        self.assertTrue(res_no_host.get("isError"))
        self.assertIn("PIXER_HOST", err_no_host["error"])


class PromptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = mcp.McpServer(mcp.McpConfig(sim_dir=Path(self.tmp.name)))

    def tearDown(self):
        self.tmp.cleanup()

    def test_prompts_list_and_get(self):
        listed = self.server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "prompts/list"})["result"]["prompts"]
        self.assertEqual([p["name"] for p in listed], ["pixer_briefing", "pixer_notification", "pixer_display_note"])

        briefing = self.server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prompts/get",
                "params": {"name": "pixer_briefing", "arguments": {"topic": "Release Readiness"}},
            }
        )["result"]
        self.assertIn("Release Readiness", briefing["messages"][0]["content"]["text"])

        notif = self.server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "prompts/get",
                "params": {"name": "pixer_notification", "arguments": {"title": "Deploy Done", "details": "v1.2"}},
            }
        )["result"]
        self.assertIn("Deploy Done", notif["messages"][0]["content"]["text"])

        note = self.server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "prompts/get",
                "params": {"name": "pixer_display_note", "arguments": {"message": "Back at 15:00"}},
            }
        )["result"]
        self.assertIn("Back at 15:00", note["messages"][0]["content"]["text"])

        missing_arg = self.server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "prompts/get",
                "params": {"name": "pixer_display_note", "arguments": {}},
            }
        )
        self.assertEqual(missing_arg["error"]["code"], -32602)


class TransportTests(unittest.TestCase):
    def test_serve_stdio_in_memory_handles_parse_error_recursion_and_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = mcp.McpServer(mcp.McpConfig(sim_dir=Path(tmp)))
            inp = io.StringIO(
                "\n"
                + "{not valid json\n"
                + json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"})
                + "\n"
                + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
                + "\n"
            )
            out = io.StringIO()
            rc = mcp.serve_stdio(server, stdin=inp, stdout=out)
            self.assertEqual(rc, 0)
            lines = [json.loads(line) for line in out.getvalue().splitlines()]
            self.assertEqual(len(lines), 2)
            self.assertEqual(lines[0]["error"]["code"], -32700)
            self.assertEqual(lines[1], {"jsonrpc": "2.0", "id": 1, "result": {}})

            real_loads = json.loads

            def loads_with_recursion(raw: str):
                if raw == '{"deep":true}':
                    raise RecursionError("maximum recursion depth exceeded")
                return real_loads(raw)

            rec_in = io.StringIO(
                '{"deep":true}\n' + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}) + "\n"
            )
            rec_out = io.StringIO()
            with unittest.mock.patch.object(mcp.json, "loads", side_effect=loads_with_recursion):
                rc = mcp.serve_stdio(server, stdin=rec_in, stdout=rec_out)
            self.assertEqual(rc, 0)
            rec_lines = [json.loads(line) for line in rec_out.getvalue().splitlines()]
            self.assertEqual(len(rec_lines), 2)
            self.assertEqual(rec_lines[0]["error"]["code"], -32700)
            self.assertEqual(rec_lines[1], {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_serve_stdio_uses_utf8_over_ascii_wrapped_buffers(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = mcp.McpServer(mcp.McpConfig(sim_dir=Path(tmp)))
            request = {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "prompts/get",
                "params": {"name": "pixer_display_note", "arguments": {"message": "你好，墨水屏"}},
            }
            raw_in = io.BytesIO((json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8"))
            raw_out = io.BytesIO()
            ascii_in = io.TextIOWrapper(raw_in, encoding="ascii")
            ascii_out = io.TextIOWrapper(raw_out, encoding="ascii")
            with unittest.mock.patch.object(sys, "stdin", ascii_in), \
                    unittest.mock.patch.object(sys, "stdout", ascii_out):
                rc = mcp.serve_stdio(server)
            self.assertEqual(rc, 0)
            self.assertFalse(raw_in.closed)
            self.assertFalse(raw_out.closed)
            reply = json.loads(raw_out.getvalue().decode("utf-8"))
            self.assertEqual(reply["id"], 7)
            self.assertIn("你好，墨水屏", reply["result"]["messages"][0]["content"]["text"])
            ascii_in.detach()
            ascii_out.detach()

    def test_http_routing_and_security_enforcement(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = mcp.McpServer(mcp.McpConfig(sim_dir=Path(tmp)))
            loopback_headers = {"Host": "127.0.0.1:8765"}
            json_headers = {"Host": "127.0.0.1:8765", "Content-Type": "application/json"}

            status, _, body = mcp.handle_http_request(server, "GET", "/health", headers=loopback_headers)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"ok": True, "server": "pixer", "mode": "sim"})

            status, _, body = mcp.handle_http_request(
                server,
                "POST",
                "/mcp",
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8"),
                headers=json_headers,
            )
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"jsonrpc": "2.0", "id": 1, "result": {}})

            status, _, body = mcp.handle_http_request(
                server,
                "POST",
                "/mcp",
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode("utf-8"),
                headers={"Host": "localhost:8765", "Content-Type": "application/json; charset=utf-8"},
            )
            self.assertEqual(status, 202)
            self.assertEqual(body, b"")

            status, _, body = mcp.handle_http_request(
                server,
                "POST",
                "/mcp",
                json.dumps([{"jsonrpc": "2.0", "method": "notifications/initialized"}]).encode("utf-8"),
                headers=json_headers,
            )
            self.assertEqual(status, 202)
            self.assertEqual(body, b"")

            status, _, body = mcp.handle_http_request(server, "POST", "/mcp", b"{bad", headers=json_headers)
            self.assertEqual(status, 400)
            self.assertEqual(json.loads(body)["error"]["code"], -32700)

            with unittest.mock.patch.object(
                mcp.json, "loads", side_effect=RecursionError("maximum recursion depth exceeded")
            ):
                status, _, body = mcp.handle_http_request(
                    server, "POST", "/mcp", b'{"deep":true}', headers=json_headers
                )
            self.assertEqual(status, 400)
            self.assertEqual(json.loads(body)["error"]["code"], -32700)

            status, _, _ = mcp.handle_http_request(server, "GET", "/unknown", headers=loopback_headers)
            self.assertEqual(status, 404)

            with unittest.mock.patch.object(mcp, "MAX_HTTP_BODY_BYTES", 8):
                status, _, body = mcp.handle_http_request(
                    server, "POST", "/mcp", b'{"jsonrpc":"2.0"}', headers=json_headers
                )
                self.assertEqual(status, 413)
                self.assertIn("too large", json.loads(body)["error"])

            for bad_headers in ({}, {"Host": "evil.com:8765"}, {"Host": "127.0.0.1@evil.com"}):
                with self.subTest(host_headers=bad_headers):
                    status, _, body = mcp.handle_http_request(server, "GET", "/health", headers=bad_headers)
                    self.assertEqual(status, 403)
                    self.assertEqual(json.loads(body), {"error": "forbidden host"})

            for bad_origin in ("https://evil.example", "null", "file:///etc/passwd"):
                with self.subTest(origin=bad_origin):
                    status, _, body = mcp.handle_http_request(
                        server,
                        "POST",
                        "/mcp",
                        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8"),
                        headers={**json_headers, "Origin": bad_origin},
                    )
                    self.assertEqual(status, 403)
                    self.assertEqual(json.loads(body), {"error": "forbidden origin"})

            status, _, body = mcp.handle_http_request(
                server,
                "POST",
                "/mcp",
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8"),
                headers={**json_headers, "Origin": "http://127.0.0.1:3000"},
            )
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["result"], {})

            for method in ("GET", "DELETE"):
                with self.subTest(method=method):
                    status, resp_headers, body = mcp.handle_http_request(
                        server, method, "/mcp", headers=loopback_headers
                    )
                    self.assertEqual(status, 405)
                    self.assertEqual(resp_headers.get("Allow"), "POST")
                    self.assertEqual(json.loads(body), {"error": "method not allowed"})

            for ct_headers in (loopback_headers, {**loopback_headers, "Content-Type": "text/plain"}):
                with self.subTest(ct_headers=ct_headers):
                    status, _, body = mcp.handle_http_request(
                        server,
                        "POST",
                        "/mcp",
                        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8"),
                        headers=ct_headers,
                    )
                    self.assertEqual(status, 415)
                    self.assertEqual(json.loads(body), {"error": "unsupported media type"})

            ping_body = json.dumps({"jsonrpc": "2.0", "id": 5, "method": "ping"}).encode("utf-8")
            for auth_headers in (
                json_headers,
                {**json_headers, "Authorization": "Bearer wrong"},
                {**json_headers, "Authorization": "Bearer é-non-ascii"},
            ):
                with self.subTest(auth_headers=auth_headers):
                    status, resp_headers, body = mcp.handle_http_request(
                        server, "POST", "/mcp", ping_body, headers=auth_headers, auth_token="secret-token"
                    )
                    self.assertEqual(status, 401)
                    self.assertEqual(resp_headers.get("WWW-Authenticate"), "Bearer")
                    self.assertEqual(json.loads(body), {"error": "unauthorized"})

            status, _, body = mcp.handle_http_request(
                server,
                "POST",
                "/mcp",
                ping_body,
                headers={**json_headers, "Authorization": "Bearer 秘钥"},
                auth_token="秘钥",
            )
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["result"], {})

            lan_hosts = mcp._parse_allowed_hosts("10.1.7.50,myhost.local", "0.0.0.0")
            self.assertNotIn("0.0.0.0", lan_hosts)
            self.assertIn("10.1.7.50", lan_hosts)
            self.assertIn("myhost.local", lan_hosts)

            httpd = mcp.create_http_server(server, host="127.0.0.1", port=0, auth_token="secret-token")
            try:
                handler_cls = httpd.RequestHandlerClass
                self.assertEqual(handler_cls.timeout, 30.0)
                handler = handler_cls.__new__(handler_cls)
                handler.path = "/mcp"
                handler.headers = {"Host": "127.0.0.1:8765", "Content-Type": "application/json", "Content-Length": "33554432"}
                handler.rfile = unittest.mock.Mock()
                written: list[tuple[int, dict[str, str], bytes]] = []
                handler._write = lambda st, hdrs, b, **kw: written.append((st, dict(hdrs), b))
                handler.do_POST()
                handler.rfile.read.assert_not_called()
                self.assertEqual(written[0][0], 401)
            finally:
                httpd.server_close()

            status, _, body = mcp.handle_http_request(
                server,
                "POST",
                "/mcp",
                ping_body,
                headers={**json_headers, "Authorization": "Bearer secret-token"},
                auth_token="secret-token",
            )
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"jsonrpc": "2.0", "id": 5, "result": {}})

            status, _, _ = mcp.handle_http_request(
                server, "GET", "/health", headers=loopback_headers, auth_token="secret-token"
            )
            self.assertEqual(status, 200)

    def test_non_loopback_http_bind_requires_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = mcp.McpServer(mcp.McpConfig(sim_dir=Path(tmp)))
            with self.assertRaises(ValueError):
                mcp.create_http_server(server, host="0.0.0.0", port=0)

            stderr = io.StringIO()
            with unittest.mock.patch.dict(os.environ, {}, clear=False), \
                    unittest.mock.patch.object(sys, "stderr", stderr):
                os.environ.pop("PIXER_MCP_TOKEN", None)
                rc = mcp.main(["--sim-dir", tmp, "--transport", "http", "--http-host", "0.0.0.0"])
            self.assertEqual(rc, 2)
            self.assertIn("--http-token", stderr.getvalue())

            with unittest.mock.patch.object(mcp, "serve_http", return_value=0) as mocked_serve:
                rc = mcp.main(
                    ["--sim-dir", tmp, "--transport", "http", "--http-host", "0.0.0.0", "--http-token", "tok123"]
                )
            self.assertEqual(rc, 0)
            mocked_serve.assert_called_once()
            self.assertEqual(mocked_serve.call_args.kwargs["host"], "0.0.0.0")
            self.assertEqual(mocked_serve.call_args.kwargs["auth_token"], "tok123")

    def test_http_live_socket_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = mcp.McpServer(mcp.McpConfig(sim_dir=Path(tmp)))
            try:
                httpd = mcp.create_http_server(server, host="127.0.0.1", port=0)
            except PermissionError:
                self.skipTest("local socket bind not permitted in this environment")
            port = httpd.server_address[1]
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(json.loads(resp.read()), {"ok": True, "server": "pixer", "mode": "sim"})
                except urllib.error.URLError as exc:
                    if isinstance(exc.reason, PermissionError):
                        self.skipTest("loopback socket connect not permitted in this environment")
                    raise
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/mcp",
                    data=json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(json.loads(resp.read()), {"jsonrpc": "2.0", "id": 9, "result": {}})
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join(timeout=2)

    def test_stdio_subprocess_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            sim_dir = Path(tmp)
            proc = subprocess.Popen(
                [sys.executable, "-m", "pixer.mcp", "--sim-dir", str(sim_dir)],
                cwd=str(ROOT),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            messages = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-03-26", "capabilities": {}},
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "pixer_show_card",
                        "arguments": {
                            "title": "Subprocess E2E",
                            "badge": "SIM",
                            "body": "Rendered via stdio MCP subprocess.",
                            "items": ["Step 1", "Step 2"],
                            "progress": 0.5,
                            "backend": "bitmap",
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "resources/read",
                    "params": {"uri": "pixer://screen/current"},
                },
            ]
            stdin_payload = "".join(json.dumps(msg) + "\n" for msg in messages)
            stdout, stderr = proc.communicate(stdin_payload, timeout=15)

            self.assertEqual(proc.returncode, 0, msg=f"stderr={stderr!r}")
            self.assertEqual(stderr, "")
            responses = [json.loads(line) for line in stdout.splitlines()]
            self.assertEqual([r["id"] for r in responses], [1, 2, 3, 4])

            self.assertEqual(responses[0]["result"]["protocolVersion"], "2025-03-26")
            self.assertEqual(len(responses[1]["result"]["tools"]), 10)

            card_payload = json.loads(responses[2]["result"]["content"][0]["text"])
            self.assertEqual(card_payload["update"]["kind"], "full")
            output_file = Path(card_payload["output_path"])
            self.assertTrue(output_file.is_file())
            self.assertEqual(output_file.parent, sim_dir)

            screen_item = responses[3]["result"]["contents"][0]
            self.assertEqual(screen_item["mimeType"], "image/png")
            w, h, pixels = decode_gray_png(base64.b64decode(screen_item["blob"]))
            self.assertEqual((w, h), (1872, 1404))
            self.assertIn(0, pixels)


if __name__ == "__main__":
    unittest.main()
