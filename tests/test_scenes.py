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
    monkeypatch.setattr(scenes, "ready", lambda: True)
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
    assert s["synthetic"] is True and s["ai_scenes"] == "some"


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
    animate(img, 1.0, 270, 480, tmp_path / "o.mp4", 0, 37)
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
    monkeypatch.setattr(scenes, "ready", lambda: True)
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
