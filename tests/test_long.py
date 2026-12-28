from datetime import datetime, timezone

import pytest

from src import long_job, longform


def _t(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def test_free_slot_skips_days_that_have_a_long_video():
    sat = _t("2026-12-26T19:30:00")
    assert long_job.free_slot(sat, []) == _t("2026-12-27T15:00:00")
    assert long_job.free_slot(sat, ["2026-12-27T15:00:00Z"]) == _t("2026-12-29T15:00:00")
    # too close to the release: take the next one
    assert long_job.free_slot(_t("2026-12-27T14:45:00"), []) == _t("2026-12-29T15:00:00")


def test_shorts_on_the_same_day_do_not_block_the_long_video(monkeypatch):
    from src import upload
    seen = {}

    def fake(hours, max_seconds, min_seconds=0):
        seen["min"] = min_seconds
        return []
    monkeypatch.setattr(upload, "published_since", fake)
    long_job.free_slot()
    assert seen["min"] > 180


def test_every_line_gets_clips_and_no_shot_repeats_back_to_back():
    pool = [{"id": f"c{i}", "query": "akita dog"} for i in range(6)]
    lines = [{"text": "x", "footage": "akita dog"} for _ in range(12)]
    longform.assign_clips(lines, pool)
    firsts = [x["clips"][0]["id"] for x in lines]
    assert all(len(x["clips"]) == 3 for x in lines)
    assert all(a != b for a, b in zip(firsts, firsts[1:]))
    assert max(firsts.count(c["id"]) for c in pool) == 2


@pytest.fixture
def job(tmp_path, monkeypatch):
    from src import footage, render, script, upload
    work, out, plan_dir = tmp_path / "work", tmp_path / "output", tmp_path / "plans"
    for d in (work / "clips", out / "long", plan_dir):
        d.mkdir(parents=True)
    monkeypatch.setattr(long_job, "WORK", work)
    monkeypatch.setattr(long_job, "OUT", out)
    monkeypatch.setattr(long_job, "DATA", tmp_path / "data")
    monkeypatch.setattr(long_job, "STATE", work / "long_job.json")
    monkeypatch.setattr(long_job, "FAILS", work / "long_fails.json")
    monkeypatch.setattr(footage, "CLIPS", work / "clips")
    monkeypatch.setattr(long_job, "plans", lambda: sorted(plan_dir.glob("*.json")))
    monkeypatch.setattr(long_job, "free_slot", lambda *a: datetime.now(timezone.utc))
    monkeypatch.setattr(script, "remember", lambda s, v: None)
    monkeypatch.setattr(upload, "description", lambda *a: "d")
    clip = {"id": "pixabay-1"}
    long_job.save_json(plan_dir / "a.json", {"script": {"title": "T", "slug": "t", "chapters": [
        {"heading": "H", "lines": [{"text": "x", "footage": "dog", "clips": [clip]}]}]}})
    calls = {"render": 0, "upload": 0}

    def fake_render(s):
        calls["render"] += 1
        (work / "t").mkdir(exist_ok=True)
        (work / "t" / "shot.mp4").write_bytes(b"x" * 10)
        (work / "clips" / "pixabay-1.mp4").write_bytes(b"x" * 10)
        video = out / "long" / "t.mp4"
        video.write_bytes(b"v")
        return {"video": video, "credits": [clip], "duration": 500.0, "chapters": [], "captions": [], "thumbnail": None}

    def fake_upload(*a, on_uploaded=None, **k):
        calls["upload"] += 1
        on_uploaded("VID")
        return "VID"
    monkeypatch.setattr(render, "render_long", fake_render)
    monkeypatch.setattr(upload, "upload", fake_upload)
    keep = [out / "long" / "my_own_studio_video.mp4", work / "clips" / "pixabay-999.mp4"]
    for f in keep:
        f.write_bytes(b"mine")
    return calls, work, out, plan_dir, keep


def test_cleans_only_its_own_files_after_youtube_confirms(job, monkeypatch):
    from src import upload
    calls, work, out, plan_dir, keep = job
    monkeypatch.setattr(upload, "video_status", lambda v: "processed")
    assert long_job.run() == 0
    assert not (work / "t").exists() and not (out / "long" / "t.mp4").exists()
    assert not (work / "clips" / "pixabay-1.mp4").exists() and not long_job.STATE.exists()
    assert not list(plan_dir.glob("*.json"))
    assert all(f.exists() for f in keep)


def test_nothing_is_deleted_until_confirmed_and_never_uploaded_twice(job, monkeypatch):
    from src import upload
    calls, work, out, plan_dir, keep = job
    monkeypatch.setattr(upload, "video_status", lambda v: "rejected")
    with pytest.raises(RuntimeError):
        long_job.run()
    assert (out / "long" / "t.mp4").exists() and (work / "t").exists()
    with pytest.raises(RuntimeError):
        long_job.run()
    assert calls == {"render": 1, "upload": 1}


def test_failed_upload_keeps_the_render_for_the_next_try(job, monkeypatch):
    from src import upload
    calls, work, out, plan_dir, keep = job
    good = upload.upload

    def down(*a, **k):
        raise OSError("no internet")
    monkeypatch.setattr(upload, "upload", down)
    with pytest.raises(OSError):
        long_job.run()
    assert (out / "long" / "t.mp4").exists()
    monkeypatch.setattr(upload, "upload", good)
    monkeypatch.setattr(upload, "video_status", lambda v: "processed")
    assert long_job.run() == 0
    assert calls == {"render": 1, "upload": 1}


def test_clean_up_never_leaves_work_and_output(job, tmp_path):
    outside = tmp_path / "branding.png"
    outside.write_bytes(b"x")
    long_job.clean_up({"files": [str(outside), str(tmp_path), str(long_job.WORK)]})
    assert outside.exists() and long_job.WORK.exists()


def test_broken_plan_is_set_aside_after_three_failures(job, monkeypatch):
    from src import render
    calls, work, out, plan_dir, keep = job

    def boom(s):
        raise RuntimeError("quality check failed")
    monkeypatch.setattr(render, "render_long", boom)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            long_job.run()
    assert not list(plan_dir.glob("*.json"))
    assert (long_job.DATA / "long_plans_failed" / "a.json").exists()


def test_a_chapter_with_invented_details_is_never_used(monkeypatch):
    from src import story
    draft = {"heading": "Two Clever Dogs", "lines": [{"text": "a", "footage": "dog"}]}
    monkeypatch.setattr(longform, "generate_json", lambda *a, **k: (draft, "test"))
    monkeypatch.setattr(longform.time, "sleep", lambda s: None)
    s = {"id": "x", "kind": "true", "title_seed": "t", "facts": ["f"], "footage": ["dog"]}
    monkeypatch.setattr(story, "critique", lambda *a: {"arc": 9, "accuracy": 10, "invented": ["a crowd"]})
    assert longform.write_chapter(s) is None
    monkeypatch.setattr(story, "critique", lambda *a: {"arc": 9, "accuracy": 6})
    assert longform.write_chapter(s) is None
    monkeypatch.setattr(story, "critique", lambda *a: {"arc": 5, "accuracy": 10})      # true but flat: still usable
    assert longform.write_chapter(s)["story"] == "x"


def test_a_failed_second_draft_does_not_cost_the_good_first_one(monkeypatch):
    from src import story
    answers = iter([({"heading": "Two Clever Dogs", "lines": [{"text": "a", "footage": "dog"}]}, "test")])

    def draft(*a, **k):
        for d in answers:
            return d
        raise longform.LLMError("groq:openai/gpt-oss-120b: ['narration is 144 words']")
    monkeypatch.setattr(longform, "generate_json", draft)
    monkeypatch.setattr(longform.time, "sleep", lambda s: None)
    monkeypatch.setattr(story, "critique", lambda *a: {"arc": 5, "accuracy": 10})
    s = {"id": "x", "kind": "true", "title_seed": "t", "facts": ["f"], "footage": ["dog"]}
    assert longform.write_chapter(s)["heading"] == "Two Clever Dogs"


def test_queued_long_scripts_are_valid():
    from src.studio import parse_script, problems
    for f in longform.QUEUE.glob("*.json"):
        s = parse_script(f.read_text(encoding="utf-8"), long=True)
        assert s["type"] == "long" and s["format"] == "story_long" and not problems(s)
        assert 1200 <= sum(len(x["text"].split()) for x in longform._lines(s)) <= 1700


def test_planner_stops_when_the_shared_free_quota_is_used(monkeypatch):
    def limit(*a, **k):
        raise longform.LLMError("groq HTTP 429: Rate limit reached")
    monkeypatch.setattr(longform, "generate_json", limit)
    with pytest.raises(longform.QuotaUsed):
        longform.write_chapter({"id": "x", "kind": "true", "title_seed": "t", "facts": ["f"], "footage": ["dog"]})


def test_only_the_stand_in_used_up_means_the_next_story(monkeypatch):
    def draft(*a, **k):
        raise longform.LLMError("groq:openai/gpt-oss-120b: ['narration is 144 words'] | cloudflare:gpt-oss-120b: "
                                "api.cloudflare.com HTTP 429: used up")
    monkeypatch.setattr(longform, "generate_json", draft)
    assert longform.write_chapter({"id": "x", "kind": "true", "title_seed": "t", "facts": ["f"], "footage": ["dog"]}) is None


def test_a_hand_written_chapter_only_gets_its_own_animals(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(longform, "clip_pool", lambda q, t: asked.append(set(q)) or [{"id": f"{len(asked)}{i}"} for i in range(9)])
    lines = [{"text": "a b c", "footage": "dog"}], [{"text": "a b c", "footage": "gorilla"}]
    script = {"title": "T", "type": "long", "footage_seed": ["gorilla"], "chapters": [{"heading": "", "lines": x} for x in lines]}
    longform.save_json(tmp_path / "01.json", script)
    monkeypatch.setattr(longform, "QUEUE", tmp_path)
    assert longform._queued_script()
    assert "gorilla" not in asked[0] and "gorilla" in asked[-1]


def test_a_voice_that_drops_out_is_replaced_for_the_whole_video(tmp_path, monkeypatch):
    from src import render
    used = []

    def fake(texts, voice, folder, patient=False):
        used.append(voice)
        if len(used) == 1:
            raise RuntimeError("no voice for line 12")
        (tmp_path / "a.wav").write_bytes(b"x")
        return [render.Line(t, tmp_path / "a.wav", 1.0, [(0, 1, "Hi")]) for t in texts]
    monkeypatch.setattr(render, "narrate", fake)
    first = render._voice_once(["Hi.", "Hi."], "en-US-AndrewNeural", tmp_path)
    assert len(first) == 2 and len(used) == 2 and used[0] != used[1]
    render._voice_once(["Hi.", "Hi."], "en-US-AndrewNeural", tmp_path)
    assert len(used) == 2                                   # recorded once, reused after a break
    monkeypatch.setattr(render, "LONG_PACE", 10)
    render._voice_once(["Hi.", "Hi."], "en-US-AndrewNeural", tmp_path)
    assert len(used) == 3                                   # another pace: recorded again


def test_only_the_right_animal_gets_in():
    ok = longform.right_animal
    assert not ok({"text": "tiger, big cat, zoo"}, "black white cat")
    assert not ok({"text": "giant panda, bamboo"}, "giant tortoise")
    assert not ok({"text": "whale, diver, underwater"}, "whale underwater")
    assert ok({"text": "cat, kitten, pet"}, "cat lying") and ok({"text": "turtle, tortoise"}, "giant tortoise")
    assert ok({"text": "sea, coast"}, "ocean waves")
    assert not ok({"text": "equestrian statue, horse"}, "horse hooves")
    assert not ok({"text": "cat, pumpkin, Halloween"}, "black white cat")
    assert not ok({"text": "orca, killer whale, dolphin"}, "dolphin swimming")


def test_long_captions_leave_no_lone_last_word(tmp_path):
    from src.render import Line, captions_ass
    text = "One two three four five six seven. Yes it is."
    words = [(i * .3, i * .3 + .2, w) for i, w in enumerate(text.split())]
    captions_ass([Line(text, tmp_path, 4.0, words)], [0.0], 1920, 1080, tmp_path / "c.ass", short=False)
    caps = [l.split(",,0,0,0,,")[1] for l in (tmp_path / "c.ass").read_text().splitlines() if l.startswith("Dialogue")]
    assert caps == ["One two three four", "five six seven.", "Yes it is."]


def test_a_long_video_only_tells_stories_nobody_heard(monkeypatch, tmp_path):
    from src import story
    bank = [{"id": i, "kind": k, "facts": ["f"], "footage": ["dog"]} for i, k in
            (("short", "true"), ("long", "true"), ("planned", "true"), ("salmon", "journey"), ("new", "true"))]
    ideas = [{**bank[0], "id": "no-source"}, {**bank[0], "id": "sourced", "sources": ["https://example.org"]}]
    used = [{"type": "short", "topic": "short"}, {"type": "long", "stories": ["long"]}] + [{"type": "short", "topic": None}] * 90
    longform.save_json(tmp_path / "plan.json", {"script": {"stories": ["planned"]}})
    files = {longform.USED: used, story.FRESH: ideas, tmp_path / "plan.json": {"script": {"stories": ["planned"]}}}
    monkeypatch.setattr(longform, "load_json", lambda p, d: files.get(p, d))
    monkeypatch.setattr(longform, "plans", lambda: [tmp_path / "plan.json"])
    monkeypatch.setattr(story, "_bank", lambda: {"stories": bank})
    ids = [s["id"] for s in longform.new_stories()]
    assert set(ids) == {"new", "sourced", "salmon"} and ids[-1] == "salmon"


def test_a_plan_from_our_own_stories_is_finished(monkeypatch):
    """27 Dec 2026: seven chapters were written and then a missing import lost the plan."""
    animals = ["octopus", "parrot", "cat", "meerkat", "goat", "lion", "pigeon"]
    stories = [{"id": a, "kind": "true", "facts": [f"The {a} was real"], "footage": [a, a, a]} for a in animals]
    chapter = {"heading": "A true one", "lines": [{"text": "It was real.", "footage": "cat"}] * 9}
    monkeypatch.setattr(longform, "new_stories", lambda: stories)
    monkeypatch.setattr(longform, "clip_pool", lambda seeds, taken: [{"id": f"{seeds[0]}{i}"} for i in range(8)])
    monkeypatch.setattr(longform, "_kept_chapter", lambda s: {**chapter, "story": s["id"]})
    monkeypatch.setattr(longform, "generate_json", lambda *a, **k: ({"title": "7 Animals Nobody Saw Coming", "tags": []}, "test"))
    script, pools = longform.write_script()
    assert script["stories"] == animals and len(pools) == 7 and script["voice"] and script["type"] == "long"
