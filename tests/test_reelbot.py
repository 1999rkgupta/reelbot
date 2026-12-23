import base64
import io
import json
import subprocess
import tomllib
from pathlib import Path

import cairocffi as cairo
import pytest
from PIL import Image

import main
from reelbot import art, http, images, publish, render, writer, youtube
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


def test_publish_flow(monkeypatch):
    calls, statuses = [], iter(["IN_PROGRESS", "FINISHED"])

    def fake(method, url, **kw):
        calls.append((method, url.split("v26.0/")[1], kw))
        if url.endswith("/me"):
            return {"user_id": "7", "username": "u"}
        return {"status_code": next(statuses)} if method == "GET" else {"id": "55"}

    monkeypatch.setattr(publish, "request_json", fake)
    monkeypatch.setattr(publish.time, "sleep", lambda _: None)
    assert publish.Instagram("tok", "v26.0").publish_reel("https://x/v.mp4", "cap") == "55"
    assert [c[1] for c in calls] == ["me", "7/media", "55", "55", "7/media_publish"]
    assert calls[1][2]["json"]["is_ai_generated"] is True and calls[-1][2]["attempts"] == 1


def test_host_video_pushes_only_the_reel(monkeypatch, tmp_path):
    run = lambda *a, cwd: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout
    remote, repo = tmp_path / "r.git", tmp_path / "repo"
    repo.mkdir()
    run("init", "-q", "--bare", str(remote), cwd=tmp_path)
    run("init", "-q", cwd=repo)
    run("remote", "add", "origin", str(remote), cwd=repo)
    (repo / "v.mp4").write_bytes(b"video")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("GITHUB_REPOSITORY", "me/reels")
    for _ in range(2):
        url = publish.host_video(repo / "v.mp4")
    assert run("ls-tree", "--name-only", "media", cwd=remote).split() == [url.rsplit("/", 1)[1]]
    assert url.startswith("https://raw.githubusercontent.com/me/reels/")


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
        if url == youtube.UPLOADS:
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

    monkeypatch.setattr(youtube, "request_json", fake)
    monkeypatch.setattr(youtube.time, "sleep", lambda _: None)
    return calls


def test_youtube_publish_flow(monkeypatch, tmp_path):
    video = tmp_path / "epic.mp4"
    video.write_bytes(b"12345")
    calls = fake_buffer(monkeypatch)
    assert youtube.YouTube("k").publish(video, make_script(), "24") == "https://yt/1"
    upload = next(kw for url, kw in calls if url == youtube.UPLOADS)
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
        youtube.YouTube("k").publish(video, make_script(), "24")


def test_one_platform_failing_does_not_stop_the_other():
    def broken(video, script):
        raise http.ApiError("down")

    posts, failed = main.publish_all({"instagram": broken, "youtube": lambda v, s: "ok"}, Path("v"), make_script())
    assert posts == {"youtube": "ok"} and failed == ["instagram"]


def test_destinations_follow_keys_and_slot_settings(monkeypatch):
    monkeypatch.setenv("BUFFER_API_KEY", "b")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "i")
    assert set(main.destinations(CONFIG["slots"]["epic"], CONFIG)) == {"instagram", "youtube"}
    assert set(main.destinations(CONFIG["slots"]["story"], CONFIG)) == {"instagram"}
    monkeypatch.delenv("IG_ACCESS_TOKEN")
    assert set(main.destinations(CONFIG["slots"]["epic"], CONFIG)) == {"youtube"}
