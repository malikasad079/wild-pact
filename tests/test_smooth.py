import subprocess

from src import framing, render, smooth
from src.common import duration, ffmpeg


def _clip(path, graph):
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-filter_complex", graph, "-c:v", "libx264", "-preset",
                    "ultrafast", str(path)], check=True)
    return path


def _frames(path):
    r = subprocess.run([ffmpeg(), "-loglevel", "error", "-i", str(path), "-f", "framemd5", "-"], capture_output=True, text=True)
    return [x.split(",")[-1].strip() for x in r.stdout.splitlines() if not x.startswith("#")]


def test_shot_avoids_black_and_hidden_cuts(tmp_path):
    src = _clip(tmp_path / "a.mp4", "testsrc2=s=640x360:r=25:d=3[a];color=black:s=640x360:r=25:d=1[b];"
                                    "mandelbrot=s=640x360:r=25,trim=duration=5,setpts=PTS-STARTPTS[c];[a][b][c]concat=n=3")
    found = smooth.breaks(src)
    assert any(2.8 < a < 3.2 and 3.8 < b < 4.2 for a, b in found)
    pts = [(t + 0.25, (0.3, 0.2, 0.6, 0.9), 0.9) for t in range(9)]
    track = {"dur": 9.0, "w": 640, "h": 360, "points": pts}
    for window in (None, (2.0, 5.0)):
        s = framing.plan(track, 2.5, 1080, 1920, None, window, None, found)["start"]
        assert smooth.clean(s, 2.5, found), (window, s)


def test_every_shot_has_exact_frames_and_a_short_clip_is_slowed_not_restarted(tmp_path, monkeypatch):
    monkeypatch.setattr(framing, "_session", lambda: None)
    src = _clip(tmp_path / "b.mp4", "testsrc2=s=640x360:r=30:d=2")
    out = tmp_path / "o.mp4"
    render._shot(src, 2.9, 270, 480, out, [], frames=88)
    got = _frames(out)
    assert len(got) == 88 and got[0] != got[60] and len(set(got)) > 50


def test_camera_glides_instead_of_jumping(tmp_path):
    src = _clip(tmp_path / "c.mp4", "nullsrc=s=480x270:r=30:d=3,geq=lum='128+100*sin(X*Y/40)',scale=1920:1080")
    p = {"start": 0, "cw": 528.0, "ch": 939.0, "path": [(700.0, 50.0), (718.0, 50.0)], "fit": False, "seen": True}
    out = tmp_path / "g.mp4"
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(src), "-filter_complex",
                    framing.filters(p, 2.5, 1080, 1920, "null"), "-frames:v", "75", "-c:v", "ffv1", str(out.with_suffix(".mkv"))],
                   check=True)
    assert len(set(_frames(out.with_suffix(".mkv")))) >= 40          # 9 positions before: a visible step every 8 frames
    assert abs(duration(out.with_suffix(".mkv")) - 2.5) < 0.05
