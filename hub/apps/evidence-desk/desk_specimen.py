"""Synthetic map widget with one intentional layout defect, used only in previews."""

from __future__ import annotations

import math

from PIL import Image, ImageDraw


def _terrain(width, height):
    # A scalar field, not geographic data. Quantize its isolines into a paper atlas.
    terrain = bytearray()
    for y in range(height):
        ridge = math.sin(y / 43) * 13 + math.sin(y / 16) * 4
        for x in range(width):
            dx = x + ridge + math.sin((x - y) / 17) * 3
            dy = y + math.cos(x / 30) * 7 + math.cos((x + y) / 11) * 2
            z = (230 * math.exp(-((dx - 250) ** 2 / 28800 + (dy - 112) ** 2 / 14700))
                 + 270 * math.exp(-((dx - 662) ** 2 / 48000 + (dy - 260) ** 2 / 28500))
                 + 190 * math.exp(-((dx - 96) ** 2 / 30000 + (dy - 450) ** 2 / 18000)))
            if z % 48 < 3:
                tone = 119
            elif z % 12 < 2:
                tone = 170
            else:
                tone = 253 - int(z / 32) * 2
            terrain.append(tone)
    return Image.frombytes("L", (width, height), bytes(terrain))


def _map(size, face):
    image = _terrain(*size)
    draw = ImageDraw.Draw(image)

    def path(points, width, ink):
        draw.line(points, width=width, fill=ink, joint="curve")

    river = [(440 - y // 2 + 17 * math.cos(y / 37) + 8 * math.sin(y / 13), y)
             for y in range(size[1])]
    path(river, 15, 255)
    path(river, 8, 136)
    path(river, 3, 238)
    route = [(-8, 276), (93, 303), (129, 292), (187, 320), (201, 311), (177, 288),
             (130, 243), (103, 199), (125, 156), (188, 133), (228, 146), (249, 170),
             (270, 173), (299, 221), (354, 268), (406, 275), (434, 304), (465, 292),
             (500, 311), (485, 337), (501, 357), (534, 356), (587, 302), (579, 285),
             (537, 260), (535, 233), (559, 210), (602, 218), (627, 177), (689, 172), (744, 129)]
    path(route, 16, 255)
    path(route, 8, 0)
    for x, y in (route[7], route[14], route[21]):
        draw.ellipse((x-14, y-14, x+14, y+14), fill=255, outline=0, width=5)
    for x, y, text in ((224, 85, "1410"), (364, 343, "980"), (697, 276, "1680")):
        draw.text((x, y), text, fill=51, font=face(22, "mono"), anchor="mm",
                  stroke_width=4, stroke_fill=255)
    draw.ellipse((22, 22, 108, 108), fill=255, outline=17, width=2)
    draw.polygon([(65, 31), (47, 79), (65, 70), (83, 79)], fill=0)
    draw.polygon([(66, 40), (66, 67), (78, 74)], fill=255)
    draw.text((65, 88), "N", font=face(19, "mono"), fill=0, anchor="mm")
    draw.rectangle((22, 380, 227, 434), fill=255, outline=34, width=2)
    for i in range(4):
        draw.rectangle((37+i*25, 402, 62+i*25, 414), fill=255 if i % 2 else 0, outline=0, width=2)
    draw.text((147, 407), "500 m", font=face(22, "mono"), fill=0, anchor="lm")
    return image


def _tooltip(image, fixed, face, zh):
    draw = ImageDraw.Draw(image)
    x = 471 if fixed else 763
    edge = x + 240 if fixed else x
    draw.polygon([(744, 129), (edge, 113), (edge, 145)], fill=0)
    draw.rounded_rectangle((x, 73, x + 240, 185), radius=12, fill=0, outline=255, width=3)
    draw.text((x+19, 105), "北侧山口" if zh else "North Pass",
              font=face(34, "bold"), anchor="lm", fill=255)
    draw.text((x+20, 151), "1,842 m", font=face(28, "mono"), anchor="lm", fill=255)
    draw.ellipse((729, 114, 759, 144), fill=0, outline=255, width=3)
    draw.ellipse((739, 124, 749, 134), fill=255)
    return image


def preview(now, size, face, zh):
    names = (["右边界 · 短地名", "右边界 · 长地名", "左侧标注位置"]
             if zh else ["Right edge, short name", "Right edge, long name", "Left label position"])
    report = {
        "demo": True,
        "recorded_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "claim": "地图右侧的地名不再被截断" if zh else "Map labels now fit at the right edge",
        "before": "r.017",
        "after": "r.018",
        "checks": [
            {"name": name, "before": state, "after": "pass"}
            for name, state in zip(names, ["fail", "fail", "pass"])
        ],
        "unverified": (["真机横竖屏切换", "系统字号放大至 200%"] if zh
                       else ["Rotation on a real device", "System text at 200%"]),
    }
    base = _map(size, face)
    return report, tuple(_tooltip(base.copy(), fixed, face, zh) for fixed in (False, True))
