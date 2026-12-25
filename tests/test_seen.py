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
    s = {"prompts": [], "drafts": [_draft()], "bad": [[]], "reviews": [{"hook": 8, "arc": 8, "accuracy": 9}]}

    def nth(key, n):
        return copy.deepcopy(s[key][min(n, len(s[key]) - 1)])

    def write(system, user, n, validate=None):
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
    monkeypatch.setattr(match, "library", lambda q: _shots())
    monkeypatch.setattr(match, "confirm", lambda chosen, every: set())
    monkeypatch.setattr(match, "judge", judge)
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


def test_too_few_clips_means_another_animal(studio, monkeypatch):
    monkeypatch.setattr(match, "library", lambda q: _shots(4))
    assert seen.write_seen_short() is None and not studio["prompts"]


def test_an_animal_rests_and_is_not_the_one_of_yesterday(monkeypatch):
    monkeypatch.setattr(seen.demand, "choose", lambda pool, **k: pool)
    told = [{"type": "short", "kind": "seen", "topic": OTTER, "title": "x"}] + \
        [{"type": "short", "kind": "funny", "topic": "goat-parkour", "title": "This Goat"}] * 3
    monkeypatch.setattr(seen, "load_json", lambda p, d: told if p == seen.USED else __import__("json").loads(p.read_text()))
    ids = {a["id"] for a in seen.pick_animal()}
    assert OTTER not in ids and "goat-climb" not in ids and len(ids) > 15


def test_the_fact_bank_is_complete_and_clean():
    bank = seen.animals()
    assert len(bank) >= 20 and len({a["id"] for a in bank}) == len(bank)
    for a in bank:
        assert a["kind"] == "seen" and a["sources"] and len(a["facts"]) >= 4 and len(a["footage"]) == 3
        assert not text_problems(" ".join([a["title_seed"], *a["facts"]])), a["id"]
    assert number_problems({"title": "99 otters", "lines": []}, bank[0])


def test_the_daily_story_comes_from_the_clips_and_the_famous_ones_wait(monkeypatch):
    made = []
    monkeypatch.setattr(pipeline, "_finish_short", lambda script, *a, **k: made.append(script) or 0)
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
    assert made[1]["kind"] == "seen"
    pipeline.do_short(True, story="hachiko")               # asked for by hand: told
    assert made[2]["id"] == "hachiko"
