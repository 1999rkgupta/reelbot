"""Creates one reel and, when asked, publishes it to Instagram and YouTube. Usage: python main.py epic|trending|story [--publish]"""
from __future__ import annotations

import argparse
import logging
import subprocess
import tempfile
import tomllib
from collections.abc import Callable
from pathlib import Path

from reelbot.history import History
from reelbot.http import ApiError
from reelbot.images import paint_scenes
from reelbot.models import Script
from reelbot.publish import Instagram, host_video
from reelbot.render import render
from reelbot.voice import narrate
from reelbot.writer import write_script
from reelbot.youtube import YouTube

ROOT = Path(__file__).parent
log = logging.getLogger("reelbot")


def destinations(slot: dict, config: dict) -> dict[str, Callable[[Path, Script], str]]:
    targets: dict[str, Callable[[Path, Script], str]] = {}
    if instagram := Instagram.from_env(config["instagram"]["api_version"]):
        targets["instagram"] = lambda video, script: instagram.publish_reel(host_video(video), script.full_caption())
    if slot["youtube"] and (youtube := YouTube.from_env()):
        targets["youtube"] = lambda video, script: youtube.publish(video, script, slot["youtube_category"])
    return targets


def publish_all(targets: dict[str, Callable[[Path, Script], str]], video: Path,
                script: Script) -> tuple[dict[str, str], list[str]]:
    """One platform failing never stops the other."""
    posts, failed = {}, []
    for name, publish in targets.items():
        try:
            posts[name] = publish(video, script)
        except (ApiError, subprocess.CalledProcessError, KeyError, TypeError) as exc:
            log.error("%s failed: %s", name, exc if isinstance(exc, ApiError) else type(exc).__name__)
            failed.append(name)
    return posts, failed


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    config = tomllib.loads((ROOT / "config.toml").read_text("utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slot", choices=list(config["slots"]))
    parser.add_argument("--publish", action="store_true", help="post everywhere a key is set; otherwise only save the files")
    args = parser.parse_args()

    slot = config["slots"][args.slot]
    targets = destinations(slot, config) if args.publish else {}
    if args.publish and not targets:
        raise SystemExit("Nothing to publish to: set IG_ACCESS_TOKEN or BUFFER_API_KEY")
    history = History(ROOT / "data" / "history.json")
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
        history.add(script.topic, args.slot, posts)
    if failed:
        raise SystemExit(f"Could not publish to: {', '.join(failed)}")


if __name__ == "__main__":
    main()
