import re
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


def test_story_bank_and_pick():
    from src import story
    bank = story._bank()
    assert len(bank["stories"]) >= 30
    ids = [s["id"] for s in bank["stories"]]
    assert len(ids) == len(set(ids))
    for s in bank["stories"]:
        assert s["kind"] in ("true", "journey", "pet", "trained", "pact") and len(s["facts"]) >= 4 and len(s["footage"]) == 3
        assert not script.text_problems(" ".join(s["facts"] + [s["title_seed"]])), s["id"]
    assert story.pick_story(story_id="hachiko")["id"] == "hachiko"
    assert story.pick_story()["facts"]


def _story_draft():
    beats = ["hook", "setup", "struggle", "struggle", "struggle", "turn", "payoff", "payoff"]
    return {"title": "This Dog Waited 9 Years for Someone Who Never Came", "hook_text": "9 YEARS WAITING",
            "description": "The true story of Hachiko.", "character": "a cream and white Akita dog with a red collar",
            "lines": [{"beat": b, "text": "He waited at this station every day for him " if b == "hook"
                       else "word " * 13, "footage": "akita dog",
                       "scene": "the dog sits by a busy station gate at dusk, commuters as silhouettes"} for b in beats]}


def test_story_validation():
    from src import story
    good = _story_draft()
    assert story._story_problems(good) == []
    bad = dict(good, lines=[dict(x, beat="story") for x in good["lines"]])
    assert story._story_problems(bad)                                          # no beats
    slow = dict(good, lines=[dict(good["lines"][0], text="Meet Hachiko, a dog in Tokyo")] + good["lines"][1:])
    assert story._story_problems(slow)                                         # slow opener
    long = dict(good, lines=[dict(x, text="word " * 20) for x in good["lines"]])
    assert story._story_problems(long)                                         # too many words


def test_story_editor_gate(monkeypatch):
    from src import story
    assert story.passes({"hook": 9, "arc": 8, "emotion": 8, "accuracy": 9, "invented": [], "policy_risks": []})
    assert not story.passes({"hook": 6, "arc": 9, "emotion": 9, "accuracy": 9})
    assert not story.passes({"hook": 9, "arc": 9, "emotion": 9, "accuracy": 9, "invented": ["born in 1921"]})
    assert not story.passes({"hook": 9, "arc": 9, "emotion": 9, "accuracy": 9, "policy_risks": ["gore"]})
    drafts = iter([_story_draft(), dict(_story_draft(), title="A Better Title About a Loyal Dog")])
    reviews = iter([{"hook": 6, "arc": 7, "emotion": 7, "title": 6, "accuracy": 9, "fixes": ["stronger hook"]},
                    {"hook": 9, "arc": 9, "emotion": 8, "title": 9, "accuracy": 10}])
    prompts = []
    monkeypatch.setattr(story, "generate_json", lambda s, u, n, validate=None: prompts.append(u) or (next(drafts), "t"))
    monkeypatch.setattr(story, "critique", lambda st, d: next(reviews))
    monkeypatch.setattr(story.time, "sleep", lambda s: None)
    out = story.write_story_short(story.pick_story(story_id="hachiko"))
    assert out["title"] == "A Better Title About a Loyal Dog" and out["kind"] == "true"
    assert out.get("visual") != "illustrated" and out["illustrative"]
    assert "stronger hook" in prompts[1] and out["format"] == "story_true"


def test_story_label_and_description():
    from src.render import story_tag
    from src.upload import description, playlist_for
    s = dict(_story_draft(), type="short", kind="true", format="story_true", illustrative=True)
    assert story_tag(s) == ("True story", "Illustrative footage")
    assert story_tag({"type": "short", "format": "pov"}) is None
    d = description(s, [{"credit": "A", "license": "Pexels License"}])
    assert "not film of the actual animal" in d
    assert playlist_for(s) == "True Animal Stories"


def test_story_footage_and_cta_rules():
    from src import story
    d = _story_draft()
    seeds = ["akita dog", "dog waiting", "train station"]
    assert story.footage_problems(d, seeds) == []
    bad = dict(d, lines=d["lines"][:-1] + [dict(d["lines"][-1], footage="statue")])
    assert story.footage_problems(bad, seeds)
    cta = dict(d, lines=d["lines"][:-1] + [dict(d["lines"][-1], text="Like for more true animal stories " * 2)])
    assert story._story_problems(cta)


def test_relevance_accepts_any_animal_word():
    from src.footage import relevant
    assert relevant({"id": "pexels-5", "text": "https://www.pexels.com/video/dog-lying-on-floor-1/"}, "akita dog")
    assert not relevant({"id": "pexels-6", "text": "https://www.pexels.com/video/cat-sleeping-2/"}, "akita dog closeup")


def test_illustrated_label_and_disclosure():
    from src.render import story_tag
    from src.upload import description
    s = dict(_story_draft(), type="short", kind="true", format="story_true", visual="illustrated", synthetic=True)
    assert story_tag(s) == ("True story", "AI-generated visuals")
    assert "AI-generated (realistic recreations" in description(s, [])
    from src.illustrate import MOVES, scene_prompt
    assert "Akita" in scene_prompt(s["character"], "at the station", "close-up") and len(MOVES) == 5


def test_cta_variants_rejected():
    from src import story
    d = _story_draft()
    for cta in ("Like & share if you felt his heart", "Subscribe for more stories like this one today"):
        bad = dict(d, lines=d["lines"][:-1] + [dict(d["lines"][-1], text=cta + " word word word word word word")])
        assert story._story_problems(bad), cta


def test_story_must_be_the_given_one():
    from src import story
    h = story.pick_story(story_id="hachiko")
    assert story.on_story_problems(_story_draft(), h) == []
    pigeon = dict(_story_draft(), title="How a Wounded Pigeon Saved 194 Soldiers",
                  lines=[{"text": "Cher Ami flew on", "footage": "pigeon"}])
    assert story.on_story_problems(pigeon, h)


def test_relevance_needs_the_animal_not_the_habitat():
    from src.footage import relevant
    assert not relevant({"id": "pixabay-7", "text": "river, mountains, forest, water"}, "salmon river")
    assert relevant({"id": "pixabay-8", "text": "salmon, fish, river, jumping"}, "salmon river")
    assert not relevant({"id": "pixabay-9", "text": "salmon, sushi, food, plate"}, "salmon jumping")
    assert relevant({"id": "pixabay-10", "text": "train, station, platform"}, "train station")


def test_no_flowers_or_fishing_for_salmon():
    from src.footage import relevant
    assert not relevant({"id": "pixabay-11", "text": "rose, salmon, flower, garden"}, "salmon jumping")
    assert not relevant({"id": "pixabay-12", "text": "fishing, salmon, rod, lake"}, "salmon river")


def test_story_footage_mostly_animal():
    from src import story
    d = _story_draft()
    seeds = ["akita dog", "dog waiting", "train station"]
    one = dict(d, lines=[dict(d["lines"][0], footage="train station")] + d["lines"][1:])
    assert story.footage_problems(one, seeds) == []
    two = dict(d, lines=[dict(x, footage="train station") for x in d["lines"][:2]] + d["lines"][2:])
    assert story.footage_problems(two, seeds)


def test_funny_bank_and_ready_scripts():
    from src import funny
    b = funny.bank()
    ids = [s["id"] for s in b["seeds"]]
    assert len(ids) >= 25 and len(ids) == len(set(ids))
    for s in b["seeds"]:
        assert len(s["footage"]) == 3 and s["quirks"], s["id"]
    assert len(b["ready"]) >= 7
    for r in b["ready"]:
        assert r["id"] in ids and r["style"] in b["styles"]
        assert funny.funny_problems(r, funny.pick_seed(r["id"])) == [], r["id"]


def test_funny_rules():
    from src import funny
    seed = funny.pick_seed("goat-parkour")
    good = funny.bank()["ready"][0]
    mean = dict(good, lines=good["lines"][:-1] + [{"text": "Then we prank the scared goat for fun lol", "footage": "goat"}])
    assert funny.funny_problems(mean, seed)
    off = dict(good, lines=good["lines"][:-1] + [{"text": "And that is the whole show, folks, goodnight", "footage": "trophy"}])
    assert funny.funny_problems(off, seed)


def test_funny_uses_ready_scripts_first(monkeypatch):
    from src import funny
    monkeypatch.setattr(funny, "USED", funny.DATA / "_no_such_file.json")       # a fresh channel: nothing used yet
    out = funny.write_funny_short()
    assert out["kind"] == "funny" and out["format"].startswith("funny_ready") and out["provider"] == "hand-written"


def test_funny_slot_description_and_playlist():
    from src import funny
    from src.pipeline import next_funny_slot
    from src.upload import description, playlist_for, tags_for
    now = datetime.now(timezone.utc)
    s = next_funny_slot()
    assert s - now > __import__("datetime").timedelta(hours=6) and s.strftime("%H:%M") == "16:00"
    mon = datetime(2026, 12, 21, 16, tzinfo=timezone.utc)
    assert funny.pet_question_day(mon) and not funny.pet_question_day(datetime(2026, 12, 22, tzinfo=timezone.utc))
    r = dict(funny.bank()["ready"][0], type="short", kind="funny", format="funny_ready_sports",
             pet_question=funny.pet_question(mon))
    d = description(r, [{"credit": "Pexels", "license": "Pexels License"}])
    assert d.startswith("😂") and "pet" in d.lower() and "#funnyanimals" in d and "#shorts" in d
    assert playlist_for(r) == "Funny Animals 😂"
    assert "funny animal videos" in tags_for(r) and "true animal stories" not in tags_for(r)


def test_studio_parses_plain_script():
    from src.studio import parse_script, problems
    s = parse_script("title: The Dog Who Waited\nhook: 9 YEARS\nanimal: akita dog\nkind: true\n\n"
                     "Every evening, one dog sat outside a station. [akita dog]\n"
                     "He waited. For nine years, he never missed a day.\n"
                     "In the end, a penguin waddled past.\n")
    assert s["type"] == "short" and s["illustrative"] and s["hook_text"] == "9 YEARS"
    assert [x["footage"] for x in s["lines"]] == ["akita dog", "akita dog", "penguin"]
    assert s["lines"][1]["text"] == "He waited. For nine years, he never missed a day."   # tiny sentence joined
    assert problems(s) == []
    assert problems(parse_script("A great lesson for students about the lion."))


def test_studio_long_has_intro_chapters_outro():
    from src.studio import parse_script
    s = parse_script("Three animals refused to quit.\n## Hachiko\nAn akita dog waited. [akita dog]\n"
                     "He waited for years.\n## Penguin\nA penguin stood in the storm.\nWhich one moved you?", long=True)
    assert s["intro"].startswith("Three") and s["outro"].startswith("Which")
    assert [c["heading"] for c in s["chapters"]] == ["Hachiko", "Penguin"]


def test_soundtrack_moods_and_levels(tmp_path):
    import wave
    from src import soundtrack
    assert soundtrack.mood_for({"kind": "funny"}) == "playful"
    assert soundtrack.mood_for({"lines": [{"text": "The lion hunts. The zebra must escape the predator."}]}) == "tense"
    assert soundtrack.mood_for({"lines": [{"text": "He waited for his owner."}]}) == "emotional"
    loop = soundtrack.compose("playful", "t", bars=4)
    assert loop.shape[0] == 2 and 0.5 < abs(loop).max() <= 0.9
    out = soundtrack.music_track("emotional", 6.0, tmp_path / "m.wav", "t")
    with wave.open(str(out)) as w:
        assert abs(w.getnframes() / w.getframerate() - 6.0) < 0.01
    soundtrack.sfx_track(5.0, tmp_path / "s.wav", [1.0, 2.5], True)


def test_captions_emphasis():
    from src.render import _word
    assert "E5FF" in _word("waited", True)              # spoken word turns yellow
    assert "7AFF55" in _word("nine", False) or "7AFF55" in _word("9", False)
    assert _word("station", False) == "STATION"


def test_short_captions_stay_still(tmp_path):
    from src.render import LINE_CHARS, Line, captions_ass
    texts = ["She picks the boy up. Gently. She cradles him like he's hers.",
             "When the other gorillas come closer, she keeps them away.", "Unbelievably extraordinarily brave."]
    lines, offsets = [], []
    for t in texts:
        words = [(0.06 + k * .3, 0.3 + k * .3, w) for k, w in enumerate(t.split())]
        offsets.append(sum(x.dur + 0.06 for x in lines))
        lines.append(Line(t, tmp_path, len(words) * .3 + .1, words))
    captions_ass(lines, offsets, 1080, 1920, tmp_path / "c.ass", short=True, hook_text="Nobody breathed")
    ass = (tmp_path / "c.ass").read_text(encoding="utf-8")
    assert "\\fsc" not in ass and "\\t(" not in ass                       # nothing grows, shrinks or bounces
    rows = [l.split(",", 9) for l in ass.splitlines() if ",Cap,,0,0,0,," in l]
    shown = [re.sub(r"\{.*?\}", "", r[9]) for r in rows]
    assert len(rows) == sum(len(t.split()) for t in texts)              # every spoken word gets its yellow
    assert all(a[2] == b[1] for a, b in zip(rows, rows[1:]))            # and the text never blinks off in between
    blocks = list(dict.fromkeys(shown))
    assert blocks[0].replace("\\N", " ") == "SHE PICKS THE BOY UP. GENTLY."
    assert " ".join(blocks).replace("\\N", " ") == " ".join(texts).upper()
    for part in (p for b in blocks for p in b.split("\\N")):
        assert len(part) <= LINE_CHARS or " " not in part


def test_short_captions_break_between_phrases():
    from src.render import _short_captions
    for text, wrong in (("A three-year-old falls 18 feet into a gorilla enclosure.", "18"),
                        ("Brookfield Zoo, near Chicago, August 1996.", "near")):
        words = text.split()
        caps = [words[a:b] for a, b in _short_captions(words)]
        assert sum(caps, []) == words and wrong not in [c[-1] for c in caps]


def test_punctuation_comes_back_when_the_voice_joins_words(tmp_path):
    from src.render import Line, _punctuated
    said = ["Brookfield", "Zoo", "near", "Chicago", "August 1996"]
    line = Line("Brookfield Zoo, near Chicago, August 1996.", tmp_path, 3.0, [(k, k + 1, w) for k, w in enumerate(said)])
    assert [w for _, _, w in _punctuated([line])[0].words] == ["Brookfield", "Zoo,", "near", "Chicago,", "August 1996."]


def test_true_story_numbers_must_be_in_facts():
    from src.story import number_problems
    story = {"kind": "true", "facts": ["The journey was about 2,500 miles", "Six months later, in 1924, he came home"]}
    assert number_problems({"lines": [{"text": "He walked half-a-thousand miles"}]}, story)
    assert number_problems({"lines": [{"text": "For 12 years he waited"}]}, story)
    assert not number_problems({"lines": [{"text": "Six months. 2,500 miles. Thousands of steps."}]}, story)
    assert not number_problems({"lines": [{"text": "For 12 years"}]}, dict(story, kind="journey"))


def test_vision_labels_and_fail_open(tmp_path, monkeypatch):
    from src import vision
    assert vision.is_animal("border collie") and vision.is_animal("Tabby, tabby cat") is not None
    assert not vision.is_animal("pier") and not vision.is_animal("beach wagon")
    monkeypatch.delenv("CF_ACCOUNT_ID", raising=False)
    assert vision.shows_animal(tmp_path / "missing.mp4")            # no keys / no frame: keep the clip


def test_queue_scripts_are_valid_and_true_to_facts():
    from src.studio import DONE, QUEUE, parse_script, problems
    from src.story import _bank, number_problems
    bank = {s["id"]: s for s in _bank()["stories"]}
    files = sorted(QUEUE.glob("*.txt")) + sorted(DONE.glob("*.txt"))     # every upload moves one from queue to done
    assert files
    for f in files:
        s = parse_script(f.read_text(encoding="utf-8"))
        assert problems(s) == [], f.name
        assert 60 <= sum(len(x["text"].split()) for x in s["lines"]) <= 125, f.name
        if s.get("topic") in bank:
            assert number_problems(s, bank[s["topic"]]) == [], f.name


def test_next_queued_picks_the_right_slot_and_survives_an_empty_queue(tmp_path, monkeypatch):
    """Uses its own queue: the real one runs dry as Shorts go out, and that must never fail the daily run."""
    from src import studio
    monkeypatch.setattr(studio, "QUEUE", tmp_path / "queue")
    monkeypatch.setattr(studio, "DONE", tmp_path / "done")
    monkeypatch.setattr("src.script.USED", tmp_path / "used.json")                       # nothing told yet
    assert studio.next_queued(funny=True) is None               # no folder (git drops empty ones)
    studio.QUEUE.mkdir()
    assert studio.next_queued(funny=False) is None
    done = studio.ROOT / "studio" / "done"
    for name in ("01_hachiko.txt", "50_goat_side_quest.txt"):
        (studio.QUEUE / name).write_text((done / name).read_text(encoding="utf-8"), encoding="utf-8")
    assert studio.next_queued(funny=False)[1].name == "01_hachiko.txt"
    script, path = studio.next_queued(funny=True)
    assert script["kind"] == "funny" and path.name == "50_goat_side_quest.txt"
    studio.mark_done(path)
    assert studio.next_queued(funny=True) is None               # funny ones used up, stories still waiting
    assert studio.next_queued(funny=False) is not None


def test_funny_shorts_only_on_their_days(monkeypatch):
    from datetime import datetime, timezone
    from src import pipeline
    monkeypatch.setitem(pipeline.CONFIG["schedule"], "funnyDays", ["Monday", "Wednesday", "Friday"])
    lean = {}
    monkeypatch.setattr(pipeline, "load_json", lambda *a: {"lean": lean})
    week = [datetime(2026, 12, 21 + i, 16, tzinfo=timezone.utc) for i in range(7)]      # Monday to Sunday
    monkeypatch.setitem(pipeline.CONFIG["schedule"], "funnyDaysFrom", {"2026-12-25": ["Sunday"]})
    assert [pipeline.funny_day(d) for d in week] == [True, False, True, False, False, False, True]
    monkeypatch.delitem(pipeline.CONFIG["schedule"], "funnyDaysFrom")
    assert [pipeline.funny_day(d) for d in week] == [True, False, True, False, True, False, False]
    lean["funny"] = 0.8                                     # the review says people swipe them away: one a week
    assert [pipeline.funny_day(d) for d in week] == [False, False, False, False, True, False, False]
    monkeypatch.setattr(pipeline, "next_funny_slot", lambda: week[1])
    monkeypatch.setattr(pipeline, "already_scheduled", lambda *a, **k: 1 / 0)            # must stop before this
    assert pipeline.do_funny(dry=False) == 0
    monkeypatch.delitem(pipeline.CONFIG["schedule"], "funnyDays")
    assert pipeline.funny_day(week[1])


def test_one_deep_narrator_for_every_video():
    from src import voice
    from src.common import CONFIG
    from src.script import pick_voice
    assert {pick_voice() for _ in range(10)} == {CONFIG["voices"][0]}
    assert set(CONFIG["voicePitch"]) == set(CONFIG["voices"])                    # every backup is tuned too
    assert all(voice.pitch_for(v).endswith("Hz") and voice.pitch_for(v)[0] in "+-" for v in CONFIG["voices"])


def test_a_short_never_mixes_two_voices(tmp_path, monkeypatch):
    from src import render, voice
    from src.common import CONFIG
    asked = []

    def edge(text, name, out, rate, pitch, patient=False):
        asked.append((name, pitch))
        if name == CONFIG["voices"][0] and text == "Two":
            raise RuntimeError("no answer")
        return [(0, 1, text)]

    def no_kokoro(text, out):
        raise ImportError("kokoro")
    monkeypatch.setattr(voice, "_edge_retry", edge)
    monkeypatch.setattr(voice, "_kokoro", no_kokoro)
    monkeypatch.setattr(voice, "_smooth", lambda p, w: (p, w))
    monkeypatch.setattr(voice, "duration", lambda p: 1.0)
    lines = render._one_voice(["One", "Two", "Three"], CONFIG["voices"][0], tmp_path, max_total=38.0)
    backup = CONFIG["voices"][1]
    assert len(lines) == 3 and asked[-3:] == [(backup, voice.pitch_for(backup))] * 3


def _speech(seconds, level=0.2):
    import numpy as np
    from src.voice import RATE
    t = np.arange(int(seconds * RATE)) / RATE
    return (level * np.sin(2 * np.pi * 110 * t) * (0.8 + 0.2 * np.sin(2 * np.pi * 4 * t))).astype("float32")


def test_a_line_has_no_holes_clicks_or_level_jumps(tmp_path):
    import numpy as np
    from src import voice
    rng = np.random.default_rng(1)

    def hush(seconds):
        return rng.normal(0, 0.0004, int(seconds * voice.RATE)).astype("float32")
    breath = rng.normal(0, 0.004, int(0.04 * voice.RATE)).astype("float32")      # used to hide the hole around it
    for level in (0.05, 0.3):
        raw = tmp_path / f"raw{level}.wav"
        voice._write(raw, np.concatenate([hush(0.4), _speech(1, level), hush(0.5), breath * level * 4, hush(0.45), _speech(1, level),
                                          hush(0.8)]))
        assert voice.pauses(raw, 0.9)
        clean, words = voice._smooth(raw, [(0.4, 1.4, "One"), (2.39, 3.39, "two")])
        assert not voice.pauses(clean, 0.3)
        x = voice._read(clean)
        assert abs(len(x) / voice.RATE - 2.42) < 0.06
        assert abs(words[0][0] - 0.06) < 0.03 and abs(words[1][0] - 1.30) < 0.04          # captions stay on the words
        assert np.abs(np.diff(x)).max() < 0.02                                            # no click at a join or an edge
        middle = x[int(0.3 * voice.RATE):int(0.8 * voice.RATE)]
        assert 0.08 < np.sqrt((middle ** 2).mean()) < 0.12                                # every line equally loud


def test_a_line_that_was_cut_off_is_not_used(tmp_path, monkeypatch):
    import sys
    import types
    import pytest
    from src import voice

    class Cut:
        def __init__(self, *a, **k):
            pass

        async def stream(self):
            yield {"type": "audio", "data": b"x" * 5000}
            yield {"type": "WordBoundary", "offset": 0, "duration": 5e6, "text": "Togo"}
    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=Cut))
    monkeypatch.setattr(voice, "duration", lambda p: 1.0)
    with pytest.raises(RuntimeError, match="middle of the line"):
        voice._edge("Togo was the real hero.", "v", tmp_path / "a.mp3", "+0%", "+0Hz")
