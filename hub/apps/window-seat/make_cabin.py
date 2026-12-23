"""Developer tool: draw the cabin wall, the window's frame and the blank boarding pass. Needs NumPy; the app does not.

Usage: python make_cabin.py
"""

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

PANEL = (1872, 1404)
CENTRE = (400, 622)  # of the window
CARD = (860, 96, 1802, 1336)  # the boarding pass: left, top, right, bottom
TEAR = 716  # y of its dotted line


def oval(half_width, half_height):
    """Signed distance in pixels from the edge of a rounded window shape, below 0 inside."""
    x, y = np.meshgrid(np.arange(PANEL[0]) + 0.5 - CENTRE[0], np.arange(PANEL[1]) + 0.5 - CENTRE[1])
    x, y, power = np.abs(x) / half_width, np.abs(y) / half_height, 2.7
    f = (x**power + y**power) ** (1 / power)
    slope = np.hypot(x ** (power - 1) / half_width, y ** (power - 1) / half_height) / np.maximum(f, 1e-6) ** (power - 1)
    return (f - 1) / np.maximum(slope, 1e-6)


def boarding_pass(picture):
    """The outline of a card as tall as the window, torn along a dotted line. The app prints on it."""
    left, top, right, bottom = CARD
    big = Image.new("L", (PANEL[0] * 4, PANEL[1] * 4), 0)
    draw = ImageDraw.Draw(big)

    def box(*edges):
        return [edge * 4 for edge in edges]

    draw.rounded_rectangle(box(left, top, right, bottom), 44 * 4, fill=255)
    draw.rounded_rectangle(box(left + 5, top + 5, right - 5, bottom - 5), 39 * 4, fill=0)
    for x in (left, right):
        inward = (-90, 90) if x == left else (90, 270)
        draw.rectangle(box(x - 6, TEAR - 30, x + 6, TEAR + 30), fill=0)
        draw.arc(box(x - 32, TEAR - 32, x + 32, TEAR + 32), *inward, fill=255, width=20)
    for x in range(left + 54, right - 60, 34):
        draw.rounded_rectangle(box(x, TEAR - 2.5, x + 16, TEAR + 2.5), 10, fill=255)
    picture.paste(0, (0, 0), big.resize(PANEL, Image.LANCZOS))


def cabin(name):
    """The wall, the window's frame with a clear hole for the glass, and the boarding pass."""
    wall = 255.0  # the panel's cleanest level: no dithering, and the least ghost
    x, y = np.meshgrid(np.arange(PANEL[0]) - CENTRE[0], np.arange(PANEL[1]) - CENTRE[1])
    outer, inner, glass = oval(346, 526), oval(300, 468), oval(256, 424)

    def paint(image, color, distance):
        cover = np.clip(0.5 - distance, 0, 1)
        return image * (1 - cover) + color * cover

    image = wall - np.maximum(90 * np.exp(-np.maximum(outer, 0) / 20) - 4, 0)  # a soft shadow
    # The recess: dark at its outer edge, catching light towards the glass and at the lower right.
    towards = np.clip(-outer / 50, 0, 1)
    recess = 196 + 44 * towards**1.5 + 16 * np.clip((x / 346 + y / 494) / 1.4, -0.6, 1) * towards
    image = paint(image, recess, outer)
    image = paint(image, 85, np.abs(outer) - 1.5)
    panel = 216 + 30 * np.clip(x / 300 * 0.8 + y / 432 * 0.35, -0.5, 1)
    image = paint(image, panel, inner)
    image = paint(image, 119, np.abs(inner) - 1.5)
    image = paint(image, 60, np.abs(glass - 3) - 3)  # the seal
    # The blind, pushed up, with its handle.
    edge = y + 434
    blind = np.maximum(outer + 3, edge)
    shadow = np.clip(1 - np.maximum(edge, 0) / 26, 0, 1) * (inner < 0) * (glass > 0)
    image *= 1 - 0.30 * shadow
    image = paint(image, 238, blind)
    image = paint(image, 102, np.maximum(np.abs(edge + 1) - 1.5, outer + 3))
    picture = Image.fromarray(np.clip(np.round(image), 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(picture)
    left, top = CENTRE[0] - 105, CENTRE[1] - 488
    draw.rounded_rectangle((left, top, left + 210, top + 24), 9, fill=221, outline=119, width=2)
    boarding_pass(picture)
    # Inside the glass the frame only tints the view: a pale rim, brighter at the upper left.
    clear = np.clip(0.5 - glass, 0, 1)
    rim = np.clip(1 + glass / 12, 0, 1) ** 0.5 * (glass > -12) * np.clip(0.30 - x / 256 * 0.12 - y / 384 * 0.12, 0, 1)
    alpha = 1 - clear * (1 - rim)
    gray = np.where(glass < -0.5, 235, np.asarray(picture))
    out = np.dstack([gray, np.round(alpha * 255)]).astype(np.uint8)
    path = Path(__file__).with_name(name)
    Image.fromarray(out, "LA").save(path, optimize=True)
    print(name, path.stat().st_size)


if __name__ == "__main__":
    cabin("cabin.png")
