"""Photographs of the real animal: only free ones, shown whole, credited, and never a lost video."""
import json

import pytest

from src import real

FREE = {"id": "bear-1", "url": "https://x/b.jpg", "page": "https://x/b", "credit": "Archive", "license": "Public domain", "shows": "the bear"}


@pytest.fixture
def photos(monkeypatch, tmp_path):
    f = tmp_path / "photos.json"
    f.write_text(json.dumps({"photos": [FREE, {**FREE, "id": "bear-2", "license": "CC BY-NC 2.0"}]}))
    monkeypatch.setattr(real, "PHOTOS", f)
    monkeypatch.setattr(real, "WORK", tmp_path)


def _script():
    from src.studio import parse_script
    return parse_script("title: Bear\nanimal: brown bear\nkind: true\n\nThis bear is a soldier. [photo bear-1]\n"
                        "He carries crates. [bear standing] [scene: a bear carries a crate]\nHe walks home. [bear walking]")


def test_tags(photos):
    lines = _script()["lines"]
    assert lines[0]["photo"] == "bear-1" and lines[0]["footage"] == "brown bear" and lines[0]["text"] == "This bear is a soldier."
    assert lines[1]["footage"] == "bear standing" and lines[1]["scene"] == "a bear carries a crate" and "photo" not in lines[1]
    with pytest.raises(ValueError):
        real.photo("bear-2")
    with pytest.raises(ValueError):
        real.photo("nobody")


def test_labels_and_credit(photos, monkeypatch):
    from src.render import story_tag
    from src.upload import description
    monkeypatch.setattr(real, "_load", lambda p, out: True)
    s = _script()
    assert real.fetch(s) == 1 and s["lines"][0]["picture"].endswith("real_bear-1.jpg")
    assert s["lines"][0]["label"] == "Real photo"
    assert not s.get("synthetic") and story_tag(s)[1] == "Real photos and illustrative footage"
    s["lines"] = s["lines"][:1]
    assert story_tag(s)[1] == "Real photos"
    text = description(s, [])
    assert "the bear: Archive, Public domain, https://x/b" in text and "show the real animal" in text
    assert "other animals in the same situation" in real.about([{"other_animal": True}])


def test_a_photo_that_cannot_be_loaded_leaves_the_line_to_a_clip(photos, monkeypatch):
    monkeypatch.setattr(real, "_load", lambda p, out: False)
    s = _script()
    assert real.fetch(s) == 0 and "picture" not in s["lines"][0] and not s["photos"]


def test_lines_with_a_picture_need_no_clip(photos, monkeypatch):
    from src import match
    asked = []
    monkeypatch.setattr(match, "library", lambda q, **kw: asked.extend(q) or [])
    s = _script()
    s["lines"][0]["picture"] = s["lines"][1]["picture"] = "x.jpg"
    s.pop("footage_seed")
    match.align(s)
    assert asked == ["bear walking"]


@pytest.mark.parametrize("size", [(400, 250), (250, 400), (300, 300)])
def test_photo_fills_the_line_exactly(tmp_path, size):
    from PIL import Image
    from src.common import duration
    Image.effect_noise(size, 60).convert("RGB").save(tmp_path / "p.jpg")
    real.show(tmp_path / "p.jpg", 270, 480, tmp_path / "o.mp4", 0, 37, label="Real photo")
    assert abs(duration(tmp_path / "o.mp4") - 37 / 30) < 0.05


def test_every_listed_photo_is_free_and_used_by_one_story_only():
    from src.common import ROOT
    listed = [p["id"] for p in json.loads((ROOT / "content" / "real_photos.json").read_text(encoding="utf-8"))["photos"]]
    assert len(set(listed)) == len(listed)
    for name in listed:
        assert real.photo(name)["page"].startswith("https://")


def test_waiting_stories_ask_for_photos_and_scenes_we_can_show():
    from src import scenes
    from src.common import ROOT
    from src.studio import parse_script, problems
    for f in sorted((ROOT / "studio" / "queue").glob("*.txt")):
        s = parse_script(f.read_text(encoding="utf-8"))
        assert not problems(s), f.name
        whole = all(x.get("scene") or x.get("photo") for x in s["lines"])              # no clip exists: told in scenes only
        most = scenes.MAX_NEW if whole else int(scenes.SET["perStory"])
        assert len({x["scene"] for x in s["lines"] if x.get("scene")}) <= most, f.name
        assert not any("[" in x["text"] or "]" in x["footage"] for x in s["lines"]), f.name
