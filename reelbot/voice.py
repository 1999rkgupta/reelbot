"""Free narration. Kokoro runs locally (Apache-2.0, no key, no quota)."""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

import numpy as np

RATE = 48_000
MODEL, VOICES = "kokoro-v1.0.onnx", "voices-v1.0.bin"
LANG = {"en": "en-us", "hi": "hi"}


def _resample(samples: np.ndarray, rate: int) -> np.ndarray:
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "-",
         "-f", "f32le", "-ar", str(RATE), "-"],
        input=samples.astype("<f4").tobytes(), capture_output=True, check=True,
    )
    return np.frombuffer(result.stdout, "<f4").copy()


def _trim(audio: np.ndarray) -> np.ndarray:
    loud = np.flatnonzero(np.abs(audio) > 0.01)
    if not loud.size:
        raise RuntimeError("the voice engine returned silence")
    pad = RATE // 50
    return audio[max(loud[0] - pad, 0):loud[-1] + pad]


def narrate(texts: list[str], language: str, config: dict, model_dir: Path) -> list[np.ndarray]:
    """One mono 48 kHz clip per scene, at an even peak level."""
    engine = os.environ.get("TTS_ENGINE", "kokoro")
    if engine == "kokoro":
        clips = _kokoro(texts, language, config, model_dir)
    elif engine == "pico":
        clips = [_pico(t) for t in texts]
    else:
        raise ValueError(f"unknown TTS_ENGINE: {engine}")
    return [c / np.abs(c).max() * 0.85 for c in map(_trim, clips)]


def _kokoro(texts: list[str], language: str, config: dict, model_dir: Path) -> list[np.ndarray]:
    from kokoro_onnx import Kokoro

    voice = config["voice"][language]
    lang = "en-gb" if voice.startswith("b") else LANG[language]
    engine = Kokoro(str(model_dir / MODEL), str(model_dir / VOICES))
    return [_resample(*engine.create(t, voice=voice, speed=config["voice"]["speed"], lang=lang)) for t in texts]


def _pico(text: str) -> np.ndarray:
    """Tiny offline voice, for testing the pipeline without the Kokoro model."""
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "v.wav"
        subprocess.run(["pico2wave", "-l", "en-GB", "-w", str(wav), "--", text], check=True)
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), "-f", "f32le", "-ac", "1", "-ar", str(RATE), "-"],
                             capture_output=True, check=True).stdout
    return np.frombuffer(raw, "<f4").copy()
