"""Creates one reel and, when asked, publishes it to Instagram and YouTube. Usage: python main.py epic|trending|story [--publish]"""
from __future__ import annotations

import argparse
import logging
import tempfile
import tomllib
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from reelbot.buffer import Buffer, instagram_metadata, youtube_metadata
from reelbot.history import History
from reelbot.http import ApiError
from reelbot.images import paint_scenes
from reelbot.models import Script
from reelbot.render import render
from reelbot.voice import narrate
from reelbot.writer import write_script

ROOT = Path(__file__).parent
log = logging.getLogger("reelbot")


def destinations(slot: dict, youtube_at: datetime | None) -> dict[str, Callable[[Path, Script], str]]:
    buffer = Buffer.from_env()
    if not buffer:
        return {}
    targets: dict[str, Callable[[Path, Script], str]] = {
        "instagram": lambda video, script: buffer.publish("instagram", video, script, instagram_metadata())}
    if youtube_at:
        targets["youtube"] = lambda video, script: buffer.publish(
            "youtube", video, script, youtube_metadata(script, slot["youtube_category"]), youtube_at)
    return targets


def publish_all(targets: dict[str, Callable[[Path, Script], str]], video: Path,
                script: Script) -> tuple[dict[str, str], list[str]]:
    """One platform failing never stops the other."""
    posts, failed = {}, []
    for name, publish in targets.items():
        try:
            posts[name] = publish(video, script)
        except (ApiError, KeyError, TypeError) as exc:
            log.error("%s failed: %s", name, exc if isinstance(exc, ApiError) else type(exc).__name__)
            failed.append(name)
    return posts, failed


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    config = tomllib.loads((ROOT / "config.toml").read_text("utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slot", choices=list(config["slots"]))
    parser.add_argument("--publish", action="store_true", help="post to Instagram and YouTube; otherwise only save the files")
    args = parser.parse_args()

    slot = config["slots"][args.slot]
    history = History(ROOT / "data" / "history.json")
    hours = config.get("youtube", {}).get("hours_between_posts", 24)
    youtube_at = history.next_youtube_time(hours, datetime.now(timezone.utc)) if slot["youtube"] else None
    if args.publish and slot["youtube"] and not youtube_at:
        log.info("Skipping YouTube this time: today's Short has already gone out")
    targets = destinations(slot, youtube_at) if args.publish else {}
    if args.publish and not targets:
        raise SystemExit("BUFFER_API_KEY is not set, so nothing can be published")
    script = write_script(args.slot, slot, config, history, ROOT / "content" / "bank.json")
    log.info("Topic: %s (%s)", script.topic, script.language)

    output = ROOT / "out" / f"{args.slot}.mp4"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        voices = narrate([s.text for s in script.scenes], script.language, config, ROOT / "models")
        images = paint_scenes(script.scenes, work)
        seconds = render(script, voices, images, config["channel"]["handle"], work, output)
    output.with_suffix(".txt").write_text(script.full_caption() + "\n", "utf-8")
    log.info("Saved %s (%.1f s)", output.relative_to(ROOT), seconds)

    posts, failed = publish_all(targets, output, script)
    if posts or not targets:
        sent_at = max(youtube_at, datetime.now(timezone.utc)) if "youtube" in posts else None
        history.add(script.topic, args.slot, posts, sent_at)
    if failed:
        raise SystemExit(f"Could not publish to: {', '.join(failed)}")


if __name__ == "__main__":
    main()
