"""The PC steps in only when GitHub could not run at all, and Claude only when the PC failed too."""
import io
import json
from types import SimpleNamespace

import pytest

from src import backup


@pytest.mark.parametrize("jobs, want", [
    ([], None),
    ([{"status": "queued", "steps": []}], None),
    ([{"status": "in_progress", "steps": [{"name": "Set up job"}]}], True),
    ([{"status": "completed", "conclusion": "failure", "steps": [{"name": "Set up job"}]}], True),   # a real failure: its own mail
    ([{"status": "completed", "conclusion": "failure", "steps": []}], False),                        # no minutes left
])
def test_did_github_really_run(jobs, want):
    assert backup.ran(jobs) is want


def test_an_outage_ends_the_waiting(monkeypatch):
    monkeypatch.setattr(backup, "WAIT_FOR_GITHUB", 0)
    monkeypatch.setattr(backup, "gh", lambda *a: SimpleNamespace(returncode=1, stdout="", stderr="down"))
    assert backup.github_ran("video_review.yml", "2026-12-27T22:00:00Z", io.StringIO()) is False
    answers = iter([{"workflow_runs": [{"id": 1, "status": "completed"}]}, {"jobs": [{"status": "completed", "steps": [{}]}]}])
    monkeypatch.setattr(backup, "gh", lambda *a: SimpleNamespace(returncode=0, stdout=json.dumps(next(answers))))
    assert backup.github_ran("video_review.yml", "2026-12-27T22:00:00Z", io.StringIO()) is True


@pytest.mark.parametrize("code, asked", [(0, []), (1, ["daily"])])
def test_claude_is_the_last_resort(monkeypatch, code, asked):
    calls = []
    monkeypatch.setattr(backup.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=code))
    monkeypatch.setattr(backup, "ask_claude", lambda kind, log: calls.append(kind))
    monkeypatch.setattr(backup, "due", lambda kind: False)
    assert backup.review_here("daily", io.StringIO()) is True and calls == asked
