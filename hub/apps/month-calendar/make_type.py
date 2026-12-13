"""Developer tool: compile only the glyphs used by the calendar (no runtime font dependency).

Usage: python make_type.py Lora-Regular.ttf Lora-Bold.ttf DMMono-Regular.ttf NotoSerifCJK-Regular.ttc
Requires FontTools for this build step only. For a standalone Noto Serif CJK SC
regular OTF, supply the OTF instead of the collection.
"""
import argparse
import json
from pathlib import Path


def extract(path, chars, collection_index):
    from fontTools.pens.basePen import BasePen
    from fontTools.ttLib import TTFont

    class OutlinePen(BasePen):
        def __init__(self, glyph_set):
            super().__init__(glyph_set)
            self.contours = []

        def _moveTo(self, point):
            self.contours.append([point])

        def _lineTo(self, point):
            self.contours[-1].append(point)

        def _qCurveToOne(self, control, end):
            self.contours[-1].append((*control, *end))

        def _curveToOne(self, control1, control2, end):
            self.contours[-1].append((*control1, *control2, *end))

    kwargs = {"fontNumber": collection_index} if path.suffix.lower() in {".ttc", ".otc"} else {}
    with TTFont(path, **kwargs) as font:
        glyphs, cmap = font.getGlyphSet(), font.getBestCmap()
        result = {}
        for char in sorted(set(chars)):
            glyph = glyphs[cmap[ord(char)]]
            pen = OutlinePen(glyphs)
            glyph.draw(pen)
            result[char] = [glyph.width, pen.contours]
        return [font["head"].unitsPerEm, result]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("display_font", "figures_font", "label_font", "han_font"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    faces = {
        "display": extract(args.display_font, "0123456789ADFJMNOSabceghilmnoprstuvy", 0),
        "figures": extract(args.figures_font, "0123456789", 0),
        "label": extract(args.label_font, " 0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", 0),
        "han": extract(args.han_font, "一二三四五六七八九十今日月年周山水历", 2),
    }
    out = Path(__file__).with_name("ink-type.json")
    def compact(obj):
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))

    # One glyph per line so future letter-set edits produce readable diffs.
    sections = []
    for face, (units, glyphs) in faces.items():
        rows = ",\n".join(f"    {compact(ch)}: {compact(glyph)}" for ch, glyph in glyphs.items())
        sections.append(f'  "{face}": [{units}, {{\n{rows}\n  }}]')
    out.write_text("{\n" + ",\n".join(sections) + "\n}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
