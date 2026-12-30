"""Writes original, varied scripts for Shorts and long videos.

Monetization guardrails (YouTube, July 2026 "inauthentic content" update):
  * every video gets a different narrative format, hook and story, never one template on repeat;
  * real facts and real narration value, no invented events;
  * no staged-distress / "rescue bait" framing and no gore (limited ads);
  * per the owner: never describe the channel or videos as educational / study material.
"""
from __future__ import annotations

import hashlib
import random
import re
from datetime import datetime, timezone

from src.common import CONFIG, DATA, ROOT, load_json, save_json, slugify
from src.llm import generate_json

TOPICS = ROOT / "content" / "topics.json"
USED = DATA / "used_topics.json"
LEARNED = DATA / "learned.json"
INSIGHTS = DATA / "competitor_insights.json"

FORMATS = {
    "story": "Follow ONE animal through one tense moment, present tense, like a nature film narrator. Build to a payoff.",
    "countdown": "Three quick beats: 'three ways', 'three animals', etc. Number them in the narration. Save the best for last.",
    "question": "Open with a question viewers have never thought to ask, then reveal the answer step by step.",
    "versus": "Set up two animals or two strategies against each other, give each a fair shot, reveal the outcome.",
    "myth": "Open with what most people believe, then show what really happens in the wild.",
    "pov": "Second person: 'You are a young zebra...'. Put the viewer inside the animal's choices.",
}

BANNED = [
    # owner rule: never frame the channel as education/study material
    r"\beducat\w*", r"\bstudy\b", r"\bstudents?\b", r"\blesson\w*", r"\bclassroom\b", r"\bfor kids\b",
    # advertiser-friendly: no gore
    r"\bblood\w*", r"\bgore\w*", r"\bgory\b", r"\bguts\b", r"\beaten alive\b", r"\brip\w* apart\b",
    r"\bbrutal\w*", r"\bmangled\b", r"\bcarcass\w*",
    # honesty
    r"\bai[- ]generated\b", r"\bfake\b",
]

SYSTEM = (
    "You write narration for a wildlife YouTube channel built on REAL wildlife footage. "
    "Voice: cinematic, warm, gripping, plain English that a 12-year-old and a 60-year-old both enjoy. "
    "Only state facts that are well established in animal behaviour research; never invent events, numbers or names. "
    "Hunts are shown as strategy, speed and tension, ending at the chase or the moment of escape: never describe injury, "
    "blood or killing in detail. Never frame an animal's suffering as bait. "
    "Never use the words educational, education, study, lesson, students or classroom. "
    "Reply with ONE JSON object only."
)


def _learned() -> dict:
    return load_json(LEARNED, {})


def pick_topic(kind: str | None = None) -> dict:
    from src.review import lean
    bank = load_json(TOPICS, {})
    used = load_json(USED, [])
    recent = {u["topic"] for u in used[-40:]}
    weights = lean({**bank.get("kinds", {}), **_learned().get("kind_weights", {})})
    if not kind:
        kinds = list(weights)
        kind = random.choices(kinds, weights=[weights[k] for k in kinds])[0]
    pool = [t for t in bank["topics"] if t["kind"] == kind and t["topic"] not in recent] or \
           [t for t in bank["topics"] if t["topic"] not in recent] or bank["topics"]
    extra = load_json(DATA / "fresh_topics.json", [])           # ideas added by the weekly review
    pool += [t for t in extra if t.get("kind") == kind and t["topic"] not in recent]
    return random.choice(pool)


def pick_format() -> str:
    used = load_json(USED, [])
    recent = [u.get("format") for u in used[-3:]]
    best = _learned().get("format_weights", {})
    options = [f for f in FORMATS if f not in recent] or list(FORMATS)
    return random.choices(options, weights=[best.get(f, 1.0) for f in options])[0]


# Audience (Dec 2026, from YouTube Studio): most viewers are 25-65+, only ~5% are under 25, so scripts keep the
# scroll-stopping energy but drop the slang that shuts older viewers out. GENZ keeps its name for the importers.
GENZ = (
    " AUDIENCE: animal lovers of every age, from 16 to 75, scrolling fast on a phone. Every line must be understood "
    "instantly by a teenager AND a grandparent: no slang, no memes, no internet jargon. Open on the most mind-blowing "
    "true detail (a wild number, an impossible-sounding fact, a moment that makes them say 'no way'), then make them "
    "need the answer. Fast short sentences, warm humour, real emotion said plainly, comparisons from everyday life "
    "(family, work, kids, your own dog on the sofa). Every video needs ONE unique angle nobody else has used for this "
    "animal: a surprising comparison, an unexpected point of view or a twist, never the generic version. Leave the "
    "viewer with something they will want to tell somebody today. Facts stay 100% true."
)


def pick_voice() -> str:
    """The channel's one narrator. The other voices in the config are only used when this one does not answer."""
    return CONFIG["voices"][0]


def insights_brief(kind: str = "short") -> str:
    data = load_json(INSIGHTS, {})
    lines = []
    from src import rivals
    top = rivals.brief(kind)
    if data.get("top_titles") and not top:
        lines.append("Titles working for top wildlife channels this week (for style only, never copy): "
                     + " | ".join(data["top_titles"][:4]))
    hits = load_json(DATA / "viral_hits.json", [])
    if hits:
        lines.append("Animal Shorts with millions of views (for style only, never copy): "
                     + " | ".join(h["title"] for h in hits[:6]))
    viral = load_json(ROOT / "content" / "viral_lessons.json", {}).get("lessons")
    if viral:
        lines.append("What animal Shorts with millions of views have in common: " + " ".join(viral))
    if top:                                  # measured every night; the weekly lists are only the fallback
        lines.append(top)
    elif data.get("top_words"):
        lines.append("Words that appear most in their best titles: " + ", ".join(data["top_words"][:15]))
    from src.review import REVIEWS, early_rule, openings
    if kind == "short" and (early := early_rule(load_json(REVIEWS, {}).get("videos", []))):
        lines.append(early)
    if own := openings(load_json(REVIEWS, {}).get("videos", [])):
        lines.append(own)
    tips = _learned().get("tips")
    if tips:
        lines.append("Lessons from our own last week: " + " ".join(tips[:5]))
    return "\n".join(lines)


def text_problems(text: str) -> list[str]:
    hits = [p for p in BANNED if re.search(p, text, flags=re.I)]
    return [f"remove banned wording matching {h}" for h in hits]


TARGET_WORDS = (80, 100)         # ~27-33 s at our voice pace once pauses are tightened
MIN_WORDS, MAX_WORDS = 72, 112


def _short_problems(d: dict) -> list[str]:
    p: list[str] = []
    lines = d.get("lines") or []
    words = sum(len(str(x.get("text", "")).split()) for x in lines)
    # Our own data (Dec 2026): the 32 s Shorts got 1.3-1.9k views, the 40-50 s ones 25-440. Keep them short.
    if not 5 <= len(lines) <= 9:
        p.append("use 5 to 8 lines")
    if words > MAX_WORDS:
        p.append(f"narration is {words} words, the limit is {TARGET_WORDS[1]}: cut about {words - TARGET_WORDS[1] + 5} "
                 "words (shorten or drop middle lines, keep the hook and the last 2 lines)")
    elif words < MIN_WORDS:
        p.append(f"narration is {words} words, it must be {TARGET_WORDS[0]}-{TARGET_WORDS[1]}: "
                 f"add about {TARGET_WORDS[0] + 5 - words} words")
    title = str(d.get("title", ""))
    if not 20 <= len(title) <= 70:
        p.append("title must be 20-70 characters")
    hook = str(d.get("hook", ""))
    if len(hook.split()) > 12:
        p.append("hook must be 12 words or fewer")
    if re.match(r"\s*(did you know|have you ever|meet |this is |in the |here is|here's|today)", hook, flags=re.I):
        p.append("the hook opens with a slow setup phrase: start mid-action with a shocking claim or threat")
    if not 1 <= len(str(d.get("hook_text", "")).split()) <= 5:
        p.append("hook_text must be 1-5 words")
    if any(not x.get("footage") for x in lines):
        p.append("every line needs a footage search phrase")
    blob = " ".join([title, str(d.get("hook", "")), str(d.get("description", "")),
                     " ".join(str(x.get("text", "")) for x in lines)])
    return p + text_problems(blob)


def write_short(topic: dict | None = None, fmt: str | None = None, extra: str = "") -> dict:
    topic = topic or pick_topic()
    fmt = fmt or pick_format()
    user = f"""Write a YouTube Short (28-34 seconds when read aloud). Short and dense beats long and slow.
Topic: {topic['topic']}
Footage available (real wildlife clips found by search): {', '.join(topic['footage'])}
Narrative format: {fmt} - {FORMATS[fmt]}

Rules:
- 55% of our viewers swipe away in the first 2 seconds. The hook is the first spoken line (max 10 words) and must
  start MID-ACTION with a threat, a bold claim or a mystery the viewer needs answered, e.g. "This lion is about to
  lose to a bird." / "Nothing on the savanna wants to touch this." NEVER open with scene-setting
  ("Meerkats forage together...", "In the African savanna..."), a name intro, "Did you know" or "Have you ever".
- "hook_text": 2-5 punchy words shown huge on screen during the first 2 seconds (NOT the same words as the hook),
  e.g. "LIONS BACK OFF?!", "IT FAKES DEATH". This stops the scroll for muted viewers.
- The FIRST line's footage phrase must be the most dramatic, moving shot possible (charging, leaping, attacking,
  a close-up face), never a calm landscape.
- 5-8 lines, {TARGET_WORDS[0]}-{TARGET_WORDS[1]} words in total. Sentences of 4-10 words. Zero filler or wind-up.
- Retention is everything: an open loop in line 2 ("but that's not the crazy part"), a new surprising true fact in
  every line, rising stakes, and the payoff saved for the last 2 lines. Cut anything a viewer could skip.
- SEAMLESS LOOP: the LAST spoken line must flow straight back into the hook, so the video replays without the
  viewer noticing the restart (e.g. last line "...and that is exactly why" -> hook "This lion never chases first.").
- Put a one-line opinion question for comments in "question" (it goes in the pinned comment, not the narration).
- For each line give a 1-3 word footage search phrase for a real stock wildlife clip (animal name first).
- Title: 20-60 characters, written as a bold claim or a question a viewer must answer, main animal early, honest
  (e.g. "Why Lions Refuse to Touch This Animal", "This Bird Fools a Hawk Every Time"). No documentary-style
  "Animal: Subtitle" colon titles. Max one emoji.
- The footage is ordinary real stock wildlife video (animals running, walking, herds, close-ups, swimming, flying).
  Never promise a specific split-second moment the clips may not show (a kill, a tongue strike, a bite). Build the
  wow from a jaw-dropping TRUE fact told over strong visuals (speed, scale, numbers, teamwork).
- Description: 2-3 natural sentences rich in search words people actually type (animal names, behaviour, place), then a line
  of 3 hashtags. Never say educational/study.
- 12-18 tags, lowercase, mixing broad (wildlife, animals) and exact searches (e.g. "cheetah hunting strategy").
{insights_brief()}
{extra}

JSON shape:
{{"title": "...", "hook": "...", "hook_text": "2-5 WORDS", "lines": [{{"text": "...", "footage": "..."}}], "question": "...",
  "description": "...", "hashtags": ["#wildlife", "#..", "#.."], "tags": ["..."], "thumbnail_text": "2-4 WORDS"}}"""
    data, provider = generate_json(SYSTEM + GENZ, user, 2500, validate=_short_problems)
    data.update({"kind": topic["kind"], "topic": topic["topic"], "format": fmt, "voice": pick_voice(),
                 "footage_seed": topic["footage"], "provider": provider, "type": "short",
                 "slug": slugify(data["title"]), "created": datetime.now(timezone.utc).isoformat()})
    return data


def _long_problems(d: dict) -> list[str]:
    p: list[str] = []
    ch = d.get("chapters") or []
    words = sum(len(str(x.get("text", "")).split()) for c in ch for x in c.get("lines", []))
    words += len(str(d.get("intro", "")).split())
    if not 5 <= len(ch) <= 8:
        p.append("use 5 to 8 chapters")
    if words < 1100:
        p.append(f"narration must be at least 1100 words (8+ minutes), yours is {words}")
    blob = " ".join([str(d.get("title", "")), str(d.get("description", "")), str(d.get("intro", ""))] +
                    [str(x.get("text", "")) for c in ch for x in c.get("lines", [])])
    return p + text_problems(blob)


def write_long(theme: str | None = None) -> dict:
    bank = load_json(TOPICS, {})["topics"]
    if not theme:
        kind = random.choice(["ally", "hunt", "clever"])
        theme = {"ally": "Animals that protect each other against impossible odds",
                 "hunt": "The smartest hunting strategies in the wild",
                 "clever": "Prey animals that outsmart their predators"}[kind]
    picks = random.sample(bank, k=min(14, len(bank)))
    user = f"""Write a long YouTube video (9-11 minutes when read aloud, 1250-1500 words) built on real wildlife clips.
Theme: {theme}
Pick 6-7 chapters from these candidates that fit the theme (or similar true animal behaviours):
{chr(10).join('- ' + t['topic'] + ' | footage: ' + ', '.join(t['footage']) for t in picks)}

Rules:
- Intro (60-90 words): open on the most dramatic moment of the whole video, promise what's coming, no "welcome back".
- Each chapter: a heading (3-6 words) and 8-14 lines; every line has a 1-3 word footage phrase (animal name first).
- Build tension inside each chapter and end chapters on a hook into the next one (keeps viewers watching).
- Rank chapters so the strongest is last. Outro: one question for comments + why to subscribe in one sentence.
- Title: 40-70 chars, curiosity + animals. Description: 3-4 search-rich sentences, no timestamps (added later).
- 15-20 tags. Never use the words educational, study, lesson.
{insights_brief("long")}

JSON shape: {{"title": "...", "intro": "...", "intro_footage": "...",
 "chapters": [{{"heading": "...", "lines": [{{"text": "...", "footage": "..."}}]}}],
 "outro": "...", "description": "...", "tags": ["..."], "thumbnail_text": "2-4 WORDS"}}"""
    data, provider = generate_json(SYSTEM + GENZ, user, 6000, validate=_long_problems)
    data.update({"type": "long", "theme": theme, "voice": pick_voice(),
                 "provider": provider, "slug": slugify(data["title"]),
                 "created": datetime.now(timezone.utc).isoformat()})
    return data


def fingerprint(script: dict) -> str:
    """The same for the same narration, whatever its title, clips or look."""
    lines = script.get("lines") or [x for c in script.get("chapters") or [] for x in c["lines"]]
    words = re.findall(r"[a-z0-9]+", " ".join(str(x.get("text", "")) for x in lines).lower())
    return hashlib.sha1(" ".join(words).encode()).hexdigest()[:12] if words else ""


def made_before(script: dict, instead_of: str | None = None) -> str | None:
    """One script, one video, to save the free limits: the id of the video already made from this script. A hand-written
    story counts as told once its story id was used; the AI may come back to a subject, but only with new words.

    The one exception: `instead_of` names an earlier video of this same script that has a problem and is replaced."""
    mark, topic = fingerprint(script), script.get("topic")
    made = [u["video_id"] for u in load_json(USED, [])
            if u.get("video_id") and ((mark and u.get("script") == mark) or
                                      (script.get("hand_written") and topic and u.get("topic") == topic))]
    return None if not made or instead_of in made else made[-1]


def remember(script: dict, video_id: str | None) -> None:
    used = load_json(USED, [])
    used.append({k: script.get(k) for k in ("type", "topic", "theme", "kind", "format", "voice", "title", "created")}
                | {k: script[k] for k in ("look", "angle") if script.get(k)}
                | ({"stories": script["stories"]} if script.get("stories") else {})
                | ({"check": script["check"]} if script.get("check") else {})
                | ({"hook": str(script["lines"][0].get("text", ""))[:120]} if script.get("lines") else {})
                | ({"clips": script["clips"]} if script.get("clips") else {})
                | {"script": fingerprint(script), "video_id": video_id})
    save_json(USED, used[-400:])
