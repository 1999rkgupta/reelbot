"""Publishes to Instagram and YouTube through Buffer, using one API key.

YouTube locks uploads from unaudited API projects as private; Buffer is an approved app. For Instagram, Buffer needs only a
professional account and its Instagram login, with no Facebook account or developer app.
"""
from __future__ import annotations

import base64
import logging
import os
import time
from datetime import datetime, timezone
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
POST_FIELDS = "status externalLink error { message }"
STATUS = f"query($input: PostInput!) {{ post(input: $input) {{ {POST_FIELDS} }} }}"


def instagram_metadata() -> dict:
    return {"instagram": {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": True}}


def youtube_metadata(script: Script, category: str) -> dict:
    title = script.title.replace("<", "").replace(">", "")  # YouTube rejects angle brackets
    return {"youtube": {"title": title, "categoryId": category, "type": "short", "privacy": "public",
                        "madeForKids": False, "isAiGenerated": True}}


class Buffer:
    def __init__(self, key: str) -> None:
        self._auth = {"Authorization": f"Bearer {key}"}
        self._channels: list[tuple[str, str, str, str]] | None = None  # looked up once per run to save requests

    @classmethod
    def from_env(cls) -> Buffer | None:
        key = os.environ.get("BUFFER_API_KEY")
        return cls(key) if key else None

    def _query(self, query: str, variables: dict | None = None, attempts: int = 4) -> dict:
        body = request_json("POST", API, service="Buffer", headers=self._auth, attempts=attempts,
                            json={"query": query, "variables": variables or {}})
        if body.get("errors"):
            raise ApiError(f"Buffer: {str(body['errors'][0].get('message', 'unknown error'))[:300]}")
        return body["data"]

    def _channel(self, service: str) -> tuple[str, str]:
        if self._channels is None:
            self._channels = [(channel["service"], org["id"], channel["id"], channel["name"])
                              for org in self._query(ORGANIZATIONS)["account"]["organizations"]
                              for channel in self._query(CHANNELS, {"input": {"organizationId": org["id"]}})["channels"]]
        found = [channel[1:] for channel in self._channels if channel[0] == service]
        if len(found) != 1:
            raise ApiError(f"Buffer must have exactly one {service} channel connected; found {len(found)}")
        log.info("%s channel: %s", service, found[0][2])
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

    def publish(self, service: str, video: Path, script: Script, metadata: dict, due: datetime | None = None) -> str:
        later = due is not None and due > datetime.now(timezone.utc)
        timing = {"mode": "customScheduled", "dueAt": due.isoformat(timespec="seconds")} if later else {"mode": "shareNow"}
        organization, channel = self._channel(service)
        asset = self._upload(video, organization)
        # Not retried: a timeout here may still have posted, and a retry could post twice.
        result = self._query(CREATE, attempts=1, variables={"input": {
            "channelId": channel, "text": script.full_caption(), "schedulingType": "automatic", **timing,
            "needsApproval": False, "aiAssisted": True, "assets": [{"video": {"id": asset}}], "metadata": metadata,
        }})["createPost"]
        if "post" not in result:
            raise ApiError(f"Buffer: {str(result.get('message', 'post was refused'))[:300]}")
        if later:
            log.info("%s post is scheduled in Buffer for %s", service, timing["dueAt"])
            return result["post"]["id"]
        return self._wait(service, result["post"]["id"])

    def outcomes(self, post_ids: list[str]) -> dict[str, tuple[str, str | None, str | None]]:
        """Status, link and error of many posts in a single request."""
        if not post_ids:
            return {}
        names = {f"p{i}": post_id for i, post_id in enumerate(post_ids)}
        query = "query(" + ", ".join(f"${n}: PostInput!" for n in names) + ") { " + " ".join(
            f"{n}: post(input: ${n}) {{ {POST_FIELDS} }}" for n in names) + " }"
        data = self._query(query, {n: {"id": post_id} for n, post_id in names.items()})
        return {post_id: (data[n]["status"], data[n].get("externalLink"), (data[n].get("error") or {}).get("message"))
                for n, post_id in names.items() if data.get(n)}

    def _wait(self, service: str, post_id: str) -> str:
        for _ in range(8):
            time.sleep(60)
            post = self._query(STATUS, {"input": {"id": post_id}})["post"]
            if post["status"] == "sent":
                log.info("Published to %s: %s", service, post.get("externalLink"))
                return post.get("externalLink") or post_id
            if post["status"] == "error":
                raise ApiError(f"{service} post failed: {(post.get('error') or {}).get('message', 'no reason given')[:300]}")
        log.warning("Buffer accepted the %s post but is still sending it; check Buffer if it does not appear", service)
        return post_id
