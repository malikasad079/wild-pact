"""The free AI requests are shared by every video: none may be spent twice or for nothing."""
from __future__ import annotations

import json

import pytest

from src import llm, longform, seo, story


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(llm, "_used_up", {})
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)


@pytest.mark.parametrize("message", ["api.groq.com HTTP 429: on requests per day (RPD): Limit 100, Used 100",
                                     "api.cloudflare.com HTTP 429: you have used up your daily free allocation of 10,000 neurons"])
def test_a_writer_whose_day_is_used_up_is_not_asked_again(monkeypatch, message):
    asked = []

    def used_up(s, u, n):
        asked.append(1)
        raise llm.LLMError(message)
    monkeypatch.setattr(llm, "_providers", lambda: iter([("a", used_up), ("b", lambda s, u, n: '{"x": 1}')]))
    assert [llm.generate_json("s", "u")[1] for _ in range(3)] == ["b"] * 3 and len(asked) == 1
    monkeypatch.setattr(llm, "REST", 0)                       # the limit frees up bit by bit: later it is asked again
    llm.generate_json("s", "u")
    assert len(asked) == 2


def test_a_used_up_groq_still_stops_the_planner(monkeypatch):
    def used_up(s, u, n):
        raise llm.LLMError("api.groq.com HTTP 429: requests per day (RPD)")
    monkeypatch.setattr(llm, "_providers", lambda: iter([("groq:openai/gpt-oss-120b", used_up)]))
    for _ in range(2):                                        # also when the limit is only remembered
        with pytest.raises(longform.QuotaUsed):
            longform.write_chapter(STORY)


def test_a_limit_per_minute_is_only_waited_for(monkeypatch):
    replies = iter([llm.LLMError("groq HTTP 429: tokens per minute (TPM)"), '{"x": 1}'])

    def busy(s, u, n):
        r = next(replies)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(llm, "_providers", lambda: iter([("a", busy)]))
    assert llm.generate_json("s", "u")[1] == "a" and not llm._used_up


def test_a_correction_gets_the_draft_it_has_to_correct(monkeypatch):
    prompts, drafts = [], iter(['{"n": 1}', '{"n": 2}', '{"n": 3}'])
    monkeypatch.setattr(llm, "_providers", lambda: iter([(p, lambda s, u, n: prompts.append(u) or next(drafts)) for p in "ab"]))
    assert llm.generate_json("s", "TASK", validate=lambda d: [] if d["n"] == 3 else [f"bad {d['n']}"])[0] == {"n": 3}
    assert prompts[0] == "TASK" and '{"n": 1}' in prompts[1] and "bad 1" in prompts[1]
    assert prompts[2].startswith("TASK") and '{"n": 2}' in prompts[2] and "bad 1" not in prompts[2]


STORY = {"id": "x", "kind": "true", "title_seed": "t", "facts": ["f"], "footage": ["dog"]}


def test_a_true_chapter_is_written_once(monkeypatch):
    calls = []
    draft = {"heading": "Two Clever Dogs", "lines": [{"text": "a", "footage": "dog"}]}
    monkeypatch.setattr(longform, "generate_json", lambda *a, **k: calls.append(1) or (draft, "t"))
    monkeypatch.setattr(story, "critique", lambda *a: {"arc": 4, "accuracy": 10})
    assert longform.write_chapter(STORY)["story"] == "x" and len(calls) == 1


def test_an_unfinished_plan_keeps_its_chapters(monkeypatch, tmp_path):
    monkeypatch.setattr(longform, "CHAPTERS_KEPT", tmp_path / "kept.json")
    names = ["cat", "dog", "bear"]
    stories = [{**STORY, "id": n, "footage": [n]} for n in names]
    monkeypatch.setattr(longform, "new_stories", lambda: stories)
    monkeypatch.setattr(longform, "clip_pool", lambda q, taken: [{"id": f"{q[0]}{i}"} for i in range(9)])
    written = []
    monkeypatch.setattr(longform, "write_chapter", lambda s: written.append(s["id"]) or (
        None if s["id"] == "bear" else {"story": s["id"], "heading": "h", "lines": [{"text": "t", "footage": s["id"]}]}))
    for _ in range(2):                                        # 3 stories are too few for a plan: both runs stop
        with pytest.raises(llm.LLMError):
            longform.write_script()
    assert written == ["cat", "dog", "bear", "bear"]
    assert longform._kept_chapter({**stories[0], "facts": ["changed"]}) is None
    longform._forget_chapters(["cat"])
    assert longform._kept_chapter(stories[0]) is None and longform._kept_chapter(stories[1])


def test_a_test_render_uses_no_ai_for_its_title(monkeypatch):
    monkeypatch.setitem(seo.SEO, "llm", True)
    monkeypatch.setattr(seo, "research", lambda s: {"primary": "sea otter", "keywords": ["sea otter"]})
    asked = []
    monkeypatch.setattr(llm, "generate_json", lambda *a, **k: asked.append(1) or ({}, "t"))
    base = {"title": "This Sea Otter Carries a Hammer", "type": "short", "kind": "seen", "lines": [{"text": "t"}]}
    seo.prepare(dict(base), ai=False)
    assert not asked
    seo.prepare(json.loads(json.dumps(base)))
    assert asked
