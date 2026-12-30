"""Google Gemini is only the backup: asked after the main free models, and its two kinds of 429 are told apart."""
import io
import json
import urllib.error

import pytest

from src import llm, match


@pytest.fixture
def keys(monkeypatch):
    for k in ("GROQ_API_KEY", "CF_ACCOUNT_ID", "CF_API_TOKEN", "GEMINI_API_KEY"):
        monkeypatch.setenv(k, "k")


def test_gemini_comes_after_the_main_models(keys):
    names = [n for n, _ in llm._providers()]
    assert names[:3] == ["groq:openai/gpt-oss-120b", "cloudflare:gpt-oss-120b", f"gemini:{llm.GEMINI}"]
    assert [m for m, _, _ in match._eyes()][-1] == match.GEMINI


def test_without_its_key_nothing_changes(keys, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    assert not any("gemini" in n for n, _ in llm._providers()) and match.GEMINI not in [m for m, _, _ in match._eyes()]


def test_a_used_up_day_moves_on_without_waiting(monkeypatch):
    long = json.dumps([{"error": {"message": "x" * 900, "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}}])

    def refuse(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 429, "", {}, io.BytesIO(long.encode()))
    monkeypatch.setattr(llm.urllib.request, "urlopen", refuse)
    with pytest.raises(llm.LLMError) as e:
        llm._post(llm.GEMINI_URL, "k", llm.GEMINI, "s", "u", 10)
    assert llm.DAILY.search(str(e.value))


def test_the_viewer_tells_busy_from_used_up(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(match, "_off", {})
    waits, replies = [], [(503, b"overloaded"), (429, b"GenerateRequestsPerMinutePerProject"), None,
                          (429, b"GenerateRequestsPerMinute GenerateRequestsPerDayPerProject")]
    monkeypatch.setattr(match.time, "sleep", waits.append)

    def question(model, url, key):
        r = replies.pop(0)
        if r:
            raise urllib.error.HTTPError(url, r[0], "", {}, io.BytesIO(r[1]))
        return "seen"
    assert match._ask(question, "a clip") == "seen" and waits == [5, 20]
    assert match._ask(question, "a clip") is None and match.GEMINI in match._off
