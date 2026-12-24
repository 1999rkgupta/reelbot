"""Optional AI-painted backgrounds from Cloudflare Workers AI. Without keys, the built-in artwork is used."""
from __future__ import annotations

import base64
import binascii
import io
import logging
import os
from pathlib import Path

from PIL import Image

from .http import ApiError, request_json
from .models import Scene

log = logging.getLogger(__name__)
MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
STYLE = ("Cinematic painterly illustration, dramatic light, rich colour, vertical composition, main subject in the upper half, "
         "dignified and respectful, figures seen from a distance, from behind or in silhouette, no close-up faces, correct anatomy, "
         "original design, no text, no logos, no watermark. ")


def paint_scenes(scenes: list[Scene], work: Path) -> list[Path | None]:
    account, token = os.environ.get("CLOUDFLARE_ACCOUNT_ID"), os.environ.get("CLOUDFLARE_API_TOKEN")
    if not (account and token):
        return [None] * len(scenes)
    paths: list[Path | None] = []
    for i, scene in enumerate(scenes):
        try:
            paths.append(_paint(account, token, STYLE + (scene.image_prompt or scene.text), work / f"image{i:02}.png"))
        except (ApiError, KeyError, TypeError, binascii.Error, OSError) as exc:
            log.warning("AI images stopped at scene %d (%s); using built-in artwork for the whole reel", i + 1, exc)
            return [None] * len(scenes)  # one consistent look per reel
    return paths


def _paint(account: str, token: str, prompt: str, path: Path) -> Path:
    fields = {"prompt": prompt, "width": "768", "height": "1344"}
    body = request_json(
        "POST", f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}", service="Cloudflare images",
        headers={"Authorization": f"Bearer {token}"}, files={k: (None, v) for k, v in fields.items()},
    )
    with Image.open(io.BytesIO(base64.b64decode(body["result"]["image"]))) as image:
        image.convert("RGB").save(path)
    return path
