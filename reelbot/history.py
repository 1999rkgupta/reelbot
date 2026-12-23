"""Remembers used topics so nothing repeats."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


MAX_WAIT = timedelta(hours=8)


class History:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.items: list[dict] = json.loads(path.read_text("utf-8")) if path.exists() else []

    def topics(self, slot: str | None = None) -> list[str]:
        return [item["topic"] for item in self.items if slot in (None, item["slot"])]

    def rotation(self, slots: list[str]) -> list[str]:
        """Slots ordered from least to most recently used."""
        last = {item["slot"]: i for i, item in enumerate(self.items)}
        return sorted(slots, key=lambda slot: last.get(slot, -1))

    def series_names(self) -> list[str]:
        return [item["series"]["name"] for item in self.items if item.get("series", {}).get("plan")]

    def current_series(self, slot: str) -> tuple[dict, int] | None:
        """The unfinished series of a slot and its next episode number, or None when a new one should start.

        Episodes that were only test runs, or that failed to post everywhere, are still to do.
        """
        episodes = [item for item in self.items if item["slot"] == slot and item.get("series")]
        plans = [item["series"] for item in episodes if item["series"].get("plan")]
        if not plans:
            return None
        plan = plans[-1]["plan"]
        done = {item["series"]["episode"] for item in episodes if item["series"]["name"] == plan["name"]
                and any(not str(post).startswith("failed") for post in item["posts"].values())}
        left = [n for n in range(1, len(plan["episodes"]) + 1) if n not in done]
        return (plan, left[0]) if left else None

    def next_due(self, gap: timedelta, now: datetime) -> datetime:
        """When the next scheduled reel goes out: evenly spaced after the last one, never in the past."""
        due = [datetime.fromisoformat(item["due"]) for item in self.items[-50:] if item.get("due")]
        return max([now + timedelta(minutes=10), *(d + gap for d in due)])

    def pending(self) -> dict[str, tuple[dict, str]]:
        """Scheduled posts whose outcome is not known yet: Buffer id -> (history item, platform)."""
        return {post_id: (item, name) for item in self.items for name, post_id in item.get("pending", {}).items()}

    def settle(self, post_id: str, link: str | None, error: str | None) -> None:
        item, name = self.pending()[post_id]
        item["posts"][name] = f"failed: {error}" if error else link or post_id
        del item["pending"][name]
        if not item["pending"]:
            del item["pending"]
        if error and name == "youtube":
            item.pop("youtube_at", None)  # it never went out, so it does not count towards the limit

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

    def add(self, topic: str, slot: str, posts: dict[str, str], youtube_at: datetime | None = None,
            due: datetime | None = None, pending: list[str] | None = None,
            series: dict | None = None) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.items.append({"topic": topic, "slot": slot, "posts": posts, "created": now,
                           **({"youtube_at": youtube_at.isoformat(timespec="seconds")} if youtube_at else {}),
                           **({"series": series} if series else {}),
                           **({"due": due.isoformat(timespec="seconds")} if due else {}),
                           **({"pending": {name: posts[name] for name in pending}} if pending else {})})
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.items, ensure_ascii=False, indent=2) + "\n", "utf-8")
