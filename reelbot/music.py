"""Original background score, synthesised from scratch, so there is nothing to license."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from .voice import RATE

ROOTS = {"ember": 73.42, "night": 65.41, "dawn": 82.41, "mystic": 69.30, "storm": 61.74, "gold": 77.78}
SCALES = {"ember": (0, 1, 5, 7), "night": (0, 3, 7, 10), "dawn": (0, 4, 7, 9), "mystic": (0, 1, 6, 7),
          "storm": (0, 3, 6, 7), "gold": (0, 4, 7, 11)}


def _pluck(freq: float, seconds: float) -> np.ndarray:
    t = np.arange(int(RATE * seconds)) / RATE
    tone = sum(np.sin(2 * np.pi * freq * k * t) * np.exp(-t * (1.1 + 0.7 * k)) / k ** 0.8 for k in range(1, 9))
    return tone * np.minimum(t * 400, 1)


def _drum() -> np.ndarray:
    t = np.arange(int(RATE * 0.9)) / RATE
    return np.sin(2 * np.pi * (48 * t + 9 * (1 - np.exp(-t * 18)) / 1.8)) * np.exp(-t * 5.5)


def _add(track: np.ndarray, clip: np.ndarray, at: float, gain: float) -> None:
    start = int(at * RATE)
    if 0 <= start < track.size:
        end = min(track.size, start + clip.size)
        track[start:end] += clip[:end - start] * gain


def compose(mood: str, seconds: float, cuts: list[float], seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    root, scale = ROOTS[mood], SCALES[mood]
    track = np.zeros(n)
    for semis, gain in ((0, .5), (7, .26), (12, .2), (12 + scale[1], .1)):
        freq = root * 2 ** (semis / 12)
        swell = 0.7 + 0.3 * np.sin(2 * np.pi * t / rng.uniform(7, 12) + rng.uniform(0, 6))
        for detune in (0.997, 1.003):
            track += gain * swell * sum(np.sin(2 * np.pi * freq * detune * k * t) / k ** 1.9 for k in (1, 2, 3, 4)) / 2
    beat, drum = 0.64, _drum()
    for i in range(int(seconds / beat)):
        note = root * 4 * 2 ** (int(rng.choice(scale)) / 12)
        if i % 2 == 0 or rng.random() < 0.35:
            _add(track, _pluck(note, 2.2), i * beat, 0.10)
        if i % 4 == 0 or i % 8 == 3:
            _add(track, drum, i * beat, 0.75)
    whoosh_t = np.linspace(0, 1, int(RATE * 0.5))
    for cut in cuts:
        noise = np.convolve(rng.standard_normal(whoosh_t.size), np.ones(12) / 12, "same")
        _add(track, noise * np.sin(np.pi * whoosh_t) ** 3, cut - 0.25, 0.8)
        _add(track, drum, cut, 0.9)
    fade = np.minimum(1, np.minimum(t / 0.4, (seconds - t) / 1.5))
    return track / np.abs(track).max() * fade


def mix(voices: list[np.ndarray], starts: list[float], seconds: float, mood: str, seed: int, path: Path) -> None:
    speech = np.zeros(int(seconds * RATE))
    for clip, start in zip(voices, starts, strict=True):
        _add(speech, clip, start, 1.0)
    active = (np.abs(speech) > 0.02).astype(float)
    window = int(RATE * 0.25)
    level = np.cumsum(np.concatenate([np.zeros(window), active]))
    duck = np.clip((level[window:] - level[:-window]) / window * 3, 0, 1)
    score = compose(mood, seconds, starts[1:], seed) * (0.34 - 0.20 * duck)
    out = np.clip(speech * 0.8 + score, -1, 1)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((out * 32767).astype("<i2").tobytes())
