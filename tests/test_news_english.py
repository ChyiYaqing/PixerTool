import datetime as dt
import http.client
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

MISC = Path(__file__).parents[1] / "misc"
sys.path.insert(0, str(MISC))  # news_english imports its neighbours from beside it
SPEC = importlib.util.spec_from_file_location("news_english", MISC / "news_english.py")
ne = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ne)

DAY = dt.date(2026, 11, 27)
STORIES = [
    {"title": "1Password Security Incident",
     "summary": {"title": "1Password 安全事件", "what": "攻击者进入了 CI/CD", "views": ["观点一", "观点二"]}},
    {"title": "Slow Ubuntu security response times",
     "summary": {"title": "Ubuntu 安全响应慢", "what": "补丁变慢", "views": ["观点三", "观点四"]}},
]
PICK = {"story": 1, "scene": "看到 1Password 事件，你想排查 CI 权限", "english": "We need to tighten up our CI permissions.",
        "cn": "我们得收紧 CI 权限。", "phrase": "tighten up", "phrase_cn": "收紧"}


class LoadStoriesTests(unittest.TestCase):
    def write(self, day):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "cards.json"
        path.write_text(json.dumps({"day": day, "stories": STORIES}), encoding="utf-8")
        return path

    def test_last_nights_cards_load(self):
        self.assertEqual(ne.load_stories(self.write("2026-11-26"), DAY), STORIES)

    def test_other_days_are_refused(self):
        for day in ("2026-11-25", "2026-11-27"):
            with self.subTest(day=day), self.assertRaisesRegex(RuntimeError, "not last night"):
                ne.load_stories(self.write(day), DAY)


class ChooseTests(unittest.TestCase):
    def test_sends_the_stories_and_returns_the_first_pick(self):
        with mock.patch.object(ne, "chat", return_value={"picks": [{**PICK, "english": " We need to tighten up. "}]}) as chat:
            pick, story = ne.choose(STORIES, "http://mini:8080", "qwen")
        self.assertEqual((pick["english"], story), ("We need to tighten up.", STORIES[0]))
        llm, model, _, prompt, schema = chat.call_args.args
        self.assertEqual((llm, model, schema, chat.call_args.kwargs), ("http://mini:8080", "qwen", ne.SCHEMA, {"temperature": 0.4}))
        for part in ("新闻 1：1Password Security Incident", "中文：Ubuntu 安全响应慢。补丁变慢", "评论：观点一；观点二"):
            self.assertIn(part, prompt)

    def test_skips_unusable_picks(self):
        bad = [{**PICK, "story": 3}, {**PICK, "story": "1"}, {**PICK, "phrase": "lock down"},
               {**PICK, "english": "word " * 17 + "tighten up"}, {**PICK, "cn": " "}, {**PICK, "phrase": "tighten up our"}, {**PICK, "phrase": "ighten up"}, "not a pick"]
        with mock.patch.object(ne, "chat", return_value={"picks": [*bad, {**PICK, "story": 2}]}):
            _, story = ne.choose(STORIES, "http://o", "m")
        self.assertEqual(story, STORIES[1])

    def test_no_usable_pick_is_an_error(self):
        for picks in ([], [{**PICK, "phrase": "lock down"}]):
            with self.subTest(picks=picks), mock.patch.object(ne, "chat", return_value={"picks": picks}):
                with self.assertRaisesRegex(RuntimeError, "no story"):
                    ne.choose(STORIES, "http://o", "m")


class CardPageTests(unittest.TestCase):
    def test_underlines_the_phrase_whatever_its_case_and_escapes_text(self):
        pick = {**PICK, "english": "Let's <b>Tighten Up</b> & ship", "phrase": "tighten up", "cn": "a&b"}
        page = ne.card_page(pick, {**STORIES[0], "summary": {**STORIES[0]["summary"], "title": "<i>"}}, DAY)
        self.assertIn("“Let’s &lt;b&gt;<u>Tighten Up</u>&lt;/b&gt; &amp; ship”", page)
        self.assertIn("Hacker News · &lt;i&gt;", page)
        self.assertIn("a&amp;b", page)
        self.assertIn("NOV 27", page)


class MainTests(unittest.TestCase):
    def _freeze_today(self):
        class FixedDate(dt.date):
            @classmethod
            def today(cls):
                return DAY

        patcher = mock.patch.object(ne.dt, "date", FixedDate)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_renders_the_card(self):
        self._freeze_today()
        with tempfile.TemporaryDirectory() as folder:
            cards = Path(folder) / "cards.json"
            cards.write_text(json.dumps({"day": (DAY - dt.timedelta(days=1)).isoformat(), "stories": STORIES}), encoding="utf-8")
            out = Path(folder) / "card.png"
            with mock.patch.object(ne, "chat", return_value={"picks": [PICK]}), \
                    mock.patch.object(ne, "render") as render, mock.patch("sys.stdout"):
                self.assertEqual(ne.main([str(cards), "-o", str(out)]), 0)
        page, output, _ = render.call_args.args
        self.assertIn("<u>tighten up</u>", page)
        self.assertEqual(output, out)

    def test_failures_exit_1(self):
        self._freeze_today()
        with tempfile.TemporaryDirectory() as folder, mock.patch("sys.stderr"):
            cards = Path(folder) / "cards.json"
            self.assertEqual(ne.main([str(cards)]), 1)  # missing
            cards.write_text("null")
            self.assertEqual(ne.main([str(cards)]), 1)  # not the shape prepare writes
            cards.write_text(json.dumps({"day": (DAY - dt.timedelta(days=1)).isoformat(), "stories": STORIES}))
            with mock.patch.object(ne, "chat", side_effect=http.client.IncompleteRead(b"{", 100)):
                self.assertEqual(ne.main([str(cards)]), 1)
            with mock.patch.object(ne, "chat", return_value=[]):
                self.assertEqual(ne.main([str(cards)]), 1)

    def test_accepts_legacy_ollama_flag_with_its_default_model(self):
        self._freeze_today()
        with tempfile.TemporaryDirectory() as folder:
            cards = Path(folder) / "cards.json"
            cards.write_text(json.dumps({"day": (DAY - dt.timedelta(days=1)).isoformat(), "stories": STORIES}), encoding="utf-8")
            with mock.patch.object(ne, "chat", return_value={"picks": [PICK]}) as chat, \
                    mock.patch.object(ne, "render"), mock.patch("sys.stdout"):
                self.assertEqual(ne.main([str(cards), "--ollama", "http://mini:11434"]), 0)
        self.assertEqual(chat.call_args.args[:2], ("http://mini:11434", "gemma4:12b"))

    def test_usable_rejects_bool_story_and_normalizes_apostrophes(self):
        self.assertFalse(ne.usable({**PICK, "story": True}, len(STORIES)))
        curly = {**PICK, "english": "We shouldn\u2019t tighten up CI permissions late.", "phrase": "shouldn't tighten up"}
        self.assertTrue(ne.usable(curly, len(STORIES)))
        page = ne.card_page(curly, STORIES[0], dt.date(2026, 12, 8))
        self.assertIn("<u>shouldn’t tighten up</u>", page)


if __name__ == "__main__":
    unittest.main()
