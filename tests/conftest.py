import pytest


@pytest.fixture(autouse=True)
def _seo_offline(monkeypatch):
    """Tests never call YouTube autocomplete or a live LLM through the SEO pass (tests patch what they need)."""
    from src import seo
    monkeypatch.setattr(seo, "suggest", lambda q, hl="en", gl="US": [])
    monkeypatch.setitem(seo.SEO, "llm", False)
