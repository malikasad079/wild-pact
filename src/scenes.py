"""Our own scene maker: a free, open picture model that runs on the computer making the video. No service, no daily limit.

    scenes: auto      only lines no real clip fits get an AI picture (header of a Studio script)
    scenes: all       every line gets one
    [scene: ...]      after a line: exactly this picture, whatever `scenes` says
    motion: on        two pictures, the animal's first, become moving clips (src/motion.py), the others get a slow camera move
    character: ...    how the animal looks, repeated in every picture so it stays the same animal

FLUX.2 klein 4B (Apache 2.0, commercial use allowed) draws the picture, in seconds and free, at Cloudflare: about 104 of the
10,000 free units a day that our keys have. Without keys, or when the day's units are used, the same model can draw on plain
CPU cores (scripts/get_scene_model.sh installs it into SCENE_HOME; 3 to 8 minutes a picture on GitHub). Without either
nothing breaks: the lines are shown with real clips, as before.

A video with even one AI picture is uploaded with YouTube's altered-content label and says so on screen and in the
description. Scenes stay few on purpose (`perStory`), and a real photograph (src/real.py) always comes before one: YouTube
does not pay channels for series of animals in exaggerated distress or for mass-produced AI clips. So a scene shows the
brave or kind moment of the story, never an animal suffering.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import uuid
import zlib
from pathlib import Path

from src import motion
from src.common import CONFIG, WORK
from src.illustrate import STYLE

SET = CONFIG.get("scenes", {})
WIDTH, HEIGHT, STEPS = int(SET.get("width", 576)), int(SET.get("height", 1024)), int(SET.get("steps", 4))
MAX_NEW = int(SET.get("maxPictures", 5))        # per video, 3 to 8 minutes each on a GitHub runner
MAX_MOVING = int(SET.get("maxMoving", 2))        # Studio scripts with "motion: on": 10 to 30 minutes each, the others zoom
WHOLE = 4                                       # a story told in scenes only needs this many good ones, or it waits
FIT = 7                                         # a real clip scoring this or more (match.assign) is always preferred
PICTURE_TIMEOUT = 1500
CLOUD = "https://api.cloudflare.com/client/v4/accounts/{}/ai/run/@cf/black-forest-labs/flux-2-klein-4b"
CLOUD_SIZE = (768, 1344)                        # costs the same as anything up to one megapixel
_off: list[str] = []                             # why Cloudflare draws no more in this run


def home() -> Path:
    return Path(os.getenv("SCENE_HOME", str(Path.home() / ".cache" / "wild-pact-scenes")))


def _files() -> dict[str, Path]:
    h = home()
    exe = h / "engine" / ("sd-cli.exe" if os.name == "nt" else "sd-cli")
    return {"exe": exe, "model": h / "model.gguf", "llm": h / "text.gguf", "vae": h / "vae.safetensors"}


def cloud() -> bool:
    return bool(os.getenv("CF_ACCOUNT_ID") and os.getenv("CF_API_TOKEN")) and not _off


def installed() -> bool:
    return all(f.exists() for f in _files().values())


def ready() -> bool:
    return cloud() or installed()


def wanted(line: dict, mode: str) -> bool:
    if line.get("scene"):
        return True
    if mode == "all":
        return True
    fit = (line.get("moment") or {}).get("score")
    return mode == "auto" and (fit is None or fit < FIT)


def _character(script: dict) -> str:
    return script.get("character") or (script.get("footage_seed") or ["wild animal"])[0]


def describe(script: dict, lines: list[dict]) -> None:
    """A picture description for every line without one. The free writer does it; without it the line itself is used."""
    todo = [x for x in lines if not x.get("scene")]
    if not todo:
        return
    from src.llm import LLMError, generate_json
    who = _character(script)
    text = "\n".join(f"{i}. {x['text']}" for i, x in enumerate(todo, 1))
    user = f"""Full narration, for context: {' '.join(x['text'] for x in script['lines'])}
The animal: {who}

Describe ONE realistic photograph for each of these lines, showing exactly what the line says:
{text}

Rules: 15-35 words each; what the animal does, where, and the framing (wide, medium or close-up). Concrete things only.
Never invent an event the narration does not tell. No text or signs. No injuries, blood or dead animals. People only when
the line needs them, seen from behind or far away, their faces never visible.
Show the brave, kind or clever moment, calm and dignified. Never an animal that suffers, bleeds or is terrified.
JSON: {{"scenes": [{{"line": 1, "scene": "..."}}]}}"""
    try:
        data, _ = generate_json("You brief a wildlife photographer. Reply with JSON only.", user, 1500,
                                validate=lambda d: [] if isinstance(d.get("scenes"), list) else ["include scenes"])
        for r in data["scenes"]:
            n = int(r["line"])
            if 1 <= n <= len(todo) and len(str(r["scene"]).split()) >= 5:
                todo[n - 1]["scene"] = " ".join(str(r["scene"]).split())[:400]
    except (LLMError, KeyError, TypeError, ValueError) as exc:
        print(f"[scenes] no picture descriptions from the writer: {str(exc)[:120]}")
    for x in todo:
        x.setdefault("scene", f"{who}. {x['text']}")


ONE = "One single photograph, one moment, not a collage:"
PLAIN = ("Photorealistic documentary photograph, natural light, true-to-life colours, sharp focus, no animals, "
         "no text, no signs, no watermark")


def prompt(script: dict, scene: str) -> str:
    """The animal's looks are only added when it is in the picture: otherwise the model paints it in anyway."""
    who = script.get("character")
    noun = re.sub(r"e?s$", "", ((script.get("footage_seed") or [""])[0].split() or [""])[-1].lower())
    if noun and noun not in scene.lower():
        return f"{ONE} {scene.rstrip('. ')}. {PLAIN}"
    return f"{ONE} {scene.rstrip('. ')}. {f'The animal: {who}. ' if who else ''}{STYLE}"


def _from_cloud(text: str, out: Path, seed: int) -> bool:
    from PIL import Image
    edge = uuid.uuid4().hex
    fields = {"prompt": text, "width": CLOUD_SIZE[0], "height": CLOUD_SIZE[1], "seed": seed}
    body = "".join(f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields.items()) + f"--{edge}--\r\n"
    req = urllib.request.Request(CLOUD.format(os.environ["CF_ACCOUNT_ID"].strip()), data=body.encode(), headers={
        "Authorization": f"Bearer {os.environ['CF_API_TOKEN'].strip()}", "Content-Type": f"multipart/form-data; boundary={edge}"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                raw = r.read()
            if raw[:1] == b"{":
                raw = base64.b64decode(json.loads(raw)["result"]["image"])
            with Image.open(io.BytesIO(raw)) as im:
                im.convert("RGB").save(out, "PNG")
            return True
        except urllib.error.HTTPError as exc:
            print(f"[scenes] cloudflare: HTTP {exc.code} {exc.read()[:200]!r}")
            if exc.code in (401, 403, 429):                 # no permission, or today's free units are used
                _off.append(str(exc.code))
                break
        except Exception as exc:  # noqa: BLE001
            print(f"[scenes] cloudflare: {str(exc)[:160]}")
    return False


def draw(text: str, out: Path, seed: int) -> Path | None:
    """One picture. The seed comes from the video and the words: a retry gets its picture back, no other video ever does."""
    f = _files()
    began = time.time()
    kept = home() / "pictures" / f"{hashlib.sha1(f'{text}|{seed}|{WIDTH}x{HEIGHT}|{STEPS}'.encode()).hexdigest()[:20]}.png"
    if kept.exists():
        shutil.copy(kept, out)
        print(f"[scenes] {out.name} was drawn before: {text[:90]}")
        return out
    if cloud() and _from_cloud(text, out, seed):
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(out, kept)
        print(f"[scenes] {out.name} in {time.time() - began:.0f} s: {text[:90]}")
        return out
    if not installed():
        return None
    cmd = [str(f["exe"]), "--diffusion-model", str(f["model"]), "--llm", str(f["llm"]), "--vae", str(f["vae"]),
           "-p", text, "--cfg-scale", "1.0", "--steps", str(STEPS), "-W", str(WIDTH), "-H", str(HEIGHT),
           "--seed", str(seed), "-t", str(os.cpu_count() or 4), "--diffusion-fa", "-o", str(out)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=PICTURE_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"[scenes] picture failed: {str(exc)[-160:]}")
        return None
    if r.returncode or not out.exists() or out.stat().st_size < 20000:
        print(f"[scenes] picture failed: {(r.stderr or r.stdout)[-300:]}")
        return None
    kept.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(out, kept)
    print(f"[scenes] {out.name} in {time.time() - began:.0f} s: {text[:90]}")
    return out


def paint(script: dict, work: Path, daily: bool = False) -> int:
    """Gives lines their own picture (line["picture"]). Returns how many lines got one; a failed one keeps real clips."""
    mode = str(script.get("scenes") or SET.get("mode", "off")).lower()
    lines = script.get("lines") or []
    # a story nobody filmed and no clip library knows (Smoky's breed has none): its script asks for a scene on every line
    whole = all(x.get("scene") or x.get("picture") for x in lines)
    most = min(MAX_NEW, int(SET.get("perStory", 0))) if daily and not (whole and SET.get("perStory")) else MAX_NEW
    chosen = [x for x in lines if not x.get("picture") and wanted(x, "off" if daily else mode)]
    # the limit goes to pictures the script asks for, then to the lines with the worst real clip
    chosen.sort(key=lambda x: (0, 0) if x.get("scene") else (1, (x.get("moment") or {}).get("score") or 0))
    asked = {x["scene"] for x in chosen if x.get("scene")}
    chosen = chosen[:sum(1 for x in chosen if x.get("scene")) + max(0, most - len(asked))]
    if not chosen:
        return 0
    if not ready():
        print("[scenes] nobody can draw here: real clips are used")
        return 0
    moving = str(script.get("motion", "")).lower() in ("on", "yes", "true") and installed() and motion.ready(home())
    describe(script, chosen)
    texts = list(dict.fromkeys(prompt(script, x["scene"]) for x in chosen))[:most]
    # the animal moves first, people in the background can stay a picture
    films = set(sorted(texts, key=lambda t: t.endswith(PLAIN))[:MAX_MOVING]) if moving else set()
    made: dict[str, Path | None] = {}
    work.mkdir(parents=True, exist_ok=True)
    for x in chosen:
        text = prompt(script, x["scene"])
        if text not in made:
            if len(made) >= most:
                continue
            out, seed = work / f"scene{len(made):02d}.png", zlib.crc32(f"{script['slug']}|{text}".encode()) % 10 ** 6
            made[text] = picture = draw(text, out, seed)
            if picture and text in films:
                made[text] = motion.film(picture, x["scene"], picture.with_suffix(".mp4"), zlib.crc32(text.encode()) % 10 ** 6,
                                         home(), _files()["exe"]) or picture
            elif picture and daily and not looks_right(picture, script["footage_seed"][0], x["scene"]):
                made[text] = picture = draw(text, out, seed + 1)             # a mistake in it: one more try
                if picture and not looks_right(picture, script["footage_seed"][0], x["scene"]):
                    made[text] = None
        if made[text]:
            x["picture"], x["label"] = str(made[text]), "AI-generated scene"
            x.pop("moment", None)
    if daily and whole and sum(1 for p in made.values() if p) >= WHOLE:          # no clip can step in: the picture before stays
        shown = [x["picture"] for x in lines if x.get("picture")]
        for i, x in enumerate(lines):
            if not x.get("picture"):
                x["picture"], x["label"] = lines[i - 1]["picture"] if i else shown[0], "AI-generated scene"
    done = sum(1 for x in lines if x.get("picture") and not x.get("real"))
    if done:
        script["synthetic"] = True                      # YouTube's altered-content label (src/upload.py)
        script["ai_scenes"] = "all" if done == len(lines) else "some"
    print(f"[scenes] AI pictures for {done} of {len(lines)} lines")
    return done


def per_story() -> int:
    """How many scenes of our own a story written from clips may have: 0 when switched off or when nobody can draw them quickly."""
    return min(2, int(SET.get("perStory", 0))) if cloud() else 0


def looks_right(picture: Path, animal: str, what: str) -> bool:
    """Nobody sees the daily video before it goes out, so the free AI viewer has to say that this picture is fine."""
    from PIL import Image

    from src import match
    from src.llm import extract_json
    small = io.BytesIO()
    with Image.open(picture) as im:
        im = im.convert("RGB")
        im.thumbnail((640, 1120))
        im.save(small, "JPEG", quality=88)
    question = f"""This is ONE computer-made picture. It should show: {what}
The animal of the story is: {animal}.
Look for mistakes: a wrong number of legs, heads, tails, eyes or ears, melting bodies, the wrong species, letters or signs,
an animal that is hurt or bleeding, a clearly visible human face. Be strict. Reply with JSON only:
{{"shows_it": true or false, "mistake": "what is wrong, or empty"}}"""

    def ask(model: str, url: str, key: str) -> dict:
        data = extract_json(match._chat(url, key, model, question, small.getvalue()))
        if not isinstance(data.get("shows_it"), bool):
            raise ValueError("no yes or no in the answer")
        return data
    data = match._ask(ask, "our own scene")
    good = bool(data) and data["shows_it"] and str(data.get("mistake") or "").strip().lower() in ("", "none", "empty", "no")
    print(f"[scenes] {picture.name} checked: {'good' if good else data or 'nobody could look, so it is not used'}")
    return good


def fill(script: dict) -> None:
    """Daily story: draws the scenes it asks for. When one fails, a line written by hand gets a clip after all; a line of a
    story made from clips has none, so it is left out, with the lines that need it."""
    lines = script.get("lines") or []
    if not any(x.get("scene") for x in lines):
        return
    try:
        paint(script, WORK / script["slug"], daily=True)
    except Exception as exc:  # noqa: BLE001  (our own scenes must never cost us the daily video)
        print(f"[scenes] skipped: {str(exc)[:200]}")
    if script.get("hand_written"):
        return
    kept, lost = [], False
    for x in lines:
        lost = bool(x.get("scene") and not x.get("picture")) or (lost and bool(x.get("goes_on")))
        if lost:
            print(f"[scenes] left out: {x['text']}")
        else:
            kept.append(x)
    script["lines"] = kept
