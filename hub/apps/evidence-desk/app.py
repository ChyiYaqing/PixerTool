"""Evidence Desk: an offline, single-page proof for the native Pixer panel."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pixer
from PIL import Image, ImageChops, ImageDraw, ImageFont
from pixer.draw import FONTS, SIZE, wrap

from evidence_io import read_bundle

LEFT, RIGHT = 64, 1808
VIEW = (848, 456)
CJK = any(Path(name).is_file() for name in FONTS)
SANS = (*FONTS, "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
BOLD = ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc", *SANS)
SERIF = ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
         "/System/Library/Fonts/Supplemental/Songti.ttc",
         *(BOLD if CJK else ("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",)))
MONO = ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "/System/Library/Fonts/Menlo.ttc")


@lru_cache(maxsize=48)
def face(size, style="sans"):
    for name in {"sans": SANS, "bold": BOLD, "serif": SERIF, "mono": MONO}[style]:
        if Path(name).is_file():
            index = 2 if "CJK-" in name else 0  # Simplified Chinese face in Noto's collections
            return ImageFont.truetype(name, size, index=index)
    return ImageFont.load_default(size)


def compare(pair):
    """Never upscale. Compare in display space after identical filtering and 4-bit rounding."""
    samples = []
    for src in pair:
        sample = src.copy()
        sample.thumbnail(VIEW, Image.Resampling.LANCZOS)
        samples.append(sample.point([((v + 8) // 17) * 17 for v in range(256)]))
    delta = ImageChops.difference(*samples)
    changed = delta.width * delta.height - delta.histogram()[0]
    return samples, changed


class Sheet:
    def __init__(self, zh):
        self.zh = zh
        self.image = Image.new("L", SIZE, 255)
        self.d = ImageDraw.Draw(self.image)

    def t(self, zh, en):
        return zh if self.zh else en

    def text(self, x, y, value, size, style="sans", ink=0, align="l"):
        self.d.text((x, y), value, font=face(size, style), fill=ink, anchor=align + "m")

    def field(self, x, y, value, width, size, style="sans", lines=1):
        """Use the available column but never silently clip a test name or missing proof."""
        if not CJK and any(ord(c) > 255 for c in value):
            raise ValueError("install a CJK font to render non-Latin report text")
        for pts in range(size, 19, -2):
            font = face(pts, style)
            if font.getlength(value) <= width:
                self.text(x, y, value, pts, style)
                return
            if lines == 2 and pts <= 32:
                parts = wrap(value, font, width)
                if len(parts) == 2:
                    for i, part in enumerate(parts):
                        self.text(x, y + (i - .5) * (pts + 4), part, pts, style)
                    return
        raise ValueError("report text is too wide; shorten the long field")

    def rule(self, y, start=LEFT, end=RIGHT, ink=0, width=3):
        self.d.line((start, y, end, y), fill=ink, width=width)

    def masthead(self, report):
        d = self.d
        d.rectangle((LEFT, 44, 103, 87), outline=0, width=4)
        d.rectangle((74, 34, 113, 77), fill=255, outline=0, width=4)
        d.ellipse((92, 51, 124, 83), fill=255, outline=0, width=5)
        d.line((120, 79, 134, 93), fill=0, width=7)
        self.text(152, 61, self.t("证据桌", "Evidence Desk"), 46, "bold")
        if self.zh:
            self.text(318, 65, "EVIDENCE DESK", 29, "mono", 68)
        if report.get("demo"):
            d.rectangle((795, 33, 1077, 89), fill=0)
            self.text(936, 60, self.t("演示数据  /  DEMO", "DEMO DATA"), 28, "bold", 255, "m")
        stamp = report["recorded_at"][:16].replace("T", " ") + " UTC"
        self.text(RIGHT, 62, stamp, 30, "mono", 51, "r")
        self.rule(113, width=5)
        self.rule(122, width=2)
        self.text(LEFT, 189, self.t("改动说明", "CLAIM"), 32, "bold", 85)
        self.field(244, 185, report["claim"], 1530, 71, "serif", 2)
        self.rule(248, ink=136, width=2)

    def plates(self, report, pair):
        samples, changed = compare(pair)
        w, h = samples[0].size
        for i, x in enumerate((LEFT, 960)):
            version = report[("before", "after")[i]]
            if not CJK and not version.isascii():
                raise ValueError("use ASCII revision names or install a CJK font")
            self.d.rectangle((x, 269, x + 47, 316), fill=0)
            self.text(x + 24, 291, "AB"[i], 33, "bold", 255, "m")
            self.text(x + 70, 290, (self.t("变更前", "Before"), self.t("变更后", "After"))[i], 37, "bold")
            self.text(x + VIEW[0], 292, version, 31, "mono" if version.isascii() else "sans", 51, "r")
            self.d.rectangle((x - 2, 334, x + VIEW[0] + 1, 337 + VIEW[1]), fill=238, outline=0, width=2)
            self.image.paste(samples[i], (x + (VIEW[0] - w) // 2, 336 + (VIEW[1] - h) // 2))
        x, y = report.get("crop", [0, 0])[:2]
        sw, sh = pair[0].size
        label = f"{sw} × {sh} px   /   " + ("1:1" if (w, h) == (sw, sh) else f"{w} × {h} px")
        if "crop" in report:
            label += f"   @ {x},{y}"
        self.text(LEFT, 830, label, 28, "mono", 68)
        note = self.t("灰阶变化", "Changed pixels")
        self.text(RIGHT, 828, f"{note}   {changed:,} px   /   {changed/(w*h):.2%}", 29, "sans", 51, "r")

    def status(self, x, y, state):
        # Shape and words both identify each state, even when the panel has ghosting.
        d = self.d
        label = {"pass": self.t("通过", "Pass"), "fail": self.t("失败", "Fail"),
                 "skip": self.t("跳过", "Skip"), "unknown": self.t("未知", "Unknown")}[state]
        box = (x - 19, y - 19, x + 19, y + 19)
        if state == "fail":
            d.ellipse(box, fill=0)
            for s in (-1, 1):
                d.line((x - 8, y - 8*s, x + 8, y + 8*s), fill=255, width=4)
        else:
            d.ellipse(box, outline=0, width=3)
            if state == "pass":
                d.line([(x-10, y), (x-3, y+7), (x+11, y-8)], fill=0, width=4)
            elif state == "skip":
                d.line((x-10, y, x+10, y), fill=0, width=4)
            else:
                self.text(x, y, "?", 28, "bold", align="m")
        self.text(x + 34, y-2, label, 32 if state != "unknown" else 23, "bold")

    def pending(self, report, left=1170, top=871):
        items = report["unverified"]
        self.rule(top, left, width=5)
        self.text(left, top + 49, self.t("尚未验证", "Unverified"), 43, "serif")
        self.text(RIGHT, top + 52, f"{len(items):02d}", 41, "mono", align="r")
        self.rule(top + 100, left)
        if not items:
            self.text(left, top + 166, self.t("报告未列出待验证项", "None listed in the report"), 34)
        stride = min(109, (1318 - top - 100) // max(1, len(items)))
        for i, item in enumerate(items):
            y = top + 100 + (i + .5) * stride
            self.d.rectangle((left, y-15, left+31, y+16), outline=0, width=3)
            self.field(left + 58, y-2, item, RIGHT - left - 60, 39, lines=2)
            if i < len(items) - 1:
                self.rule(y + stride/2, left, ink=187, width=2)

    def ledger(self, report):
        checks = report["checks"]
        passed = sum(c["after"] == "pass" for c in checks)
        self.rule(871, end=1100, width=5)
        self.text(LEFT, 920, self.t("检查记录", "Checks"), 43, "serif")
        self.text(325, 923, f"{passed} / {len(checks)} " + self.t("通过", "passed"), 31, "bold")
        self.text(722, 924, self.t("变更前", "Before"), 30, "bold", 68)
        self.text(952, 924, self.t("变更后", "After"), 30, "bold", 68)
        self.rule(971, end=1100)
        dy = min(109, 328 // len(checks))
        for i, check in enumerate(checks):
            y = 972 + dy*i + dy//2
            self.text(LEFT, y, f"{i+1:02d}", 29, "mono", 102)
            self.field(139, y-2, check["name"], 540, 37, lines=2)
            self.status(729, y, check["before"])
            self.status(963, y, check["after"])
            if i < len(checks) - 1:
                self.rule(y+dy//2, end=1100, ink=187, width=2)

    def test_page(self, report):
        checks = report["checks"]
        passed = sum(c["after"] == "pass" for c in checks)
        self.text(LEFT, 301, self.t("检查记录", "Checks"), 43, "serif")
        self.text(321, 305, f"{passed} / {len(checks)} " + self.t("通过", "passed"), 31, "bold")
        for side, x in (("before", 678), ("after", 1280)):
            self.text(x, 299, self.t("变更前", "Before") if side == "before" else self.t("变更后", "After"),
                      32, "bold", 68)
            self.field(x+146, 299, report[side], 380, 32)
        self.rule(355)
        dy = min(188, 556 // len(checks))
        for i, check in enumerate(checks):
            y = 356 + dy*i + dy//2
            self.text(LEFT, y, f"{i+1:02d}", 31, "mono", 85)
            self.field(141, y-2, check["name"], 484, 41, lines=2)
            for n, x in enumerate((678, 1280)):
                state = check[("before", "after")[n]]
                self.status(x+19, y - (33 if "observed" in check else 0), state)
                if "observed" in check:
                    self.field(x, y+31, check["observed"][n], 523, 32, lines=2)
            if i < len(checks) - 1:
                self.rule(y+dy//2, ink=170, width=2)
        self.pending(report, LEFT, 399 + len(checks)*dy)

    def draw(self, report, pair):
        self.masthead(report)
        if pair is None:
            self.test_page(report)
        else:
            self.plates(report, pair)
            self.ledger(report)
            self.pending(report)
        self.rule(1318, width=4)
        self.text(LEFT, 1358, self.t("结果由提交者提供，证据桌不运行测试。",
                                    "Reported results only. No tests run by the display."), 28, ink=68)
        self.text(RIGHT, 1360, "EVIDENCE DESK   /   01", 26, "mono", 68, "r")
        return self.image


def render(ctx) -> bytes:
    language = ctx.config["language"]
    if language not in ("auto", "zh", "en"):
        raise ValueError("language must be auto, zh or en")
    if language == "zh" and not CJK:
        raise ValueError("install a CJK font or select language=en")
    sheet = Sheet(language == "zh" or (language == "auto" and CJK))
    if ctx.preview:
        from desk_specimen import preview

        report, pair = preview(ctx.now, VIEW, face, sheet.zh)
    else:
        report, pair = read_bundle(ctx.data_dir)
    packed, _, _ = pixer.encode_image(sheet.draw(report, pair), dither="none")
    return packed
