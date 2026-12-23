"""Remembers used topics so nothing repeats."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


class History:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.items: list[dict] = json.loads(path.read_text("utf-8")) if path.exists() else []

    def topics(self) -> list[str]:
        return [item["topic"] for item in self.items]

    def has(self, topic: str) -> bool:
        return topic.casefold() in {t.casefold() for t in self.topics()}

    def add(self, topic: str, slot: str, posts: dict[str, str]) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.items.append({"topic": topic, "slot": slot, "posts": posts, "created": now})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.items, ensure_ascii=False, indent=2) + "\n", "utf-8")
