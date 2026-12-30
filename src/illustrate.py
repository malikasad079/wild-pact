"""Story scenes: free photorealistic AI pictures of the SAME animal in every scene, animated with camera motion.

Images come from Pollinations (free; POLLINATIONS_API_KEY optional, anonymous endpoint otherwise). One fixed
character description, art style and seed per video keep the animal looking the same from scene to scene.
Every illustrated video is uploaded with containsSyntheticMedia = true and says "AI-illustrated" on screen
and in the description (YouTube's altered/synthetic content rule).
Picture sources, in order: Cloudflare Workers AI (CF_ACCOUNT_ID + CF_API_TOKEN, free daily allowance),
Pollinations with POLLINATIONS_API_KEY, then anonymous Pollinations. A missing scene reuses the previous one;
if most scenes fail, the whole video is made from real wildlife footage instead, so a day is never lost.
"""
from __future__ import annotations

import os
import random
import time
import urllib.parse
import urllib.error
import urllib.request
from pathlib import Path

from src.common import ROOT, ffmpeg, run

STYLE = ("photorealistic wildlife documentary still, shot on a full-frame cinema camera with a telephoto lens, "
         "National Geographic quality, natural light, shallow depth of field, realistic fur and feather detail, "
         "true-to-life colours, cinematic film grade, 8k, sharp focus on the animal's eyes, no text, no signs, no billboards, no writing, no watermark")
NEGATIVE = ("cartoon, illustration, painting, anime, 3d render, cgi, plastic, text, letters, words, watermark, logo, "
            "signature, blurry, deformed, extra legs, extra limbs, distorted face, gore, blood")
UA = {"User-Agent": "WildPactBot/1.0 (low-volume, 1 video/day)"}
_last = {"t": 0.0, "fails": 0}


def _url(prompt: str, w: int, h: int, seed: int) -> tuple[str, dict]:
    q = {"width": w, "height": h, "seed": seed, "model": os.getenv("IMAGE_MODEL", "flux"), "nologo": "true",
         "enhance": "false", "negative_prompt": NEGATIVE, "safe": "true"}
    key = os.getenv("POLLINATIONS_API_KEY")
    p = urllib.parse.quote(prompt[:900], safe="")
    if key:
        return f"https://gen.pollinations.ai/image/{p}?{urllib.parse.urlencode(q)}", {"Authorization": f"Bearer {key}"}
    return f"https://image.pollinations.ai/prompt/{p}?{urllib.parse.urlencode(q)}", {}


def _cloudflare(prompt: str, seed: int) -> bytes | None:
    """Cloudflare Workers AI, FLUX.1 schnell: free daily allowance (about 200 pictures a day), 1024x1024."""
    acc, tok = os.getenv("CF_ACCOUNT_ID"), os.getenv("CF_API_TOKEN")
    if not (acc and tok):
        return None
    import base64
    import json
    url = f"https://api.cloudflare.com/client/v4/accounts/{acc.strip()}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    bodies = [{"prompt": prompt[:2000], "steps": 8}, {"prompt": prompt[:1000], "steps": 4},
              {"prompt": prompt[:500]}]
    for attempt in range(3):
        body = json.dumps(bodies[min(attempt, len(bodies) - 1)]).encode()
        try:
            req = urllib.request.Request(url, data=body, method="POST", headers={
                **UA, "Authorization": f"Bearer {tok.strip()}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                res = json.loads(r.read().decode())
            img = (res.get("result") or {}).get("image")
            if img:
                return base64.b64decode(img)
            print(f"[illustrate] cloudflare: no image {str(res)[:160]}")
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:300].decode("utf-8", "replace")
            print(f"[illustrate] cloudflare failed (try {attempt + 1}): HTTP {exc.code} {detail}")
            if exc.code in (401, 403):
                break
            time.sleep(3)
        except Exception as exc:  # noqa: BLE001
            print(f"[illustrate] cloudflare failed (try {attempt + 1}): {str(exc)[:160]}")
            time.sleep(5 + 5 * attempt)
    return None


def picture(prompt: str, out: Path, w: int, h: int, seed: int, tries: int = 3) -> Path | None:
    data = _cloudflare(prompt, seed)
    if data and len(data) > 20000:
        out.write_bytes(data)
        return out
    if _last["fails"] >= 3:                             # service is refusing us today: stop wasting minutes
        return None
    for attempt in range(tries):
        wait = 6.0 - (time.time() - _last["t"])         # free tier: one picture at a time, a few seconds apart
        if wait > 0:
            time.sleep(wait)
        url, headers = _url(prompt, w, h, seed + attempt * 101)
        _last["t"] = time.time()
        try:
            req = urllib.request.Request(url, headers={**UA, **headers})
            with urllib.request.urlopen(req, timeout=150) as r:
                data = r.read()
                kind = r.headers.get("Content-Type", "")
            if len(data) > 20000 and ("image" in kind or data[:3] == b"\xff\xd8\xff" or data[:4] == b"\x89PNG"):
                out.write_bytes(data)
                _last["fails"] = 0
                return out
            print(f"[illustrate] not an image ({kind}, {len(data)} bytes)")
        except Exception as exc:  # noqa: BLE001
            print(f"[illustrate] picture failed (try {attempt + 1}): {str(exc)[:160]}")
            if "402" in str(exc) or "401" in str(exc):
                break
            time.sleep(10 + 10 * attempt)
    _last["fails"] += 1
    return None


SHOTS = {"wide": "Wide establishing wildlife photograph, the animal small in a vast real landscape",
         "action": "Fast-action wildlife photograph with motion and dust or splashes, the animal mid-movement",
         "aerial": "Aerial drone photograph from high above",
         "medium": "Medium telephoto wildlife photograph showing the whole animal",
         "close-up": "Intimate telephoto close-up photograph of the face"}


def scene_prompt(character: str, scene: str, shot: str) -> str:
    lead = SHOTS.get(shot.lower(), shot)
    return (f"{lead}: {character}. {scene}. Anatomically correct real {character.split(' with ')[0]}, exactly as it "
            f"looks in nature. {STYLE}")


MOVES = [
    # (zoom expression, x expression, y expression): slow, smooth, never the same twice in a row
    ("1.0+0.10*on/{n}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),                       # push in
    ("1.10-0.10*on/{n}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),                      # pull out
    ("1.12", "(iw-iw/zoom)*on/{n}", "ih/2-(ih/zoom/2)"),                                # pan right
    ("1.12", "(iw-iw/zoom)*(1-on/{n})", "ih/2-(ih/zoom/2)"),                            # pan left
    ("1.05+0.08*on/{n}", "iw/2-(iw/zoom/2)", "(ih-ih/zoom)*(1-on/{n})"),                # rise + push
]


def mark(text: str, h: int) -> str:
    """Filter that says what this picture is, small, at the top, for as long as it is shown ("AI scene", "Real photo")."""
    if not text:
        return ""
    font = str(ROOT / "assets" / "fonts" / "poppins.ttf").replace("\\", "/").replace(":", "\\:")
    return (f",drawtext=fontfile='{font}':text='{text}':fontsize={round(h * 0.024)}:fontcolor=white@0.92:"
            f"box=1:boxcolor=black@0.45:boxborderw={round(h * 0.008)}:x=(w-tw)/2:y=h*0.045")


def animate(img: Path, dur: float, w: int, h: int, out: Path, move: int, frames: int = 0, label: str = "") -> None:
    """Ken Burns camera move on a still: upscale 2x first so the motion is smooth, not jittery."""
    frames = frames or max(2, int(round(dur * 30)))
    z, x, y = (s.format(n=frames) for s in MOVES[move % len(MOVES)])
    vf = (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase:flags=lanczos,crop={w * 2}:{h * 2},"
          f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps=30,"
          f"eq=contrast=1.05:saturation=1.04:gamma=0.98,colorbalance=rs=0.02:bs=-0.02:rh=0.02:bh=-0.03,"
          f"noise=alls=5:allf=t,vignette=PI/5{mark(label, h)},fade=t=in:st=0:d=0.25,setsar=1,format=yuv420p")
    run([ffmpeg(), "-y", "-loglevel", "error", "-loop", "1", "-i", str(img), "-frames:v", str(frames),
         "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(out)])


def build_scenes(lines, script: dict, w: int, h: int, workdir: Path, gap: float, shot_len: float = 3.2):
    """Returns (shots, ambience, credits, made) like render.build_shots. `made` = pictures that worked."""
    character = script.get("character") or script.get("footage_seed", ["wild animal"])[0]
    seed = random.randint(1, 10 ** 6)
    shots, ambi, credits, made, n, move = [], [], [], 0, 0, random.randint(0, 4)
    workdir.mkdir(parents=True, exist_ok=True)
    plans = []                                              # 1) make every picture first
    for idx, line in enumerate(lines):
        x = script["lines"][idx]
        span = line.dur + (gap if idx < len(lines) - 1 else 0.0)
        pieces = max(1, round(span / shot_len))
        first = str(x.get("shot") or random.choice(["wide", "medium", "action"]))
        framing = [first, "close-up" if first != "close-up" else "wide"] if pieces > 1 else [first]
        done: list[Path] = []
        for p in range(pieces):
            img = picture(scene_prompt(character, x.get("scene") or x["text"], framing[p % len(framing)]),
                          workdir / f"scene{idx:02d}_{p}.jpg", 768, 1344 if h > w else 432, seed + idx * 7 + p)
            if img:
                done.append(img)
        plans.append((line, span, done))
    made = sum(len(d) for _, _, d in plans)
    if sum(1 for _, _, d in plans if d) < max(2, len(plans) * 0.6):
        print(f"[illustrate] only {made} pictures made: using real footage for this video instead")
        return [], [], [], 0
    last: list[Path] = next(d for _, _, d in plans if d)
    for line, span, done in plans:                          # 2) animate; a missing scene reuses the last one
        done = done or last[-1:]
        last = done
        piece = span / len(done)
        for img in done:
            out = workdir / f"ishot{n:03d}.mp4"
            animate(img, piece, w, h, out, move)
            move += random.choice([1, 2, 3])
            a = workdir / f"iamb{n:03d}.wav"
            run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                 "-t", f"{piece:.3f}", str(a)])
            shots.append(out)
            ambi.append(a)
            n += 1
    return shots, ambi, credits, made
