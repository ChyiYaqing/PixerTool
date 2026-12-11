"""Daily Haiku Poster screen for Pixer e-paper frames."""

from __future__ import annotations

from dataclasses import dataclass

from pixer.render import RenderResult, RenderTheme, TextSpec, render_text


@dataclass(frozen=True)
class Haiku:
    season: str
    lines: tuple[str, str, str]
    poet: str


HAIKUS: tuple[Haiku, ...] = (
    Haiku(
        season="Spring",
        lines=(
            "An old silent pond,",
            "A frog jumps into the pond--",
            "Splash! Silence again.",
        ),
        poet="Matsuo Basho",
    ),
    Haiku(
        season="Spring",
        lines=(
            "The spring sea swells,",
            "Gently rising and falling,",
            "All the long day.",
        ),
        poet="Yosa Buson",
    ),
    Haiku(
        season="Spring",
        lines=(
            "O snail, climb Mount Fuji,",
            "Climb up slowly, very slowly,",
            "All the way to the top.",
        ),
        poet="Kobayashi Issa",
    ),
    Haiku(
        season="Spring",
        lines=(
            "Toward those short trees",
            "We saw a hawk descending",
            "On a day in spring.",
        ),
        poet="Masaoka Shiki",
    ),
    Haiku(
        season="Spring",
        lines=(
            "The light of one candle",
            "Passed to another candle--",
            "Spring twilight.",
        ),
        poet="Yosa Buson",
    ),
    Haiku(
        season="Summer",
        lines=(
            "Such deep stillness here:",
            "Piercing right into the rocks,",
            "The cicada's cry.",
        ),
        poet="Matsuo Basho",
    ),
    Haiku(
        season="Summer",
        lines=(
            "On the temple bell,",
            "Resting quietly asleep,",
            "A small butterfly.",
        ),
        poet="Yosa Buson",
    ),
    Haiku(
        season="Summer",
        lines=(
            "Don't weep, little insects--",
            "Lovers, even the bright stars,",
            "Must part from each other.",
        ),
        poet="Kobayashi Issa",
    ),
    Haiku(
        season="Summer",
        lines=(
            "A summer river",
            "Being crossed, how pleasing",
            "With sandals in hand.",
        ),
        poet="Yosa Buson",
    ),
    Haiku(
        season="Autumn",
        lines=(
            "On a bare brown branch",
            "A crow has come to rest--",
            "Autumn evening.",
        ),
        poet="Matsuo Basho",
    ),
    Haiku(
        season="Autumn",
        lines=(
            "Blowing from the west,",
            "Fallen leaves gather softly",
            "In the eastern yard.",
        ),
        poet="Yosa Buson",
    ),
    Haiku(
        season="Autumn",
        lines=(
            "This world of dew",
            "Is only a world of dew,",
            "And yet, and yet...",
        ),
        poet="Kobayashi Issa",
    ),
    Haiku(
        season="Autumn",
        lines=(
            "I bite a persimmon,",
            "And the temple bell rings out--",
            "Horyuji temple.",
        ),
        poet="Masaoka Shiki",
    ),
    Haiku(
        season="Winter",
        lines=(
            "First cold winter rain;",
            "Even the small monkey wants",
            "A little straw coat.",
        ),
        poet="Matsuo Basho",
    ),
    Haiku(
        season="Winter",
        lines=(
            "Melting mountain snow:",
            "And the quiet village fills",
            "With laughing children.",
        ),
        poet="Kobayashi Issa",
    ),
    Haiku(
        season="Winter",
        lines=(
            "A mountain village",
            "Under the piled-up snow:",
            "The sound of water.",
        ),
        poet="Masaoka Shiki",
    ),
)


def render(ctx) -> RenderResult:
    raw_align = str(ctx.config.get("align", "center")).strip().lower()
    align = raw_align if raw_align in ("center", "left") else "center"
    invert = bool(ctx.config.get("invert", False))

    index = ctx.now.date().toordinal() % len(HAIKUS)
    haiku = HAIKUS[index]
    body = "\n".join(haiku.lines) + f"\n\n-- {haiku.poet}"
    date_label = ctx.now.strftime("%B %d, %Y")
    footer = f"{date_label}  |  {haiku.season}  |  Haiku {index + 1:02d}/{len(HAIKUS)}"

    spec = TextSpec(
        body=body,
        footer=footer,
        align=align,
        font_size=72,
        theme=RenderTheme(invert=invert, margin=120),
    )
    return render_text(spec)
