"""Our own scene maker: a free, open picture model that runs on the computer making the video. No service, no daily limit.

    scenes: auto      only lines no real clip fits get an AI picture (header of a Studio script)
    scenes: all       every line gets one
    [scene: ...]      after a line: exactly this picture, whatever `scenes` says
    motion: on        two pictures, the animal's first, become moving clips (src/motion.py), the others get a slow camera move
    character: ...    how the animal looks, repeated in every picture so it stays the same animal

FLUX.2 klein 4B (Apache 2.0, commercial use allowed) draws the picture through stable-diffusion.cpp on plain CPU cores;
ffmpeg adds the camera move. scripts/get_scene_model.sh installs both into SCENE_HOME. Without them nothing breaks:
the lines are shown with real clips, as before. A video with even one AI picture is uploaded with YouTube's
altered-content label and says so on screen and in the description.

Careful with GitHub: its runners are meant for software work, so drawing is limited on purpose. At most `maxPictures` a
Studio video and `perStory` a daily story. Both stop drawing after `weeklyMinutes` in 7 days (studio.yml counts its own
runs, the daily Shorts count in data/scenes.json). A picture that was drawn once is kept and not drawn again.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import time
import zlib
from pathlib import Path

from src import motion
from src.common import CONFIG, DATA, ROOT, WORK, load_json, save_json
from src.illustrate import STYLE

SET = CONFIG.get("scenes", {})
WIDTH, HEIGHT, STEPS = int(SET.get("width", 576)), int(SET.get("height", 1024)), int(SET.get("steps", 4))
MAX_NEW = int(SET.get("maxPictures", 5))        # per video, 3 to 8 minutes each on a GitHub runner
MAX_MOVING = int(SET.get("maxMoving", 2))        # Studio scripts with "motion: on": 10 to 30 minutes each, the others zoom
FIT = 7                                         # a real clip scoring this or more (match.assign) is always preferred
PICTURE_TIMEOUT = 1500
LEDGER = DATA / "scenes.json"                    # minutes spent drawing, for the weekly limit


def home() -> Path:
    return Path(os.getenv("SCENE_HOME", str(Path.home() / ".cache" / "wild-pact-scenes")))


def _files() -> dict[str, Path]:
    h = home()
    exe = h / "engine" / ("sd-cli.exe" if os.name == "nt" else "sd-cli")
    return {"exe": exe, "model": h / "model.gguf", "llm": h / "text.gguf", "vae": h / "vae.safetensors"}


def ready(moving: bool = False) -> bool:
    return all(f.exists() for f in _files().values()) and (not moving or motion.ready(home()))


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


PLAIN = ("Photorealistic documentary photograph, natural light, true-to-life colours, sharp focus, no animals, "
         "no text, no signs, no watermark")


def prompt(script: dict, scene: str) -> str:
    """The animal's looks are only added when it is in the picture: otherwise the model paints it in anyway."""
    who = script.get("character")
    noun = re.sub(r"e?s$", "", ((script.get("footage_seed") or [""])[0].split() or [""])[-1].lower())
    if noun and noun not in scene.lower():
        return f"{scene.rstrip('. ')}. {PLAIN}"
    return f"{scene.rstrip('. ')}. {f'The animal: {who}. ' if who else ''}{STYLE}"


def draw(text: str, out: Path, seed: int) -> Path | None:
    """One picture. The seed comes from the video and the words: a retry gets its picture back, no other video ever does."""
    f = _files()
    began = time.time()
    kept = home() / "pictures" / f"{hashlib.sha1(f'{text}|{seed}|{WIDTH}x{HEIGHT}|{STEPS}'.encode()).hexdigest()[:20]}.png"
    if kept.exists():
        shutil.copy(kept, out)
        print(f"[scenes] {out.name} was drawn before: {text[:90]}")
        return out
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
    chosen = [x for x in lines if wanted(x, mode)]
    # the limit goes to pictures the script asks for, then to the lines with the worst real clip
    chosen.sort(key=lambda x: (0, 0) if x.get("scene") else (1, (x.get("moment") or {}).get("score") or 0))
    asked = {x["scene"] for x in chosen if x.get("scene")}
    chosen = chosen[:sum(1 for x in chosen if x.get("scene")) + max(0, MAX_NEW - len(asked))]
    if not chosen:
        return 0
    moving = daily or str(script.get("motion", "")).lower() in ("on", "yes", "true")
    if not ready(moving):
        print("[scenes] the models are not installed here: real clips are used")
        return 0
    describe(script, chosen)
    texts = list(dict.fromkeys(prompt(script, x["scene"]) for x in chosen))[:MAX_NEW]
    # Studio: the animal moves first, people in the background can stay a picture. Daily: only moving scenes are shown.
    films = set(texts if daily else sorted(texts, key=lambda t: t.endswith(PLAIN))[:MAX_MOVING]) if moving else set()
    made: dict[str, Path | None] = {}
    began = time.time()
    work.mkdir(parents=True, exist_ok=True)
    for x in chosen:
        text = prompt(script, x["scene"])
        if text not in made:
            if len(made) >= MAX_NEW:
                continue
            made[text] = picture = draw(text, work / f"scene{len(made):02d}.png",
                                                zlib.crc32(f"{script['slug']}|{text}".encode()) % 10 ** 6)
            if picture and text in films:
                clip = motion.film(picture, x["scene"], picture.with_suffix(".mp4"), zlib.crc32(text.encode()) % 10 ** 6,
                                   home(), _files()["exe"])
                if daily and (not clip or not motion.looks_real(clip, script["footage_seed"][0], x["scene"])):
                    made[text] = None
                elif clip:
                    made[text] = clip
        if made[text]:
            x["picture"] = str(made[text])
            x.pop("moment", None)
    _note(script["slug"], time.time() - began, len(made))
    done = sum(1 for x in lines if x.get("picture"))
    if done:
        script["synthetic"] = True                      # YouTube's altered-content label (src/upload.py)
        script["ai_scenes"] = "all" if done == len(lines) else "some"
    print(f"[scenes] AI pictures for {done} of {len(lines)} lines")
    return done


_drew: list[str] = []


def per_story() -> int:
    """How many scenes a daily story may draw today: 0 when switched off or when this week's minutes are used."""
    most = 0 if _drew else int(SET.get("perStory", 0))       # one try a run: a second story must not wait another hour
    return most if most and can_install() and drawn_minutes() < float(SET.get("weeklyMinutes", 180)) else 0


def can_install() -> bool:
    return ready() or os.getenv("GITHUB_ACTIONS") == "true"


def drawn_minutes(days: int = 7) -> float:
    return sum(r["minutes"] for r in load_json(LEDGER, []) if time.time() - r["t"] < days * 86400)


def _note(slug: str, seconds: float, count: int) -> None:
    rows = load_json(LEDGER, []) + [{"t": int(time.time()), "slug": slug, "minutes": round(seconds / 60, 1), "scenes": count}]
    save_json(LEDGER, rows[-200:])


def install() -> bool:
    """The model is fetched only on the day a story needs it (about a minute on GitHub)."""
    if not ready(True) and can_install():
        r = subprocess.run(["bash", str(ROOT / "scripts" / "get_scene_model.sh"), "motion"], capture_output=True, text=True,
                           env={**os.environ, "SCENE_HOME": str(home())})
        if r.returncode:
            print(f"[scenes] the picture model could not be installed: {(r.stderr or r.stdout)[-200:]}")
    return ready(True)


def fill(script: dict) -> None:
    """Daily story: draw the scenes it asks for. A line whose scene failed is left out, with the lines that need it."""
    if not any(x.get("scene") for x in script.get("lines") or []):
        return
    try:
        if install():
            _drew.append(script["slug"])
            paint(script, WORK / script["slug"], daily=True)
    except Exception as exc:  # noqa: BLE001  (our own scenes must never cost us the daily video)
        print(f"[scenes] skipped: {str(exc)[:200]}")
    kept, lost = [], False
    for x in script["lines"]:
        lost = bool(x.get("scene") and not x.get("picture")) or (lost and bool(x.get("goes_on")))
        if lost:
            print(f"[scenes] left out: {x['text']}")
        else:
            kept.append(x)
    script["lines"] = kept
