"""Every long video gets a wide template of its own, and every template stays readable."""
import random
import re

import pytest

from src import look as L, look_long as W
from src.render import Line

TITLES = ["Moko", "The Four-Pound Dog and the Pipe", "The Extraordinary Hippopotamus Who Chose a Grandfather Tortoise"]


def _look(**fixed):
    rnd = random.Random(str(fixed))
    return {a: rnd.choice(v) for a, v in W.AXES.items()} | fixed


def _boxes(rows):
    for row in rows:
        text = row.split(",", 9)[9]
        if "\\p1" in text:
            continue
        x, y = map(int, re.search(r"\\pos\((-?\d+),(-?\d+)\)", text).groups())
        font = next(f for f in L.FONT_NAMES if f"\\fn{L.family(f)}\\" in text)
        em = float(re.search(r"\\fs([\d.]+)", text)[1]) / L._metrics(font)[0]
        w = L.width(re.sub(r"\{.*?\}", "", text), font, em)
        x0 = {"7": x, "8": x - w / 2, "9": x - w}[re.search(r"\\an(\d)", text)[1]]
        yield x0, x0 + w, y + L.Pen(font).lead(em), y + L.Pen(font).lead(em) + L.Pen(font).caps(em)


def test_no_two_long_videos_share_a_look():
    past = []
    for i in range(150):                                             # more than a year of long videos
        past.append(W.pick({"slug": f"v{i}"}, past))
    assert len({tuple(p[a] for a in W.AXES) for p in past}) == 150
    for a, b in zip(past, past[1:]):
        assert all(a[x] != b[x] for x in W.AXES)
    for i in range(145):
        assert len({p["layout"] for p in past[i:i + 6]}) == 6
    assert len({(p["layout"], p["palette"], p["card"]) for p in past}) == 150


def test_shorts_and_long_videos_keep_separate_histories(monkeypatch):
    short, long = {"layout": "card"}, {"layout": "side"}
    monkeypatch.setattr(L, "load_json", lambda *_: [{"type": "short", "look": short}, {"type": "long", "look": long},
                                                    {"type": "long"}])
    assert L.history() == [short] and L.history("long") == [long]


@pytest.mark.parametrize("layout", list(W.LAYOUTS))
def test_text_stays_inside_the_screen(tmp_path, layout):
    text = "She picks the boy up. Gently. When the 7 other gorillas come closer, she keeps them away from him."
    words = [(k * .3, k * .3 + .25, w) for k, w in enumerate(text.split())]
    lines = [Line(text, tmp_path, 6.0, words)] * 5
    offsets = [i * 6.25 for i in range(5)]
    chapters = [(o, t) for o, t in zip(offsets[1:4], TITLES)]
    x, y, w, h = W.LAYOUTS[layout]["win"]
    for font in L.SERIOUS:
        for i, style in enumerate(W.CAPTIONS):
            for card in (W.CARDS[i % 6], W.CARDS[(i + 3) % 6]):
                look = _look(layout=layout, font=font, captions=style, card=card)
                W.write_text(look, lines, offsets, tmp_path / "t.ass", ("True story", "Illustrative footage"), chapters)
                ass = (tmp_path / "t.ass").read_text(encoding="utf-8")
                assert "PlayResX: 1920" in ass and "\\t(" not in ass
                rows = [r for r in ass.splitlines() if r.startswith("Dialogue")]
                for x0, x1, top, bottom in _boxes(rows):
                    assert 20 <= x0 and x1 <= 1900 and 15 <= top and bottom <= 1065, (look, x0, x1, top, bottom)
                caps = [r for r in rows if r.startswith("Dialogue: 2,")]
                assert len({re.search(r"\\pos\(\d+,(\d+)\)", r)[1] for r in caps}) == 1      # always at one height
                said = " ".join(re.sub(r"\{.*?\}", "", r.split(",", 9)[9]) for r in caps)
                assert said.upper().split() == text.upper().split() * 5
                cards = [r for r in rows if r.startswith("Dialogue: 4,")]
                for x0, x1, top, bottom in _boxes(cards):                                    # the title stays in the picture
                    assert x <= x0 and x1 <= x + w and y <= top and bottom <= W.LAYOUTS[layout]["cap"][1] - 20


def test_frames_leave_the_picture_free(tmp_path):
    from PIL import Image
    for i, layout in enumerate(W.LAYOUTS):
        png = W.frame(_look(layout=layout, pattern=L.PATTERNS[i % 7]), tmp_path / "f.png")
        x, y, w, h = W.LAYOUTS[layout]["win"]
        assert w > h and not any(v % 2 for v in (x, y, w, h))
        if png:
            img = Image.open(png)
            assert img.size == (1920, 1080) and img.getpixel((x + w // 2, y + h // 2))[3] == 0


def test_thumbnails(tmp_path):
    from PIL import Image
    for thumb in W.THUMBS:
        for text in ("It really happened", "9 YEARS", "", "Extraordinary hippopotamus friendships"):
            plain = Image.new("RGB", (1280, 720), "#557755")
            done = W.thumbnail(_look(thumb=thumb), plain.copy(), text)
            assert done.size == (1280, 720) and (done.tobytes() != plain.tobytes()) == bool(text)


def test_a_cut_off_render_goes_on_in_the_same_look(tmp_path, monkeypatch):
    from src import render
    seen = []
    monkeypatch.setattr(render, "WORK", tmp_path)

    def stop(*a, **k):
        raise RuntimeError("PC switched off")
    monkeypatch.setattr(render, "_voice_once", stop)
    script = {"slug": "x", "title": "X", "intro": "a", "outro": "b", "voice": "v", "chapters": [
        {"heading": "H", "lines": [{"text": "c", "footage": "dog"}]}]}
    for past in ([], [{"layout": "side", "palette": "reef"}]):       # another video came out in between
        monkeypatch.setattr(W, "history", lambda kind, past=past: past)
        fresh = {**script}
        with pytest.raises(RuntimeError):
            render.render_long(fresh)
        seen.append(fresh["look"])
    assert seen[0] == seen[1] and set(W.AXES) <= set(seen[0])
