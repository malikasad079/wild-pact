"""Our own scenes really move: the picture drawn by src/scenes.py becomes two seconds of video on plain CPU cores.

FastWan 2.2 TI2V 5B (Apache 2.0, three steps) through the same engine as the pictures. Measured on GitHub's slowest
runner: 30 minutes for one clip, so a daily story gets one at most. The clip is played a little slower, like wildlife films do.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

from src.common import ffmpeg, run

W, H, FRAMES, RATE = 480, 832, 49, 24
SLOWEST = 2.2                   # slower than this looks like slow motion for no reason
LONGEST = 3.8                   # seconds one clip can carry a line
TIMEOUT = 3000


def files(home: Path) -> dict[str, Path]:
    return {"model": home / "motion.gguf", "text": home / "motion_text.gguf", "vae": home / "motion_vae.safetensors"}


def ready(home: Path) -> bool:
    return all(f.exists() for f in files(home).values())


def film(picture: Path, what: str, out: Path, seed: int, home: Path, exe: Path) -> Path | None:
    """The picture as the first frame of a short clip. None when it failed."""
    f, raw = files(home), out.with_suffix(".avi")
    kept = home / "pictures" / f"{hashlib.sha1(picture.read_bytes() + what.encode()).hexdigest()[:20]}.mp4"
    if kept.exists():                                        # a retry of the same video, never another one
        shutil.copy(kept, out)
        print(f"[motion] {out.name} was made before")
        return out
    cmd = [str(exe), "-M", "vid_gen", "--diffusion-model", str(f["model"]), "--t5xxl", str(f["text"]), "--tae", str(f["vae"]),
           "-i", str(picture), "-p", f"{what.rstrip('. ')}. Realistic wildlife documentary footage, slow natural movement, "
           "steady telephoto camera", "--sampling-method", "lcm", "--steps", "3", "--cfg-scale", "1",
           "--sigmas", "1,0.757,0.522,0", "-W", str(W), "-H", str(H), "--video-frames", str(FRAMES), "--fps", str(RATE),
           "--diffusion-fa", "-t", str(os.cpu_count() or 4), "-s", str(seed), "-o", str(raw)]
    began = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"[motion] failed: {str(exc)[-160:]}")
        return None
    if r.returncode or not raw.exists():
        print(f"[motion] failed: {(r.stderr or r.stdout)[-300:]}")
        return None
    same_light(raw, picture, out)
    raw.unlink(missing_ok=True)
    kept.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(out, kept)
    print(f"[motion] {out.name} in {time.time() - began:.0f} s: {what[:80]}")
    return out


def same_light(clip: Path, picture: Path, out: Path) -> None:
    """The model makes the clip harder and brighter than its picture: give it the picture's light back."""
    from PIL import Image
    raw = subprocess.run([ffmpeg(), "-loglevel", "error", "-i", str(clip), "-vf", f"scale={W}:{H}", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3)
    if len(frames) > 1:
        frames = frames[1:]                                  # the first one is the picture itself: a jump to the second
    with Image.open(picture) as im:
        wanted = np.asarray(im.convert("L").resize((W, H)))

    def share(grey: np.ndarray) -> np.ndarray:
        return np.cumsum(np.bincount(grey.ravel(), minlength=256)) / grey.size
    grey = (frames[::4] @ np.array([0.299, 0.587, 0.114])).astype(np.uint8)
    levels = np.arange(256)
    table = 0.2 * levels + 0.8 * np.minimum(255, np.searchsorted(share(wanted), share(grey) - 1e-9))      # one table for all colours: no tint
    fixed = np.clip(table, 0, 255).astype(np.uint8)[frames]
    p = subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                        "-r", str(RATE), "-i", "-", "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", str(out)],
                       input=fixed.tobytes(), capture_output=True)
    if p.returncode:
        raise RuntimeError(f"clip not saved: {p.stderr[-200:]!r}")


def play(clip: Path, span: float, w: int, h: int, out: Path, frames: int) -> None:
    """The clip over the whole line, at 30 pictures a second with new ones in between."""
    slow = min(SLOWEST, max(1.0, (span + 0.1) / ((FRAMES - 1) / RATE)))
    run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(clip), "-vf",
         f"setpts={slow:.4f}*PTS,minterpolate=fps=30:mi_mode=mci:mc_mode=aobmc:vsbmc=1,"
         f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},unsharp=5:5:0.5,"
         "noise=alls=4:allf=t,tpad=stop_mode=clone:stop_duration=2,setsar=1,format=yuv420p",
         "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(out)])


def looks_real(clip: Path, animal: str, what: str) -> bool:
    """Nobody watches the daily video before it goes out, so a free vision model has to say this scene is fine."""
    from src import match
    from src.llm import extract_json
    jpg, spans = match.sheet(clip)
    question = f"""These {len(spans)} numbered frames come from ONE computer-made video clip, in time order. It should show: {what}.
Look for mistakes: a wrong number of legs, heads, tails, eyes or ears, melting or merging bodies, a body part that appears or
vanishes, another species than {animal}. Be strict. Reply with JSON only:
{{"right_animal": true or false, "shows_it": true or false, "mistake": "what is wrong, or empty"}}"""

    def ask(model: str, url: str, key: str) -> dict:
        data = extract_json(match._chat(url, key, model, question, jpg))
        if not isinstance(data.get("right_animal"), bool) or not isinstance(data.get("shows_it"), bool):
            raise ValueError("no yes or no in the answer")
        return data
    data = match._ask(ask, "our own scene")
    if not data:
        print("[motion] nobody could check the scene: not used")
        return False
    good = data["right_animal"] and data["shows_it"] and not str(data.get("mistake") or "").strip()
    print(f"[motion] scene check: {'good' if good else data}")
    return good
