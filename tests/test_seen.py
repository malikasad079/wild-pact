"""Story Shorts written from the clips: only shown things, only listed facts, famous stories wait."""
import copy

import pytest

from src import match, pipeline, seen
from src.script import text_problems
from src.story import number_problems

OTTER = "sea-otter-day"
TEXTS = ["This sea otter is about to use a rock as a hammer.", "It has no blubber, and the ocean around it is cold.",
         "So it spends much of the day grooming its dense fur.", "That traps warm air against the skin.",
         "But staying warm burns through food fast.", "It eats about 25 percent of its own weight every day.",
         "And that is why it floats here with a rock and a shell, cracking lunch open on its own chest again."]


def _shots(n=9):
    return [{"id": f"S{i}", "clip": {"id": f"c{i}", "query": "sea otter"}, "start": 1.0, "end": 9.0, "action": f"otter does thing {i}",
             "energy": "lively" if i < 5 else ""} for i in range(1, n + 1)]


def _draft(texts=TEXTS):
    return {"title": "This Sea Otter Keeps a Hammer on Its Chest 🦦", "hook_text": "OTTER WITH TOOLS", "description": "Sea otter.",
            "lines": [{"shot": f"S{i}", "text": t} for i, t in enumerate(texts, 1)]}


@pytest.fixture
def studio(monkeypatch):
    """Fake clips, writer, checker and editor. Returns the prompts and lets a test set the answers."""
    s = {"prompts": [], "false": [], "drafts": [_draft()], "bad": [[]], "reviews": [{"hook": 8, "arc": 8, "accuracy": 9}]}

    def nth(key, n):
        return copy.deepcopy(s[key][min(n, len(s[key]) - 1)])

    def write(system, user, n, validate=None):
        if "fact checker" in system:
            return {"lines": [{"line": i, "ok": False, "wrong": "den"} for i in s["false"]] or [{"line": 1, "ok": True}]}, "x"
        d = nth("drafts", len(s["prompts"]))
        s["prompts"].append(user)
        if validate(d):
            raise seen.LLMError("; ".join(validate(d)))
        return d, "x"
    judged = []

    def judge(lines, facts=False):
        assert facts
        bad = nth("bad", len(judged))
        judged.append(1)
        return [(i, 3.0 if i in bad else 9.0, "not shown") for i in range(1, len(lines) + 1)]
    monkeypatch.setattr(seen, "generate_json", write)
    monkeypatch.setattr(seen.time, "sleep", lambda x: None)
    monkeypatch.setattr(seen, "critique", lambda story, d: s.update(facts=story["facts"]) or nth("reviews", len(judged) - 1))
    monkeypatch.setattr(seen.demand, "searches", lambda idea: [])
    monkeypatch.setattr(match, "can_see", lambda *a: True)
    monkeypatch.setattr(match, "library", lambda q, **k: _shots())
    monkeypatch.setattr(match, "confirm", lambda chosen, every: set())
    monkeypatch.setattr(match, "judge", judge)
    plain = [{k: v for k, v in a.items() if k != "script"} for a in seen.animals()]
    monkeypatch.setattr(seen, "animals", lambda: plain)
    return s


def test_every_line_shows_its_own_clip(studio):
    d = seen.write_seen_short(OTTER)
    assert [x["moment"]["clip"]["id"] for x in d["lines"]] == [f"c{i}" for i in range(1, 8)]
    assert d["kind"] == "seen" and d["topic"] == OTTER and not d["illustrative"]
    assert d["lines"][0]["beat"] == "hook" and d["lines"][-1]["beat"] == "payoff"
    assert "otter does thing 3" in studio["prompts"][0] and "The viewer sees: otter does thing 1" in studio["facts"]


def test_a_line_its_picture_does_not_show_is_rewritten_then_cut(studio):
    studio["bad"] = [[4, 5], [4]]
    d = seen.write_seen_short(OTTER)
    assert len(studio["prompts"]) == seen.ROUNDS and "line 5: not shown" in studio["prompts"][1]
    assert len(d["lines"]) == 6 and TEXTS[3] not in [x["text"] for x in d["lines"]]


def test_a_wrong_hook_or_an_invented_fact_is_never_published(studio):
    studio["bad"] = [[1]]
    assert seen.write_seen_short(OTTER) is None
    studio["bad"], studio["reviews"] = [[]], [{"hook": 9, "arc": 9, "invented": ["it is called Bob"]}]
    studio["prompts"].clear()
    assert seen.write_seen_short(OTTER) is None and "Bob" in studio["prompts"][1]


def test_a_number_that_is_not_a_fact_is_refused(studio):
    studio["drafts"] = [_draft([*TEXTS[:5], "It eats about 60 percent of its own weight every day.", TEXTS[6]])]
    assert seen.write_seen_short(OTTER) is None


def test_a_picture_that_is_another_animal_costs_the_draft(studio, monkeypatch):
    seenshots = []

    def confirm(chosen, every):
        if not seenshots:
            seenshots.append(every.remove(chosen[2]))
            return {"S3"}
        return set()
    monkeypatch.setattr(match, "confirm", confirm)
    studio["drafts"] = [_draft(), {**_draft(), "lines": [{**x, "shot": "S8"} if x["shot"] == "S3" else x for x in _draft()["lines"]]}]
    d = seen.write_seen_short(OTTER)
    assert d["lines"][2]["moment"]["clip"]["id"] == "c8"


def _pictures(monkeypatch, rows):
    """The editor's answer: which shots show each line."""
    monkeypatch.setattr(seen, "_fitting", lambda noun, shows, shots: copy.deepcopy(rows))


def test_our_own_story_goes_first_and_keeps_only_lines_with_a_clip(studio, monkeypatch):
    own = {**next(a for a in seen.animals() if a["id"] == OTTER), "script": {
        "title": "This Otter Carries Its Hammer", "hook_text": "POCKET", "question": "?", "shows": ["*"] * 8,
        "lines": [*TEXTS, "It dives to the moon."]}}
    monkeypatch.setattr(seen, "animals", lambda: [own])
    _pictures(monkeypatch, [["S1", "S2"], ["S1"], ["S2", "S3"], ["S4"], ["S4", "S5"], ["S6"], ["S7"], []])
    d = seen.write_seen_short(OTTER)
    assert not studio["prompts"] and [x["text"] for x in d["lines"]] == TEXTS     # the hook left S1 to line 2
    monkeypatch.setattr(seen, "_told", lambda: [{"kind": "seen", "topic": OTTER, "title": "This Otter Carries Its Hammer"}])
    assert seen.write_seen_short(OTTER)["title"] == _draft()["title"]        # already told: a new story


def test_a_note_that_was_wrong_costs_that_picture(studio, monkeypatch):
    animal = {**seen.animals()[0], "script": {"title": "t", "hook_text": "h", "question": "?", "lines": TEXTS, "shows": ["eats"] * 7}}
    _pictures(monkeypatch, [["S1", "S9"], ["S2"], ["S3"], ["S4"], ["S5"], ["S6"], ["S7"]])
    looks = iter([{"S1"}, set()])
    monkeypatch.setattr(match, "confirm", lambda chosen, every: next(looks))
    assert seen._cast(animal, _shots())["lines"][0]["shot"] == "S9"


def test_the_editor_lists_the_shots_for_each_picture(monkeypatch):
    monkeypatch.setattr(seen, "generate_json", lambda s, u, n, validate=None: (
        {"pictures": [{"picture": 1, "shots": ["S2", "S99"]}, {"picture": 3, "shots": []}]}, "x"))
    assert seen._fitting("otter", ["a clear view of it", "*", "climbs"], _shots(2)) == [["S2"], ["S1", "S2"], []]


def test_a_walk_is_not_a_meal():
    walk = "Giraffe walks slowly from left to right through tall grass and bushes"
    assert not seen._really("reaches for or eats leaves", walk)                    # shown on 25 Dec 2026
    assert not seen._really("eats or uses its tongue", "Giraffe stands at a feeder, head still")
    assert not seen._really("eats leaves or drinks", "Giraffe stands in a grassy field with scattered bushes")
    assert seen._really("reaches for or eats leaves", "Giraffe stretches its neck to a branch")
    assert seen._really("eats", "Goat lowers its head to graze") and seen._really("eats or sniffs the ground", "Bear, head down, walks")
    assert seen._really("eats, or a close view of the head", walk) and seen._really("stands, walks or lies calmly", walk)


def test_a_shot_the_editor_got_wrong_is_not_used(monkeypatch):
    monkeypatch.setattr(seen, "generate_json", lambda s, u, n, validate=None: ({"pictures": [{"picture": 1, "shots": ["S1", "S2"]}]}, "x"))
    shots = _shots(2)
    shots[0]["action"], shots[1]["action"] = "Otter lies still", "Otter eats a clam"
    assert seen._fitting("otter", ["eats"], shots) == [["S2"]]


def test_a_bent_fact_is_cut(studio):
    studio["false"] = [3]
    d = seen.write_seen_short(OTTER)
    assert "line 3: not in the facts: den" in studio["prompts"][1] and TEXTS[2] not in [x["text"] for x in d["lines"]]


def test_a_dull_story_only_goes_out_when_no_animal_gives_a_better_one(studio, monkeypatch):
    tried = []
    monkeypatch.setattr(seen, "_from_clips", lambda a, angle: tried.append(a["id"]) or
                        {"id": a["id"], "review": {"hook": [4, 5, 8, 9][len(tried) - 1], "arc": 8}})
    assert seen.write_seen_short()["id"] == tried[2] and len(set(tried)) == 3
    tried.clear()
    monkeypatch.setattr(seen, "_from_clips", lambda a, angle: tried.append(1) or {"review": {"hook": 6 - len(tried), "arc": 5}})
    assert seen.write_seen_short()["review"]["hook"] == 5


def test_look_alike_species_stay_out():
    bank = {a["id"]: a for a in seen.animals()}
    otter, bear = bank["sea-otter-day"], bank["bear-hungry"]
    assert seen.fits(otter, "sea-otter floating kelp") and not seen.fits(otter, "otter zoo river")
    assert seen.fits(bear, "brown bear river") and not seen.fits(bear, "Black bear cub sits on a branch")


def test_too_few_clips_means_another_animal(studio, monkeypatch):
    monkeypatch.setattr(match, "library", lambda q, **k: _shots(4))
    assert seen.write_seen_short() is None and not studio["prompts"]


def test_an_animal_rests_and_is_not_the_one_of_yesterday(monkeypatch):
    monkeypatch.setattr(seen.demand, "choose", lambda pool, **k: pool)
    told = [{"type": "short", "kind": "seen", "topic": OTTER, "title": "x"}] + \
        [{"type": "short", "kind": "funny", "topic": "goat-parkour", "title": "This Goat"}] * 3
    monkeypatch.setattr(seen, "load_json", lambda p, d: told if p == seen.USED else __import__("json").loads(p.read_text()))
    monkeypatch.setattr(seen, "_watched", lambda a: 0)
    ids = {a["id"] for a in seen.pick_animal()}
    assert OTTER not in ids and "goat-climb" not in ids and len(ids) > 15


def test_an_untold_story_goes_before_an_animal_that_comes_back(monkeypatch):
    ids = [a["id"] for a in seen.animals()]
    told = [{"type": "short", "kind": "seen", "topic": i, "title": "x"} for i in ids[:-2]]          # two are left untold
    monkeypatch.setattr(seen.demand, "choose", lambda pool, **k: pool)
    monkeypatch.setattr(seen, "load_json", lambda p, d: told if p == seen.USED else __import__("json").loads(p.read_text()))
    monkeypatch.setattr(seen, "_watched", lambda a: 0)
    assert {a["id"] for a in seen.pick_animal()} <= set(ids[-2:])


def test_an_animal_whose_clips_were_watched_before_goes_first(monkeypatch):
    notes = {f"c{i}": {"moments": [{"action": "a giraffe eats leaves"}]} for i in range(9)}
    notes |= {f"b{i}": {"moments": [{"action": "a black bear climbs"}]} for i in range(9)}          # not a brown bear
    monkeypatch.setattr(seen, "load_json", lambda p, d: [] if p == seen.USED else notes if p == match.SEEN_ACTIONS
                        else __import__("json").loads(p.read_text()))
    monkeypatch.setattr(seen.demand, "choose", lambda pool, **k: pool)
    assert [a["id"] for a in seen.pick_animal()] == ["giraffe-height"]


def test_calm_clips_are_enough_for_our_own_story(studio, monkeypatch):
    own = {**seen.animals()[0], "script": {"title": "t", "hook_text": "h", "question": "?", "lines": TEXTS, "shows": ["*"] * 7}}
    monkeypatch.setattr(seen, "animals", lambda: [own])
    monkeypatch.setattr(match, "library", lambda q, **k: [{**s, "energy": "still"} for s in _shots()])
    _pictures(monkeypatch, [[f"S{i}"] for i in range(1, 8)])
    assert len(seen.write_seen_short(OTTER)["lines"]) == 7
    _pictures(monkeypatch, [[]] * 7)
    assert seen.write_seen_short(OTTER) is None and not studio["prompts"]


def test_the_fact_bank_is_complete_and_clean():
    bank = seen.animals()
    assert len(bank) >= 20 and len({a["id"] for a in bank}) == len(bank)
    for a in bank:
        assert a["kind"] == "seen" and a["sources"] and len(a["facts"]) >= 4 and len(a["footage"]) == 3
        assert not text_problems(" ".join([a["title_seed"], *a["facts"]])), a["id"]
        assert len(a["script"]["shows"]) == len(a["script"]["lines"])
        s = {**a["script"], "lines": [{"text": x} for x in a["script"]["lines"]]}
        assert not number_problems(s, a) + seen.seen_problems(s), a["id"]
    assert number_problems({"title": "99 otters", "lines": []}, bank[0])


def test_the_daily_story_comes_from_the_clips_and_the_famous_ones_wait(monkeypatch):
    made = []
    monkeypatch.setattr(pipeline, "_finish_short", lambda script, *a, **k: made.append(script) or 0)
    monkeypatch.setattr("src.story.from_clips", lambda: True)               # the review's numbers chose it this time
    monkeypatch.setattr("src.studio.next_queued", lambda **k: None)
    monkeypatch.setattr(seen, "write_seen_short", lambda i=None: {"kind": "seen"})
    assert pipeline.do_short(True) == 0 and made == [{"kind": "seen"}]
    # nothing can be watched today: a plain story about one of these animals, still not a famous one
    monkeypatch.setattr(seen, "write_seen_short", lambda i=None: None)
    monkeypatch.setattr(pipeline, "_has_footage", lambda s: True)
    monkeypatch.setattr("src.match.guide", lambda q: "")
    monkeypatch.setattr(seen.demand, "choose", lambda pool, **k: pool[0])
    monkeypatch.setattr("src.story.write_story_short", lambda story, **k: story)
    pipeline.do_short(True)
    assert made[1]["kind"] == "seen" and made[1]["provider"] == "hand-written" and not any(x.get("moment") for x in made[1]["lines"])
    pipeline.do_short(True, story="hachiko")               # asked for by hand: told
    assert made[2]["id"] == "hachiko"


def test_a_line_that_goes_on_stays_on_the_picture_or_leaves_with_its_line(studio, monkeypatch):
    animal = {**seen.animals()[0], "script": {"title": "t", "hook_text": "h", "question": "?", "lines": [f"{w} words that make this line long enough to keep."
              for w in "a b c d e f g h".split()], "goes_on": [1, 4]}}

    animal["script"]["shows"] = ["*"] * 8
    _pictures(monkeypatch, [[] if i in (1, 3) else [f"S{i + 1}"] for i in range(8)])         # nothing shows line 2 and line 4
    monkeypatch.setattr(seen, "KEEP_LINES", 5)
    texts = [x["text"][:1] + str(len(x["text"].split())) for x in seen._cast(animal, _shots())["lines"]]
    assert texts == ["a20", "c10", "f10", "g10", "h10"]


def test_a_draft_that_does_not_fit_its_pictures_is_not_checked_further(studio, monkeypatch):
    checks = []
    monkeypatch.setattr(seen, "unsupported", lambda d, a: checks.append(1) or [])
    studio["bad"] = [[1, 2, 3, 4], []]
    assert seen.write_seen_short(OTTER)["title"] == _draft()["title"]
    assert len(studio["prompts"]) == 2 and len(checks) == 1      # the second draft fits: only that one is checked
