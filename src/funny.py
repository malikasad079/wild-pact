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

from src import demand, match
from src.common import DATA, ROOT, load_json, slugify
from src.llm import generate_json
from src.script import GENZ, SYSTEM, USED, pick_voice, text_problems

FUNNY = ROOT / "content" / "funny.json"
LEARNED = DATA / "learned.json"
WORDS = (60, 85)                   # ~22-30 s: comedy is fast, short Shorts get replayed
SEARCH_SECONDS = 720               # no new animal is tried after this: the daily run has a time limit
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
    used = [re.sub(r"^funny_(ready_)?", "", u.get("format") or "") for u in load_json(USED, []) if u.get("kind") == "funny"]
    used = used[-(len(styles) * 3 // 5):]                 # a comic style rests until six others have had their turn
    options = [s for s in styles if s not in used] or styles
    learned = load_json(LEARNED, {}).get("funny_weights", {})
    boost = bank().get("style_boost", {})          # starting weights, until real results say otherwise
    return random.choices(options, weights=[learned.get("funny_" + s, boost.get(s, 1.0)) for s in options])[0]


def pet_question_day(when: datetime) -> bool:
    return when.strftime("%A") in PET_DAYS


def pet_question(when: datetime) -> str:
    return PET_QUESTIONS[when.timetuple().tm_yday % len(PET_QUESTIONS)]


def funny_problems(d: dict, seed: dict, from_shots: bool = False) -> list[str]:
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
    if off and not from_shots:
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


def _shots_prompt(seed: dict, style: str, styles: dict, shots: list[dict], idea: dict | None) -> str:
    """The clips come first here: every line is a joke about something the viewer sees at that very moment."""
    keep = ("\nA script idea for this animal. Keep its best jokes ONLY where a shot really shows them, replace the rest:\n"
            + "\n".join(f"  {x['text']}" for x in idea["lines"]) + "\n") if idea else ""
    return f"""Write a FUNNY YouTube Short voice-over (22-30 seconds read aloud) for real footage that is already filmed.
Animal moment: {seed['premise']}
True quirks the jokes can land on (use at least one, do not invent science):
{chr(10).join('- ' + q for q in seed['quirks'])}
Comedy style: {style} - {styles[style]}
{keep}
THE SHOTS WE HAVE (id, length, what the animal really does in it):
{match.listing(shots)}

{demand.brief(seed)}

Most important rule: the voice and the picture must match. For every line first choose a shot, then write a joke about
exactly what the animal does in THAT shot. Never name an action, object, place or other animal that its shot does not
show (no jump, rock or fence unless the shot has it). Opinions, thoughts and comparisons are free.

Rules:
- 5-8 lines, {WORDS[0]}-{WORDS[1]} words in total. Each line fits its shot: about 2.5 words per second of the shot.
- "shot": the id of that line's shot. Every line gets a different clip. Choose lively shots first; put them in an order that builds
  one small story, with the biggest laugh near the end.
- It must sound like one person talking, not a list of captions: full sentences that follow on from each other
  ("Then", "And him?", "Meanwhile"), said the way a comedian would say them. The viewer already sees the picture, so
  don't describe it, react to it. Bad: "Stick in mouth, this goat is the original lawn mower!" Good: "He found a stick.
  He has told nobody else about the stick. This is now his whole career." No dashes, few exclamation marks. At most two comparisons ("like", "as if") in the
  whole script, and never start two lines in a row with the same word.
- Line 1 is the hook (max 10 words) on the most surprising lively shot: a punchline that stops a scroller.
  Never "Did you know", "Meet", "Here's".
- The shots may show different animals of the same kind: write "this goat" / "goats" so it stays true.
- The last line flows straight back into line 1 so the Short loops.
- Warm humour: the animal is the hero. Nothing about animals being scared, hurt, stressed, pranked or in danger.
- "hook_text": 2-5 punchy words shown huge on screen for 2 seconds (not the hook words).
- Title: 25-60 characters, funny and honest: only promise what the shots show. The animal early, 1-2 emojis at the end.
- "question": one playful question for the comments, with an emoji.
- Description: 2-3 fun sentences rich in words people search (funny + animal name + behaviour). No hashtags in it.
- "hashtags": 3, starting with #funnyanimals. 12-16 lowercase tags (funny animals, funny <animal>, cute <animal>...).
- No like/subscribe requests in the narration. Never use the words educational, study, lesson.

JSON shape:
{{"title": "...", "hook_text": "2-5 WORDS", "lines": [{{"shot": "S1", "text": "..."}}], "question": "...",
  "description": "...", "hashtags": ["#funnyanimals", "#..", "#.."], "tags": ["..."]}}"""


def _voice_problems(lines: list[dict]) -> list[str]:
    """A list of captions is not comedy: catch the pattern the free writer falls into."""
    texts = [str(x.get("text", "")) for x in lines]
    first = [re.sub(r"\W+$", "", (t.split() or [""])[0].lower()) for t in texts]
    p = []
    if any(a == b for a, b in zip(first, first[1:])):
        p.append("two lines in a row start with the same word: vary them and let each line follow on from the last")
    if sum(len(re.findall(r"\b(?:like an?|as if|as though)\b", t, re.I)) for t in texts) > 2:
        p.append("too many comparisons with 'like' or 'as if': use at most two, tell what the goat thinks or wants instead"
                 .replace("the goat", "the animal"))
    return p


def _from_shots(seed: dict, style: str, idea: dict | None = None, rounds: int = 3) -> dict | None:
    """Watch the clips, write the jokes from them, have every line checked against its shot. None = not possible today."""
    styles = bank()["styles"]
    try:
        shots = match.library([*seed["footage"]])
    except Exception as exc:  # noqa: BLE001
        print(f"[funny] clips could not be watched: {str(exc)[:160]}")
        return None
    lively = len({s["clip"]["id"] for s in shots if s["energy"] == "lively"})
    if lively < match.MIN_LIVELY:
        print(f"[funny] '{seed['id']}': only {lively} clips where something happens")
        return None
    by_id = {s["id"]: s for s in shots}
    best, notes = None, ""
    for i in range(rounds):
        try:
            data, provider = generate_json(
                FUNNY_SYSTEM, _shots_prompt(seed, style, styles, shots, idea) + notes, 2000,
                validate=lambda d: funny_problems(d, seed, True) + match.shot_problems(d.get("lines") or [], shots)
                + _voice_problems(d.get("lines") or []))
        except Exception as exc:  # noqa: BLE001
            print(f"[funny] draft {i + 1} from the shots failed: {str(exc)[:300]}")
            if best:
                break
            time.sleep(60)                            # the free writer counts tokens per minute: let it breathe
            continue
        for x in data["lines"]:
            match.attach(x, by_id[str(x["shot"]).strip()])
        if match.confirm([by_id[str(x["shot"]).strip()] for x in data["lines"]], shots):  # a note was wrong: judge the real picture
            for x in data["lines"]:
                match.attach(x, by_id[str(x["shot"]).strip()])
        verdict = match.judge(data["lines"])
        for n, score, _ in verdict or []:
            if 1 <= n <= len(data["lines"]):
                data["lines"][n - 1]["moment"]["score"] = score
        bad = [(n, s, why) for n, s, why in verdict or [] if s < match.PASS_SCORE and 1 <= n <= len(data["lines"])]
        print(f"[funny] draft {i + 1}: {data['title']} | {len(data['lines']) - len(bad)} of {len(data['lines'])} "
              "lines match their shot")
        if best is None or len(bad) < best[0]:
            best = (len(bad), data, provider)
        if not bad:
            break
        notes = "\n\nAn editor compared your last draft with the pictures. Its lines were:\n" + "\n".join(
            f"{n}. ({x['shot']}) {x['text']}" for n, x in enumerate(data["lines"], 1)) + "\nThese do NOT match: " + "; ".join(
            f"line {n}: {why or 'the shot does not show it'}" for n, _, why in bad) + ". Rewrite those lines about what "            "their shot really shows, or choose another shot. Keep the lines that matched."
        if i + 1 < rounds:
            time.sleep(50)                            # the free writer counts tokens per minute
    if not best:
        return None
    lines = best[1]["lines"]
    good = [x for x in lines if x["moment"].get("score", 10) >= match.PASS_SCORE]
    if len(good) < len(lines) and len(good) >= 5 and sum(len(x["text"].split()) for x in good) >= 45:
        print(f"[funny] cut {len(lines) - len(good)} line(s) their shot does not show")
        lines = best[1]["lines"] = good
    elif best[0] > 1:                                 # wrong in several places: better the old way than a mismatch
        return None
    match.report(best[1]["lines"])
    return _finish(best[1], seed, "funny_" + style, best[2])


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
    # an animal whose free clips can really show a funny story; up to three are tried
    ideas = [(pick_seed(r["id"]), r) for r in b["ready"] if (r["id"] == seed_id if seed_id else r["id"] not in done)]
    ideas += [] if ideas and seed_id else [(pick_seed(seed_id), None) for _ in range(1 if seed_id else 3)]
    end = time.time() + SEARCH_SECONDS
    for seed, idea in ideas[:3] if match.can_see() else []:
        if time.time() > end:
            break
        style = idea["style"] if idea else pick_style()
        fitted = _from_shots(seed, style, idea)
        if fitted:
            return {**fitted, "format": "funny_ready_" + style} if idea else fitted
        print(f"[funny] '{seed['id']}' cannot be shown well today")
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
