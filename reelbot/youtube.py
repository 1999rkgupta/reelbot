"""Publishes YouTube Shorts through Buffer.

YouTube locks uploads from unaudited API projects as private. Buffer is an approved app, so its uploads can be public.
"""
from __future__ import annotations

import base64
import logging
import os
import time
from pathlib import Path

from .http import ApiError, request_json
from .models import Script

log = logging.getLogger(__name__)
API, UPLOADS = "https://api.buffer.com", "https://uploads.buffer.com/uploads"

ORGANIZATIONS = "query { account { organizations { id } } }"
CHANNELS = "query($input: ChannelsInput!) { channels(input: $input) { id name service } }"
CREATE = """mutation($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess { post { id } }
    ... on MutationError { message }
  }
}"""
STATUS = "query($input: PostInput!) { post(input: $input) { status externalLink error { message } } }"


class YouTube:
    name = "youtube"

    def __init__(self, key: str) -> None:
        self._auth = {"Authorization": f"Bearer {key}"}

    @classmethod
    def from_env(cls) -> YouTube | None:
        key = os.environ.get("BUFFER_API_KEY")
        return cls(key) if key else None

    def _query(self, query: str, variables: dict | None = None, attempts: int = 4) -> dict:
        body = request_json("POST", API, service="Buffer", headers=self._auth, attempts=attempts,
                            json={"query": query, "variables": variables or {}})
        if body.get("errors"):
            raise ApiError(f"Buffer: {str(body['errors'][0].get('message', 'unknown error'))[:300]}")
        return body["data"]

    def _channel(self) -> tuple[str, str]:
        found = [(org["id"], channel["id"], channel["name"])
                 for org in self._query(ORGANIZATIONS)["account"]["organizations"]
                 for channel in self._query(CHANNELS, {"input": {"organizationId": org["id"]}})["channels"] if channel["service"] == "youtube"]
        if len(found) != 1:
            raise ApiError(f"Buffer must have exactly one YouTube channel connected; found {len(found)}")
        log.info("YouTube channel: %s", found[0][2])
        return found[0][:2]

    def _upload(self, video: Path, organization: str) -> str:
        def encode(value: str) -> str:
            return base64.b64encode(value.encode()).decode()

        data = video.read_bytes()
        asset = request_json("POST", UPLOADS, service="Buffer upload", timeout=300, data=data, headers={
            **self._auth, "Tus-Resumable": "1.0.0", "Content-Type": "application/offset+octet-stream",
            "Upload-Length": str(len(data)),
            "Upload-Metadata": f"filename {encode(video.name)},organizationId {encode(organization)}",
        })
        return asset["id"]

    def publish(self, video: Path, script: Script, category: str) -> str:
        organization, channel = self._channel()
        title = script.title.replace("<", "").replace(">", "")  # YouTube rejects angle brackets
        # Not retried: a timeout here may still have posted, and a retry could post twice.
        result = self._query(CREATE, attempts=1, variables={"input": {
            "channelId": channel, "text": script.full_caption(), "schedulingType": "automatic", "mode": "shareNow",
            "needsApproval": False, "aiAssisted": True, "assets": [{"video": {"id": self._upload(video, organization)}}],
            "metadata": {"youtube": {"title": title, "categoryId": category, "type": "short", "privacy": "public",
                                     "madeForKids": False, "isAiGenerated": True}},
        }})["createPost"]
        if "post" not in result:
            raise ApiError(f"Buffer: {str(result.get('message', 'post was refused'))[:300]}")
        return self._wait(result["post"]["id"])

    def _wait(self, post_id: str) -> str:
        for _ in range(20):
            time.sleep(30)
            post = self._query(STATUS, {"input": {"id": post_id}})["post"]
            if post["status"] == "sent":
                log.info("Published to YouTube: %s", post.get("externalLink"))
                return post.get("externalLink") or post_id
            if post["status"] == "error":
                raise ApiError(f"YouTube post failed: {(post.get('error') or {}).get('message', 'no reason given')[:300]}")
        log.warning("Buffer accepted the Short but is still sending it; check Buffer if it does not appear")
        return post_id
