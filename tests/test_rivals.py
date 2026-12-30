"""The nightly study of top animal channels: fair comparison, our weaknesses, and into the next scripts."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from src import rivals

NOW = datetime(2026, 12, 29, 22, tzinfo=timezone.utc)


def _videos(channel, base, big_title="This lion met a man. Then it ran.", n=20):
    """Every fourth video is a hit, and only the hits have a person and a turn in the title."""
    return [{"id": f"{channel}{i}", "channel": channel, "seconds": 30, "type": "short", "views": base * (10 if i % 4 == 0 else 1),
             "title": big_title if i % 4 == 0 else "Lions resting in the grass"} for i in range(n)]


def _ours(title="Lions resting in the grass"):
    return [{"id": f"o{i}", "title": title, "seconds": 30, "type": "short"} for i in range(8)]


def test_a_video_is_compared_with_its_own_channel():
    got = rivals.measure(_videos("a", 1000) + _videos("b", 5_000_000) + _videos("small", 1000, n=4))
    assert {v["channel"] for v in got} == {"a", "b"} and {v["times"] for v in got} == {1.0, 10.0}
    # a trait of one huge channel says nothing when its big and usual videos share it
    famous = [{**v, "title": "Is this a lion?"} for v in _videos("c", 9_000_000, n=200)]
    assert not rivals.compare(rivals.measure(famous), _ours(), {})


def test_a_weakness_is_what_their_big_videos_do_and_ours_do_not():
    theirs = rivals.measure([v for c in "abcdef" for v in _videos(c, 1000)])
    found = {f["trait"]: f for f in rivals.compare(theirs, _ours(), {})}
    assert found["people"]["weak"] and found["people"]["big"] == 100 and found["people"]["usual"] == 0 == found["people"]["ours"]
    fixed = {f["trait"]: f for f in rivals.compare(theirs, _ours("A man met a lion"), {})}
    assert not fixed["people"]["weak"]                                          # corrected, so it is no longer listed
    assert rivals.compare(theirs, [], {})[0]["ours"] is None


def test_the_study_reaches_the_writers_and_the_choice_of_story(monkeypatch, tmp_path):
    from src import script
    monkeypatch.setattr(rivals, "STUDY", tmp_path / "rivals.json")
    assert rivals.brief() == "" and rivals.favour({"footage": ["lion"]}) == 1.0
    data = {"updated": datetime.now(timezone.utc).isoformat(), "short": ["let a person and an animal meet"], "long": ["go past ten minutes"],
            "animals": {"lion": {"times": 3.0, "videos": 12}}}
    rivals.STUDY.write_text(json.dumps(data))
    assert "person and an animal" in script.insights_brief() and "ten minutes" in script.insights_brief("long")
    assert rivals.favour({"footage": ["lion resting"]}) == 1.5 and rivals.favour({"footage": ["gorilla"]}) == 1.0
    rivals.STUDY.write_text(json.dumps(data | {"updated": (datetime.now(timezone.utc) - timedelta(days=20)).isoformat()}))
    assert rivals.brief() == ""


class _YouTube:
    """Answers like the API: 6 channels with 20 ripe videos each, and a gaming channel behind a hit."""
    def __init__(self):
        self.of, self.kw = None, {}

    def __getattr__(self, name):
        if name in ("channels", "videos", "playlistItems"):
            def pick():
                self.of = name
                return self
            return pick
        raise AttributeError(name)

    def list(self, **kw):
        self.kw = kw
        return self

    def execute(self):
        kw = self.kw
        if self.of == "channels" and "forHandle" in kw:
            return {"items": [{"id": kw["forHandle"]}] if len(kw["forHandle"]) == 1 else []}
        if self.of == "channels":
            return {"items": [{"id": c, "snippet": {"title": c}, "statistics": {"viewCount": "90000000"},
                               "contentDetails": {"relatedPlaylists": {"uploads": c}}} for c in kw["id"].split(",")]}
        if self.of == "playlistItems":
            return {"items": [{"contentDetails": {"videoId": f"{kw['playlistId']}{i}"}} for i in range(20)]}
        items = []
        for vid in kw["id"].split(","):
            game = vid.startswith("game")
            v = _videos("x", 200_000)[0 if game else int(vid[1:]) % 20]
            items.append({"id": vid, "snippet": {"title": "Roblox lion game" if game else v["title"], "channelId": "game" if game else vid[0], "categoryId": "20",
                                                 "publishedAt": (NOW - timedelta(days=9)).isoformat()},
                          "statistics": {"viewCount": str(v["views"])}, "contentDetails": {"duration": "PT30S"}})
        return {"items": items}


def test_a_whole_night(monkeypatch, tmp_path):
    (tmp_path / "viral_hits.json").write_text(json.dumps([{"id": "game1"}]))
    monkeypatch.setattr(rivals, "DATA", tmp_path)
    monkeypatch.setattr(rivals, "STUDY", tmp_path / "rivals.json")
    monkeypatch.setitem(rivals.CONFIG, "topChannels", [*"abcdef", "gone"])
    monkeypatch.setattr(rivals, "_look", lambda videos: {v["id"]: dict.fromkeys(("face", "person", "two", "text", "action"), False) for v in videos})

    def no_llm(*a, **k):
        raise RuntimeError("used up")
    monkeypatch.setattr("src.llm.generate_json", no_llm)
    out = rivals.study(_YouTube(), [{**o, "verdict": None} for o in _ours()], NOW)
    assert out["no_use"] == ["game"] and set(out["channels"]) == set("abcdef") and out["compared"] == 120
    assert any("person" in w for w in out["weaknesses"]) and out["short"] and len(out["hits"]) == 12
    assert "could not be read; this is the study of 2020-01-01" in "\n".join(rivals.report(out | {"updated": "2020-01-01T22:00:00+00:00"}))
    text = "\n".join(rivals.report(out))
    assert "120 videos of 6 channels" in text and "0% of ours" in text and "4. Our weaknesses" in text
    # with a free LLM: its advice is used, without what we never do
    monkeypatch.setattr("src.llm.generate_json", lambda s, u, n, validate: (
        {"weaknesses": ["Made up"], "short": ["Ask viewers to subscribe", "Start with: you won't believe this", "Open on the meeting"], "long": ["Go deeper"]}, "x"))
    out = rivals.study(_YouTube(), _ours(), NOW)
    assert "Open on the meeting" in out["short"] and not any("subscribe" in t or "believe" in t for t in out["short"])
    assert any("person" in w for w in out["weaknesses"]) and "Made up" not in out["weaknesses"]
    # what an earlier night read still counts, once
    kept = json.loads(rivals.STUDY.read_text())
    assert len(kept["videos"]) == 120
    kept["videos"].append(["aold", "a", "A lion alone", 30, "short", 200000, "2026-12-20"])
    rivals.STUDY.write_text(json.dumps(kept))
    assert rivals.study(_YouTube(), _ours(), NOW)["compared"] == 121


@pytest.mark.parametrize("iso, want", [("PT58S", 58), ("PT1M3S", 63), ("PT1H2S", 3602), ("P0D", 0), ("", 0)])
def test_seconds(iso, want):
    assert rivals._seconds(iso) == want


def test_nothing_measured_means_nothing_claimed(monkeypatch):
    monkeypatch.setattr("src.llm.generate_json", lambda *a, **k: 1 / 0)
    assert rivals.advise([], [], []) == {"weaknesses": [], "short": [], "long": []}
