"""Thumbnails: the words, the picture that is picked and what YouTube is asked."""
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from src import thumb as T
from src import upload as U


def _animal(box=(500, 200, 1300, 1080), size=(1920, 1080)):
    img = Image.fromarray(np.random.default_rng(1).integers(60, 200, (size[1], size[0], 3), np.uint8))
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).ellipse(box, fill=255)
    return img, mask


@pytest.mark.parametrize("text,lines", [
    ("HUMANS|*GAVE UP", [("HUMANS", False), ("GAVE UP", True)]),
    ("22 years later", [("22 YEARS", False), ("LATER", True)]),
    ("4 POUNDS. ONE MISSION.", [("4 POUNDS.", False), ("ONE MISSION.", True)]),
    ("Hero 🐶", [("HERO", True)]),
    ("", []),
])
def test_split(text, lines):
    assert T.split(text) == lines


@pytest.mark.parametrize("size", [T.LONG, T.SHORT])
@pytest.mark.parametrize("box", [(500, 200, 1300, 1080), (0, 400, 1000, 700), (900, -200, 2100, 1300), (800, 100, 900, 1000)])
def test_every_shape_fits(size, box):
    img, mask = _animal(box)
    for text in ("22 YEARS LATER", ""):
        assert T.compose(img, mask, text, size, "a-story").size == size
    assert T.compose(img, None, "HERO", size, "a-story", playful=True).size == size


def test_big_whole_animal_wins():
    img, mask = _animal()
    small = _animal((800, 400, 950, 520))
    cut = _animal((-200, -300, 2100, 700))
    assert T.score(img, mask) > max(T.score(*small), T.score(*cut))
    assert T.score(img, None) == 0


def test_a_broken_clip_never_stops_a_video(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"no video")
    assert T.make([bad], "HERO", tmp_path / "t.jpg", T.SHORT) is None
    assert T.make([], "HERO", tmp_path / "t.jpg", T.SHORT) is None


class _YT:
    def __init__(self, states, broken=False):
        self.states, self.calls, self.broken = list(states), [], broken

    def videos(self):
        return self

    def thumbnails(self):
        return self

    def list(self, **_):
        self.answer = {"items": [{"processingDetails": {"processingStatus": self.states.pop(0)}}]}
        self.calls.append("ask")
        return self

    def set(self, **_):
        self.answer = {}
        self.calls.append("set")
        if self.broken:
            raise RuntimeError("not allowed")
        return self

    def execute(self):
        return self.answer


def test_a_short_is_processed_first(tmp_path):
    pic = tmp_path / "t.jpg"
    Image.new("RGB", (9, 16)).save(pic)
    yt = _YT(["processing", "processing", "succeeded"])
    assert U.set_thumbnail(yt, "x", Path(pic), wait=True, pause=0) and yt.calls == ["ask"] * 3 + ["set"]
    yt = _YT([])
    assert U.set_thumbnail(yt, "x", Path(pic)) and yt.calls == ["set"]
    assert not U.set_thumbnail(_YT([], broken=True), "x", Path(pic))


@pytest.mark.parametrize("answer,expected", [
    ('{"best": [2, 4, 2]}', [1, 3]), ('{"best": []}', []), ('{"best": [9, 1]}', [0]), ("no idea", [])])
def test_the_viewer_picks_the_faces(monkeypatch, answer, expected):
    from src import match
    monkeypatch.setattr(match, "_eyes", lambda allow_groq=True: iter([("test-model", "url", "key")]))
    monkeypatch.setattr(match, "_off", {})
    monkeypatch.setattr(match, "_chat", lambda *a: answer)
    assert T.ask_viewer([Image.new("RGB", (640, 360))] * 4) == expected


def test_a_liked_face_wins_and_the_score_is_the_fallback(monkeypatch):
    big, small, flat = _animal(), _animal((800, 400, 1150, 720)), _animal()
    masks = {id(big[0]): big[1], id(small[0]): small[1], id(flat[0]): None}
    monkeypatch.setattr(T, "cutout", lambda img: masks[id(img)])
    pictures = [(0.9, small[0]), (0.5, flat[0]), (0.1, big[0])]
    monkeypatch.setattr(T, "ask_viewer", lambda pictures, query: [])
    assert T.best(pictures)[0] is big[0]
    monkeypatch.setattr(T, "ask_viewer", lambda pictures, query: [1, 0])          # the first one cannot be cut out
    assert T.best(pictures)[0] is small[0]
