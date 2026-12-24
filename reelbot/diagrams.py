"""Animated diagrams that show what a scene is explaining: flows, comparisons, tables, code and more."""
from __future__ import annotations

import math
import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import cairocffi as cairo
from PIL import Image, ImageDraw, ImageFont

from . import art
from .models import ICONS, Visual, VisualItem
from .pixels import to_cairo, wrap

FONTS = Path(__file__).parent.parent / "fonts"
TEXT, MONO, ICON = (str(FONTS / f) for f in ("Mukta_800ExtraBold.ttf", "JetBrainsMono_700Bold.ttf", "Icons.ttf"))
LEFT, RIGHT = 80, 1000
MIDDLE, WIDTH = (LEFT + RIGHT) / 2, RIGHT - LEFT
WHITE: art.Color = (1, 1, 1)
CODE_PARTS = re.compile(r"""(?P<note>(?://|\#|--).*$)|(?P<string>"[^"]*"|'[^']*'|`[^`]*`)|(?P<number>\b\d+\b)|(?P<word>\b(?:"""
                        r"""const|let|var|function|return|if|else|for|while|import|from|def|class|async|await|new|SELECT|FROM|WHERE|"""
                        r"""INSERT|INTO|VALUES|CREATE|INDEX|TABLE|ON|JOIN|UPDATE|SET|DELETE|COPY|RUN|CMD|EXPOSE|WORKDIR)\b)""")


def _rgb255(color: art.Color) -> tuple[int, int, int]:
    return tuple(round(c * 255) for c in color)


@lru_cache(maxsize=256)
def _label(text: str, size: int, color: art.Color, width: int, align: str = "center", lines: int = 2) -> cairo.ImageSurface:
    """Text that shrinks until it fits the width and the number of lines."""
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    words = tuple(text.split())
    while True:
        font = ImageFont.truetype(TEXT, size)
        rows = wrap(probe, words, font, width)
        if size <= 24 or (len(rows) <= lines and max(probe.textlength(w, font) for w in words) <= width):
            break
        size -= 2
    step = round(size * 1.12)
    canvas = Image.new("RGBA", (width + 8, step * len(rows) + round(size * .5)))
    draw = ImageDraw.Draw(canvas)
    for i, row in enumerate(rows):
        line = " ".join(words[j] for j in row)
        x = 4 if align == "left" else (width + 8 - probe.textlength(line, font)) / 2
        draw.text((x, i * step), line, font=font, fill=(*_rgb255(color), 255))
    return to_cairo(canvas.crop((0, 0, canvas.width, canvas.height)))


@lru_cache(maxsize=128)
def _icon(name: str, size: int, color: art.Color) -> cairo.ImageSurface:
    font = ImageFont.truetype(ICON, size)
    canvas = Image.new("RGBA", (size + 8, size + 8))
    ImageDraw.Draw(canvas).text((size / 2 + 4, size / 2 + 4), chr(ICONS[name]), font=font, anchor="mm", fill=(*_rgb255(color), 255))
    return to_cairo(canvas)


@lru_cache(maxsize=8)
def _code_rows(code: str, colors: tuple[art.Color, ...], width: int) -> tuple[int, tuple[cairo.ImageSurface, ...]]:
    lines = code.expandtabs(2).strip("\n").splitlines()
    size = min(46, int(width / (max(map(len, lines)) * .602)))
    font, rows = ImageFont.truetype(MONO, size), []
    plain, note, string, word = colors
    for line in lines:
        canvas = Image.new("RGBA", (width + 8, round(size * 1.5)))
        draw, at = ImageDraw.Draw(canvas), 0
        spans = []
        for match in CODE_PARTS.finditer(line):
            spans += [(line[at:match.start()], plain),
                      (match.group(), {"note": note, "string": string, "number": string, "word": word}[match.lastgroup])]
            at = match.end()
        x = 4.0
        for text, color in [*spans, (line[at:], plain)]:
            draw.text((x, round(size * .1)), text, font=font, fill=(*_rgb255(color), 255))
            x += font.getlength(text)
        rows.append(to_cairo(canvas))
    return size, tuple(rows)


def _paint(ctx: cairo.Context, image: cairo.ImageSurface, x: float, y: float, alpha: float = 1) -> None:
    """Paints an image centred on a point."""
    ctx.set_source_surface(image, round(x - image.get_width() / 2), round(y - image.get_height() / 2))
    ctx.paint_with_alpha(alpha)


def _ease(x: float) -> float:
    x = min(max(x, 0), 1)
    return 1 - (1 - x) ** 3


class Diagram:
    def __init__(self, visual: Visual, palette: art.Palette, seconds: float, top: float, bottom: float) -> None:
        self.v, self.p, self.seconds = visual, palette, seconds
        self.top, self.bottom = top, bottom
        if visual.heading and visual.kind != "term":
            self.top += 130
        self.draw: Callable[[cairo.Context, float], None] = getattr(self, f"_{visual.kind}")

    def frame(self, ctx: cairo.Context, t: float) -> None:
        if self.v.heading and self.v.kind != "term":
            _paint(ctx, _label(self.v.heading, 66, self.p.accent, WIDTH, lines=1), MIDDLE, self.top - 80, _ease(t / .3))
        self.draw(ctx, t)

    # ---- shared pieces

    def _shown(self, t: float, i: int, count: int) -> float:
        """How far item i has appeared. Everything is on screen by the middle of the scene."""
        return _ease((t - .1 - i * min(.55, self.seconds * .5 / count)) / .35)

    def _card(self, ctx: cairo.Context, x: float, y: float, w: float, h: float, shown: float, hot: bool = False) -> None:
        art.rounded(ctx, x, y, w, h, 26)
        ctx.set_source_rgba(*(self.p.accent if hot else self.p.ink), shown * (1 if hot else .96))
        ctx.fill_preserve()
        ctx.set_source_rgba(*self.p.accent, shown * .9)
        ctx.set_line_width(4)
        ctx.stroke()

    def _colors(self, hot: bool) -> tuple[art.Color, art.Color]:
        """Text and icon colours for a card."""
        return (self.p.ink, self.p.ink) if hot else (WHITE, self.p.accent)

    def _hot(self, i: int, t: float) -> bool:
        return self.v.highlight == i + 1 and t > self.seconds * .45

    def _arrow(self, ctx: cairo.Context, a: art.Point, b: art.Point, shown: float, t: float, head: bool = True) -> None:
        if shown <= 0:
            return
        length = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        ctx.set_source_rgba(*self.p.accent, shown)
        art.stroke(ctx, [a, (b[0] - ux * 14, b[1] - uy * 14) if head else b], 7)
        if head:
            art.polygon(ctx, [b, (b[0] - ux * 30 - uy * 18, b[1] - uy * 30 + ux * 18), (b[0] - ux * 30 + uy * 18, b[1] - uy * 30 - ux * 18)])
        if shown >= 1:
            along = (t * 1.1) % 1
            ctx.set_source_rgb(*self.p.light)
            art.disc(ctx, a[0] + (b[0] - a[0]) * along, a[1] + (b[1] - a[1]) * along, 12)

    def _row(self, ctx: cairo.Context, item: VisualItem, y: float, h: float, shown: float, hot: bool, badge: str = "") -> None:
        """A full-width card with an icon or number on the left and a label."""
        if shown <= 0:
            return
        x = LEFT - 50 * (1 - shown)
        text, icon = self._colors(hot)
        self._card(ctx, x, y, WIDTH, h, shown, hot)
        size = round(min(h * .62, 104))
        if badge:
            ctx.set_source_rgba(*icon, shown)
            art.disc(ctx, x + 88, y + h / 2, size * .5)
            _paint(ctx, _label(badge, round(size * .62), self.p.accent if hot else self.p.ink, 100), x + 88, y + h / 2 + size * .06, shown)
        else:
            _paint(ctx, _icon(item.icon, size, icon), x + 88, y + h / 2, shown)
        label = _label(item.label, 58, text, WIDTH - 210, "left")
        ctx.set_source_surface(label, round(x + 168), round(y + h / 2 - label.get_height() / 2 + 6))
        ctx.paint_with_alpha(shown)

    def _tile(self, ctx: cairo.Context, item: VisualItem, x: float, y: float, w: float, h: float, shown: float, hot: bool) -> None:
        """A card centred on a point, with the icon above the label."""
        if shown <= 0:
            return
        text, icon = self._colors(hot)
        self._card(ctx, x - w / 2, y - h / 2, w, h, shown, hot)
        _paint(ctx, _icon(item.icon, round(h * .46), icon), x, y - h * .19, shown)
        _paint(ctx, _label(item.label, 44, text, round(w - 24)), x, y + h * .27, shown)

    def _rows(self, gap: float, tallest: float) -> list[tuple[float, float]]:
        """Top and height of each item when stacked and centred in the space."""
        n = len(self.v.items)
        h = min(tallest, (self.bottom - self.top - gap * (n - 1)) / n)
        start = (self.top + self.bottom - n * h - (n - 1) * gap) / 2
        return [(start + i * (h + gap), h) for i in range(n)]

    # ---- one method per kind

    def _flow(self, ctx: cairo.Context, t: float) -> None:
        rows, n = self._rows(92, 178), len(self.v.items)
        for i, (item, (y, h)) in enumerate(zip(self.v.items, rows)):
            shown = self._shown(t, i, n)
            if i:
                self._arrow(ctx, (MIDDLE, y - 86), (MIDDLE, y - 6), shown, t + i * .3)
            self._row(ctx, item, y, h, shown, self._hot(i, t))

    def _steps(self, ctx: cairo.Context, t: float) -> None:
        n = len(self.v.items)
        for i, (item, (y, h)) in enumerate(zip(self.v.items, self._rows(26, 168))):
            self._row(ctx, item, y, h, self._shown(t, i, n), self._hot(i, t), str(i + 1))

    def _layers(self, ctx: cairo.Context, t: float) -> None:
        n = len(self.v.items)
        for i, (item, (y, h)) in enumerate(zip(self.v.items, self._rows(10, 170))):
            shown = self._shown(t, n - 1 - i, n)  # built from the bottom up
            self._row(ctx, item, y - 70 * (1 - shown), h, shown, self._hot(i, t))

    def _fanout(self, ctx: cairo.Context, t: float) -> None:
        source, hub, *targets = self.v.items
        n, space = len(self.v.items), self.bottom - self.top
        h = min(230, space * .28)
        ys = (self.top + h / 2, (self.top + self.bottom) / 2, self.bottom - h / 2)
        gap = 22
        w = (WIDTH - gap * (len(targets) - 1)) / len(targets)
        w = min(w, 380)
        first = MIDDLE - (w * len(targets) + gap * (len(targets) - 1)) / 2 + w / 2
        self._arrow(ctx, (MIDDLE, ys[0] + h / 2), (MIDDLE, ys[1] - h / 2 - 4), self._shown(t, 1, n), t)
        busy = int(t * 1.1) % len(targets)
        for i, target in enumerate(targets):
            x, shown = first + i * (w + gap), self._shown(t, i + 2, n)
            self._arrow(ctx, (MIDDLE, ys[1] + h / 2), (x, ys[2] - h / 2 - 4), shown, t if i == busy else 0)
            self._tile(ctx, target, x, ys[2], w, h, shown, self._hot(i + 2, t))
        self._tile(ctx, source, MIDDLE, ys[0], 420, h, self._shown(t, 0, n), self._hot(0, t))
        self._tile(ctx, hub, MIDDLE, ys[1], 480, h, self._shown(t, 1, n), self._hot(1, t))

    def _cycle(self, ctx: cairo.Context, t: float) -> None:
        n, y0 = len(self.v.items), (self.top + self.bottom) / 2
        w, h = 290, min(210, (self.bottom - self.top) * .27)
        rx, ry = WIDTH / 2 - w / 2, (self.bottom - self.top) / 2 - h / 2

        def at(a: float) -> art.Point:
            return MIDDLE + rx * math.sin(a), y0 - ry * math.cos(a)

        ctx.set_source_rgba(*self.p.accent, .75 * self._shown(t, n - 1, n))
        art.stroke(ctx, [at(k / 90 * math.tau) for k in range(91)], 7)
        ctx.set_source_rgb(*self.p.light)
        for k in range(n):
            art.disc(ctx, *at(t * .9 + k * math.tau / n), 13)
        for i, item in enumerate(self.v.items):
            self._tile(ctx, item, *at(i / n * math.tau), w, h, self._shown(t, i, n), self._hot(i, t))

    def _compare(self, ctx: cairo.Context, t: float) -> None:
        w, rows = (WIDTH - 28) / 2, max(len(c.points) for c in self.v.columns)
        h = min(172, (self.bottom - self.top - 130) / rows - 18)
        start = (self.top + self.bottom - 130 - rows * (h + 18)) / 2
        for side, column in enumerate(self.v.columns):
            x, hot = LEFT + side * (w + 28), side == 1
            shown = self._shown(t, side, 2 + rows)
            text, _ = self._colors(hot)
            self._card(ctx, x, start, w, 112, shown, hot)
            _paint(ctx, _label(column.title, 54, text, round(w - 30), lines=1), x + w / 2, start + 62, shown)
            for i, point in enumerate(column.points):
                shown = self._shown(t, i + 1 + side, 2 + rows)
                y = start + 130 + i * (h + 18)
                self._card(ctx, x, y, w, h, shown)
                _paint(ctx, _label(point, 46, WHITE, round(w - 44), lines=3), x + w / 2, y + h / 2 + 5, shown)

    def _table(self, ctx: cairo.Context, t: float) -> None:
        columns, rows = self.v.columns, len(self.v.columns[0].points)
        w, h = WIDTH / len(columns), min(136, (self.bottom - self.top) / (rows + 1))
        start = (self.top + self.bottom - h * (rows + 1)) / 2
        for row in range(rows + 1):
            shown, hot = self._shown(t, row, rows + 1), row > 0 and self._hot(row - 1, t)
            y = start + row * h
            fill = self.p.accent if hot else self.p.mid if row == 0 else self.p.ink
            ctx.set_source_rgba(*fill, shown * (1 if hot or row == 0 else .88))
            ctx.rectangle(LEFT, y, WIDTH, h - 4)
            ctx.fill()
            for i, column in enumerate(columns):
                text = column.title if row == 0 else column.points[row - 1]
                color = self.p.accent if row == 0 else self._colors(hot)[0]
                _paint(ctx, _label(text, 46, color, round(w - 26)), LEFT + (i + .5) * w, y + h / 2 + 4, shown)
        art.rounded(ctx, LEFT - 4, start - 4, WIDTH + 8, h * (rows + 1) + 4, 14)
        ctx.set_source_rgba(*self.p.accent, .9 * self._shown(t, 0, 1))
        ctx.set_line_width(5)
        ctx.stroke()

    def _code(self, ctx: cairo.Context, t: float) -> None:
        size, rows = _code_rows(self.v.code, (WHITE, (.62, .66, .74), self.p.light, self.p.accent), WIDTH - 90)
        step = size * 1.62
        h = 120 + step * len(rows)
        y, shown = (self.top + self.bottom - h) / 2, self._shown(t, 0, 1)
        self._card(ctx, LEFT, y, WIDTH, h, shown)
        for k in range(3):
            ctx.set_source_rgba(*self.p.accent, shown * (.9 - k * .25))
            art.disc(ctx, LEFT + 44 + k * 38, y + 42, 12)
        for i, row in enumerate(rows):
            top = y + 84 + i * step
            if self._hot(i, t):
                ctx.set_source_rgba(*self.p.accent, .3)
                ctx.rectangle(LEFT + 8, top - size * .06, WIDTH - 16, step)
                ctx.fill()
                ctx.set_source_rgb(*self.p.accent)
                ctx.rectangle(LEFT + 8, top - size * .06, 10, step)
                ctx.fill()
            typed = self._shown(t, i, len(rows))
            ctx.save()
            ctx.rectangle(LEFT, top - 10, 40 + (WIDTH - 40) * typed, step + 20)  # the line types itself in
            ctx.clip()
            ctx.set_source_surface(row, LEFT + 44, round(top))
            ctx.paint_with_alpha(min(1, typed * 3))
            ctx.restore()

    def _term(self, ctx: cairo.Context, t: float) -> None:
        item, y = self.v.items[0], (self.top + self.bottom) / 2
        shown = self._shown(t, 0, 2)
        h = min(640, self.bottom - self.top)
        self._card(ctx, LEFT, y - h / 2, WIDTH, h, shown)
        _paint(ctx, _icon(item.icon, round(h * .32), self.p.accent), MIDDLE, y - h * .26, shown)
        _paint(ctx, _label(self.v.heading, 104, self.p.accent, WIDTH - 90), MIDDLE, y + h * .08, shown)
        _paint(ctx, _label(item.label, 58, WHITE, WIDTH - 110), MIDDLE, y + h * .33, self._shown(t, 1, 2))
