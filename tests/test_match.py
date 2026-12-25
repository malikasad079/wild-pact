from src import framing, funny, match


def _shots(n=8, length=4.0):
    return [{"id": f"S{i}", "clip": {"id": f"c{i}", "query": "goat"}, "start": 2.0, "end": 2.0 + length,
             "action": f"a goat climbs onto rock number {i}", "energy": "lively"} for i in range(1, n + 1)]


def test_frame_numbers_become_seconds_and_nonsense_is_dropped():
    spans = [(i * 2.0, i * 2.0 + 2) for i in range(6)]
    got = match.parse_moments({"moments": [
        {"from": 2, "to": 3, "action": "a goat jumps over a log", "energy": "lively"},
        {"from": 9, "to": 12, "action": "frames that do not exist"}, {"from": "x", "to": 1, "action": "bad"},
        {"from": 5, "to": 99, "action": "a goat eats dry leaves"}]}, spans)
    assert [(m["start"], m["end"]) for m in got] == [(2.0, 6.0), (8.0, 12.0)]


def test_script_must_use_real_shots_once_and_fit_their_length():
    shots = _shots(3)
    ok = [{"shot": "S1", "text": "This goat climbs."}, {"shot": "S2", "text": "So does this one."}]
    assert not match.shot_problems(ok, shots)
    bad = match.shot_problems([{"shot": "S1", "text": "word " * 30}, {"shot": "S1", "text": "again"},
                               {"shot": "S9", "text": "none"}], shots)
    assert len(bad) == 4


def test_shot_starts_inside_the_moment():
    pts = [(t + 0.25, (0.4, 0.3, 0.6, 0.9), 0.95 if t < 4 else 0.5) for t in [i * 0.5 for i in range(40)]]
    track = {"dur": 20.0, "w": 1920, "h": 1080, "points": pts}
    assert framing.plan(track, 3.0, 1080, 1920)["start"] < 4                       # the clearest view...
    assert 12 <= framing.plan(track, 3.0, 1080, 1920, None, (12.0, 16.0))["start"] <= 13   # ...but the action wins
    assert framing.plan(track, 3.0, 1080, 1920, None, (12.0, 13.5))["start"] == 12


def test_align_gives_lines_their_moment_and_never_raises(monkeypatch):
    monkeypatch.setattr(match, "library", lambda q, portrait=True, story=False: _shots())
    monkeypatch.setattr(match, "generate_json", lambda *a, **k: (
        {"lines": [{"line": 1, "shot": "S3", "score": 9}, {"line": 2, "shot": "S4", "score": 6}]}, "x"))
    script = {"lines": [{"text": "He climbs.", "footage": "goat"}, {"text": "Again.", "footage": "goat"}]}
    match.align(script)
    assert [x["moment"]["clip"]["id"] for x in script["lines"]] == ["c3", "c4"]

    def boom(*a, **k):
        raise RuntimeError("quota")
    monkeypatch.setattr(match, "generate_json", boom)
    script = {"lines": [{"text": "He climbs.", "footage": "goat"}]}
    match.align(script)
    assert "moment" not in script["lines"][0]


def test_funny_script_is_rewritten_until_the_pictures_match(monkeypatch):
    seed = funny.pick_seed("goat-parkour")
    draft = {"title": "This Goat Climbs Every Rock He Sees 😂", "hook_text": "GOAT GYM", "description": "Funny goat.",
             "lines": [{"shot": f"S{i}", "text": f"{w} goat climbs another rock and looks extremely proud of himself today"
                        if i > 1 else "This goat climbs everything."} for i, w in enumerate("a Our That This One Every".split(), 1)]}
    calls, scores = [], iter([[(2, 3.0, "no rock")] + [(i, 9.0, "") for i in (3, 4)], [(i, 9.0, "") for i in range(1, 7)]])

    def write(system, user, n, validate=None):
        import copy
        d = copy.deepcopy(draft)
        assert not validate(d), validate(d)
        calls.append(user)
        return d, "x"
    monkeypatch.setattr(funny, "generate_json", write)
    monkeypatch.setattr(funny.time, "sleep", lambda s: None)
    monkeypatch.setattr(match, "library", lambda q: _shots(length=6.0))
    monkeypatch.setattr(match, "judge", lambda lines: next(scores))
    d = funny._from_shots(seed, "roast")
    assert len(calls) == 2 and "no rock" in calls[1]
    assert all(x["moment"]["start"] == 2.0 for x in d["lines"]) and d["kind"] == "funny"


def test_busy_model_hands_the_clip_to_the_next_one_and_is_asked_again(monkeypatch, tmp_path):
    import io
    import urllib.error
    monkeypatch.setattr(match, "SEEN_ACTIONS", tmp_path / "seen.json")
    monkeypatch.setattr(match, "_off", {})
    for k in ("GROQ_API_KEY", "CF_ACCOUNT_ID", "CF_API_TOKEN"):
        monkeypatch.setenv(k, "k")
    asked = []

    def look(path, query, model, url, key):
        asked.append(model)
        if model == match.GROQ_MODEL:
            raise urllib.error.HTTPError(url, 429, "", {}, io.BytesIO(b"tokens per minute (ITPM)"))
        return [{"start": 0.0, "end": 3.0, "action": "a goat climbs", "energy": "lively"}]
    monkeypatch.setattr(match, "look", look)
    assert match.watch({"id": "a"}, tmp_path, "goat") == match.watch({"id": "a"}, tmp_path, "goat")   # remembered
    assert match.watch({"id": "b"}, tmp_path, "goat")
    assert asked == [match.GROQ_MODEL, match.CF_BEST] * 2


def test_matching_waits_for_a_busy_model_when_the_others_are_used_up(monkeypatch, tmp_path):
    import io
    import urllib.error
    monkeypatch.setattr(match, "SEEN_ACTIONS", tmp_path / "seen.json")
    monkeypatch.setattr(match, "_off", {})
    waits, asked = [], []
    monkeypatch.setattr(match.time, "sleep", waits.append)
    for k in ("GROQ_API_KEY", "CF_ACCOUNT_ID", "CF_API_TOKEN"):
        monkeypatch.setenv(k, "k")

    def look(path, query, model, url, key):
        asked.append(model)
        if model != match.GROQ_MODEL:
            raise urllib.error.HTTPError(url, 429, "", {}, io.BytesIO(b"used up your daily free allocation"))
        if asked.count(model) < 3:
            raise urllib.error.HTTPError(url, 429, "", {}, io.BytesIO(b"tokens per minute (TPM)"))
        return [{"start": 0.0, "end": 3.0, "action": "a penguin slides", "energy": "lively"}]
    monkeypatch.setattr(match, "look", look)
    assert match.watch({"id": "a"}, tmp_path, "penguin")
    assert waits == [20, 20] and asked.count(match.CF_BEST) == 1


def test_crop_goes_to_the_animal_that_acts_and_stories_keep_the_breed():
    pts = [(i * 0.5 + 0.25, (0.7, 0.5, 0.95, 0.9), 0.9) for i in range(20)]
    track = {"dur": 10.0, "w": 1920, "h": 1080, "points": pts}
    p = framing.plan(track, 2.0, 1080, 1920, None, (0.0, 2.5), [0.1, 0.3])
    assert all(x <= 0.2 * 1920 <= x + p["cw"] for x, _ in p["path"])
    assert framing.plan(track, 2.0, 1080, 1920, None, (0.0, 2.5), [0.72, 0.9]) == \
        framing.plan(track, 2.0, 1080, 1920, None, (0.0, 2.5))
    assert match.BREED.findall("husky snow sled dogs") == ["husky"]


def test_goat_kids_are_goats_but_children_stay_out():
    from src.footage import relevant
    assert relevant({"id": "pixabay-1", "text": "goat, kid, young goat, climbing, rock"}, "goat climbing")
    assert not relevant({"id": "pixabay-2", "text": "goat, kid, girl, petting"}, "goat")
    assert not relevant({"id": "pixabay-3", "text": "dog, kid, playing"}, "dog")


def test_breed_story_waits_instead_of_showing_other_dogs(monkeypatch):
    import pytest
    from src.render import NoFootage
    monkeypatch.setattr(match, "library", lambda q, portrait=True, story=False: _shots(3))
    monkeypatch.setattr(match, "can_see", lambda allow_groq=True: True)
    script = {"kind": "true", "lines": [{"text": "Togo runs.", "footage": "husky"}]}
    with pytest.raises(NoFootage):
        match.align(script, strict=True)
    match.align(script)                                                             # your own Studio script: never blocked
    assert "moment" not in script["lines"][0]


def test_only_the_right_living_animal_outside_a_lab_is_shown():
    bad = [("rat", "Snake lies on a log, head raised, moving its head slightly forward"),
           ("rat", "Birds fly low over the water and grass, with one landing on the water."),
           ("rat", "A dark rat lies motionless on its side on a wet, debris-strewn surface."),
           ("rat face", "White rat stands on bedding in a cage, facing forward with a wire attached to its back."),
           ("rat", "White rat stands on bedding, holding a metal tube in its mouth."),
           ("gorilla mother", "Chimpanzee runs with a branch, then falls onto the dirt"),
           ("gorilla", "Gorilla is not visible in the frame, which shows only the forest floor and trees"),
           ("goat", "A deer lies still on the grass with its head facing left.")]
    good = [("rat", "Two rats sleep close together in a burrow"), ("border collie", "A dog runs across the grass"),
            ("snow monkey", "Macaques sit in the steaming water"), ("goat", "Chickens stand on grass while a white goat walks away"),
            ("goat", "A goat pushes its head through a wire fence"), ("parrot", "The bird turns its head"),
            ("whale calf", "A calf swims beside a whale"), ("hot spring", "Steam rises from a pool while a bird flies over"),
            ("bear cub", "A cub climbs a tree"), ("gorilla", "The animal sits among green leaves")]
    assert [x for x in bad if match.suits(x[1], x[0])] == []
    assert [x for x in good if not match.suits(x[1], x[0])] == []


def test_the_watcher_leaves_out_other_dead_and_lab_animals(monkeypatch, tmp_path):
    import json
    monkeypatch.setattr(match, "sheet", lambda path, *a: (b"", [(0.0, 2.0), (2.0, 4.0)]))
    answer = {"animal": "rat", "right_animal": True, "alive": True, "lab": False, "people": False,
              "moments": [{"from": 1, "to": 2, "action": "Rat walks across the gravel", "energy": "slow"}]}

    def look(**change):
        monkeypatch.setattr(match, "_chat", lambda *a: json.dumps({**answer, **change}))
        return match.look(tmp_path / "a.mp4", "rat", "m", "u", "k")
    assert look()
    assert not look(right_animal=False) and not look(alive=False) and not look(lab=True)


def test_story_with_too_few_good_clips_is_told_another_day(monkeypatch):
    import pytest
    from src.render import NoFootage
    monkeypatch.setattr(match, "generate_json", lambda *a, **k: ({"lines": [{"line": 1, "shot": "S1", "score": 8}]}, "t"))
    script = {"kind": "trained", "lines": [{"text": "This rat has a job.", "footage": "rat"}]}
    monkeypatch.setattr(match, "library", lambda q, portrait=True, story=False: _shots(4))
    monkeypatch.setattr(match, "can_see", lambda allow_groq=True: True)
    with pytest.raises(NoFootage):
        match.align(script, strict=True)
    monkeypatch.setattr(match, "library", lambda q, portrait=True, story=False: _shots(5))
    monkeypatch.setattr(match, "can_see", lambda allow_groq=True: False)
    match.align(script, strict=True)
    assert script["lines"][0]["moment"]


def test_second_look_that_finds_another_animal_removes_the_shot(monkeypatch, tmp_path):
    from src import footage
    shots = _shots(3)
    monkeypatch.setattr(match, "SEEN_ACTIONS", tmp_path / "seen.json")
    monkeypatch.setattr(footage, "download", lambda clip: tmp_path)
    monkeypatch.setattr(match, "can_see", lambda allow_groq=True: True)
    monkeypatch.setattr(match, "_look_again", lambda c, p, s: {"shown": s["id"] != "S1", "energy": "still",
                                                              "action": "A dark bird floats in the water"})
    for keep in (True, False):
        mine = [dict(s) for s in shots]
        lines = [{"text": "It climbs.", "footage": "goat"}]
        match.attach(lines[0], mine[0], 10)
        match._recheck(lines, mine, keep=keep)
        assert "moment" not in lines[0] and [s["id"] for s in mine] == ["S2", "S3"]


def test_a_rat_snake_is_not_a_rat():
    from src.longform import right_animal, unfit
    assert unfit({"id": "commons-1", "text": "File:Black rat snake on a log.webm"}, "rat")
    assert unfit({"id": "commons-2", "text": "File:Chimpanzee_eating.webm"}, "gorilla mother")
    assert not unfit({"id": "commons-3", "text": "File:Gorille des plaines.webm"}, "gorilla")
    assert right_animal({"id": "pixabay-1", "text": "rat, rodent, garden"}, "rat")


def test_captions_in_a_row_are_not_a_script_and_a_clip_is_shown_twice_at_most():
    assert len(funny._voice_problems([{"text": "He walks like a king."}, {"text": "He sits like a king."},
                                      {"text": "Then he sleeps as if nothing happened."}])) == 2
    shots = _shots(3)
    shots[1]["clip"] = shots[2]["clip"] = shots[0]["clip"]
    lines = [{"shot": f"S{i}", "text": "one"} for i in (1, 2, 3)]
    assert match.shot_problems(lines, shots) and "jump" in match.shot_problems(lines[:2], shots)[0]


def test_scenery_is_only_a_place_without_an_animal():
    assert match.is_scenery("snowstorm") or "snowstorm" in match.PLACES
    assert not match.is_scenery("husky snow")
    assert all(match.is_scenery(p) for p in match.PLACES)


def test_daily_limit_moves_on_at_once(monkeypatch):
    from src import llm
    slept, asked = [], []
    monkeypatch.setattr(llm.time, "sleep", slept.append)

    def used_up(s, u, n):
        asked.append(1)
        raise llm.LLMError("HTTP 429 tokens per day (TPD)")
    monkeypatch.setattr(llm, "_providers", lambda: iter([("groq:a", used_up), ("cloudflare:b", lambda s, u, n: '{"a": 1}')]))
    assert llm.generate_json("s", "u")[1] == "cloudflare:b" and len(asked) == 1 and not slept


def test_unknown_animal_gets_a_wide_view_when_the_guesses_disagree():
    pts = [(i + 0.5, (0.1, 0.2, 0.3, 0.8), 0.0) for i in range(8)]                 # sharpest on the left
    track = {"dur": 8.0, "w": 1920, "h": 1080, "points": pts}
    p = framing.plan(track, 3.0, 1080, 1920, None, (0.0, 8.0), [0.55, 0.85])          # the model says: right
    assert p["fit"] and all(x <= 0.25 * 1920 and x + p["cw"] >= 0.75 * 1920 for x, _ in p["path"])
    assert not framing.plan(track, 3.0, 1080, 1920, None, (0.0, 8.0), [0.1, 0.32])["fit"]


def test_search_by_name_never_shows_people_or_another_animal():
    from src.footage import relevant
    from src.longform import right_animal
    assert not relevant({"id": "pixabay-9", "text": "gorilla row, kettlebell, fitness, strength"}, "gorilla")
    assert not right_animal({"id": "pixabay-8", "text": "giraffe, zoo"}, "gorilla")


def test_second_look_corrects_a_wrong_note_once_and_the_line_loses_that_shot(monkeypatch, tmp_path):
    from src import footage
    shots, asked = _shots(3), []
    for s in shots:
        s["energy"] = "lively"
    first = shots[0]
    monkeypatch.setattr(match, "SEEN_ACTIONS", tmp_path / "seen.json")
    match.save_json(match.SEEN_ACTIONS, {first["clip"]["id"]: {"t": 1, "moments": [
        {k: first[k] for k in ("start", "end", "action", "energy")}]}})
    monkeypatch.setattr(footage, "download", lambda clip: tmp_path)

    def again(clip, path, shot):
        asked.append(shot["id"])
        return {"shown": shot is not first, "action": "Penguins stand together on the rocks", "energy": "still"}
    monkeypatch.setattr(match, "_look_again", again)
    monkeypatch.setattr(match, "can_see", lambda allow_groq=True: True)
    lines = [{"text": "It slides down.", "footage": "penguin"}, {"text": "It swims.", "footage": "penguin"}]
    match.attach(lines[0], first, 10)
    match.attach(lines[1], shots[1], 10)
    assert match._recheck(lines, shots)
    assert "moment" not in lines[0] and lines[1]["moment"]
    assert first["action"].startswith("Penguins stand") and first["energy"] == "still"
    assert match.load_json(match.SEEN_ACTIONS, {})[first["clip"]["id"]]["moments"][0]["ok"]
    assert not match._recheck(lines, shots) and len(asked) == 2


def test_one_wrong_note_clears_the_other_notes_about_that_clip(monkeypatch, tmp_path):
    from src import footage
    a, b, other = _shots(3)
    b["clip"] = a["clip"]
    b.update(start=8.0, end=12.0, action="A penguin leans forward to slide", energy="slow")
    monkeypatch.setattr(match, "SEEN_ACTIONS", tmp_path / "seen.json")
    match.save_json(match.SEEN_ACTIONS, {a["clip"]["id"]: {"t": 1, "moments": [
        {k: s[k] for k in ("start", "end", "action", "energy")} for s in (a, b)]}})
    monkeypatch.setattr(footage, "download", lambda clip: tmp_path)
    monkeypatch.setattr(match, "can_see", lambda allow_groq=True: True)
    monkeypatch.setattr(match, "_look_again", lambda c, p, s: {"shown": False, "action": "Penguins stand on rocks", "energy": "still"})
    assert match.confirm([a], [a, b, other]) == {a["id"], b["id"]}
    assert b["action"] == match.UNCLEAR and "climbs" in other["action"]
    assert [m["action"] for m in match.load_json(match.SEEN_ACTIONS, {})[a["clip"]["id"]]["moments"]] == ["Penguins stand on rocks"]


def test_sheet_can_show_only_one_moment(tmp_path):
    import subprocess
    clip = tmp_path / "a.mp4"
    subprocess.run([match.ffmpeg(), "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:d=10:r=25", str(clip)], check=True)
    jpg, spans = match.sheet(clip, 4.0, 7.0)
    assert jpg and len(spans) == 6 and spans[0][0] == 4.0 and abs(spans[-1][1] - 7.0) < 0.01


def test_the_clip_that_shows_the_story_comes_first():
    """The snow monkeys of 24 Dec 2026 never got into their bath."""
    bath = "Japanese macaque, snow monkey, hot-spring, onsen, bathing"
    rows = [("macaque", "macaque, tree", False), ("macaque hot spring", bath, True), ("macaque hot spring", "macaque, rock", False)]
    best = min(rows, key=lambda r: match.clip_rank(*r, True))
    assert best[1] == bath
    assert match.clip_rank("macaque", "macaque, tree", False, True) < match.clip_rank("macaque", "macaque, tree", True, True)


def test_a_macaque_story_never_searches_for_any_monkey():
    asked = ["snow monkey", "macaque hot spring", "macaque", "monkey"]
    assert match.exact_species("monkey", asked) == "macaque hot spring"
    assert match.exact_species("snow monkey", asked) == "snow monkey"
    assert match.exact_species("monkey", ["monkey", "elephant"]) == "monkey"
