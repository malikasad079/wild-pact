import pytest


@pytest.fixture(autouse=True)
def _seo_offline(monkeypatch):
    """Tests never call YouTube autocomplete or a live LLM through the SEO pass (tests patch what they need)."""
    from src import seo
    monkeypatch.setattr(seo, "suggest", lambda q, hl="en", gl="US": [])
    monkeypatch.setitem(seo.SEO, "llm", False)


@pytest.fixture(autouse=True)
def _no_free_quota_used(monkeypatch):
    """Tests also run on GitHub, where the real keys are set: they must never watch clips or call a model."""
    for k in ("GROQ_API_KEY", "CF_ACCOUNT_ID", "CF_API_TOKEN", "GEMINI_API_KEY", "PIXABAY_API_KEY", "PEXELS_API_KEY"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture(autouse=True)
def _no_drawing(monkeypatch, tmp_path):
    """A picture model that is installed on this computer is never started by a test."""
    monkeypatch.setenv("SCENE_HOME", str(tmp_path / "no_model"))
