from datetime import datetime, timezone

from src import pipeline, script


def test_banned_words_caught():
    assert script.text_problems("A great educational video for students")
    assert script.text_problems("blood everywhere")
    assert not script.text_problems("The cheetah plans its sprint before it runs.")


def test_short_validation():
    good = {"title": "Why this lion never chases first", "hook": "This lion never chases first.",
            "description": "Lions hunting as a team on the savanna.",
            "lines": [{"text": "word " * 18, "footage": "lion"} for _ in range(7)]}
    assert script._short_problems(good) == []
    bad = dict(good, lines=good["lines"][:2])
    assert script._short_problems(bad)


def test_slots_in_future():
    now = datetime.now(timezone.utc)
    assert pipeline.next_short_slot() > now
    s = pipeline.next_long_slot()
    assert s > now and s.strftime("%A") in ("Sunday", "Tuesday")


def test_topic_and_format_pick():
    t = script.pick_topic()
    assert t["topic"] and t["footage"]
    assert script.pick_format() in script.FORMATS
