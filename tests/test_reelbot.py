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
from reelbot import art, buffer, http, images, photos, render, writer
from reelbot.history import History
from reelbot.models import ART, BACKDROPS, FIGURES, ICONS, MOODS, SUBJECTS, Scene, Script, unique_tags

ROOT = Path(__file__).parent.parent
CONFIG = tomllib.loads((ROOT / "config.toml").read_text("utf-8"))
BANK = ROOT / "content" / "bank.json"
SINGLE = {k: v for k, v in CONFIG["slots"]["epic"].items() if k != "series"}  # epic slot without episodes


def scene(**kw):
    return {"text": "A short line.", "mood": "night", "backdrop": "city", "subject": "none", "image_prompt": "x", **kw}


def test_bank_is_valid_and_covers_every_slot():
    items = json.loads(BANK.read_text("utf-8"))
    assert {i["slot"] for i in items} <= set(CONFIG["slots"])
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
                  {"title": "T", "caption_en": "English text", "caption_hi": "हिंदी", "hashtags": ["#a b", "c"], "scenes": [scene()] * 6})
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]}

    monkeypatch.setattr(writer, "request_json", fake)
    monkeypatch.setattr(writer, "request_text", lambda *a, **k:
                        "<rss><channel><title>x</title><item><title>हनुमान movie</title></item></channel></rss>")
    script = writer.write_script("epic", SINGLE, CONFIG, history, BANK)
    assert script.language == "hi" and "Devanagari" in prompts[-1]
    assert script.topic == "Fresh" and script.hashtags == ["ab", "c", "Mythology", "IndianMythology"] and "हनुमान movie" in prompts[-1] and "fact fact" in prompts[-1]


def test_falls_back_to_bank_then_fails_clearly(monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    history = History(tmp_path / "h.json")
    first = writer.write_script("epic", SINGLE, CONFIG, history, BANK)
    history.add(first.topic, "epic", {})
    with pytest.raises(RuntimeError, match="no unused starter"):
        writer.write_script("epic", SINGLE, CONFIG, history, BANK)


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
    make = lambda: writer.write_script("epic", SINGLE, config, History(tmp_path / "h.json"), BANK)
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
    assert main.destinations(buffer.Buffer("b"), CONFIG["slots"]["epic"], None, None)["instagram"](video, make_script()) == "https://yt/1"
    post = next(kw for _, kw in calls if "createPost" in kw.get("json", {}).get("query", ""))["json"]["variables"]["input"]
    assert post["channelId"] == "c-instagram"
    assert post["metadata"] == {"instagram": {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": True}}


def test_destinations_follow_key_and_youtube_time():
    slot, now = CONFIG["slots"]["epic"], datetime.now(timezone.utc)
    assert set(main.destinations(buffer.Buffer("b"), slot, None, now)) == {"instagram", "youtube"}
    assert set(main.destinations(buffer.Buffer("b"), slot, None, None)) == {"instagram"}
    assert main.destinations(None, slot, None, now) == {}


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


def test_config_is_complete():
    assert set(CONFIG["slots"]) >= {"ai", "frontend", "backend", "devops"}
    for slot in CONFIG["slots"].values():
        assert set(slot) - {"series"} == {"brief", "trending", "art", "images", "popular_tags", "youtube", "youtube_category"}
        assert set(ART[slot["art"]][1]) <= set(SUBJECTS) and set(ART[slot["art"]][0]) <= set(BACKDROPS)
    assert {s["images"] for s in CONFIG["slots"].values()} == {"art", "photo", "diagram"}
    workflow = (ROOT / ".github" / "workflows" / "reels.yml").read_text("utf-8")
    assert f"options: [mix, {', '.join(CONFIG['slots'])}]" in workflow


class FakeWorld:
    """Runs main() for real apart from the network, voice and video encoding, and counts Buffer requests."""

    def __init__(self, monkeypatch, root):
        self.root, self.requests, self.queue, self.statuses = root, 0, [], {}
        monkeypatch.setenv("BUFFER_API_KEY", "b")
        monkeypatch.setattr(main, "ROOT", root)
        (root / "config.toml").write_bytes((ROOT / "config.toml").read_bytes())
        (root / "out").mkdir()
        self.now = datetime(2026, 12, 25, 0, 47, tzinfo=timezone.utc)
        world = self

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return world.now

        for module in (main, buffer):
            monkeypatch.setattr(module, "datetime", Clock)
        self.written = 0
        monkeypatch.setattr(main, "write_script", self.script)
        monkeypatch.setattr(main, "narrate", lambda *a: [])
        monkeypatch.setattr(main, "render", lambda *a: a[-1].write_bytes(b"1") or 1.0)
        monkeypatch.setattr(buffer, "request_json", self.api)
        monkeypatch.setattr(buffer.time, "sleep", lambda _: None)
        self.monkeypatch = monkeypatch

    def script(self, name, *_):
        self.written += 1
        return make_script(topic=f"{name} {self.written}")

    def api(self, method, url, **kw):
        self.requests += 1
        if url == buffer.UPLOADS:
            return {"id": "asset"}
        query, variables = kw["json"]["query"], kw["json"]["variables"]
        if "organizations" in query:
            return {"data": {"account": {"organizations": [{"id": "org"}]}}}
        if "channels" in query:
            return {"data": {"channels": [{"id": f"c-{s}", "name": s, "service": s} for s in ("instagram", "youtube")]}}
        if "createPost" in query:
            post_id = f"p{len(self.queue)}"
            post = variables["input"]
            self.queue.append((post["channelId"], datetime.fromisoformat(post["dueAt"]) if "dueAt" in post else self.now))
            return {"data": {"createPost": {"post": {"id": post_id}}}}
        return {"data": {name if len(variables) > 1 or name != "input" else "post": self.outcome(v["id"])
                         for name, v in variables.items()}}

    def outcome(self, post_id):
        sent = self.queue[int(post_id[1:])][1] <= self.now
        status = self.statuses.get(post_id, "sent" if sent else "scheduled")
        return {"status": status, "externalLink": f"https://x/{post_id}", "error": {"message": "bad"} if status == "error" else None}

    def run(self, *args):
        self.monkeypatch.setattr("sys.argv", ["main.py", *args])
        main.main()

    def history(self):
        return json.loads((self.root / "data" / "history.json").read_text("utf-8"))


def test_three_days_of_20_reels_stay_inside_the_free_limits(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path)
    start = world.now
    for day in range(3):
        for hours, late in ((0, 0), (4.5, 40), (9, 5), (13.5, 55)):  # GitHub often starts runs late
            world.now = start + timedelta(days=day, hours=hours, minutes=late)
            world.run("mix", "--publish", "--spread")
    instagram = [due for channel, due in world.queue if channel == "c-instagram"]
    youtube = [due for channel, due in world.queue if channel == "c-youtube"]
    assert len(instagram) == 60 and min(b - a for a, b in zip(instagram, instagram[1:])) >= timedelta(minutes=50)
    assert len(youtube) == 3 and min(b - a for a, b in zip(youtube, youtube[1:])) >= timedelta(hours=24)
    assert world.requests * 10 < 2000  # three days, against 2,000 requests in 30 days for two channels
    counts = [sum(i["slot"] == s for i in world.history()) for s in CONFIG["slots"]]
    assert max(counts) - min(counts) <= 1
    assert all(p.startswith("https://") for i in world.history()[:-10] for p in i["posts"].values())


def test_failed_scheduled_post_is_reported_once(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path)
    world.run("mix", "--publish", "--spread")
    world.statuses["p0"] = "error"
    world.now += timedelta(hours=5)
    with pytest.raises(SystemExit, match="bad"):
        world.run("mix", "--publish", "--spread")
    assert "failed: bad" in world.history()[0]["posts"].values()
    world.now += timedelta(hours=5)
    world.run("mix", "--publish", "--spread")


def test_bad_reel_does_not_stop_the_batch(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path)
    write = main.write_script

    def flaky(name, *rest):
        if name == "story":
            raise RuntimeError("no script")
        return write(name, *rest)

    monkeypatch.setattr(main, "write_script", flaky)
    world.run("mix", "--publish", "--spread")
    assert len(world.history()) == 4


def test_manual_post_goes_out_now(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path)
    world.run("ai", "--publish")
    assert world.queue == [("c-instagram", world.now)]
    assert world.history()[0]["posts"] == {"instagram": "https://x/p0"} and "pending" not in world.history()[0]


def test_reads_history_written_by_the_earlier_version(monkeypatch, tmp_path):
    world = FakeWorld(monkeypatch, tmp_path)
    (tmp_path / "data").mkdir()
    old = {"topic": "Karna", "slot": "epic", "posts": {"youtube": "https://yt/1"}, "created": "2026-12-23T14:40:00+00:00",
           "youtube_at": "2026-12-23T14:39:00+00:00"}
    (tmp_path / "data" / "history.json").write_text(json.dumps([old]), "utf-8")
    world.run("mix", "--publish", "--spread")
    assert [i["slot"] for i in world.history()[1:]] == ["trending", "story", "ai", "frontend", "backend"]


class FakeGemini:
    def __init__(self, monkeypatch, episodes=6):
        self.prompts, self.plans, self.episodes, self.missing = [], 0, episodes, set()
        self.cast = [{"name": "Hanuman", "look": "strong, holding a mace"}]
        monkeypatch.setenv("GEMINI_API_KEY", "k")
        monkeypatch.setattr(writer, "request_text", lambda *a, **k: "<rss/>")
        monkeypatch.setattr(writer, "request_json", self.api)

    def api(self, method, url, **kw):
        if "wikipedia.org" in url:
            title = kw["params"]["titles"]
            return {"query": {"pages": [{"extract": "" if title in self.missing else f"about {title} " * 100}]}}
        prompt = kw["json"]["contents"][0]["parts"][0]["text"]
        self.prompts.append(prompt)
        if prompt.startswith("Plan "):
            self.plans += 1
            answer = {"language": "hi", "wikipedia_title": "Whole", "cast": self.cast, "episodes": [
                {"title": f"E{i}", "summary": f"event {i}", "wikipedia_title": f"W{i}"} for i in range(1, self.episodes + 1)]}
        elif prompt.startswith("List the cast"):
            answer = {"cast": [{"name": "Rama", "look": "blue skin, golden crown"}]}
        elif prompt.startswith("Name "):
            answer = {"name": "Gilgamesh"}
        else:
            answer = {"title": "T", "caption_en": "English text", "caption_hi": "हिंदी", "hashtags": ["a", "b", "c"], "scenes": [scene()] * 6}
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]}


def next_episode(history, posts=None, slot=None):
    script = writer.write_script("epic", slot or CONFIG["slots"]["epic"], CONFIG, history, BANK)
    history.add(script.topic, "epic", {"instagram": "x"} if posts is None else posts, series=script.series)
    return script


def test_series_runs_in_order_then_moves_to_the_next_epic(monkeypatch, tmp_path):
    gemini = FakeGemini(monkeypatch)
    scripts = [next_episode(History(tmp_path / "h.json")) for _ in range(7)]  # reloaded each time, as on GitHub
    assert [s.series["name"] for s in scripts] == ["Ramayana"] * 6 + ["Mahabharata"]
    assert [s.series["episode"] for s in scripts] == [1, 2, 3, 4, 5, 6, 1]
    assert gemini.plans == 2 and scripts[2].title == "भाग 3: T" and scripts[2].caption.startswith("Ramayana | भाग 3/6")
    third = next(p for p in gemini.prompts if "part 3 of 6" in p)
    assert "2. E2: event 2" in third and "event 4" in third and "about W3" in third
    assert "final part" in next(p for p in gemini.prompts if "part 6 of 6" in p)
    assert all(len(s.hashtags) == 5 for s in scripts)
    assert scripts[2].caption.endswith("हिंदी\n\nEnglish text")


def test_test_runs_and_failed_posts_do_not_use_up_an_episode(monkeypatch, tmp_path):
    FakeGemini(monkeypatch)
    history = History(tmp_path / "h.json")
    assert next_episode(history, posts={}).series["episode"] == 1
    assert next_episode(history).series["episode"] == 1
    assert next_episode(history, posts={"instagram": "failed: bad"}).series["episode"] == 2
    assert next_episode(history).series["episode"] == 2
    assert next_episode(history).series["episode"] == 3


def test_series_list_end_and_missing_article(monkeypatch, tmp_path):
    gemini = FakeGemini(monkeypatch)
    gemini.missing.add("W2")
    slot, history = {**CONFIG["slots"]["epic"], "series": ["Ramayana"]}, History(tmp_path / "h.json")
    scripts = [next_episode(history, slot=slot) for _ in range(7)]
    assert "about Whole" in next(p for p in gemini.prompts if "part 2 of 6" in p)
    assert scripts[-1].series["name"] == "Gilgamesh"


def test_gemini_outage_pauses_the_series(monkeypatch, tmp_path):
    FakeGemini(monkeypatch)

    def down(*a, **k):
        raise http.ApiError("down")

    monkeypatch.setattr(writer, "request_json", down)
    with pytest.raises(RuntimeError, match="next episode waits"):
        next_episode(History(tmp_path / "h.json"))


def test_long_articles_are_cut_to_the_relevant_part():
    text = "\n".join(["Unrelated paragraph about something else entirely. " * 6] * 100 + ["Jatayu fights Ravana in the sky. " * 6])
    short = writer._relevant(text, "Jatayu fights Ravana")
    assert "Jatayu" in short and len(short) < writer.SOURCE_LIMIT + 200


def items(count):
    return [{"label": f"A fairly long label {i}", "icon": "server"} for i in range(count)]


VISUALS = [
    *({"kind": k, "heading": "Heading here", "items": items(n), "highlight": n} for k, sizes in {
        "flow": (2, 4), "fanout": (4, 6), "cycle": (3, 5), "steps": (2, 5), "layers": (2, 5), "term": (1,)}.items() for n in sizes),
    {"kind": "compare", "columns": [{"title": "Before", "points": ["a", "b"]}, {"title": "बाद में", "points": ["c"]}]},
    {"kind": "table", "columns": [{"title": "A", "points": ["1", "2"]}, {"title": "B", "points": ["3", "4"]}], "highlight": 9},
    {"kind": "code", "code": "SELECT name -- why\nFROM users\n\nWHERE id = 7;", "highlight": 4},
    {"kind": "code", "code": "x"},
]


@pytest.mark.parametrize("visual", VISUALS)
def test_every_diagram_draws(visual):
    s = Scene(**scene(visual=visual))
    assert s.visual
    canvas = cairo.ImageSurface(cairo.FORMAT_ARGB32, art.W, art.H)
    for index in (0, 1):
        painter = render.ScenePainter(render.SceneJob(s, index, 40, (), 3, "T", "@h", None, False, Path("x.mp4")))
        for n in (0, 12, 39):
            painter.frame(cairo.Context(canvas), n)


@pytest.mark.parametrize("visual", [
    {"kind": "flow", "items": items(1)}, {"kind": "fanout", "items": items(3)}, {"kind": "compare", "columns": []},
    {"kind": "table", "columns": [{"title": "A", "points": ["1"]}, {"title": "B", "points": ["1", "2"]}]},
    {"kind": "code", "code": "x" * 41}, {"kind": "term", "items": items(1)}, {"kind": "pie"}, "nonsense", None])
def test_broken_diagram_is_dropped_not_fatal(visual):
    assert Scene(**scene(visual=visual)).visual is None


def test_unknown_icon_and_font_coverage():
    s = Scene(**scene(visual={"kind": "term", "heading": "X", "items": [{"label": "y", "icon": "kubernetes-logo"}]}))
    assert s.visual.items[0].icon == "lightbulb"
    from PIL import ImageFont
    font = ImageFont.truetype(str(ROOT / "fonts" / "Icons.ttf"), 40)
    blank = bytes(font.getmask(chr(0xE000)))
    assert all(font.getmask(chr(c)).getbbox() and bytes(font.getmask(chr(c))) != blank for c in ICONS.values())


def commons(title, licence="pd", mime="image/jpeg", size=2000):
    return {"title": f"File:{title}.jpg", "imageinfo": [{
        "url": f"https://w/{title}", "thumburl": f"https://w/{title}/t", "mime": mime, "width": size, "height": size,
        "extmetadata": {"License": {"value": licence}, "ImageDescription": {"value": f"<b>{title}</b> described"}}}]}


def photo_world(monkeypatch, matches):
    buffer_ = io.BytesIO()
    Image.new("RGB", (900, 1300), "blue").save(buffer_, "JPEG")
    monkeypatch.setenv("PEXELS_API_KEY", "p")

    def api(method, url, **kw):
        if "pexels" in url:
            assert kw["headers"] == {"Authorization": "p"}
            q = kw["params"]["query"]
            return {"photos": [{"src": {"large2x": f"https://p/{q}/{i}"}, "alt": f"{q} {i}"} for i in range(2)]}
        return {"query": {"pages": [commons("Old press"), commons("Shared", "cc-by-sa-4.0"), commons("Site logo"), commons("Tiny", size=90),
                                    commons("Fair use", ""), commons("Free", "cc0")]}}

    prompts = []

    def choose(prompt, schema):
        prompts.append(prompt)
        return {"matches": matches}

    monkeypatch.setattr(photos, "request_json", api)
    monkeypatch.setattr(photos, "request_bytes", lambda *a, **k: buffer_.getvalue())
    script = make_script(source_title="Printing", scenes=[scene(photo_query="printing press"), scene(), scene(photo_query="ink"), scene()])
    return script, choose, prompts


def test_photos_are_free_checked_and_credited(monkeypatch, tmp_path):
    script, choose, prompts = photo_world(monkeypatch, [{"scene": 0, "picture": 0}, {"scene": 2, "picture": 4}])
    paths = photos.find_photos(script, tmp_path, choose)
    assert [p is not None for p in paths] == [True, False, True]  + [False]
    listed = prompts[0].split("PICTURES")[1]
    assert "Old press" in listed and "Free described" in listed and "ink 1" in listed
    assert not any(bad in listed for bad in ("Shared", "logo", "Tiny", "Fair use"))
    assert "Photos: Pexels" in script.full_caption()


def test_wrong_or_repeated_matches_are_ignored(monkeypatch, tmp_path):
    script, choose, _ = photo_world(monkeypatch, [
        {"scene": 1, "picture": 0}, {"scene": 0, "picture": 99}, {"scene": 0, "picture": 0}, {"scene": 2, "picture": 0}, {}])
    assert [p is not None for p in photos.find_photos(script, tmp_path, choose)] == [True, False, False, False]
    assert "Pexels" not in script.full_caption()


def test_photo_sources_down_is_not_fatal(monkeypatch, tmp_path):
    script, choose, _ = photo_world(monkeypatch, [])

    def down(*a, **k):
        raise http.ApiError("down")

    assert photos.find_photos(script, tmp_path, down) == [None] * 4
    monkeypatch.setattr(photos, "request_json", down)
    assert photos.find_photos(script, tmp_path, choose) == [None] * 4


def test_script_without_diagrams_is_rewritten(monkeypatch, tmp_path):
    gemini, good = FakeGemini(monkeypatch), VISUALS[0]
    answers = iter([None, good])
    original = gemini.api

    def api(method, url, **kw):
        body = original(method, url, **kw)
        if "wikipedia.org" in url:
            return body
        if gemini.prompts[-1].startswith("Choose"):
            answer = {"topic": "DNS", "wikipedia_title": "DNS", "language": "en"}
        else:
            answer = {"title": "T", "caption_en": "English text", "caption_hi": "हिंदी", "hashtags": ["a"], "scenes": [scene(visual=next(answers), photo_query="")] + [scene(visual=good)] * 5}
            if len(gemini.prompts) < 3:
                answer["scenes"] = [scene()] * 6
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]}

    monkeypatch.setattr(writer, "request_json", api)
    script = writer.write_script("backend", CONFIG["slots"]["backend"], CONFIG, History(tmp_path / "h.json"), BANK)
    assert script.caption == "English text\n\nहिंदी"
    assert all(s.visual for s in script.scenes) and script.source_title == "DNS"
    assert "fanout: 4-6 items" in gemini.prompts[-1] and "only for a scene about an everyday comparison" in gemini.prompts[-1]


def test_two_characters_and_name_plate_draw():
    canvas = cairo.ImageSurface(cairo.FORMAT_ARGB32, art.W, art.H)
    for i, name in enumerate(FIGURES):
        s = Scene(**scene(subject=name, partner=FIGURES[i - 1], tag="हनुमान", backdrop=BACKDROPS[i % len(BACKDROPS)]))
        painter = render.ScenePainter(render.SceneJob(s, 1, 30, (), i, "T", "@h", None, False, Path("x.mp4")))
        for n in (0, 15, 29):
            painter.frame(cairo.Context(canvas), n)
    odd = Scene(**scene(partner="helicopter", tag="a name that is much too long to fit"))
    assert odd.partner == "none" and odd.tag == ""


def test_running_series_gets_a_cast_once(monkeypatch, tmp_path):
    gemini = FakeGemini(monkeypatch)
    gemini.cast = []  # as planned by the earlier version
    history = History(tmp_path / "h.json")
    gemini_list = lambda: sum(p.startswith("List the cast") for p in gemini.prompts)
    first = next_episode(history)
    first.series["plan"].pop("cast")
    second, third = next_episode(history), next_episode(history)
    assert [s.series["episode"] for s in (second, third)] == [2, 3] and gemini.plans == 1
    assert gemini_list() == 2 and "plan" not in third.series
    assert "Rama: blue skin, golden crown" in gemini.prompts[-1] and "ten_headed_king: Ravana only" in gemini.prompts[-1]


def test_cast_failure_does_not_stop_the_episode(monkeypatch, tmp_path):
    gemini = FakeGemini(monkeypatch)
    gemini.cast = []
    original = gemini.api

    def api(method, url, **kw):
        if "List the cast" in str(kw.get("json")):
            raise http.ApiError("busy")
        return original(method, url, **kw)

    monkeypatch.setattr(writer, "request_json", api)
    assert next_episode(History(tmp_path / "h.json")).series["episode"] == 1
