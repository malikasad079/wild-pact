"""Make the animal do what the voice says: watch every clip first, then join lines to real moments. 100% free.

Search tags name the animal, hardly ever what it does, so "speedrun up the rock" used to play over a goat's nose.
Now, before a video is cut:
  1. library()  downloads a pool of clips of the animal, and a free vision model looks at numbered frames of each one
                and writes down every action with its seconds: "S4: a kid goat climbs onto a mossy boulder, 3.2 s".
  2. funny scripts are WRITTEN from that list (src/funny.py), so no line describes something we cannot show.
     Stories may only use their true facts, so they get the list as a guide and are then matched by align().
  3. align()    gives every line of a finished script (stories, your own Studio scripts) its best moment.
  4. judge()    an independent look at the pairs: lines the shot contradicts are sent back to be rewritten.
The renderer then starts the shot at that very second (line["moment"]).

Vision models, tested on our own goat clips on 22 Dec 2026: Qwen 3.8 described the actions best. Groq serves it free
(about 3 clips a minute, 100 a day, apart from the script writer's quota); while Groq is busy the same model on
Cloudflare Workers AI takes over (about 120 of the free 10,000 neurons per clip, capped per run), then the much
cheaper Gemma 4, and Google Gemini as the last backup.
What was seen is remembered in data/clip_actions.json, so no clip is ever looked at twice.
Fails open: no key, no quota or too few clips -> the old search by animal name is used and the video still goes out.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from src.common import DATA, duration, ffmpeg, load_json, save_json
from src.llm import GEMINI, GEMINI_URL, LLMError, extract_json, generate_json

SEEN_ACTIONS = DATA / "clip_actions.json"
KEEP = 1500                     # remembered clips (oldest forgotten first)
POOL = 14                       # clips watched for one Short
POOL_SECONDS = 270
MIN_SHOTS = 6                   # fewer different moments than this: not enough to write a script from
MIN_MOMENT = 1.2
WORDS_PER_SECOND = 2.7
MIN_FIT = 5                     # assign(): a finished line only gets a watched moment that at least fits it
PASS_SCORE = 6                  # judge(): below this the picture does not show what the line says
GROQ_MODEL = "qwen/qwen3.8-27b"
CF_BEST, CF_CHEAP = "@cf/qwen/qwen3.8-27b", "@cf/google/gemma-4-26b-a4b-it"
MAX_CF_BEST = 10                # clips per run: keeps the shared free allowance for the other channels and checks
ACTIONS = ("climbing", "running", "jumping", "playing", "eating")       # extra searches: things worth narrating
LIVELY = re.compile(r"\b(climb|jump|run|gallop|play|balanc|scratch|roll|chas|leap|dig|shak|splash|fight|headbutt|hunt|"
                    r"carry|pull|swim|div|flying|flight|yawn|stretch|sniff|nudg|butt|slid)\w*", re.I)
MILD = re.compile(r"\b(eat|feed|drink|walk|groom|nibbl|chew|graz|lick|cuddl|nurs)\w*", re.I)
BREED = re.compile(r"\b(husky|akita|collie|terrier|yorkshire|shepherd|retriever|labrador|poodle|corgi|beagle|bulldog)", re.I)
# story places worth showing by themselves -> what to search for (a place alone never fills more than two lines)
PLACES = {"snowstorm": "snowstorm", "snow": "snow forest", "ice": "sea ice", "ocean": "ocean waves", "sea": "ocean waves",
          "waves": "ocean waves", "mountains": "mountains snow", "mountain": "mountains snow", "station": "train station",
          "train": "train station", "river": "river forest", "reef": "coral reef", "savanna": "savanna sunset"}
VEHICLE = re.compile(r"\b(train|car|cars|road|truck|bus|ship|boat|city|building|house)s?\b", re.I)
MIN_STORY_CLIPS = 5             # a story needs this many different clips of its animal (of its breed, if it names one)
# what a description may call the animal we searched for; any other animal in it means a wrong clip
DOGS = {"dog", "puppy", "pup", "husky", "akita", "collie", "terrier", "yorkshire", "shepherd", "retriever", "labrador",
        "poodle", "corgi", "beagle", "bulldog"}
BIRDS = {"albatross", "parrot", "pigeon", "tern", "godwit", "seabird", "shorebird", "penguin", "duck", "owl", "crow", "eagle",
         "heron", "swan", "goose", "gull", "seagull", "hawk", "falcon", "vulture", "raven", "hummingbird", "sparrow", "puffin",
         "pelican", "flamingo", "ostrich", "peacock", "stork", "crane"}
KIN = {**{d: DOGS for d in DOGS}, **{b: {"bird", "chick"} for b in BIRDS}, "bird": BIRDS | {"chick"},
       "cat": {"kitten"}, "goat": {"kid"}, "gorilla": {"ape"}, "orangutan": {"ape", "monkey"}, "chimpanzee": {"ape"},
       "monkey": {"macaque", "ape"}, "macaque": {"monkey", "ape"}, "hippo": {"hippopotamus", "calf"},
       "elephant": {"calf"}, "whale": {"calf"}, "orca": {"whale", "dolphin"}, "dolphin": {"porpoise"},
       "tortoise": {"turtle"}, "turtle": {"tortoise"}, "rat": {"rodent"}, "bear": {"cub"}, "pig": {"piglet", "hog", "boar"},
       "horse": {"foal", "pony", "mare"}, "salmon": {"fish"}, "eel": {"fish"}, "goldfish": {"fish"}, "fish": {"goldfish", "salmon"}, "chicken": {"hen", "rooster", "bird"},
       "beetle": {"insect", "bug"}, "butterfly": {"insect"}, "bee": {"insect", "bumblebee"}, "bumblebee": {"insect", "bee"},
       "wildebeest": {"antelope", "calf"}, "caribou": {"reindeer", "deer"}, "reindeer": {"caribou", "deer"}}
YOUNG = {"kid", "calf", "cub", "lamb", "foal", "chick"}             # say nothing about which animal it is
LIFELESS = re.compile(r"\b(dead|lifeless|motionless|carcass|corpse|skeleton|absent|not visible|no animal|empty frame)\b", re.I)
LAB = re.compile(r"\b(wires?(?! (?:fenc|mesh|net))|cables?|electrodes?|laboratory|syringe|gloved|implants?|cages?)\b", re.I)
MIN_LIVELY = 3                  # a comedy where nothing happens is not funny: that animal waits for better clips
PER_CLIP = 3                    # moments kept per clip: the liveliest, not five ways of standing still
UNCLEAR = "the animal is in the picture, but nothing clear happens"
BUSY_WAITS = 3                  # times 20 s: free models count tokens per minute
_off: dict[str, str] = {}
_libs: dict[tuple, list[dict]] = {}
_used = {CF_BEST: 0}


# ---------------------------------------------------------------- looking at a clip
def sheet(path: Path, start: float = 0.0, end: float | None = None) -> tuple[bytes, list[tuple[float, float]]]:
    """One picture with 6 or 9 numbered frames in time order, and the seconds each frame stands for."""
    total = max(0.5, (end or duration(path) or 4.0) - start)
    count = 6 if end or total <= 15 else 9
    cell = "scale=480:480:force_original_aspect_ratio=decrease:force_divisible_by=2"
    number = ("drawtext=text='%{eif\\:n+1\\:d}':x=8:y=6:fontsize=44:fontcolor=yellow:borderw=4:bordercolor=black"
              ":font='DejaVu Sans'")
    r = subprocess.run([ffmpeg(), "-loglevel", "error", "-ss", f"{start:.2f}", "-t", f"{total:.2f}", "-i", str(path), "-vf",
                        f"fps={count / total:.5f},{cell},{number},tile=3x{count // 3}", "-frames:v", "1",
                        "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "4", "-"], capture_output=True)
    if r.returncode or not r.stdout:
        raise RuntimeError(f"no frames from {path.name}: {r.stderr[-200:]!r}")
    step = total / count
    return r.stdout, [(start + i * step, start + (i + 1) * step) for i in range(count)]


def _kind(query: str) -> str | None:
    from src.longform import _noun
    noun = _noun(query)
    return "dog" if noun in DOGS else None if noun in YOUNG else noun


def suits(action: str, query: str) -> bool:
    """False when the description names only other animals, a lifeless one, or an animal in a lab or cage."""
    if is_scenery(query):
        return True
    from src.studio import ANIMALS
    known, kind = ({*ANIMALS, *KIN} | BIRDS) - YOUNG, _kind(query)
    if LIFELESS.search(action) or LAB.search(action) or (kind in ("rat", "mouse") and "bedding" in action.lower()):
        return False
    named = {w for word in re.findall(r"[a-z]+", action.lower())
             for w in (word, word.removesuffix("s"), word.removesuffix("es"), re.sub("ies$", "y", word),
                       {"mice": "mouse", "wolves": "wolf", "geese": "goose"}.get(word, word)) if w in known}
    return not kind or not named or bool(named & {kind, *KIN.get(kind, ())})


def _question(query: str, count: int, scenery: bool = False) -> str:
    if scenery:
        return f"""These {count} numbered frames come from ONE video clip, in time order. We searched for: {query}.
Describe what a viewer sees, for a narrator. Reply with JSON only:
{{"animal": "none, or the animal seen", "people": true or false,
 "moments": [{{"from": 1, "to": {count}, "action": "8-18 words: the place, the weather, what moves", "energy": "still | slow | lively"}}]}}"""
    return f"""These {count} numbered frames come from ONE video clip, in time order (1 is the start). We searched for: {query}.
Say what the animal visibly DOES, so a narrator can describe it. Compare neighbouring frames to see movement.
Group frames with the same action. Be literal and exact: only what the pictures prove, no guesses about what happens
between frames. If it just stands, lies or looks around, say so. Name the object it uses (rock, tree, fence, food, water).
"x": where the animal doing it is inside its own frame, [left edge, right edge] in percent of that frame's width
(0 = left side of the frame, 100 = right side).
"right_animal": is it really a {_kind(query) or query}? A different species is false, also when only the names are alike
(a rat snake is not a rat, a chimpanzee is not a gorilla).
"alive": false if it looks dead or hurt. A sleeping or resting animal is alive.
"lab": true for a laboratory, a bare cage, or wires or devices on the animal.

Reply with JSON only:
{{"animal": "species seen, or none", "right_animal": true or false, "alive": true or false, "lab": true or false,
 "people": true or false,
 "moments": [{{"from": 1, "to": 2, "action": "8-18 words: which animal, what it does, where",
   "energy": "still | slow | lively", "x": [30, 70]}}]}}"""


def _chat(url: str, key: str, model: str, text: str, jpg: bytes) -> str:
    body = {"model": model, "temperature": 0.1, "max_tokens": 900, "messages": [{"role": "user", "content": [
        {"type": "text", "text": text},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpg).decode()}}]}]}
    if model == GROQ_MODEL:
        body["reasoning_effort"] = "none"
    elif model == GEMINI:
        body.update(reasoning_effort="low", max_tokens=3900)      # its thinking counts as output
    else:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "WildPactBot/1.0"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return str(json.loads(r.read().decode())["choices"][0]["message"]["content"])


def _eyes(allow_groq: bool = True):
    acc, tok, groq = (os.getenv(k, "").strip() for k in ("CF_ACCOUNT_ID", "CF_API_TOKEN", "GROQ_API_KEY"))
    if groq and allow_groq:
        yield GROQ_MODEL, "https://api.groq.com/openai/v1/chat/completions", groq
    if acc and tok:
        for m in (CF_BEST, CF_CHEAP):
            if m != CF_BEST or _used[CF_BEST] < MAX_CF_BEST:
                yield m, f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/v1/chat/completions", tok
    gem = os.getenv("GEMINI_API_KEY", "").strip()
    if gem:
        yield GEMINI, GEMINI_URL, gem


def can_see(allow_groq: bool = True) -> bool:
    return any(m not in _off for m, _, _ in _eyes(allow_groq))


def is_scenery(query: str) -> bool:
    from src.footage import HABITAT
    return all(w in HABITAT for w in query.lower().split())


def _where(x) -> dict:
    try:
        a, b = sorted(min(100.0, max(0.0, float(v))) / 100 for v in x)
    except (TypeError, ValueError):
        return {}
    return {"at": [round(a, 2), round(b, 2)]} if b - a >= 0.04 else {}


def parse_moments(data: dict, spans: list[tuple[float, float]]) -> list[dict]:
    """The model's frame numbers -> seconds; anything malformed is left out."""
    out = []
    for m in data.get("moments") or []:
        try:
            a, b = sorted((int(m["from"]), int(m["to"])))
            action = " ".join(str(m["action"]).split())
        except (KeyError, TypeError, ValueError):
            continue
        a, b = max(1, a), min(len(spans), b)
        if a > b or len(action.split()) < 3:
            continue
        start, end = spans[a - 1][0], spans[b - 1][1]
        if end - start >= MIN_MOMENT:
            out.append({"start": round(start, 2), "end": round(end, 2), "action": action[:200],
                        "energy": str(m.get("energy", ""))[:10], **_where(m.get("x"))})
    return out


def look(path: Path, query: str, model: str, url: str, key: str) -> list[dict]:
    jpg, spans = sheet(path)
    scenery = is_scenery(query)
    data = extract_json(_chat(url, key, model, _question(query, len(spans), scenery), jpg))
    animal = str(data.get("animal", "")).strip().lower() not in ("none", "")
    if data.get("people") is True or animal == scenery:
        return []
    if not scenery and (data.get("right_animal") is False or data.get("alive") is False or data.get("lab") is True):
        print(f"[match] {path.stem} left out: {data.get('animal')}, right animal {data.get('right_animal')}, "
              f"alive {data.get('alive')}, lab {data.get('lab')}")
        return []
    return parse_moments(data, spans)


def _ask(question, what: str, allow_groq: bool = True):
    """question(model, url, key) from the first free model that answers; None when nobody can.
    A model that is only busy (its tokens per minute are used) is asked again after a short wait."""
    for wait in range(BUSY_WAITS + 1):
        busy = False
        for model, url, key in _eyes(allow_groq):
            if model in _off:
                continue
            for attempt in range(2):
                if model in _used:
                    _used[model] += 1
                try:
                    return question(model, url, key)
                except urllib.error.HTTPError as exc:
                    detail = exc.read()
                    if exc.code == 503 and not attempt:
                        time.sleep(5)                         # overloaded for a moment
                        continue
                    if exc.code == 429 and (b"per minute" in detail or b"PerMinute" in detail) and b"PerDay" not in detail:
                        busy = True                           # the next model takes this one
                    else:
                        print(f"[match] {model} off for this run: HTTP {exc.code} {detail[:400]!r}")
                        _off[model] = str(exc.code)
                    break
                except Exception as exc:  # noqa: BLE001  (a garbled answer: ask once more, then the next model)
                    if attempt:
                        print(f"[match] {model} could not describe {what}: {str(exc)[:120]}")
        if not busy or wait == BUSY_WAITS:
            return None
        time.sleep(20)


def watch(clip: dict, path: Path, query: str, allow_groq: bool = True) -> list[dict] | None:
    """Every action in the clip with its seconds; [] = nothing usable in it; None = nobody could look."""
    memory = load_json(SEEN_ACTIONS, {})
    if clip["id"] in memory:
        return [m for m in memory[clip["id"]]["moments"] if suits(m["action"], query)]
    answer = _ask(lambda model, url, key: (model, look(path, query, model, url, key)), clip["id"], allow_groq)
    if answer is None:
        return None
    model, moments = answer
    memory[clip["id"]] = {"t": int(time.time()), "by": model.split("/")[-1], "moments": moments}
    keep = sorted(memory.items(), key=lambda kv: -kv[1]["t"])[:KEEP]
    save_json(SEEN_ACTIONS, dict(keep))
    return [m for m in moments if suits(m["action"], query)]


def _second_question(action: str, count: int) -> str:
    return f"""These {count} numbered frames come from ONE shot, in time order. Somebody who saw only a few frames wrote:
"{action}"
Such notes are often wrong: a moving camera is mistaken for a moving animal, or an action is imagined.
Compare the frames one by one. Is that exact action visible (the same movement, not only the same animal or place)?

Reply with JSON only:
{{"frames": "what the animals do in frame 1, 2, 3 ... in a few words each", "shown": true or false,
 "action": "8-18 words: what the animals really do here, where", "energy": "still | slow | lively"}}"""


def _look_again(clip: dict, path: Path, shot: dict) -> dict | None:
    """The second look's answer, or None when nobody can look."""
    jpg, spans = sheet(path, shot["start"], shot["end"])

    def question(model: str, url: str, key: str) -> dict:
        data = extract_json(_chat(url, key, model, _second_question(shot["action"], len(spans)), jpg))
        if not isinstance(data.get("shown"), bool):
            raise ValueError("no yes or no in the answer")
        return data
    return _ask(question, clip["id"])


def confirm(shots: list[dict], every: list[dict] | None = None) -> set[str]:
    """Look closer at the chosen shots that claim movement, and correct notes that were wrong.
    Returns the ids whose action changed. Every shot is checked once; the answer is remembered.
    One wrong note makes the other unchecked notes about that clip (in `every`) worthless too: they are cleared."""
    from src.footage import download
    changed, every = set(), [] if every is None else every
    for s in shots:
        claims = s["energy"] == "lively" or LIVELY.search(s["action"])
        if s.get("ok") or not claims or is_scenery(s["clip"].get("query", "animal")):
            continue
        if not can_see():
            break
        try:
            path = download(s["clip"])
            data = _look_again(s["clip"], path, s) if path else None
        except Exception as exc:  # noqa: BLE001
            print(f"[match] second look skipped: {str(exc)[:120]}")
            data = None
        if data is None:
            continue
        old, action = s["action"], " ".join(str(data.get("action", "")).split())[:200]
        s["ok"] = True
        if not data["shown"] and len(action.split()) >= 3:
            s.update(action=action, energy=str(data.get("energy", "slow"))[:10])
            changed.add(s["id"])
            print(f"[match] second look {s['id']}: NOT '{old}' but '{action}'")
            for x in every:
                if x["clip"]["id"] == s["clip"]["id"] and not x.get("ok"):
                    x.update(action=UNCLEAR, energy="still", ok=True)
                    changed.add(x["id"])
            if not suits(action, s["clip"].get("query", "animal")) and s in every:
                every.remove(s)                               # another animal after all: nobody may choose it again
        memory = load_json(SEEN_ACTIONS, {})
        known = memory.get(s["clip"]["id"], {})
        for m in known.get("moments", []):
            if (m["start"], m["end"]) == (s["start"], s["end"]):
                m.update(action=s["action"], energy=s["energy"], ok=True)
        if s["id"] in changed:
            known["moments"] = [m for m in known.get("moments", []) if m.get("ok")]
        save_json(SEEN_ACTIONS, memory)
    return changed


# ---------------------------------------------------------------- the shots we really have
def number(clips: list[dict]) -> list[dict]:
    """[{'id': 'S1', 'clip', 'start', 'end', 'action', 'energy'}] from watched clips (clip['moments'])."""
    calm = {"lively": 0, "slow": 1}
    shots = []
    for c in clips:
        best = sorted(c.get("moments") or [], key=lambda m: (calm.get(m["energy"], 2), m["start"] - m["end"]))[:PER_CLIP]
        shots += [{"clip": {k: v for k, v in c.items() if k != "moments"}, **m}
                  for m in sorted(best, key=lambda m: m["start"])]
    return [{"id": f"S{i}", **s} for i, s in enumerate(shots, 1)]


def action_rank(text: str) -> int:
    return 0 if LIVELY.search(text) else 1 if MILD.search(text) else 2


def clip_rank(query: str, text: str, story: bool) -> tuple:
    """Lowest first. In a story, a clip that
    shows exactly what is told (macaque + hot + spring) comes before any other view of the animal:
    on 24 Dec 2026 the snow monkey story used none of the 8 bathing clips, because a long video had planned them."""
    text, words = text.lower().replace("-", " "), query.lower().split()
    missing = sum(w.rstrip("s") not in text for w in words)
    lively = action_rank(text)
    if not story:
        return lively, missing
    if len(words) >= 3 and not missing:
        return -1, lively
    return missing, lively


def library(queries: list[str], portrait: bool = True, size: int = POOL, story: bool = False,
            fits=lambda text: True, remembered: bool = False) -> list[dict]:
    """Watched shots of this animal. Empty when nobody can look or there is too little footage.
    `story`: one particular animal is told about, so its breed and its setting (snow...) come before a lively clip.
    `fits`: a stricter check of a clip's own tags, for species that look alike (sea otter, river otter).
    `remembered`: when nobody can look any more today, clips watched on an earlier day are still good."""
    queries = list(dict.fromkeys(queries))
    key = (tuple(sorted(queries)), portrait, story)
    if key in _libs:
        return _libs[key]
    _libs[key] = []
    known = load_json(SEEN_ACTIONS, {}) if remembered else {}
    if not can_see() and not known:
        return []
    from src.footage import _seen, download, find_clips, relevant, search_commons
    from src.longform import _noun, clear_picture, right_animal
    from src.render import _good_clip
    noun = _noun(queries[0])
    extra = [f"{noun} {a}" for a in ACTIONS] if noun and not story else []
    breeds = {b.lower() for b in BREED.findall(" ".join(queries))} if story else set()

    def rank(q: str, clip: dict) -> tuple:
        return clip_rank(q, clip.get("text", ""), story)
    places = [w for w in dict.fromkeys(" ".join(queries).lower().split()) if w in PLACES][:2] if story else []
    pool: list[dict] = []
    tried: set[str] = set()                                   # two searches often find the same clip
    end = time.time() + POOL_SECONDS
    rows = []
    for q in dict.fromkeys([*queries, *extra]):
        clips = [c for c in find_clips(q, portrait, need=40) if right_animal(c, q) and fits(c.get("text", ""))
                 and (not breeds or any(b in c.get("text", "").lower() for b in breeds))]
        rows.append([(q, c) for c in sorted(clips, key=lambda c: rank(q, c))])
    shown = _seen()
    if story and len({c["id"] for row in rows for _, c in row}) < size:       # rare animal: Wikimedia Commons as well
        for q in queries[:6]:
            rows.append([(q, c) for c in search_commons(q, portrait) if c["id"] not in shown and relevant(c, q) and right_animal(c, q)
                         and 3 <= (c["dur"] or 5) <= 120])
    print(f"[match] clips to choose from: {len({c['id'] for row in rows for _, c in row})}")
    # one from every search in turn, the most fitting first
    order = [row[i] for i in range(max(map(len, rows), default=0)) for row in rows if i < len(row)]
    for q, clip in sorted(order, key=lambda qc: rank(*qc)[0]):
        if len(pool) >= size or time.time() > end:
            break
        if clip["id"] in tried:
            continue
        tried.add(clip["id"])
        if known and clip["id"] not in known and not can_see():
            continue
        path = download(clip)
        if not path or not clear_picture(path):
            continue
        found = _good_clip(path, q)
        if not found and not LIVELY.search(clip.get("text", "")):
            continue
        moments = watch(clip, path, q)
        if moments is None:
            if can_see() or known:
                continue                           # no clear answer about this clip: try the next one
            break                                  # the free quotas ran out: work with what has been watched
        if not found:                              # the detector missed the animal: fine if the model says where it is
            moments = [m for m in moments if m.get("at") and m["energy"] == "lively"]
        if moments:
            pool.append({**clip, "query": q, "moments": moments})
    for q in places:                               # a storm or a station is part of the story: one or two real views of it
        for clip in find_clips(PLACES[q], portrait, need=6, exclude=tried)[:4]:
            path = download(clip)
            if path and clear_picture(path) and (moments := watch(clip, path, q)) and (
                    q in ("train", "station") or not VEHICLE.search(moments[0]["action"])):
                pool.append({**clip, "query": q, "moments": moments[:1]})
                break
    shots = number(pool)
    print(f"[match] watched {len(pool)} clips, {len(shots)} moments:")
    for s in shots:
        print(f"   {s['id']} {s['clip']['id']} {s['start']:.1f}-{s['end']:.1f}s [{s['energy']}] {s['action']}")
    _libs[key] = shots if len(shots) >= MIN_SHOTS else []
    return _libs[key]


def listing(shots: list[dict]) -> str:
    clips = list(dict.fromkeys(s["clip"]["id"] for s in shots))
    return "\n".join(f"{s['id']} (clip {clips.index(s['clip']['id']) + 1}, {s['end'] - s['start']:.0f} s, "
                     f"{s['energy'] or 'slow'}): {s['action']}" for s in shots)


def attach(line: dict, shot: dict, score: float | None = None) -> None:
    line["footage"] = shot["clip"].get("query") or line.get("footage", "")
    line["moment"] = {"clip": shot["clip"], "start": shot["start"], "end": shot["end"], "action": shot["action"],
                      **({"at": shot["at"]} if shot.get("at") else {}),
                      **({"score": score} if score is not None else {})}


# ---------------------------------------------------------------- checks
def shot_problems(lines: list[dict], shots: list[dict]) -> list[str]:
    """Rules for a script written from the shot list: real shot ids, each used once, and it fits the shot's length."""
    by_id = {s["id"]: s for s in shots}
    p, used = [], []
    for i, x in enumerate(lines, 1):
        sid = str(x.get("shot", "")).strip()
        if sid not in by_id:
            p.append(f"line {i}: 'shot' must be one id from the list")
            continue
        used.append(sid)
        s = by_id[sid]
        room = max(12, round((s["end"] - s["start"]) * WORDS_PER_SECOND) + 6)
        words = len(str(x.get("text", "")).split())
        if words > room:
            p.append(f"line {i} has {words} words but shot {sid} only lasts {s['end'] - s['start']:.0f} s: "
                     f"max {room} words or a longer shot")
    if len(set(used)) < len(used):
        p.append("use each shot once")
    clips = [by_id[s]["clip"]["id"] for s in used]
    often = sorted({s for s, c in zip(used, clips) if clips.count(c) > 2})
    if often:
        p.append(f"{', '.join(often)} come from the same clip: use at most two of them")
    if any(a == b for a, b in zip(clips, clips[1:])):
        p.append("two lines in a row use the same clip, which looks like a jump: put another shot between them")
    return p


FACT_RULE = """
A line may also explain the animal (how much, how long, why). Score that line:
8 when the picture shows the body part, the behaviour or the food it is about;
6 when it is about the animal as a whole (its size, its name, its kind) and the picture simply shows that animal;
3 when it is about another moment, place or season than the picture (a den, winter, a birth, a dive, sleep, a hunt),
or about something in the animal's body or behaviour that this picture gives no hint of."""


def judge(lines: list[dict], facts: bool = False) -> list[tuple[int, float, str]] | None:
    """(line number, score 0-10, what is wrong) for every line; None when the checker is not available.
    `facts`: the voice also explains the animal (how long, how much, why), over a picture of what it explains."""
    pairs = "\n".join(f"{i}. VOICE: {x['text']}\n   PICTURE: {x['moment']['action']}"
                      for i, x in enumerate(lines, 1) if x.get("moment"))
    user = f"""For each pair, does the picture show what the voice says at that moment?
10 = the picture shows exactly that. 7 = the voice adds a joke or a thought, and the picture fits it.
4 = the voice names an action or object the picture does not show. 0 = the picture shows the opposite.
Jokes, opinions and feelings are fine; claimed ACTIONS, PLACES, OBJECTS and other animals must be visible.{FACT_RULE if facts else ''}

{pairs}

JSON: {{"pairs": [{{"line": 1, "score": 0-10, "wrong": "what the picture does not show, or empty"}}]}}"""
    try:
        data, _ = generate_json("You check that a video's pictures match its voice-over. Reply with JSON only.", user, 1200,
                                validate=lambda d: [] if isinstance(d.get("pairs"), list) else ["include pairs"])
    except LLMError as exc:
        print(f"[match] checker unavailable: {str(exc)[:120]}")
        return None
    out = []
    for r in data["pairs"]:
        try:
            out.append((int(r["line"]), float(r["score"]), str(r.get("wrong") or "")))
        except (KeyError, TypeError, ValueError):
            continue
    return out or None


def report(lines: list[dict]) -> None:
    for x in lines:
        m = x.get("moment")
        print(f"[match] {'%4s' % m.get('score', '-') if m else ' no '} | {x['text']}  <-  {m['action'] if m else 'searched by name'}")


# ---------------------------------------------------------------- finished scripts
def assign(lines: list[dict], shots: list[dict], reuse: bool = False, least: float = MIN_FIT) -> int:
    """The best moment for every line of a script whose words must stay as they are. Returns how many were given one."""
    by_id = {s["id"]: s for s in shots}
    text = "\n".join(f"{i}. {x['text']}  (picture asked for: {x.get('footage', '-')})" for i, x in enumerate(lines, 1))
    user = f"""Edit a video: choose the picture for every line of this finished narration.

NARRATION
{text}

SHOTS WE HAVE
{listing(shots)}

Rules:
- If a shot shows the action, object or place the line talks about, take that one.
- If none does, take a calm shot whose mood fits and that does NOT contradict the line (never a sleeping animal while
  the voice says it runs, never an animal eating while the voice says it waits).
- A shot of a place without an animal is for a line about that place or its weather, once, and never for line 1:
  the video opens on the animal.
- The setting must fit the story: no beach, bed or toy in a snow story, no other breed, no puppy for an old dog.
- {'Prefer a different shot for every line; reuse one only when nothing else fits.' if reuse else 'Use every shot at most once while there are enough shots.'}
- "score": 10 = the shot shows exactly what is said, 6 = fits the mood and setting, 3 = wrong setting,
  0 = contradicts it.

JSON: {{"lines": [{{"line": 1, "shot": "S1", "score": 0-10}}]}}  (all {len(lines)} lines)"""
    most = -(-len(lines) // len(shots)) + 1

    def check(d: dict) -> list[str]:
        rows = [r for r in d.get("lines") or [] if isinstance(r, dict) and str(r.get("shot")) in by_id]
        if len(rows) < 0.8 * len(lines):
            return [f"give all {len(lines)} lines a shot id from the list"]
        used = [str(r["shot"]) for r in rows]
        return [] if max(map(used.count, used)) <= most else [f"no shot more than {most} times: spread the lines over the shots"]
    data, _ = generate_json("You are a careful video editor. Reply with JSON only.", user, 1800, validate=check)
    taken = [(x["moment"]["clip"]["id"], x["moment"]["start"]) for x in lines if x.get("moment")]
    given, uses = 0, {s["id"]: taken.count((s["clip"]["id"], s["start"])) for s in shots}
    for r in data["lines"]:
        try:
            line, shot, score = lines[int(r["line"]) - 1], by_id[str(r["shot"])], float(r.get("score", 0))
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if int(r["line"]) < 1 or line.get("moment") or score < least:
            continue                                          # a bad fit: that line is searched by name, as before
        animals = [s for s in shots if not is_scenery(s["clip"].get("query", "animal"))]
        if line is lines[0] and shot not in animals and len(lines) > 1:
            continue                                          # never open on a landscape: search the animal by name
        if uses[shot["id"]] and shot not in animals and animals:               # a landscape is shown once
            shot = min(animals, key=lambda s: uses[s["id"]])
        before = lines[int(r["line"]) - 2].get("moment") if int(r["line"]) > 1 else None
        if before and before["clip"]["id"] == shot["clip"]["id"]:              # the same clip twice in a row looks like a jump
            others = [s for s in animals if s["clip"]["id"] != shot["clip"]["id"] and s["energy"] == shot["energy"]
                      and not uses[s["id"]]]
            if others:
                shot = others[0]
        uses[shot["id"]] += 1
        attach(line, shot, score)
        given += 1
    return given


def _recheck(lines: list[dict], shots: list[dict], keep: bool = False) -> bool:
    """Second look at the assigned shots. A line whose shot shows something else loses it (`keep`: only the note changes)."""
    def of(line: dict) -> dict | None:
        m = line.get("moment")
        return m and next((s for s in shots if (s["clip"]["id"], s["start"]) == (m["clip"]["id"], m["start"])), None)
    chosen = [(line, s) for line in lines if (s := of(line))]
    changed = confirm(list({s["id"]: s for _, s in chosen}.values()), shots)
    for line, s in chosen:
        if s["id"] in changed:
            if keep and s in shots:
                line["moment"]["action"] = s["action"]
            else:
                line.pop("moment")
    return bool(changed) and not keep


LOOSE = {"monkey", "ape", "bird", "fish", "whale"}       # words that find any species


def exact_species(query: str, others: list[str]) -> str:
    """A story about macaques never searches for just "monkey": that finds other species."""
    if query.lower() not in LOOSE:
        return query
    kinds = {o: _kind(o) for o in others}
    return next((o for o, k in kinds.items() if k and k not in LOOSE and (
        query.lower() in KIN.get(k, ()) or k in KIN.get(query.lower(), ()))), query)


def align(script: dict, strict: bool = False) -> None:
    """Stories and Studio Shorts: the words stay, every line gets the moment that shows it best.
    `strict` (daily videos): raises NoFootage when there are too few clips of the story's own animal or breed."""
    from src.render import NoFootage
    lines = [x for x in script.get("lines") or [] if not x.get("picture")]         # a photograph or a scene of our own needs no clip
    breed = script.get("kind") != "funny" and BREED.search(" ".join(x.get("footage", "") for x in lines))
    if not lines or script.get("visual") == "illustrated" or any(x.get("moment") for x in lines):
        return
    if script.get("kind") != "funny":
        asked = [*script.get("footage_seed", []), *(x["footage"] for x in lines)]
        for x in lines:
            x["footage"] = exact_species(x["footage"], asked)
        for key in ("footage_seed", "shot_queries"):
            if script.get(key):
                script[key] = list(dict.fromkeys(exact_species(q, asked) for q in script[key]))
    try:
        shots = library(script.get("shot_queries") or [*script.get("footage_seed", []), *(x["footage"] for x in lines)],
                        story=script.get("kind") != "funny")
        # photographs and scenes of our own carry part of the story: then fewer clips are enough
        needed = MIN_STORY_CLIPS if len(lines) == len(script["lines"]) else min(MIN_STORY_CLIPS, len(lines) // 2 + 1)
        few = script.get("kind") != "funny" and needed > len(
            {s["clip"]["id"] for s in shots if not is_scenery(s["clip"].get("query", "x"))})
        if few and (breed or strict):
            shots = []
        if shots:
            # a named breed: the right dog in a calm shot beats a perfect action by a poodle
            for _ in range(2):
                assign(lines, shots, reuse=len(shots) < len(lines) * 1.5, least=0 if breed else MIN_FIT)
                if not _recheck(lines, shots, keep=bool(breed)):
                    break
            report(lines)
        if few and strict and can_see():
            raise NoFootage(f"too few good free clips of the right {'breed (' + breed.group(0) + ')' if breed else 'animal'} for this story")
    except NoFootage:
        raise
    except Exception as exc:  # noqa: BLE001  (matching must never cost us the daily video)
        print(f"[match] skipped, clips are searched by name: {str(exc)[:200]}")


def guide(queries: list[str]) -> str:
    """For the story writer: what we can show. The facts still rule; this only steers how a fact is told."""
    try:
        shots = library(queries, story=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[match] no shot list for the writer: {str(exc)[:160]}")
        return ""
    if not shots:
        return ""
    return f"""
The real shots we have of this species:
{listing(shots)}
Where the facts allow it, tell each line so that one of these shots shows it (its action, place or mood). Do not add
an action to the story just because a shot has it: the facts come first."""
