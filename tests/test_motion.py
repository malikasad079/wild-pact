"""Our own moving scenes: exact length and the picture's light."""
from pathlib import Path

from src import motion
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
