"""The coloured frame around the picture stays until the last second, whatever clips the Short is made of."""
import subprocess

from src import framing, look as looks, render
from src.common import ffmpeg
from src.voice import Line

LOOK = {"layout": "arch", "palette": "reef", "font": "montserrat", "captions": "reveal", "opening": "label", "change": "flash",
        "grade": "cool", "pattern": "paws", "sound": "drop", "lead": "strings", "pace": 1.15, "title": "off", "group": "story"}


def _shorts(tmp_path, tags):
    lines, shots, amb = [], [], []
    for i, tag in enumerate(tags):
        wav = tmp_path / f"l{i}.wav"
        subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=200:r=48000:d=1", str(wav)], check=True)
        lines.append(Line("Hello there.", wav, 1.0, [(0.06, 0.5, "Hello"), (0.5, 0.9, "there.")]))
        shots.append(tmp_path / f"s{i}.mp4")
        subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=960x1270:r=30:d=1.06",
                        "-vf", f"format=yuv420p,setparams={tag}", "-preset", "ultrafast", str(shots[-1])], check=True)
        amb.append(tmp_path / f"a{i}.wav")
        render._silence(1.06, amb[-1])
    return lines, shots, amb


def test_frame_survives_a_clip_with_other_colour_tags(tmp_path):
    tags = ["range=tv:colorspace=bt709", "range=tv:colorspace=smpte170m:color_primaries=smpte170m", "range=tv:colorspace=bt709"]
    out = render.assemble(*_shorts(tmp_path, tags), 1080, 1920, tmp_path / "o.mp4", tmp_path, short=True, gap=0.06, look=LOOK)
    assert render.frame_problems(out, tmp_path / "frame.png") == []


def test_a_lost_frame_stops_the_upload(tmp_path):
    looks.frame(LOOK, tmp_path / "frame.png")
    black = tmp_path / "black.mp4"
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=1080x1920:r=30:d=2", str(black)], check=True)
    assert "lost" in render.frame_problems(black, tmp_path / "frame.png")[0]
    assert render.frame_problems(black, tmp_path / "none.png") == []


def test_every_shot_gets_the_same_colour_tags(tmp_path):
    from src.render import _shot
    seen = set()
    for i, tag in enumerate(("range=pc:colorspace=smpte170m", "range=tv:colorspace=bt709")):
        src, out = tmp_path / f"c{i}.mp4", tmp_path / f"o{i}.mp4"
        subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2",
                        "-vf", f"format=yuv420p,setparams={tag}", str(src)], check=True)
        _shot(src, 1.0, 270, 480, out, [], "scenery")
        info = subprocess.run([ffmpeg(), "-i", str(out)], capture_output=True, text=True).stderr
        seen.add(next(x.split("yuv", 1)[1].split(",")[0:3].__str__() for x in info.splitlines() if "Video:" in x))
    assert len(seen) == 1 and "bt709" in seen.pop()
