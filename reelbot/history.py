"""Remembers used topics so nothing repeats."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


MAX_WAIT = timedelta(hours=3)


class History:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.items: list[dict] = json.loads(path.read_text("utf-8")) if path.exists() else []

    def topics(self) -> list[str]:
        return [item["topic"] for item in self.items]

    def has(self, topic: str) -> bool:
        return topic.casefold() in {t.casefold() for t in self.topics()}

    def next_youtube_time(self, hours_between: float, now: datetime) -> datetime | None:
        """When the next Short may go out, or None if that is too far away and this reel should skip YouTube.

        Buffer counts its limit as a rolling window from the last Short, so a run a few minutes early must wait.
        """
        sent = [datetime.fromisoformat(item["youtube_at"]) for item in self.items if item.get("youtube_at")]
        if not sent or not hours_between:
            return now
        due = max(now, max(sent) + timedelta(hours=hours_between, minutes=10))
        return due if due - now <= MAX_WAIT else None

    def add(self, topic: str, slot: str, posts: dict[str, str], youtube_at: datetime | None = None) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.items.append({"topic": topic, "slot": slot, "posts": posts, "created": now,
                           **({"youtube_at": youtube_at.isoformat(timespec="seconds")} if youtube_at else {})})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.items, ensure_ascii=False, indent=2) + "\n", "utf-8")
