import base64
import io
import json
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cairocffi as cairo
import pytest
from PIL import Image

import main
from reelbot import art, buffer, http, images, render, writer
from reelbot.history import History
from reelbot.models import BACKDROPS, MOODS, SUBJECTS, Scene, Script, unique_tags

ROOT = Path(__file__).parent.parent
CONFIG = tomllib.loads((ROOT / "config.toml").read_text("utf-8"))
BANK = ROOT / "content" / "bank.json"


def scene(**kw):
    return {"text": "A short line.", "mood": "night", "backdrop": "city", "subject": "none", "image_prompt": "x", **kw}


def test_bank_is_valid_and_covers_every_slot():
    items = json.loads(BANK.read_text("utf-8"))
    assert {i["slot"] for i in items} == set(CONFIG["slots"])
    for item in items:
        Script.model_validate(item)


def test_every_subject_and_backdrop_draws():
    canvas = cairo.ImageSurface(cairo.FORMAT_ARGB32, art.W, art.H)
    assert set(art.SUBJECT_ART) | {"none"} == set(SUBJECTS)
    assert set(art.PALETTES) == set(MOODS)
    for i, name in enumerate(SUBJECTS):
        s = Scene(**scene(subject=name, backdrop=BACKDROPS[i % len(BACKDROPS)], mood=MOODS[i % len(MOODS)]))
        job = render.SceneJob(s, 1, 30, (), i, "T", "@h", None, True, Path("x.mp4"))
        painter = render.ScenePainter(job)
        for n in (0, 15, 29):
            painter.frame(cairo.Context(canvas), n)


@pytest.mark.parametrize("text", ["One.", "Wait... what? Yes, really: a very extraordinarily long caption line here.", "राम ने धनुष उठाया। सब चुप हो गए।"])
def test_cues_cover_every_word_in_order(text):
    cues = render.make_cues(text, .25, 3)
    assert [w for c in cues for w in c.words] == text.split()
    starts = [s for c in cues for s in c.starts]
    assert starts == sorted(starts) and starts[0] == .25 and cues[-1].end == pytest.approx(3.45)


def test_generated_script_uses_source_and_skips_used_topics(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    history = History(tmp_path / "h.json")
    history.add("Used", "epic", {})
    picks, prompts = iter(["used", "Fresh"]), []

    def fake(method, url, **kw):
        if "wikipedia.org" in url:
            return {"query": {"pages": [{"extract": "fact " * 300}]}}
        prompts.append(kw["json"]["contents"][0]["parts"][0]["text"])
        answer = ({"topic": next(picks), "wikipedia_title": "X", "language": "hi"} if prompts[-1].startswith("Choose") else
                  {"title": "T", "caption": "C", "hashtags": ["#a b", "c"], "scenes": [scene()] * 6})
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]}

    monkeypatch.setattr(writer, "request_json", fake)
    monkeypatch.setattr(writer, "request_text", lambda *a, **k:
                        "<rss><channel><title>x</title><item><title>हनुमान movie</title></item></channel></rss>")
    script = writer.write_script("epic", CONFIG["slots"]["epic"], CONFIG, history, BANK)
    assert script.language == "hi" and "Devanagari" in prompts[-1]
    assert script.topic == "Fresh" and script.hashtags == ["ab", "c", "Mythology", "IndianMythology"] and "हनुमान movie" in prompts[-1] and "fact fact" in prompts[-1]


def test_falls_back_to_bank_then_fails_clearly(monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    history = History(tmp_path / "h.json")
    first = writer.write_script("epic", CONFIG["slots"]["epic"], CONFIG, history, BANK)
    history.add(first.topic, "epic", {})
    with pytest.raises(RuntimeError, match="no unused starter"):
        writer.write_script("epic", CONFIG["slots"]["epic"], CONFIG, history, BANK)


def test_ai_images_used_and_all_or_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "a")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "b")
    buffer = io.BytesIO()
    Image.new("RGB", (768, 1344), "red").save(buffer, "JPEG")
    good = {"result": {"image": base64.b64encode(buffer.getvalue()).decode()}}
    scenes = [Scene(**scene())] * 2
    monkeypatch.setattr(images, "request_json", lambda *a, **k: good)
    paths = images.paint_scenes(scenes, tmp_path)
    assert all(p.exists() for p in paths)
    job = render.SceneJob(scenes[0], 0, 30, (), 1, "T", "@h", paths[0], False, Path("x.mp4"))
    render.ScenePainter(job).frame(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, art.W, art.H)), 5)
    replies = iter([good, {"result": {}}])
    monkeypatch.setattr(images, "request_json", lambda *a, **k: next(replies))
    assert images.paint_scenes(scenes, tmp_path) == [None, None]


def test_errors_do_not_leak_tokens(monkeypatch):
    def boom(*a, **k):
        raise http.requests.ConnectionError("https://x?access_token=SECRET")

    monkeypatch.setattr(http.requests, "request", boom)
    monkeypatch.setattr(http.time, "sleep", lambda _: None)
    with pytest.raises(http.ApiError) as error:
        http.request_json("GET", "https://x", service="S")
    assert "SECRET" not in str(error.value) and error.value.__cause__ is None


def test_hashtags_keep_hindi_drop_repeats_and_respect_limit():
    assert unique_tags(["#रामायण", "Rama yana", "ramayana", "!"]) == ["रामायण", "Ramayana"]
    script = Script(topic="t", title="T", caption="See #this", hashtags=list("abcdef"), scenes=[scene()] * 4)
    script.add_popular_tags(["A", "X", "Y"])
    assert script.hashtags == ["a", "b", "c", "X", "d"] and "#" not in script.caption


@pytest.mark.parametrize("reply", ["<broken", None])
def test_trend_failure_is_not_fatal(monkeypatch, reply):
    def fake(*a, **k):
        if reply is None:
            raise http.ApiError("down")
        return reply

    monkeypatch.setattr(writer, "request_text", fake)
    assert writer._trending_searches("IN") == []


@pytest.mark.parametrize(("setting", "expected"), [("auto", "hi"), ("hi", "hi"), ("en", None)])
def test_bank_follows_language_setting(monkeypatch, tmp_path, setting, expected):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    config = {**CONFIG, "channel": {**CONFIG["channel"], "language": setting}}
    make = lambda: writer.write_script("epic", CONFIG["slots"]["epic"], config, History(tmp_path / "h.json"), BANK)
    if expected:
        assert make().language == expected
    else:
        with pytest.raises(RuntimeError):
            make()


def make_script(**kw):
    return Script(**{"topic": "t", "title": "A <b> title", "caption": "C", "hashtags": ["x"], "scenes": [scene()] * 4, **kw})


def fake_buffer(monkeypatch, channels=("instagram", "youtube"), create=None, statuses=("sending", "sent")):
    calls, status = [], iter(statuses)

    def fake(method, url, **kw):
        calls.append((url, kw))
        if url == buffer.UPLOADS:
            return {"id": "asset", "status": "ready"}
        query = kw["json"]["query"]
        if "organizations" in query:
            data = {"account": {"organizations": [{"id": "org"}]}}
        elif "channels" in query:
            data = {"channels": [{"id": f"c-{s}", "name": s, "service": s} for s in channels]}
        elif "createPost" in query:
            data = {"createPost": create or {"post": {"id": "p"}}}
        else:
            data = {"post": {"status": next(status), "externalLink": "https://yt/1", "error": {"message": "bad file"}}}
        return {"data": data}

    monkeypatch.setattr(buffer, "request_json", fake)
    monkeypatch.setattr(buffer.time, "sleep", lambda _: None)
    return calls


def test_youtube_publish_flow(monkeypatch, tmp_path):
    video = tmp_path / "epic.mp4"
    video.write_bytes(b"12345")
    calls = fake_buffer(monkeypatch)
    assert buffer.Buffer("k").publish("youtube", video, make_script(), buffer.youtube_metadata(make_script(), "24")) == "https://yt/1"
    upload = next(kw for url, kw in calls if url == buffer.UPLOADS)
    assert upload["headers"]["Upload-Length"] == "5" and base64.b64encode(b"org").decode() in upload["headers"]["Upload-Metadata"]
    create = next(kw for url, kw in calls if "createPost" in kw.get("json", {}).get("query", ""))
    post = create["json"]["variables"]["input"]
    assert create["attempts"] == 1 and post["channelId"] == "c-youtube" and post["assets"] == [{"video": {"id": "asset"}}]
    assert post["metadata"]["youtube"]["title"] == "A b title" and post["metadata"]["youtube"]["isAiGenerated"] is True


@pytest.mark.parametrize(("options", "message"), [
    ({"channels": ("instagram",)}, "exactly one"), ({"create": {"message": "limit reached"}}, "limit reached"),
    ({"statuses": ("error",)}, "bad file")])
def test_youtube_failures_are_clear(monkeypatch, tmp_path, options, message):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"1")
    fake_buffer(monkeypatch, **options)
    with pytest.raises(http.ApiError, match=message):
        buffer.Buffer("k").publish("youtube", video, make_script(), {})


def test_one_platform_failing_does_not_stop_the_other():
    def broken(video, script):
        raise http.ApiError("down")

    posts, failed = main.publish_all({"instagram": broken, "youtube": lambda v, s: "ok"}, Path("v"), make_script())
    assert posts == {"youtube": "ok"} and failed == ["instagram"]


def test_instagram_goes_to_its_own_channel_as_a_reel(monkeypatch, tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"1")
    calls = fake_buffer(monkeypatch)
    monkeypatch.setenv("BUFFER_API_KEY", "b")
    assert main.destinations(CONFIG["slots"]["epic"], None)["instagram"](video, make_script()) == "https://yt/1"
    post = next(kw for _, kw in calls if "createPost" in kw.get("json", {}).get("query", ""))["json"]["variables"]["input"]
    assert post["channelId"] == "c-instagram"
    assert post["metadata"] == {"instagram": {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": True}}


def test_destinations_follow_key_and_youtube_time(monkeypatch):
    slot, now = CONFIG["slots"]["epic"], datetime.now(timezone.utc)
    monkeypatch.setenv("BUFFER_API_KEY", "b")
    assert set(main.destinations(slot, now)) == {"instagram", "youtube"}
    assert set(main.destinations(slot, None)) == {"instagram"}
    monkeypatch.delenv("BUFFER_API_KEY")
    assert main.destinations(slot, now) == {}


def test_youtube_waits_for_rolling_limit(tmp_path):
    now, history = datetime.now(timezone.utc).replace(microsecond=0), History(tmp_path / "h.json")
    assert history.next_youtube_time(24, now) == now
    history.add("a", "epic", {"youtube": "x"}, now - timedelta(hours=23, minutes=50))
    history = History(tmp_path / "h.json")  # survives saving and loading
    assert history.next_youtube_time(24, now) == now + timedelta(minutes=20)
    assert history.next_youtube_time(24, now - timedelta(hours=18)) is None
    assert history.next_youtube_time(24, now + timedelta(hours=1)) == now + timedelta(hours=1)
    assert history.next_youtube_time(0, now - timedelta(hours=18)) == now - timedelta(hours=18)


def test_early_short_is_scheduled_not_sent(monkeypatch, tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"1")
    calls = fake_buffer(monkeypatch, statuses=())
    due = datetime.now(timezone.utc) + timedelta(minutes=20)
    assert buffer.Buffer("k").publish("youtube", video, make_script(), {}, due) == "p"
    post = next(kw for _, kw in calls if "createPost" in kw.get("json", {}).get("query", ""))["json"]["variables"]["input"]
    assert post["mode"] == "customScheduled" and datetime.fromisoformat(post["dueAt"]) == due.replace(microsecond=0)


def test_whole_run_records_the_short(monkeypatch, tmp_path):
    """Three runs in one day on the old config, where every slot asks for YouTube, post one Short and three reels."""
    monkeypatch.setenv("BUFFER_API_KEY", "b")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(main, "ROOT", tmp_path)
    (tmp_path / "content").mkdir()
    (tmp_path / "content" / "bank.json").write_bytes(BANK.read_bytes())
    (tmp_path / "out").mkdir()
    text = (ROOT / "config.toml").read_text("utf-8").replace("youtube = false", "youtube = true")
    (tmp_path / "config.toml").write_text(text.replace("[youtube]\nhours_between_posts = 24", "[unused]\nx = 1"), "utf-8")
    monkeypatch.setattr(main, "narrate", lambda *a: [])
    monkeypatch.setattr(main, "render", lambda *a: a[-1].write_bytes(b"1") or 1.0)
    fake_buffer(monkeypatch, statuses=["sent"] * 9)
    for slot in ("epic", "trending", "story"):
        monkeypatch.setattr("sys.argv", ["main.py", slot, "--publish"])
        main.main()
    items = json.loads((tmp_path / "data" / "history.json").read_text("utf-8"))
    assert [set(i["posts"]) for i in items] == [{"instagram", "youtube"}, {"instagram"}, {"instagram"}]
