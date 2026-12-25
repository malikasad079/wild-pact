from pathlib import Path

from src import demand, framing, story, studio, weekly
from src.pipeline import _come_back


def _track(box, conf=0.9, w=1920, h=1080, dur=8.0, empty_until=0.0):
    pts = [(t + 0.25, box, 0.0 if t < empty_until else conf) for t in [i * 0.5 for i in range(int(dur * 2))]]
    return {"dur": dur, "w": w, "h": h, "points": pts}


def _covers(p, box, w=1920):
    """Share of the animal's width inside the crop, at the worst moment of the shot."""
    a, b = box[0] * w, box[2] * w
    return min((min(b, x + p["cw"]) - max(a, x)) / (b - a) for x, _ in p["path"])


def test_crop_stays_on_the_animal_wherever_it_stands():
    for x in (0.0, 0.2, 0.4, 0.6, 0.8):
        box = (x, 0.3, x + 0.2, 0.9)
        p = framing.plan(_track(box), 2.0, 1080, 1920)
        assert _covers(p, box) > 0.95 and not p["fit"], (x, p)
        for px, py in p["path"]:
            assert 0 <= px <= 1920 - p["cw"] + 0.01 and 0 <= py <= 1080 - p["ch"] + 0.01


def test_wide_animal_gets_a_wider_view():
    box = (0.2, 0.2, 0.75, 0.9)
    p = framing.plan(_track(box), 2.0, 1080, 1920)
    assert p["fit"] and _covers(p, box) > 0.85
    assert "overlay" in framing.filters(p, 2.0, 1080, 1920, "null")


def test_shot_waits_until_the_animal_appears_and_varies():
    t = _track((0.4, 0.3, 0.6, 0.9), empty_until=5.0)
    p = framing.plan(t, 2.0, 1080, 1920)
    assert p["start"] >= 4.5
    full = _track((0.4, 0.3, 0.6, 0.9))
    assert abs(framing.plan(full, 2.0, 1080, 1920, [0.0])["start"]) >= 1.9     # second use: another moment


def test_empty_clip_dropped_only_for_known_animals(monkeypatch):
    monkeypatch.setattr(framing, "_session", lambda: object())
    empty = _track((0.2, 0.2, 0.8, 0.8), conf=0.0)
    assert not framing.usable(empty, "goat jumping")
    assert framing.usable(empty, "red crab") and framing.usable(empty, "whale calf")
    monkeypatch.setattr(framing, "_session", lambda: None)
    assert framing.usable(empty, "goat jumping")                               # no detector: never drop


def test_demand_prefers_searched_ideas(monkeypatch):
    monkeypatch.setattr(demand, "suggest", lambda q, hl, gl: ["why do cats meow", "why do cats meow at night",
                                                              "cat meow song"] if "meow" in q else [])
    idea = {"id": "a", "search": ["why do cats meow"], "footage": ["cat"]}
    assert demand.searches(idea) == ["why do cats meow", "why do cats meow at night"]
    assert "why do cats meow" in demand.brief(idea) and demand.brief({"id": "zz", "footage": ["eel"]}) == ""
    assert demand.choose([idea])["id"] == "a"


def test_queue_scripts_are_ready_and_tease_the_next(monkeypatch, tmp_path):
    files = sorted(studio.QUEUE.glob("*.txt"))
    for f in files:
        s = studio.parse_script(f.read_text(encoding="utf-8"))
        assert not studio.problems(s), f.name
        if s["kind"] in ("pet", "trained"):
            assert s["illustrative"] and s["format"].startswith("story_")
    for name, text in (("1.txt", "title: A\n\nOne line."), ("2.txt", "kind: funny\nteaser: no\n\nLine."),
                       ("3.txt", "teaser: The next one\n\nLine.")):
        (tmp_path / name).write_text(text, encoding="utf-8")
    monkeypatch.setattr(studio, "QUEUE", tmp_path)
    assert studio.teaser_after(tmp_path / "1.txt") == "The next one"
    assert studio.teaser_after(tmp_path / "3.txt") == ""


def test_series_number_and_label():
    from src.render import story_tag
    from src.upload import playlist_for
    s = {"kind": "pet", "type": "short", "format": "story_pet", "illustrative": True}
    _come_back(s, None)
    assert s["episode"] >= 1 and story_tag(s)[0].endswith(f"#{s['episode']}")
    assert "Genius" in playlist_for(s)
    funny = {"kind": "funny"}
    _come_back(funny, None)
    assert "next_up" not in funny and "episode" not in funny


def test_weekly_never_learns_rescue_bait():
    assert weekly.safe(["Use emotional rescued/family angles", "Open on the action"]) == ["Open on the action"]


def test_pet_stories_use_only_their_facts():
    s = story.pick_story(story_id="dog-yawn")
    assert story.number_problems({"title": "", "lines": [{"text": "500 dogs yawned"}]}, s)


def test_a_butterfly_can_never_play_the_goat():
    assert framing.BIRD not in framing.classes_for("goat jumping")
    assert framing.classes_for("elephant calf") == (framing.ELEPHANT,)
    assert framing.classes_for("red crab") == framing.ANIMAL_CLASSES and not framing.expects_animal("whale calf")


def test_no_footage_means_another_animal_not_a_wrong_picture(monkeypatch):
    from src import funny, pipeline, render, studio as st
    monkeypatch.setattr(st, "next_queued", lambda funny: None)
    made = []

    def write(seed=None):
        made.append(seed)
        return {"title": f"T{len(made)}", "kind": "funny", "format": "funny_pov", "voice": "v", "lines": []}

    def render_short(script):
        if len(made) == 1:
            raise render.NoFootage("no goats")
        return {"video": Path("x.mp4"), "duration": 20.0, "credits": []}
    monkeypatch.setattr(funny, "write_funny_short", write)
    monkeypatch.setattr(render, "render_short", render_short)
    monkeypatch.setattr(pipeline, "_seo_preview", lambda s, r: None)
    monkeypatch.setattr(pipeline, "save_json", lambda p, s: None)
    assert pipeline.do_funny(True, seed="goat-parkour") == 0 and made == ["goat-parkour", None]


def test_a_clip_is_never_shown_in_a_second_video(monkeypatch):
    from src import footage
    clips = [{"id": f"p-{i}", "text": "goat", "w": 1080, "h": 1920, "dur": 8} for i in range(3)]
    monkeypatch.setattr(footage, "load_json", lambda p, d: {"p-0": 50.0, "p-1": 10.0, "c-0": 1.0})          # years old
    monkeypatch.setattr(footage, "search_pexels", lambda q, p: list(clips))
    monkeypatch.setattr(footage, "search_pixabay", lambda q, p: [])
    monkeypatch.setattr(footage, "search_commons", lambda q, p: [{**clips[0], "id": "c-0"}, {**clips[0], "id": "c-1"}])
    assert [c["id"] for c in footage.find_clips("goat", True, need=3)] == ["p-2"]
    assert [c["id"] for c in footage.find_clips("goat", True, need=3, exclude={"p-2"})] == ["c-1"]     # the next library
    assert footage.find_clips("goat", True, need=3, exclude={"p-2", "c-1"}) == []
    monkeypatch.setattr(footage, "again_for", {"p-1"})                       # the remake of a faulty video may show it
    assert {c["id"] for c in footage.find_clips("goat", True, need=3)} == {"p-1", "p-2"}


def test_a_clean_draft_survives_a_busy_writer(monkeypatch):
    draft = {"title": "A Slow Blink Is a Smile", "lines": [{"text": "Your cat smiled.", "footage": "cat"}]}
    replies = iter([(draft, "t")])

    def gen(*a, **k):
        try:
            return next(replies)
        except StopIteration:
            raise story.LLMError("429")
    monkeypatch.setattr(story, "generate_json", gen)
    monkeypatch.setattr(story, "critique", lambda s, d: {"hook": 7, "arc": 7, "emotion": 7, "title": 7, "accuracy": 10})
    monkeypatch.setattr(story.demand, "suggest", lambda *a: [])
    out = story.write_story_short(story.pick_story(story_id="cat-slow-blink"))
    assert out["title"] == draft["title"] and out["illustrative"]
