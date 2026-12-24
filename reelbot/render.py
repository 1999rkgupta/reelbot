"""Turns a script into a 1080x1920 H.264 reel."""
from __future__ import annotations

import math
import random
import re
import subprocess
import zlib
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cairocffi as cairo
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import art
from .diagrams import Diagram
from .models import FIGURES, Scene, Script
from .music import mix
from .pixels import to_cairo, wrap
from .voice import RATE

FPS = 30
FONTS = Path(__file__).parent.parent / "fonts"
CAPTION_FONT, TITLE_FONT = str(FONTS / "Mukta_800ExtraBold.ttf"), str(FONTS / "RozhaOne_400Regular.ttf")
LEAD, GAP, OUTRO = 0.25, 0.28, 1.6
CAPTION_Y = 1330
WIDE = {"eagle": .56, "elephant": .54, "serpent": .6, "ten_headed_king": .7, "demon": .72}  # size when two share a scene


@dataclass(frozen=True)
class Cue:
    words: tuple[str, ...]
    starts: tuple[float, ...]
    end: float


@dataclass(frozen=True)
class SceneJob:
    scene: Scene
    index: int
    frames: int
    cues: tuple[Cue, ...]
    seed: int
    title: str
    handle: str
    image: Path | None
    last: bool
    path: Path


def make_cues(text: str, lead: float, speech: float) -> tuple[Cue, ...]:
    """Splits narration into short captions, timing each word by its length and the pauses after it."""
    words = text.split()
    weights = [len(w) + 2 + (7 if re.search(r"[.!?…।]$", w) else 4 if re.search(r"[,;:—]$", w) else 0) for w in words]
    weights[-1] = len(words[-1]) + 2
    scale, clock, starts = speech / sum(weights), lead, []
    for weight in weights:
        starts.append(clock)
        clock += weight * scale
    groups: list[list[int]] = [[]]
    for i, word in enumerate(words):
        if groups[-1] and (len(groups[-1]) == 4 or sum(len(words[j]) + 1 for j in groups[-1]) + len(word) > 24):
            groups.append([])
        groups[-1].append(i)
        if re.search(r"[.!?…।,;:—]$", word) and i < len(words) - 1:
            groups.append([])
    groups = [g for g in groups if g]
    ends = [starts[g[0]] for g in groups[1:]] + [clock + .2]
    return tuple(Cue(tuple(words[i] for i in g), tuple(starts[i] for i in g), end) for g, end in zip(groups, ends))


@lru_cache(maxsize=64)
def _text(words: tuple[str, ...], active: int, accent: tuple[int, int, int], font_path: str, size: int,
          leading: float) -> cairo.ImageSurface:
    width = 920
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    font = ImageFont.truetype(font_path, size)
    while (max(probe.textlength(w, font) for w in words) > width or len(wrap(probe, words, font, width)) > 3) and size > 30:
        size -= 4
        font = ImageFont.truetype(font_path, size)
    lines = wrap(probe, words, font, width)
    step = int(size * leading)
    canvas = Image.new("RGBA", (1000, step * len(lines) + size))
    draw, space = ImageDraw.Draw(canvas), probe.textlength(" ", font)
    for row, line in enumerate(lines):
        x = (1000 - sum(probe.textlength(words[i], font) for i in line) - space * (len(line) - 1)) / 2
        for i in line:
            draw.text((x, 20 + row * step), words[i], font=font, fill=(*(accent if i == active else (255, 255, 255)), 255),
                      stroke_width=max(4, size // 12), stroke_fill=(8, 6, 14, 255))
            x += probe.textlength(words[i], font) + space
    return to_cairo(canvas)


@lru_cache(maxsize=8)
def _plate(text: str, accent: tuple[int, int, int]) -> cairo.ImageSurface:
    font = ImageFont.truetype(CAPTION_FONT, 58)
    width = round(font.getlength(text)) + 84
    canvas = Image.new("RGBA", (width, 100))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((2, 2, width - 3, 97), 48, fill=(10, 7, 18, 215), outline=(*accent, 255), width=4)
    draw.text((42, 9), text, font=font, fill=(*accent, 255))
    return to_cairo(canvas)


def _paint_text(ctx: cairo.Context, image: cairo.ImageSurface, y: float, alpha: float = 1, scale: float = 1) -> None:
    w, h = image.get_width(), image.get_height()
    ctx.save()
    ctx.translate(art.W / 2, y + h / 2)
    ctx.scale(scale, scale)
    ctx.set_source_surface(image, -w / 2, -h / 2)
    ctx.paint_with_alpha(alpha)
    ctx.restore()


def _ease(x: float) -> float:
    x = min(max(x, 0), 1)
    return 1 - (1 - x) ** 3


class ScenePainter:
    def __init__(self, job: SceneJob) -> None:
        self.job, rng = job, random.Random(job.seed)
        self.palette = art.Palette(job.scene.mood)
        self.accent = tuple(round(c * 255) for c in self.palette.accent)
        self.direction = 1 if job.index % 2 else -1
        self.sun = (art.W / 2 + rng.choice((-1, 1)) * rng.uniform(90, 230), rng.uniform(560, 700))
        self.particles = [(rng.uniform(0, art.W), rng.uniform(0, art.H), rng.uniform(1.5, 5.5), rng.uniform(25, 95),
                           rng.uniform(0, 6)) for _ in range(55)]
        self.photo = self._load(job.image) if job.image else None
        self.diagram = None
        if self.photo is None and job.scene.visual:
            top = 590 if job.index == 0 else 250  # the first scene also carries the title
            self.diagram = Diagram(job.scene.visual, self.palette, job.frames / FPS, top, CAPTION_Y - 50)
            self.layers = [(art.sky(self.palette, "library", rng, self.sun), .15), (art.far_layer(self.palette, "circuit", rng), .5)]
        elif self.photo is None:
            name = job.scene.backdrop
            self.layers = [(art.sky(self.palette, name, rng, self.sun), .15), (art.far_layer(self.palette, name, rng), .4),
                           (art.mid_layer(self.palette, name, rng), .7)]
            self.ground = art.ground_layer(self.palette, name, rng)
        self.shade = self._shade()

    @staticmethod
    def _load(path: Path) -> cairo.ImageSurface:
        with Image.open(path) as image:
            scale = max(art.LW / image.width, art.LH / image.height)
            resized = image.convert("RGB").resize((math.ceil(image.width * scale), math.ceil(image.height * scale)),
                                                 Image.Resampling.LANCZOS)
        left, top = (resized.width - art.LW) // 2, (resized.height - art.LH) // 2
        return to_cairo(resized.crop((left, top, left + art.LW, top + art.LH)))

    def _shade(self) -> cairo.LinearGradient:
        """Darkens the top and bottom so text is always readable."""
        g = cairo.LinearGradient(0, 0, 0, art.H)
        strength = .75 if self.photo else .35
        for stop, alpha in ((0, .5), (.3, 0), (.6, 0), (.74, strength), (1, .85)):
            g.add_color_stop_rgba(stop, .02, .01, .04, alpha)
        return g

    def frame(self, ctx: cairo.Context, n: int) -> None:
        t, u = n / FPS, n / max(self.job.frames - 1, 1)
        pan = self.direction * (u - .5) * 2
        if self.photo:
            self._layer(ctx, self.photo, 1.02 + .12 * u, pan * 45)
        elif self.diagram:
            for layer, depth in self.layers:
                self._layer(ctx, layer, 1 + .1 * u * depth, pan * 50 * depth)
            ctx.set_source_rgba(*self.palette.ink, .5)
            ctx.paint()
            ctx.set_source(self.shade)
            ctx.paint()
            self.diagram.frame(ctx, t)
        else:
            for layer, depth in self.layers:
                self._layer(ctx, layer, 1 + .1 * u * depth, pan * 50 * depth)
            if self.job.scene.backdrop in ("ocean", "river"):
                self._layer(ctx, self.ground, 1, 0)
                self._waves(ctx, t)
            ctx.save()
            ctx.translate(art.W / 2 + pan * 40, art.GROUND + 6)
            ctx.scale(.95 + .1 * u, .95 + .1 * u)
            self._characters(ctx, t, u)
            ctx.restore()
            if self.job.scene.backdrop not in ("ocean", "river"):
                self._layer(ctx, self.ground, 1 + .1 * u, pan * 55)
        if not self.diagram:
            self._particles(ctx, t)
            ctx.set_source(self.shade)
            ctx.paint()
        self._titles(ctx, t)
        self._caption(ctx, t)
        self._tag(ctx, t)
        self._cut(ctx, n)

    def _characters(self, ctx: cairo.Context, t: float, u: float) -> None:
        subject, partner = self.job.scene.subject, self.job.scene.partner
        if partner == "none" or subject not in FIGURES:
            art.subject(ctx, subject, self.palette, t, u)
            return
        for name, side, delay in ((subject, -1, 0), (partner, 1, .8)):
            ctx.save()
            ctx.translate(side * (290 - 40 * _ease(t / .8)), 0)
            size = WIDE.get(name, .74)
            ctx.scale(-side * size, size)  # both are drawn facing right, so the one on the right is mirrored
            art.subject(ctx, name, self.palette, t + delay, u)
            ctx.restore()

    @staticmethod
    def _layer(ctx: cairo.Context, layer: cairo.ImageSurface, zoom: float, dx: float) -> None:
        ctx.save()
        ctx.translate(art.W / 2 + dx, art.GROUND * .75)
        ctx.scale(zoom, zoom)
        ctx.set_source_surface(layer, -art.W / 2 - art.PAD, -art.GROUND * .75 - art.PAD)
        ctx.get_source().set_filter(cairo.FILTER_BILINEAR)
        ctx.paint()
        ctx.restore()

    def _waves(self, ctx: cairo.Context, t: float) -> None:
        rng = random.Random(self.job.seed)
        for i in range(60):
            y = art.GROUND - 50 + (i / 60) ** 1.6 * 560
            near = (y - art.GROUND + 60) / 600
            x = self.sun[0] + rng.gauss(0, 130 + 330 * near) + 24 * math.sin(t * 1.4 + i)
            ctx.set_source_rgba(*self.palette.light, .42 * (.5 + .5 * math.sin(t * 2.4 + i * 2.1)) + .05)
            art.stroke(ctx, [(x - 22 - 60 * near, y), (x + 22 + 60 * near, y)], 3 + 5 * near)

    def _particles(self, ctx: cairo.Context, t: float) -> None:
        rain = self.job.scene.mood == "storm"
        for x, y, size, speed, phase in self.particles:
            if rain:
                y = (y + t * speed * 26) % (art.H + 80) - 40
                x = (x - t * speed * 4) % art.W
                ctx.set_source_rgba(*self.palette.light, .3)
                art.stroke(ctx, [(x, y), (x - 8, y + 46)], 2)
            else:
                y = (y - t * speed) % art.H
                x += 26 * math.sin(t * .9 + phase)
                ctx.set_source_rgba(*self.palette.accent, .28 + .28 * math.sin(t * 2.3 + phase))
                art.disc(ctx, x, y, size)

    def _titles(self, ctx: cairo.Context, t: float) -> None:
        job = self.job
        if job.index == 0:
            image = _text(tuple(job.title.split()), -1, self.accent, TITLE_FONT, 128, 1.08)
            _paint_text(ctx, image, 250 + 40 * (1 - _ease(t / .4)), 1, .9 + .1 * _ease(t / .4))
        if job.last:
            appear = t - (job.frames / FPS - OUTRO) - .25  # after the last caption has gone
            if appear > 0:
                image = _text((job.handle,), 0, self.accent, CAPTION_FONT, 76, 1.2)
                _paint_text(ctx, image, CAPTION_Y, _ease(appear / .4))

    def _caption(self, ctx: cairo.Context, t: float) -> None:
        for cue in self.job.cues:
            if cue.starts[0] <= t < cue.end:
                active = sum(s <= t for s in cue.starts) - 1
                pop = .86 + .14 * _ease((t - cue.starts[0]) / .13)
                _paint_text(ctx, _text(cue.words, active, self.accent, CAPTION_FONT, 92, 1.12), CAPTION_Y, 1, pop)
                return

    def _tag(self, ctx: cairo.Context, t: float) -> None:
        """Name of the person or place, on a small plate near the top."""
        if not self.job.scene.tag or self.job.index == 0 or self.diagram:
            return
        image = _plate(self.job.scene.tag, self.accent)
        _paint_text(ctx, image, 236 - 24 * (1 - _ease((t - .2) / .35)), _ease((t - .2) / .35))

    def _cut(self, ctx: cairo.Context, n: int) -> None:
        """A short flash in and dip out hides the cut. The very first frame stays clean, as it is the cover."""
        remaining = self.job.frames - 1 - n
        if n < 5 and self.job.index:
            ctx.set_source_rgba(*self.palette.light, .7 * (1 - n / 5))
            ctx.paint()
        elif self.job.last and remaining < 12:
            ctx.set_source_rgba(0, 0, 0, 1 - remaining / 12)
            ctx.paint()


def _encode_scene(job: SceneJob) -> Path:
    painter = ScenePainter(job)
    canvas = cairo.ImageSurface(cairo.FORMAT_ARGB32, art.W, art.H)
    ctx = cairo.Context(canvas)
    temporary = job.path.with_suffix(".part.mp4")
    process = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{art.W}x{art.H}", "-r", str(FPS), "-i", "-",
         "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "19", "-maxrate", "12M", "-bufsize", "24M", "-g", "60", "-colorspace", "bt709", "-color_primaries", "bt709",
         "-color_trc", "bt709", "-video_track_timescale", "30000", str(temporary)],
        stdin=subprocess.PIPE)
    assert process.stdin is not None
    try:
        for n in range(job.frames):
            painter.frame(ctx, n)
            canvas.flush()
            process.stdin.write(canvas.get_data())
    finally:
        process.stdin.close()
        code = process.wait()
    if code:
        raise RuntimeError(f"ffmpeg failed on scene {job.index + 1}")
    return temporary.replace(job.path)


def plan(script: Script, voices: list[np.ndarray], images: list[Path | None], handle: str,
         work: Path) -> tuple[list[SceneJob], list[float]]:
    seed, clock, jobs, starts = zlib.crc32(script.topic.encode()), 0, [], []
    for i, (scene, voice) in enumerate(zip(script.scenes, voices, strict=True)):
        last, speech = i == len(voices) - 1, voice.size / RATE
        frames = math.ceil((LEAD + speech + (OUTRO if last else GAP)) * FPS)
        starts.append(clock / FPS + LEAD)
        jobs.append(SceneJob(scene, i, frames, make_cues(scene.text, LEAD, speech), seed + i, script.title, handle, images[i],
                             last, work / f"scene{i:02}.mp4"))
        clock += frames
    return jobs, starts


def render(script: Script, voices: list[np.ndarray], images: list[Path | None], handle: str, work: Path,
           output: Path) -> float:
    jobs, starts = plan(script, voices, images, handle, work)
    with ProcessPoolExecutor() as pool:
        files = list(pool.map(_encode_scene, jobs))
    seconds = sum(j.frames for j in jobs) / FPS
    mix(voices, starts, seconds, script.scenes[0].mood, jobs[0].seed, work / "audio.wav")
    (work / "scenes.txt").write_text("".join(f"file '{f.name}'\n" for f in files), "utf-8")
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-i", str(work / "scenes.txt"), "-i", str(work / "audio.wav"),
         "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "192k", "-ac", "2",
         "-ar", "48000", "-movflags", "+faststart", "-t", f"{seconds:.3f}", str(output)], check=True)
    return seconds
