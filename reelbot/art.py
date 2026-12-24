"""Original vector artwork: animated skies, silhouettes and props drawn with cairo. No stock or third-party images."""
from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence

import cairocffi as cairo
import numpy as np

W, H = 1080, 1920
PAD = 120                      # overscan so the camera can move
LW, LH = W + 2 * PAD, H + 2 * PAD
GROUND = 1270                  # where feet and hulls rest, in frame coordinates
Color = tuple[float, float, float]
Point = tuple[float, float]


def rgb(value: str) -> Color:
    return tuple(int(value[i:i + 2], 16) / 255 for i in (0, 2, 4))


# top, middle and bottom of sky, light source, far layer, mid layer, silhouette ink, accent
PALETTES = {
    "ember": ("1c0b1f", "8c1f28", "ff8a3c", "ffd9a0", "6b1c2c", "3a0f20", "12060f", "ffb347"),
    "night": ("050a1f", "14285c", "4a6fb5", "f3f0dc", "152450", "0c1636", "040817", "9fd0ff"),
    "dawn": ("3a2a6b", "d8667a", "ffc98a", "fff1d0", "7d4a7d", "452a58", "1a0f2b", "ffdf8e"),
    "mystic": ("0b0a2a", "3c1f78", "1fa8a0", "d6fff4", "2a2469", "181343", "08061c", "6ff5d8"),
    "storm": ("0c1318", "2c4250", "8aa5a8", "e6f3f2", "2a3c47", "17242d", "070c10", "c5f0ff"),
    "gold": ("2a1205", "a8590f", "ffd166", "fff6d6", "7a3d0c", "472106", "180a02", "ffe08a"),
}


class Palette:
    def __init__(self, mood: str) -> None:
        (self.top, self.middle, self.bottom, self.light, self.far, self.mid, self.ink, self.accent) = map(
            rgb, PALETTES[mood])


# ---------- drawing helpers ----------

def polygon(ctx: cairo.Context, points: Sequence[Point]) -> None:
    ctx.move_to(*points[0])
    for p in points[1:]:
        ctx.line_to(*p)
    ctx.close_path()
    ctx.fill()


def disc(ctx: cairo.Context, x: float, y: float, r: float) -> None:
    ctx.arc(x, y, max(r, 0.1), 0, math.tau)
    ctx.fill()


def limb(ctx: cairo.Context, points: Sequence[Point], w0: float, w1: float) -> None:
    """A tapered, round-jointed limb through the given joints."""
    steps = len(points) - 1
    for i, ((x0, y0), (x1, y1)) in enumerate(zip(points, points[1:])):
        a, b = (w0 + (w1 - w0) * i / steps) / 2, (w0 + (w1 - w0) * (i + 1) / steps) / 2
        length = math.hypot(x1 - x0, y1 - y0) or 1
        nx, ny = -(y1 - y0) / length, (x1 - x0) / length
        polygon(ctx, [(x0 + nx * a, y0 + ny * a), (x1 + nx * b, y1 + ny * b),
                      (x1 - nx * b, y1 - ny * b), (x0 - nx * a, y0 - ny * a)])
        disc(ctx, x0, y0, a)
        disc(ctx, x1, y1, b)


def stroke(ctx: cairo.Context, points: Sequence[Point], width: float) -> None:
    ctx.set_line_width(width)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.move_to(*points[0])
    for p in points[1:]:
        ctx.line_to(*p)
    ctx.stroke()


def glow(ctx: cairo.Context, x: float, y: float, r: float, color: Color, alpha: float) -> None:
    g = cairo.RadialGradient(x, y, 0, x, y, r)
    for stop, k in ((0, 1), (.25, .5), (.55, .16), (1, 0)):
        g.add_color_stop_rgba(stop, *color, alpha * k)
    ctx.set_source(g)
    ctx.arc(x, y, r, 0, math.tau)
    ctx.fill()


def rounded(ctx: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    ctx.new_sub_path()
    for cx, cy, a in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        ctx.arc(cx, cy, r, math.radians(a), math.radians(a + 90))
    ctx.close_path()


def surface() -> tuple[cairo.ImageSurface, cairo.Context]:
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, LW, LH)
    c = cairo.Context(s)
    c.translate(PAD, PAD)
    return s, c


# ---------- still layers ----------

def sky(p: Palette, backdrop: str, rng: random.Random, sun: Point) -> cairo.ImageSurface:
    s, c = surface()
    g = cairo.LinearGradient(0, -PAD, 0, GROUND + 60)
    for stop, color in ((0, p.top), (.55, p.middle), (1, p.bottom)):
        g.add_color_stop_rgb(stop, *color)
    c.set_source(g)
    c.paint()
    for _ in range(260 if backdrop == "space" else 90):
        c.set_source_rgba(1, 1, 1, rng.uniform(.15, .8))
        disc(c, rng.uniform(-PAD, W + PAD), rng.uniform(-PAD, 1200 if backdrop == "space" else 700), rng.uniform(.8, 2.8))
    if backdrop != "library":
        glow(c, *sun, 720, p.light, .75)
        c.set_source_rgb(*p.light)
        disc(c, *sun, 150)
    for _ in range(7):
        y, x, length = rng.uniform(330, 1000), rng.uniform(-300, W), rng.uniform(400, 900)
        c.set_source_rgba(*p.light, rng.uniform(.05, .13))
        for k in range(4):
            rounded(c, x + k * rng.uniform(20, 90), y + k * 15, length - k * 90, 18, 9)
            c.fill()
    s.flush()
    pixels = np.frombuffer(s.get_data(), np.uint8).reshape(LH, s.get_stride(), order="C")
    grain = np.random.default_rng(rng.randrange(1 << 30)).integers(-3, 4, (LH, LW, 1), np.int16)  # hides banding
    colors = pixels[:, :LW * 4].reshape(LH, LW, 4)
    colors[..., :3] = np.clip(colors[..., :3] + grain, 0, 255).astype(np.uint8)
    s.mark_dirty()
    return s


def _ridge(c: cairo.Context, rng: random.Random, base: float, height: float, rough: float) -> None:
    ys = [rng.uniform(.2, 1) for _ in range(5)]
    spread = .5
    while len(ys) < 100:
        ys = [v for a, b in zip(ys, ys[1:]) for v in (a, (a + b) / 2 + rng.uniform(-spread, spread) * rough)] + [ys[-1]]
        spread /= 2
    step = LW / (len(ys) - 1)
    polygon(c, [(-PAD, H + PAD), *((-PAD + i * step, base - v * height) for i, v in enumerate(ys)), (W + PAD, H + PAD)])


def _tree(c: cairo.Context, x: float, base: float, h: float) -> None:
    polygon(c, [(x - h * .02, base), (x, base - h), (x + h * .02, base)])
    for k in range(7):
        y, w = base - h * (.18 + k * .115), h * (.21 - k * .025)
        polygon(c, [(x - w, y), (x, y - h * .19), (x + w, y), (x, y - h * .03)])


def _shrine(c: cairo.Context, x: float, base: float, w: float, h: float) -> None:
    """Stepped temple tower with a curved spire."""
    c.rectangle(x - w / 2, base - h * .42, w, h * .42 + 900)
    c.fill()
    for k in range(3):
        c.rectangle(x - w * (.58 - k * .05), base - h * (.42 + k * .035), w * (1.16 - k * .1), h * .02)
        c.fill()
    c.move_to(x - w * .42, base - h * .5)
    c.curve_to(x - w * .4, base - h * .75, x - w * .14, base - h * .86, x, base - h * .93)
    c.curve_to(x + w * .14, base - h * .86, x + w * .4, base - h * .75, x + w * .42, base - h * .5)
    c.close_path()
    c.fill()
    disc(c, x, base - h * .935, w * .07)
    polygon(c, [(x - w * .02, base - h * .94), (x, base - h * 1.04), (x + w * .02, base - h * .94)])


def _circuit(c: cairo.Context, rng: random.Random, count: int, width: float) -> None:
    """Circuit-board traces with right-angled turns and solder points."""
    for _ in range(count):
        x, y = rng.randrange(-PAD, W + PAD, 60), rng.randrange(-PAD, GROUND, 60)
        points = [(x, y)]
        for _ in range(rng.randint(2, 4)):
            step = rng.choice((-1, 1)) * rng.randrange(60, 300, 60)
            x, y = (x + step, y) if rng.random() < .5 else (x, y + step)
            points.append((x, y))
        stroke(c, points, width)
        for end in (points[0], points[-1]):
            disc(c, *end, width * 2.4)


def _racks(c: cairo.Context, p: Palette, rng: random.Random, xs: Sequence[float], w: float, h: float, color: Color) -> None:
    for x in xs:
        c.set_source_rgb(*color)
        c.rectangle(x, GROUND - h, w, h + 700)
        c.fill()
        for y in range(int(GROUND - h + 26), GROUND - 20, 44):
            c.set_source_rgba(*p.ink, .55)
            c.rectangle(x + 12, y, w - 24, 30)
            c.fill()
            for k in range(3):
                if rng.random() < .7:
                    c.set_source_rgba(*rng.choice((p.accent, p.light)), rng.uniform(.5, 1))
                    disc(c, x + 28 + k * 18, y + 15, 4.5)


def far_layer(p: Palette, backdrop: str, rng: random.Random) -> cairo.ImageSurface:
    s, c = surface()
    c.set_source_rgba(*p.far, .92)
    if backdrop == "mountains":
        _ridge(c, rng, GROUND + 60, 640, .75)
    elif backdrop == "city":
        x = -PAD
        while x < W + PAD:
            w, h = rng.uniform(70, 150), rng.uniform(220, 620)
            c.rectangle(x, GROUND - h, w, H)
            x += w + rng.uniform(0, 12)
        c.fill()
    elif backdrop == "palace":
        for x in (40, 330, 750, 1040):
            _shrine(c, x, GROUND, 170, rng.uniform(420, 540))
    elif backdrop in ("forest", "river"):
        for _ in range(26):
            _tree(c, rng.uniform(-PAD, W + PAD), GROUND + 30, rng.uniform(380, 620))
    elif backdrop == "space":
        c.set_source_rgba(*p.far, 1)
        disc(c, 820, 420, 210)
        g = cairo.LinearGradient(620, 260, 1000, 600)
        g.add_color_stop_rgba(0, *p.accent, .55)
        g.add_color_stop_rgba(.6, *p.accent, 0)
        c.set_source(g)
        disc(c, 820, 420, 210)
        c.save()
        c.translate(820, 420)
        c.rotate(-.35)
        c.scale(1, .22)
        c.set_source_rgba(*p.accent, .6)
        c.set_line_width(22)
        c.arc(0, 0, 330, 0, math.tau)
        c.stroke()
        c.restore()
    elif backdrop == "library":
        c.set_source_rgba(*p.mid, .8)
        c.paint()
        for row in range(10):
            y, x = 60 + row * 185, -PAD
            while x < W + PAD:
                w, h = rng.uniform(20, 48), rng.uniform(95, 150)
                color = rng.choice((p.far, p.middle, p.mid, p.bottom))
                c.set_source_rgba(*color, rng.uniform(.35, .75))
                c.rectangle(x, y - h, w - 4, h)
                c.fill()
                x += w
            c.set_source_rgb(*p.ink)
            c.rectangle(-PAD, y, LW, 20)
            c.fill()
        glow(c, W / 2, 780, 800, p.light, .5)
    elif backdrop == "court":
        for x in range(-60, W + PAD, 200):  # arches along the back wall
            c.rectangle(x, 520, 40, GROUND)
            c.fill()
            c.set_line_width(26)
            c.arc(x + 120, 560, 87, math.pi, 0)
            c.stroke()
        c.rectangle(-PAD, 420, LW, 60)
        c.fill()
    elif backdrop == "circuit":
        c.set_source_rgba(*p.accent, .16)
        _circuit(c, rng, 46, 5)
    elif backdrop == "datacenter":
        _racks(c, p, rng, range(-PAD, W + PAD, 124), 112, 560, p.far)
    elif backdrop in ("desert", "battlefield"):
        _ridge(c, rng, GROUND + 40, 260, .25)
    return s


def mid_layer(p: Palette, backdrop: str, rng: random.Random) -> cairo.ImageSurface:
    s, c = surface()
    c.set_source_rgb(*p.mid)
    if backdrop == "mountains":
        _ridge(c, rng, GROUND + 90, 330, .8)
    elif backdrop == "city":
        x = -PAD
        while x < W + PAD:
            w, h = rng.uniform(110, 210), rng.uniform(120, 390)
            c.set_source_rgb(*p.mid)
            c.rectangle(x, GROUND - h, w - 6, H)
            c.fill()
            for wy in range(int(GROUND - h + 26), GROUND - 20, 38):
                for wx in range(int(x + 18), int(x + w - 28), 32):
                    if rng.random() < .4:
                        c.set_source_rgba(*p.accent, rng.uniform(.4, .9))
                        c.rectangle(wx, wy, 13, 19)
                        c.fill()
            x += w
    elif backdrop == "palace":
        for x, w, h in ((-40, 250, 470), (1120, 250, 470)):
            _shrine(c, x, GROUND + 20, w, h)
        c.rectangle(-PAD, GROUND - 60, LW, H)
        c.fill()
    elif backdrop == "forest":
        for x in (-60, 60, 180, 890, 1000, 1130):
            _tree(c, x, GROUND + 60, rng.uniform(720, 1000))
    elif backdrop == "battlefield":
        for _ in range(46):
            x, h, lean = rng.uniform(-PAD, W + PAD), rng.uniform(150, 330), rng.uniform(-30, 30)
            stroke(c, [(x, GROUND + 60), (x + lean, GROUND - h)], 5)
            polygon(c, [(x + lean - 9, GROUND - h), (x + lean, GROUND - h - 36), (x + lean + 9, GROUND - h)])
        for x in (90, 300, 790, 1010):
            h = rng.uniform(380, 500)
            stroke(c, [(x, GROUND + 60), (x, GROUND - h)], 8)
            polygon(c, [(x, GROUND - h), (x + 140, GROUND - h + 40), (x + 85, GROUND - h + 62), (x + 140, GROUND - h + 90),
                        (x, GROUND - h + 120)])
        _ridge(c, rng, GROUND + 60, 90, .5)
    elif backdrop == "court":
        for x in (-10, 1090):  # carved pillars framing the hall
            c.rectangle(x - 62, 100, 124, H)
            c.fill()
            for y, w in ((210, 190), (250, 160), (1130, 160), (1175, 190)):
                rounded(c, x - w / 2, y, w, 30, 10)
                c.fill()
        c.move_to(-PAD, 60)
        for k in range(7):
            x = -PAD + k * 190
            c.curve_to(x + 40, 260, x + 150, 260, x + 190, 60)
        c.line_to(W + PAD, -PAD)
        c.line_to(-PAD, -PAD)
        c.fill()
    elif backdrop == "river":
        for x in (-70, 40, 1010, 1130):
            _tree(c, x, GROUND + 30, rng.uniform(620, 880))
    elif backdrop == "circuit":
        c.set_source_rgba(*p.accent, .34)
        _circuit(c, rng, 16, 7)
    elif backdrop == "datacenter":
        _racks(c, p, rng, (-150, 20, 870, 1040), 158, 860, p.mid)
    elif backdrop == "desert":
        _ridge(c, rng, GROUND + 80, 190, .2)
    return s


def ground_layer(p: Palette, backdrop: str, rng: random.Random) -> cairo.ImageSurface:
    s, c = surface()
    if backdrop in ("ocean", "river"):
        g = cairo.LinearGradient(0, GROUND - 60, 0, H)
        for stop, color in ((0, p.middle), (.25, p.far), (1, p.ink)):
            g.add_color_stop_rgb(stop, *color)
        c.set_source(g)
        c.rectangle(-PAD, GROUND - 60, LW, H)
        c.fill()
        return s
    if backdrop == "space":
        c.set_source_rgb(*p.ink)
        c.arc(W / 2, GROUND + 1790, 1800, 0, math.tau)
        c.fill()
        return s
    c.set_source_rgb(*p.ink)
    if backdrop in ("library", "palace", "court", "circuit", "datacenter"):
        c.rectangle(-PAD, GROUND - 6, LW, H)
        c.fill()
        return s
    points = [(-PAD + i * 66, GROUND + rng.uniform(-9, 9)) for i in range(21)]
    polygon(c, [(-PAD, H + PAD), *points, (W + PAD, H + PAD)])
    for _ in range(130):
        x, h = rng.uniform(-PAD, W + PAD), rng.uniform(16, 52)
        polygon(c, [(x - 4, GROUND + 14), (x + rng.uniform(-16, 16), GROUND - h), (x + 4, GROUND + 14)])
    return s


# ---------- animated subjects; each is drawn in one flat colour so it can be rim-lit ----------

def _head(c: cairo.Context, x: float, y: float, crown: bool, hair: float = 0) -> None:
    c.save()
    c.translate(x, y)
    c.scale(.86, 1)
    disc(c, 0, 0, 42)
    c.restore()
    if hair:
        c.move_to(x - 30, y - 28)
        c.curve_to(x - 70, y, x - 60 - hair, y + 60, x - 90 - hair, y + 95)
        c.curve_to(x - 40, y + 80, x - 18, y + 50, x - 8, y + 30)
        c.close_path()
        c.fill()
    if crown:
        polygon(c, [(x - 38, y - 22), (x - 48, y - 74), (x - 22, y - 58), (x, y - 118), (x + 22, y - 58),
                    (x + 48, y - 74), (x + 38, y - 22)])
        disc(c, x, y - 120, 8)


def _torso(c: cairo.Context, hip: Point, neck: Point, shoulder: float = 74, waist: float = 44) -> None:
    (hx, hy), (nx, ny) = hip, neck
    c.move_to(hx - waist, hy)
    c.curve_to(hx - waist + 6, hy - 80, nx - shoulder - 8, ny + 110, nx - shoulder, ny + 26)
    c.curve_to(nx - shoulder + 14, ny + 2, nx - 22, ny + 6, nx - 17, ny - 24)
    c.line_to(nx + 17, ny - 24)
    c.curve_to(nx + 22, ny + 6, nx + shoulder - 14, ny + 2, nx + shoulder, ny + 26)
    c.curve_to(nx + shoulder + 8, ny + 110, hx + waist - 6, hy - 80, hx + waist, hy)
    c.close_path()
    c.fill()


def _skirt(c: cairo.Context, hip: Point, knees: tuple[Point, Point], sway: float) -> None:
    (hx, hy), ((lx, ly), (rx, ry)) = hip, knees
    c.move_to(hx - 46, hy - 14)
    c.curve_to(hx - 66, hy + 60, lx - 46, ly - 50, lx - 44 + sway, ly + 24)
    c.curve_to(hx - 20, hy + 150, hx + 20, hy + 150, rx + 44 + sway, ry + 24)
    c.curve_to(rx + 46, ry - 50, hx + 66, hy + 60, hx + 46, hy - 14)
    c.close_path()
    c.fill()


def _cape(c: cairo.Context, x: float, y: float, t: float, length: float = 330) -> None:
    wave = [math.sin(t * 3.2 + k) * (10 + 12 * k) for k in range(4)]
    c.move_to(x - 40, y)
    c.curve_to(x - 110, y + length * .3 + wave[1], x - 170, y + length * .6 + wave[2], x - 260, y + length * .8 + wave[3])
    c.curve_to(x - 190, y + length * .92 + wave[2], x - 130, y + length + wave[1], x - 90, y + length * .98 + wave[3] / 2)
    c.curve_to(x - 50, y + length * .6, x - 10, y + length * .3, x + 34, y)
    c.close_path()
    c.fill()


def _archer(c: cairo.Context, t: float, u: float) -> None:
    draw = min(1, u * 1.9) if u < .72 else max(0, 1 - (u - .72) * 16)   # pull, hold, release
    hip, neck = (0, -330), (-8, -560)
    _cape(c, neck[0], neck[1] + 10, t)
    limb(c, [(-26, -330), (-120, -170), (-165, -4), (-120, -2)], 62, 24)
    limb(c, [(26, -330), (125, -200), (112, -4), (168, -2)], 62, 24)
    _skirt(c, hip, ((-105, -190), (115, -205)), math.sin(t * 3) * 6)
    _torso(c, hip, neck)
    _head(c, 6, -622, True, 14 + math.sin(t * 3) * 8)
    hand, pull = (262, -540), (212 - 262 * draw, -546)
    limb(c, [(56, -528), (160, -530), hand], 40, 24)
    limb(c, [(-60, -528), (-60 - 110 * draw, -560 + 20 * (1 - draw)), pull], 40, 24)
    bend = 46 * draw
    tips = ((205 - bend, -800), (205 - bend, -280))
    c.set_line_width(15)
    c.move_to(*tips[0])
    c.curve_to(300, -700, 300, -380, *tips[1])
    c.stroke()
    stroke(c, [tips[0], pull if draw else (206, -540), tips[1]], 3)
    if u < .74:
        stroke(c, [pull, (pull[0] + 330, -540)], 6)
        polygon(c, [(pull[0] + 326, -554), (pull[0] + 372, -540), (pull[0] + 326, -526)])
    else:
        x = 330 + (u - .74) * 9000
        stroke(c, [(x, -540), (x + 330, -540)], 6)
        polygon(c, [(x + 326, -554), (x + 372, -540), (x + 326, -526)])


def _warrior(c: cairo.Context, t: float, u: float) -> None:
    lift = .5 - .5 * math.cos(min(1, u * 1.6) * math.pi)
    hip, neck = (0, -330), (0, -562 + math.sin(t * 2) * 3)
    _cape(c, 0, neck[1] + 8, t, 400)
    limb(c, [(-26, -330), (-70, -170), (-92, -4), (-130, -2)], 64, 26)
    limb(c, [(26, -330), (84, -178), (92, -4), (142, -2)], 64, 26)
    _skirt(c, hip, ((-72, -190), (80, -195)), math.sin(t * 3) * 5)
    _torso(c, hip, neck, 86, 48)
    _head(c, 0, -624, True)
    hand = (170 + 20 * lift, -420 - 330 * lift)
    limb(c, [(70, -528), (150 + 20 * lift, -450 - 70 * lift), hand], 44, 26)
    a = math.radians(-20 - 62 * lift)
    tip = (hand[0] + 300 * math.cos(a), hand[1] + 300 * math.sin(a))
    limb(c, [hand, tip], 24, 4)
    n = (-math.sin(a) * 44, math.cos(a) * 44)
    stroke(c, [(hand[0] + n[0], hand[1] + n[1]), (hand[0] - n[0], hand[1] - n[1])], 11)
    limb(c, [(-70, -528), (-150, -430), (-128, -350)], 44, 28)
    disc(c, -160, -370, 98)


def _sage(c: cairo.Context, t: float, u: float) -> None:
    y = -54 - 26 * math.sin(t * 1.3)
    c.save()
    c.translate(0, y)
    breathe = 4 * math.sin(t * 1.7)
    limb(c, [(-46, -60), (-200, -20), (-30, 6), (60, 0)], 74, 40)
    limb(c, [(46, -60), (200, -20), (30, 6), (-60, 0)], 74, 40)
    _torso(c, (0, -40), (0, -270 - breathe), 80, 64)
    limb(c, [(-72, -238 - breathe), (-128, -120), (-190, -36)], 42, 24)
    limb(c, [(72, -238 - breathe), (128, -120), (190, -36)], 42, 24)
    _head(c, 0, -334 - breathe, False)
    disc(c, 0, -388 - breathe, 24)
    polygon(c, [(-34, -318 - breathe), (34, -318 - breathe), (14, -236 - breathe), (0, -212 - breathe), (-14, -236 - breathe)])
    c.restore()


def _king(c: cairo.Context, t: float, u: float) -> None:
    c.rectangle(-170, -650, 340, 650)
    c.fill()
    for x in (-170, 170):
        disc(c, x, -660, 40)
    c.arc(0, -650, 170, math.pi, 0)
    c.fill()
    limb(c, [(-60, -260), (-120, -240), (-120, -4), (-160, -2)], 74, 34)
    limb(c, [(60, -260), (120, -240), (120, -4), (160, -2)], 74, 34)
    c.rectangle(-240, -290, 90, 290)
    c.rectangle(150, -290, 90, 290)
    c.fill()
    limb(c, [(90, -490), (210, -390), (270, -300)], 44, 28)
    stroke(c, [(270, 0), (270, -560 + math.sin(t * 2) * 4)], 13)
    disc(c, 270, -580 + math.sin(t * 2) * 4, 32)
    _head(c, 0, -850 + math.sin(t * 1.6) * 3, True)
    _torso(c, (0, -600), (0, -790), 96, 80)


def _mountain_bearer(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(-90 + 190 * u, -330 - 120 * u + 14 * math.sin(t * 2.2))
    c.rotate(-.16)
    _cape(c, -10, -190, t, 300)
    limb(c, [(-10, 20), (-150, 90), (-290, 60), (-330, 78)], 66, 22)
    limb(c, [(10, 20), (90, 130), (-30, 220), (-66, 206)], 66, 24)
    _skirt(c, (0, 16), ((-90, 74), (74, 116)), math.sin(t * 4) * 8)
    c.set_line_width(20)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.move_to(-30, 6)
    c.curve_to(-210, 40, -330, -90 + 24 * math.sin(t * 2.5), -230, -210 + 30 * math.sin(t * 2.5))
    c.stroke()
    _torso(c, (0, 20), (24, -200), 88, 48)
    _head(c, 40, -262, True)
    limb(c, [(98, -170), (150, -300), (110, -430)], 48, 30)
    limb(c, [(-54, -170), (-130, -90), (-150, 0)], 46, 28)
    stroke(c, [(-190, 70), (-120, -70)], 12)
    disc(c, -118, -84, 46)
    polygon(c, [(-210, -440), (-160, -540), (-120, -600), (-60, -690), (-10, -650), (60, -800), (120, -716), (170, -752),
                (250, -610), (310, -560), (400, -440), (300, -400), (210, -372), (120, -404), (20, -366), (-90, -402)])
    for x, y in ((-120, -598), (-40, -676), (130, -720), (230, -640), (310, -560)):
        _tree(c, x, y + 14, 78)
    c.restore()


def _crowd(c: cairo.Context, t: float, u: float, spears: bool = False) -> None:
    rng = random.Random(4)
    for i in range(26):
        x, h = -640 + i * 51 + rng.uniform(-14, 14), rng.uniform(210, 300)
        bob = 7 * math.sin(t * 4 + i * 1.7)
        disc(c, x, -h + bob, 27)
        rounded(c, x - 38, -h + 32 + bob, 76, h, 32)
        c.fill()
        if i % 3 == 0:
            limb(c, [(x + 26, -h + 62 + bob), (x + 48, -h - 10 + bob), (x + 42, -h - 78 + bob)], 20, 14)
            if spears:
                stroke(c, [(x + 42, -h + 60 + bob), (x + 42, -h - 190 + bob)], 6)
                polygon(c, [(x + 32, -h - 186 + bob), (x + 42, -h - 232 + bob), (x + 52, -h - 186 + bob)])


def _army(c: cairo.Context, t: float, u: float) -> None:
    _crowd(c, t, u, spears=True)


def _ship(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(-160 + 300 * u, 8 * math.sin(t * 1.6))
    c.rotate(.035 * math.sin(t * 1.3))
    c.move_to(-330, -130)
    c.curve_to(-250, -96, 180, -96, 350, -170)
    c.curve_to(300, -40, 250, 30, 180, 40)
    c.line_to(-200, 40)
    c.curve_to(-280, 20, -320, -50, -330, -130)
    c.fill()
    stroke(c, [(330, -160), (470, -240)], 10)
    for x, h, w in ((-190, 430, 120), (0, 580, 160), (190, 450, 125)):
        stroke(c, [(x, -90), (x, -h - 60)], 11)
        for k in range(2):
            y0, y1, belly = -h + k * h * .43, -h + (k + .9) * h * .43, 34 + 8 * math.sin(t * 2 + x)
            c.move_to(x - w * (.62 + k * .2), y0)
            c.line_to(x + w * (.62 + k * .2), y0)
            c.curve_to(x + w * .8 + belly, (y0 + y1) / 2, x + w * .9, y1, x + w * (.72 + k * .2), y1)
            c.curve_to(x + belly, y1 - 30, x - w * .4, y1 - 24, x - w * (.72 + k * .2), y1)
            c.close_path()
            c.fill()
        flutter = 9 * math.sin(t * 6 + x)
        polygon(c, [(x, -h - 60), (x + 66, -h - 44 + flutter), (x, -h - 26)])
    c.restore()


def _book(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(0, -330 + 16 * math.sin(t * 1.6))
    for side in (-1, 1):
        c.move_to(0, 90)
        c.curve_to(side * 90, 20, side * 240, 20, side * 340, 70)
        c.line_to(side * 340, -150)
        c.curve_to(side * 240, -200, side * 90, -200, 0, -130)
        c.close_path()
        c.fill()
    for k in range(3):
        a = math.pi * (((t * .35 + k / 3) % 1))
        x = -math.cos(a) * 310
        c.move_to(0, 80)
        c.curve_to(x * .3, 20 - 130 * math.sin(a), x * .7, 20 - 150 * math.sin(a), x, 60 - 150 * math.sin(a))
        c.line_to(x, -150 - 150 * math.sin(a))
        c.curve_to(x * .7, -190 - 150 * math.sin(a), x * .3, -190 - 120 * math.sin(a), 0, -136)
        c.set_line_width(6)
        c.stroke()
    c.restore()


def _sword(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(0, -390 + 14 * math.sin(t * 1.5))
    c.scale(max(.12, abs(math.cos(t * .7))), 1)
    polygon(c, [(-26, -200), (26, -200), (22, 330), (0, 400), (-22, 330)])
    rounded(c, -120, -226, 240, 30, 14)
    c.rectangle(-15, -370, 30, 150)
    c.fill()
    disc(c, 0, -388, 32)
    c.restore()


def _crown(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(0, -330 + 16 * math.sin(t * 1.5))
    polygon(c, [(-230, 110), (-280, -130), (-140, -10), (-100, -210), (0, -40), (100, -210), (140, -10), (280, -130), (230, 110)])
    for x, y in ((-280, -140), (-100, -222), (100, -222), (280, -140), (0, -52)):
        disc(c, x, y, 25)
    rounded(c, -240, 124, 480, 50, 18)
    c.fill()
    c.restore()


def _lotus(c: cairo.Context, t: float, u: float) -> None:
    bloom = .45 + .55 * min(1, u * 1.6)
    c.save()
    c.translate(0, -90)
    for spread, size in ((78, 300), (52, 340), (26, 370), (0, 390)):
        for side in ((-1, 1) if spread else (1,)):
            c.save()
            c.rotate(math.radians(side * spread * bloom + 1.5 * math.sin(t * 1.5)))
            c.move_to(0, 60)
            c.curve_to(-size * .32, -size * .3, -size * .2, -size * .75, 0, -size)
            c.curve_to(size * .2, -size * .75, size * .32, -size * .3, 0, 60)
            c.fill_preserve()
            c.set_operator(cairo.OPERATOR_DEST_OUT)
            c.set_line_width(5)
            c.stroke()
            c.restore()
    c.restore()


def _clock(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(0, -390)
    c.set_line_width(34)
    c.arc(0, 0, 270, 0, math.tau)
    c.stroke()
    for k in range(12):
        a = k * math.pi / 6
        stroke(c, [(215 * math.cos(a), 215 * math.sin(a)), (238 * math.cos(a), 238 * math.sin(a))], 12)
    for a, r, w in ((t * 2.6, 200, 13), (t * .5 - 1, 130, 21)):
        limb(c, [(0, 0), (r * math.cos(a), r * math.sin(a))], w, w * .5)
    disc(c, 0, 0, 24)
    c.restore()


def _controller(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(0, -350 + 16 * math.sin(t * 1.7))
    c.rotate(.07 * math.sin(t * 1.3))
    c.move_to(-190, -150)
    c.curve_to(-90, -170, 90, -170, 190, -150)
    c.curve_to(300, -130, 370, 170, 300, 210)
    c.curve_to(230, 240, 190, 80, 110, 80)
    c.line_to(-110, 80)
    c.curve_to(-190, 80, -230, 240, -300, 210)
    c.curve_to(-370, 170, -300, -130, -190, -150)
    c.fill()
    c.set_operator(cairo.OPERATOR_DEST_OUT)
    rounded(c, -224, -66, 108, 32, 8)
    rounded(c, -186, -104, 32, 108, 8)
    c.fill()
    for k, (x, y) in enumerate(((170, -98), (218, -50), (170, -2), (122, -50))):
        disc(c, x, y, 19 + (5 if int(t * 3) % 4 == k else 0))
    c.restore()


def _clapperboard(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(-280, -560)
    c.push_group()
    rounded(c, 0, 90, 560, 400, 20)
    c.fill()
    c.save()
    c.translate(10, 84)
    c.rotate(-.5 * abs(math.cos(min(t * 2.2, math.pi / 2))) - .04)
    rounded(c, 0, -76, 560, 72, 10)
    c.fill()
    c.set_operator(cairo.OPERATOR_DEST_OUT)
    for k in range(5):
        polygon(c, [(40 + k * 110, -76), (90 + k * 110, -76), (60 + k * 110, -4), (10 + k * 110, -4)])
    c.restore()
    c.set_operator(cairo.OPERATOR_DEST_OUT)
    for y in (190, 290, 390):
        c.rectangle(40, y, 480, 7)
        c.fill()
    c.pop_group_to_source()
    c.paint()
    c.restore()


def _television(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(0, -340)
    stroke(c, [(-150, -400), (0, -230), (170, -420)], 12)
    limb(c, [(-190, 210), (-230, 336)], 28, 16)
    limb(c, [(190, 210), (230, 336)], 28, 16)
    rounded(c, -330, -240, 660, 470, 46)
    c.fill()
    c.set_operator(cairo.OPERATOR_DEST_OUT)
    rounded(c, -285, -196, 450, 380, 60)
    c.fill()
    disc(c, 246, -120, 34)
    disc(c, 246, -20, 34)
    c.set_operator(cairo.OPERATOR_OVER)
    rng = random.Random(int(t * 12))
    for _ in range(30):
        c.rectangle(rng.uniform(-270, 60), rng.uniform(-170, 160), rng.uniform(20, 90), 6)
    c.fill()
    c.restore()


def _eye(c: cairo.Context, t: float, u: float) -> None:
    opening = min(1, u * 3) * (0 if t % 3.1 > 2.98 else 1) * 190 + 6
    c.save()
    c.translate(0, -400)
    c.set_line_width(22)
    c.move_to(-340, 0)
    c.curve_to(-170, -opening * 1.35, 170, -opening * 1.35, 340, 0)
    c.curve_to(170, opening * 1.35, -170, opening * 1.35, -340, 0)
    c.stroke_preserve()
    c.clip()
    x = 60 * math.sin(t * 1.4)
    disc(c, x, 0, 124)
    c.set_operator(cairo.OPERATOR_DEST_OUT)
    c.set_line_width(9)
    c.arc(x, 0, 84, 0, math.tau)
    c.stroke()
    disc(c, x + 34, -38, 22)
    c.restore()


def _flame(c: cairo.Context, t: float, u: float) -> None:
    for x, scale, phase in ((-150, .62, 1.0), (150, .68, 2.4), (0, 1.0, 0)):
        lick = 40 * math.sin(t * 7 + phase)
        h = (560 + 40 * math.sin(t * 5 + phase)) * scale
        w = 170 * scale
        c.move_to(x - w * .6, 0)
        c.curve_to(x - w * 1.3, -h * .35, x - w * .3 + lick, -h * .55, x + lick * .7, -h)
        c.curve_to(x + w * .35 + lick, -h * .62, x + w * 1.3, -h * .4, x + w * .6, 0)
        c.close_path()
        c.fill()


def _magnifier(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(110 * math.cos(t * 1.1), -440 + 60 * math.sin(t * 1.7))
    c.set_line_width(36)
    c.arc(0, 0, 200, 0, math.tau)
    c.stroke()
    limb(c, [(148, 148), (330, 330)], 52, 62)
    c.set_line_width(12)
    c.arc(0, 0, 150, math.pi * 1.05, math.pi * 1.45)
    c.stroke()
    c.restore()


def _lightning(c: cairo.Context, t: float, u: float) -> None:
    for k in range(3):
        if (t * 1.3 + k / 3) % 1 > .62:
            continue
        rng = random.Random(int(t * 1.3 + k / 3) * 7 + k)
        points, x = [], rng.uniform(-330, 330)
        for y in range(-1400, 1, 100):
            points.append((x, y))
            x += rng.uniform(-75, 75)
        limb(c, points, 17, 5)
        stroke(c, [points[6], (points[6][0] + 130, -690), (points[6][0] + 180, -560)], 6)


def _letter(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(0, -350 + 18 * math.sin(t * 1.6))
    c.rotate(-.09 + .05 * math.sin(t * 1.1))
    rounded(c, -290, -190, 580, 380, 16)
    c.fill()
    c.set_operator(cairo.OPERATOR_DEST_OUT)
    stroke(c, [(-280, -178), (0, 40), (280, -178)], 9)
    stroke(c, [(-280, 180), (-76, -12)], 7)
    stroke(c, [(280, 180), (76, -12)], 7)
    c.set_operator(cairo.OPERATOR_OVER)
    disc(c, 0, 40, 46)
    c.restore()


def _cubes(c: cairo.Context, t: float, u: float) -> None:
    size = 92
    stack = [(x, y) for x, top in enumerate((2, 3, 1, 2, 4, 1, 3)) for y in range(top)]
    falling = [(x, 12 - ((t * 2.4 + d) % 9)) for x, d in ((2, 0), (3, 0), (2, -1), (5, 4), (5, 5))]
    for x, y in stack + falling:
        rounded(c, (x - 3.5) * size + 4, -(y + 1) * size + 4, size - 8, size - 8, 12)
        c.fill()


def _princess(c: cairo.Context, t: float, u: float) -> None:
    sway = 7 * math.sin(t * 1.8)
    c.move_to(-46, -350)
    c.curve_to(-70, -220, -120 + sway, -90, -138 + sway, -4)
    c.curve_to(-60, 8, 70, 8, 150 + sway, -4)
    c.curve_to(110, -110, 66, -220, 46, -350)
    c.close_path()
    c.fill()
    _torso(c, (0, -330), (0, -540), 58, 38)
    c.move_to(-34, -625)  # veil falling behind her
    c.curve_to(-110, -560, -120 + sway, -380, -150 + sway * 2, -190)
    c.curve_to(-100, -200, -70, -330, -40, -470)
    c.close_path()
    c.fill()
    c.save()
    c.translate(4, -598)
    c.scale(.84, 1)
    disc(c, 0, 0, 38)
    c.restore()
    disc(c, -30, -622, 27)
    polygon(c, [(-6, -634), (10, -668), (26, -632)])
    limb(c, [(-52, -508), (-88, -420), (-40, -356)], 34, 20)
    limb(c, [(52, -508), (110, -430), (140, -500 + sway)], 34, 20)
    for a in (-50, -25, 0, 25, 50):
        c.save()
        c.translate(142, -508 + sway)
        c.rotate(math.radians(a))
        c.move_to(0, 6)
        c.curve_to(-15, -20, -9, -46, 0, -58)
        c.curve_to(9, -46, 15, -20, 0, 6)
        c.fill()
        c.restore()


def _ten_headed_king(c: cairo.Context, t: float, u: float) -> None:
    breathe = 4 * math.sin(t * 1.8)
    _cape(c, -10, -556, t, 420)
    limb(c, [(-34, -330), (-96, -170), (-112, -4), (-156, -2)], 76, 32)
    limb(c, [(34, -330), (104, -175), (112, -4), (166, -2)], 76, 32)
    _skirt(c, (0, -330), ((-92, -190), (96, -195)), math.sin(t * 3) * 5)
    for k in range(4):  # many arms, each with a weapon
        for side in (-1, 1):
            a = math.radians(-58 + k * 32 + 4 * math.sin(t * 1.6 + k))
            elbow = (side * (90 + 100 * math.cos(a)), -520 + 100 * math.sin(a))
            hand = (elbow[0] + side * 86 * math.cos(a - .55), elbow[1] + 86 * math.sin(a - .55))
            limb(c, [(side * 70, -522), elbow, hand], 40, 22)
            stroke(c, [(hand[0] - side * 14, hand[1] + 44), (hand[0] + side * 44, hand[1] - 120)], 9)
    _torso(c, (0, -330), (0, -575 - breathe), 104, 58)
    for k in (4, 3, 2, 1):
        for side in ((-1, 1) if k < 4 else (-1, 1)):
            c.save()
            c.translate(side * (14 + k * 62), -636 - breathe + k * 9)
            c.scale(.84 - k * .06, .84 - k * .06)
            _head(c, 0, 0, True)
            c.restore()
    _head(c, 0, -650 - breathe, True)


def _mace(c: cairo.Context, hand: Point, angle: float) -> None:
    c.save()
    c.translate(*hand)
    c.rotate(angle)
    stroke(c, [(0, 60), (0, -170)], 16)
    disc(c, 0, -206, 58)
    disc(c, 0, -270, 16)
    c.restore()


def _monkey_warrior(c: cairo.Context, t: float, u: float) -> None:
    c.set_line_width(24)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.move_to(-26, -318)
    c.curve_to(-230, -230, -330 + 14 * math.sin(t * 2), -470, -200, -640 + 26 * math.sin(t * 2.2))
    c.curve_to(-160, -690, -110, -650, -140, -610)
    c.stroke()
    limb(c, [(-28, -326), (-120, -180), (-104, -4), (-156, -2)], 74, 30)
    limb(c, [(28, -326), (128, -190), (112, -4), (170, -2)], 74, 30)
    _skirt(c, (0, -326), ((-108, -200), (116, -205)), math.sin(t * 3) * 6)
    _torso(c, (0, -326), (4, -548), 100, 52)
    x, y = 14, -612 + 3 * math.sin(t * 2)
    _head(c, x, y, True)
    disc(c, x + 34, y + 16, 25)  # muzzle
    disc(c, x - 40, y, 17)
    limb(c, [(-82, -512), (-150, -420), (-96, -340)], 50, 32)
    limb(c, [(84, -512), (176, -450), (190, -560)], 50, 32)
    _mace(c, (190, -566), .12 + .05 * math.sin(t * 2))


def _demon(c: cairo.Context, t: float, u: float) -> None:
    heave = 6 * math.sin(t * 2)
    limb(c, [(-50, -340), (-130, -170), (-130, -6), (-190, -2)], 104, 46)
    limb(c, [(50, -340), (136, -170), (130, -6), (196, -2)], 104, 46)
    _skirt(c, (0, -340), ((-120, -190), (124, -190)), math.sin(t * 3) * 5)
    _torso(c, (0, -330), (0, -580 + heave), 140, 84)
    y = -650 + heave
    for k in range(9):  # wild hair
        a = math.radians(150 + k * 30)
        polygon(c, [(40 * math.cos(a + .35), y + 40 * math.sin(a + .35)), (104 * math.cos(a), y + 104 * math.sin(a) + 5 * math.sin(t * 4 + k)),
                    (40 * math.cos(a - .35), y + 40 * math.sin(a - .35))])
    disc(c, 0, y, 60)
    for side in (-1, 1):
        c.move_to(side * 30, y - 44)
        c.curve_to(side * 90, y - 60, side * 120, y - 110, side * 92, y - 168)
        c.curve_to(side * 84, y - 116, side * 60, y - 92, side * 8, y - 66)
        c.fill()
    limb(c, [(-118, -540), (-220, -420), (-190, -290)], 70, 44)
    limb(c, [(118, -540), (240, -480), (236, -620 + heave)], 70, 44)
    limb(c, [(222, -560 + heave), (300, -880 + heave)], 26, 78)


def _flute_player(c: cairo.Context, t: float, u: float) -> None:
    sway = 5 * math.sin(t * 1.6)
    limb(c, [(-10, -330), (-26, -170), (-30, -4), (-76, -2)], 60, 26)
    limb(c, [(18, -330), (44, -190), (-14, -60), (-44, -8)], 60, 24)  # the crossed leg
    _skirt(c, (0, -330), ((-34, -200), (44, -205)), sway)
    _torso(c, (0, -330), (6, -548), 72, 42)
    _cape(c, -4, -540, t, 260)
    _head(c, 14 + sway, -612, True, 10)
    c.save()  # peacock feather
    c.translate(-4 + sway, -690)
    c.rotate(-.35 + .06 * math.sin(t * 2))
    stroke(c, [(0, 0), (0, -70)], 6)
    c.scale(.62, 1)
    disc(c, 0, -104, 42)
    c.restore()
    limb(c, [(-58, -516), (-20, -460), (70 + sway, -578)], 36, 20)
    limb(c, [(70, -516), (170, -500), (176 + sway, -590)], 36, 20)
    stroke(c, [(34 + sway, -580), (280 + sway, -612)], 13)


def _archer_resting(c: cairo.Context, t: float, u: float) -> None:
    """A calm prince standing with his bow at his side."""
    _cape(c, -6, -552, t, 380)
    limb(c, [(-26, -330), (-54, -170), (-58, -4), (-104, -2)], 62, 26)
    limb(c, [(26, -330), (58, -170), (58, -4), (106, -2)], 62, 26)
    _skirt(c, (0, -330), ((-58, -190), (62, -192)), math.sin(t * 2.4) * 5)
    _torso(c, (0, -330), (0, -558 + math.sin(t * 2) * 3), 80, 44)
    _head(c, 4, -622, True, 14)
    for k in range(3):  # quiver
        stroke(c, [(-60 - k * 15, -500), (-104 - k * 17, -668 + k * 9)], 7)
    limb(c, [(-70, -524), (-116, -420), (-70, -340)], 40, 26)
    limb(c, [(72, -524), (140, -430), (170, -400)], 40, 26)
    c.set_line_width(14)
    c.move_to(150, -780)
    c.curve_to(238, -640, 238, -200, 150, -40)
    c.stroke()
    stroke(c, [(150, -780), (150, -40)], 3)


def _legs(c: cairo.Context, t: float, xs: Sequence[float], top: float, width: float, stride: float) -> None:
    """Four galloping or walking legs."""
    for k, x in enumerate(xs):
        a = math.sin(t * 7 + k * 1.7) * stride
        limb(c, [(x, top), (x + a * .5, top / 2), (x + a, -4)], width, width * .42)


def _horse(c: cairo.Context, t: float, x: float) -> None:
    c.save()
    c.translate(x, 9 * math.sin(t * 7))
    _legs(c, t, (-100, -70, 74, 104), -190, 36, 62)
    c.save()
    c.scale(1, .5)
    disc(c, 0, -440, 138)
    c.restore()
    limb(c, [(92, -240), (168, -350), (190, -392)], 96, 58)
    limb(c, [(186, -388), (262, -336)], 58, 34)
    polygon(c, [(170, -410), (182, -458), (204, -412)])
    for k in range(5):  # mane
        polygon(c, [(92 + k * 20, -300 - k * 26), (40 + k * 18, -318 - k * 27 + 8 * math.sin(t * 6 + k)), (110 + k * 20, -330 - k * 24)])
    c.move_to(-128, -250)
    c.curve_to(-210, -260, -236, -170 + 18 * math.sin(t * 6), -216, -100)
    c.curve_to(-196, -170, -170, -200, -120, -200)
    c.fill()
    c.restore()


def _chariot(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(-90 + 120 * u, 0)
    c.scale(.76, .76)
    _horse(c, t + .3, 250)
    _horse(c, t, 330)
    stroke(c, [(-90, -170), (200, -230)], 12)
    c.move_to(-380, -190)
    c.curve_to(-370, -330, -330, -360, -300, -330)
    c.curve_to(-250, -250, -150, -240, -70, -330)
    c.line_to(-80, -140)
    c.line_to(-350, -140)
    c.fill()
    c.set_line_width(20)
    c.arc(-215, -116, 104, 0, math.tau)
    c.stroke()
    for k in range(8):
        a = t * 5 + k * math.pi / 4
        stroke(c, [(-215, -116), (-215 + 100 * math.cos(a), -116 + 100 * math.sin(a))], 9)
    stroke(c, [(-352, -300), (-352, -800)], 11)
    wave = 16 * math.sin(t * 5)
    polygon(c, [(-352, -800), (-500, -770 + wave), (-440, -740), (-500, -700 + wave), (-352, -690)])
    c.save()
    c.translate(-200, -170)
    c.scale(.62, .62)
    _archer(c, t, .5)
    c.restore()
    c.restore()


def _deer(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(-30, 0)
    c.scale(1.25, 1.25)
    for x, w in ((-104, 26), (-78, 24), (76, 24), (100, 26)):
        limb(c, [(x, -200), (x + 5, -100), (x, -3)], w, 11)
    c.save()
    c.scale(1, .46)
    disc(c, 0, -500, 132)
    c.restore()
    nod = 8 * math.sin(t * 1.4)
    limb(c, [(98, -240), (146, -340), (160, -400 + nod)], 76, 42)
    limb(c, [(156, -402 + nod), (222, -378 + nod)], 46, 25)
    polygon(c, [(144, -418 + nod), (106, -446 + nod), (154, -440 + nod)])
    for side in (-1, 1):
        x = 158 + side * 9
        stroke(c, [(x, -420 + nod), (x + side * 32, -490 + nod), (x + side * 24, -570 + nod)], 9)
        stroke(c, [(x + side * 24, -474 + nod), (x + side * 66, -524 + nod)], 8)
        stroke(c, [(x + side * 30, -522 + nod), (x + side * 60, -584 + nod)], 7)
    polygon(c, [(-126, -262), (-166, -282), (-134, -224)])
    _erase(c)
    for k in range(9):
        disc(c, -80 + (k % 5) * 38, -262 + (k // 5) * 34 + (k % 2) * 10, 8)
    c.restore()


def _eagle(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(-60 + 120 * u, -520 - 40 * math.sin(t * 1.3))
    flap = math.sin(t * 3.4)
    for side in (-1, 1):
        tip = -190 * flap - 90
        c.move_to(side * 30, -40)
        c.curve_to(side * 160, -150 - 60 * flap, side * 330, tip - 40, side * 470, tip)
        for k in range(6):
            x = 440 - k * 72
            c.line_to(side * x, tip * (1 - k * .15) + 74 + k * 9)
            c.line_to(side * (x - 26), tip * (1 - k * .16) + 34 + k * 9)
        c.line_to(side * 24, 80)
        c.close_path()
        c.fill()
    limb(c, [(0, -60), (0, 120)], 110, 66)
    polygon(c, [(-30, 110), (-76, 240), (-24, 214), (0, 256), (24, 214), (76, 240), (30, 110)])
    disc(c, 10, -112, 44)
    c.move_to(38, -136)
    c.curve_to(92, -136, 98, -100, 82, -72)
    c.curve_to(70, -92, 56, -96, 34, -90)
    c.fill()
    c.restore()


def _elephant(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(-70 + 60 * u, 0)
    for k, x in enumerate((-190, -110, 70, 150)):
        limb(c, [(x, -260), (x + 9 * math.sin(t * 2.2 + k * 1.6), -8)], 104, 84)
    c.save()
    c.scale(1, .72)
    disc(c, -20, -500, 232)
    c.restore()
    disc(c, 212, -470, 118)
    ear = 12 * math.sin(t * 2.4)
    c.save()
    c.translate(140, -450)
    c.scale(.72 + ear / 90, 1)
    disc(c, 0, 0, 118)
    c.restore()
    curl = 22 * math.sin(t * 1.6)
    limb(c, [(290, -470), (352, -350), (346, -210), (380 + curl, -120), (430 + curl, -140)], 84, 26)
    c.move_to(286, -400)
    c.curve_to(350, -340, 420, -350, 456, -410)
    c.curve_to(410, -380, 350, -390, 300, -430)
    c.fill()
    limb(c, [(-240, -400), (-276, -280), (-268 + ear, -200)], 18, 9)
    polygon(c, [(-130, -490), (-120, -590), (80, -590), (92, -490)])  # howdah
    for x in (-110, 70):
        stroke(c, [(x, -590), (x, -700)], 10)
    c.move_to(-150, -696)
    c.curve_to(-100, -800, 60, -800, 110, -696)
    c.close_path()
    c.fill()
    c.restore()


def _serpent(c: cairo.Context, t: float, u: float) -> None:
    for y, w in ((-50, 330), (-130, 270), (-206, 206)):
        rounded(c, -w, y - 40, w * 2, 86, 43)
        c.fill()
    for k in (-2, 2, -1, 1, 0):  # hoods
        sway = 12 * math.sin(t * 1.8 + k)
        x, y = k * 128 + sway, -640 + abs(k) * 76
        limb(c, [(k * 36, -220), (k * 90, -400), (x, y + 60)], 84, 62)
        c.move_to(x, y + 130)
        c.curve_to(x - 104, y + 60, x - 92, y - 60, x, y - 84)
        c.curve_to(x + 92, y - 60, x + 104, y + 60, x, y + 130)
        c.fill()
    _erase(c)
    for k in range(-2, 3):
        x, y = k * 128 + 12 * math.sin(t * 1.8 + k), -640 + abs(k) * 76
        disc(c, x - 20, y - 26, 8)
        disc(c, x + 20, y - 26, 8)


def _bridge(c: cairo.Context, t: float, u: float) -> None:
    built = .35 + .65 * min(1, u * 1.4)
    rng = random.Random(2)
    x = -640.0
    while x < -640 + 1280 * built:
        w = rng.uniform(56, 104)
        y = -120 + 34 * math.sin((x + 640) / 1280 * math.pi) * -1 + rng.uniform(-9, 9)
        rounded(c, x, y, w - 5, 190, 18)
        c.fill()
        if x + 640 < 1280 * built - 150 and rng.random() < .75:  # the army crossing
            bob = 6 * math.sin(t * 5 + x)
            disc(c, x + w / 2, y - 88 + bob, 19)
            rounded(c, x + w / 2 - 22, y - 68 + bob, 44, 74, 18)
            c.fill()
            if rng.random() < .5:
                stroke(c, [(x + w / 2 + 22, y - 10), (x + w / 2 + 22, y - 180 + bob)], 5)
        x += w


def _hut(c: cairo.Context, t: float, u: float) -> None:
    c.rectangle(-210, -290, 420, 290)
    c.fill()
    c.move_to(-320, -262)
    c.curve_to(-180, -350, -80, -480, 0, -600)
    c.curve_to(80, -480, 180, -350, 320, -262)
    c.close_path()
    c.fill()
    _erase(c)
    rounded(c, -66, -200, 132, 202, 60)
    c.fill()
    for k in range(1, 6):
        c.set_line_width(5)
        c.move_to(-300 + k * 50, -262 - k * 56)
        c.line_to(300 - k * 50, -262 - k * 56)
        c.stroke()


def _bow(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(0, -400 + 14 * math.sin(t * 1.5))
    c.rotate(-.32)
    c.set_line_width(34)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.move_to(-60, -390)
    c.curve_to(40, -330, 170, -190, 110, 0)
    c.curve_to(170, 190, 40, 330, -60, 390)
    c.stroke()
    rounded(c, 84, -70, 52, 140, 20)
    c.fill()
    stroke(c, [(-60, -390), (-60, 390)], 6)
    stroke(c, [(-110, 0), (290, 0)], 13)
    polygon(c, [(280, -34), (366, 0), (280, 34)])
    for k in range(3):
        polygon(c, [(-116 + k * 26, 0), (-150 + k * 26, -34), (-128 + k * 26, -34), (-94 + k * 26, 0),
                    (-128 + k * 26, 34), (-150 + k * 26, 34)])
    c.restore()


def _trident(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(0, 10 * math.sin(t * 1.5))
    stroke(c, [(0, -10), (0, -640)], 24)
    polygon(c, [(-30, -600), (0, -850), (30, -600)])
    for side in (-1, 1):
        c.move_to(0, -570)
        c.curve_to(side * 130, -570, side * 170, -650, side * 128, -800)
        c.curve_to(side * 110, -690, side * 90, -640, 0, -626)
        c.fill()
    rounded(c, -46, -600, 92, 34, 14)
    c.fill()
    polygon(c, [(-74, -480), (74, -480), (12, -420), (74, -360), (-74, -360), (-12, -420)])  # damaru drum
    limb(c, [(14, -420), (90 + 12 * math.sin(t * 4), -350)], 8, 8)
    c.restore()


def _cradle(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.rotate(.05 * math.sin(t * 1.8))
    c.move_to(-280, -280)
    c.curve_to(-250, -90, 250, -90, 280, -280)
    c.curve_to(150, -240, -150, -240, -280, -280)
    c.fill()
    disc(c, -110, -294, 54)
    c.move_to(-90, -262)
    c.curve_to(0, -340, 160, -330, 220, -262)
    c.fill()
    for side in (-1, 1):
        stroke(c, [(side * 270, -280), (0, -760)], 7)
    c.restore()
    c.move_to(-260, -30)
    c.curve_to(-120, 14, 120, 14, 260, -30)
    c.set_line_width(24)
    c.stroke()
    for side in (-1, 1):
        stroke(c, [(side * 170, -14), (side * 130, -140)], 20)
    for k in range(8):  # guiding star
        a, r = k * math.pi / 4, (70 if k % 2 == 0 else 34) * (1 + .12 * math.sin(t * 3))
        limb(c, [(0, -800), (r * math.cos(a), -800 + r * math.sin(a))], 16, 2)


def _lamp(c: cairo.Context, t: float, u: float) -> None:
    c.move_to(-230, -190)
    c.curve_to(-190, -30, 190, -30, 230, -190)
    c.curve_to(262, -206, 300, -214, 320, -240)
    c.curve_to(240, -236, -160, -236, -230, -190)
    c.fill()
    polygon(c, [(-60, -70), (60, -70), (110, -4), (-110, -4)])
    lick = 22 * math.sin(t * 6)
    c.move_to(-54, -230)
    c.curve_to(-110, -350, -20 + lick, -420, 10 + lick, -560)
    c.curve_to(50 + lick, -430, 110, -350, 54, -230)
    c.close_path()
    c.fill()


def _erase(c: cairo.Context) -> None:
    c.set_operator(cairo.OPERATOR_DEST_OUT)


def _draw(c: cairo.Context) -> None:
    c.set_operator(cairo.OPERATOR_OVER)


def _code_lines(c: cairo.Context, t: float, x: float, y: float, w: float, rows: int, gap: float) -> None:
    """Lines of code typing themselves in, over and over."""
    rng, shown = random.Random(9), (t * 9) % (rows * 5 + 12)
    for row in range(rows):
        left = x + rng.choice((0, 1, 1, 2)) * gap
        for word in range(5):
            size = rng.uniform(.09, .2) * w
            if left + size > x + w or row * 5 + word > shown:
                break
            rounded(c, left, y + row * gap, size, gap * .42, gap * .2)
            c.fill()
            left += size + gap * .4


def _laptop(c: cairo.Context, t: float, u: float) -> None:
    rounded(c, -330, -520, 660, 430, 26)
    c.fill()
    polygon(c, [(-350, -78), (350, -78), (440, -8), (-440, -8)])
    rounded(c, -440, -14, 880, 24, 12)
    c.fill()
    _erase(c)
    rounded(c, -300, -490, 600, 370, 10)
    c.fill()
    _draw(c)
    _code_lines(c, t, -270, -458, 540, 7, 46)


def _code(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(0, 14 * math.sin(t * 1.5))
    rounded(c, -370, -690, 740, 580, 30)
    c.fill()
    _erase(c)
    rounded(c, -344, -604, 688, 468, 12)
    c.fill()
    for k in range(3):
        disc(c, -320 + k * 44, -647, 13)
    _draw(c)
    _code_lines(c, t, -310, -570, 620, 9, 48)
    c.restore()


def _server(c: cairo.Context, t: float, u: float) -> None:
    rounded(c, -210, -720, 420, 720, 22)
    c.fill()
    _erase(c)
    for row in range(6):
        y = -686 + row * 112
        rounded(c, -180, y, 360, 88, 10)
        c.fill()
    _draw(c)
    for row in range(6):
        y = -686 + row * 112
        for k in range(3):
            if math.sin(t * (4 + k) + row * 2.3 + k) > -.3:
                disc(c, -146 + k * 38, y + 44, 11)
        for k in range(5):
            c.rectangle(10 + k * 32, y + 22, 14, 44)
        c.fill()


def _robot(c: cairo.Context, t: float, u: float) -> None:
    bob = 10 * math.sin(t * 2)
    limb(c, [(-70, -200), (-74, -10)], 56, 60)
    limb(c, [(70, -200), (74, -10)], 56, 60)
    c.save()
    c.translate(0, bob)
    rounded(c, -150, -460, 300, 290, 50)
    c.fill()
    wave = math.sin(t * 5) * 34
    limb(c, [(140, -400), (250, -450), (290 + wave, -600)], 46, 38)
    disc(c, 290 + wave, -618, 34)
    limb(c, [(-140, -400), (-220, -310), (-200, -200)], 46, 38)
    disc(c, -198, -186, 34)
    stroke(c, [(0, -480), (0, -450)], 60)
    rounded(c, -170, -730, 340, 250, 70)
    c.fill()
    stroke(c, [(0, -730), (0, -800)], 12)
    disc(c, 0, -812, 22)
    _erase(c)
    blink = 6 if t % 2.7 > 2.55 else 36
    for x in (-72, 72):
        c.save()
        c.translate(x, -622)
        c.scale(1, blink / 36)
        disc(c, 0, 0, 36)
        c.restore()
    rounded(c, -60, -550, 120, 16, 8)
    c.fill()
    disc(c, 0, -330, 34 + 8 * math.sin(t * 4))
    c.restore()


def _chip(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(0, -400 + 12 * math.sin(t * 1.5))
    for k in range(7):
        d = -192 + k * 64
        for x, y, w, h in ((d - 11, -330, 22, 90), (d - 11, 240, 22, 90), (-330, d - 11, 90, 22), (240, d - 11, 90, 22)):
            rounded(c, x, y, w, h, 8)
            c.fill()
    rounded(c, -255, -255, 510, 510, 34)
    c.fill()
    _erase(c)
    for k in range(3):
        c.set_line_width(9)
        size = 70 + ((t * .5 + k / 3) % 1) * 150
        rounded(c, -size, -size, size * 2, size * 2, 20)
        c.stroke()
    rounded(c, -58, -58, 116, 116, 16)
    c.fill()
    c.restore()


def _cloud(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(14 * math.sin(t * .9), -470)
    for x, y, r in ((-190, 30, 120), (-60, -70, 165), (120, -40, 145), (230, 50, 100)):
        disc(c, x, y, r)
    rounded(c, -300, 20, 625, 130, 65)
    c.fill()
    for k, x in enumerate((-150, 10, 170)):
        up = 1 if k % 2 else -1
        y = 240 + up * 26 * ((t * 1.4) % 1)
        stroke(c, [(x, y - 50), (x, y + 60)], 20)
        tip = y - 70 if up < 0 else y + 80
        polygon(c, [(x - 42, tip - up * 50), (x + 42, tip - up * 50), (x, tip)])
    c.restore()


def _network(c: cairo.Context, t: float, u: float) -> None:
    layers = [[(-300, -620 + k * 170) for k in range(4)], [(0, -700 + k * 165) for k in range(5)],
              [(300, -540 + k * 180) for k in range(3)]]
    for left, right in zip(layers, layers[1:]):
        for i, a in enumerate(left):
            for j, b in enumerate(right):
                stroke(c, [a, b], 5)
                if (i + j + int(t * 2)) % 3 == 0:
                    v = (t * 2) % 1
                    disc(c, a[0] + (b[0] - a[0]) * v, a[1] + (b[1] - a[1]) * v, 13)
    for k, node in enumerate(n for layer in layers for n in layer):
        disc(c, *node, 40 + 6 * math.sin(t * 3 + k))


def _database(c: cairo.Context, t: float, u: float) -> None:
    c.save()
    c.translate(0, -110)
    for k in range(3):
        y = -k * 190 + 7 * math.sin(t * 2.2 + k)
        c.save()
        c.translate(0, y)
        c.save()
        c.scale(1, .3)
        disc(c, 0, 120, 250)
        c.restore()
        c.rectangle(-250, -110, 500, 146)
        c.fill()
        c.save()
        c.scale(1, .3)
        disc(c, 0, -366, 250)
        _erase(c)
        c.set_line_width(12)
        c.arc(0, -366, 226, 0, math.tau)
        c.stroke()
        c.restore()
        disc(c, 178, -4, 15 if int(t * 3 + k) % 3 else 7)
        c.restore()
    c.restore()


def _lock(c: cairo.Context, t: float, u: float) -> None:
    lift = 70 * max(0, 1 - u * 2.5)
    c.set_line_width(56)
    c.arc(0, -500 - lift, 140, math.pi, 0)
    c.stroke()
    for x, bottom in ((-140, -330), (140, -330 - lift)):
        stroke(c, [(x, -500 - lift), (x, bottom)], 56)
    rounded(c, -240, -390, 480, 380, 46)
    c.fill()
    _erase(c)
    disc(c, 0, -226, 46)
    polygon(c, [(-20, -214), (20, -214), (34, -104), (-34, -104)])


def _loop(c: cairo.Context, t: float, u: float) -> None:
    """An endless figure-of-eight with work moving round it."""
    def at(a: float) -> Point:
        d = 1 + math.sin(a) ** 2
        return 370 * math.cos(a) / d, -390 + 520 * math.sin(a) * math.cos(a) / d

    stroke(c, [at(k / 120 * math.tau) for k in range(121)], 78)
    _erase(c)
    for k in range(5):
        x, y = at(t * 1.1 + k * math.tau / 5)
        disc(c, x, y, 23)


SUBJECT_ART: dict[str, Callable[[cairo.Context, float, float], None]] = {
    "archer": _archer, "warrior": _warrior, "sage": _sage, "king": _king, "mountain_bearer": _mountain_bearer,
    "army": _army, "crowd": _crowd, "ship": _ship, "book": _book, "sword": _sword, "crown": _crown, "lotus": _lotus,
    "clock": _clock, "controller": _controller, "clapperboard": _clapperboard, "television": _television, "eye": _eye,
    "flame": _flame, "magnifier": _magnifier, "lightning": _lightning, "letter": _letter, "cubes": _cubes,
    "laptop": _laptop, "code": _code, "server": _server, "robot": _robot, "chip": _chip, "cloud": _cloud,
    "princess": _princess, "ten_headed_king": _ten_headed_king, "monkey_warrior": _monkey_warrior, "demon": _demon,
    "flute_player": _flute_player, "archer_resting": _archer_resting, "chariot": _chariot, "deer": _deer, "eagle": _eagle,
    "elephant": _elephant, "serpent": _serpent, "bridge": _bridge, "hut": _hut, "bow": _bow, "trident": _trident,
    "cradle": _cradle, "lamp": _lamp,
    "network": _network, "database": _database, "lock": _lock, "loop": _loop,
}
GLOWING = {"flame", "lightning"}


def subject(ctx: cairo.Context, name: str, p: Palette, t: float, u: float) -> None:
    """Draws the subject at (0, 0) = centre of the ground line, with a rim of light behind the silhouette."""
    if name == "none":
        return
    ctx.push_group()
    ctx.set_source_rgb(1, 1, 1)
    SUBJECT_ART[name](ctx, t, u)
    mask = ctx.pop_group()
    if name in GLOWING:
        glow(ctx, 0, -300, 620, p.accent, .5)
        ctx.set_source_rgb(*p.light)
        ctx.mask(mask)
        return
    for dx, dy, alpha in ((7, -5, .95), (-5, -4, .45)):
        ctx.save()
        ctx.set_source_rgba(*p.accent, alpha)
        mask.set_matrix(_shifted(mask.get_matrix(), -dx, -dy))
        ctx.mask(mask)
        mask.set_matrix(_shifted(mask.get_matrix(), dx, dy))
        ctx.restore()
    ctx.set_source_rgb(*p.ink)
    ctx.mask(mask)


def _shifted(m: cairo.Matrix, dx: float, dy: float) -> cairo.Matrix:
    return cairo.Matrix(1, 0, 0, 1, dx, dy) * m
