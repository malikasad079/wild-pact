"""Wild Pact Studio: turn ANY script into a finished, upload-ready video. 100% free.

    python -m src.studio my_script.txt                # Short (1080x1920), keeps the mp4 in output/
    python -m src.studio my_script.txt --long         # long video (1920x1080) with chapter cards + thumbnail
    python -m src.studio my_script.txt --upload       # also uploads it (private, released at --publish-at or now)
    python -m src.studio --text "Line one. Line two." # a script typed on the command line / in GitHub Actions

What it does, the way paid tools (InVideo, Pictory, CapCut, Submagic) do it, with free parts only:
  voice     Microsoft Edge neural voices (one deep narrator), word timings for captions
  visuals   real licensed wildlife clips (Pexels / Pixabay / Wikimedia), matched to every line, never reused
  motion    a slow camera drift on every shot, colour grade, new scene on every line
  captions  big word-by-word captions: spoken word pops yellow, numbers + power words green, hook title card
  sound     an ORIGINAL score composed for each video (emotional / playful / tense / epic) that ducks under the
            voice, whooshes on scene changes, a cinematic hit on the hook, nature sound, -14 LUFS master
  checks    banned-word guard, no dead air, no frozen / black picture before anything is uploaded

Script format (plain text; everything except the lines is optional):

    title: The Dog Who Waited Nine Years
    hook: HE NEVER STOPPED WAITING
    animal: akita dog
    mood: emotional            (emotional | playful | tense | epic; picked automatically if left out)
    voice: en-US-ChristopherNeural
    kind: true                 (true = a real documented story -> "Illustrative footage" label; funny; journey)
    tags: hachiko, loyal dog, true story
    question: Would your dog wait for you?

    Every evening, one dog sat outside Shibuya station.      [akita dog]
    He was waiting for a man who would never come home.     [train station]
    ## Chapter heading (long videos only)
    ...

A [footage phrase] at the end of a line picks the clips for it. Without one, the animal named in the line (or
the `animal:` header, or the previous line's) is used. Long paragraphs are split into one sentence per scene.
"[photo wojtek-1]" shows a free photograph of the real animal, from content/real_photos.json (src/real.py).
AI pictures made by a free model: `scenes: auto` (only where no real clip fits), `scenes: all`, or
[scene: what the picture shows] after a line, plus a `character:` header with the animal's looks (src/scenes.py).
Both can stand after a footage phrase, which is used when they fail: "She guards it. [lioness lying] [scene: ...]"
"[film 897]" is one exact cut of a public-domain film, picked by hand in content/free_films.json. When a script has one,
its other lines are searched by name, so give every line its own cut.
A .json file in the pipeline's own format is accepted too.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.common import CONFIG, ROOT, WORK, save_json, slugify
from src import real
from src.footage import film_moment
from src.script import made_before

HEADERS = {"title", "hook", "animal", "mood", "voice", "kind", "tags", "hashtags", "question", "description", "story",
           "type", "thumbnail", "footage", "teaser", "scenes", "character", "motion", "source"}
FOOTAGE_TAG = re.compile(r"\s*[\[{]\s*(?:footage\s*:\s*)?([^\]}]+?)\s*[\]}]\s*$", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])")
ANIMALS = sorted({
    "aardvark", "albatross", "alligator", "alpaca", "anteater", "antelope", "ape", "armadillo", "baboon", "badger",
    "bat", "bear", "beaver", "bee", "beetle", "bison", "boar", "buffalo", "bull", "bunny", "butterfly", "camel",
    "capybara", "caribou", "cat", "kitten", "cheetah", "chicken", "chimpanzee", "cougar", "cow", "coyote", "crab",
    "crane", "crocodile", "crow", "deer", "dog", "puppy", "dolphin", "donkey", "duck", "eagle", "eel", "elephant",
    "elk", "falcon", "ferret", "flamingo", "fox", "frog", "gazelle", "gecko", "giraffe", "goat", "goose", "gorilla",
    "hamster", "hare", "hawk", "hedgehog", "heron", "hippo", "hippopotamus", "horse", "hummingbird", "hyena",
    "iguana", "impala", "jaguar", "jellyfish", "kangaroo", "koala", "lemur", "leopard", "lion", "lioness", "lizard",
    "llama", "lynx", "macaque", "manatee", "meerkat", "monkey", "moose", "mouse", "octopus", "orangutan", "orca",
    "ostrich", "otter", "owl", "panda", "panther", "parrot", "peacock", "pelican", "penguin", "pig", "piglet",
    "pigeon", "polar bear", "porcupine", "puffin", "puma", "rabbit", "raccoon", "rat", "raven", "rhino", "salmon",
    "seal", "sea lion", "shark", "sheep", "sloth", "snake", "sparrow", "spider", "squirrel", "stork", "swan",
    "tiger", "tortoise", "turtle", "vulture", "walrus", "warthog", "whale", "wildebeest", "wolf", "wolves", "zebra",
    "goldfish", "fish", "bumblebee", "collie", "terrier", "poodle", "hen", "rooster", "calf", "cub", "foal", "lamb", "husky", "akita", "retriever", "labrador", "shepherd",
}, key=len, reverse=True)
ANIMAL_RE = re.compile(r"\b(" + "|".join(re.escape(a) for a in ANIMALS) + r")(?:e?s)?\b", re.I)


def _animal_in(text: str) -> str | None:
    m = ANIMAL_RE.search(text)
    if not m:
        return None
    a = m.group(1).lower()
    return {"wolves": "wolf", "puppy": "dog", "kitten": "cat", "piglet": "pig", "cub": "lion cub",
            "akita": "akita dog", "husky": "husky dog", "hippopotamus": "hippo"}.get(a, a)


def _scenes(paragraph: str, short: bool) -> list[str]:
    """One sentence per scene; very short sentences are joined to the next so no shot flashes by."""
    out: list[str] = []
    for s in SENTENCE.split(paragraph.strip()):
        s = s.strip()
        if not s:
            continue
        if out and len(out[-1].split()) < (4 if short else 6):
            out[-1] = f"{out[-1]} {s}"
        else:
            out.append(s)
    return out


def parse_script(text: str, long: bool = False) -> dict:
    """Plain-text script -> the same dict the daily pipeline renders (see module docstring for the format)."""
    text = text.replace("\r\n", "\n").strip()
    if text.startswith("{"):
        data = json.loads(text)
        data.setdefault("type", "long" if long or "chapters" in data else "short")
        return _finish(data)
    meta: dict[str, str] = {}
    body: list[str] = []
    in_head = True
    for raw in text.split("\n"):
        line = raw.strip()
        m = re.match(r"^([A-Za-z]+)\s*:\s*(.+)$", line)
        if in_head and m and m.group(1).lower() in HEADERS:
            meta[m.group(1).lower()] = m.group(2).strip()
            continue
        if in_head and not line:
            continue
        in_head = False
        body.append(line)
    if meta.get("type", "").lower() == "long":
        long = True
    short = not long
    seed_animal = (meta.get("animal") or _animal_in(" ".join(body)) or "wildlife").strip()
    chapters: list[dict] = [{"heading": "", "lines": []}]
    last_animal = seed_animal
    for line in body:
        if not line:
            continue
        if line.startswith("#"):
            chapters.append({"heading": line.lstrip("#").strip(), "lines": []})
            continue
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", line)        # bullets / numbering
        own = re.search(r"\s*\[(scene:|photo )\s*([^\]]+)\]\s*$", line, re.I)       # beside a [clip] tag, or instead of one
        scene = own[2].strip() if own and own[1].lower() == "scene:" else None   # an AI picture made for this line (src/scenes.py)
        photo = real.photo(own[2].strip())["id"] if own and not scene else None  # a photograph of the real animal (src/real.py)
        line = line[:own.start()] if own else line
        tag = FOOTAGE_TAG.search(line)
        query = tag.group(1).strip() if tag else None
        if tag:
            line = line[:tag.start()].strip()
        for k, sent in enumerate(_scenes(line, short)):
            named = _animal_in(sent)
            if named == "dog" and re.search(r"collie|terrier|akita|husky|shepherd|retriever|labrador|poodle", last_animal):
                named = None                                           # "the dog" is still the collie
            if named and named.split()[-1] != last_animal.split()[-1]:
                last_animal = named                                    # the story moved to another animal
            q = query if k == 0 and query else last_animal             # a [tag] is for its own line only
            if not _animal_in(q) and last_animal != "wildlife":
                q = f"{last_animal.split()[-1]} {q}"                   # "[train station]" -> "dog train station"
            film = re.fullmatch(r"film (\d+)", query or "") if k == 0 else None
            if film:                                                   # a cut picked by hand from a public-domain film
                chapters[-1]["lines"].append({"text": sent, "footage": last_animal, "moment": film_moment(int(film[1]), last_animal)})
                continue
            chapters[-1]["lines"].append({"text": sent, "footage": q, **({"scene": scene} if scene else {}),
                                          **({"photo": photo} if photo else {})})
    chapters = [c for c in chapters if c["lines"]]
    if not chapters:
        raise ValueError("the script has no lines to narrate")
    all_lines = [x for c in chapters for x in c["lines"]]
    title = meta.get("title") or re.sub(r"[.!?]+$", "", all_lines[0]["text"])[:90]
    data: dict = {
        "title": title, "type": "long" if long else "short",
        "hook_text": meta.get("hook") or meta.get("thumbnail") or "",
        "thumbnail_text": meta.get("thumbnail") or meta.get("hook") or " ".join(title.split()[:4]),
        "kind": (meta.get("kind") or "").lower() or None,
        "topic": meta.get("story") or None,                      # story id: the AI writer won't repeat it soon
        "mood": (meta.get("mood") or "").lower() or None,
        "voice": meta.get("voice") or None,
        "tags": [t.strip() for t in meta.get("tags", "").split(",") if t.strip()],
        "hashtags": [h if h.startswith("#") else f"#{h}" for h in re.split(r"[,\s]+", meta.get("hashtags", "")) if h],
        "question": meta.get("question") or None,
        "teaser": meta.get("teaser") or None,
        "scenes": (meta.get("scenes") or "").lower() or None,    # auto | all | off (src/scenes.py)
        "character": meta.get("character") or None,
        "motion": (meta.get("motion") or "").lower() or None,    # on = our own scenes really move (slow, src/motion.py)
        "description": meta.get("description") or "",
        "footage_seed": list(dict.fromkeys([seed_animal, *(x["footage"] for x in all_lines)]))[:4],
    }
    if long:
        if len(all_lines) < 3:
            raise ValueError("a long video needs at least 3 lines (intro, story, outro)")
        first, last = all_lines[0], all_lines[-1]
        for c in chapters:
            c["lines"] = [x for x in c["lines"] if x is not first and x is not last]
        data.update({"intro": first["text"], "intro_footage": first["footage"], "outro": last["text"],
                     "chapters": [c for c in chapters if c["lines"]]})
    else:
        data["lines"] = all_lines
    return _finish(data)


def _finish(data: dict) -> dict:
    from src.script import pick_voice
    data = {k: v for k, v in data.items() if v not in (None, "", [])}
    long = data.get("type") == "long"
    lines = data.get("lines") or [x for c in data.get("chapters", []) for x in c["lines"]]
    words = sum(len(x["text"].split()) for x in lines)
    data.setdefault("voice", pick_voice())
    data.setdefault("slug", slugify(data["title"]))
    data.setdefault("footage_seed", list(dict.fromkeys(x["footage"] for x in lines))[:4] or ["wildlife"])
    kind = data.get("kind")
    data.setdefault("format", {"funny": "funny_studio", "true": "story_true", "journey": "story_journey", "pet": "story_pet",
                                "trained": "story_trained", "pact": "story_pact"}
                    .get(kind or "", "studio"))
    if kind in ("true", "pet", "trained", "pact"):
        data.setdefault("illustrative", True)            # free clips can't show that exact animal: say so
    if not data.get("description"):
        data["description"] = " ".join(x["text"] for x in lines[:3])[:600]
    data["visual"] = "footage"
    data["hand_written"] = True                          # SEO keeps the creator's title word for word
    data.setdefault("created", datetime.now(timezone.utc).isoformat())
    if not long:
        # pace like the daily Shorts: quick cuts for comedy, documentary scenes for stories; keep it under 60 s
        data.setdefault("shot_len", 2.0 if kind == "funny" else 2.8)
        data.setdefault("max_seconds", min(58.0, max(20.0, words / 2.5 + 4)))
    return data


QUEUE = ROOT / "studio" / "queue"
DONE = ROOT / "studio" / "done"


def teaser_after(path: Path | None) -> str:
    """On-screen "next video" line: the teaser of the story that goes out after `path` ("" if none is queued)."""
    for f in sorted(QUEUE.glob("*.txt")) if QUEUE.exists() else []:
        if path and f.name <= path.name:
            continue
        m = re.search(r"^teaser:\s*(.+)$", f.read_text(encoding="utf-8"), re.M)
        try:
            if made_before(parse_script(f.read_text(encoding="utf-8"))):
                continue
        except Exception:  # noqa: BLE001  (a broken file is never the next story)
            continue
        if m and not re.search(r"^kind:\s*funny", f.read_text(encoding="utf-8"), re.M):
            return m.group(1).strip()[:60]
    return ""


def next_queued(funny: bool, skip: set[str] = frozenset()) -> tuple[dict, Path] | None:
    """Hand-written scripts in studio/queue/ go out first, in file-name order (funny ones in the funny slot)."""
    for f in sorted(QUEUE.glob("*.txt")) if QUEUE.exists() else []:
        if f.name in skip:
            continue
        try:
            script = parse_script(f.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001  (a broken file must never stop the daily Short)
            print(f"[studio] skipping {f.name}: {exc}")
            continue
        if made_before(script):                              # one script, one video
            continue
        if (script.get("kind") == "funny") == funny and not any(p.startswith("remove banned")
                                                                for p in problems(script)):
            print(f"[studio] queued script: {f.name}")
            return script, f
    return None


def script_of(video_id: str) -> tuple[dict, Path] | None:
    """The hand-written script a video was made from, to make that video again when it has a problem."""
    from src.script import USED, load_json
    topic = next((u.get("topic") for u in load_json(USED, []) if u.get("video_id") == video_id), None)
    for f in sorted((ROOT / "studio").glob("*/*.txt")) if topic else []:
        if re.search(rf"^story:\s*{re.escape(topic)}\s*$", f.read_text(encoding="utf-8"), re.M):
            return parse_script(f.read_text(encoding="utf-8")), f
    return None


def mark_done(path: Path) -> None:
    DONE.mkdir(parents=True, exist_ok=True)
    path.replace(DONE / path.name)


def problems(script: dict) -> list[str]:
    """The same guards as the daily videos: banned words (educational/gore), length, an empty hook."""
    from src.script import text_problems
    lines = script.get("lines") or [x for c in script.get("chapters", []) for x in c["lines"]]
    blob = " ".join([script["title"], script.get("description", "")] + [x["text"] for x in lines])
    out = text_problems(blob)
    words = sum(len(x["text"].split()) for x in lines)
    if script["type"] == "short" and words > 160:
        out.append(f"{words} words is over a minute when read; a Short should be 60-140 words")
    if script["type"] == "short" and len(lines[0]["text"].split()) > 16:
        out.append("the first line (the hook) should be under 16 words so it lands in 2-3 seconds")
    return out


def make(script: dict, upload: bool = False, publish_at: str | None = None, instead_of: str | None = None) -> dict:
    from src.render import render_long, render_short
    from src.soundtrack import mood_for
    if upload and (old := made_before(script, instead_of)):   # before anything is rendered: saves the free limits
        raise SystemExit(f"this script is already a video ({old}): one script, one video. Only when that video has a problem: "
                         f"--instead-of {old}")
    print(f"[studio] {script['title']} ({script['type']}, voice {script['voice']}, mood {mood_for(script)})")
    for x in script.get("lines") or [x for c in script["chapters"] for x in c["lines"]]:
        print(f"   {x['text']}  [{x['footage']}]")
    if script["type"] != "long":
        from src.match import align
        from src.scenes import MAX_NEW, paint, ready
        real.fetch(script)
        # every line gets a picture: no clips to watch
        if script.get("scenes") != "auto":
            paint(script, WORK / script["slug"])        # what the script asks for comes first; the clips fill the rest
        if not (script.get("scenes") == "all" and ready() and len(script["lines"]) <= MAX_NEW):
            align(script)
        if script.get("scenes") == "auto":
            paint(script, WORK / script["slug"])
    res = render_long(script) if script["type"] == "long" else render_short(script)
    print(f"[studio] rendered {res['video']} ({res['duration']:.1f}s)")
    save_json(Path(res["video"]).with_suffix(".json"), script)
    if upload:
        from src.pipeline import cleanup
        from src.script import remember
        from src.upload import description, upload as yt_upload
        when = publish_at or (datetime.now(timezone.utc) + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        vid = yt_upload(res["video"], script, description(script, res["credits"], res.get("chapters")), when,
                        thumb=res.get("thumbnail"), captions=res.get("captions"))
        remember(script, vid)
        res["video_id"] = vid
        cleanup(res["video"], res.get("thumbnail"), WORK / script["slug"])
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Wild Pact Studio: script -> finished video (free)")
    ap.add_argument("file", nargs="?", help="script .txt / .md / .json")
    ap.add_argument("--text", help="the script itself instead of a file")
    ap.add_argument("--long", action="store_true", help="16:9 long video instead of a Short")
    ap.add_argument("--mood", choices=["emotional", "playful", "tense", "epic"])
    ap.add_argument("--voice")
    ap.add_argument("--scenes", choices=["auto", "all", "off"], help="AI pictures by our own model (src/scenes.py)")
    ap.add_argument("--upload", action="store_true", help="upload to Wild Pact after rendering")
    ap.add_argument("--publish-at", help="ISO time (UTC) to release, e.g. 2026-12-24T21:00:00Z")
    ap.add_argument("--instead-of", help="id of the faulty video of this same script that this one replaces")
    ap.add_argument("--check", action="store_true", help="only parse and check the script, no render")
    a = ap.parse_args(argv)
    if not a.file and not a.text:
        ap.error("give a script file or --text")
    text = a.text if a.text else Path(a.file).read_text(encoding="utf-8")
    script = parse_script(text, long=a.long)
    if a.mood:
        script["mood"] = a.mood
    if a.scenes:
        script["scenes"] = a.scenes
        if a.scenes == "off":
            for x in script.get("lines", []):
                x.pop("scene", None)
    if a.voice:
        script["voice"] = a.voice
    issues = problems(script)
    for p in issues:
        print(f"[studio] warning: {p}")
    if a.check:
        print(json.dumps(script, indent=2, ensure_ascii=False))
        return 0
    if a.upload and any(p.startswith("remove banned") for p in issues):
        print("[studio] not uploading a script with banned words; fix the warnings above")
        return 2
    make(script, a.upload, a.publish_at, a.instead_of)
    return 0


if __name__ == "__main__":
    sys.exit(main())
