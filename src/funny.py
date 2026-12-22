"""Funny animal Shorts: real licensed clips of animals being naturally silly + an original comic voice-over.

Why a second daily Short: funny animal clips are one of the most watched Shorts niches, and a second slot doubles
the chances of a Short taking off in the feed. Kept monetizable:
  * only licensed stock footage (Pexels / Pixabay / CC Commons), never clips taken from other creators, so the
    video is not "reused content";
  * the comedy is OUR narration (a new comic style each day), which is the original value YouTube looks for;
  * never pranks, scared, hurt or stressed animals played for laughs (see FUNNY_BANNED);
  * the joke may land on a TRUE quirk of the animal, but no invented science.
Three times a week (Mon / Wed / Fri) the description and the channel's comment ask viewers about their own pets'
funniest moments, which brings comments and replies (a strong signal for Shorts).
"""
from __future__ import annotations

import random
import re
import time
from datetime import datetime, timezone

from src import demand
from src.common import DATA, ROOT, load_json, slugify
from src.llm import generate_json
from src.script import GENZ, SYSTEM, USED, pick_voice, text_problems

FUNNY = ROOT / "content" / "funny.json"
LEARNED = DATA / "learned.json"
WORDS = (60, 85)                   # ~22-30 s: comedy is fast, short Shorts get replayed
MIN_WORDS, MAX_WORDS = 55, 95
PET_DAYS = ("Monday", "Wednesday", "Friday")
PET_QUESTIONS = [
    "🐾 Your turn! What's the funniest thing YOUR pet has ever done? Tell us below 👇",
    "😂 Does your pet do anything this silly? Drop their funniest moment in the comments 👇",
    "🐶🐱 Tell us your pet's name and the weirdest thing they do. Best one gets pinned! 📌",
    "🤣 Be honest: what's the most chaotic thing your pet has done this week? 👇",
    "🏆 Funniest pet story in the comments wins the internet today. Go! 👇",
]
FUNNY_BANNED = [r"\bprank\w*", r"\bscared\b", r"\bterrified\b", r"\bhurt\w*", r"\binjur\w*", r"\bpain\w*",
                r"\bfail(s|ed)?\b", r"\bfall(s|ing)? off\b", r"\bsuffer\w*", r"\babuse\w*", r"\bcry(ing)?\b"]
EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")

FUNNY_SYSTEM = SYSTEM + (
    " You are now a stand-up comedy writer who loves animals. You write a funny voice-over for real footage of "
    "animals doing ordinary, naturally silly things. The humour is warm and clever, never cruel: the animal is the "
    "hero of the joke. Never joke about an animal being scared, hurt, stressed, pranked or in danger."
) + GENZ


def bank() -> dict:
    return load_json(FUNNY, {"styles": {}, "seeds": [], "ready": []})


def _recent(n: int = 40) -> set[str]:
    return {u.get("topic") for u in load_json(USED, [])[-n:] if u.get("kind") == "funny"}


def _used_ready() -> set[str]:
    return {u.get("topic") for u in load_json(USED, []) if u.get("format", "").startswith("funny_ready")}


def pick_seed(seed_id: str | None = None) -> dict:
    seeds = bank()["seeds"]
    if seed_id:
        hit = [s for s in seeds if s["id"] == seed_id]
        if hit:
            return hit[0]
    recent = _recent()
    return demand.choose([s for s in seeds if s["id"] not in recent] or seeds)


def pick_style() -> str:
    styles = list(bank()["styles"])
    used = [u.get("format", "").replace("funny_", "") for u in load_json(USED, []) if u.get("kind") == "funny"][-2:]
    options = [s for s in styles if s not in used] or styles
    learned = load_json(LEARNED, {}).get("funny_weights", {})
    boost = bank().get("style_boost", {})          # starting weights, until real results say otherwise
    return random.choices(options, weights=[learned.get("funny_" + s, boost.get(s, 1.0)) for s in options])[0]


def pet_question_day(when: datetime) -> bool:
    return when.strftime("%A") in PET_DAYS


def pet_question(when: datetime) -> str:
    return PET_QUESTIONS[when.timetuple().tm_yday % len(PET_QUESTIONS)]


def funny_problems(d: dict, seed: dict) -> list[str]:
    from src.footage import GENERIC
    p: list[str] = []
    lines = d.get("lines") or []
    words = sum(len(str(x.get("text", "")).split()) for x in lines)
    if not 5 <= len(lines) <= 8:
        p.append("use 5 to 8 lines")
    if words > MAX_WORDS:
        p.append(f"narration is {words} words, the limit is {WORDS[1]}: cut about {words - WORDS[1] + 5} words")
    elif words < MIN_WORDS:
        p.append(f"narration is {words} words, it must be {WORDS[0]}-{WORDS[1]}: add one more joke")
    title = str(d.get("title", ""))
    if not 20 <= len(title) <= 70:
        p.append("title must be 20-70 characters")
    if len(EMOJI.findall(title)) > 2:
        p.append("max 2 emojis in the title")
    hook = str(lines[0].get("text", "")) if lines else ""
    if len(hook.split()) > 12:
        p.append("the first line (the hook) must be 12 words or fewer")
    if re.match(r"\s*(did you know|have you ever|meet |this is a video|in this video|here is|here's|today)", hook, re.I):
        p.append("the hook opens slowly: open on the funniest moment or a punchline")
    if not 1 <= len(str(d.get("hook_text", "")).split()) <= 5:
        p.append("hook_text must be 1-5 words")
    seeds = {w.rstrip("s") for f in seed["footage"] for w in f.lower().split() if w not in GENERIC}
    off = [str(x.get("footage", "")) for x in lines
           if not any(w.rstrip("s") in seeds for w in str(x.get("footage", "")).lower().split())]
    if off:
        p.append(f"footage phrases {off} will find no clips: every footage phrase must contain one of "
                 f"{', '.join(sorted(seeds))}")
    narration = " ".join(str(x.get("text", "")) for x in lines)
    if re.search(r"\b(subscribe|like (and|&|\+|for|if|this)|comment below|follow (for|us|me))", narration, re.I):
        p.append("no like/subscribe/comment requests in the narration")
    blob = " ".join([title, str(d.get("description", "")), narration])
    hits = [h for h in FUNNY_BANNED if re.search(h, blob, re.I)]
    p += [f"keep it kind: remove wording matching {h} (no scared, hurt, pranked or failing animals)" for h in hits]
    return p + text_problems(blob)


def _prompt(seed: dict, style: str, styles: dict) -> str:
    ready = bank()["ready"]
    ex = random.choice(ready) if ready else None
    example = "\n".join(f"  {x['text']}" for x in ex["lines"]) if ex else ""
    return f"""Write a FUNNY YouTube Short voice-over (22-30 seconds read aloud) for real stock footage.
Animal moment: {seed['premise']}
True quirks the jokes can land on (use at least one, do not invent science):
{chr(10).join('- ' + q for q in seed['quirks'])}
Footage available (real stock clips found by search): {', '.join(seed['footage'])}
Comedy style: {style} - {styles[style]}

{demand.brief(seed)}

Rules:
- Line 1 is the hook (max 10 words): the funniest line or a punchline that makes a scroller stop, e.g.
  "This goat has never once used the stairs." Never "Did you know", "Meet", "Here's".
- 5-8 lines, {WORDS[0]}-{WORDS[1]} words. Short punchy sentences. A joke or a twist in EVERY line, escalating,
  with the biggest laugh near the end.
- The last line must flow straight back into line 1 so the Short loops (repeat or echo the hook).
- Warm humour: the animal is the hero. Nothing about animals being scared, hurt, stressed, pranked or in danger.
- Each line gets a 1-3 word "footage" phrase built ONLY from: {', '.join(seed['footage'])} (an action word is
  fine: "goat jumping"). The clips are ordinary real footage, so never promise a split-second moment.
- "hook_text": 2-5 punchy words shown huge on screen for 2 seconds (not the hook words), e.g. "GOAT OLYMPICS".
- Title: 25-60 characters, funny and honest, the animal early, 1-2 emojis at the end
  (e.g. "This Goat Thinks It's an Olympic Athlete 😂").
- "question": one playful question for the comments, with an emoji.
- Description: 2-3 fun sentences rich in words people search (funny + animal name + behaviour). No hashtags in it.
- "hashtags": 3, starting with #funnyanimals. 12-16 lowercase tags (funny animals, funny <animal>, cute <animal>...).
- No like/subscribe requests in the narration. Never use the words educational, study, lesson.

Style example (a DIFFERENT animal, for tone only, do not reuse its jokes):
{example}

JSON shape:
{{"title": "...", "hook_text": "2-5 WORDS", "lines": [{{"text": "...", "footage": "..."}}], "question": "...",
  "description": "...", "hashtags": ["#funnyanimals", "#..", "#.."], "tags": ["..."]}}"""


def _finish(data: dict, seed: dict, fmt: str, provider: str) -> dict:
    data = dict(data)
    data.update({"kind": "funny", "topic": seed["id"], "format": fmt, "voice": pick_voice(),
                 "footage_seed": seed["footage"], "provider": provider, "type": "short",
                 "hook": data["lines"][0]["text"], "slug": slugify(data["title"]),
                 "created": datetime.now(timezone.utc).isoformat(),
                 "shot_len": 2.0, "max_seconds": 34.0})      # comedy pace: quick cuts, short and replayable
    return data


def write_funny_short(seed_id: str | None = None, rounds: int = 3) -> dict:
    """First uses the hand-written scripts in content/funny.json (one each), then has the LLM write new ones."""
    b = bank()
    done = _used_ready() | _recent()
    for r in b["ready"]:
        if (seed_id and r["id"] != seed_id) or (not seed_id and r["id"] in done):
            continue
        seed = pick_seed(r["id"])
        if not funny_problems(r, seed):
            print(f"[funny] hand-written script: {r['title']}")
            return _finish(r, seed, "funny_ready_" + r["style"], "hand-written")
    seed, style = pick_seed(seed_id), pick_style()
    last: Exception | None = None
    for i in range(rounds):
        try:
            data, provider = generate_json(FUNNY_SYSTEM, _prompt(seed, style, b["styles"]), 2000,
                                           validate=lambda d: funny_problems(d, seed))
            return _finish(data, seed, "funny_" + style, provider)
        except Exception as exc:  # noqa: BLE001  (free LLM tier hiccups: try again with a breather)
            last = exc
            print(f"[funny] draft {i + 1} failed: {exc}")
            time.sleep(15)
    raise RuntimeError(f"no funny script for '{seed['id']}': {last}")
