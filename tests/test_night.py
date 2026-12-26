"""Reviews run at night from 23:00, once, and a missed one the next night."""
from datetime import datetime

import pytest

from src import pipeline, weekly
from src.night import HOME, due, plan_missing


def at(day: int, hour: int, minute: int = 0) -> datetime:      # December 2026; the 27th is a Sunday
    return datetime(2026, 12, day, hour, minute, tzinfo=HOME)


@pytest.mark.parametrize("now, last, want", [
    (at(26, 23), at(26, 15), True),            # reviewed in the afternoon: tonight's is still to do
    (at(27, 4), at(26, 23, 1), False),         # GitHub's late start: the PC was first
    (at(27, 4), at(25, 23, 1), True),          # the PC was off
    (at(27, 14), at(25, 23, 1), False),        # never during the day
    (at(26, 22, 59), None, False),
    (at(26, 23), None, True),
])
def test_daily(now, last, want):
    assert due("daily", now, last) is want


@pytest.mark.parametrize("now, last, want", [
    (at(26, 23), at(24, 22), False),           # Saturday
    (at(27, 23), at(24, 22), True),            # Sunday night
    (at(28, 5), at(27, 23, 1), False),
    (at(28, 23), at(24, 22), True),            # Sunday's could not be made
    (at(28, 23), at(27, 23, 1), False),
])
def test_weekly(now, last, want):
    assert due("weekly", now, last) is want


def test_a_used_up_limit_saves_nothing_and_is_no_failure(monkeypatch):
    def used_up():
        raise RuntimeError("you have exceeded your quota")
    monkeypatch.setattr(weekly, "benchmark", dict)
    monkeypatch.setattr(weekly, "our_stats", used_up)
    monkeypatch.setattr(weekly, "save_json", lambda *a: pytest.fail("saved a review without numbers"))
    assert pipeline._review_unless_limit(weekly.run) == 0
    with pytest.raises(ValueError):
        pipeline._review_unless_limit(lambda: int("x"))


def test_a_missing_long_video_plan_is_made_the_night_before_the_render():
    assert plan_missing(at(27, 23), 0) and plan_missing(at(28, 4), 0) and plan_missing(at(25, 23), 0)
    assert not plan_missing(at(27, 23), 1)                                      # there is one
    assert not plan_missing(at(26, 23), 0) and not plan_missing(at(27, 14), 0)  # Saturday night, Sunday in the day
