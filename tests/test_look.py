"""Every Short gets a template of its own, and every template stays readable."""
import random
import re

import pytest

from src import look as L
from src.render import Line

TEXTS = ["She picks the boy up. Gently. She cradles him like he's hers.",
         "When the 7 other gorillas come closer, she keeps them away.", "Unbelievably extraordinarily brave."]


def _lines(tmp_path):
    lines, offsets = [], []
    for t in TEXTS:
        words = [(0.06 + k * .3, 0.3 + k * .3, w) for k, w in enumerate(t.split())]
        offsets.append(sum(x.dur + 0.06 for x in lines))
        lines.append(Line(t, tmp_path, len(words) * .3 + .1, words))
    return lines, offsets


def test_no_two_shorts_share_a_look():
    past = []
    for i in range(400):                                                 # as many as data/used_topics.json remembers
        look = L.pick({"slug": f"s{i}", "kind": "funny" if i % 3 == 0 else "true"}, past)
        past.append(look)
    assert len({L._key(p) for p in past}) == 400
    assert len({L._face(p) for p in past}) == 400
    for a, b in zip(past, past[1:]):                                     # neighbours differ in everything
        assert all(a[x] != b[x] for x in L.AXES), (a, b)
    for i in range(len(past) - 5):
        assert len({p["layout"] for p in past[i:i + 6]}) == 6
        assert len({p["palette"] for p in past[i:i + 6]}) == 6


def test_same_short_keeps_its_look_and_old_entries_are_fine(monkeypatch):
    script = {"slug": "goat", "kind": "funny"}
    first = L.pick(script, [])
    assert first == L.pick(script, []) and first["font"] in L.PLAYFUL
    assert L.pick({**script, "look": first}, [first]) == first
    monkeypatch.setattr(L, "load_json", lambda *_: [{"topic": "old, without a look"}, {"look": first}])
    assert L.history() == [first] and L.pick(script)["layout"] != first["layout"]


def test_look_and_angle_are_remembered(monkeypatch):
    from src import script as s
    saved = []
    monkeypatch.setattr(s, "load_json", lambda *_: [])
    monkeypatch.setattr(s, "save_json", lambda _, data: saved.extend(data))
    s.remember({"title": "A", "look": {"layout": "card"}, "angle": "letter"}, "v1")
    assert saved[0]["look"] == {"layout": "card"} and saved[0]["angle"] == "letter"


def test_colours_can_be_read():
    for name, p in L.PALETTES.items():
        assert L.contrast(p["ground"], p["ink"]) >= 4.5, name
        assert L.contrast(p["ground"], p["mark"]) >= 3, name
        assert L.contrast(p["accent"], L.on(p["accent"])) >= 4.5, name
        assert L.contrast(p["accent"], "#000000") >= 6, name            # on the picture it has a black edge
        assert sum(abs(a - b) for a, b in zip(L.rgb(p["ink"]), L.rgb(p["mark"]))) > 90, name


def _boxes(ass: str) -> list[tuple]:
    """(style of event, x0, x1, top) of every text event, measured in its own font."""
    out = []
    for row in ass.splitlines():
        if not row.startswith("Dialogue") or "\\p1" in row:
            continue
        text = row.split(",", 9)[9]
        m = re.search(r"\\an(\d)", text)
        pos = re.search(r"\\pos\((-?\d+),(-?\d+)\)|\\move\(-?\d+,-?\d+,(-?\d+),(-?\d+)", text)
        x, y = (int(pos[1]), int(pos[2])) if pos[1] else (int(pos[3]), int(pos[4]))
        font = next(f for f in L.FONT_NAMES if f"\\fn{L.family(f)}\\" in text)
        em = float(re.search(r"\\fs([\d.]+)", text)[1]) / L._metrics(font)[0]
        w = L.width(re.sub(r"\{.*?\}", "", text), font, em)
        x0 = {"7": x, "8": x - w / 2, "9": x - w}[m[1]]
        out.append((int(row.split(":")[1].split(",")[0]), x0, x0 + w, y))
    return out


@pytest.mark.parametrize("layout", list(L.LAYOUTS))
def test_text_stays_inside_the_screen_and_captions_never_move(tmp_path, layout):
    rnd = random.Random(layout)
    lines, offsets = _lines(tmp_path)
    hooks = ["Wait", "Nobody breathed 😂", "She's 74?!", "The extraordinary hippopotamus nobody remembers", "He never came back home"]
    for n, font in enumerate(L.FONT_NAMES):
        for m, style in enumerate(L.CAPTIONS):
            look = {a: rnd.choice(v) for a, v in L.AXES.items()} | {
                "layout": layout, "font": font, "captions": style, "opening": L.OPENINGS[(n + m) % len(L.OPENINGS)]}
            L.write_text(look, lines, offsets, tmp_path / "t.ass", hooks[(n + m) % 5], ("Genius animals #12", "Illustrative footage"),
                         "The rat who found 71 landmines and got a gold medal")
            ass = (tmp_path / "t.ass").read_text(encoding="utf-8")
            assert "\\fsc" not in ass and "\\t(" not in ass and "😂" not in ass
            for layer, x0, x1, _ in _boxes(ass):
                assert x0 >= 20 and x1 <= L.W - 20, (look, layer, x0, x1)
            caps = [r for r in ass.splitlines() if r.startswith("Dialogue: 2,")]
            tops = {re.search(r"\\pos\(-?\d+,(-?\d+)\)", r)[1] for r in caps}
            assert len(tops) <= (1 if style in L.ONE_LINE else 2)       # the first and the second line, always the same
            said = [re.sub(r"\{.*?\}", "", r.split(",", 9)[9]).upper() for r in caps]
            assert set(" ".join(said).split()) == set(" ".join(TEXTS).upper().split())
            box = L.Captions(look)
            assert box.top + box.step + box.pen.caps(box.em) < 1540     # above the title and buttons of the app


@pytest.mark.parametrize("change", L.CHANGES)
def test_scene_changes_hide_the_cut(tmp_path, change):
    look = {"change": change, "palette": "reef", "layout": "card"}
    events = L.change_events(look, [0.1, 3.0, 6.0])
    assert bool(events) == (change != "cut")
    x, y, w, h = L.LAYOUTS["card"]["win"]
    assert all(f"\\clip({x},{y},{x + w},{y + h})" in e for e in events)
    assert not any("0:00:00.0" in e or "0:00:00.1" in e for e in events)    # none at the very start: the loop stays clean


def test_frames_leave_the_picture_free(tmp_path):
    from PIL import Image
    for i, layout in enumerate(L.LAYOUTS):
        for pattern in (L.PATTERNS[i % 7], L.PATTERNS[(i + 3) % 7]):
            png = L.frame({"layout": layout, "palette": "moss", "pattern": pattern}, tmp_path / "f.png")
            if layout == "full":
                assert png is None
                continue
            img = Image.open(png)
            x, y, w, h = L.LAYOUTS[layout]["win"]
            assert h > w and not any(v % 2 for v in (x, y, w, h))
            assert img.size == (1080, 1920) and img.getpixel((x + w // 2, y + h // 2))[3] == 0


def test_music_and_sounds_differ(tmp_path):
    import numpy as np
    from src import soundtrack as s
    for mood in s.MOODS:
        house = s.compose(mood, "x", bars=2)
        for lead in L.LEADS[1:]:
            other = s.compose(mood, "x", bars=2, lead=lead)
            assert np.isfinite(other).all() and 0.5 < abs(other).max() <= 1 and not np.allclose(house, other)
    sizes = set()
    for style in L.SOUNDS:
        s.sfx_track(3.0, tmp_path / "s.wav", [1.0, 2.0], True, style=style)
        sizes.add((tmp_path / "s.wav").read_bytes())
    assert len(sizes) == len(L.SOUNDS)


def test_stories_change_the_way_they_are_told(monkeypatch):
    from src import story
    used = []
    monkeypatch.setattr(story, "load_json", lambda *_: used)
    for _ in range(30):
        angle = story.pick_angle()
        assert angle not in [u["angle"] for u in used[-5:]]
        used.append({"angle": angle})
    text = story._prompt({"id": "x", "kind": "true", "title_seed": "t", "facts": ["f"], "footage": ["dog"]}, "", "letter")
    assert story.ANGLES["letter"] in text
