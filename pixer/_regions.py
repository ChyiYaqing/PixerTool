"""Find disconnected changes in packed panel coordinates, without a Pillow dependency."""

from __future__ import annotations

from typing import Iterable, Iterator

from pixer_upload import LANDSCAPE_SIZE, REGION_ALIGN, Region, panel_region

WIDTH, HEIGHT = LANDSCAPE_SIZE
STRIDE = WIDTH // 2
MAX_REGIONS = 16  # Each rectangle needs its own connection, refresh and acknowledgement.


def _runs(flags: Iterable[bool]) -> Iterator[tuple[int, int]]:
    """Half-open runs of adjacent changed rows or columns."""
    start = None
    end = 0
    for end, changed in enumerate(flags, 1):
        if changed and start is None:
            start = end - 1
        elif not changed and start is not None:
            yield start, end - 1
            start = None
    if start is not None:
        yield start, end


def _fit(box: Region) -> Region:
    # Widening by one column can save many rows of block padding. Prefer the
    # most compact padding among equal byte counts, e.g. 80x128 over 16x640.
    best = None
    for width in range(box.width, WIDTH + 1, REGION_ALIGN):
        if best is not None and width * box.height > best[0]:
            break
        padding = (width - box.width) // (2 * REGION_ALIGN) * REGION_ALIGN
        left = max(0, min(box.x - padding, WIDTH - width))
        try:
            area = panel_region(Region(left, box.y, width, box.height), WIDTH, HEIGHT)
        except ValueError:
            continue
        cost = (width * area.height, max(width - box.width, area.height - box.height), area)
        if best is None or cost < best:
            best = cost
    if best is None:
        raise ValueError("no aligned rectangle fits the panel")
    area = best[2]
    top = max(0, min(box.y - (area.height - box.height) // 2, HEIGHT - area.height))
    return area._replace(y=top)


def split_regions(previous: bytes, current: bytes, byte_limit: int) -> tuple[Region, ...]:
    """Split at unchanged rows, then unchanged 16-pixel columns within each band.

    Return an empty tuple to keep the original plan if splitting is uneconomical.
    """
    if len(previous) != STRIDE * HEIGHT or len(current) != STRIDE * HEIGHT:
        raise ValueError("expected two packed panel frames")
    rows = []
    for start in range(0, len(current), STRIDE):
        old, new = previous[start:start + STRIDE], current[start:start + STRIDE]
        rows.append(0 if old == new else int.from_bytes(old, "little") ^ int.from_bytes(new, "little"))
    areas = []
    bits = REGION_ALIGN * 4
    mask = (1 << bits) - 1
    for top, bottom in _runs(bool(row) for row in rows):
        columns = 0
        for row in rows[top:bottom]:
            columns |= row
        changed = (bool((columns >> i) & mask) for i in range(0, columns.bit_length(), bits))
        for left, right in _runs(changed):
            if len(areas) >= MAX_REGIONS:
                return ()
            # Neighbouring fields can share a band but have different heights.
            span = ((1 << ((right - left) * bits)) - 1) << (left * bits)
            first = next(y for y in range(top, bottom) if rows[y] & span)
            last = next(y for y in range(bottom - 1, first - 1, -1) if rows[y] & span)
            try:
                area = _fit(Region(left * REGION_ALIGN, first, (right - left) * REGION_ALIGN, last - first + 1))
            except ValueError:
                return ()
            byte_limit -= area.width * area.height // 2
            if byte_limit < 0:
                return ()
            areas.append(area)
    return tuple(areas)
