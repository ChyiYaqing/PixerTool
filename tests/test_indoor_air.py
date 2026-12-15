"""Daikin G2 status decoding and hardware-aligned partial updates."""

import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pixer import FRAME_BYTES, changed_box, encode_image, plan
from pixer._regions import split_regions
from pixer.hub import RenderError, load_manifest, run_app_render
from pixer.render import has_pillow
from pixer_upload import check_region, region_bytes

APP = Path(__file__).resolve().parents[1] / "hub" / "apps" / "indoor-air"
sys.path.insert(0, str(APP))
try:
    import assessment
    import openiot

    if has_pillow():
        spec = importlib.util.spec_from_file_location("indoor_air", APP / "app.py")
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
finally:
    sys.path.pop(0)


class OpenIoTTests(unittest.TestCase):
    def test_read_only_command_and_status(self):
        request_id = "a" * 32
        reply = (
            b"\x83\xaarequest_id\xd9\x20" + request_id.encode() +
            b"\xa4code\xa2ok\xa4data\xde\x00\x02\xa5flags\x92\xc0\xc2\xa7sensors\x82"
            b"\xa3co2\x84\xa4unit\xa3ppm\xa5valid\xc3\xa5value\xcd\x03\x63\xa6age_ms\xcd\x01\x00"
            b"\xabtemperature\x84\xa4unit\xa3\xc2\xb0C\xa5valid\xc3\xa5value\xca\x41\xcc\x00\x00\xa6age_ms\x00"
        )
        with patch.object(openiot.uuid, "uuid4") as uuid4, patch.object(openiot.http.client, "HTTPConnection") as http:
            uuid4.return_value.hex = request_id
            conn = http.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = reply
            self.assertEqual(openiot.fetch("test.local"), {"co2": 867, "temperature": 25.5})
            args = conn.request.call_args.args
            self.assertEqual(args[:2], ("POST", "/api/v1/command"))
            self.assertEqual(openiot.unpack(args[2]), {"action": "status.get", "request_id": request_id, "params": {}})
            conn.close.assert_called_once()
            uuid4.return_value.hex = "b" * 32
            with self.assertRaises(ValueError):
                openiot.fetch("test.local")
            response.status = 401
            with self.assertRaisesRegex(ValueError, "401"):
                openiot.fetch("test.local")

    def test_reject_bad_payloads_and_hosts(self):
        for raw in (b"", b"\xc1", b"\x81\x90\x00", b"\xca\x00", b"\x00\x00", b"\x91" * 30, b"x" * 32769):
            with self.subTest(raw=raw[:10]), self.assertRaises(ValueError):
                openiot.unpack(raw)
        for host in ("", "127.0.0.1", "host.local:80", "https://g2.local", "a@b.local", "8.8.8.8", "a.local/"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                openiot.local_host(host, "sensor_host")
        self.assertEqual(openiot.local_host("G2-123.local", "sensor_host"), "g2-123.local")
        self.assertEqual(openiot.local_host("192.168.1.3", "llm_host"), "192.168.1.3")

    def test_age_units_warmup_and_invalid_samples_are_independent(self):
        co2 = dict(unit="ppm", valid=True, age_ms=19999, value=850)
        pm = dict(unit="µg/m³", valid=True, age_ms=119999, max_age_ms=120000, value=0)
        data = {"sensors": {"co2": co2, "pm25": pm}}
        self.assertEqual(openiot.readings(data), {"co2": 850, "pm25": 0})
        self.assertEqual(openiot.readings(dict(data, co2_warmup_seconds_remaining=1)), {"pm25": 0})
        for change in (dict(age_ms=20000), dict(valid=False), dict(value=True), dict(age_ms=-1), dict(unit="ppb"),
                       dict(value=float("nan")), dict(value=-1), dict(value=1e300), dict(age_ms=True)):
            data["sensors"]["co2"] = dict(co2, **change)
            self.assertEqual(openiot.readings(data), {"pm25": 0})
        pm["age_ms"] += 1
        self.assertEqual(openiot.readings(data), {})
        self.assertEqual(openiot.readings({"sensors": {"humidity": dict(co2, unit="%", value=101)}}), {})


class AssessmentTests(unittest.TestCase):
    def test_five_levels_and_shared_endpoints(self):
        cases = {
            "co2": (599, 600, 800, 801, 1000, 1001, 1500, 1501),
            "pm25": (12, 13, 35, 36, 55, 56, 150, 151),
            "pm10": (15, 16, 45, 46, 120, 121, 195, 196),
            "tvoc": (66, 67, 111, 112, 222, 223, 666, 667),
            "temperature": (24, 24.1, 26, 26.1, 28, 28.1, 32, 32.1),
            "humidity": (55, 55.1, 60, 60.1, 65, 65.1, 75, 75.1),
        }
        expected = ["Excellent", "Good", "Good", "Moderate", "Moderate", "Poor", "Poor", "Severe"]
        with patch.object(assessment, "classify") as model:
            for name, values in list(cases.items()) + [
                ("temperature", (20, 19.9, 18, 17.9, 16, 15.9, 12, 11.9)),
                ("humidity", (40, 39.9, 35, 34.9, 30, 29.9, 20, 19.9)),
            ]:
                with self.subTest(name=name, values=values):
                    self.assertEqual([assessment.assess({name: v}, "", "")[0][name] for v in values], expected)
            self.assertEqual(assessment.assess({}, "m4.local", "test"), ({}, False))
            model.assert_not_called()

    def test_only_valid_metrics_are_sent_and_model_reply_checked(self):
        values = {"co2": 1220, "humidity": 39.4, "tvoc": 471}
        expected = {"co2": "Poor", "humidity": "Good", "tvoc": "Poor"}
        with patch.object(assessment.http.client, "HTTPConnection") as http:
            conn = http.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({"choices": [{"message": {"content": json.dumps(expected)}}]}).encode()
            self.assertEqual(assessment.assess(values, "m4.local", "test"), (expected, True))
            self.assertEqual(http.call_args.args, ("m4.local", 8080))
            method, endpoint, body, _ = conn.request.call_args.args
            self.assertEqual((method, endpoint), ("POST", "/v1/chat/completions"))
            payload = json.loads(body)
            self.assertEqual(payload["model"], "test")
            samples = json.loads(payload["messages"][1]["content"])
            self.assertEqual(set(samples), set(values))
            self.assertEqual(values["tvoc"], 471)
            self.assertEqual(samples["tvoc"]["unit"], "µg/m³")
            self.assertEqual(samples["tvoc"]["value"], 2119.5)
            self.assertEqual(samples["tvoc"]["ranges"]["Poor"], [None, 3000])
            self.assertEqual(samples["humidity"]["unit"], "%")
            self.assertEqual(samples["humidity"]["value"], 39.4)
            self.assertEqual(samples["humidity"]["ranges"]["Excellent"], [40, 55])
            self.assertEqual(payload["response_format"]["json_schema"]["schema"]["properties"]["co2"]["enum"],
                             ["Excellent", "Good", "Moderate", "Poor", "Severe"])
            conn.close.assert_called_once()
            for raw in (b"{}", b"bad", b'{"choices":[]}', b"x" * 16385):
                response.read.return_value = raw
                self.assertEqual(assessment.assess(values, "m4.local", "test"), (expected, False))
        for reply in (TimeoutError(), {"co2": "Good", "humidity": "Good"}, {"co2": "Poor"}, None):
            with patch.object(assessment, "classify", side_effect=[reply]):
                self.assertEqual(assessment.assess(values, "m4.local", "test"), (expected, False))


@unittest.skipUnless(has_pillow(), "Indoor Air needs Pillow")
class IndoorAirTests(unittest.TestCase):
    def setUp(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.ctx = SimpleNamespace(now=datetime(2026, 12, 31, 15, 59, tzinfo=timezone.utc),
                                   config={"sensor_host": "test.local", "utc_offset_hours": 8,
                                           "llm_host": "", "model": "test"}, preview=False,
                                   data_dir=Path(storage.name))

    def frame(self, sample, *, delay=0):
        with patch.object(app, "fetch", side_effect=[sample]), patch.object(app, "datetime", wraps=datetime) as clock:
            finish = self.ctx.now + timedelta(seconds=delay)
            clock.now.side_effect = [self.ctx.now, finish] if isinstance(sample, dict) and sample else [finish]
            return encode_image(app.render(self.ctx))[0]

    def test_isolated_preview_and_config(self):
        manifest = load_manifest(APP)
        first = run_app_render(APP, manifest, preview=True)
        self.assertEqual(len(first), FRAME_BYTES)
        self.assertEqual(first, run_app_render(APP, manifest, preview=True, config_overrides={"llm_host": "m4.local"}))
        for key, value in (("utc_offset_hours", "15"), ("sensor_host", "example.com"), ("llm_host", "example.com")):
            with self.assertRaisesRegex(RenderError, key):
                run_app_render(APP, manifest, preview=True, config_overrides={key: value})

    def test_readings_share_the_same_type_and_alignment(self):
        image, draw = app.canvas()
        with patch.object(app, "canvas", return_value=(image, draw)), \
                patch.object(draw, "text", wraps=draw.text) as text:
            self.frame(dict(app.PREVIEW, co2=1234, tvoc=470))
        rows = {y for _, y, *_ in app.ROWS}
        readings = [call for call in text.call_args_list if call.args[0][0] == 1568 and call.args[0][1] in rows]
        self.assertEqual(len(readings), 6)
        self.assertEqual(sorted(rows), list(range(319, 1195, 175)))
        for call in readings:
            self.assertEqual(call.kwargs["anchor"], "rm")
            self.assertIs(call.kwargs["font"], app.face(128, True))

    def test_row_ratings_and_references_without_verdict_text(self):
        def labels(values, ai=False):
            self.ctx.config["llm_host"] = "m4.local" if ai else ""
            grades, _ = assessment.assess(values, "", "")
            image, draw = app.canvas()
            with patch.object(app, "canvas", return_value=(image, draw)), \
                    patch.object(draw, "text", wraps=draw.text) as text, \
                    patch.object(assessment, "classify", return_value=dict(reversed(list(grades.items())))):
                self.frame(values)
            result = []
            for call in text.call_args_list:
                (x, y), value = call.args
                if value in assessment.LEVELS or "WHO" in value:
                    style = {k: v for k, v in call.kwargs.items() if k != "fill"}
                    left, top, right, bottom = draw.textbbox((x, y), value, **style)
                    self.assertLessEqual(right, 1784 if x >= 1610 else 1118)
                result.append(value)
            return result

        sample = dict(co2=894, temperature=21.5, humidity=37.7, pm25=15, pm10=11, tvoc=366)
        for cjk in (True, False):
            with patch.object(app, "CJK", cjk):
                words = labels(sample, ai=True)
                self.assertEqual([v for v in words if v in assessment.LEVELS],
                                 ["Moderate", "Excellent", "Good", "Good", "Excellent", "Poor"])
                self.assertNotIn("Bad", words)
                self.assertNotIn("AI 判读", words)
                self.assertNotIn("TVOC 偏高", words)
                self.assertIn("WHO 24h ≤15", words)
                self.assertIn("WHO 24h ≤45", words)
                self.assertIn("G2 ≤300", words)
                self.assertIn("≈1647.0 µg/m³", words)
                self.assertIn("366", words)
                self.assertIn("ppb", words)
                self.assertIn("AI", words)
                partial = labels(dict(co2=1000, humidity=29, pm25=151))
                self.assertEqual([v for v in partial if v in assessment.LEVELS], ["Moderate", "Poor", "Severe"])
                self.assertFalse(set(labels({})).intersection(assessment.LEVELS))

    def test_minute_tick_stays_in_digits_column_and_midnight_updates_calendar(self):
        ctx, frame = self.ctx, self.frame
        ctx.now -= timedelta(minutes=1)
        before = frame(dict(app.PREVIEW))
        ctx.now += timedelta(minutes=1)
        minute = frame(dict(app.PREVIEW))
        update = plan(before, minute, "partial")
        self.assertEqual(update.kind, "region")
        self.assertGreaterEqual(update.region.x, 1168)
        self.assertLessEqual(update.region.x + update.region.width, 1584)
        self.assertLess(update.sent, FRAME_BYTES // 12)
        ctx.now += timedelta(minutes=1)
        midnight = frame(dict(app.PREVIEW))
        update = plan(minute, midnight, "partial")
        self.assertEqual(update.kind, "region")
        self.assertGreater(update.region.x + update.region.width, 1610)
        self.assertLess(update.sent, FRAME_BYTES // 3)

    def test_sparse_tick_sends_clock_changed_numbers_and_timestamp(self):
        self.ctx.now = self.ctx.now.replace(hour=2, minute=15, second=25)
        sample = dict(co2=800, temperature=21.4, humidity=37.3, pm25=14, pm10=9, tvoc=402)
        previous = self.frame(sample)
        self.ctx.now += timedelta(seconds=40)
        current = self.frame(dict(sample, co2=804, pm25=15, pm10=8, tvoc=426))
        single = plan(previous, current, "partial", flash=False)
        areas = split_regions(previous, current, single.sent)
        self.assertGreaterEqual(len(areas), 6)
        self.assertLess(sum(r.width * r.height // 2 for r in areas), single.sent)
        rebuilt = bytearray(previous)
        for area in areas:
            if area.x < 1184:  # TVOC estimate under its label
                self.assertGreaterEqual(area.x, 768)
                self.assertGreater(area.y, 1100)
                self.assertLessEqual(area.x + area.width, 1184)
            self.assertTrue(area.y + area.height <= 406 or area.y >= 756)  # unchanged temperature and humidity
            data = region_bytes(current, area)
            self.assertNotEqual(data, region_bytes(previous, area))
            check_region(area, len(data))
            for row in range(area.height):
                start = ((area.y + row) * 1872 + area.x) // 2
                size = area.width // 2
                rebuilt[start:start + size] = data[row * size:(row + 1) * size]
        self.assertEqual(rebuilt, current)

    def test_crossing_pm_limit_and_grade_updates_only_that_rows_arrow_digits_and_rating(self):
        def changes(before, after):
            previous = self.frame(dict(app.PREVIEW, pm25=before))
            current = self.frame(dict(app.PREVIEW, pm25=after))
            return split_regions(previous, current, plan(previous, current, "partial", flash=False).sent)

        # The label changes at 13 and the WHO reference arrow changes at 16.
        grade_only = changes(12, 13)
        self.assertTrue(any(r.x <= 1640 < r.x + r.width for r in grade_only))
        self.assertTrue(all(r.x > 1160 for r in grade_only))
        arrow_only = changes(15, 16)
        self.assertTrue(any(r.x <= 1140 < r.x + r.width for r in arrow_only))
        self.assertTrue(all(r.x + r.width <= 1610 for r in arrow_only))
        areas = changes(15, 36)
        self.assertTrue(areas)
        for area in areas:
            self.assertGreaterEqual(area.y, 756)
            self.assertLess(area.y + area.height, 932)
        self.assertTrue(any(r.x <= 1140 < r.x + r.width for r in areas))
        self.assertTrue(any(r.x <= 1536 < r.x + r.width for r in areas))
        self.assertTrue(any(r.x <= 1640 < r.x + r.width for r in areas))

    def test_all_digits_midnight_and_disconnect_leave_landscape_untouched(self):
        ctx, frame = self.ctx, self.frame
        first = frame(dict(app.PREVIEW))
        self.assertEqual(plan(first, frame(dict(app.PREVIEW)), "partial").kind, "none")
        ctx.now += timedelta(minutes=1)
        clock = frame(dict(app.PREVIEW))
        second = frame(dict(co2=1023, temperature=-4.5, humidity=100, pm25=100, pm10=126, tvoc=65535))
        offline = frame(TimeoutError())
        ctx.config["llm_host"] = "m4.local"
        with patch.object(assessment, "classify", return_value=assessment.assess(app.PREVIEW, "", "")[0]):
            verified = frame(dict(app.PREVIEW))
        for old, new in ((first, second), (second, offline), (offline, first), (clock, verified)):
            update = plan(old, new, "partial")
            self.assertEqual((update.kind, update.waveform), ("region", "3"))
            self.assertGreaterEqual(update.region.x, 848)
            self.assertLessEqual(update.region.x + update.region.width, 1792)
            self.assertLess(update.sent, FRAME_BYTES // 2)

    def test_clock_advances_after_inference_and_offline_without_changing_last_read(self):
        ctx = self.ctx
        ctx.now = ctx.now.replace(second=58)
        first = self.frame(dict(app.PREVIEW), delay=5)
        self.assertEqual(app.last_update(ctx, "test.local", None), ctx.now)
        self.assertIsNone(app.last_update(ctx, "other.local", None))
        stored = ctx.now
        ctx.now += timedelta(minutes=1)
        current = self.frame(dict(app.PREVIEW))
        # Both show 00:00. Only the refresh row differs (yesterday vs today).
        area = plan(first, current, "partial").region
        self.assertGreater(area.y, 1265)
        offline = self.frame(TimeoutError())
        ctx.now += timedelta(minutes=1)
        later = self.frame({})
        self.assertEqual(app.last_update(ctx, "test.local", None), stored + timedelta(minutes=1))
        self.assertNotEqual(offline, later)
        next_minute = self.frame({}, delay=60)
        area = changed_box(later, next_minute)
        self.assertLess(area.y + area.height, 231)
        clock = plan(later, next_minute, "partial")
        self.assertEqual(clock.kind, "region")
        self.assertLess(clock.sent, FRAME_BYTES // 50)
