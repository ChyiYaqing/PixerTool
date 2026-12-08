from __future__ import annotations

import datetime as dt
import http.client
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

MISC = Path(__file__).parents[1] / "misc"
sys.path.insert(0, str(MISC))  # morning_brief imports its neighbours from beside it
SPEC = importlib.util.spec_from_file_location("morning_brief", MISC / "morning_brief.py")
mb = importlib.util.module_from_spec(SPEC)
sys.modules["morning_brief"] = mb
SPEC.loader.exec_module(mb)

CST = dt.timezone(dt.timedelta(hours=8))
DAY = dt.date(2026, 12, 8)  # Tuesday
NOW = dt.datetime(2026, 12, 8, 7, 30, tzinfo=CST)


class LoadIcsTests(unittest.TestCase):
    def write_ics(self, content: str) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "cal.ics"
        path.write_text(content, encoding="utf-8")
        return path

    def test_missing_file_returns_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(mb.load_ics(Path(folder) / "nope.ics", DAY, CST), ())

    def test_parses_unfolded_all_day_utc_local_cancelled_and_nested_valarm(self):
        ics = (
            "\ufeffBEGIN:VCALENDAR\r\n"
            "VERSION:2.0\r\n"
            "BEGIN:VEVENT\r\n"
            "DTSTART:20261208T020000Z\r\n"
            "SUMMARY:Design\\, Review\\; Part 1\\n\r\n"
            " continued\\\\path\r\n"
            "BEGIN:VALARM\r\n"
            "SUMMARY:Alarm should be ignored\r\n"
            "END:VALARM\r\n"
            "END:VEVENT\r\n"
            "BEGIN:VEVENT\r\n"
            "DTSTART;TZID=Asia/Shanghai:20261208T090000\r\n"
            "SUMMARY:1:1 with Alice\r\n"
            "END:VEVENT\r\n"
            "BEGIN:VEVENT\r\n"
            "DTSTART:20261207T233000Z\r\n"
            "SUMMARY:UTC rollover into Tuesday morning\r\n"
            "END:VEVENT\r\n"
            "BEGIN:VEVENT\r\n"
            "DTSTART;VALUE=DATE:20261207\r\n"
            "DTEND;VALUE=DATE:20261209\r\n"
            "SUMMARY:Offsite Summit\r\n"
            "END:VEVENT\r\n"
            "BEGIN:VEVENT\r\n"
            "DTSTART;VALUE=DATE:20261206\r\n"
            "DTEND;VALUE=DATE:20261208\r\n"
            "SUMMARY:Ended before Tuesday (exclusive DTEND)\r\n"
            "END:VEVENT\r\n"
            "BEGIN:VEVENT\r\n"
            "DTSTART:20261208T110000\r\n"
            "STATUS:CANCELLED\r\n"
            "SUMMARY:Cancelled Sync\r\n"
            "END:VEVENT\r\n"
            "BEGIN:VEVENT\r\n"
            "DTSTART:20261209T100000\r\n"
            "SUMMARY:Tomorrow Meeting\r\n"
            "END:VEVENT\r\n"
            "END:VCALENDAR\r\n"
        )
        events = mb.load_ics(self.write_ics(ics), DAY, CST)
        self.assertEqual(
            events,
            (
                mb.Event(time="全天", title="Offsite Summit", sort_key=(0, "")),
                mb.Event(time="07:30", title="UTC rollover into Tuesday morning", sort_key=(1, "07:30")),
                mb.Event(time="09:00", title="1:1 with Alice", sort_key=(1, "09:00")),
                mb.Event(time="10:00", title="Design, Review; Part 1 continued\\path", sort_key=(1, "10:00")),
            ),
        )

    def test_lf_tab_unfolding_and_same_time_title_sorting(self):
        ics = (
            "BEGIN:VCALENDAR\n"
            "BEGIN:VEVENT\n"
            "DTSTART:20261208T140000\n"
            "SUMMARY:Beta\n"
            "\t Review\n"
            "END:VEVENT\n"
            "BEGIN:VEVENT\n"
            "DTSTART:20261208T140000\n"
            "SUMMARY:Alpha\n"
            "END:VEVENT\n"
            "END:VCALENDAR\n"
        )
        events = mb.load_ics(self.write_ics(ics), DAY, CST)
        self.assertEqual([e.title for e in events], ["Alpha", "Beta Review"])

    def test_value_date_time_and_iana_tzid_conversion(self):
        ics = (
            "BEGIN:VCALENDAR\n"
            "BEGIN:VEVENT\n"
            "DTSTART;VALUE=DATE-TIME:20261208T093000\n"
            "SUMMARY:Explicit date-time\n"
            "END:VEVENT\n"
            "BEGIN:VEVENT\n"
            "DTSTART;TZID=UTC:20261208T030000\n"
            "SUMMARY:UTC TZID meeting\n"
            "END:VEVENT\n"
            "END:VCALENDAR\n"
        )
        events = mb.load_ics(self.write_ics(ics), DAY, CST)
        self.assertEqual(
            events,
            (
                mb.Event(time="09:30", title="Explicit date-time", sort_key=(1, "09:30")),
                mb.Event(time="11:00", title="UTC TZID meeting", sort_key=(1, "11:00")),
            ),
        )

    def test_overnight_timed_events_dst_and_unknown_tzid_warning(self):
        ics = (
            "BEGIN:VCALENDAR\n"
            "BEGIN:VEVENT\n"
            "DTSTART:20261207T230000\n"
            "DTEND:20261208T090000\n"
            "SUMMARY:Maintenance window\n"
            "END:VEVENT\n"
            "BEGIN:VEVENT\n"
            "DTSTART:20261207T220000\n"
            "DTEND:20261208T000000\n"
            "SUMMARY:Ended at midnight\n"
            "END:VEVENT\n"
            "BEGIN:VEVENT\n"
            "DTSTART;TZID=Eastern Standard Time:20261208T100000\n"
            "SUMMARY:Outlook zone\n"
            "END:VEVENT\n"
            "END:VCALENDAR\n"
        )
        stderr = io.StringIO()
        with mock.patch("sys.stderr", stderr):
            events = mb.load_ics(self.write_ics(ics), DAY, CST)
        self.assertEqual(
            events,
            (
                mb.Event(time="至09:00", title="Maintenance window", sort_key=(0, "至09:00")),
                mb.Event(time="10:00", title="Outlook zone", sort_key=(1, "10:00")),
            ),
        )
        self.assertIn("unknown TZID 'Eastern Standard Time'", stderr.getvalue())

        dst_ics = (
            "BEGIN:VCALENDAR\n"
            "BEGIN:VEVENT\n"
            "DTSTART:20260308T140000Z\n"
            "SUMMARY:Post-DST sync\n"
            "END:VEVENT\n"
            "END:VCALENDAR\n"
        )
        ny = mb.ZoneInfo("America/New_York")
        dst_events = mb.load_ics(self.write_ics(dst_ics), dt.date(2026, 3, 8), ny)
        self.assertEqual(dst_events, (mb.Event(time="10:00", title="Post-DST sync", sort_key=(1, "10:00")),))

    def test_duration_supports_overnight_and_multiday_events(self):
        ics = (
            "BEGIN:VCALENDAR\n"
            "BEGIN:VEVENT\n"
            "DTSTART:20261207T230000\n"
            "DURATION:PT10H\n"
            "SUMMARY:Overnight deploy\n"
            "END:VEVENT\n"
            "BEGIN:VEVENT\n"
            "DTSTART;VALUE=DATE:20261207\n"
            "DURATION:P2D\n"
            "SUMMARY:Two-day workshop\n"
            "END:VEVENT\n"
            "END:VCALENDAR\n"
        )
        events = mb.load_ics(self.write_ics(ics), DAY, CST)
        self.assertEqual(
            events,
            (
                mb.Event(time="全天", title="Two-day workshop", sort_key=(0, "")),
                mb.Event(time="至09:00", title="Overnight deploy", sort_key=(0, "至09:00")),
            ),
        )


class LoadInboxTests(unittest.TestCase):
    def test_loads_from_dir_or_file_newest_first_and_tolerates_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual(mb.load_inbox(root), ())
            self.assertEqual(mb.load_inbox(root / "state.json"), ())

            state = {
                "seen": [],
                "pending": [
                    {"key": "a", "source": "Gmail", "who": "Bob", "summary": "Older mail", "when": "2026-12-07T20:00:00+00:00"},
                    {"key": "b", "source": "GitHub", "who": "org/repo", "summary": "Newest PR", "when": "2026-12-07T23:10:00Z"},
                    {"key": "c", "source": "Mattermost", "who": "Carol", "summary": "Middle msg", "when": "2026-12-08T06:00:00+08:00"},
                ],
            }
            state_file = root / "state.json"
            state_file.write_text(json.dumps(state), encoding="utf-8")

            expected = (
                mb.ActionItem(source="GitHub", who="org/repo", summary="Newest PR", when="2026-12-07T23:10:00Z"),
                mb.ActionItem(source="Mattermost", who="Carol", summary="Middle msg", when="2026-12-08T06:00:00+08:00"),
                mb.ActionItem(source="Gmail", who="Bob", summary="Older mail", when="2026-12-07T20:00:00+00:00"),
            )
            self.assertEqual(mb.load_inbox(root), expected)
            self.assertEqual(mb.load_inbox(state_file), expected)


class LoadSignalsTests(unittest.TestCase):
    def write_cards(self, payload: dict) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "cards.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return root

    def test_load_hn_freshness_dir_and_file_and_summary_fallback(self):
        stories = [
            {
                "title": "Raw Title 1",
                "summary": {"title": "中文标题", "what": "发生了什么", "views": ["观点一", "观点二", "观点三"]},
            },
            {"title": "Unsummarised Story"},
        ]
        for card_day in ("2026-12-08", "2026-12-07", "2026-12-06"):
            with self.subTest(fresh_day=card_day):
                folder = self.write_cards({"day": card_day, "stories": stories})
                expected = (
                    mb.SignalItem(source="HN", name="中文标题", summary="发生了什么", detail="观点一；观点二"),
                    mb.SignalItem(source="HN", name="Unsummarised Story", summary="", detail=""),
                )
                self.assertEqual(mb.load_hn(folder, DAY), expected)
                self.assertEqual(mb.load_hn(folder / "cards.json", DAY), expected)

        for stale_or_future in ("2026-12-05", "2026-12-09"):
            with self.subTest(rejected_day=stale_or_future):
                folder = self.write_cards({"day": stale_or_future, "stories": stories})
                self.assertEqual(mb.load_hn(folder, DAY), ())

        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(mb.load_hn(Path(empty), DAY), ())

    def test_load_trending_freshness_and_fallbacks(self):
        repos = [
            {
                "name": "owner/alpha",
                "description": "Fallback desc",
                "today": "420",
                "summary": {"tagline": "中文简介", "points": ["亮点一", "亮点二", "亮点三"]},
            },
            {
                "name": "owner/beta",
                "description": "English description",
                "today": "150",
            },
        ]
        folder = self.write_cards({"day": "2026-12-07", "repos": repos})
        expected = (
            mb.SignalItem(source="GitHub", name="owner/alpha", summary="中文简介", detail="亮点一；亮点二"),
            mb.SignalItem(source="GitHub", name="owner/beta", summary="English description", detail="+150 stars"),
        )
        self.assertEqual(mb.load_trending(folder, DAY), expected)
        self.assertEqual(mb.load_trending(folder / "cards.json", DAY), expected)

        stale = self.write_cards({"day": "2026-12-05", "repos": repos})
        self.assertEqual(mb.load_trending(stale, DAY), ())
        future = self.write_cards({"day": "2026-12-10", "repos": repos})
        self.assertEqual(mb.load_trending(future, DAY), ())


class DistillTests(unittest.TestCase):
    def sample_input(self, *, with_signals: bool = True) -> mb.BriefInput:
        signals = (
            mb.SignalItem("HN", "HN 1", "Summary H1", "View H1"),
            mb.SignalItem("HN", "HN 2", "Summary H2", "View H2"),
            mb.SignalItem("HN", "HN 3", "Summary H3", "View H3"),
            mb.SignalItem("GitHub", "gh/one", "Summary G1", "+100 stars"),
            mb.SignalItem("GitHub", "gh/two", "Summary G2", "+200 stars"),
            mb.SignalItem("GitHub", "gh/three", "Summary G3", "+300 stars"),
        ) if with_signals else ()
        return mb.BriefInput(
            day=DAY,
            events=(mb.Event("09:30", "Standup", (1, "09:30")),),
            actions=(mb.ActionItem("Gmail", "Alice", "Please review Q4 doc", "2026-12-08T07:00:00+08:00"),),
            signals=signals,
            has_calendar=True,
            has_inbox=True,
        )

    def test_fallback_brief_omits_zero_sections_and_interleaves_sources(self):
        data = self.sample_input()
        brief = mb.fallback_brief(data)
        self.assertFalse(brief.used_llm)
        self.assertEqual(brief.lead, "今日日程 1 项，待处理 1 条，昨晚动态 6 条。")
        self.assertEqual(
            [(p.tag, p.title) for p in brief.picks],
            [("HN", "HN 1"), ("GitHub", "gh/one"), ("HN", "HN 2"), ("GitHub", "gh/two"), ("HN", "HN 3")],
        )

        only_signals = mb.BriefInput(DAY, (), (), data.signals[:2], False, False)
        self.assertEqual(mb.fallback_brief(only_signals).lead, "昨晚动态 2 条。")

    def test_distill_with_none_llm_skips_chat(self):
        data = self.sample_input()
        with mock.patch.object(mb, "chat") as chat_mock:
            brief = mb.distill(data, None, "qwen")
        chat_mock.assert_not_called()
        self.assertEqual(brief, mb.fallback_brief(data))

    def test_distill_validates_indices_deduplicates_and_enforces_source_tag(self):
        data = self.sample_input()
        llm_reply = {
            "lead": "  先准备 09:30 站会，顺手审 Alice 文档。 ",
            "picks": [
                {"index": 0, "title": "Out of range low", "takeaway": "bad"},
                {"index": 99, "title": "Out of range high", "takeaway": "bad"},
                {"index": True, "title": "Bool is not int", "takeaway": "bad"},
                {"index": 4, "tag": "INVENTED", "title": "gh/one 亮点", "takeaway": "高星新工具"},
                {"index": 4, "title": "Duplicate", "takeaway": "should drop"},
                {"index": 1, "title": "HN 1 重点", "takeaway": "讨论热烈"},
                {"index": 2, "title": "  ", "takeaway": "empty title"},
            ],
        }
        with mock.patch.object(mb, "chat", return_value=llm_reply) as chat_mock:
            brief = mb.distill(data, "http://mini:8080", "qwen")
        self.assertTrue(brief.used_llm)
        self.assertEqual(brief.lead, "先准备 09:30 站会，顺手审 Alice 文档。")
        self.assertEqual(
            brief.picks,
            (
                mb.BriefPick(tag="GitHub", title="gh/one 亮点", takeaway="高星新工具"),
                mb.BriefPick(tag="HN", title="HN 1 重点", takeaway="讨论热烈"),
            ),
        )
        self.assertEqual(chat_mock.call_args.args[4], mb.BRIEF_SCHEMA)
        self.assertEqual(chat_mock.call_args.kwargs, {"temperature": 0.2})

    def test_distill_uses_lead_only_schema_when_no_signals(self):
        data = self.sample_input(with_signals=False)
        with mock.patch.object(mb, "chat", return_value={"lead": "专注站会与 Q4 文档。"}) as chat_mock:
            brief = mb.distill(data, "http://mini:8080", "qwen")
        self.assertEqual(brief, mb.Brief(lead="专注站会与 Q4 文档。", picks=(), used_llm=True))
        self.assertEqual(chat_mock.call_args.args[4], mb.LEAD_ONLY_SCHEMA)

    def test_distill_falls_back_with_warning_on_error_or_unusable_reply(self):
        data = self.sample_input()
        cases = [
            {"side_effect": http.client.IncompleteRead(b"{", 10)},
            {"return_value": {"lead": "   ", "picks": [{"index": 1, "title": "ok", "takeaway": "ok"}]}},
            {"return_value": {"lead": "Valid lead", "picks": [{"index": 99, "title": "bad", "takeaway": "bad"}]}},
            {"return_value": "not a dict"},
        ]
        for patch_kwargs in cases:
            stderr = io.StringIO()
            with self.subTest(case=patch_kwargs), mock.patch.object(mb, "chat", **patch_kwargs), \
                    mock.patch("sys.stderr", stderr):
                brief = mb.distill(data, "http://mini:8080", "qwen")
            self.assertEqual(brief, mb.fallback_brief(data))
            self.assertIn("warning:", stderr.getvalue())


class CardPageTests(unittest.TestCase):
    def test_escapes_html_and_renders_two_column_editorial_layout(self):
        data = mb.BriefInput(
            day=DAY,
            events=(mb.Event("09:00", "<b>Sync</b> & Plan", (1, "09:00")),),
            actions=(mb.ActionItem("Gmail", "A&B <team>", "Review <PR>", "2026-12-08T07:00:00+08:00"),),
            signals=(mb.SignalItem("HN", "Story", "What", "Detail"),),
            has_calendar=True,
            has_inbox=True,
        )
        brief = mb.Brief(
            lead="Focus <today> & ship",
            picks=(mb.BriefPick("HN", "Title <i>1</i>", "Takeaway & more"),),
            used_llm=True,
        )
        page = mb.card_page(data, brief, NOW, "qwen<4>")
        self.assertIn("width:1872px; height:1404px;", page)
        self.assertIn("12月8日 · 周二", page)
        self.assertIn("07:30", page)
        self.assertIn("Focus &lt;today&gt; &amp; ship", page)
        self.assertIn("&lt;b&gt;Sync&lt;/b&gt; &amp; Plan", page)
        self.assertIn("A&amp;B &lt;team&gt;", page)
        self.assertIn("Review &lt;PR&gt;", page)
        self.assertIn("30 分钟前", page)
        self.assertIn("Title &lt;i&gt;1&lt;/i&gt;", page)
        self.assertIn("Takeaway &amp; more", page)
        self.assertIn("由 qwen&lt;4&gt; 汇总", page)
        self.assertIn("日程 1 · 待处理 1 · HN 1", page)

    def test_empty_states_and_seven_actions_when_no_calendar(self):
        empty_cal_inbox = mb.BriefInput(DAY, (), (), (), has_calendar=True, has_inbox=True)
        brief = mb.Brief("本地摘要", (), used_llm=False)
        page = mb.card_page(empty_cal_inbox, brief, NOW, "qwen")
        self.assertIn("今日无日程", page)
        self.assertIn("收件箱已清空", page)
        self.assertIn("暂无昨晚动态", page)
        self.assertIn("本地直接汇总", page)

        actions = tuple(
            mb.ActionItem("Gmail", f"User {i}", f"Action {i}", "2026-12-08T07:00:00+08:00")
            for i in range(1, 9)
        )
        inbox_only = mb.BriefInput(DAY, (), actions, (), has_calendar=False, has_inbox=True)
        page_inbox_only = mb.card_page(inbox_only, brief, NOW, "qwen")
        self.assertNotIn("今日日程", page_inbox_only)
        self.assertIn("Action 7", page_inbox_only)
        self.assertNotIn("Action 8", page_inbox_only)
        self.assertIn("另有 1 条", page_inbox_only)

    def test_signals_only_uses_balanced_two_column_grid(self):
        signals = tuple(mb.SignalItem("HN", f"Item {i}", f"Desc {i}", "") for i in range(1, 5))
        data = mb.BriefInput(DAY, (), (), signals, has_calendar=False, has_inbox=False)
        brief = mb.fallback_brief(data)
        page = mb.card_page(data, brief, NOW, "qwen")
        self.assertIn('class="signals-only"', page)
        self.assertIn('class="picks col-half-left"', page)
        self.assertIn('class="picks col-half-right"', page)
        self.assertNotIn("今日日程", page)
        self.assertNotIn("待处理", page)


class MainCliTests(unittest.TestCase):
    def test_requires_at_least_one_source(self):
        with mock.patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                mb.main([])
        self.assertEqual(cm.exception.code, 2)

    def test_empty_sources_exit_1(self):
        with tempfile.TemporaryDirectory() as folder:
            stderr = io.StringIO()
            with mock.patch("sys.stderr", stderr):
                code = mb.main(["--hn", folder, "--inbox", folder])
        self.assertEqual(code, 1)
        self.assertIn("no items found", stderr.getvalue())

    def _freeze_now(self):
        class FixedDateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return NOW if tz is None else NOW.astimezone(tz)

        patcher = mock.patch.object(mb.dt, "datetime", FixedDateTime)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_default_runs_without_llm_and_renders_png(self):
        self._freeze_now()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            hn_dir = root / "hn"
            hn_dir.mkdir()
            today = NOW.astimezone().date().isoformat()
            (hn_dir / "cards.json").write_text(
                json.dumps({"day": today, "stories": [{"title": "S1", "summary": {"title": "测试", "what": "内容", "views": []}}]}),
                encoding="utf-8",
            )
            out = root / "brief.png"
            stdout = io.StringIO()
            with mock.patch.object(mb, "chat") as chat_mock, \
                    mock.patch.object(mb, "render", side_effect=lambda p, o, c: o.write_bytes(b"png")) as render_mock, \
                    mock.patch("sys.stdout", stdout):
                code = mb.main(["--hn", str(hn_dir), "-o", str(out)])
            self.assertEqual(code, 0)
            chat_mock.assert_not_called()
            page, _, _ = render_mock.call_args.args
            self.assertEqual(out.read_bytes(), b"png")
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)
            self.assertIn("本地直接汇总", page)
            self.assertIn("测试", page)
            self.assertIn("1 picks (local)", stdout.getvalue())

    def test_brief_prompt_keeps_mattermost_text_local(self):
        data = mb.BriefInput(
            day=DAY,
            events=(),
            actions=(
                mb.ActionItem("Gmail", "Alice", "发布时间确认", "2026-12-08T06:00:00+08:00"),
                mb.ActionItem("Mattermost", "Bob · secret-channel", "机密讨论内容", "2026-12-08T07:00:00+08:00"),
            ),
            signals=(),
            has_calendar=False,
            has_inbox=True,
        )
        prompt = mb.brief_prompt(data)
        self.assertIn("发布时间确认", prompt)
        self.assertNotIn("机密讨论内容", prompt)
        self.assertNotIn("secret-channel", prompt)
        self.assertIn("1 条未读消息", prompt)

    def test_llm_and_ollama_flags_forward_server_and_model(self):
        self._freeze_now()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cards = root / "cards.json"
            out = root / "brief.png"
            cards.write_text(
                json.dumps({"day": NOW.astimezone().date().isoformat(), "repos": [{"name": "a/b", "description": "desc", "today": "10"}]}),
                encoding="utf-8",
            )
            reply = {"lead": "今天看 a/b。", "picks": [{"index": 1, "title": "a/b", "takeaway": "值得看"}]}

            with mock.patch.object(mb, "chat", return_value=reply) as chat_mock, \
                    mock.patch.object(mb, "render"), mock.patch("sys.stdout", io.StringIO()):
                self.assertEqual(mb.main(["--trending", str(cards), "-o", str(out), "--llm", "http://mini:8080"]), 0)
            self.assertEqual(chat_mock.call_args.args[:2], ("http://mini:8080", "qwen4-35b-a3b"))

            with mock.patch.object(mb, "chat", return_value=reply) as chat_mock, \
                    mock.patch.object(mb, "render"), mock.patch("sys.stdout", io.StringIO()):
                self.assertEqual(mb.main(["--trending", str(cards), "-o", str(out), "--ollama", "http://mini:11434"]), 0)
            self.assertEqual(chat_mock.call_args.args[:2], ("http://mini:11434", "gemma4:12b"))

    def test_render_error_exits_1(self):
        self._freeze_now()
        with tempfile.TemporaryDirectory() as folder:
            cards = Path(folder) / "cards.json"
            out = Path(folder) / "brief.png"
            cards.write_text(
                json.dumps({"day": NOW.astimezone().date().isoformat(), "repos": [{"name": "a/b", "description": "desc", "today": "10"}]}),
                encoding="utf-8",
            )
            stderr = io.StringIO()
            with mock.patch.object(mb, "render", side_effect=RuntimeError("Chrome missing")), \
                    mock.patch("sys.stderr", stderr):
                code = mb.main(["--trending", str(cards), "-o", str(out)])
            self.assertEqual(list(Path(folder).glob("brief.png*")), [])
        self.assertEqual(code, 1)
        self.assertIn("Chrome missing", stderr.getvalue())

    def test_ics_quoted_colons_and_corrupt_optional_json_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ics = root / "cal.ics"
            ics.write_text(
                "BEGIN:VCALENDAR\nBEGIN:VEVENT\n"
                'DTSTART;TZID="Asia/Shanghai":20261208T093000\n'
                'SUMMARY;ALTREP="https://example.com/a":设计评审\n'
                "END:VEVENT\nEND:VCALENDAR\n",
                encoding="utf-8",
            )
            events = mb.load_ics(ics, dt.date(2026, 12, 8), tz=dt.timezone(dt.timedelta(hours=8)))
            self.assertEqual(len(events), 1)
            self.assertEqual((events[0].time, events[0].title), ("09:30", "设计评审"))

            bad_inbox = root / "state.json"
            bad_inbox.write_text("{corrupt", encoding="utf-8")
            bad_cards = root / "cards.json"
            bad_cards.write_text("{corrupt", encoding="utf-8")
            with mock.patch("sys.stderr", io.StringIO()):
                self.assertEqual(mb.load_inbox(bad_inbox), ())
                self.assertEqual(mb.load_hn(bad_cards, dt.date(2026, 12, 8)), ())
                self.assertEqual(mb.load_trending(bad_cards, dt.date(2026, 12, 8)), ())


if __name__ == "__main__":
    unittest.main()
