from datetime import datetime, timezone

import pytest

from src import pc_short, pipeline, upload


def _t(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


@pytest.fixture
def tube(monkeypatch):
    have: list[str] = []
    monkeypatch.setattr(upload, "published_since", lambda *a, **k: [{"title": "x", "when": w} for w in have])
    monkeypatch.setattr(upload, "taken", None)
    return have


def test_evening_run_makes_tomorrows_story(tube):
    tube.append("2026-12-23T21:00:00Z")
    assert pc_short.free_slot("story", _t("2026-12-23T17:30:00")) == _t("2026-12-24T21:00:00")
    tube.append("2026-12-24T21:00:00Z")
    assert pc_short.free_slot("story", _t("2026-12-23T20:45:00")) is None
    assert pc_short.free_slot("story", _t("2026-12-24T17:30:00")) == _t("2026-12-25T22:00:00")      # Friday is later
    tube.append("2026-12-25T22:00:00Z")
    assert pc_short.free_slot("story", _t("2026-12-25T17:30:00")) == _t("2026-12-26T21:00:00")


def test_a_missed_day_is_made_up_at_noon(tube):
    assert pc_short.free_slot("story", _t("2026-12-24T11:00:00")) == _t("2026-12-24T21:00:00")


def test_funny_only_on_its_days_and_a_story_does_not_block_it(tube):
    assert pc_short.free_slot("funny", _t("2026-12-23T17:30:00")) is None                           # tomorrow is Thursday
    tube.append("2026-12-25T22:00:00Z")
    assert pc_short.free_slot("funny", _t("2026-12-24T17:30:00")) == _t("2026-12-25T16:00:00")


def test_no_answer_from_youtube_means_no_video(monkeypatch):
    def down(*a, **k):
        raise OSError("offline")
    monkeypatch.setattr(upload, "published_since", down)
    with pytest.raises(OSError):
        pc_short.free_slot("story", _t("2026-12-23T17:30:00"))


def test_used_up_youtube_limit_starts_no_video(monkeypatch):
    def full(*a, **k):
        raise OSError("The request cannot be completed because you have exceeded your quota")
    monkeypatch.setattr(upload, "published_since", full)
    monkeypatch.setattr(upload, "taken", None)
    slot = _t("2026-12-28T21:00:00")
    assert pipeline.already_scheduled(slot, 180, window_hours=3)
    assert not upload.taken()                    # a Short that is already finished still gets its try


def test_slot_filled_during_the_render_stops_the_upload(tube, monkeypatch, tmp_path):
    from src import seo
    slot = _t("2026-12-24T21:00:00")
    assert not pipeline.already_scheduled(slot, 180, window_hours=3)
    tube.append("2026-12-24T21:00:00Z")
    monkeypatch.setattr(upload, "client", lambda: None)
    monkeypatch.setattr(upload, "playlist_id", lambda *a: None)
    monkeypatch.setattr(seo, "prepare", lambda s: None)
    monkeypatch.setattr(seo, "localizations", lambda *a: {})
    monkeypatch.setattr(upload, "title_for", lambda s: "t")
    monkeypatch.setattr(upload, "tags_for", lambda s: [])
    with pytest.raises(upload.SlotTaken):
        upload.upload(tmp_path / "a.mp4", {"type": "short"}, "d", "2026-12-24T21:00:00Z")


def test_missing_keys_stop_before_any_work(tube, monkeypatch):
    for k in pc_short.NEEDED:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(pc_short, "free_slot", lambda kind: _t("2026-12-24T21:00:00"))
    monkeypatch.setattr(pipeline, "do_short", lambda *a, **k: pytest.fail("must not start"))
    assert pc_short.main(["story"]) == pc_short.NO_KEYS


def test_clean_up_leaves_a_waiting_long_video(tmp_path, monkeypatch):
    for name in ("WORK", "OUT", "TMP"):
        monkeypatch.setattr(pc_short, name, tmp_path / name)
    (tmp_path / "WORK" / "clips").mkdir(parents=True)
    (tmp_path / "OUT" / "shorts").mkdir(parents=True)
    (tmp_path / "TMP").mkdir()
    old = tmp_path / "WORK" / "clips" / "long.mp4"
    old.write_text("x")
    (tmp_path / "WORK" / "long-video").mkdir()
    before = pc_short._files()
    new = tmp_path / "WORK" / "clips" / "short.mp4"
    new.write_text("x")
    (tmp_path / "WORK" / "a-short").mkdir()
    pc_short.clean_up(before)
    assert old.exists() and (tmp_path / "WORK" / "long-video").exists()
    assert not new.exists() and not (tmp_path / "WORK" / "a-short").exists()
