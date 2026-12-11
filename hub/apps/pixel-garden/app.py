"""Procedural Pixel Garden botanical ink illustration for Pixer frames."""

from __future__ import annotations

import hashlib
import math
import random

from pixer.render import FRAME_BYTES, PANEL_HEIGHT, PANEL_WIDTH, RenderResult

ROW_STRIDE = PANEL_WIDTH // 2

_BAYER_4X4: tuple[tuple[int, int, int, int], ...] = (
    (0, 8, 2, 10),
    (12, 4, 14, 6),
    (3, 11, 1, 9),
    (15, 7, 13, 5),
)

_INVERT_TABLE = bytes(((15 - (b >> 4)) << 4) | (15 - (b & 0x0F)) for b in range(256))

_GENERA: tuple[str, ...] = (
    "PRUNUS",
    "ACER",
    "PINUS",
    "CAMELIA",
    "WISTERIA",
    "GINKGO",
    "SALIX",
    "MAGNOLIA",
)

_SPECIES: tuple[str, ...] = (
    "PIXERA",
    "UMBRA",
    "SERENA",
    "NOCTIS",
    "ALBA",
    "MONS",
    "AUREA",
    "STILLATA",
)

_GLYPHS: dict[str, tuple[int, ...]] = {
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
    "-": (0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00, 0x00),
    ".": (0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C, 0x00),
    ",": (0x00, 0x00, 0x00, 0x00, 0x00, 0x04, 0x04, 0x08),
    ":": (0x00, 0x0C, 0x0C, 0x00, 0x0C, 0x0C, 0x00, 0x00),
    "/": (0x01, 0x01, 0x02, 0x04, 0x08, 0x10, 0x10, 0x00),
    "|": (0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x00),
    "#": (0x0A, 0x0A, 0x1F, 0x0A, 0x1F, 0x0A, 0x0A, 0x00),
    "(": (0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02, 0x00),
    ")": (0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08, 0x00),
    "'": (0x04, 0x04, 0x08, 0x00, 0x00, 0x00, 0x00, 0x00),
    "!": (0x04, 0x04, 0x04, 0x04, 0x04, 0x00, 0x04, 0x00),
    "?": (0x0E, 0x11, 0x01, 0x02, 0x04, 0x00, 0x04, 0x00),
    "0": (0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E, 0x00),
    "1": (0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E, 0x00),
    "2": (0x0E, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1F, 0x00),
    "3": (0x1F, 0x02, 0x04, 0x02, 0x01, 0x11, 0x0E, 0x00),
    "4": (0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02, 0x00),
    "5": (0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E, 0x00),
    "6": (0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E, 0x00),
    "7": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08, 0x00),
    "8": (0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E, 0x00),
    "9": (0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C, 0x00),
    "A": (0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11, 0x00),
    "B": (0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E, 0x00),
    "C": (0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E, 0x00),
    "D": (0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C, 0x00),
    "E": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F, 0x00),
    "F": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10, 0x00),
    "G": (0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F, 0x00),
    "H": (0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11, 0x00),
    "I": (0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E, 0x00),
    "J": (0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0C, 0x00),
    "K": (0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11, 0x00),
    "L": (0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F, 0x00),
    "M": (0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11, 0x00),
    "N": (0x11, 0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x00),
    "O": (0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E, 0x00),
    "P": (0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10, 0x00),
    "Q": (0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D, 0x00),
    "R": (0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11, 0x00),
    "S": (0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E, 0x00),
    "T": (0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x00),
    "U": (0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E, 0x00),
    "V": (0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04, 0x00),
    "W": (0x11, 0x11, 0x11, 0x15, 0x15, 0x15, 0x0A, 0x00),
    "X": (0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11, 0x00),
    "Y": (0x11, 0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x00),
    "Z": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F, 0x00),
}


class InkBuffer:
    def __init__(self, bg: int = 15) -> None:
        nibble = bg & 0x0F
        self.buf = bytearray([nibble | (nibble << 4)]) * FRAME_BYTES
        self._pairs = tuple(bytes([i | (i << 4)]) for i in range(16))

    def set_pixel(self, x: int, y: int, level: int) -> None:
        if 0 <= x < PANEL_WIDTH and 0 <= y < PANEL_HEIGHT:
            idx = y * ROW_STRIDE + (x >> 1)
            nibble = level & 0x0F
            if x & 1:
                self.buf[idx] = (self.buf[idx] & 0x0F) | (nibble << 4)
            else:
                self.buf[idx] = (self.buf[idx] & 0xF0) | nibble

    def fill_span(self, x0: int, x1: int, y: int, level: int) -> None:
        if y < 0 or y >= PANEL_HEIGHT:
            return
        left = 0 if x0 < 0 else x0
        right = PANEL_WIDTH if x1 > PANEL_WIDTH else x1
        if left >= right:
            return
        nibble = level & 0x0F
        base = y * ROW_STRIDE
        buf = self.buf
        if left & 1:
            idx = base + (left >> 1)
            buf[idx] = (buf[idx] & 0x0F) | (nibble << 4)
            left += 1
        if right & 1:
            right -= 1
            idx = base + (right >> 1)
            buf[idx] = (buf[idx] & 0xF0) | nibble
        if left < right:
            b0 = base + (left >> 1)
            b1 = base + (right >> 1)
            buf[b0:b1] = self._pairs[nibble] * (b1 - b0)

    def fill_rect(self, x: int, y: int, w: int, h: int, level: int) -> None:
        y0 = max(0, y)
        y1 = min(PANEL_HEIGHT, y + h)
        x1 = x + w
        for row in range(y0, y1):
            self.fill_span(x, x1, row, level)

    def stroke_rect(self, x: int, y: int, w: int, h: int, level: int, thickness: int = 2) -> None:
        t = max(1, min(thickness, w, h))
        self.fill_rect(x, y, w, t, level)
        self.fill_rect(x, y + h - t, w, t, level)
        self.fill_rect(x, y, t, h, level)
        self.fill_rect(x + w - t, y, t, h, level)

    def fill_disc(self, cx: float, cy: float, radius: float, level: int) -> None:
        if radius <= 0.4:
            self.set_pixel(int(round(cx)), int(round(cy)), level)
            return
        r2 = radius * radius
        y0 = max(0, int(math.floor(cy - radius)))
        y1 = min(PANEL_HEIGHT - 1, int(math.ceil(cy + radius)))
        for y in range(y0, y1 + 1):
            dy = y - cy
            rem = r2 - dy * dy
            if rem < 0.0:
                continue
            dx = math.sqrt(rem)
            self.fill_span(int(math.ceil(cx - dx)), int(math.floor(cx + dx)) + 1, y, level)

    def fill_ellipse(self, cx: float, cy: float, rx: float, ry: float, level: int) -> None:
        if rx <= 0.5 or ry <= 0.5:
            return
        y0 = max(0, int(math.floor(cy - ry)))
        y1 = min(PANEL_HEIGHT - 1, int(math.ceil(cy + ry)))
        inv_ry2 = 1.0 / (ry * ry)
        for y in range(y0, y1 + 1):
            dy = y - cy
            t = 1.0 - dy * dy * inv_ry2
            if t < 0.0:
                continue
            dx = rx * math.sqrt(t)
            self.fill_span(int(math.ceil(cx - dx)), int(math.floor(cx + dx)) + 1, y, level)

    def draw_bezier_stem(
        self,
        p0: tuple[float, float],
        p1: tuple[float, float],
        p2: tuple[float, float],
        r0: float,
        r1: float,
        level: int,
        highlight: int,
    ) -> None:
        chord = math.hypot(p2[0] - p0[0], p2[1] - p0[1])
        steps = max(12, int(chord * 0.7))
        x0, y0 = p0
        x1, y1 = p1
        x2, y2 = p2
        for i in range(steps + 1):
            t = i / steps
            mt = 1.0 - t
            x = mt * mt * x0 + 2.0 * mt * t * x1 + t * t * x2
            y = mt * mt * y0 + 2.0 * mt * t * y1 + t * t * y2
            r = r0 + (r1 - r0) * t
            self.fill_disc(x, y, r, level)
            if r >= 4.0:
                self.fill_disc(x - r * 0.28, y - r * 0.12, r * 0.36, highlight)

    def draw_leaf(self, cx: float, cy: float, angle: float, length: float, width: float, shade: int) -> None:
        cos_a = math.cos(angle)
        sin_a = math.sin(angle)
        steps = max(7, int(length * 0.45))
        outline = max(1, shade - 4)
        vein = min(13, shade + 4)
        for i in range(steps + 1):
            t = i / steps
            profile = math.sin(t * math.pi)
            radius = max(1.0, width * (0.15 + 0.85 * profile))
            px = cx + cos_a * (t * length)
            py = cy + sin_a * (t * length)
            self.fill_disc(px, py, radius + 1.4, outline)
        for i in range(1, steps):
            t = i / steps
            profile = math.sin(t * math.pi)
            radius = max(0.8, width * (0.12 + 0.82 * profile))
            px = cx + cos_a * (t * length)
            py = cy + sin_a * (t * length)
            self.fill_disc(px, py, radius, shade)
        for i in range(2, steps - 1):
            t = i / steps
            px = cx + cos_a * (t * length)
            py = cy + sin_a * (t * length)
            self.fill_disc(px, py, max(0.7, width * 0.14), vein)

    def draw_blossom(self, cx: float, cy: float, radius: float, rng: random.Random) -> None:
        petals = rng.choice((5, 5, 6))
        base_angle = rng.uniform(0.0, math.tau)
        petal_tone = rng.choice((12, 13, 14))
        for i in range(petals):
            a = base_angle + (i * math.tau / petals)
            px = cx + math.cos(a) * (radius * 0.62)
            py = cy + math.sin(a) * (radius * 0.62)
            self.fill_disc(px, py, radius * 0.56 + 1.6, 2)
        for i in range(petals):
            a = base_angle + (i * math.tau / petals)
            px = cx + math.cos(a) * (radius * 0.62)
            py = cy + math.sin(a) * (radius * 0.62)
            self.fill_disc(px, py, radius * 0.54, petal_tone)
        self.fill_disc(cx, cy, radius * 0.34, 4)
        self.fill_disc(cx, cy, radius * 0.2, 1)

    def draw_text_centered(self, y: int, text: str, scale: int, level: int) -> None:
        upper = "".join(ch if ch in _GLYPHS else " " for ch in text.upper())
        if not upper:
            return
        total_w = len(upper) * 6 * scale - scale
        x = max(0, (PANEL_WIDTH - total_w) // 2)
        step = 6 * scale
        for ch in upper:
            glyph = _GLYPHS.get(ch, _GLYPHS["?"])
            for row_idx, bits in enumerate(glyph):
                if not bits:
                    continue
                for col in range(5):
                    if bits & (1 << (4 - col)):
                        self.fill_rect(x + col * scale, y + row_idx * scale, scale, scale, level)
            x += step

    def packed(self, *, invert: bool = False) -> bytes:
        raw = bytes(self.buf)
        return raw.translate(_INVERT_TABLE) if invert else raw


def _draw_frame_border(canvas: InkBuffer) -> None:
    canvas.stroke_rect(44, 44, PANEL_WIDTH - 88, PANEL_HEIGHT - 88, 2, 3)
    canvas.stroke_rect(62, 62, PANEL_WIDTH - 124, PANEL_HEIGHT - 124, 9, 2)
    mark = 22
    for cx, cy, dx, dy in (
        (78, 78, 1, 1),
        (PANEL_WIDTH - 79, 78, -1, 1),
        (78, PANEL_HEIGHT - 79, 1, -1),
        (PANEL_WIDTH - 79, PANEL_HEIGHT - 79, -1, -1),
    ):
        x0 = cx if dx > 0 else cx - mark
        y0 = cy if dy > 0 else cy - mark
        canvas.fill_rect(x0, cy, mark, 2, 4)
        canvas.fill_rect(cx, y0, 2, mark, 4)


def _draw_backdrop(canvas: InkBuffer, rng: random.Random) -> None:
    sun_x = rng.randint(420, 620) if rng.random() < 0.5 else rng.randint(1250, 1450)
    sun_y = rng.randint(250, 390)
    sun_r = rng.randint(115, 148)
    r2 = sun_r * sun_r
    for y in range(sun_y - sun_r, sun_y + sun_r + 1, 2):
        dy = y - sun_y
        rem = r2 - dy * dy
        if rem <= 0:
            continue
        dx = int(math.sqrt(rem))
        bayer_row = _BAYER_4X4[(y >> 1) & 3]
        for x in range(sun_x - dx, sun_x + dx + 1, 2):
            dist = math.hypot(x - sun_x, dy) / sun_r
            tone = 12.6 + dist * 1.9
            base = int(tone)
            frac = tone - base
            lvl = base + (1 if (frac * 16.0) > bayer_row[(x >> 1) & 3] else 0)
            if lvl < 15:
                canvas.fill_rect(x, y, 2, 2, min(14, max(12, lvl)))

    phase_a = rng.uniform(0.0, math.tau)
    phase_b = rng.uniform(0.0, math.tau)
    horizon_y = 1094
    for x in range(120, PANEL_WIDTH - 120, 3):
        nx = (x - 120) / (PANEL_WIDTH - 240)
        hill_h = (
            62.0 * math.sin(nx * math.pi)
            + 26.0 * math.sin(nx * 4.2 + phase_a)
            + 14.0 * math.cos(nx * 7.5 + phase_b)
        )
        top_y = int(horizon_y - max(12.0, hill_h))
        bayer_col = x & 3
        for y in range(top_y, horizon_y, 3):
            depth = (y - top_y) / max(1, horizon_y - top_y)
            thresh = int((1.0 - depth * 0.5) * 10)
            if _BAYER_4X4[y & 3][bayer_col] > thresh:
                canvas.fill_rect(x, y, 2, 2, 13 if depth < 0.55 else 14)

    canvas.fill_rect(150, horizon_y, PANEL_WIDTH - 300, 3, 4)
    canvas.fill_rect(210, horizon_y + 7, PANEL_WIDTH - 420, 2, 10)


def _draw_ceramic_pot(canvas: InkBuffer, cx: int, base_y: int, rng: random.Random) -> tuple[float, float]:
    pot_h = 176
    top_y = base_y - pot_h
    top_half = 178.0
    bot_half = 114.0

    for y in range(base_y + 2, base_y + 26, 2):
        frac = (y - base_y) / 24.0
        half = int((bot_half + 70.0) * math.sqrt(max(0.0, 1.0 - frac * frac)))
        bayer_row = _BAYER_4X4[(y >> 1) & 3]
        for x in range(cx - half, cx + half, 2):
            if bayer_row[(x >> 1) & 3] < int((1.0 - frac) * 11):
                canvas.fill_rect(x, y, 2, 2, 10 if frac < 0.45 else 12)

    for row in range(pot_h):
        t = row / max(1, pot_h - 1)
        bulge = math.sin(t * math.pi) * 26.0
        half_w = top_half * (1.0 - t) + bot_half * t + bulge
        y = top_y + row
        x_left = int(cx - half_w)
        x_right = int(cx + half_w)
        band_w = max(1, x_right - x_left)
        stripe = 54 <= row <= 62 or 124 <= row <= 128
        for seg in range(12):
            sx0 = x_left + (band_w * seg) // 12
            sx1 = x_left + (band_w * (seg + 1)) // 12
            light = seg / 11.0
            if stripe:
                tone = 3 if light > 0.45 else 5
            else:
                tone = int(round(10.5 - 6.8 * (light ** 1.15)))
            canvas.fill_span(sx0, sx1, y, max(2, min(12, tone)))
        canvas.fill_span(x_left, x_left + 4, y, 2)
        canvas.fill_span(x_right - 4, x_right, y, 2)

    rim_w = int(top_half * 2.12)
    rim_x = cx - rim_w // 2
    canvas.fill_rect(rim_x, top_y - 14, rim_w, 24, 7)
    canvas.fill_rect(rim_x + 12, top_y - 10, rim_w // 3, 14, 10)
    canvas.fill_rect(rim_x + (rim_w * 2) // 3, top_y - 10, rim_w // 3 - 10, 14, 4)
    canvas.stroke_rect(rim_x, top_y - 14, rim_w, 24, 2, 3)
    canvas.fill_rect(cx - int(bot_half) + 6, base_y - 8, int(bot_half * 2) - 12, 10, 3)

    soil_y = top_y - 12
    canvas.fill_ellipse(cx, soil_y, top_half - 10, 26, 4)
    canvas.fill_ellipse(cx, soil_y + 4, top_half - 24, 18, 3)
    for _ in range(90):
        px = cx + rng.uniform(-(top_half - 24), top_half - 24)
        py = soil_y + rng.uniform(-16, 12)
        canvas.fill_disc(px, py, rng.uniform(1.2, 3.4), rng.choice((1, 2, 5, 6)))
    for _ in range(9):
        px = cx + rng.uniform(-(top_half - 42), top_half - 42)
        py = soil_y + rng.uniform(-10, 8)
        pr = rng.uniform(6.0, 12.0)
        canvas.fill_ellipse(px, py, pr + 1.5, pr * 0.62 + 1.5, 2)
        canvas.fill_ellipse(px, py, pr, pr * 0.6, rng.choice((8, 9, 10, 11)))

    return float(cx + rng.uniform(-18.0, 18.0)), float(soil_y - 4.0)


def _draw_garden_specimen(
    canvas: InkBuffer,
    origin: tuple[float, float],
    rng: random.Random,
) -> None:
    leaves: list[tuple[float, float, float, float, float, int]] = []
    blossoms: list[tuple[float, float, float]] = []

    def grow(
        x0: float,
        y0: float,
        angle: float,
        length: float,
        radius: float,
        depth: int,
    ) -> None:
        bend = rng.uniform(-0.34, 0.34)
        mid_a = angle + bend * 0.55
        ctrl_x = x0 + math.cos(mid_a) * (length * 0.54)
        ctrl_y = y0 + math.sin(mid_a) * (length * 0.54)
        end_a = angle + bend
        x2 = x0 + math.cos(end_a) * length
        y2 = y0 + math.sin(end_a) * length
        x2 = max(180.0, min(PANEL_WIDTH - 180.0, x2))
        y2 = max(165.0, min(900.0, y2))

        r1 = max(2.2, radius * 0.64)
        bark_lvl = 1 if depth <= 1 else 2
        hi_lvl = 5 if depth <= 1 else 6
        canvas.draw_bezier_stem((x0, y0), (ctrl_x, ctrl_y), (x2, y2), radius, r1, bark_lvl, hi_lvl)

        if depth >= 2:
            leaf_count = 3 + depth
            for i in range(1, leaf_count + 1):
                t = i / (leaf_count + 1)
                mt = 1.0 - t
                lx = mt * mt * x0 + 2.0 * mt * t * ctrl_x + t * t * x2
                ly = mt * mt * y0 + 2.0 * mt * t * ctrl_y + t * t * y2
                side = -1.0 if (i % 2 == 0) else 1.0
                la = end_a + side * rng.uniform(0.55, 1.18)
                llen = rng.uniform(26.0, 44.0) * (1.12 - depth * 0.08)
                lwid = llen * rng.uniform(0.28, 0.38)
                shade = rng.choice((5, 6, 7, 8, 9))
                leaves.append((lx, ly, la, llen, lwid, shade))

        if depth >= 4 or length < 52.0:
            for j in range(3):
                la = end_a + (j - 1) * rng.uniform(0.45, 0.72)
                leaves.append((x2, y2, la, rng.uniform(24.0, 38.0), rng.uniform(8.0, 12.0), rng.choice((5, 6, 7, 8))))
            if rng.random() < 0.78:
                blossoms.append((x2, y2, rng.uniform(13.0, 21.0)))
            return

        children = 2 if depth >= 2 else rng.choice((2, 3))
        spread = rng.uniform(0.42, 0.62)
        for idx in range(children):
            offset = (idx - (children - 1) / 2.0) * spread + rng.uniform(-0.14, 0.14)
            child_angle = end_a + offset
            child_angle = max(-math.pi + 0.32, min(-0.32, child_angle))
            child_len = length * rng.uniform(0.70, 0.84)
            grow(x2, y2, child_angle, child_len, r1, depth + 1)

    trunk_lean = rng.uniform(-0.22, 0.22)
    grow(origin[0], origin[1], -math.pi / 2.0 + trunk_lean, rng.uniform(210.0, 245.0), 19.0, 0)

    for side in (-1.0, 1.0):
        for k in range(3):
            sx = origin[0] + side * rng.uniform(55.0, 138.0)
            sy = origin[1] + rng.uniform(2.0, 10.0)
            ex = sx + side * rng.uniform(35.0, 95.0)
            ey = sy - rng.uniform(65.0, 135.0)
            cx = (sx + ex) * 0.5 + side * rng.uniform(8.0, 26.0)
            cy = (sy + ey) * 0.5 - rng.uniform(10.0, 28.0)
            canvas.draw_bezier_stem((sx, sy), (cx, cy), (ex, ey), 3.0, 1.4, 3, 6)
            if k == 1:
                blossoms.append((ex, ey, rng.uniform(9.0, 13.0)))
            else:
                leaves.append((ex, ey, math.atan2(ey - cy, ex - cx), 22.0, 7.0, rng.choice((6, 7, 8))))

    for lx, ly, la, llen, lwid, shade in leaves:
        canvas.draw_leaf(lx, ly, la, llen, lwid, shade)

    for bx, by, br in blossoms:
        canvas.draw_blossom(bx, by, br, rng)

    for _ in range(28):
        px = rng.uniform(340.0, PANEL_WIDTH - 340.0)
        py = rng.uniform(210.0, 880.0)
        if rng.random() < 0.35:
            canvas.fill_ellipse(px, py, 5.5, 2.8, 12)
            canvas.fill_disc(px, py, 1.2, 4)
        else:
            canvas.fill_disc(px, py, rng.uniform(1.0, 2.4), rng.choice((7, 9, 11)))


def _draw_specimen_plate(canvas: InkBuffer, caption: str, subtitle: str) -> None:
    canvas.fill_rect(150, 1216, PANEL_WIDTH - 300, 2, 7)
    canvas.draw_text_centered(1242, caption, 4, 1)
    canvas.draw_text_centered(1292, subtitle, 2, 6)


def render(ctx) -> RenderResult:
    raw_seed = str(ctx.config.get("seed", "")).strip()
    date_key = ctx.now.strftime("%Y-%m-%d")
    seed_label = raw_seed or date_key

    digest = hashlib.sha256(seed_label.encode("utf-8")).digest()
    rng = random.Random(int.from_bytes(digest[:8], "big"))

    genus = _GENERA[digest[8] % len(_GENERA)]
    species = _SPECIES[digest[9] % len(_SPECIES)]
    default_caption = f"{genus} {species}  -  NO. {date_key}"
    raw_caption = str(ctx.config.get("caption", "")).strip()
    caption = raw_caption or default_caption
    subtitle = f"SEED {seed_label}  |  PROCEDURAL PIXEL GARDEN"
    invert = bool(ctx.config.get("invert", False))

    canvas = InkBuffer(bg=15)
    _draw_frame_border(canvas)
    _draw_backdrop(canvas, rng)
    origin = _draw_ceramic_pot(canvas, PANEL_WIDTH // 2, 1094, rng)
    _draw_garden_specimen(canvas, origin, rng)
    _draw_specimen_plate(canvas, caption, subtitle)

    has_non_ascii = any(ord(ch) > 127 for text in (caption, subtitle) for ch in text)
    return RenderResult(
        packed=canvas.packed(invert=invert),
        width=PANEL_WIDTH,
        height=PANEL_HEIGHT,
        backend="bitmap",
        has_non_ascii=has_non_ascii,
    )
