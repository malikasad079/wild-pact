"""Replacing a Short with a problem: the new one takes its slot (or the next free one), the old one stays private and is never deleted."""
import sys
from datetime import datetime, timezone

import pytest

from src import pipeline, upload


class _Yt:
    def __init__(self, status): self.status, self.reply = status, None
    def videos(self): return self
    def list(self, **kw): self.reply = {"items": [{"status": dict(self.status)}]}; return self
    def update(self, part, body):                             # as YouTube does: private -> private keeps the schedule
        new = dict(body["status"])
        if new["privacyStatus"] == self.status["privacyStatus"] == "private" and "publishAt" in self.status:
            new["publishAt"] = self.status["publishAt"]
        self.status, self.reply = new, {}
        return self
    def execute(self): return self.reply


def test_only_a_scheduled_video_is_replaced(monkeypatch):
    yt = _Yt({"privacyStatus": "private", "publishAt": "2026-12-25T22:00:00Z"})
    monkeypatch.setattr(upload, "client", lambda: yt)
    assert upload.scheduled_for("x") == datetime(2026, 12, 25, 22, tzinfo=timezone.utc)
    upload.hold_back("x")
    assert "publishAt" not in yt.status and yt.status["privacyStatus"] == "private"
    yt.status = {"privacyStatus": "private"}
    with pytest.raises(RuntimeError):
        upload.scheduled_for("x")


def test_a_public_video_is_hidden_only_when_it_is_replaced(monkeypatch):
    yt = _Yt({"privacyStatus": "public"})
    monkeypatch.setattr(upload, "client", lambda: yt)
    assert upload.scheduled_for("x") is None
    with pytest.raises(RuntimeError):
        upload.hold_back("x")
    assert yt.status["privacyStatus"] == "public"
    upload.hold_back("x", public_too=True)
    assert yt.status["privacyStatus"] == "private"


def test_the_new_version_takes_the_first_free_story_slot(monkeypatch):
    first = []
    monkeypatch.setattr(upload, "published_since", lambda *a, **k: [{"when": t.isoformat()} for t in first])
    first.append(pipeline.free_short_slot())
    second = pipeline.free_short_slot()
    assert 20 <= (second - first[0]).total_seconds() / 3600 <= 26


def test_the_old_one_is_held_back_only_after_the_new_upload(monkeypatch):
    steps, at = [], datetime(2026, 12, 25, 22, tzinfo=timezone.utc)
    monkeypatch.setattr(upload, "scheduled_for", lambda v: at)
    monkeypatch.setattr(upload, "hold_back", lambda v, public_too=False: steps.append(("hold", v, public_too)))
    monkeypatch.setattr(pipeline, "do_short", lambda *a, slot=None, **k: steps.append(("new", slot)) or 0)
    monkeypatch.setattr(pipeline, "replacing", None)         # main() sets it; put back after the test
    monkeypatch.setattr("src.common.free_space", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["p", "--short", "--replace", "old"])
    assert pipeline.main() == 0 and steps == [("new", at), ("hold", "old", False)]
    steps.clear()
    monkeypatch.setattr(upload, "scheduled_for", lambda v: None)
    monkeypatch.setattr(pipeline, "free_short_slot", lambda: at)
    assert pipeline.main() == 0 and steps == [("new", at), ("hold", "old", True)]
    def fail(*a, **k): raise RuntimeError("render failed")
    steps.clear()
    monkeypatch.setattr(pipeline, "do_short", fail)
    with pytest.raises(RuntimeError):
        pipeline.main()
    assert steps == []                                       # the old one still goes out


def test_a_preview_of_the_new_version_changes_nothing(monkeypatch):
    def never(*a, **k): raise AssertionError("the channel was touched")
    monkeypatch.setattr(upload, "scheduled_for", never)
    monkeypatch.setattr(upload, "hold_back", never)
    monkeypatch.setattr(pipeline, "replacing", None)
    monkeypatch.setattr(pipeline, "do_short", lambda dry, *a, **k: 0 if dry else never())
    monkeypatch.setattr(sys, "argv", ["p", "--short", "--dry-run", "--replace", "old"])
    assert pipeline.main() == 0 and pipeline.replacing == "old"
