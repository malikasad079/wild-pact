"""Story-driven videos: one animal, one arc (hook -> setup -> struggle -> turn -> payoff), told over real footage.

Why stories: a story gives viewers a reason to stay to the end (who is it, what happens, how does it end), so
retention and replays beat fact-list clips. Kept inside YouTube policy:
  * 'true' stories use ONLY the facts listed in content/stories.json; the clips are real stock footage of the
    same species, so the video says "illustrative footage" on screen and in the description;
  * 'journey' stories follow a species' real, documented life challenge, no invented numbers or names;
  * no staged rescues, no animal put in danger for a camera, no gore (see script.BANNED);
  * every script is scored by a second LLM pass (hook, arc, emotion, accuracy, policy) and rewritten until it
    clears the bar, so weak or risky drafts never reach the channel.
"""
from __future__ import annotations

import random
import re
import time
from datetime import datetime, timezone

from src import demand
from src.common import CONFIG, DATA, ROOT, load_json, slugify
from src.llm import LLMError, generate_json
from src.script import GENZ, SYSTEM, USED, insights_brief, pick_voice, text_problems

STORIES = ROOT / "content" / "stories.json"
FRESH = DATA / "fresh_stories.json"
BEATS = ["hook", "setup", "struggle", "turn", "payoff"]
# How the same five beats are told. Each new story takes one the last ones did not use (data/used_topics.json: angle).
ANGLES = {
    "straight": "Tell it in order, close to the animal, like a friend telling you what happened.",
    "ending_first": "Start from the ending: the hook shows how it ended, then go back and tell how it came to that.",
    "mystery": "Tell it as a mystery: the hook is an unanswered question about what the animal does, and the reason is only "
               "revealed in the turn.",
    "witness": "Tell it through the people or animals who saw it: what they expected, and what they saw instead. Only "
               "witnesses that are in the facts, otherwise 'you' as the one watching.",
    "clock": "Tell it against the clock: every line moves time forward (hours, days, seasons), using only times in the facts.",
    "letter": "Speak directly to the animal as 'you', like a short letter to it, from the hook to the payoff.",
    "odds": "Tell it as a list of everything that was against the animal, one obstacle per line, until the turn breaks the "
            "pattern.",
    "small_detail": "Build it around one small detail from the facts: it opens the story, returns in the middle and gets its "
                    "full meaning in the payoff.",
    "myth": "Open with what people believe about this animal, then let the story take that belief apart line by line.",
}
STORY_WORDS = (85, 110)            # ~34-42 s: room for an arc, still inside the length that worked for us
STORY_MIN, STORY_MAX = 78, 120
PASS = {"hook": 8, "arc": 8, "emotion": 7, "accuracy": 8}
REAL = ("true", "trained", "pet", "pact", "seen")     # kinds that may only use the facts they are given
ILLUSTRATIVE = "Illustrative footage"

STORY_SYSTEM = SYSTEM + (
    " You are now a master short-form STORYTELLER: every video is one animal's story with a beginning, a struggle "
    "and an ending that makes people feel something and replay it. For a true story you may ONLY use the facts you "
    "are given: never add names, dates, numbers, quotes or events that are not in them. Telling it vividly is fine; "
    "inventing is not."
) + GENZ


def pick_angle() -> str:
    from src.look import least_recent
    used = [u["angle"] for u in load_json(USED, []) if u.get("angle")]
    return least_recent(ANGLES, used, random.Random())


def _bank() -> dict:
    return load_json(STORIES, {"kinds": {}, "stories": []})


def story_weights() -> dict[str, float]:
    return {**_bank().get("kinds", {}), "seen": 0.3, **load_json(DATA / "learned.json", {}).get("story_weights", {})}


def from_clips() -> bool:
    """Is the next Short a plain story written from an animal's clips ("seen"), or a story from the bank? The numbers of our
    own Shorts decide (review.lean). Before 30 Dec 2026 it was always "seen", so every decision for the other kinds had no effect."""
    from src.review import lean
    weights = lean({k: w for k, w in story_weights().items() if k == "seen" or k in _bank().get("kinds", {})})
    seen = random.random() < weights["seen"] / sum(weights.values())
    print(f"[story] chance of a story from the clips {weights['seen'] / sum(weights.values()):.0%} -> {'clips' if seen else 'story bank'}")
    return seen


def pick_story(kind: str | None = None, story_id: str | None = None) -> dict:
    from src.review import lean
    bank = _bank()
    pool = bank["stories"] + [s for s in load_json(FRESH, []) if s.get("facts") and s.get("footage") and s.get("sources")]
    if story_id:
        hit = [s for s in pool if s["id"] == story_id]
        if hit:
            return hit[0]
    used = load_json(USED, [])
    from src.longform import told_stories
    recent = {u.get("topic") for u in used} | told_stories()          # every story we ever told, in long videos too
    have = {s["kind"] for s in pool if s["id"] not in recent} or {s["kind"] for s in pool}
    weights = lean({k: w for k, w in story_weights().items() if k in have})
    if not kind:
        kind = random.choices(list(weights), weights=list(weights.values()))[0]
    fresh = [s for s in pool if s["kind"] == kind and s["id"] not in recent] or \
            [s for s in pool if s["id"] not in recent] or pool
    return demand.choose(fresh)


def _story_problems(d: dict) -> list[str]:
    p: list[str] = []
    lines = d.get("lines") or []
    words = sum(len(str(x.get("text", "")).split()) for x in lines)
    if not 6 <= len(lines) <= 10:
        p.append("use 6 to 9 lines")
    if words > STORY_MAX:
        p.append(f"narration is {words} words, the limit is {STORY_WORDS[1]}: cut about {words - STORY_WORDS[1] + 5} words "
                 "from the middle, keep the hook, the turn and the payoff")
    elif words < STORY_MIN:
        p.append(f"narration is {words} words, it must be {STORY_WORDS[0]}-{STORY_WORDS[1]}: add about "
                 f"{STORY_WORDS[0] + 5 - words} words to the struggle")
    beats = [str(x.get("beat", "")).lower() for x in lines]
    if beats[:1] != ["hook"] or "payoff" not in beats[-2:] or "turn" not in beats or "struggle" not in beats:
        p.append("label every line with a beat; order hook, setup, struggle (2-3 lines), turn, payoff (last 1-2 lines)")
    title = str(d.get("title", ""))
    if not 20 <= len(title) <= 70:
        p.append("title must be 20-70 characters")
    hook = str(lines[0].get("text", "")) if lines else ""
    if len(hook.split()) > 14:
        p.append("the hook line must be 14 words or fewer")
    if re.match(r"\s*(did you know|have you ever|meet |this is the story|once upon|in the |here is|here's|today)",
                hook, flags=re.I):
        p.append("the hook opens with a slow setup phrase: open on the most emotional or shocking moment of the story")
    if not 1 <= len(str(d.get("hook_text", "")).split()) <= 5:
        p.append("hook_text must be 1-5 words")
    if any(not x.get("footage") for x in lines):
        p.append("every line needs a footage search phrase")
    if len(str(d.get("character", "")).split()) < 5:
        p.append("give a 'character' description of the main animal (species, colours, markings, one detail)")
    if any(len(str(x.get("scene", "")).split()) < 6 for x in lines):
        p.append("every line needs a 'scene' of 12-30 words describing the picture")
    if re.search(r"\b(like (and|&|\+|for|if|this)|subscribe|share (this|if|it)|follow (for|us|me)|comment below|(tap|swipe|stay|watch) for more)",
                 " ".join(str(x.get("text", "")) for x in lines), flags=re.I):
        p.append("no like/subscribe/comment requests in the narration: they break the loop")
    blob = " ".join([title, str(d.get("description", "")), " ".join(str(x.get("text", "")) for x in lines)])
    return p + text_problems(blob)


def footage_problems(d: dict, seeds: list[str]) -> list[str]:
    """Stock libraries only have the species, not 'statue' or 'clock timeline': keep every shot on the animal."""
    from src.footage import GENERIC, HABITAT
    words = {w.rstrip("s") for s in seeds for w in s.lower().split() if w not in GENERIC}
    animals = {w for w in words if w not in HABITAT} or words
    lines = d.get("lines", [])
    off = [str(x.get("footage", "")) for x in lines
           if not any(w.rstrip("s") in words for w in str(x.get("footage", "")).lower().split())]
    scenery = [str(x.get("footage", "")) for x in lines
               if not any(w.rstrip("s") in animals for w in str(x.get("footage", "")).lower().split())]
    p = []
    if off:
        p.append(f"footage phrases {off} will find no clips: use only these words: {', '.join(sorted(words))}")
    if len(scenery) > 1:          # viewers came for the animal: at most one landscape shot per story
        p.append(f"footage phrases {scenery} show no animal: every footage phrase except one must contain "
                 f"{' or '.join(sorted(animals))}")
    return p


def _prompt(story: dict, extra: str, angle: str = "straight") -> str:
    true = story["kind"] in REAL
    facts = "\n".join(f"- {f}" for f in story["facts"])
    return f"""Write a YouTube Short that tells ONE animal story (34-42 seconds read aloud).
Story: {story['title_seed']}
{'TRUE STORY. The only facts you may use' if true else 'Real species behaviour. Facts to build on'}:
{facts}
Footage: real stock clips of the same species, found by search: {', '.join(story['footage'])}

Way of telling: {ANGLES[angle]}
It must be recognisable in every line, inside the structure below; the facts stay exactly as they are.

First brainstorm 5 very different hooks in "hook_options" (a shocking number, a cliffhanger moment, a mystery,
an emotional line, a bold claim, a "POV:" line), then use the single strongest one as the hook line.

Story structure (label each line with "beat"):
1. hook (1 line, max 12 words): open on the most emotional or shocking moment, mid-story, e.g.
   "He waited at this station every day. For nine years." / "She is 74 and still raising chicks."
   NEVER open with "Meet", "This is the story of", "Once upon a time", "Did you know", or scene-setting.
2. setup (1 line, max 10 words): who it is, inside the action that goes on. Place and date come later, in passing. Give the animal its real name if the facts have one{'' if true else ' (otherwise "one young salmon", "a mother bear"...)'}.
3. struggle (2-3 lines): rising stakes, one new true detail per line, an open loop ("but nobody expected what came next").
4. turn (1 line): the surprising moment the story hinges on.
5. payoff (1-2 lines): the emotional ending and the meaning, then a last line that flows straight back into the
   hook so the Short loops seamlessly.
- 6-9 lines, {STORY_WORDS[0]}-{STORY_WORDS[1]} words. Short spoken sentences (4-12 words). Present tense where it fits.
- Warm, cinematic storyteller voice. Make the viewer FEEL it (loyalty, courage, wonder), never cheap sadness bait.
- Each line gets a 1-3 word footage search phrase for a stock clip, built ONLY from these: {', '.join(story['footage'])}
  (you may add an action word: "dog running", "albatross flying"). Never objects or ideas ("statue", "clock").
  The first line's footage must be a strong close-up or moving shot.
- "character": ONE fixed visual description of the main animal, used for every scene so it looks the same each
  time. Start with the exact common species name, then its REAL natural colours and markings as a wildlife
  photographer would see them (e.g. "a young blue wildebeest calf with smooth tan-brown fur and a dark face",
  "a cream and white Akita dog with a curled tail"). Never invent fantasy colours or patterns.
- Each line gets a "shot": one of "wide", "action", "medium", "close-up", "aerial". Vary them like a real
  documentary: at least half must be wide, action or aerial, never two close-ups in a row.
- Each line gets a "scene": what a wildlife photographer would capture (setting, action, time of day, weather,
  light, mood; people only as distant silhouettes), 12-30 words, realistic and physically possible, no text or
  signs in the picture, nothing gory.
- NO "like / subscribe / follow" in the narration. NO dates as the first words of a line. Never just list facts:
  every line must make the viewer need the next one.
- "hook_text": 2-5 words shown huge on screen for the first 2 seconds (not the same words as the hook),
  e.g. "9 YEARS WAITING", "SHE'S 74?!".
- Title: 25-60 characters, a curiosity gap that is honest about the story (e.g. "This Dog Waited 9 Years for
  Someone Who Never Came"). No "Animal: Subtitle" colon titles. Max one emoji.
- "question": one opinion question for the pinned comment.
- Description: 2-3 sentences rich in words people search (animal, name, place, "true story"), then a line with 3 hashtags.
- 12-18 lowercase tags mixing broad (animal stories, true story, wildlife) and exact searches.
{demand.brief(story)}
{insights_brief()}
{extra}

Example of the quality bar. It is a DIFFERENT story, shown for style only: do NOT tell this pigeon story,
tell the story above:
  [hook] She was shot down. She kept flying anyway.
  [setup] Cher Ami was a small pigeon in the First World War.
  [struggle] Five hundred soldiers were trapped in a forest, and their own army was shelling them by mistake.
  [struggle] Every runner they sent was lost. One note was left. One bird.
  [struggle] The moment she took off, the enemy opened fire.
  [turn] She went down... then she rose again, and flew 25 miles in 25 minutes.
  [payoff] 194 men walked out alive because a pigeon refused to land.
  [payoff] And that is how a bird ended up with a medal for courage, because she was shot down, and kept flying.
Notice: the hook is the most dramatic moment, short sentences, a cliffhanger every line, the last line runs back
into the first.

JSON shape:
{{"hook_options": ["...5 hooks..."], "title": "...", "hook_text": "2-5 WORDS", "character": "...",
  "lines": [{{"beat": "hook|setup|struggle|turn|payoff", "text": "...", "shot": "wide", "scene": "...", "footage": "..."}}], "question": "...", "description": "...", "hashtags": ["#animals", "#..", "#.."],
  "tags": ["..."], "thumbnail_text": "2-4 WORDS"}}"""


def critique(story: dict, d: dict) -> dict:
    """Second LLM pass: score the draft like a strict YouTube editor. Returns scores + fixes."""
    text = "\n".join(f"[{x.get('beat')}] {x.get('text')}" for x in d.get("lines", []))
    user = f"""Score this YouTube Short script as a strict editor for a channel that needs millions of views and must
stay monetized. Be harsh: 10 = best Short you've seen this year. Judge it as busy viewers from 16 to 75 scrolling on
a phone would: score low anything slow, slangy, generic or a story they've seen before.
Title: {d.get('title')}
On-screen hook: {d.get('hook_text')}
Script:
{text}

Facts the writer was given:
{chr(10).join('- ' + f for f in story['facts'])}
{"These are REAL, documented events or findings: any name, number, date, quote or event not in these facts is invented."
 if story['kind'] in REAL else
 "This is a species story: well-known general facts about the species are fine; flag only specific numbers, names or events that are not in the facts and are not well established."}

Alternative hooks the writer considered: {d.get('hook_options') or []}

Return JSON: {{"hook": 1-10 (would a scrolling viewer stop in 1 second?),
 "best_hook": "the strongest hook among the script's first line and the alternatives, or a better one you write
               from the facts (max 12 words, must still lead into line 2)",
 "best_hook_score": 1-10,
 "arc": 1-10 (clear beginning, struggle, turn, ending; would they watch to the end?),
 "emotion": 1-10, "title": 1-10 (would they click?),
 "accuracy": 1-10 (10 = every claim is in the facts),
 "invented": ["any names, numbers or events NOT in the facts"],
 "policy_risks": ["anything risking YouTube limited ads or removal: gore, animal cruelty shown as entertainment,
                  staged rescue, misleading claims, shock bait. Empty if none."],
 "fixes": ["up to 4 concrete rewrite instructions that would raise the lowest scores, including how to make it
            feel fresher and more mind-blowing if it reads generic"]}}"""
    try:
        res, _ = generate_json("You are a strict YouTube Shorts editor. Reply with JSON only.", user, 1200,
                               validate=lambda r: [] if all(k in r for k in ("hook", "arc", "accuracy")) else
                               ["include hook, arc, emotion, title, accuracy, invented, policy_risks, fixes"])
    except LLMError as exc:
        print(f"[story] critic unavailable ({exc}); using rule checks only")
        return {"skipped": True}
    for k in ("hook", "arc", "emotion", "title", "accuracy"):
        try:
            res[k] = float(res.get(k, 0))
        except (TypeError, ValueError):
            res[k] = 0.0
    return res


def passes(review: dict) -> bool:
    if review.get("skipped"):
        return True
    if review.get("policy_risks") or review.get("invented"):
        return False
    return all(review.get(k, 0) >= v for k, v in PASS.items())


def _score(review: dict) -> float:
    if review.get("skipped"):
        return 0.0
    penalty = 5 * len(review.get("policy_risks") or []) + 3 * len(review.get("invented") or [])
    return sum(review.get(k, 0) for k in ("hook", "arc", "emotion", "title", "accuracy")) - penalty


NUMBER_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve "
                                            "thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty"
                                            .split())}
NUMBER_WORDS.update({"thirty": 30, "forty": 40, "fifty": 50, "hundred": 100, "thousand": 1000, "million": 10 ** 6})


def _numbers(text: str) -> set[float]:
    vals = {float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}
    vals |= {float(NUMBER_WORDS[w]) for w in re.findall(r"[a-z]+", text.lower()) if w in NUMBER_WORDS}
    vals |= {NUMBER_WORDS[w] / 2 for w in re.findall(r"half[\s-]+an?[\s-]+(hundred|thousand|million)", text.lower())}
    return vals - {0.0, 1.0}


def number_problems(d: dict, story: dict) -> list[str]:
    """A true story may only use numbers that are in its facts ("half-a-thousand miles" for 2,500 got through)."""
    if story.get("kind") not in REAL:
        return []
    allowed = _numbers(" ".join(story["facts"]))
    allowed |= {v * 1000 for v in allowed} | {v / 1000 for v in allowed}   # "2.5 thousand" style rewrites
    said = _numbers(" ".join([str(d.get("title", "")), str(d.get("hook_text", ""))]
                             + [str(x.get("text", "")) for x in d.get("lines", [])]))
    bad = sorted(v for v in said if v not in allowed and not (v in (100, 1000) and any(a > v for a in allowed)))
    if bad:
        return [f"these numbers are not in the facts, remove or correct them: {', '.join(f'{v:g}' for v in bad)} "
                f"(numbers in the facts: {', '.join(f'{v:g}' for v in sorted(_numbers(' '.join(story['facts']))))})"]
    return []


def on_story_problems(d: dict, story: dict) -> list[str]:
    """The writer must tell THIS story, not the style example (it once retold Cher Ami instead of Hachiko)."""
    from src.footage import GENERIC
    text = " ".join([str(d.get("title", ""))] + [str(x.get("text", "")) for x in d.get("lines", [])]).lower()
    p = []
    if story["id"] != "cher-ami" and re.search(r"cher ami|pigeon|194 men|lost battalion", text):
        p.append("you retold the STYLE EXAMPLE (the pigeon). Tell the story you were given instead")
    animals = {w.rstrip("s") for f in story["footage"] for w in f.lower().split() if w not in GENERIC}
    names = {w.lower() for w in re.findall(r"\b[A-Z][a-z]{3,}\b", " ".join(story["facts"]))}
    if not any(a in text for a in animals) and not any(n in text for n in names):
        p.append(f"this script is not about the story given ({story['title_seed']}): tell that story")
    return p


def write_story_short(story: dict | None = None, extra: str = "", rounds: int = 2) -> dict:
    story = story or pick_story()
    # two drafts: the third was the best in none of the logged runs (25-26 Dec 2026)
    best, best_review, notes, angle = None, None, "", pick_angle()
    print(f"[story] way of telling: {angle}")
    for r in range(rounds):
        try:
            data, provider = generate_json(STORY_SYSTEM, _prompt(story, extra + notes, angle), 2500,
                                           validate=lambda d: _story_problems(d) + footage_problems(d, story["footage"])
                                           + on_story_problems(d, story) + number_problems(d, story))
        except LLMError as exc:                    # free tier busy: a clean earlier draft beats no video today
            if best is None or best_review.get("invented"):
                raise
            print(f"[story] no better draft available ({str(exc)[:90]}); using the best one so far")
            break
        time.sleep(15 if r else 0)                     # free LLM tier: tokens per minute, let it breathe
        review = critique(story, data)
        hook = str(review.get("best_hook") or "").strip()
        try:
            better = float(review.get("best_hook_score", 0)) > review.get("hook", 0)
        except (TypeError, ValueError):
            better = False
        if better and hook and len(hook.split()) <= 14 and not text_problems(hook):
            print(f"[story] editor's stronger hook: {hook}")         # swap in the editor's pick
            data["lines"][0]["text"] = hook
            review["hook"] = float(review["best_hook_score"])
        print(f"[story] draft {r + 1}: {data.get('title')} | scores "
              f"{ {k: review.get(k) for k in ('hook', 'arc', 'emotion', 'title', 'accuracy')} } "
              f"invented={review.get('invented')} risks={review.get('policy_risks')}")
        if best is None or _score(review) > _score(best_review):
            best, best_review = (data, provider), review
        if passes(review):
            break
        notes = ("\n\nAn editor rejected your last draft. Fix all of this: "
                 + "; ".join([*(review.get("fixes") or []),
                              *(f"remove invented detail: {x}" for x in review.get("invented") or []),
                              *(f"remove policy risk: {x}" for x in review.get("policy_risks") or [])]))
    data, provider = best
    if best_review.get("policy_risks"):
        raise LLMError(f"story '{story['id']}' still has policy risks after {rounds} drafts: {best_review['policy_risks']}")
    true = story["kind"] in REAL
    data.update({"kind": story["kind"], "topic": story["id"], "angle": angle, "format": "story_" + story["kind"],
                 "voice": pick_voice(), "footage_seed": story["footage"], "provider": provider, "type": "short",
                 "hook": data["lines"][0]["text"], "illustrative": true and story["kind"] != "seen", "review": best_review,
                 "slug": slugify(data["title"]), "created": datetime.now(timezone.utc).isoformat(),
                 "shot_len": 3.4, "max_seconds": 44.0})    # documentary pace: longer real scenes, fewer cuts
    if CONFIG.get("storyVisual", "illustrated") == "illustrated":
        data.update({"visual": "illustrated", "synthetic": True, "illustrative": False})
    return data


def _long_problems(d: dict) -> list[str]:
    p: list[str] = []
    ch = d.get("chapters") or []
    words = sum(len(str(x.get("text", "")).split()) for c in ch for x in c.get("lines", []))
    words += len(str(d.get("intro", "")).split())
    if not 5 <= len(ch) <= 7:
        p.append("use 5 to 7 chapters, one story each")
    if words < 1100:
        p.append(f"narration must be at least 1100 words (8+ minutes), yours is {words}")
    blob = " ".join([str(d.get("title", "")), str(d.get("description", "")), str(d.get("intro", ""))] +
                    [str(x.get("text", "")) for c in ch for x in c.get("lines", [])])
    return p + text_problems(blob)


def write_story_long() -> dict:
    """9-11 minute video: 5-7 true stories, strongest last, each its own chapter."""
    bank = _bank()["stories"]
    used = {u.get("theme") for u in load_json(USED, [])[-10:]}
    picks = random.sample([s for s in bank if s["kind"] in REAL], k=6)
    picks += random.sample([s for s in bank if s["kind"] == "journey"], k=1)
    blocks = "\n\n".join(f"STORY {i + 1}: {s['title_seed']} | footage: {', '.join(s['footage'])}\n"
                         + "\n".join("  - " + f for f in s["facts"]) for i, s in enumerate(picks))
    theme = random.choice([t for t in ("True animal stories that will stay with you",
                                       "Animals who never gave up",
                                       "The most loyal animals in history",
                                       "Incredible journeys animals made to get home") if t not in used]
                          or ["True animal stories that will stay with you"])
    user = f"""Write a long YouTube video (9-11 minutes read aloud, 1250-1500 words): {theme}.
Use 5-7 of these stories, one chapter each. For each story you may ONLY use the facts listed under it.
{blocks}

Rules:
- Intro (60-90 words): open on the most emotional moment of the strongest story, promise all of them, no "welcome back".
- Each chapter: heading (3-6 words, the animal's name if it has one) and 9-14 lines telling that story with a
  hook, setup, struggle, turn and payoff. Every line has a 1-3 word footage phrase (animal name first).
- End each chapter on a line that pulls into the next story. Strongest story last.
- Outro: one question for comments + one sentence on why to subscribe.
- Title: 40-70 chars, emotional curiosity (e.g. "7 Animals Who Refused to Give Up (True Stories)").
- Description: 3-4 search-rich sentences, no timestamps. 15-20 tags. Never use the words educational, study, lesson.
{insights_brief("long")}

JSON shape: {{"title": "...", "intro": "...", "intro_footage": "...",
 "chapters": [{{"heading": "...", "lines": [{{"text": "...", "footage": "..."}}]}}],
 "outro": "...", "description": "...", "tags": ["..."], "thumbnail_text": "2-4 WORDS"}}"""
    data, provider = generate_json(STORY_SYSTEM, user, 6000, validate=_long_problems)
    data.update({"type": "long", "theme": theme, "voice": pick_voice(),
                 "provider": provider, "slug": slugify(data["title"]), "illustrative": True, "format": "story_long",
                 "created": datetime.now(timezone.utc).isoformat()})
    return data
