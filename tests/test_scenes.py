"""Our own picture model: which lines get a picture, honest labels, and never a lost video."""
from pathlib import Path

from src import scenes

SCRIPT = ("title: The Gorilla Who Helped\nanimal: gorilla\nkind: true\nscenes: auto\ncharacter: a female gorilla\n\n"
          "She walks over to the boy. [scene: a gorilla walks over grass]\nEverybody at the railing goes quiet.\n"
          "Then she sits down next to him. [gorilla sitting]")


def _script():
    from src.studio import parse_script
    return parse_script(SCRIPT)


def _fake_engine(monkeypatch, tmp_path, fail=()):
    drawn = []

    def draw(text, out, seed):
        drawn.append(text)
        return None if len(drawn) in fail else Path(out)
    monkeypatch.setattr(scenes, "ready", lambda *a: True)
    monkeypatch.setattr(scenes, "draw", draw)
    monkeypatch.setattr(scenes, "describe", lambda s, lines: [x.setdefault("scene", x["text"]) for x in lines])
    return drawn


def test_script_tags():
    s = _script()
    assert s["scenes"] == "auto" and s["character"] == "a female gorilla"
    assert s["lines"][0]["scene"] == "a gorilla walks over grass" and "gorilla" in s["lines"][0]["footage"]
    assert "scene" not in s["lines"][2] and s["lines"][2]["footage"] == "gorilla sitting"


def test_real_clips_that_fit_stay(monkeypatch, tmp_path):
    drawn = _fake_engine(monkeypatch, tmp_path)
    s = _script()
    s["lines"][1]["moment"] = {"score": 5}
    s["lines"][2]["moment"] = {"score": 9}
    assert scenes.paint(s, tmp_path) == 2 and len(drawn) == 2
    assert "picture" not in s["lines"][2] and s["lines"][2]["moment"] and "moment" not in s["lines"][1]
    assert s["lines"][0]["label"] == "AI-generated scene" and s["synthetic"] is True and s["ai_scenes"] == "some"


def test_honest_labels(monkeypatch, tmp_path):
    from src.render import story_tag
    from src.upload import description
    _fake_engine(monkeypatch, tmp_path)
    s = _script()
    scenes.paint(s, tmp_path)
    assert story_tag(s) == ("True story", "AI-generated visuals")
    assert "AI-generated recreations" in description(s, [])
    s["ai_scenes"] = "some"
    assert "Some scenes" in story_tag(s)[1] and "real footage" in description(s, [])


def test_no_model_or_failed_pictures_keep_real_clips(monkeypatch, tmp_path):
    s = _script()
    monkeypatch.setenv("SCENE_HOME", str(tmp_path / "none"))
    assert scenes.paint(s, tmp_path) == 0 and not s.get("synthetic")
    _fake_engine(monkeypatch, tmp_path, fail=(1, 2, 3))
    assert scenes.paint(s, tmp_path) == 0 and not s.get("synthetic") and not s.get("ai_scenes")


def test_picture_becomes_a_moving_shot_of_the_exact_length(tmp_path):
    from PIL import Image
    from src.common import duration
    from src.illustrate import animate
    img = tmp_path / "p.png"
    Image.effect_noise((144, 256), 60).convert("RGB").save(img)
    animate(img, 1.0, 270, 480, tmp_path / "o.mp4", 0, 37, "AI-generated scene")
    assert abs(duration(tmp_path / "o.mp4") - 37 / 30) < 0.05


def test_binti_sample_parses():
    from src.common import ROOT
    from src.studio import parse_script, problems
    s = parse_script((ROOT / "studio/inbox/binti_jua_ai.txt").read_text(encoding="utf-8"))
    assert len({x["scene"] for x in s["lines"] if x.get("scene")}) == scenes.MAX_NEW and not problems(s)


def test_limit_goes_to_the_worst_lines(monkeypatch, tmp_path):
    _fake_engine(monkeypatch, tmp_path)
    monkeypatch.setattr(scenes, "MAX_NEW", 2)
    s = _script()
    s["lines"][1]["moment"], s["lines"][2]["moment"] = {"score": 6}, {"score": 2}
    assert scenes.paint(s, tmp_path) == 2
    assert s["lines"][0]["picture"] and s["lines"][2]["picture"] and s["lines"][1]["moment"]


def test_a_picture_is_drawn_only_once(monkeypatch, tmp_path):
    runs = []

    def engine(cmd, **kw):
        runs.append(cmd)
        Path(cmd[cmd.index("-o") + 1]).write_bytes(b"x" * 30000)
        return type("R", (), {"returncode": 0, "stderr": "", "stdout": ""})
    monkeypatch.setenv("SCENE_HOME", str(tmp_path))
    monkeypatch.setattr(scenes, "installed", lambda: True)
    monkeypatch.setattr(scenes.subprocess, "run", engine)
    assert scenes.draw("a gorilla", tmp_path / "a.png", 1) and scenes.draw("a gorilla", tmp_path / "b.png", 1)
    assert len(runs) == 1 and (tmp_path / "b.png").exists()


def test_animal_is_only_described_when_it_is_in_the_picture():
    s = _script()
    assert "a female gorilla" in scenes.prompt(s, "A gorilla walks over grass")
    crowd = scenes.prompt(s, "Visitors lean over a railing")
    assert "gorilla" not in crowd and "no animals" in crowd


def test_a_retry_asks_for_the_same_pictures(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(scenes, "ready", lambda *a: True)
    monkeypatch.setattr(scenes, "describe", lambda s, lines: [x.setdefault("scene", x["text"]) for x in lines])
    monkeypatch.setattr(scenes, "draw", lambda text, out, seed: asked.append((text, seed)) or out)
    for scores in ((1, 5), (5, 1)):                          # the real clips found can differ from run to run
        s = _script()
        s["lines"][1]["moment"], s["lines"][2]["moment"] = {"score": scores[0]}, {"score": scores[1]}
        scenes.paint(s, tmp_path)
    assert set(asked[:3]) == set(asked[3:]) and len(asked) == 6


def test_no_descriptions_for_lines_over_the_limit(monkeypatch, tmp_path):
    _fake_engine(monkeypatch, tmp_path)
    monkeypatch.setattr(scenes, "MAX_NEW", 1)
    s = _script()
    assert scenes.paint(s, tmp_path) == 1 and "scene" not in s["lines"][1] and "scene" not in s["lines"][2]


def test_story_scene_words_and_limits(monkeypatch):
    from src import seen
    monkeypatch.setattr(scenes, "per_story", lambda: 2)
    real, own = {"shot": "S1", "text": "a"}, {"scene": "x", "text": "b"}
    assert seen._drawn("climbs, or stands on something high", "goat", [real]) == "A wild goat climbs, in its natural habitat"
    assert seen._drawn("a young goat walks, runs or jumps", "goat", [real]).startswith("A young goat walks")
    assert seen._drawn("eats or holds food", "sea otter", [real]).startswith("A wild sea otter eats,")
    assert seen._drawn("*", "goat", [real]) is None and seen._drawn("climbs", "goat", []) is None
    assert seen._drawn("climbs", "goat", [real, own]) is None                       # never two in a row
    assert seen._drawn("climbs", "goat", [real, own, real, own, real]) is None      # at most two
    assert seen._drawn("climbs", "goat", [real], "word " * 30) is None                # one still picture for too long
    monkeypatch.setattr(scenes, "per_story", lambda: 0)
    assert seen._drawn("climbs", "goat", [real]) is None


def test_failed_scene_takes_its_line_and_what_follows_from_it(monkeypatch, tmp_path):
    monkeypatch.setattr(scenes, "WORK", tmp_path)
    monkeypatch.setattr(scenes, "ready", lambda: False)
    s = {"slug": "s", "lines": [{"text": "one", "moment": {}}, {"text": "two", "scene": "x"},
                                {"text": "so three", "goes_on": True, "moment": {}}, {"text": "four", "moment": {}}]}
    scenes.fill(s)
    assert [x["text"] for x in s["lines"]] == ["one", "four"]
    hand = _script() | {"scenes": None}
    scenes.fill(hand)
    assert len(hand["lines"]) == 3 and not hand.get("synthetic")            # written by hand: these lines get clips


def test_daily_story_has_few_scenes_and_only_checked_ones(monkeypatch, tmp_path):
    drawn = _fake_engine(monkeypatch, tmp_path)
    monkeypatch.setattr(scenes, "WORK", tmp_path)
    monkeypatch.setitem(scenes.SET, "perStory", 2)
    for good in (True, False):
        drawn.clear()
        monkeypatch.setattr(scenes, "looks_right", lambda *a, good=good: good)
        s = _script()
        for x in s["lines"]:
            x["scene"] = f"A gorilla: {x['text']}"
        s["lines"].append({"text": "Shown by a clip.", "footage": "gorilla"})
        scenes.fill(s)
        assert len(drawn) == (2 if good else 4) and sum(1 for x in s["lines"] if x.get("picture")) == (2 if good else 0)
        assert bool(s.get("synthetic")) is good


def test_a_story_nobody_filmed_is_told_in_scenes_only(monkeypatch, tmp_path):
    monkeypatch.setattr(scenes, "WORK", tmp_path)
    monkeypatch.setitem(scenes.SET, "perStory", 3)
    for refused, told in (("s1", True), ("s1 s2", False)):
        drawn = _fake_engine(monkeypatch, tmp_path)
        monkeypatch.setattr(scenes, "looks_right", lambda p, a, what, refused=refused: what not in refused.split())
        s = {"slug": "s", "hand_written": True, "footage_seed": ["dog"], "lines": [{"text": str(i), "scene": f"s{i % 5}"} for i in range(8)]}
        scenes.fill(s)
        assert len(drawn) == 5 + len(refused.split())                    # a refused one gets one more try
        assert all(x.get("picture") for x in s["lines"]) is told
        assert not told or (s["lines"][1]["picture"] == s["lines"][0]["picture"] and s["ai_scenes"] == "all")


def test_viewer_must_find_no_mistake(monkeypatch, tmp_path):
    from PIL import Image
    from src import match
    Image.new("RGB", (768, 1344)).save(tmp_path / "p.png")
    for answer, good in ((None, False), ({"shows_it": True, "mistake": "five legs"}, False), ({"shows_it": False, "mistake": ""}, False),
                         ({"shows_it": True, "mistake": "none"}, True)):
        monkeypatch.setattr(match, "_ask", lambda *a, answer=answer: answer)
        assert scenes.looks_right(tmp_path / "p.png", "goat", "a goat climbs") is good


def test_cloudflare_draws_and_stops_when_the_day_is_used_up(monkeypatch, tmp_path):
    import base64
    import io
    import json
    import urllib.error
    from PIL import Image
    buf = io.BytesIO()
    Image.effect_noise((200, 300), 60).convert("RGB").save(buf, "JPEG")
    answers = [json.dumps({"result": {"image": base64.b64encode(buf.getvalue()).decode()}}).encode(), None]

    def urlopen(req, timeout):
        raw = answers.pop(0)
        if raw is None:
            raise urllib.error.HTTPError(req.full_url, 429, "used", {}, io.BytesIO(b"daily free allocation"))
        return io.BytesIO(raw)
    monkeypatch.setenv("CF_ACCOUNT_ID", "a")
    monkeypatch.setenv("CF_API_TOKEN", "t")
    monkeypatch.setenv("SCENE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(scenes, "_off", [])
    monkeypatch.setattr(scenes.urllib.request, "urlopen", urlopen)
    monkeypatch.setitem(scenes.SET, "perStory", 2)
    assert scenes.per_story() == 2 and scenes.draw("a goat", tmp_path / "a.png", 1) and Image.open(tmp_path / "a.png").size == (200, 300)
    assert scenes.draw("a cow", tmp_path / "b.png", 1) is None and scenes.per_story() == 0


def test_two_videos_never_share_a_picture(monkeypatch, tmp_path):
    seeds = []
    monkeypatch.setattr(scenes, "ready", lambda *a: True)
    monkeypatch.setattr(scenes, "draw", lambda text, out, seed: seeds.append(seed) or out)
    for slug in ("one", "two", "one"):
        s = _script()
        s["scenes"], s["slug"] = None, slug
        scenes.paint(s, tmp_path)
    assert seeds[0] != seeds[1] and seeds[0] == seeds[2]
