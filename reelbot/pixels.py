"""Small helpers shared by everything that draws text or pictures."""
from __future__ import annotations

import cairocffi as cairo
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def to_cairo(image: Image.Image) -> cairo.ImageSurface:
    pixels = np.asarray(image.convert("RGBA"), np.uint16)
    alpha = pixels[..., 3:4]
    data = np.concatenate([pixels[..., 2::-1] * alpha // 255, alpha], 2).astype(np.uint8).copy()
    return cairo.ImageSurface.create_for_data(
        memoryview(data.reshape(-1)), cairo.FORMAT_ARGB32, image.width, image.height, image.width * 4)


def wrap(draw: ImageDraw.ImageDraw, words: tuple[str, ...], font: ImageFont.FreeTypeFont, width: int) -> list[list[int]]:
    """Word indexes for each line."""
    space, lines, used = draw.textlength(" ", font), [[]], 0.0
    for i, word in enumerate(words):
        size = draw.textlength(word, font)
        if lines[-1] and used + size > width:
            lines.append([])
            used = 0
        lines[-1].append(i)
        used += size + space
    return lines
