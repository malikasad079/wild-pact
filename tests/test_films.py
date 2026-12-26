"""Public-domain films: hand-picked cuts for animals that stock libraries barely have (Togo's sled dogs)."""
import subprocess

from src import footage
from src.common import duration, ffmpeg
from src.longform import right_animal


def test_a_husky_story_finds_the_film(monkeypatch, tmp_path):
    monkeypatch.setattr(footage, "SEEN", tmp_path / "seen.json")
    monkeypatch.setattr(footage, "search_commons", lambda *a: [])
    for q in ("husky", "husky running", "sled dogs", "husky ice snowstorm"):
        found = [c for c in footage.find_clips(q, True, need=40) if right_animal(c, q)]
        assert len(found) >= 20 and all("Public domain" == c["license"] for c in found), q
    assert len({c["id"] for c in found}) == len(found)
    assert "wet, broken river ice" in " ".join(c["text"] for c in found)
    assert not footage.search_films("elephant") and not footage.search_films("funny dog")
    footage.mark_used([found[0]["id"]])                                     # never in a second video
    assert found[0]["id"] not in {c["id"] for c in footage.find_clips("husky", True, need=40)}


def test_only_the_wanted_seconds_without_sound(monkeypatch, tmp_path):
    film = tmp_path / "film.mp4"
    subprocess.run([ffmpeg(), "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=8", "-f", "lavfi", "-i", "sine=d=8", str(film)], check=True)
    monkeypatch.setattr(footage, "CLIPS", tmp_path)
    monkeypatch.setattr(footage, "USER_AGENT", [])
    path = footage.download({"id": "film-2", "url": f"{film}#t=2.0,4.5"})
    assert 2.3 < duration(path) < 2.7
    assert b"Audio" not in subprocess.run([ffmpeg(), "-i", str(path)], capture_output=True).stderr
