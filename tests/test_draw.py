import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import PIL  # noqa: F401
except ImportError:
    PIL = None
else:
    from pixer import draw

TEXTS = ("", "a" * 80, "hello world " * 20, "中文" * 60, "请确认。Thanks for the reply" * 4, "第一行\n\nsecond line")


@unittest.skipIf(PIL is None, "pixer.draw needs Pillow")
class DrawTests(unittest.TestCase):
    def setUp(self):
        self.font = draw.font(72)

    def width(self, text):
        return self.font.getlength(text)

    def test_the_canvas_is_a_white_panel(self):
        image, pen = draw.canvas()
        self.assertEqual((image.size, image.mode, image.getextrema()), ((1872, 1404), "L", (255, 255)))
        pen.text((10, 10), "12:01", font=self.font, fill=0)
        self.assertEqual(image.getextrema()[0], 0)

    def test_a_named_font_file_wins_and_a_missing_one_falls_back(self):
        found = [path for path in draw.FONTS if Path(path).is_file()]
        if not found:
            self.skipTest("no Chinese font installed")
        self.assertEqual(draw.font(40, found[-1]).path, found[-1])
        self.assertEqual(draw.font(40, "/no/such/font.ttf").path, found[0])

    def test_wrapped_lines_fit_and_keep_every_letter(self):
        for text in TEXTS:
            with self.subTest(text=text[:12]):
                lines = draw.wrap(text, self.font, 600)
                self.assertTrue(all(self.width(line) <= 600 for line in lines))
                self.assertEqual("".join(lines).replace(" ", ""), text.replace(" ", "").replace("\n", ""))

    def test_each_line_break_starts_a_line_and_blank_lines_stay(self):
        self.assertEqual(draw.wrap("第一行\n\n第三行", self.font, 600), ["第一行", "", "第三行"])

    def test_words_move_down_whole_in_order(self):
        text = "Thanks for the reply, see you tomorrow at the café in Việt Nam"
        lines = draw.wrap(text, self.font, 600)
        self.assertGreater(len(lines), 1)
        self.assertEqual(" ".join(lines).split(), text.split())

    def test_a_space_at_the_break_makes_no_empty_line(self):
        self.assertEqual(draw.wrap("hello ", self.font, self.width("hello")), ["hello"])
        width = max(self.width("hello"), self.width("world"))
        self.assertEqual(draw.wrap("hello   world", self.font, width), ["hello", "world"])

    def test_times_and_divide_signs_are_not_letters(self):
        # as letters, "A×" would move down whole with the B
        self.assertEqual(draw.wrap("1 A×BC", self.font, self.width("1 A×")), ["1 A×", "BC"])

    def test_a_character_wider_than_the_line_gets_its_own(self):
        self.assertEqual(draw.wrap("中文", self.font, 1), ["中", "文"])

    def test_default_font_wraps_clips_and_draws_mixed_text_without_cjk_fonts(self):
        with mock.patch.object(draw, "FONTS", ()):
            face = draw.font(72)
        text = "中文\nHello"
        width = face.getlength("中文…")
        self.assertEqual(draw.wrap(text, face, width, max_lines=1), ["中文…"])
        self.assertEqual(draw.clip(text, face, width), "中文…")
        image, pen = draw.canvas()
        pen.text((10, 10), draw.clip(text, face, width), font=face, fill=0)
        self.assertEqual(image.getextrema()[0], 0)

    def test_one_line_uses_an_ellipsis_only_when_it_fits(self):
        width = self.width("…")
        self.assertEqual(draw.wrap("Hello\nworld", self.font, width, max_lines=1), ["…"])
        self.assertEqual(draw.wrap("Hello\nworld", self.font, width - 1, max_lines=1), [""])
        self.assertEqual(draw.wrap("中", self.font, 1, max_lines=1), ["中"])

    def test_past_max_lines_the_last_line_ends_with_an_ellipsis(self):
        text = "中文" * 60
        full = draw.wrap(text, self.font, 600)
        lines = draw.wrap(text, self.font, 600, max_lines=3)
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[:2], full[:2])
        self.assertTrue(lines[2].endswith("…") and full[2].startswith(lines[2][:-1]))
        self.assertLessEqual(self.width(lines[2]), 600)
        self.assertEqual(draw.wrap("短", self.font, 600, max_lines=3), ["短"])
        with self.assertRaises(ValueError):
            draw.wrap(text, self.font, 600, max_lines=0)

    def test_clip_keeps_the_start_that_fits(self):
        text = "一段很长的标题" * 10
        self.assertEqual(draw.clip("短", self.font, 600), "短")
        clipped = draw.clip(text, self.font, 600)
        self.assertEqual(clipped, text[: len(clipped) - 1] + "…")
        self.assertLessEqual(self.width(clipped), 600)
        self.assertGreater(self.width(text[: len(clipped)] + "…"), 600)  # one more character would not fit
        self.assertEqual(draw.clip("第一行\n第二行", self.font, 2000), "第一行 第二行")
        self.assertEqual(draw.clip("中文", self.font, 1), "")


if __name__ == "__main__":
    unittest.main()
