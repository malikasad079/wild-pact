"""Writes original, varied scripts for Shorts and long videos.

Monetization guardrails (YouTube, July 2026 "inauthentic content" update):
  * every video gets a different narrative format, hook and voice, never one template on repeat;
  * real facts and real narration value, no invented events;
  * no staged-distress / "rescue bait" framing and no gore (limited ads);
  * per the owner: never describe the channel or videos as educational / study material.
"""
from __future__ import annotations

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
    bank = load_json(TOPICS, {})
    used = load_json(USED, [])
    recent = {u["topic"] for u in used[-40:]}
    weights = {**bank.get("kinds", {}), **_learned().get("kind_weights", {})}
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


def pick_voice() -> str:
    used = load_json(USED, [])
    last = used[-1].get("voice") if used else None
    voices = [v for v in CONFIG["voices"] if v != last]
    return random.choice(voices)


def insights_brief() -> str:
    data = load_json(INSIGHTS, {})
    lines = []
    if data.get("top_titles"):
        lines.append("Titles working for top wildlife channels this week (for style only, never copy): "
                     + " | ".join(data["top_titles"][:8]))
    if data.get("top_words"):
        lines.append("Words that appear most in their best titles: " + ", ".join(data["top_words"][:15]))
    tips = _learned().get("tips")
    if tips:
        lines.append("Lessons from our own last week: " + " ".join(tips[:5]))
    return "\n".join(lines)


def text_problems(text: str) -> list[str]:
    hits = [p for p in BANNED if re.search(p, text, flags=re.I)]
    return [f"remove banned wording matching {h}" for h in hits]


def _short_problems(d: dict) -> list[str]:
    p: list[str] = []
    lines = d.get("lines") or []
    words = sum(len(str(x.get("text", "")).split()) for x in lines)
    if not 5 <= len(lines) <= 12:
        p.append("use 6 to 10 lines")
    if words > 175:
        p.append(f"narration is {words} words, the limit is 155: cut about {words - 145} words "
                 "(shorten or drop middle lines, keep the hook and the last 2 lines)")
    elif words < 95:
        p.append(f"narration is {words} words, it must be 110-155: add about {120 - words} words")
    title = str(d.get("title", ""))
    if not 20 <= len(title) <= 70:
        p.append("title must be 20-70 characters")
    if len(str(d.get("hook", "")).split()) > 14:
        p.append("hook must be 14 words or fewer")
    if any(not x.get("footage") for x in lines):
        p.append("every line needs a footage search phrase")
    blob = " ".join([title, str(d.get("hook", "")), str(d.get("description", "")),
                     " ".join(str(x.get("text", "")) for x in lines)])
    return p + text_problems(blob)


def write_short(topic: dict | None = None, fmt: str | None = None, extra: str = "") -> dict:
    topic = topic or pick_topic()
    fmt = fmt or pick_format()
    user = f"""Write a YouTube Short (45-55 seconds when read aloud).
Topic: {topic['topic']}
Footage available (real wildlife clips found by search): {', '.join(topic['footage'])}
Narrative format: {fmt} - {FORMATS[fmt]}

Rules:
- The hook is the first spoken line: it must create curiosity or tension in under 2 seconds. No "Did you know".
- 6-10 lines, 105-155 words in total. Short punchy sentences. One surprising, true detail in the middle.
- Retention is everything: a new visual or new fact every 3-5 seconds, an open loop right after the hook
  ("but that's not the scary part"), and the payoff saved for the last 2 lines.
- SEAMLESS LOOP: the LAST spoken line must flow straight back into the hook, so the video replays without the
  viewer noticing the restart (e.g. last line "...and that is exactly why" -> hook "This lion never chases first.").
- Put a one-line opinion question for comments in "question" (it goes in the pinned comment, not the narration).
- For each line give a 1-3 word footage search phrase for a real stock wildlife clip (animal name first).
- Title: 20-70 characters, curiosity + main animal name early, honest. Max one emoji.
- The footage is ordinary real stock wildlife video (animals running, walking, herds, close-ups, swimming, flying).
  Never promise a specific split-second moment the clips may not show (a kill, a tongue strike, a bite). Build the
  wow from a jaw-dropping TRUE fact told over strong visuals (speed, scale, numbers, teamwork).
- Description: 2-3 natural sentences rich in search words people actually type (animal names, behaviour, place), then a line
  of 3 hashtags. Never say educational/study.
- 12-18 tags, lowercase, mixing broad (wildlife, animals) and exact searches (e.g. "cheetah hunting strategy").
{insights_brief()}
{extra}

JSON shape:
{{"title": "...", "hook": "...", "lines": [{{"text": "...", "footage": "..."}}], "question": "...",
  "description": "...", "hashtags": ["#wildlife", "#..", "#.."], "tags": ["..."], "thumbnail_text": "2-4 WORDS"}}"""
    data, provider = generate_json(SYSTEM, user, 2500, validate=_short_problems)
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
{insights_brief()}

JSON shape: {{"title": "...", "intro": "...", "intro_footage": "...",
 "chapters": [{{"heading": "...", "lines": [{{"text": "...", "footage": "..."}}]}}],
 "outro": "...", "description": "...", "tags": ["..."], "thumbnail_text": "2-4 WORDS"}}"""
    data, provider = generate_json(SYSTEM, user, 6000, validate=_long_problems)
    data.update({"type": "long", "theme": theme, "voice": random.choice(CONFIG["voices"][:3]),
                 "provider": provider, "slug": slugify(data["title"]),
                 "created": datetime.now(timezone.utc).isoformat()})
    return data


def remember(script: dict, video_id: str | None) -> None:
    used = load_json(USED, [])
    used.append({k: script.get(k) for k in ("type", "topic", "theme", "kind", "format", "voice", "title", "created")}
                | {"video_id": video_id})
    save_json(USED, used[-400:])
