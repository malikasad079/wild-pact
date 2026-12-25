"""The first second decides: opening shot, opening-title test, and a weekly review that learns from who stayed."""
from pathlib import Path

import numpy as np

from src import framing, look as L, render, studio, weekly


def _opening(monkeypatch, light, hits, query="elephant"):
    rng = np.random.default_rng(1)
    pic = np.clip(rng.normal(light, 50, (5, framing.SIZE, framing.SIZE, 3)), 0, 255).astype(np.uint8)
    seq = iter(hits)
    monkeypatch.setattr(framing, "duration", lambda p: 3.0)
    monkeypatch.setattr(framing, "dimensions", lambda p: (1080, 1920))
    monkeypatch.setattr(framing, "_frames", lambda *a: pic)
    monkeypatch.setattr(framing, "_session", lambda: object())
    monkeypatch.setattr(framing, "_detect", lambda *a: next(seq))
    return framing.opening(Path("x.mp4"), query)


def test_opening_prefers_a_bright_animal_from_the_first_frame(monkeypatch):
    hit = ((0.2, 0.3, 0.8, 0.9), 0.9)
    good = _opening(monkeypatch, 130, [hit] * 5)
    late = _opening(monkeypatch, 130, [None, hit, hit, hit, hit])
    dark = _opening(monkeypatch, 15, [hit] * 5)
    empty = _opening(monkeypatch, 130, [None] * 5)
    assert good >= framing.OPEN_OK > late > empty and good > dark
    assert _opening(monkeypatch, 130, [None] * 5, "red crab") > empty          # unknown to the detector: only the light counts


def _build(monkeypatch, tmp_path, marks, moment=None, found=("a", "b", "c")):
    """build_shots with everything around it replaced: which clip opens the Short?"""
    clips = {i: {"id": i, "credit": i, "license": "free"} for i in ("a", "b", "c", "m")}
    used = []
    monkeypatch.setattr(render, "find_clips", lambda *a, **k: [clips[i] for i in found])
    monkeypatch.setattr(render, "download", lambda c: tmp_path / f"{c['id']}.mp4")
    monkeypatch.setattr(render, "_good_clip", lambda *a: True)
    monkeypatch.setattr(render, "_worth_showing", lambda *a: True)
    monkeypatch.setattr(render, "_too_dark", lambda *a: False)
    monkeypatch.setattr(render, "_ambience", lambda *a: True)
    monkeypatch.setattr(render, "mark_used", lambda *a: None)
    monkeypatch.setattr(framing, "report", lambda *a: None)
    monkeypatch.setattr(framing, "opening", lambda p, q: marks[used[-1][0]])
    monkeypatch.setattr(render, "_shot", lambda src, dur, w, h, out, avoid, query="", window=None, *a, **k:
                        used.append((src.stem, out.name, window)))
    line = render.Line("An elephant.", tmp_path, 2.0, [])
    m = {"clip": clips["m"], "start": 1.0, "end": 4.0} if moment else None
    render.build_shots([line], ["elephant"], [], 1080, 1920, 3.0, tmp_path, moments=[m])
    return [u for u in used if u[1] == "shot000.mp4"]


def test_the_best_opening_goes_first(monkeypatch, tmp_path):
    assert _build(monkeypatch, tmp_path, {"a": .3, "b": .9, "c": .5})[0][0] == "b"
    # the shot that fits the words is kept when it opens well, replaced when it does not, and used if nothing else is there
    assert _build(monkeypatch, tmp_path, {"m": .8, "a": .9, "b": .9, "c": .9}, True) == [("m", "shot000.mp4", (1.0, 4.0))]
    assert _build(monkeypatch, tmp_path, {"m": .2, "a": .3, "b": .9, "c": .5}, True)[0][0] == "b"
    assert _build(monkeypatch, tmp_path, {"m": .5, "a": .3, "b": .2, "c": .5}, True) == [("m", "shot000.mp4", (1.0, 4.0))]
    assert _build(monkeypatch, tmp_path, {"m": .1}, True, found=()) == [("m", "shot000.mp4", (1.0, 4.0))]


def test_every_other_short_opens_without_a_title(monkeypatch, tmp_path):
    past = []
    for i in range(12):
        past.append(L.pick({"slug": f"s{i}", "kind": "funny" if i % 2 else "true"}, past))
    for group in ("story", "funny"):
        assert [p["title"] for p in past if p["group"] == group] == ["off", "on"] * 3
    words = [(0.0, .4, "Hello"), (.4, .8, "elephant")]
    line = render.Line("Hello elephant", tmp_path, 1.0, words)
    for title, shown in (("off", False), ("on", True)):
        look = {**past[0], "title": title, "layout": "full", "opening": "ribbon"}
        L.write_text(look, [line], [0.0], tmp_path / "t.ass", "BIG WORDS", None, "")
        assert ("BIG" in (tmp_path / "t.ass").read_text(encoding="utf-8")) is shown
    monkeypatch.setattr(L, "load_json", lambda p, d: {"opening_title": "off"} if "learned" in str(p) else d)
    assert {L.pick({"slug": f"t{i}"}, past)["title"] for i in range(4)} == {"off"}


def _m(stayed=None, vpd=100, title=None, **k):
    return {"type": "short", "vpd": vpd, "look": {"title": title} if title else {}, **({"stayed": stayed} if stayed else {}), **k}


def test_weekly_learns_from_who_stayed():
    old_but_loved, new_but_swiped = _m(54, 100, avg_viewed_pct=68), _m(17, 130, avg_viewed_pct=60)
    every = [old_but_loved, new_but_swiped, _m(35, 100), _m(38, 100)]
    assert weekly.appeal(old_but_loved, every) > weekly.appeal(new_but_swiped, every)
    assert weekly.appeal(_m(None, 100), every) == 1.0                          # no retention data: views only


def test_title_test_needs_enough_shorts():
    few = [_m(50, title="off"), _m(30, title="on")]
    assert "winner" not in weekly.title_test(few)
    assert weekly.title_test(few * 8)["winner"] == "off"
    assert "winner" not in weekly.title_test([_m(40, title="off"), _m(38, title="on")] * 8)


def test_retention_query():
    class Api:
        def reports(self): return self
        def query(self, **k):
            assert "engagedViews" in k["metrics"]
            return self
        def execute(self): return {"rows": [["v1", 1000, 480, 68.66, 2], ["tiny", 5, 5, 100, 0]]}
    assert weekly.retention(Api()) == {"v1": {"stayed": 48.0, "avg_viewed_pct": 68.7, "subs": 2}}


def test_tips_a_script_cannot_use_are_dropped():
    assert weekly.script_tips(["Publish shorts between 11:00 and 14:00 UTC", "Add a call-to-action", "Use 3 hashtags",
                               'Ask a fact question ("Did you know crows remember faces?")', "Keep narration under 12 seconds total",
                               "Open on the animal's face"]) == ["Open on the animal's face"]


def test_pact_scripts_belong_to_the_series():
    from src.pipeline import _come_back
    from src.upload import playlist_for
    pacts = [studio.parse_script(f.read_text(encoding="utf-8")) for f in sorted(studio.QUEUE.glob("*.txt"))]
    pacts = [s for s in pacts if s["kind"] == "pact"]
    for s in pacts:
        _come_back(s, None)
        assert s["illustrative"] and "Wild Pacts" in playlist_for(s)
        assert render.story_tag(s) == (f"Wild pact #{s['episode']}", "Illustrative footage")
        assert len(s["lines"][0]["text"].split()) <= 16


class _Yt:
    """search().list() and videos().list() of the YouTube API."""
    def __init__(self, items): self.items, self.kind = items, None
    def search(self): self.kind = "s"; return self
    def videos(self): self.kind = "v"; return self
    def list(self, **kw): return self
    def execute(self):
        if self.kind == "s":
            return {"items": [{"id": {"videoId": i["id"]}} for i in self.items]}
        return {"items": self.items}


def test_weekly_reads_public_hits(monkeypatch, tmp_path):
    monkeypatch.setattr(weekly, "HITS", tmp_path / "hits.json")
    def v(i, title, views): return {"id": i, "snippet": {"title": title}, "statistics": {"viewCount": str(views)}}
    yt = _Yt([v("a", "The Smartest Crow Ever #shorts", 5_000_000), v("b", "An octopus opens a jar", 9_000_000),
              v("c", "A quiet little pond", 900), v("d", "I rescued an abandoned puppy", 8_000_000),
              v("f", "ROBLOX animal hospital story", 9_500_000),
              v("e", "ये है जानवरों का Doctor", 7_000_000)])
    assert [h["title"] for h in weekly.viral_hits(yt)] == ["An octopus opens a jar", "The Smartest Crow Ever"]
    assert len(weekly.viral_hits(None)) == 2                                   # YouTube silent: the last list stays


def test_lessons_from_public_hits_reach_the_writer():
    from src.script import insights_brief, text_problems
    lessons = weekly.load_json(weekly.ROOT / "content" / "viral_lessons.json", {})["lessons"]
    assert weekly.script_tips(lessons) == lessons and not text_problems(" ".join(lessons))
    assert lessons[0] in insights_brief()


def test_a_short_never_opens_on_a_landscape(monkeypatch):
    """Snow monkeys, 24 Dec 2026: the first line got a snowy forest without a monkey."""
    from src import match
    assert _opening(monkeypatch, 200, [None] * 5, "snow") < 0.5 < _opening(monkeypatch, 200, [None] * 5, "snow monkey")
    def shot(i, query): return {"id": i, "clip": {"id": i, "query": query}, "start": 0.0, "end": 5.0, "energy": "slow", "action": i}
    shots = [shot("S1", "snow"), shot("S2", "macaque"), shot("S3", "macaque")]
    lines = [{"text": f"line {n}", "footage": "snow monkey"} for n in range(3)]
    monkeypatch.setattr(match, "generate_json", lambda *a, **k: (
        {"lines": [{"line": 1, "shot": "S1", "score": 8}, {"line": 2, "shot": "S1", "score": 8}, {"line": 3, "shot": "S2", "score": 8}]}, ""))
    match.assign(lines, shots)
    assert "moment" not in lines[0] and lines[0]["footage"] == "snow monkey"
    assert lines[1]["moment"]["clip"]["id"] == "S1"                            # further on a landscape is fine
