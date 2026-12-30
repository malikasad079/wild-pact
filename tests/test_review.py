"""Every video is looked at before the upload and reviewed after it is public."""
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from src import match, pipeline, review, script as S
from src.common import ffmpeg
from src.render import NoFootage

NOW = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)
SCRIPT = {"title": "Snow monkeys", "slug": "snow", "footage_seed": ["snow monkey"],
          "lines": [{"text": t} for t in ("These monkeys found a bath.", "One stepped in.", "The others watched her.", "Then all of them came.")]}


def _pics(n=5, **bad):
    return {"pictures": [{"n": i, "shows": "monkey in water", "animal_visible": True, "other_species": False, "contradicts": False,
                          "text_cut_off": False} | bad.get(f"p{i}", {}) for i in range(1, n + 1)]}


def test_only_real_problems_hold_a_short_back():
    assert review._judge(_pics(), 5) == []
    assert review._judge(_pics(p3={"contradicts": True}), 5) == []                            # one odd picture is no reason
    assert "no animal" in review._judge(_pics(p1={"animal_visible": False}), 5)[0]            # the empty snowy forest
    assert "2 of 4" in review._judge(_pics(p3={"contradicts": True}, p4={"other_species": True}), 5)[0]
    with pytest.raises(ValueError):
        review._judge(_pics(2), 5)


def test_the_finished_video_is_shown_with_its_words(tmp_path, monkeypatch):
    video = tmp_path / "v.mp4"
    subprocess.run([ffmpeg(), "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=270x480:r=30:d=8", "-pix_fmt", "yuv420p", str(video)], check=True)
    seen, answers = [], [_pics(p1={"animal_visible": False}), _pics()]
    monkeypatch.setattr(match, "_eyes", lambda allow_groq=True: [("m", "u", "k")])
    monkeypatch.setattr(match, "_off", {})

    def chat(url, key, model, text, jpg):
        import json
        seen.append((text, jpg))
        return json.dumps(answers[len(seen) - 1])
    monkeypatch.setattr(match, "_chat", chat)
    assert review.final_check(video, SCRIPT)["ok"] is True and len(seen) == 2                 # one mistaken look costs nothing
    assert "5. Then all of them came." in seen[0][0] and seen[0][1][:2] == b"\xff\xd8"
    monkeypatch.setattr(match, "_eyes", lambda allow_groq=True: [])
    assert review.final_check(video, SCRIPT)["ok"] is None                                    # limit used up: upload anyway


def test_a_bad_short_is_not_uploaded_and_another_script_is_taken(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "USED", tmp_path / "used.json")
    monkeypatch.setattr(pipeline, "HELD", tmp_path / "held.json")
    monkeypatch.setattr(pipeline, "_held_back", [])
    monkeypatch.setattr(pipeline, "cleanup", lambda *a: None)
    monkeypatch.setattr(review, "final_check", lambda *a: {"ok": False, "problems": ["the first picture shows no animal"]})
    with pytest.raises(NoFootage, match="no animal"):
        pipeline._look_once_more(dict(SCRIPT), {"video": tmp_path / "v.mp4"})
    assert "no animal" in pipeline.held_back(SCRIPT)                                          # not rendered again tomorrow
    pipeline._look_once_more({**SCRIPT, "title": "next"}, {"video": tmp_path / "v.mp4"})      # the day still gets its Short


def _video(id_, privacy="public", at=None, script=None, **content):
    return {"id": id_, "status": {"privacyStatus": privacy, "uploadStatus": "processed"} | ({"publishAt": at} if at else {}),
            "contentDetails": content, "script": script}


def test_faults_on_youtube():
    late, soon = (NOW - timedelta(hours=5)).isoformat(), (NOW + timedelta(hours=5)).isoformat()
    bad = review.faults([_video("ok"), _video("draft", "private"), _video("late", "private", late), _video("a", "private", soon, "s1"),
                         _video("b", "private", soon, "s1"), _video("age", contentRating={"ytRating": "ytAgeRestricted"})], NOW)
    assert set(bad) == {"late", "b", "age"} and len(bad["b"]) == 2


def test_numbers_are_judged_against_our_own_shorts():
    rows = [{"id": str(i), "title": f"t{i}", "hook": f"h{i}", "type": "short", "views": 500, "stayed": s, "avg_viewed_pct": 60,
             "published": (NOW - timedelta(days=9)).isoformat()} for i, s in enumerate((20, 38, 40, 42, 60))]
    rows.append({**rows[4], "id": "new", "published": NOW.isoformat()})
    review.verdicts(rows, NOW)
    assert [r.get("verdict") for r in rows] == ["weak", "usual", "usual", "usual", "strong", None]
    tips = review.openings(rows)
    assert tips.index("h4") < tips.index("swiped away") < tips.index("h0")
    text = review.report(rows, {"0": ["blocked"]}, {"subscribers": 14, "watch_hours": 2.5, "shorts_views": 9400}, {}, NOW)
    assert "14 of 1,000 subscribers" in text and "8,000 watch hours" in text and "| too early |" in text


def test_the_night_ends_with_decisions_for_the_next_scripts(monkeypatch):
    def rows(kind, *scores):
        return [{"id": f"{kind}{i}", "title": f"{kind}{i}", "type": "short", "kind": kind, "views": 500, "stayed": 40, "score": s,
                 "verdict": "usual", "published": NOW.isoformat()} for i, s in enumerate(scores)]
    videos = rows("true", 1.3, 1.2, 1.1) + rows("hunt", 0.3, 0.4, 0.5) + rows("ally", 2.0, 2.0)
    assert review.leaning(videos) == {"true": 1.2, "hunt": 0.7}                               # two Shorts decide nothing
    monkeypatch.setattr(review, "load_json", lambda *a: {"lean": review.leaning(videos)})
    assert review.lean({"true": 1.0, "hunt": 1.0, "ally": 0.5}) == {"true": 1.2, "hunt": 0.7, "ally": 0.5}
    goal = {"subscribers": 21, "views": 16600, "watch_hours": 0.0, "shorts_views": 5}
    text = review.report(videos, {}, goal, {}, NOW, {"subscribers": 20, "views": 16000})
    assert text.index("1. The channel") < text.index("2. The videos") < text.index("3. What the top") < text.index("5. Decisions")
    assert "(+1 since the last review)" in text and "+600" in text and '"true": more often' in text
    assert '"hunt"' not in text                              # a kind that is no longer made: nothing to decide


def test_the_review_lists_what_goes_public_next():
    soon = [{**_video(i, "private", at), "snippet": {"title": i}, "localizations": {"en": {}, "de": {}, "fr": {}}}
            for i, at in (("later", "2026-12-28T21:00:00Z"), ("first", "2026-12-27T15:00:00Z"))]
    lines = review.coming([*soon, _video("out")], {"first": {"check": {"ok": True}}})
    assert "Sun 27 Dec 16:00" in lines[0] and "good, 2 other languages" in lines[0] and "later" in lines[1]
    assert "planned for the PC" in lines[-1] and "Coming up:" in review.report([], {}, {}, {}, NOW, None, lines)


def test_the_numbers_decide_which_kind_of_story_is_made(monkeypatch):
    """Until 30 Dec 2026 every AI story was "seen", whatever the review had decided."""
    from src import story
    monkeypatch.setattr(story, "story_weights", lambda: {"true": 1.0, "seen": 1.0, "ally": 50})
    monkeypatch.setattr(review, "load_json", lambda *a: {"lean": {"true": 1.4, "seen": 0.7}})
    monkeypatch.setattr(story.random, "random", lambda: 0.4)
    assert story.from_clips() is False                      # 0.7 of 2.1 is a third
    monkeypatch.setattr(story.random, "random", lambda: 0.3)
    assert story.from_clips() is True


def test_a_true_story_is_made_without_a_queue(monkeypatch):
    from src import seen, story, studio
    from src.llm import LLMError
    made, tries = [], []
    monkeypatch.setattr(studio, "next_queued", lambda **k: None)
    monkeypatch.setattr(story, "from_clips", lambda: False)
    monkeypatch.setattr(pipeline, "_story_script", lambda story_id, clips=True: tries.append(clips) or {"title": "bank"})
    monkeypatch.setattr(pipeline, "_finish_short", lambda script, *a, **k: made.append(script["title"]) or 0)
    assert pipeline.do_short(True) == 0 and made == ["bank"] and tries == [False]

    def unwritable(story_id, clips=True):
        raise LLMError("no draft")
    monkeypatch.setattr(pipeline, "_story_script", unwritable)
    monkeypatch.setattr(seen, "write_seen_short", lambda s: {"title": "clips"})
    assert pipeline.do_short(True) == 0 and made[-1] == "clips"


def test_a_title_is_never_shown_as_a_first_line():
    rows = [{"title": f"t{i}", "stayed": 40, "score": i + 1, "verdict": "usual"} for i in range(5)]
    rows[4]["hook"] = "Lions had the calf."
    text = review.openings(rows)
    assert '"Lions had the calf."' in text and 'the Short titled "t3"' in text


def test_the_weekly_review_learns_from_animals_only():
    from src import weekly
    assert not weekly._about_animals("What could the future of nuclear power look like?") and weekly._about_animals("Hilarious Elephant Moment")
    rows = [{"type": "short", "kind": k, "format": f, "vpd": 10, "stayed": 40} for k, f in
            [("ally", "story")] * 3 + [("true", "story_true")] * 4]
    assert "ally" not in weekly.reweight(rows)["story_weights"]


def test_the_review_sees_where_people_leave():
    class Analytics:
        def reports(self): return self
        def query(self, **kw): self.kw = kw; return self
        def execute(self): return {"rows": [[i / 100, 1.2 if i < 20 else 0.6] for i in range(1, 101)]}
    rows = [{"id": str(i), "title": f"t{i}", "type": "short", "views": 300, "seconds": 40, "published": NOW.isoformat()} for i in range(5)]
    review.leaks(Analytics(), rows)
    assert [r["left_early"] for r in rows] == [50] * 5
    assert "50 are gone by second 12" in review.early_rule(rows) and "Where people leave" in review.report(rows, {}, {}, {}, NOW)
    for r in rows:
        r["left_early"] = 20
    assert review.early_rule(rows) == "" and review.early_rule(rows[:4]) == ""
