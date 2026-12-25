import subprocess

from src import render
from src.common import duration, ffmpeg
from src.voice import Line


def _make(path, *args):
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", *args, str(path)], check=True)
    return path


def test_finished_short_has_all_its_sound(tmp_path):
    lines, shots, amb = [], [], []
    for i in range(3):
        wav = _make(tmp_path / f"l{i}.wav", "-f", "lavfi", "-i", "sine=f=200:r=48000:d=2")
        lines.append(Line("Hello there.", wav, 2.0, [(0.06, 0.5, "Hello"), (0.5, 1.0, "there.")]))
        shots.append(_make(tmp_path / f"s{i}.mp4", "-f", "lavfi", "-i", "testsrc2=s=270x480:r=30:d=2.06", "-pix_fmt", "yuv420p"))
        amb.append(tmp_path / f"a{i}.wav")
        render._silence(2.06, amb[-1])
    out = render.assemble(lines, shots, amb, 270, 480, tmp_path / "o.mp4", tmp_path, short=True, gap=0.06, mood="emotional")
    total = duration(tmp_path / "voice.wav")
    assert abs(duration(out) - total) < 0.3
    assert render.sound_problems(out, total) == []


def test_missing_sound_stops_the_upload(tmp_path):
    picture = ["-f", "lavfi", "-i", "testsrc2=s=160x90:r=10:d=6", "-f", "lavfi", "-i", "sine=f=200:r=48000:d=6"]
    good = _make(tmp_path / "good.mp4", *picture)
    # two seconds lost, not silent: 4 s of sound, the second half stamped 2 s later (aselect drops nothing in ffmpeg 8.0)
    hole = _make(tmp_path / "hole.mp4", *picture, "-af", "atrim=end=4,asetpts='PTS+gte(T,2)*2/TB'")
    assert abs(len(render._read(hole)) / render.RATE - 4.0) < 0.1                                  # the test file is right
    mute = _make(tmp_path / "mute.mp4", *picture, "-af", "volume=0:enable='between(t,2,4)'")
    none = _make(tmp_path / "none.mp4", *picture[:4])
    assert render.sound_problems(good, 6.0) == []
    assert "missing" in render.sound_problems(hole, 6.0)[0]
    assert "silent" in render.sound_problems(mute, 6.0)[0]
    assert render.sound_problems(none, 6.0)
