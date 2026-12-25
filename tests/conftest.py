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
    for k in ("GROQ_API_KEY", "CF_ACCOUNT_ID", "CF_API_TOKEN", "PIXABAY_API_KEY", "PEXELS_API_KEY"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture(autouse=True)
def _no_drawing(monkeypatch, tmp_path):
    """Tests run on GitHub too: they never install or start the picture model, nor write its list of minutes."""
    from src import scenes
    monkeypatch.setattr(scenes, "LEDGER", tmp_path / "scenes.json")
    monkeypatch.setattr(scenes, "can_install", lambda: False)
