"""Our own moving scenes: exact length, the picture's light, and nothing unchecked in a daily Short."""
from pathlib import Path

from src import match, motion, scenes
from src.common import duration, ffmpeg, run


def _clip(path: Path) -> Path:
    run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=s={motion.W}x{motion.H}:r={motion.RATE}:d=2.04",
         "-pix_fmt", "yuv420p", str(path)])
    return path


def test_the_clip_carries_the_line_to_its_last_frame(tmp_path):
    clip = _clip(tmp_path / "c.mp4")
    motion.play(clip, 3.0, 270, 480, tmp_path / "o.mp4", 90)
    assert abs(duration(tmp_path / "o.mp4") - 3.0) < 0.05


def test_the_picture_gives_its_light_back(tmp_path):
    import numpy as np
    from PIL import Image
    pic = tmp_path / "p.png"
    Image.fromarray(np.random.default_rng(1).integers(20, 90, (motion.H, motion.W, 3), dtype=np.uint8)).save(pic)
    clip = _clip(tmp_path / "c.mp4")
    motion.same_light(clip, pic, tmp_path / "o.mp4")

    def light(video):
        run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(video), "-frames:v", "1", str(tmp_path / "f.png")])
        return np.asarray(Image.open(tmp_path / "f.png").convert("L")).mean()
    wanted = np.asarray(Image.open(pic).convert("L")).mean()
    assert abs(light(tmp_path / "o.mp4") - wanted) < 0.5 * abs(light(clip) - wanted)


def test_a_scene_with_a_mistake_or_unchecked_is_not_shown(monkeypatch, tmp_path):
    monkeypatch.setattr(match, "sheet", lambda clip: (b"x", [(0, 1)]))
    for answer, good in ((None, False), ({"right_animal": True, "shows_it": True, "mistake": "five legs"}, False),
                         ({"right_animal": True, "shows_it": True, "mistake": ""}, True)):
        monkeypatch.setattr(match, "_ask", lambda *a, answer=answer: answer)
        assert motion.looks_real(tmp_path / "c.mp4", "goat", "a goat climbs") is good


def test_daily_story_shows_only_checked_moving_scenes(monkeypatch, tmp_path):
    monkeypatch.setattr(scenes, "_drew", [])
    monkeypatch.setattr(scenes, "WORK", tmp_path)
    monkeypatch.setattr(scenes, "install", lambda: True)
    monkeypatch.setattr(scenes, "ready", lambda *a: True)
    monkeypatch.setattr(scenes, "draw", lambda text, out, seed: out)
    monkeypatch.setattr(motion, "film", lambda picture, what, out, *a: out)
    for real, texts in ((True, ["one", "two"]), (False, ["one"])):
        monkeypatch.setattr(motion, "looks_real", lambda *a, real=real: real)
        s = {"slug": "s", "footage_seed": ["goat"], "lines": [{"text": "one", "moment": {"score": 9}}, {"text": "two", "scene": "A goat climbs"}]}
        scenes.fill(s)
        assert [x["text"] for x in s["lines"]] == texts and bool(s.get("synthetic")) is real
    assert scenes.per_story() == 0                     # one story a run
