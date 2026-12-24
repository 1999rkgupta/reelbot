"""Creates reels and, when asked, publishes them to Instagram and YouTube.

python main.py epic                  one reel, saved in out/
python main.py mix --publish         one reel from the next slot in the rotation, posted now
python main.py mix --publish --spread   a batch (reels_per_run), spaced out through the coming hours in Buffer
"""
from __future__ import annotations

import argparse
import logging
import subprocess
import tempfile
import tomllib
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from itertools import cycle, islice
from pathlib import Path

from reelbot.buffer import Buffer, instagram_metadata, youtube_metadata
from reelbot.history import History
from reelbot.http import ApiError
from reelbot.images import paint_scenes
from reelbot.models import Script
from reelbot.photos import find_photos
from reelbot.render import render
from reelbot.voice import narrate
from reelbot.writer import chooser, write_script

ROOT = Path(__file__).parent
RUN_WINDOW = timedelta(minutes=270)  # time between the scheduled runs in reels.yml
BUFFER_QUEUE = 10                    # most posts per channel that can wait in a free Buffer account
log = logging.getLogger("reelbot")


def destinations(buffer: Buffer | None, slot: dict, due: datetime | None,
                 youtube_at: datetime | None) -> dict[str, Callable[[Path, Script], str]]:
    if not buffer:
        return {}
    targets: dict[str, Callable[[Path, Script], str]] = {
        "instagram": lambda video, script: buffer.publish("instagram", video, script, instagram_metadata(), due)}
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


def settle_scheduled(buffer: Buffer, history: History) -> list[str]:
    """Finds out what happened to posts that earlier runs left scheduled. Returns the failures."""
    waiting, failures = history.pending(), []
    try:
        results = buffer.outcomes(list(waiting))
    except (ApiError, KeyError, TypeError) as exc:
        log.warning("Could not check earlier posts (%s)", exc if isinstance(exc, ApiError) else type(exc).__name__)
        return []
    for post_id, (status, link, error) in results.items():
        if status not in ("sent", "error"):
            continue
        item, name = waiting[post_id]
        if status == "error":
            failures.append(f"{name}: {item['topic']} ({error or 'no reason given'})")
            log.error("Earlier post failed on %s", failures[-1])
        history.settle(post_id, link, (error or "no reason given") if status == "error" else None)
    history.save()
    return failures


def make_reel(name: str, config: dict, history: History, buffer: Buffer | None, due: datetime | None, output: Path) -> list[str]:
    """Makes one reel and publishes it if there is a Buffer connection. Returns the platforms that failed."""
    slot, now = config["slots"][name], datetime.now(timezone.utc)
    youtube_at = history.next_youtube_time(config["youtube"]["hours_between_posts"], due or now) if slot["youtube"] else None
    script = write_script(name, slot, config, history, ROOT / "content" / "bank.json")
    log.info("Topic: %s (%s, %s)", script.topic, name, script.language)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        voices = narrate([s.text for s in script.scenes], script.language, config, ROOT / "models")
        images = paint_scenes(script.scenes, work) if slot["images"] == "art" else find_photos(script, work, chooser(config))
        seconds = render(script, voices, images, config["channel"]["handle"], work, output)
    output.with_suffix(".txt").write_text(script.full_caption() + "\n", "utf-8")
    log.info("Saved %s (%.1f s)", output.name, seconds)

    posts, failed = publish_all(destinations(buffer, slot, due, youtube_at), output, script)
    if posts or not buffer:
        now = datetime.now(timezone.utc)
        times = {"instagram": due or now, "youtube": youtube_at or now}
        history.add(script.topic, name, posts, max(youtube_at, now) if "youtube" in posts else None,
                    due if "instagram" in posts else None, [p for p in posts if times[p] > now], script.series)
    return failed


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    config = tomllib.loads((ROOT / "config.toml").read_text("utf-8"))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("slot", choices=["mix", *config["slots"]])
    parser.add_argument("--publish", action="store_true", help="post to Instagram and YouTube; otherwise only save the files")
    parser.add_argument("--spread", action="store_true", help="make a full batch and space the posts out")
    args = parser.parse_args()

    history = History(ROOT / "data" / "history.json")
    buffer = Buffer.from_env() if args.publish else None
    if args.publish and not buffer:
        raise SystemExit("BUFFER_API_KEY is not set, so nothing can be published")
    problems = settle_scheduled(buffer, history) if buffer else []

    count = config["schedule"]["reels_per_run"] if args.spread else 1
    gap = RUN_WINDOW / max(count, 1)
    if buffer and args.spread:
        queued = sum(name == "instagram" for _, name in history.pending().values())
        count = min(count, BUFFER_QUEUE - queued)
    names = history.rotation(list(config["slots"])) if args.slot == "mix" else [args.slot]
    made = 0
    for number, name in enumerate(islice(cycle(names), max(count, 0)), 1):
        due = history.next_due(gap, datetime.now(timezone.utc)) if args.spread else None
        try:
            failed = make_reel(name, config, history, buffer, due, ROOT / "out" / f"{number:02}-{name}.mp4")
        except (RuntimeError, ValueError, OSError, subprocess.CalledProcessError) as exc:
            log.error("Reel %d (%s) was skipped: %s", number, name, exc if isinstance(exc, RuntimeError) else type(exc).__name__)
            continue
        made += 1
        problems += [f"{platform}: reel {number} ({name})" for platform in failed]
    log.info("Made %d of %d reels", made, count)
    if problems or (count > 0 and not made):
        raise SystemExit("Problems: " + ("; ".join(problems) or "no reel could be made"))


if __name__ == "__main__":
    main()
