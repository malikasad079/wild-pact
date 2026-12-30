"""What people really type into YouTube search, used to choose and write the videos (free, no key, no quota).

YouTube's autocomplete only offers phrases that many people search, so a story whose subject shows up there has an
audience waiting for it. It does not give search volumes, so this ranks ideas, it does not predict views.
Best-effort: offline, every idea scores 0 and the choice is random, like before.
"""
from __future__ import annotations

import random
import re

from src.seo import _words, suggest

MARKETS = ("US", "GB", "IN")
QUESTIONS = ["why do dogs", "why do cats", "can dogs", "can cats", "do cats", "do dogs", "smartest dog", "smartest animal",
             "trained dog", "trained parrot", "trained animals", "why do horses", "why do parrots", "animals that"]
# searches a feel-good, advertiser-friendly channel never answers
AVOID = re.compile(r"\b(movie|full|film|song|lyrics|game|minecraft|roblox|cartoon|drawing|compilation|anime|meme|"
                   r"kill\w*|attack\w*|death|dead|die[sd]?|dying|blood\w*|fight\w*|eat(ing)? (human|people|dog|cat)s?|"
                   r"mat(e|ing)|breeding|poop|pee|vomit\w*|throw up|rescue\w*|abandon\w*|abuse\w*|hump\w*|lick)\b", re.I)


def clean(phrases: list[str]) -> list[str]:
    return [p for p in dict.fromkeys(phrases) if 2 <= len(p.split()) <= 9 and not AVOID.search(p)]


def phrases_for(idea: dict) -> list[str]:
    """The searches an idea could answer: its own `search` list, or its name and its animal."""
    if idea.get("search"):
        return [str(s).lower() for s in idea["search"]][:3]
    name = str(idea.get("id", "")).replace("-", " ")
    animal = str((idea.get("footage") or [""])[0])
    return [p for p in dict.fromkeys([name, f"{animal} {'funny' if idea.get('premise') else 'story'}".strip()]) if p][:2]


def searches(idea: dict) -> list[str]:
    """Real searches close to this idea, most widely searched first."""
    hits: dict[str, float] = {}
    for phrase in phrases_for(idea):
        need = set(_words(phrase))
        for gl in MARKETS:
            for pos, s in enumerate(suggest(phrase, "en", gl)):
                got = set(_words(s))
                if need and len(need & got) / len(need) >= 0.6:
                    hits[s] = hits.get(s, 0) + 1 - pos / 20
    return clean(sorted(hits, key=lambda s: -hits[s]))[:8]


def choose(ideas: list[dict], sample: int = 6) -> dict:
    """Pick among a few random ideas, favouring those people search for (never only them: variety matters too)."""
    from src.rivals import favour                # animals that pull on the top channels, measured every night
    few = random.sample(ideas, min(sample, len(ideas)))
    if len(few) < 2:
        return few[0]
    found = [len(searches(i)) for i in few]
    pick = random.choices(few, weights=[(1 + n) * favour(i) for i, n in zip(few, found)])[0]
    print(f"[demand] {', '.join(str(i.get('id')) + ':' + str(n) for i, n in zip(few, found))} -> {pick.get('id')}")
    return pick


def brief(idea: dict) -> str:
    """Prompt lines that make the writer answer what people actually look for."""
    real = searches(idea)
    if not real:
        return ""
    return ("Real YouTube searches about this: " + " | ".join(real)
            + "\nMake the video the best answer to the closest one, and use its main words naturally in the title.")


def trending_questions(limit: int = 40) -> list[str]:
    """What people ask about pets and clever animals right now (feeds the weekly review's new story ideas)."""
    out: list[list[str]] = [clean(suggest(q, "en", "US")) for q in QUESTIONS]
    mixed = [row[i] for i in range(10) for row in out if i < len(row)]
    return list(dict.fromkeys(mixed))[:limit]
