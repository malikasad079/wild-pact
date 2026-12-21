from src import seo, upload
from src.voice import Line


def _fake_suggest(q, hl="en", gl="US"):
    return {"hachiko": ["hachiko", "hachiko true story", "hachiko movie", "hachiko statue", "hachiko dog"],
            "hachiko true story": ["hachiko true story", "hachiko true story real footage"]}.get(q, [])


def _hachiko(**kw):
    s = {"title": "POV: You're the Most Loyal Dog in History", "type": "short", "kind": "true", "topic": "hachiko",
         "footage_seed": ["akita dog", "dog waiting"], "tags": ["hachiko", "loyal dog"], "hashtags": ["#hachiko"],
         "description": "The true story of an Akita who waited at Shibuya Station.", "format": "story_true",
         "lines": [{"text": "Hachiko waited at the station for nine years. A true story.", "footage": "akita dog"}]}
    s.update(kw)
    return s


def test_research_ranks_real_searches(monkeypatch):
    monkeypatch.setattr(seo, "suggest", _fake_suggest)
    kw = seo.research(_hachiko())
    assert kw["primary"] in ("hachiko true story", "hachiko dog", "hachiko statue")
    assert "hachiko movie" not in kw["keywords"]          # not what this video is


def test_prepare_offline_keeps_upload_working(monkeypatch):
    monkeypatch.setattr(seo, "suggest", lambda q, hl="en", gl="US": [])
    monkeypatch.setitem(seo.SEO, "llm", False)
    s = _hachiko(hand_written=True)
    pack = seo.prepare(s)
    assert pack["title"].startswith("POV: You're the Most Loyal Dog")
    assert "Hachiko" in pack["title"]                     # keyword appended to a hand-written title


def test_title_problems():
    s = _hachiko()
    assert seo._title_problems("Hachiko Waited 9 Years for Someone Who Never Came", "hachiko true story", s) == []
    assert seo._title_problems("He Waited 9 Years for Someone Who Never Came", "hachiko true story", s)
    assert seo._title_problems("Hachiko", "hachiko", s)   # too short
    assert seo._title_problems("Hachiko: The Dog Who Waited Nine Long Years", "hachiko", s)


def test_tags_fit_youtube_limit():
    s = _hachiko(seo={"primary": "hachiko true story", "keywords": [f"keyword number {i}" for i in range(80)],
                      "tags": ["hachiko", "akita"]})
    t = seo.tags(s, ["animals"] * 3 + [f"base tag {i}" for i in range(50)])
    assert t[0] == "hachiko true story" and "wild pact" in t
    assert sum(len(x) + (2 if " " in x else 0) for x in t) + len(t) - 1 <= 500
    assert len(t) == len(set(t))


def test_chapters_made_valid():
    assert seo.valid_chapters([(6, "The station"), (40, "The wait"), (90, "The statue")])[0] == (0.0, "The station")
    assert seo.valid_chapters([(30, "A"), (60, "B")])[0] == (0.0, "Intro")
    assert seo.valid_chapters([(0, "A"), (5, "B")]) == []        # too few / too short: YouTube would ignore them


def test_description_and_captions(monkeypatch):
    monkeypatch.setattr(seo, "suggest", _fake_suggest)
    monkeypatch.setitem(seo.SEO, "llm", False)
    s = _hachiko(seo={"primary": "hachiko true story", "keywords": [], "title": "x",
                      "lead": "Hachiko true story: the Akita who waited nine years at Shibuya Station."})
    d = upload.description(s, [{"credit": "Pexels", "license": "free"}])
    assert d.startswith("Hachiko true story")
    assert d.splitlines()[-1].startswith("#hachiko") and d.endswith("#shorts")
    assert "sub_confirmation=1" in d and upload.PLAYLIST_LINE in d
    lines = [Line("Hachiko waited.", None, 1.5, [(0.0, 0.6, "Hachiko"), (0.6, 1.2, "waited.")]),
             Line("Every day.", None, 1.0, [])]
    text = seo.srt(seo.cues(lines, [0.0, 1.75]))
    assert "00:00:00,000 --> 00:00:01,500\nHachiko waited." in text and "00:00:01,750 --> 00:00:02,750" in text


def test_localizations_need_title_and_lead():
    s = {"seo": {"localizations": {"es": {"title": "Hachiko", "lead": "La historia real"}, "xx": {"title": "a"},
                                   "fr": {"title": "Hachiko"}}}}
    assert list(seo.localizations(s, "desc")) == ["es"]


def test_global_research_and_translations(monkeypatch):
    calls = []

    def fake(q, hl="en", gl="US"):
        calls.append((hl, gl))
        if hl == "es":
            return ["hachiko perro", "hachiko perro historia real", "receta de pollo"]
        return ["hachiko true story"] + (["hachiko statue"] if gl == "US" else [])
    monkeypatch.setattr(seo, "suggest", fake)
    kw = seo.research(_hachiko())
    assert {gl for _, gl in calls} >= {"US", "GB", "IN", "CA", "AU"}
    assert kw["primary"] == "hachiko true story"            # searched in every market beats a US-only phrase
    local = seo.local_searches({"es": {"keyword": "hachiko perro"}, "fr": {"keyword": ""}})
    assert local == {"es": ["hachiko perro", "hachiko perro historia real"]}
    s = _hachiko(seo={"primary": "hachiko true story", "keywords": [], "local_keywords": local,
                      "localizations": {"es": {"title": "Hachiko 🥺", "description": "La historia real."}}})
    assert "hachiko perro" in seo.tags(s, ["animals"])
    assert seo.localizations(s, "EN")["es"]["description"] == "La historia real.\n\nEN"
