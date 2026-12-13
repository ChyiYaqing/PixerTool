"""A small graphite-style landscape drawn at the display's native pitch."""

import math
import random


# (profile anchors, shadow weight, line pitch). Shapes go from the far ridgeline
# to the nearest slope. Coordinates are local to the 906 x 262 vignette.
PLANES = (
    (((3, 228), (38, 209), (79, 208), (132, 169), (167, 174), (225, 105), (254, 107),
      (303, 142), (349, 128), (388, 143), (419, 127), (465, 163), (505, 172),
      (563, 199), (616, 223), (645, 230)), 3, 10),
    (((139, 238), (183, 214), (216, 213), (267, 187), (308, 179), (360, 129), (391, 143),
      (443, 106), (475, 100), (529, 55), (557, 37), (592, 60), (610, 62),
      (638, 108), (666, 115), (692, 145), (751, 183), (801, 225)), 6, 9),
    (((383, 243), (423, 234), (466, 212), (501, 219), (543, 192), (574, 192), (597, 175),
      (650, 168), (686, 133), (719, 128), (757, 94), (773, 90), (792, 114),
      (805, 112), (830, 149), (861, 172), (883, 211), (901, 238)), 8, 8),
)


def _ridge(anchors, rng):
    start, stop = anchors[0][0], anchors[-1][0]
    # Seeded subridges keep the same large silhouette and vary the engravings
    # from month to month. Detail spans roughly 2–40 native pixels.
    noises = [(step, [rng.uniform(-amount, amount) for _ in range(stop // step + 2)])
              for step, amount in ((41, 11), (17, 5), (7, 2.8), (3, 1.4))]
    index = 0
    ys = []
    for x in range(start, stop + 1):
        if x > anchors[index + 1][0]:
            index += 1
        a, y = anchors[index]
        b, z = anchors[index + 1]
        noise = 0
        for step, samples in noises:
            j, remainder = divmod(x, step)
            noise += samples[j] + (samples[j + 1] - samples[j]) * remainder / step
        fade = min(1, (x - start) / 54, (stop - x) / 54)
        ys.append(round(y + (z - y) * (x - a) / (b - a) + noise * fade))
    return ys


def _sun(page, x, y):
    radius = 53
    for dy in range(-radius, radius + 1):
        half = math.isqrt(radius * radius - dy * dy)
        for dx in range(-half, half + 1):
            dist = dx * dx + dy * dy
            # Engraved outline and staggered diagonal strokes, not a flat disc.
            if dist >= (radius - 2) ** 2:
                shade = 8
            elif (2 * dx + dy) % 18 in (0, 1, 2):
                shade = 12
            else:
                shade = 14
            page.pixel(x + dx, y + dy, shade)


def draw_engraving(page, ox, oy, month):
    rng = random.Random(month)
    orbit = 2 * math.pi * month / 12
    _sun(page, ox + 681 + round(30 * math.sin(orbit)), oy + 79 - round(9 * math.sin(orbit)))
    # A handful of horizontal reflections, uniquely spaced, below the ridges.
    for x, y, width, shade in (
        (116, 239, 93, 13), (227, 233, 95, 12), (175, 245, 71, 12),
        (281, 241, 136, 11), (264, 249, 93, 13), (437, 245, 132, 12),
        (332, 256, 132, 13), (488, 253, 202, 12), (694, 248, 139, 11),
        (559, 259, 64, 13), (729, 256, 123, 13), (851, 250, 38, 13),
    ):
        page.rect(ox + x, oy + y, width, 2, shade)

    for index, (anchors, weight, pitch) in enumerate(PLANES):
        start = anchors[0][0]
        ridge = _ridge(anchors, rng)
        peak = len(ridge) - 1
        for i, top in enumerate(ridge):
            x = i + start
            edge = min(1, i / 55, (peak - i) / 48)
            if edge == 0:
                continue
            # Left-facing crests carry white paper; the down-slopes darken.
            slope = (ridge[min(i + 13, peak)] - ridge[max(i - 13, 0)]) / 26
            bottom = 241 + round(4 * math.sin(x * 0.034 + index) + 2 * math.sin(x * 0.08))
            height = max(1, bottom - top)
            facet = max(0.1, min(0.9, 0.42 + 0.47 * slope + 0.13 * math.sin(x * 0.052)))
            for depth in range(height):
                y = top + depth
                strength = edge * min(1, (height - depth) / (26 + 9 * index))
                # Both directions of the burin follow the face rather than
                # forming a uniform screen tone over every peak.
                a = (x + 0.58 * y + depth * (facet - 0.4) + 2 * math.sin(y * 0.07)) % pitch
                b = (x - 1.73 * y + 4 * math.sin(x * 0.034)) % 15
                mark = (1.1 + 2.1 * facet) if a < 1.9 else 0
                if b < 2 and facet > 0.50 and index > 0:
                    mark += 1.4
                if depth < 2:
                    mark += 2.2
                if depth == 0:
                    strength *= 0.70
                shade = 15 - round(strength * (weight * (0.25 + 0.71 * facet) + mark))
                # Keep shadow on the upper slope opaque; blend the foot into
                # the paper and surrounding distant hills.
                if depth < height - 20:
                    page.pixel(ox + x, oy + y, shade)
                elif shade < 15:
                    page.darken(ox + x, oy + y, shade)
