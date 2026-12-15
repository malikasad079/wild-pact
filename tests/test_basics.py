from datetime import datetime, timezone

from src import pipeline, script


def test_banned_words_caught():
    assert script.text_problems("A great educational video for students")
    assert script.text_problems("blood everywhere")
    assert not script.text_problems("The cheetah plans its sprint before it runs.")


def test_short_validation():
    good = {"title": "Why this lion never chases first", "hook": "This lion never chases first.",
            "hook_text": "LIONS WAIT?!", "description": "Lions hunting as a team on the savanna.",
            "lines": [{"text": "word " * 12, "footage": "lion"} for _ in range(7)]}
    assert script._short_problems(good) == []
    assert script._short_problems(dict(good, lines=good["lines"][:2]))
    assert script._short_problems(dict(good, lines=[{"text": "word " * 20, "footage": "lion"}] * 7))  # too long
    assert script._short_problems(dict(good, hook="In the African savanna, lions rest."))          # slow opener
    assert script._short_problems(dict(good, hook_text=""))


def test_slots_in_future():
    now = datetime.now(timezone.utc)
    assert pipeline.next_short_slot() > now
    s = pipeline.next_long_slot()
    assert s > now and s.strftime("%A") in ("Sunday", "Tuesday")


def test_topic_and_format_pick():
    t = script.pick_topic()
    assert t["topic"] and t["footage"]
    assert script.pick_format() in script.FORMATS


def test_pixabay_budget(monkeypatch):
    from src import footage
    monkeypatch.setenv("PIXABAY_API_KEY", "x")
    monkeypatch.setattr(footage, "SEARCH_CACHE", footage.DATA / "_test_cache.json")
    calls = []
    monkeypatch.setattr(footage, "_get_json", lambda url, h=None: calls.append(url) or {"hits": []})
    monkeypatch.setattr(footage.time, "sleep", lambda s: None)
    footage._pix.update(calls=0, last=0.0, blocked=False)
    for i in range(30):
        footage.search_pixabay(f"q{i}", True)
    footage.search_pixabay("q0", True)            # cached, no new call
    assert len(calls) == footage.MAX_PIXABAY_CALLS
    (footage.DATA / "_test_cache.json").unlink(missing_ok=True)


def test_relevance_filter():
    from src.footage import relevant
    assert relevant({"id": "pixabay-1", "text": "elephant, baby elephant, savanna"}, "baby elephant")
    assert not relevant({"id": "pixabay-2", "text": "father, baby, family, love"}, "baby elephant")
    assert not relevant({"id": "pixabay-3", "text": "lion, man, safari"}, "lion pride")
    assert relevant({"id": "pexels-4", "text": "https://www.pexels.com/video/lions-resting-in-grass-123/"}, "lion pride")
