"""Tiny 16-level rasterizer for the calendar's fixed set of type outlines."""

from math import ceil, floor, hypot


AA = 4  # Subpixel samples per axis; resolved directly to 4-bit ink.


def _edges(contours, scale):
    """Flatten Béziers at the output size, preserving contour direction."""
    for contour in contours:
        first = prev = (contour[0][0] * scale, -contour[0][1] * scale)
        for segment in contour[1:]:
            points = [(segment[i] * scale, -segment[i + 1] * scale)
                      for i in range(0, len(segment), 2)]
            end = points[-1]
            if len(segment) == 2:
                yield (*prev, *end)
            else:
                # The sum of the control-polygon lengths bounds curve length.
                chain = [prev, *points]
                count = max(2, ceil(sum(hypot(c - a, d - b)
                                        for (a, b), (c, d) in zip(chain, chain[1:])) / 2))
                x0, y0 = prev
                last = prev
                for j in range(1, count):
                    t = j / count
                    s = 1 - t
                    if len(segment) == 4:
                        x1, y1 = points[0]
                        x2, y2 = end
                        p = (s*s*x0 + 2*s*t*x1 + t*t*x2,
                             s*s*y0 + 2*s*t*y1 + t*t*y2)
                    else:
                        (x1, y1), (x2, y2), (x3, y3) = points
                        p = (s**3*x0 + 3*s*s*t*x1 + 3*s*t*t*x2 + t**3*x3,
                             s**3*y0 + 3*s*s*t*y1 + 3*s*t*t*y2 + t**3*y3)
                    yield (*last, *p)
                    last = p
                yield (*last, *end)
            prev = end
        if prev != first:
            yield (*prev, *first)


def _mask(contours, scale):
    edges = list(_edges(contours, scale))
    x0, y0 = floor(min(e[0] for e in edges)), floor(min(e[1] for e in edges))
    x1, y1 = ceil(max(e[0] for e in edges)), ceil(max(e[1] for e in edges))
    # Each non-horizontal edge contributes a signed crossing to the rows it
    # spans. Non-zero winding keeps enclosed counters and overlapping strokes.
    crossings = [[] for _ in range((y1 - y0) * AA)]
    for ax, ay, bx, by in edges:
        if ay == by:
            continue
        delta = 1 if by > ay else -1
        low, high = min(ay, by), max(ay, by)
        for j in range(ceil(low * AA - 0.5), ceil(high * AA - 0.5)):
            x = ax + ((j + 0.5) / AA - ay) * (bx - ax) / (by - ay)
            crossings[j - y0 * AA].append((x, delta))

    rows = [bytearray(x1 - x0) for _ in range(y1 - y0)]
    for j, scanline in enumerate(crossings):
        winding = 0
        row = rows[j // AA]
        for x, delta in sorted(scanline):
            if winding == 0:
                start = ceil(x * AA - 0.5)
            winding += delta
            if winding == 0:
                stop = ceil(x * AA - 0.5)
                for i in range(start, stop):
                    row[i // AA - x0] += 1
    return x0, y0, rows


class Type:
    def __init__(self, faces):
        self.faces = faces
        self.cache = {}

    def glyph(self, face, char, em):
        key = (face, char, em)
        if key not in self.cache:
            units, glyphs = self.faces[face]
            width, contours = glyphs[char]
            scale = em / units
            self.cache[key] = width * scale, _mask(contours, scale) if contours else None
        return self.cache[key]

    def text(self, page, x, baseline, label, face, em, shade, *, center=False, tracking=0):
        """Set a run on one baseline and return the rightmost painted x."""
        pen = 0
        layout = []
        for char in label:
            width, mask = self.glyph(face, char, em)
            if mask is not None:
                left, top, rows = mask
                layout.append((round(pen) + left, top, rows))
            pen += width + tracking
        left = min(dx for dx, _, _ in layout)
        right = max(dx + len(rows[0]) for dx, _, rows in layout)
        origin = round(x - (left + right) / 2) if center else x - left
        for dx, dy, rows in layout:
            page.mask(origin + dx, baseline + dy, rows, shade)
        return origin + right
