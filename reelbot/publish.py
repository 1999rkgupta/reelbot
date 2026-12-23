"""Publishes through the official Instagram API (Instagram Login). Never asks for the account password."""
from __future__ import annotations

import logging
import os
import subprocess
import time
import uuid
from pathlib import Path

from .http import ApiError, request_json

log = logging.getLogger(__name__)
HOST = "https://graph.instagram.com"


def _git(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(["git", *args], input=stdin, check=True, capture_output=True, text=True).stdout.strip()


def host_video(video: Path) -> str:
    """Instagram downloads the file from a public URL, so it goes on a throwaway branch holding only the latest reel."""
    name = f"{uuid.uuid4().hex}.mp4"
    blob = _git("hash-object", "-w", str(video))
    tree = _git("mktree", stdin=f"100644 blob {blob}\t{name}\n")
    commit = _git("-c", "user.name=reelbot", "-c", "user.email=reelbot@users.noreply.github.com",
                  "commit-tree", tree, "-m", "Latest reel")
    _git("push", "-qf", "origin", f"{commit}:refs/heads/media")
    return f"https://raw.githubusercontent.com/{os.environ['GITHUB_REPOSITORY']}/{commit}/{name}"


class Instagram:
    def __init__(self, token: str, version: str) -> None:
        self._headers = {"Authorization": f"Bearer {token}"}
        self._base = f"{HOST}/{version}"

    @classmethod
    def from_env(cls, version: str) -> Instagram | None:
        token = os.environ.get("IG_ACCESS_TOKEN")
        return cls(token, version) if token else None

    def _call(self, method: str, path: str, attempts: int = 4, **kwargs: object) -> dict:
        return request_json(method, f"{self._base}/{path}", service="Instagram", headers=self._headers, attempts=attempts, **kwargs)

    def publish_reel(self, video_url: str, caption: str) -> str:
        me = self._call("GET", "me", params={"fields": "user_id,username"})
        user = me["user_id"]
        container = self._call("POST", f"{user}/media", json={
            "media_type": "REELS", "video_url": video_url, "caption": caption, "share_to_feed": True, "is_ai_generated": True,
        })["id"]
        self._wait(container)
        # Not retried: a timeout here may still have published, and a retry could post twice.
        media_id = self._call("POST", f"{user}/media_publish", attempts=1, json={"creation_id": container})["id"]
        log.info("Published to @%s (media %s)", me.get("username", "?"), media_id)
        return media_id

    def _wait(self, container: str) -> None:
        for _ in range(20):
            time.sleep(30)
            status = self._call("GET", container, params={"fields": "status_code"}).get("status_code")
            if status == "FINISHED":
                return
            if status in ("ERROR", "EXPIRED"):
                raise ApiError(f"Instagram could not process the video ({status})")
        raise ApiError("Instagram took too long to process the video")
